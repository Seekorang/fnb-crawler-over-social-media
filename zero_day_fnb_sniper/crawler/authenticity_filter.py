"""
Non-AI Content Authenticity Gate & Human Provenance Verifier (`authenticity_filter.py`).

Ensures ZERO-DAY F&B SNIPER 2.0 crawls genuine human-authored F&B content and recipes while
rejecting AI-generated images/videos, synthetic media, and faceless AI recipe content farms:
  1. Explicit AI / Synthetic Media Detection:
     - Social platform AI disclosures (`AI-modified` on Pinterest, `aigcLabelType` on TikTok,
       `isSyntheticMedia` on YouTube, `Created with AI` / `Made with AI` on IG/Meta).
     - IPTC / C2PA / Schema.org synthetic media URIs (`trainedAlgorithmicMedia`, `algorithmicMedia`).
     - Generative AI hashtags & prompt artifacts (`#aigenerated`, `#aifood`, `#midjourney`,
       `#dalle`, `#stablediffusion`, `#sora`, `#runwayml`, `#klingai`, `--ar 9:16 --v 6`).
  2. AI Recipe Content-Farm & Faceless Slop Detection:
     - Multi-phrase LLM-slop clichés (`"in the realm of"`, `"symphony of flavors"`,
       `"tantalize your taste buds"`, `"whether you're a seasoned chef"`) lacking human authorship.
     - Anonymous zero-engagement clickbait Pinterest AI pins (`"Irresistible ... Delightful ..."`).
  3. Positive Non-AI Human Provenance Verification:
     - Extracts `Schema.org` `Person` author names from JSON-LD (`author.name`).
     - Recognizes verified human culinary test kitchens, chef blogs, specialty coffee journalism,
       and real-human cooking communities (Reddit, Cookpad, Serious Eats, King Arthur Baking,
       Just One Cookbook, Maangchi, RecipeTin Eats, Sally's Baking Addiction, Sprudge, Eater).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from bs4 import BeautifulSoup

# Verified Non-AI Human Test Kitchens, Chef Publications & Real-Person Communities
HUMAN_TEST_KITCHEN_DOMAINS: set[str] = {
    "seriouseats.com",
    "kingarthurbaking.com",
    "justonecookbook.com",
    "maangchi.com",
    "recipetineats.com",
    "sallysbakingaddiction.com",
    "bonappetit.com",
    "saveur.com",
    "food52.com",
    "smittenkitchen.com",
    "thewoksoflife.com",
    "koreanbapsang.com",
    "omnivorescookbook.com",
    "hot-thai-kitchen.com",
    "rasamalaysia.com",
    "loveandlemons.com",
    "minimalistbaker.com",
    "nytcooking.com",
    "cooking.nytimes.com",
    "bbcgoodfood.com",
    "delicious.com.au",
    "gourmettraveller.com.au",
    "sprudge.com",
    "dailycoffeenews.com",
    "perfectdailygrind.com",
    "eater.com",
    "timeout.com",
    "sethlui.com",
    "danielfooddiary.com",
    "ladyironchef.com",
    "manual.co.id",
    "pergikuliner.com",
    "tabelog.com",
}

HUMAN_COMMUNITY_DOMAINS: set[str] = {
    "reddit.com",
    "old.reddit.com",
    "cookpad.com",
    "10000recipe.com",
    "icook.tw",
    "xiachufang.com",
    "blog.naver.com",
    "m.blog.naver.com",
    "dcard.tw",
    "burpple.com",
}

# Strict word-bounded patterns so words like "chai", "thai", "dairy", "grain" NEVER false-trigger!
_EXPLICIT_AI_TEXT_PATTERNS = re.compile(
    r"(?:"
    r"#(?:ai|aiart|aifood|aifoodphotography|airecipe|airecipes|aigenerated|aimodified|"
    r"midjourney|midjourneyart|dalle|dalle3|stablediffusion|sora|soraai|runwayml|"
    r"klingai|leonardoai|fluxai|chatgptrecipe|aibaking)\b|"
    r"\b(?:ai[-\s]generated|ai[-\s]modified|modified\s+with\s+ai|created\s+with\s+ai|"
    r"made\s+with\s+ai|generated\s+(?:by|with|using)\s+ai|imagined\s+with\s+ai|"
    r"ai[-\s]created\s+(?:image|video|recipe|food)|creator\s+labeled\s+as\s+ai|"
    r"synthetic\s+media|generated\s+by\s+midjourney|generated\s+by\s+chatgpt)\b|"
    r"--ar\s+\d+:\d+\s+--v\s+\d"
    r")",
    re.IGNORECASE,
)

_HTML_SYNTHETIC_MEDIA_MARKERS = re.compile(
    r"(?:"
    r'"aigcLabelType"\s*:\s*[12]|'
    r'"isAiGenerated"\s*:\s*true|'
    r'"ai_generated"\s*:\s*true|'
    r'"isSyntheticMedia"\s*:\s*true|'
    r'"aigc_info"\s*:\s*\{\s*"aigc_label_type"\s*:\s*[12]|'
    r"trainedAlgorithmicMedia|"
    r"compositeSynthetic|"
    r">\s*AI-modified\s*<|"
    r'"aiModified"\s*:\s*true'
    r")",
    re.IGNORECASE,
)

_AI_DOMAIN_PATTERNS = re.compile(
    r"(?:airecipe|ai-recipe|aifood|chef-gpt|chatgptrecipe|botkitchen|autochef|generatedrecipes)",
    re.IGNORECASE,
)

_AI_SLOP_PHRASES: tuple[str, ...] = (
    "in the realm of culinary",
    "symphony of flavors",
    "tantalize your taste buds",
    "tantalizing your taste buds",
    "whether you're a seasoned chef or",
    "elevate your culinary journey",
    "culinary masterpiece that effortlessly",
    "embark on a flavorful journey",
    "delightful crunch that will leave you craving",
    "harmonious blend of textures that dances",
)

_ANON_PINTEREST_AI_TITLE_RE = re.compile(
    r"\b(?:irresistible|mouthwatering|heavenly|dreamy|ultimate|magical)\b.*\b(?:delightful|perfection|bliss|heaven|dream)\b",
    re.IGNORECASE,
)

_CONCRETE_KITCHEN_EVIDENCE_RE = re.compile(
    r"\b(?:\d+(?:\.\d+)?\s*(?:g|kg|ml|oz|tbsp|tsp|cups?)\b|\d{2,3}\s*°?\s*[CF]\b|\d+\s*(?:mins?|minutes?|hours?|seconds?)\b)",
    re.IGNORECASE,
)


@dataclass
class AuthenticityAssessment:
    is_ai_generated: bool
    human_authenticity_score: float
    authenticity_badge: str
    human_author: str = ""
    reason: str = ""


def _clean_host(url: str) -> str:
    host = (urlparse(url or "").netloc or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _matches_domain_set(host: str, domain_set: set[str]) -> bool:
    if not host:
        return False
    return any(host == d or host.endswith(f".{d}") for d in domain_set)


def _walk_person_authors(node: Any) -> list[str]:
    authors: list[str] = []
    if isinstance(node, dict):
        auth = node.get("author") or node.get("creator")
        if isinstance(auth, dict):
            a_type = str(auth.get("@type") or "").lower()
            a_name = str(auth.get("name") or "").strip()
            if a_name and (a_type in ("person", "") and "ai" not in a_name.lower()):
                authors.append(a_name)
        elif isinstance(auth, list):
            for item in auth:
                if isinstance(item, dict):
                    a_type = str(item.get("@type") or "").lower()
                    a_name = str(item.get("name") or "").strip()
                    if a_name and a_type in ("person", ""):
                        authors.append(a_name)
                elif isinstance(item, str) and item.strip():
                    authors.append(item.strip())
        for v in node.values():
            if isinstance(v, (dict, list)):
                authors.extend(_walk_person_authors(v))
    elif isinstance(node, list):
        for item in node:
            authors.extend(_walk_person_authors(item))
    return authors


def extract_human_author_from_html(html: str) -> str:
    """Extract verified human `Person` author name from JSON-LD or standard article meta tags."""
    if not html:
        return ""
    if "ld+json" in html.lower() or "<meta" in html.lower():
        try:
            soup = BeautifulSoup(html, "lxml")
            for tag in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
                raw = (tag.string or tag.get_text() or "").strip()
                if not raw:
                    continue
                try:
                    payload = json.loads(raw)
                except Exception:
                    continue
                names = _walk_person_authors(payload)
                for nm in names:
                    if 2 <= len(nm) <= 60 and not _AI_DOMAIN_PATTERNS.search(nm):
                        return nm

            meta_author = soup.find("meta", attrs={"name": re.compile(r"^(?:author|byl)$", re.I)})
            if meta_author and meta_author.get("content"):
                cand = str(meta_author["content"]).strip()
                if 2 <= len(cand) <= 60 and "admin" not in cand.lower() and "ai" not in cand.lower().split():
                    return cand
        except Exception:
            pass
    return ""


def assess_non_ai_authenticity(
    url: str,
    title: str = "",
    text: str = "",
    raw_html: str = "",
    creator_handle: str = "",
    views_count: int = 0,
    likes_count: int = 0,
    comments_count: int = 0,
) -> AuthenticityAssessment:
    """
    Evaluate whether a crawled social post or web page is genuine Non-AI human content.
    Returns `AuthenticityAssessment` with `is_ai_generated=True` whenever synthetic/AI markers
    or faceless AI-slop farm patterns are detected.
    """
    host = _clean_host(url)
    combined_text = f"{title or ''}\n{text or ''}"

    # 1. Hard Domain Check for AI-Generated Recipe Farms
    if _AI_DOMAIN_PATTERNS.search(host):
        return AuthenticityAssessment(
            is_ai_generated=True,
            human_authenticity_score=0.05,
            authenticity_badge="REJECTED_AI_SYNTHETIC",
            reason=f"AI-generated content domain pattern detected ({host})",
        )

    # 2. Explicit AI / Synthetic Media Hashtags or Disclosures in Title/Caption/Body
    m_text = _EXPLICIT_AI_TEXT_PATTERNS.search(combined_text)
    if m_text:
        return AuthenticityAssessment(
            is_ai_generated=True,
            human_authenticity_score=0.05,
            authenticity_badge="REJECTED_AI_SYNTHETIC",
            reason=f"Explicit AI/synthetic disclosure detected ({m_text.group(0).strip()})",
        )

    # 3. Platform HTML / JSON-LD / IPTC Synthetic Media Metadata Markers
    if raw_html:
        m_html = _HTML_SYNTHETIC_MEDIA_MARKERS.search(raw_html)
        if m_html:
            return AuthenticityAssessment(
                is_ai_generated=True,
                human_authenticity_score=0.05,
                authenticity_badge="REJECTED_AI_SYNTHETIC",
                reason=f"Platform synthetic/AI metadata label detected ({m_html.group(0)[:40]})",
            )

    human_author = (creator_handle or "").strip() or extract_human_author_from_html(raw_html)
    is_test_kitchen = _matches_domain_set(host, HUMAN_TEST_KITCHEN_DOMAINS)
    is_community = _matches_domain_set(host, HUMAN_COMMUNITY_DOMAINS)
    total_engagement = int(views_count or 0) + int(likes_count or 0) + int(comments_count or 0)

    # 4. Faceless AI Slop Cliché Density Check
    low_body = combined_text.lower()
    slop_hits = [p for p in _AI_SLOP_PHRASES if p in low_body]
    if len(slop_hits) >= 2 and not is_test_kitchen and total_engagement == 0:
        return AuthenticityAssessment(
            is_ai_generated=True,
            human_authenticity_score=0.12,
            authenticity_badge="REJECTED_AI_SYNTHETIC",
            reason=f"Faceless AI-slop phrasing detected ({slop_hits[0]})",
        )

    # 5. Anonymous Zero-Engagement AI Pinterest Spam Pin Check
    if "pinterest.com" in host and not human_author and total_engagement == 0:
        if _ANON_PINTEREST_AI_TITLE_RE.search(title or "") or len(slop_hits) >= 1:
            return AuthenticityAssessment(
                is_ai_generated=True,
                human_authenticity_score=0.15,
                authenticity_badge="REJECTED_AI_SYNTHETIC",
                reason="Unattributed Pinterest clickbait pin matching AI-generated food pin pattern",
            )

    # 6. Score Positive Non-AI Human Provenance Signals
    score = 0.58
    reasons: list[str] = []

    if is_test_kitchen:
        score += 0.28
        reasons.append("Verified human test kitchen / culinary publication")
    elif is_community:
        score += 0.22
        reasons.append("Real-person culinary community discussion")

    if human_author:
        score += 0.14
        reasons.append(f"Attributed human creator/author ({human_author})")

    if total_engagement >= 100:
        score += 0.10
        reasons.append("Verified human audience engagement")
    elif total_engagement > 0:
        score += 0.05
        reasons.append("Measured public interaction")

    kitchen_matches = len(_CONCRETE_KITCHEN_EVIDENCE_RE.findall(combined_text))
    if kitchen_matches >= 3:
        score += 0.08
        reasons.append("Bench-tested metric weights/temperatures")

    final_score = round(min(0.99, max(0.35, score)), 2)

    if is_test_kitchen:
        badge = "HUMAN_TEST_KITCHEN"
    elif is_community:
        badge = "HUMAN_COMMUNITY_VERIFIED"
    elif human_author and total_engagement > 0:
        badge = "HUMAN_CREATOR_VERIFIED"
    elif human_author:
        badge = "HUMAN_AUTHOR_ATTRIBUTED"
    else:
        badge = "NON_AI_PUBLIC_WEB"

    return AuthenticityAssessment(
        is_ai_generated=False,
        human_authenticity_score=final_score,
        authenticity_badge=badge,
        human_author=human_author,
        reason="; ".join(reasons) if reasons else "No synthetic/AI markers detected",
    )
