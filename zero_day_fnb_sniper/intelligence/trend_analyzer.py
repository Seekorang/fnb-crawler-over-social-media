"""
Trend potential analyzer (0-10).
Strictly distinguishes MEASURED SQLite observations (independent source counts,
geographic spread, publication/discovery timestamps) from AI-estimated adoption signals.
Never treats search hit volume as actual market demand and never fabricates engagement counts.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.database.models import Source, utc_now
from zero_day_fnb_sniper.discovery.source_discovery import extract_domain
from zero_day_fnb_sniper.intelligence.schemas import (
    DiscoveredFoodCandidate,
    TrendQualitativeSchema,
)
from zero_day_fnb_sniper.llm.client import LLMCallMeta, LLMProvider

logger = logging.getLogger(__name__)

TREND_SYSTEM_PROMPT = """You are a quantitative food trend analyst evaluating early-stage commercial diffusion.
CRITICAL RULES:
1. Do NOT invent engagement numbers (likes, views, shares) unless explicitly provided in the measured context.
2. Search hit counts do NOT equal verified consumer demand. Evaluate qualitative commercial adoption signals (e.g., specialty menu launches, multiple independent bakeries/roasteries experimenting, ingredient supplier uptake).
3. Classify `emerging_vs_established` honestly as one of:
   "Emerging", "Early Growth", "Mainstream/Established", "Uncertain"."""


@dataclass
class TrendAssessmentResult:
    trend_score: float
    independent_source_count: int
    mentions_24h: int
    mentions_7d: int
    mention_growth_rate: float | None
    countries_detected: list[str]
    geographic_spread_count: int
    verified_engagement: dict | None
    commercial_adoption_signals: list[str]
    emerging_vs_established: str
    measured_vs_estimated_summary: str
    evidence_urls: list[str]
    confidence_level: str


class TrendAnalyzer:
    """Computes evidence-backed trend scores combining SQLite measurements and AI qualitative signals."""

    def __init__(self, llm_client: LLMProvider) -> None:
        self.llm = llm_client

    def evaluate(
        self,
        session: Session,
        candidate: DiscoveredFoodCandidate,
        discovery_id: int | None = None,
        extra_source_urls: list[str] | None = None,
        verified_engagement: dict | None = None,
    ) -> tuple[TrendAssessmentResult, LLMCallMeta]:
        now = utc_now()
        cutoff_24h = now - timedelta(hours=24)
        cutoff_48h = now - timedelta(hours=48)
        cutoff_7d = now - timedelta(days=7)

        linked_sources: list[Source] = []
        if discovery_id is not None:
            linked_sources = list(
                session.scalars(select(Source).where(Source.discovery_id == discovery_id)).all()
            )

        urls = [candidate.original_source_url, *candidate.supporting_references, *(extra_source_urls or [])]
        urls.extend(s.url for s in linked_sources)
        clean_urls = list(dict.fromkeys(u for u in urls if u))
        domains = {extract_domain(u) for u in clean_urls if extract_domain(u)}
        independent_source_count = max(1, len(domains))

        countries = {
            c.strip()
            for c in [candidate.country_of_origin, *(s.country for s in linked_sources)]
            if c and c.strip().lower() != "unknown"
        }
        countries_list = sorted(countries) or [candidate.country_of_origin]
        geographic_spread_count = len(countries_list)

        if linked_sources:
            mentions_24h = sum(
                1 for s in linked_sources if (s.published_at or s.discovered_at) >= cutoff_24h
            )
            mentions_prev_24h = sum(
                1
                for s in linked_sources
                if cutoff_48h <= (s.published_at or s.discovered_at) < cutoff_24h
            )
            mentions_7d = sum(
                1 for s in linked_sources if (s.published_at or s.discovered_at) >= cutoff_7d
            )
            mentions_24h = max(1, mentions_24h)
            mentions_7d = max(mentions_24h, mentions_7d)
            growth_rate = (
                round((mentions_24h - mentions_prev_24h) / mentions_prev_24h, 3)
                if mentions_prev_24h > 0
                else None
            )
        else:
            mentions_24h = len(clean_urls)
            mentions_7d = len(clean_urls)
            growth_rate = None

        user_prompt = (
            f"Assess trend diffusion for:\n"
            f"Product: {candidate.product_name} ({candidate.original_name})\n"
            f"Category: {candidate.food_category.value}\n"
            f"Description: {candidate.description}\n"
            f"MEASURED Independent Domains Observed: {independent_source_count}\n"
            f"MEASURED Countries Observed: {', '.join(countries_list)}\n"
            f"MEASURED Mentions (24h / 7d): {mentions_24h} / {mentions_7d}\n"
            f"MEASURED Verifiable Engagement: {json.dumps(verified_engagement) if verified_engagement else 'Unavailable (do not fabricate)'}\n"
        )
        qual, meta = self.llm.complete_json(
            system_prompt=TREND_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_model=TrendQualitativeSchema,
        )

        # Deterministic measured score component (0-10) + AI momentum estimate
        source_component = min(10.0, 2.5 + 2.0 * independent_source_count)
        geo_component = min(10.0, 3.0 + 2.2 * geographic_spread_count)
        recency_component = min(10.0, 3.5 + 1.5 * mentions_24h)
        measured_component = 0.45 * source_component + 0.35 * geo_component + 0.20 * recency_component
        trend_score = round(
            min(10.0, max(0.0, 0.60 * measured_component + 0.40 * qual.estimated_momentum_score)),
            2,
        )

        growth_text = f"{growth_rate:+.1%}" if growth_rate is not None else "Unavailable (insufficient multi-day baseline)"
        summary = (
            f"[MEASURED] {independent_source_count} independent domain(s), {geographic_spread_count} country/countries "
            f"({', '.join(countries_list)}), {mentions_24h} mention(s) in 24h, growth={growth_text}, "
            f"engagement={'Verified' if verified_engagement else 'Unavailable'}. "
            f"[AI_ESTIMATED] Status={qual.emerging_vs_established}, momentum={qual.estimated_momentum_score:.1f}/10 — {qual.reasoning}"
        )

        return (
            TrendAssessmentResult(
                trend_score=trend_score,
                independent_source_count=independent_source_count,
                mentions_24h=mentions_24h,
                mentions_7d=mentions_7d,
                mention_growth_rate=growth_rate,
                countries_detected=countries_list,
                geographic_spread_count=geographic_spread_count,
                verified_engagement=verified_engagement,
                commercial_adoption_signals=qual.commercial_adoption_signals,
                emerging_vs_established=qual.emerging_vs_established,
                measured_vs_estimated_summary=summary,
                evidence_urls=clean_urls,
                confidence_level=qual.confidence_level,
            ),
            meta,
        )
