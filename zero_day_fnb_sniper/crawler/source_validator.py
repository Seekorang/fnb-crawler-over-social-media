"""
Source credibility scoring, Non-AI human authenticity gate, disguised advertisement detection,
and low-information rejection.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from zero_day_fnb_sniper.config import get_settings
from zero_day_fnb_sniper.crawler.authenticity_filter import (
    HUMAN_COMMUNITY_DOMAINS,
    HUMAN_TEST_KITCHEN_DOMAINS,
    assess_non_ai_authenticity,
)
from zero_day_fnb_sniper.discovery.source_discovery import (
    COMMUNITY_DOMAINS,
    PUBLICATION_DOMAINS,
    RESEARCH_DOMAINS,
    SOCIAL_DOMAINS,
    extract_domain,
)

_SPONSORED_PATTERNS = re.compile(
    r"(#ad\b|#sponsored\b|paid partnership|sponsored post|sponsored content|"
    r"advertorial|brought to you by|in partnership with|promo code|"
    r"유료광고|협찬|제품\s*제공|원고료|廣編|業配|合作邀約|PR記事|タイアップ|広告|"
    r"konten berbayar|iklan bersponsor)",
    re.IGNORECASE,
)

_UNSUPPORTED_MIRACLE_PATTERNS = re.compile(
    r"(miracle cure|cures cancer|guaranteed weight loss|100% fat melt|"
    r"detox toxins overnight|clinically proven to cure)",
    re.IGNORECASE,
)


@dataclass
class ValidationVerdict:
    accepted: bool
    credibility_score: float
    is_advertisement: bool
    rejection_reason: str = ""
    notes: str = ""
    is_ai_generated: bool = False
    authenticity_badge: str = "NON_AI_PUBLIC_WEB"
    human_author: str = ""


class SourceValidator:
    """Scores source trustworthiness and filters AI-generated content, disguised ads, and thin snippets."""

    def __init__(self, min_chars: int | None = None) -> None:
        settings = get_settings()
        self._explicit_min = min_chars is not None
        self.min_chars = min_chars if min_chars is not None else settings.min_content_chars

    def validate(
        self,
        url: str,
        title: str,
        text: str,
        source_category: str,
        has_published_date: bool = False,
        raw_html: str = "",
        creator_handle: str = "",
        views_count: int = 0,
        likes_count: int = 0,
        comments_count: int = 0,
    ) -> ValidationVerdict:
        combined = f"{title or ''} {text or ''}".strip()

        # 1. Strict Non-AI / Synthetic Media Gate
        auth = assess_non_ai_authenticity(
            url=url,
            title=title,
            text=text,
            raw_html=raw_html,
            creator_handle=creator_handle,
            views_count=views_count,
            likes_count=likes_count,
            comments_count=comments_count,
        )
        if auth.is_ai_generated:
            return ValidationVerdict(
                accepted=False,
                credibility_score=0.05,
                is_advertisement=False,
                rejection_reason=f"Rejected AI-generated/synthetic content: {auth.reason}",
                notes=auth.reason,
                is_ai_generated=True,
                authenticity_badge=auth.authenticity_badge,
            )

        if _SPONSORED_PATTERNS.search(combined):
            return ValidationVerdict(
                accepted=False,
                credibility_score=0.20,
                is_advertisement=True,
                rejection_reason="Disguised advertisement / paid sponsorship marker detected",
                notes="Filtered sponsored/advertorial post",
                authenticity_badge=auth.authenticity_badge,
                human_author=auth.human_author,
            )

        if _UNSUPPORTED_MIRACLE_PATTERNS.search(combined):
            return ValidationVerdict(
                accepted=False,
                credibility_score=0.15,
                is_advertisement=False,
                rejection_reason="Unsupported medical/miracle claim detected",
                notes="Filtered unsubstantiated functional claim",
                authenticity_badge=auth.authenticity_badge,
                human_author=auth.human_author,
            )

        effective_min = 65 if (source_category == "Social Media" and not self._explicit_min) else self.min_chars
        if len(combined) < effective_min:
            return ValidationVerdict(
                accepted=False,
                credibility_score=0.15,
                is_advertisement=False,
                rejection_reason=f"Low-information content ({len(combined)} < {effective_min} chars)",
                notes="Rejected thin snippet",
                authenticity_badge=auth.authenticity_badge,
                human_author=auth.human_author,
            )

        domain = extract_domain(url)
        base_score = 0.52
        notes: list[str] = [f"Authenticity={auth.authenticity_badge}"]

        if source_category == "Research Sources" or domain in RESEARCH_DOMAINS or domain.endswith(".edu"):
            base_score = 0.92
            notes.append("Peer-reviewed/research source")
        elif domain in PUBLICATION_DOMAINS or any(domain == d or domain.endswith(f".{d}") for d in HUMAN_TEST_KITCHEN_DOMAINS):
            base_score = 0.86
            notes.append("Verified human test kitchen / culinary publication")
        elif source_category == "Commercial Sources":
            base_score = 0.68
            notes.append("Primary brand/menu disclosure")
        elif source_category == "Food Communities" or domain in COMMUNITY_DOMAINS or any(domain == d or domain.endswith(f".{d}") for d in HUMAN_COMMUNITY_DOMAINS):
            base_score = 0.66
            notes.append("Verified human culinary community")
        elif source_category == "Social Media" or domain in SOCIAL_DOMAINS:
            base_score = 0.56 if auth.human_author else 0.48
            notes.append("Human creator social signal")

        if auth.human_author:
            base_score += 0.05
            notes.append(f"Author={auth.human_author}")
        if len(combined) >= 800:
            base_score += 0.05
            notes.append("Detailed textual evidence")
        if has_published_date:
            base_score += 0.04
            notes.append("Verified publication timestamp")

        score = round(min(0.98, max(0.1, base_score)), 2)
        return ValidationVerdict(
            accepted=True,
            credibility_score=score,
            is_advertisement=False,
            notes="; ".join(notes),
            is_ai_generated=False,
            authenticity_badge=auth.authenticity_badge,
            human_author=auth.human_author,
        )
