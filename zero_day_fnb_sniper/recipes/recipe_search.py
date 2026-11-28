"""
Stage-2 Recipe Reference Searcher & Schema.org/Social Recipe Card Extractor.
Searches for exact dish-matched recipes across culinary recipe portals, YouTube descriptions,
and social creator posts, extracting structured `Schema.org/Recipe` JSON-LD (`recipeIngredient`
& `recipeInstructions`) and filtering out unrelated dishes.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup

from zero_day_fnb_sniper.crawler.authenticity_filter import assess_non_ai_authenticity
from zero_day_fnb_sniper.crawler.crawl4ai_engine import Crawl4AIEngine
from zero_day_fnb_sniper.database.deduplication import canonicalize_url
from zero_day_fnb_sniper.discovery.exa_search import SearchHit, SearchProvider
from zero_day_fnb_sniper.discovery.social_deep_discovery import (
    detect_social_platform,
    enrich_social_url_deep,
    is_social_media_platform,
)
from zero_day_fnb_sniper.discovery.source_discovery import extract_domain
from zero_day_fnb_sniper.intelligence.schemas import DiscoveredFoodCandidate

logger = logging.getLogger(__name__)

_GENERIC_RECIPE_STOPWORDS = {
    "recipe",
    "recipes",
    "resep",
    "easy",
    "best",
    "homemade",
    "viral",
    "style",
    "cafe",
    "artisan",
    "fresh",
    "delicious",
    "make",
    "making",
    "with",
    "from",
    "authentic",
    "classic",
    "drink",
    "food",
    "dish",
}


@dataclass
class RecipeReferenceDocument:
    url: str
    domain: str
    title: str
    text: str
    source_type: str


def _find_recipe_jsonld_nodes(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        raw_t = node.get("@type")
        types = [raw_t] if isinstance(raw_t, str) else (raw_t if isinstance(raw_t, list) else [])
        if any(str(t).lower() == "recipe" for t in types):
            found.append(node)
        for v in node.values():
            if isinstance(v, (dict, list)):
                found.extend(_find_recipe_jsonld_nodes(v))
    elif isinstance(node, list):
        for item in node:
            found.extend(_find_recipe_jsonld_nodes(item))
    return found


def extract_schema_org_recipe_card(html: str) -> str:
    """
    Extract verified `Schema.org/Recipe` ingredients and step-by-step instructions
    directly from HTML `<script type="application/ld+json">`.
    """
    if not html or "ld+json" not in html.lower():
        return ""
    soup = BeautifulSoup(html, "lxml")
    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        raw = (script.string or script.get_text() or "").strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue
        recipes = _find_recipe_jsonld_nodes(payload)
        for rnode in recipes:
            r_name = str(rnode.get("name") or "").strip()
            r_yield = str(rnode.get("recipeYield") or "").strip()
            ings_raw = rnode.get("recipeIngredient") or []
            if not isinstance(ings_raw, list) or not ings_raw:
                continue
            ing_lines = [f"- {str(x).strip()}" for x in ings_raw if str(x).strip()]

            steps_out: list[str] = []
            inst = rnode.get("recipeInstructions") or []
            if isinstance(inst, str):
                steps_out = [s.strip() for s in inst.splitlines() if len(s.strip()) > 6]
            elif isinstance(inst, list):
                for st in inst:
                    if isinstance(st, str) and st.strip():
                        steps_out.append(st.strip())
                    elif isinstance(st, dict):
                        if st.get("text"):
                            steps_out.append(str(st["text"]).strip())
                        for sub in st.get("itemListElement") or []:
                            if isinstance(sub, dict) and sub.get("text"):
                                steps_out.append(str(sub["text"]).strip())

            step_lines = [f"{idx}. {txt}" for idx, txt in enumerate(steps_out[:10], start=1)]
            return (
                f"SCHEMA_ORG_VERIFIED_RECIPE: {r_name}\n"
                f"Yield: {r_yield or '1 batch'}\n"
                f"Ingredients:\n" + "\n".join(ing_lines) + "\n"
                + ("Instructions:\n" + "\n".join(step_lines) if step_lines else "")
            ).strip()
    return ""


def _core_dish_keywords(product_name: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z]{3,}|[\uac00-\ud7af\u3040-\u30ff\u4e00-\u9fff]{2,}", (product_name or "").lower())
    return [t for t in tokens if t not in _GENERIC_RECIPE_STOPWORDS]


def is_recipe_relevant_to_candidate(
    candidate: DiscoveredFoodCandidate,
    ref_title: str,
    ref_text: str,
) -> bool:
    """Ensure a Stage-2 reference actually matches the candidate dish/beverage."""
    core = _core_dish_keywords(candidate.product_name)
    if not core:
        return True
    hay = f"{ref_title} {ref_text[:1800]}".lower()
    matches = sum(1 for kw in core if kw in hay)
    if len(core) >= 2:
        return matches >= 1
    return matches >= 1


class RecipeSearcher:
    """Finds up to `target_sources` independent, dish-matched culinary/recipe references."""

    def __init__(
        self,
        search_provider: SearchProvider,
        crawler: Crawl4AIEngine | None = None,
    ) -> None:
        self.search = search_provider
        self.crawler = crawler or Crawl4AIEngine()

    @staticmethod
    def build_queries(candidate: DiscoveredFoodCandidate) -> list[str]:
        clean_name = candidate.product_name.strip()
        queries = [
            f"site:seriouseats.com OR site:kingarthurbaking.com OR site:recipetineats.com OR site:justonecookbook.com {clean_name} recipe",
            f"{clean_name} recipe ingredients grams instructions -ai -midjourney",
            f"site:cookpad.com OR site:sallysbakingaddiction.com OR site:tiktok.com {clean_name} recipe -ai",
        ]
        if candidate.original_name and candidate.original_name.lower() != clean_name.lower():
            queries.append(f"{candidate.original_name} 레시피 配方 レシピ resep")
        if candidate.base_component and candidate.flavor_combinations:
            flavors = " ".join(candidate.flavor_combinations[:3])
            queries.append(f"{candidate.base_component} {flavors} recipe ingredients -ai")
        return queries

    def search_references(
        self,
        candidate: DiscoveredFoodCandidate,
        target_sources: int = 3,
        seed_urls: list[str] | None = None,
        seed_docs: list[RecipeReferenceDocument] | None = None,
    ) -> list[RecipeReferenceDocument]:
        """Retrieve independent, dish-relevant recipe references without inventing missing sources."""
        seen_canons: set[str] = set()
        seen_domains: set[str] = set()
        collected: list[RecipeReferenceDocument] = []

        for sdoc in seed_docs or []:
            canon = canonicalize_url(sdoc.url)
            if canon and canon not in seen_canons and len(sdoc.text.strip()) >= 60:
                seen_canons.add(canon)
                if sdoc.domain:
                    seen_domains.add(sdoc.domain)
                collected.append(sdoc)

        for seed_u in seed_urls or []:
            if len(collected) >= target_sources:
                break
            canon = canonicalize_url(seed_u)
            dom = extract_domain(seed_u)
            if canon and canon not in seen_canons:
                outcome = self.crawler.fetch(seed_u)
                schema_card = extract_schema_org_recipe_card(outcome.raw_html or "")
                merged_txt = f"{schema_card}\n{outcome.markdown_or_text or ''}".strip()
                if len(merged_txt) >= 80:
                    seen_canons.add(canon)
                    if dom:
                        seen_domains.add(dom)
                    collected.append(
                        RecipeReferenceDocument(
                            url=seed_u,
                            domain=dom,
                            title=outcome.title or candidate.product_name,
                            text=merged_txt[:6000],
                            source_type="original_discovery",
                        )
                    )

        for query in self.build_queries(candidate):
            if len(collected) >= target_sources:
                break
            try:
                hits, _cached, _cost = self.search.search(
                    query=query,
                    num_results=6,
                    window_hours=24 * 365,
                    include_contents=True,
                )
            except Exception as exc:
                logger.warning("Recipe search failed for query %r: %s", query, exc)
                continue

            self._collect_from_hits(
                candidate,
                hits,
                collected,
                seen_canons,
                seen_domains,
                target_sources=target_sources,
            )

        return collected

    def _collect_from_hits(
        self,
        candidate: DiscoveredFoodCandidate,
        hits: list[SearchHit],
        collected: list[RecipeReferenceDocument],
        seen_canons: set[str],
        seen_domains: set[str],
        target_sources: int,
    ) -> None:
        for hit in hits:
            if len(collected) >= target_sources:
                break
            canon = canonicalize_url(hit.url)
            dom = extract_domain(hit.url)
            if not canon or canon in seen_canons:
                continue
            plat = detect_social_platform(hit.url)
            is_soc = is_social_media_platform(plat)
            if not is_soc and dom and dom in seen_domains and len(collected) < target_sources:
                continue

            text = (hit.raw_content or "").strip()
            title = hit.title or "Culinary Reference"
            raw_html = ""
            soc_author = ""

            outcome = self.crawler.fetch(hit.url)
            if not outcome.extraction_status.startswith("BLOCKED"):
                raw_html = outcome.raw_html or ""
                schema_card = extract_schema_org_recipe_card(raw_html)
                if is_soc:
                    soc = enrich_social_url_deep(hit.url, snippet=hit.snippet, raw_html=raw_html)
                    soc_author = soc.author_or_channel
                    if soc.enriched_text:
                        text = f"{soc.enriched_text}\n{text}".strip()
                if schema_card:
                    text = f"{schema_card}\n{outcome.markdown_or_text or text}".strip()
                elif outcome.markdown_or_text and len(outcome.markdown_or_text) > len(text):
                    text = outcome.markdown_or_text
                title = outcome.title or title

            text = (text or hit.snippet or "").strip()
            if len(text) < 70:
                continue

            # Reject AI-generated / synthetic recipe farms in Stage-2 Recipe Search
            auth = assess_non_ai_authenticity(
                url=hit.url,
                title=title,
                text=text,
                raw_html=raw_html,
                creator_handle=soc_author,
            )
            if auth.is_ai_generated:
                logger.info("Rejected AI-generated recipe reference %s: %s", hit.url, auth.reason)
                continue
            if auth.human_author and f"Author: {auth.human_author}" not in text:
                text = f"Verified Human Author: {auth.human_author} ({auth.authenticity_badge})\n{text}".strip()

            if not is_recipe_relevant_to_candidate(candidate, title, text):
                continue

            seen_canons.add(canon)
            if dom:
                seen_domains.add(dom)
            collected.append(
                RecipeReferenceDocument(
                    url=hit.url,
                    domain=dom,
                    title=title,
                    text=text[:6000],
                    source_type="recipe_search",
                )
            )
