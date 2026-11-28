"""
Shared database query helpers for the Streamlit analytics dashboard.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.database.models import (
    CommercialEstimate,
    Discovery,
    ProcessingLog,
    Recipe,
    SearchHistory,
    Source,
    TrendMetric,
    utc_now,
)


@dataclass
class DashboardFilters:
    countries: list[str]
    categories: list[str]
    start_date: date | None
    end_date: date | None
    min_novelty: float
    min_trend: float
    min_commercial: float
    include_demo: bool
    include_rejected: bool


def load_discoveries_df(session: Session, filters: DashboardFilters) -> pd.DataFrame:
    """Query discoveries + commercial estimates into a clean Pandas DataFrame."""
    stmt = select(Discovery).order_by(Discovery.discovered_at.desc())
    if not filters.include_demo:
        stmt = stmt.where(Discovery.is_demo.is_(False))
    if not filters.include_rejected:
        stmt = stmt.where(Discovery.status != "rejected")

    rows = list(session.scalars(stmt).all())
    if not rows:
        return pd.DataFrame()

    comm_map = {
        c.discovery_id: c
        for c in session.scalars(select(CommercialEstimate)).all()
    }
    rec_b_map = {
        r.discovery_id: r
        for r in session.scalars(select(Recipe).where(Recipe.version_code == "VERSION_B")).all()
    }
    trend_map: dict[int, TrendMetric] = {}
    for tm in session.scalars(select(TrendMetric).order_by(TrendMetric.recorded_at.desc())).all():
        trend_map.setdefault(tm.discovery_id, tm)

    records: list[dict] = []
    for d in rows:
        if filters.countries and d.country_of_origin not in filters.countries:
            continue
        if filters.categories and d.food_category not in filters.categories:
            continue
        disc_date = d.discovered_at.date()
        if filters.start_date and disc_date < filters.start_date:
            continue
        if filters.end_date and disc_date > filters.end_date:
            continue
        if d.novelty_score < filters.min_novelty:
            continue
        if d.trend_score < filters.min_trend:
            continue
        if d.commercial_score < filters.min_commercial:
            continue

        comm = comm_map.get(d.id)
        rec_b = rec_b_map.get(d.id)
        tm = trend_map.get(d.id)
        records.append(
            {
                "id": d.id,
                "product_name": d.product_name,
                "original_name": d.original_name,
                "country_of_origin": d.country_of_origin,
                "geographic_tier": d.geographic_tier,
                "food_category": d.food_category,
                "description": d.description,
                "base_component": d.base_component,
                "flavor_summary": d.flavor_summary,
                "texture_summary": d.texture_summary,
                "technique_summary": d.technique_summary,
                "novelty_score": float(d.novelty_score),
                "trend_score": float(d.trend_score),
                "commercial_score": float(d.commercial_score),
                "opportunity_score": float(d.opportunity_score),
                "popularity_score": float(d.popularity_score or 0.0),
                "enjoyment_rating_5": d.enjoyment_rating_5,
                "enjoyment_score_100": d.enjoyment_score_100,
                "review_count_observed": int(d.review_count_observed or 0),
                "rating_basis": d.rating_basis,
                "closest_recipe_title": d.closest_recipe_title or d.closest_culinary_archetype,
                "closest_recipe_url": d.closest_recipe_url,
                "closest_recipe_match_pct": float(d.closest_recipe_match_pct or 0.0),
                "closest_culinary_archetype": d.closest_culinary_archetype,
                "indonesian_similarity_pct": rec_b.similarity_to_original_pct if rec_b else None,
                "status": d.status,
                "is_demo": bool(d.is_demo),
                "data_badge": "[DEMO]" if d.is_demo else "LIVE",
                "validation_status": d.validation_status,
                "confidence_level": d.confidence_level,
                "original_source_url": d.original_source_url,
                "published_at": d.published_at,
                "discovered_at": d.discovered_at,
                "last_seen_at": d.last_seen_at,
                "emerging_vs_established": tm.emerging_vs_established if tm else "Uncertain",
                "independent_source_count": tm.independent_source_count if tm else 1,
                "ingredient_cost_idr": comm.ingredient_cost_per_portion_idr if comm else None,
                "selling_price_idr": comm.suggested_selling_price_idr if comm else None,
                "gross_margin_pct": comm.gross_margin_pct if comm else None,
                "pricing_status": comm.pricing_verification_status if comm else "UNVERIFIED",
                "production_difficulty": comm.production_difficulty if comm else None,
                "main_ingredients": json.loads(d.main_ingredients_json or "[]"),
            }
        )

    return pd.DataFrame(records)


def load_sources_df(session: Session, include_demo: bool) -> pd.DataFrame:
    stmt = select(Source).order_by(Source.discovered_at.desc())
    if not include_demo:
        stmt = stmt.where(Source.is_demo.is_(False))
    rows = list(session.scalars(stmt).all())
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "id": s.id,
                "discovery_id": s.discovery_id,
                "badge": "[DEMO]" if s.is_demo else "LIVE",
                "title": s.title,
                "url": s.url,
                "domain": s.domain,
                "country": s.country,
                "language": s.language,
                "source_category": s.source_category,
                "credibility_score": s.credibility_score,
                "extraction_status": s.extraction_status,
                "is_advertisement": s.is_advertisement,
                "robots_allowed": s.robots_allowed,
                "published_at": s.published_at.strftime("%Y-%m-%d") if s.published_at else "Undocumented",
                "discovered_at": s.discovered_at.strftime("%Y-%m-%d %H:%M"),
            }
            for s in rows
        ]
    )


def load_logs_df(session: Session, limit: int = 100) -> pd.DataFrame:
    rows = list(
        session.scalars(
            select(ProcessingLog).order_by(ProcessingLog.created_at.desc()).limit(limit)
        ).all()
    )
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "time": r.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                "run_id": r.run_id,
                "stage": r.phase_stage,
                "status": r.status,
                "provider": r.provider,
                "model": r.model_used,
                "tokens": r.prompt_tokens + r.completion_tokens,
                "cost_usd": r.estimated_cost_usd,
                "detail": r.detail_message,
            }
            for r in rows
        ]
    )
