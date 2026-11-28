"""
Popularity Ranking & Customer Enjoyment / Web Review Intelligence Engine.
Extracts verifiable Schema.org AggregateRating star scores, community engagement,
and customer review taste sentiment without ever fabricating missing ratings.
"""

from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.crawler.crawl4ai_engine import Crawl4AIEngine
from zero_day_fnb_sniper.database.deduplication import canonicalize_url
from zero_day_fnb_sniper.database.models import Discovery, PopularityReview, Recipe
from zero_day_fnb_sniper.discovery.exa_search import SearchProvider
from zero_day_fnb_sniper.discovery.source_discovery import extract_domain
from zero_day_fnb_sniper.intelligence.schemas import DiscoveredFoodCandidate
from zero_day_fnb_sniper.llm.client import LLMCallMeta, LLMProvider, filter_verified_urls

logger = logging.getLogger(__name__)


@dataclass
class MeasuredWebRating:
    rating_5: float
    review_count: int
    source_url: str


class ReviewSnippetSchema(BaseModel):
    quote: str = Field(..., min_length=5)
    source_url: str = Field(default="")
    sentiment: Literal["positive", "neutral", "negative"] = "positive"


class CustomerReviewLLMOutput(BaseModel):
    has_real_customer_feedback: bool = False
    inferred_hedonic_score_100: float | None = Field(default=None, ge=0.0, le=100.0)
    positive_highlights: list[str] = Field(default_factory=list)
    negative_complaints: list[str] = Field(default_factory=list)
    review_snippets: list[ReviewSnippetSchema] = Field(default_factory=list)


@dataclass
class PopularityAndReviewResult:
    popularity_score: float
    enjoyment_rating_5: float | None
    enjoyment_score_100: float | None
    measured_web_rating_5: float | None
    review_count_observed: int
    independent_sources_count: int
    reddit_upvotes: int
    positive_highlights: list[str] = field(default_factory=list)
    negative_complaints: list[str] = field(default_factory=list)
    review_snippets: list[dict[str, str]] = field(default_factory=list)
    rating_basis: str = "NO_PUBLIC_REVIEWS_AVAILABLE"


REVIEW_SYSTEM_PROMPT = """You are a consumer sensory and food review analyst.
Analyze the crawled public review / community snippets for a specific food or beverage item.

CRITICAL ANTI-HALLUCINATION RULES:
1. Set `has_real_customer_feedback=true` ONLY if the provided text contains genuine tasting impressions, customer opinions, or reviewer evaluations of taste/texture.
2. If the text is purely a press release or news announcement with ZERO tasting feedback, set `has_real_customer_feedback=false` and `inferred_hedonic_score_100=null`.
3. Never invent quotes or URLs. Every `review_snippets` item must summarize or quote real text from the provided documents and use ONLY a verified URL from the prompt.
4. When real customer feedback exists, estimate `inferred_hedonic_score_100` (0-100) reflecting customer enjoyment consensus (taste, texture, balance, repeat-order appeal)."""

_TEXT_STAR_RE = re.compile(
    r"(?:rated|rating|평점|評価|점수)\s*[:\-]?\s*([0-4](?:\.\d{1,2})?|5(?:\.0{1,2})?)\s*(?:/|out of)\s*5"
    r"[^\n]{0,40}?(\d{1,6})\s*(?:reviews?|ratings?|votes?|ulasan|리뷰|件)",
    re.IGNORECASE,
)

_REDDIT_UPVOTE_RE = re.compile(r"upvotes=(\d+)", re.IGNORECASE)


def _walk_jsonld_nodes(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if node.get("@type") == "AggregateRating":
            return [node]
        for k, v in node.items():
            if k == "aggregateRating" and isinstance(v, dict):
                found.append(v)
            else:
                found.extend(_walk_jsonld_nodes(v))
    elif isinstance(node, list):
        for item in node:
            found.extend(_walk_jsonld_nodes(item))
    return found


def extract_schema_org_ratings(html_or_text: str, source_url: str) -> list[MeasuredWebRating]:
    """Extract verifiable Schema.org AggregateRating JSON-LD or explicit star+count ratings."""
    if not html_or_text:
        return []
    results: list[MeasuredWebRating] = []

    if "<script" in html_or_text.lower():
        soup = BeautifulSoup(html_or_text, "lxml")
        for tag in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
            raw = (tag.string or tag.get_text() or "").strip()
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except Exception:
                continue
            for agg in _walk_jsonld_nodes(data):
                try:
                    val = float(agg.get("ratingValue"))
                    best = float(agg.get("bestRating") or 5.0)
                    cnt = int(agg.get("reviewCount") or agg.get("ratingCount") or 0)
                    if best > 0 and 0.0 < val <= best:
                        norm_5 = round((val / best) * 5.0, 2)
                        results.append(
                            MeasuredWebRating(
                                rating_5=norm_5,
                                review_count=max(1, cnt),
                                source_url=source_url,
                            )
                        )
                except (TypeError, ValueError):
                    continue

    for match in _TEXT_STAR_RE.finditer(html_or_text):
        try:
            star = float(match.group(1))
            cnt = int(match.group(2))
            if 0.0 < star <= 5.0 and cnt > 0:
                results.append(
                    MeasuredWebRating(rating_5=round(star, 2), review_count=cnt, source_url=source_url)
                )
        except (TypeError, ValueError):
            continue

    return results


def extract_reddit_upvotes(texts: list[str]) -> int:
    total = 0
    for txt in texts:
        for m in _REDDIT_UPVOTE_RE.finditer(txt or ""):
            total += int(m.group(1))
    return total


def calculate_popularity_score(
    independent_sources: int,
    review_count: int,
    reddit_upvotes: int,
    countries_count: int,
    trend_score_10: float,
    geographic_tier: str = "Tier 1",
) -> float:
    """Compute transparent 0-100 Popularity Score combining breadth, buzz, reach, and velocity."""
    # 1. Source breadth (0-100)
    breadth = min(100.0, 22.0 + 16.0 * max(1, independent_sources))
    # 2. Community & review buzz (log-scaled, 0-100)
    signal_units = max(1, independent_sources * 2 + review_count + (reddit_upvotes // 5))
    buzz = min(100.0, 20.0 * math.log10(signal_units + 1) + 25.0)
    # 3. Geographic reach & hub tier (0-100)
    tier_bonus = {"Tier 1": 18.0, "Tier 2": 14.0, "Tier 3": 12.0}.get(geographic_tier, 12.0)
    reach = min(100.0, 35.0 + 18.0 * max(1, countries_count) + tier_bonus)
    # 4. Trend velocity (0-100)
    velocity = min(100.0, max(0.0, float(trend_score_10) * 10.0))

    score = 0.30 * breadth + 0.25 * buzz + 0.20 * reach + 0.25 * velocity
    return round(min(100.0, max(0.0, score)), 1)


class ReviewPopularityAnalyzer:
    """Crawls public customer reviews, extracts hedonic ratings, and scores popularity."""

    def __init__(
        self,
        search_provider: SearchProvider,
        llm_client: LLMProvider,
        crawler: Crawl4AIEngine | None = None,
    ) -> None:
        self.search = search_provider
        self.llm = llm_client
        self.crawler = crawler or Crawl4AIEngine()

    def analyze(
        self,
        candidate: DiscoveredFoodCandidate,
        trend_score: float,
        existing_urls: list[str] | None = None,
        existing_texts: list[str] | None = None,
        countries_count: int = 1,
        geographic_tier: str = "Tier 1",
    ) -> tuple[PopularityAndReviewResult, LLMCallMeta | None]:
        queries = [f"{candidate.product_name} review taste rating worth it"]
        if candidate.original_name and candidate.original_name.lower() != candidate.product_name.lower():
            queries.append(f"{candidate.original_name} 리뷰 후기 口コミ 評價 review enak")

        seen_canons = {canonicalize_url(u) for u in (existing_urls or []) if canonicalize_url(u)}
        all_urls = [u for u in (existing_urls or []) if u]
        review_blocks: list[str] = list(existing_texts or [])
        measured_ratings: list[MeasuredWebRating] = []

        for q in queries[:2]:
            try:
                hits, _c, _cost = self.search.search(
                    query=q,
                    num_results=4,
                    window_hours=24 * 365,
                    include_contents=True,
                )
            except Exception as exc:
                logger.debug("Review search skipped for %r: %s", q, exc)
                continue

            for h in hits[:4]:
                canon = canonicalize_url(h.url)
                if not canon:
                    continue
                if canon not in seen_canons:
                    seen_canons.add(canon)
                    all_urls.append(h.url)

                body = (h.raw_content or h.snippet or "").strip()
                html = ""
                if len(body) < 220:
                    outcome = self.crawler.fetch(h.url)
                    if not outcome.extraction_status.startswith("BLOCKED"):
                        html = outcome.raw_html
                        body = outcome.markdown_or_text or body
                if html:
                    measured_ratings.extend(extract_schema_org_ratings(html, h.url))
                if body:
                    measured_ratings.extend(extract_schema_org_ratings(body, h.url))
                    review_blocks.append(f"Source ({h.url}): {body[:1500]}")

        domains = {extract_domain(u) for u in all_urls if extract_domain(u)}
        indep_sources = max(1, len(domains))
        reddit_ups = extract_reddit_upvotes(review_blocks)

        measured_avg_5: float | None = None
        total_reviews_measured = 0
        if measured_ratings:
            total_reviews_measured = sum(r.review_count for r in measured_ratings)
            weighted_sum = sum(r.rating_5 * r.review_count for r in measured_ratings)
            measured_avg_5 = round(weighted_sum / max(1, total_reviews_measured), 2)

        meta: LLMCallMeta | None = None
        parsed = CustomerReviewLLMOutput()
        if review_blocks:
            user_prompt = (
                f"Product: {candidate.product_name} ({candidate.original_name})\n"
                f"Verified Source URLs: {', '.join(all_urls[:8])}\n"
                f"Extract real customer taste feedback, complaints, and enjoyment rating."
            )
            try:
                parsed, meta = self.llm.complete_json(
                    system_prompt=REVIEW_SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                    schema_model=CustomerReviewLLMOutput,
                    untrusted_blocks=review_blocks[:6],
                )
            except Exception as exc:
                logger.warning("Customer review LLM extraction fallback for %s: %s", candidate.product_name, exc)

        # Sanitize snippet URLs against verified URLs
        verified_snippets: list[dict[str, str]] = []
        for sn in parsed.review_snippets:
            kept = filter_verified_urls([sn.source_url], all_urls)
            url_ok = kept[0] if kept else (all_urls[0] if all_urls else "")
            if url_ok and sn.quote.strip():
                verified_snippets.append(
                    {
                        "quote": sn.quote.strip()[:280],
                        "source_url": url_ok,
                        "sentiment": sn.sentiment,
                    }
                )

        # Combine measured web star ratings and sentiment enjoyment score honestly
        enjoyment_5: float | None = None
        enjoyment_100: float | None = None
        basis = "NO_PUBLIC_REVIEWS_AVAILABLE"

        if measured_avg_5 is not None:
            if parsed.has_real_customer_feedback and parsed.inferred_hedonic_score_100 is not None:
                inferred_5 = parsed.inferred_hedonic_score_100 / 20.0
                enjoyment_5 = round(0.75 * measured_avg_5 + 0.25 * inferred_5, 2)
            else:
                enjoyment_5 = measured_avg_5
            enjoyment_100 = round(enjoyment_5 * 20.0, 1)
            basis = "MEASURED_WEB_AGGREGATE_RATING"
        elif parsed.has_real_customer_feedback and parsed.inferred_hedonic_score_100 is not None:
            enjoyment_100 = round(float(parsed.inferred_hedonic_score_100), 1)
            enjoyment_5 = round(enjoyment_100 / 20.0, 2)
            basis = "INFERRED_FROM_CUSTOMER_REVIEWS"

        observed_count = total_reviews_measured + len(verified_snippets)
        pop_score = calculate_popularity_score(
            independent_sources=indep_sources,
            review_count=observed_count,
            reddit_upvotes=reddit_ups,
            countries_count=countries_count,
            trend_score_10=trend_score,
            geographic_tier=geographic_tier,
        )

        return (
            PopularityAndReviewResult(
                popularity_score=pop_score,
                enjoyment_rating_5=enjoyment_5,
                enjoyment_score_100=enjoyment_100,
                measured_web_rating_5=measured_avg_5,
                review_count_observed=observed_count,
                independent_sources_count=indep_sources,
                reddit_upvotes=reddit_ups,
                positive_highlights=parsed.positive_highlights[:5],
                negative_complaints=parsed.negative_complaints[:5],
                review_snippets=verified_snippets[:5],
                rating_basis=basis,
            ),
            meta,
        )


def compute_popularity_leaderboard(
    session: Session,
    include_demo: bool = True,
) -> list[dict[str, Any]]:
    """Return ranked Popularity & Customer Enjoyment leaderboard (#1..#N) across discoveries."""
    stmt = select(Discovery).where(Discovery.status == "qualified")
    if not include_demo:
        stmt = stmt.where(Discovery.is_demo.is_(False))
    discoveries = list(session.scalars(stmt).all())
    if not discoveries:
        return []

    rev_map = {
        r.discovery_id: r for r in session.scalars(select(PopularityReview)).all()
    }
    rec_b_map = {
        r.discovery_id: r
        for r in session.scalars(
            select(Recipe).where(Recipe.version_code == "VERSION_B")
        ).all()
    }

    sorted_rows = sorted(
        discoveries,
        key=lambda d: (
            float(d.popularity_score or 0.0),
            float(d.enjoyment_score_100 or 0.0),
            float(d.trend_score or 0.0),
            float(d.novelty_score or 0.0),
        ),
        reverse=True,
    )

    leaderboard: list[dict[str, Any]] = []
    for rank, d in enumerate(sorted_rows, start=1):
        rev = rev_map.get(d.id)
        rec_b = rec_b_map.get(d.id)
        leaderboard.append(
            {
                "rank": rank,
                "discovery_id": d.id,
                "is_demo": d.is_demo,
                "product_name": d.product_name,
                "original_name": d.original_name,
                "country_of_origin": d.country_of_origin,
                "food_category": d.food_category,
                "popularity_score": round(float(d.popularity_score or 0.0), 1),
                "enjoyment_rating_5": d.enjoyment_rating_5,
                "enjoyment_score_100": d.enjoyment_score_100,
                "review_count_observed": d.review_count_observed,
                "rating_basis": d.rating_basis,
                "novelty_score": d.novelty_score,
                "trend_score": d.trend_score,
                "closest_recipe_title": d.closest_recipe_title or d.closest_culinary_archetype,
                "closest_recipe_url": d.closest_recipe_url,
                "closest_recipe_match_pct": d.closest_recipe_match_pct,
                "indonesian_similarity_pct": rec_b.similarity_to_original_pct if rec_b else None,
                "positive_highlights": json.loads(rev.positive_highlights_json) if rev else [],
                "negative_complaints": json.loads(rev.negative_complaints_json) if rev else [],
                "review_snippets": json.loads(rev.review_snippets_json) if rev else [],
            }
        )
    return leaderboard
