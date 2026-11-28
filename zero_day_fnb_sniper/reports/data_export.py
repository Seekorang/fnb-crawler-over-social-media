"""
CSV and JSON data exporters for discoveries, sensory profiles, recipes,
commercial estimates, and source citations.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.crawler.authenticity_filter import assess_non_ai_authenticity
from zero_day_fnb_sniper.database.models import (
    CommercialEstimate,
    Discovery,
    HumanTastingResult,
    PopularityReview,
    Recipe,
    RecipeIngredient,
    SensoryProfile,
    Source,
    TrendMetric,
)
from zero_day_fnb_sniper.discovery.social_deep_discovery import (
    detect_social_platform,
    is_social_media_platform,
)
from zero_day_fnb_sniper.discovery.source_discovery import extract_domain

BEVERAGE_CATEGORIES = {
    "Coffee and espresso",
    "Non-coffee beverages",
    "Tea and matcha",
}


def classify_macro_division(food_category: str, product_name: str = "") -> str:
    """
    Separate every discovery cleanly into either:
      - 'MINUMAN' (Beverages, Specialty Coffee, Matcha, Tea, Sodas/Syrups)
      - 'MAKANAN' (Food, Bakery, Pastries, Cakes, Desserts, Savory & Street Food)
    """
    cat = (food_category or "").strip()
    p_low = (product_name or "").lower()
    solid_override = ("cake", "cheesecake", "croissant", "cookie", "tart", "mochi", "tiramisu", "bread", "chicken", "pastry", "bingsu", "gelato", "pudding")
    if any(sw in p_low for sw in solid_override) and not any(bw in p_low for bw in ("latte", "drink", "fizz", "tonic", "coffee", "espresso", "smoothie", "tea")):
        return "MAKANAN"
    if cat in BEVERAGE_CATEGORIES:
        return "MINUMAN"
    if any(bw in p_low for bw in ("latte", "espresso", "einspanner", "einspänner", "cold brew", "fizz", "tonic", "smoothie", "syrup", "drink", "beverage", "milk tea")):
        return "MINUMAN"
    return "MAKANAN"


def fetch_all_crawled_sources(session: Session, include_demo: bool = False) -> list[dict]:
    """
    Fetch the COMPLETE historical & current crawled URL registry from SQLite `sources`,
    including seed pages, multi-hop child pages, recipe references, review pages, and
    audited/filtered URLs so every previously crawled link is verifiable.
    """
    stmt = select(Source).order_by(Source.last_seen_at.desc(), Source.id.desc())
    if not include_demo:
        stmt = stmt.where(Source.is_demo.is_(False))
    rows = list(session.scalars(stmt).all())

    disc_names: dict[int, str] = {
        d.id: d.product_name for d in session.scalars(select(Discovery)).all()
    }

    out: list[dict] = []
    for s in rows:
        auth_eval = assess_non_ai_authenticity(
            url=s.url,
            title=s.title or "",
            text=(s.raw_content or "")[:2000],
            creator_handle=getattr(s, "creator_handle", "") or "",
            views_count=int(getattr(s, "views_count", 0) or 0),
            likes_count=int(getattr(s, "likes_count", 0) or 0),
            comments_count=int(s.comments_extracted_count or 0),
        )
        badge = (
            "REJECTED_AI_SYNTHETIC"
            if (s.extraction_status or "") == "rejected_ai_content" or auth_eval.is_ai_generated
            else auth_eval.authenticity_badge
        )
        out.append(
            {
                "id": s.id,
                "discovery_id": s.discovery_id,
                "linked_product_name": disc_names.get(s.discovery_id, "") if s.discovery_id else "",
                "url": s.url,
                "canonical_url": s.canonical_url,
                "title": s.title or s.url,
                "domain": s.domain or extract_domain(s.url),
                "social_platform": s.social_platform or detect_social_platform(s.url),
                "authenticity_badge": badge,
                "human_authenticity_score": auth_eval.human_authenticity_score,
                "crawl_depth": int(s.crawl_depth or 0),
                "parent_url": s.parent_url or "",
                "country": s.country or "Global",
                "language": s.language or "en",
                "source_category": s.source_category or "Food Publications",
                "credibility_score": float(s.credibility_score or 0.0),
                "extraction_status": s.extraction_status or "crawled",
                "robots_allowed": bool(s.robots_allowed),
                "comments_extracted_count": int(s.comments_extracted_count or 0),
                "views_count": int(getattr(s, "views_count", 0) or 0),
                "likes_count": int(getattr(s, "likes_count", 0) or 0),
                "shares_count": int(getattr(s, "shares_count", 0) or 0),
                "saves_count": int(getattr(s, "saves_count", 0) or 0),
                "engagement_rate_pct": getattr(s, "engagement_rate_pct", None),
                "creator_handle": getattr(s, "creator_handle", "") or "",
                "is_demo": bool(s.is_demo),
                "published_at": s.published_at.isoformat() if s.published_at else None,
                "discovered_at": s.discovered_at.isoformat() if s.discovered_at else "",
                "last_seen_at": s.last_seen_at.isoformat() if s.last_seen_at else "",
            }
        )
    return out


def _fetch_discoveries(session: Session, discovery_ids: Sequence[int] | None = None) -> list[Discovery]:
    stmt = select(Discovery).order_by(Discovery.discovered_at.desc())
    if discovery_ids:
        stmt = stmt.where(Discovery.id.in_(list(discovery_ids)))
    return list(session.scalars(stmt).all())


def build_export_records(session: Session, discovery_ids: Sequence[int] | None = None) -> list[dict]:
    """Assemble nested, evidence-traceable export dictionaries for filtered discoveries."""
    discoveries = _fetch_discoveries(session, discovery_ids)
    records: list[dict] = []

    for d in discoveries:
        sensory = session.scalar(select(SensoryProfile).where(SensoryProfile.discovery_id == d.id))
        comm = session.scalar(select(CommercialEstimate).where(CommercialEstimate.discovery_id == d.id))
        pop_rev = session.scalar(select(PopularityReview).where(PopularityReview.discovery_id == d.id))
        trend_m = session.scalar(
            select(TrendMetric).where(TrendMetric.discovery_id == d.id).order_by(TrendMetric.recorded_at.desc())
        )
        human_t = session.scalar(
            select(HumanTastingResult)
            .where(HumanTastingResult.discovery_id == d.id)
            .order_by(HumanTastingResult.tested_at.desc())
        )
        recipes = list(session.scalars(select(Recipe).where(Recipe.discovery_id == d.id)).all())
        sources = list(session.scalars(select(Source).where(Source.discovery_id == d.id)).all())

        recipe_blocks = []
        for rec in recipes:
            ing_rows = list(
                session.scalars(
                    select(RecipeIngredient).where(RecipeIngredient.recipe_id == rec.id)
                ).all()
            )
            recipe_blocks.append(
                {
                    "version_code": rec.version_code,
                    "version_name": rec.version_name,
                    "product_overview": rec.product_overview,
                    "equipment": json.loads(rec.equipment_json or "[]"),
                    "sop_steps": json.loads(rec.sop_steps_json or "[]"),
                    "cooking_temp_c": rec.cooking_temp_c,
                    "cooking_duration_min": rec.cooking_duration_min,
                    "assembly_instructions": rec.assembly_instructions,
                    "expected_yield": rec.expected_yield,
                    "portion_size_g_or_ml": rec.portion_size_g_or_ml,
                    "estimated_portion_cost_idr": rec.estimated_portion_cost_idr,
                    "indonesian_substitutions": json.loads(rec.indonesian_substitutions_json or "[]"),
                    "formulation_improvements": json.loads(rec.formulation_improvements_json or "[]"),
                    "storage_food_safety": rec.storage_food_safety,
                    "reconstruction_rationale": rec.reconstruction_rationale,
                    "ingredient_differences": json.loads(rec.ingredient_differences_json or "[]"),
                    "expected_sensory_differences": rec.expected_sensory_differences,
                    "production_complexity": rec.production_complexity,
                    "advantages": json.loads(rec.advantages_json or "[]"),
                    "disadvantages": json.loads(rec.disadvantages_json or "[]"),
                    "independent_source_count": rec.independent_source_count,
                    "similarity_to_original_pct": rec.similarity_to_original_pct,
                    "similarity_breakdown": json.loads(rec.similarity_breakdown_json or "{}"),
                    "line_mapping": json.loads(rec.line_mapping_json or "[]"),
                    "validation_status": rec.validation_status,
                    "reference_urls": json.loads(rec.reference_urls_json or "[]"),
                    "ingredients": [
                        {
                            "name": i.ingredient_name,
                            "original_measure_text": i.original_measure_text,
                            "quantity": i.quantity_value,
                            "unit": i.unit,
                            "percentage": i.percentage_of_total,
                            "role": i.role,
                            "is_estimated": i.is_estimated,
                            "estimation_note": i.estimation_note,
                            "estimated_cost_idr": i.estimated_cost_idr,
                            "price_verified": i.price_verified,
                        }
                        for i in ing_rows
                    ],
                }
            )

        supporting_refs = json.loads(d.supporting_references_json or "[]")
        evidence_urls = json.loads(d.evidence_urls_json or "[]")

        # Build comprehensive deduplicated list of ALL verified crawled links backing this discovery
        verified_crawl_links: list[dict] = []
        seen_v_urls: set[str] = set()

        def _add_vlink(
            u: str | None,
            role: str,
            title_txt: str = "",
            plat: str = "",
            depth: int = 0,
            status_txt: str = "verified",
            ts_txt: str = "",
            parent_u: str = "",
            views: int = 0,
            likes: int = 0,
            comments: int = 0,
            shares: int = 0,
            saves: int = 0,
            er_pct: float | None = None,
            handle: str = "",
        ) -> None:
            cu = (u or "").strip()
            if not cu.startswith(("http://", "https://")) or cu in seen_v_urls:
                return
            seen_v_urls.add(cu)
            verified_crawl_links.append(
                {
                    "url": cu,
                    "role": role,
                    "title": title_txt or cu,
                    "domain": extract_domain(cu),
                    "social_platform": plat or detect_social_platform(cu),
                    "crawl_depth": depth,
                    "parent_url": parent_u,
                    "extraction_status": status_txt,
                    "timestamp": ts_txt or d.discovered_at.isoformat(),
                    "views_count": views,
                    "likes_count": likes,
                    "comments_count": comments,
                    "shares_count": shares,
                    "saves_count": saves,
                    "engagement_rate_pct": er_pct,
                    "creator_handle": handle,
                }
            )

        # Add Rich Source Rows FIRST so their measured engagement counts are preserved!
        for s in sources:
            s_role = (
                "Primary Social/Discovery Post"
                if s.url == d.original_source_url
                else (
                    "Recipe Reference Crawled"
                    if "recipe" in (s.extraction_status or "")
                    else (
                        "Customer Review Crawled"
                        if "review" in (s.extraction_status or "")
                        else ("Multi-Hop Child Page" if int(s.crawl_depth or 0) >= 1 else "Crawled Social/Web Post")
                    )
                )
            )
            _add_vlink(
                s.url,
                s_role,
                s.title,
                s.social_platform,
                int(s.crawl_depth or 0),
                s.extraction_status,
                s.last_seen_at.isoformat() if s.last_seen_at else "",
                s.parent_url or "",
                views=int(getattr(s, "views_count", 0) or 0),
                likes=int(getattr(s, "likes_count", 0) or 0),
                comments=int(s.comments_extracted_count or 0),
                shares=int(getattr(s, "shares_count", 0) or 0),
                saves=int(getattr(s, "saves_count", 0) or 0),
                er_pct=getattr(s, "engagement_rate_pct", None),
                handle=getattr(s, "creator_handle", "") or "",
            )
        _add_vlink(d.original_source_url, "Primary Discovery Source", d.product_name, depth=0, status_txt="accepted")
        if d.closest_recipe_url:
            _add_vlink(d.closest_recipe_url, "Closest Reference Recipe", d.closest_recipe_title or "", depth=1)
        for rb in recipe_blocks:
            for r_url in rb.get("reference_urls") or []:
                _add_vlink(r_url, "Recipe Reconstruction Source", rb.get("version_name", ""), depth=1)
        if pop_rev:
            for sn in json.loads(pop_rev.review_snippets_json or "[]"):
                _add_vlink(sn.get("source_url"), "Customer Review Quote Source", sn.get("quote", "")[:80], depth=1)
        for sup_u in [*supporting_refs, *evidence_urls]:
            _add_vlink(sup_u, "Supporting Crawled Evidence", depth=1)

        macro_div = classify_macro_division(d.food_category, d.product_name)
        tot_v = int(getattr(pop_rev, "total_views", 0) or 0) if pop_rev else sum(x["views_count"] for x in verified_crawl_links)
        tot_l = int(getattr(pop_rev, "total_likes", 0) or 0) if pop_rev else sum(x["likes_count"] for x in verified_crawl_links)
        tot_c = int(getattr(pop_rev, "total_comments", 0) or 0) if pop_rev else sum(x["comments_count"] for x in verified_crawl_links)
        tot_sh = int(getattr(pop_rev, "total_shares", 0) or 0) if pop_rev else sum(x["shares_count"] for x in verified_crawl_links)
        tot_sv = int(getattr(pop_rev, "total_saves", 0) or 0) if pop_rev else sum(x["saves_count"] for x in verified_crawl_links)
        soc_cnt = int(getattr(pop_rev, "social_posts_count", 0) or 0) if pop_rev else sum(
            1 for x in verified_crawl_links if is_social_media_platform(x["social_platform"])
        )
        avg_er = getattr(pop_rev, "avg_engagement_rate_pct", None) if pop_rev else None
        plat_map = json.loads(getattr(pop_rev, "platforms_breakdown_json", "{}") or "{}") if pop_rev else {}

        records.append(
            {
                "id": d.id,
                "is_demo": d.is_demo,
                "data_label": "DEMONSTRATION_DATA" if d.is_demo else "LIVE_DISCOVERY",
                "macro_division": macro_div,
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
                "novelty_score": d.novelty_score,
                "trend_score": d.trend_score,
                "commercial_score": d.commercial_score,
                "opportunity_score": d.opportunity_score,
                "popularity_score": d.popularity_score,
                "enjoyment_rating_5": d.enjoyment_rating_5,
                "enjoyment_score_100": d.enjoyment_score_100,
                "review_count_observed": d.review_count_observed,
                "rating_basis": d.rating_basis,
                "closest_recipe_title": d.closest_recipe_title or d.closest_culinary_archetype,
                "closest_recipe_url": d.closest_recipe_url,
                "closest_recipe_match_pct": d.closest_recipe_match_pct,
                "closest_culinary_archetype": d.closest_culinary_archetype,
                "status": d.status,
                "validation_status": d.validation_status,
                "confidence_level": d.confidence_level,
                "original_source_url": d.original_source_url,
                "published_at": d.published_at.isoformat() if d.published_at else None,
                "discovered_at": d.discovered_at.isoformat(),
                "last_seen_at": d.last_seen_at.isoformat(),
                "supporting_references": supporting_refs,
                "verified_crawl_links": verified_crawl_links,
                "social_engagement": {
                    "total_views": tot_v,
                    "total_likes": tot_l,
                    "total_comments": tot_c,
                    "total_shares": tot_sh,
                    "total_saves": tot_sv,
                    "avg_engagement_rate_pct": avg_er,
                    "social_posts_count": soc_cnt,
                    "platforms_breakdown": plat_map,
                },
                "sources": [
                    {
                        "url": s.url,
                        "title": s.title,
                        "domain": s.domain,
                        "social_platform": s.social_platform,
                        "crawl_depth": s.crawl_depth,
                        "parent_url": s.parent_url,
                        "comments_extracted_count": s.comments_extracted_count,
                        "source_category": s.source_category,
                        "credibility_score": s.credibility_score,
                        "extraction_status": s.extraction_status,
                    }
                    for s in sources
                ],
                "popularity_review": (
                    {
                        "popularity_score": pop_rev.popularity_score,
                        "enjoyment_rating_5": pop_rev.enjoyment_rating_5,
                        "enjoyment_score_100": pop_rev.enjoyment_score_100,
                        "measured_web_rating_5": pop_rev.measured_web_rating_5,
                        "review_count_observed": pop_rev.review_count_observed,
                        "independent_sources_count": pop_rev.independent_sources_count,
                        "reddit_upvotes": pop_rev.reddit_upvotes,
                        "positive_highlights": json.loads(pop_rev.positive_highlights_json or "[]"),
                        "negative_complaints": json.loads(pop_rev.negative_complaints_json or "[]"),
                        "review_snippets": json.loads(pop_rev.review_snippets_json or "[]"),
                        "rating_basis": pop_rev.rating_basis,
                    }
                    if pop_rev
                    else None
                ),
                "trend_detail": (
                    {
                        "emerging_vs_established": trend_m.emerging_vs_established,
                        "independent_source_count": trend_m.independent_source_count,
                        "mentions_24h": trend_m.mentions_24h,
                        "mentions_7d": trend_m.mentions_7d,
                        "countries_detected": json.loads(trend_m.countries_detected_json or "[]"),
                        "measured_vs_estimated_summary": trend_m.measured_vs_estimated_summary,
                    }
                    if trend_m
                    else None
                ),
                "sensory_profile": (
                    {
                        "validation_status": sensory.validation_status,
                        "synergy_explanation": sensory.synergy_explanation,
                        "dominant_flavor_ingredient": sensory.dominant_flavor_ingredient,
                        "balancing_ingredient": sensory.balancing_ingredient,
                        "aroma_ingredient": sensory.aroma_ingredient,
                        "texture_ingredient": sensory.texture_ingredient,
                        "dimensions": json.loads(sensory.dimensions_json or "{}"),
                        "human_tasting_scores": (
                            json.loads(human_t.dimensions_scores_json or "{}") if human_t else None
                        ),
                    }
                    if sensory
                    else None
                ),
                "recipes": recipe_blocks,
                "commercial_estimate": (
                    {
                        "ingredient_cost_per_portion_idr": comm.ingredient_cost_per_portion_idr,
                        "production_overhead_idr": comm.production_overhead_idr,
                        "total_production_cost_idr": comm.total_production_cost_idr,
                        "suggested_selling_price_idr": comm.suggested_selling_price_idr,
                        "gross_profit_per_portion_idr": comm.gross_profit_per_portion_idr,
                        "gross_margin_pct": comm.gross_margin_pct,
                        "unverified_ingredient_count": comm.unverified_ingredient_count,
                        "pricing_verification_status": comm.pricing_verification_status,
                        "production_difficulty": comm.production_difficulty,
                        "scalability_score": comm.scalability_score,
                        "indonesian_ingredient_availability": comm.indonesian_ingredient_availability,
                        "shelf_life_considerations": comm.shelf_life_considerations,
                        "equipment_requirements": json.loads(comm.equipment_requirements_json or "[]"),
                        "target_customers": json.loads(comm.target_customers_json or "[]"),
                        "why_it_works_indonesia": comm.why_it_works_indonesia,
                        "why_it_might_fail_indonesia": comm.why_it_might_fail_indonesia,
                    }
                    if comm
                    else None
                ),
            }
        )

    return records


def export_discoveries_to_json(
    session: Session,
    discovery_ids: Sequence[int] | None = None,
    output_path: Path | None = None,
) -> str:
    """Export discoveries to pretty JSON string (and optionally write to disk)."""
    payload = json.dumps(build_export_records(session, discovery_ids), indent=2, ensure_ascii=False)
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(payload, encoding="utf-8")
    return payload


def export_discoveries_to_csv(
    session: Session,
    discovery_ids: Sequence[int] | None = None,
    output_path: Path | None = None,
) -> str:
    """Export flat summary CSV across filtered discoveries."""
    records = build_export_records(session, discovery_ids)
    buf = io.StringIO()
    fieldnames = [
        "id",
        "data_label",
        "product_name",
        "original_name",
        "country_of_origin",
        "geographic_tier",
        "food_category",
        "novelty_score",
        "trend_score",
        "commercial_score",
        "opportunity_score",
        "popularity_score",
        "enjoyment_rating_5",
        "rating_basis",
        "closest_recipe_title",
        "indonesian_similarity_pct",
        "status",
        "ingredient_cost_per_portion_idr",
        "suggested_selling_price_idr",
        "gross_margin_pct",
        "pricing_verification_status",
        "original_source_url",
        "published_at",
        "discovered_at",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for rec in records:
        comm = rec.get("commercial_estimate") or {}
        rec_b = next(
            (r for r in (rec.get("recipes") or []) if r.get("version_code") == "VERSION_B"),
            None,
        )
        writer.writerow(
            {
                "id": rec["id"],
                "data_label": rec["data_label"],
                "product_name": rec["product_name"],
                "original_name": rec["original_name"],
                "country_of_origin": rec["country_of_origin"],
                "geographic_tier": rec["geographic_tier"],
                "food_category": rec["food_category"],
                "novelty_score": rec["novelty_score"],
                "trend_score": rec["trend_score"],
                "commercial_score": rec["commercial_score"],
                "opportunity_score": rec["opportunity_score"],
                "popularity_score": rec.get("popularity_score"),
                "enjoyment_rating_5": rec.get("enjoyment_rating_5"),
                "rating_basis": rec.get("rating_basis"),
                "closest_recipe_title": rec.get("closest_recipe_title"),
                "indonesian_similarity_pct": rec_b.get("similarity_to_original_pct") if rec_b else None,
                "status": rec["status"],
                "ingredient_cost_per_portion_idr": comm.get("ingredient_cost_per_portion_idr"),
                "suggested_selling_price_idr": comm.get("suggested_selling_price_idr"),
                "gross_margin_pct": comm.get("gross_margin_pct"),
                "pricing_verification_status": comm.get("pricing_verification_status"),
                "original_source_url": rec["original_source_url"],
                "published_at": rec["published_at"],
                "discovered_at": rec["discovered_at"],
            }
        )
    csv_text = buf.getvalue()
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(csv_text, encoding="utf-8")
    return csv_text


def export_crawled_links_to_csv(
    session: Session,
    include_demo: bool = False,
    output_path: Path | None = None,
) -> str:
    """Export the full historical & current crawled URL audit registry to CSV."""
    sources = fetch_all_crawled_sources(session, include_demo=include_demo)
    buf = io.StringIO()
    fieldnames = [
        "id",
        "discovery_id",
        "linked_product_name",
        "social_platform",
        "authenticity_badge",
        "creator_handle",
        "views_count",
        "likes_count",
        "comments_extracted_count",
        "shares_count",
        "saves_count",
        "engagement_rate_pct",
        "crawl_depth",
        "extraction_status",
        "credibility_score",
        "country",
        "language",
        "domain",
        "title",
        "url",
        "parent_url",
        "discovered_at",
        "last_seen_at",
    ]
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for s in sources:
        writer.writerow({k: s.get(k) for k in fieldnames})
    csv_text = buf.getvalue()
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(csv_text, encoding="utf-8")
    return csv_text
