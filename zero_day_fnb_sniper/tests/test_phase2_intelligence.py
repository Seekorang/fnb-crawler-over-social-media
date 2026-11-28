"""Phase 2 tests: Novelty scoring, blacklists/whitelists, trend analysis, 15-dim sensory & 5 Plotly charts."""

from __future__ import annotations

import json

from sqlalchemy import select

from zero_day_fnb_sniper.config import SENSORY_DIMENSIONS
from zero_day_fnb_sniper.dashboard.charts import (
    build_flavor_balance_chart,
    build_flavor_radar_chart,
    build_ingredient_contribution_chart,
    build_sensory_intensity_chart,
    build_texture_comparison_chart,
)
from zero_day_fnb_sniper.database.models import Discovery, Ingredient, SensoryProfile, Source
from zero_day_fnb_sniper.intelligence.novelty_scorer import NoveltyScorer
from zero_day_fnb_sniper.intelligence.schemas import DiscoveredFoodCandidate, FoodCategory
from zero_day_fnb_sniper.intelligence.sensory_analyzer import (
    SensoryAnalyzer,
    compare_human_vs_ai,
    record_human_tasting,
)
from zero_day_fnb_sniper.intelligence.trend_analyzer import TrendAnalyzer
from zero_day_fnb_sniper.tests.conftest import FakeLLMProvider


def _sample_candidate(
    name: str = "Matcha Strawberry Cream Croissant",
    ingredients: list[str] | None = None,
    techniques: list[str] | None = None,
) -> DiscoveredFoodCandidate:
    return DiscoveredFoodCandidate(
        product_name=name,
        original_name="抹茶いちごクリームクロワッサン",
        country_of_origin="Japan",
        food_category=FoodCategory.BAKERY_PASTRIES,
        description="Laminated croissant filled with ceremonial matcha mascarpone cream, fresh strawberry compote, and white chocolate shell.",
        main_ingredients=ingredients or ["ceremonial matcha", "strawberry", "white chocolate", "unsalted butter"],
        flavor_combinations=["matcha", "strawberry", "white chocolate"],
        cooking_techniques=techniques or ["layered pastry", "whipped cream preparation"],
        texture_characteristics=["flaky pastry", "smooth cream", "juicy filling"],
        original_source_url="https://tokyo-pastry.jp/matcha-strawberry-croissant",
        base_component="Croissant pastry",
        flavor_summary="Matcha, Strawberry, White Chocolate",
        texture_summary="Flaky pastry, smooth cream",
        technique_summary="Layered lamination and whipped emulsion",
    )


def test_novelty_scorer_gatekeeper_blacklist_and_whitelist(db_session) -> None:
    # 1. Blacklisted item ("classic matcha latte") without breakthrough technique -> rejected
    fake_llm = FakeLLMProvider(
        responses=[
            {
                "ingredient_originality": 3.0,
                "flavor_uniqueness": 3.5,
                "technique_originality": 2.5,
                "concept_differentiation": 3.0,
                "market_unsaturation": 2.0,
                "overall_novelty_score": 3.0,
                "is_recycled_trend": True,
                "has_new_formulation_or_technique": False,
                "why_it_matters": "Common mainstream beverage with minimal differentiation.",
                "reasoning": "Saturated item widely sold across Indonesia.",
                "confidence_level": "high",
            },
            {
                "ingredient_originality": 8.6,
                "flavor_uniqueness": 8.4,
                "technique_originality": 8.8,
                "concept_differentiation": 8.5,
                "market_unsaturation": 8.7,
                "overall_novelty_score": 8.7,
                "is_recycled_trend": False,
                "has_new_formulation_or_technique": True,
                "why_it_matters": "Combines black garlic umami and koji fermentation into clarified espresso.",
                "reasoning": "High technical barrier and distinct sensory synergy.",
                "confidence_level": "high",
            },
        ]
    )
    scorer = NoveltyScorer(fake_llm, threshold=7.0)

    blacklisted_cand = _sample_candidate(
        name="Classic Matcha Latte",
        ingredients=["ceremonial matcha", "oat milk"],
        techniques=["whisked"],
    )
    v1, _ = scorer.evaluate(db_session, blacklisted_cand)
    assert v1.passed is False
    assert "blacklist" in v1.rejection_reason.lower()

    # 2. High novelty candidate with whitelisted technique + ingredient -> passed with boost
    novel_cand = _sample_candidate(
        name="Koji Black Garlic Espresso Cloud",
        ingredients=["espresso", "black garlic", "heavy whipping cream"],
        techniques=["koji fermentation", "clarified milk punch"],
    )
    v2, _ = scorer.evaluate(db_session, novel_cand)
    assert v2.passed is True
    assert v2.novelty_score >= 8.0
    assert v2.whitelisted_boost is True
    assert "koji fermentation" in v2.matched_whitelist_terms


def test_trend_analyzer_separates_measured_and_estimated(db_session) -> None:
    cand = _sample_candidate()
    d = Discovery(
        product_name=cand.product_name,
        original_name=cand.original_name,
        country_of_origin="Japan",
        geographic_tier="Tier 1",
        food_category=cand.food_category.value,
        description=cand.description,
        original_source_url=cand.original_source_url,
        signature_hash="sig_trend_test_1",
        novelty_score=8.1,
        status="qualified",
    )
    db_session.add(d)
    db_session.flush()
    db_session.add_all(
        [
            Source(
                discovery_id=d.id,
                url="https://tokyo-pastry.jp/post1",
                canonical_url="https://tokyo-pastry.jp/post1",
                content_hash="h1",
                country="Japan",
                raw_content="Article 1",
            ),
            Source(
                discovery_id=d.id,
                url="https://seoul-dessert.kr/post2",
                canonical_url="https://seoul-dessert.kr/post2",
                content_hash="h2",
                country="South Korea",
                raw_content="Article 2",
            ),
        ]
    )
    db_session.flush()

    fake_llm = FakeLLMProvider(
        responses=[
            {
                "commercial_adoption_signals": ["Launched at 2 independent artisan bakeries in Tokyo and Seoul"],
                "emerging_vs_established": "Early Growth",
                "estimated_momentum_score": 7.6,
                "reasoning": "Cross-border adoption in two Tier-1 hubs before SE Asia entry.",
                "confidence_level": "medium",
            }
        ]
    )
    analyzer = TrendAnalyzer(fake_llm)
    res, _ = analyzer.evaluate(db_session, cand, discovery_id=d.id)

    assert res.independent_source_count == 2
    assert res.geographic_spread_count == 2
    assert res.verified_engagement is None  # Never fabricated
    assert res.mention_growth_rate is None  # No prior-window baseline exists
    assert "[MEASURED]" in res.measured_vs_estimated_summary
    assert "[AI_ESTIMATED]" in res.measured_vs_estimated_summary
    assert 0.0 <= res.trend_score <= 10.0


def test_sensory_analyzer_15_dimensions_synergy_human_eval_and_5_charts(db_session) -> None:
    cand = _sample_candidate(
        ingredients=["ceremonial matcha", "strawberry", "white chocolate", "exotic bergamot caviar"]
    )
    d = Discovery(
        product_name=cand.product_name,
        original_name=cand.original_name,
        country_of_origin="Japan",
        geographic_tier="Tier 1",
        food_category=cand.food_category.value,
        description=cand.description,
        original_source_url=cand.original_source_url,
        signature_hash="sig_sensory_test_1",
        novelty_score=8.3,
        status="qualified",
    )
    db_session.add(d)
    db_session.flush()

    dims_payload = {
        dim: {
            "estimated_score": 72.0 if dim in ("sweetness", "creaminess", "aroma_intensity", "crispiness") else 40.0,
            "applicable": dim != "spiciness",
            "confidence_level": "high" if dim in ("sweetness", "bitterness") else "medium",
            "supporting_evidence": f"Inferred from {dim} role of matcha, strawberry, and laminated butter.",
            "reasoning": f"Formulation chemistry indicates {dim} level around target.",
            "validation_status": "AI_PREDICTED_UNTESTED",
        }
        for dim in SENSORY_DIMENSIONS
    }

    fake_llm = FakeLLMProvider(
        responses=[
            {
                "dimensions": dims_payload,
                "base_element": "Croissant pastry",
                "flavor_elements": ["Matcha", "Strawberry", "White chocolate"],
                "texture_elements": ["Flaky pastry", "Smooth cream", "Fruit filling"],
                "technique_elements": ["Layered pastry", "Whipped cream preparation", "Controlled filling assembly"],
                "synergy": {
                    "why_combination_works": "White chocolate cocoa butter coats the palate to buffer matcha catechin bitterness while strawberry malic acid cuts dairy richness.",
                    "dominant_flavor_ingredient": "Ceremonial matcha",
                    "balancing_ingredient": "White chocolate and strawberry",
                    "aroma_ingredient": "Matcha L-theanine and strawberry furaneol",
                    "texture_ingredient": "Laminated butter pastry shell",
                    "scientific_references_note": "Standard lipid-polyphenol and organic acid flavor pairing mechanism.",
                    "ingredient_contributions": {
                        "ceremonial matcha": {"bitterness": 70, "umami": 65, "aroma_intensity": 80},
                        "strawberry": {"sourness": 55, "acidity": 65, "refreshing_sensation": 75},
                        "white chocolate": {"sweetness": 80, "creaminess": 75, "smoothness": 85},
                    },
                },
                "confidence_level": "medium",
            }
        ]
    )

    analyzer = SensoryAnalyzer(fake_llm)
    res, _ = analyzer.analyze(db_session, cand)

    assert len(res.dimensions) == 15
    assert all(res.dimensions[dim]["validation_status"] == "AI_PREDICTED_UNTESTED" for dim in SENSORY_DIMENSIONS)
    assert "cocoa butter" in res.synergy_explanation.lower()

    # Check new exotic ingredient upserted with unverified None price
    exotic = db_session.scalar(select(Ingredient).where(Ingredient.name == "exotic bergamot caviar"))
    assert exotic is not None
    assert exotic.unit_price_idr is None
    assert exotic.price_verified is False

    # Save sensory profile & test human tasting comparison
    sp = SensoryProfile(
        discovery_id=d.id,
        dimensions_json=json.dumps(res.dimensions),
        base_element=res.base_element,
        flavor_elements_json=json.dumps(res.flavor_elements),
        texture_elements_json=json.dumps(res.texture_elements),
        technique_elements_json=json.dumps(res.technique_elements),
        synergy_explanation=res.synergy_explanation,
        dominant_flavor_ingredient=res.dominant_flavor_ingredient,
        balancing_ingredient=res.balancing_ingredient,
        aroma_ingredient=res.aroma_ingredient,
        texture_ingredient=res.texture_ingredient,
    )
    db_session.add(sp)
    db_session.flush()

    human_scores = {"sweetness": 68.0, "bitterness": 45.0, "creaminess": 76.0}
    tasting = record_human_tasting(
        db_session,
        discovery_id=d.id,
        version_tested="VERSION_A",
        panelist_name="Chef Alvin",
        dimension_scores=human_scores,
        overall_score=84.0,
        sensory_notes="Clean flaky shatter; matcha slightly softer than predicted.",
    )
    deltas, mae = compare_human_vs_ai(res.dimensions, human_scores)
    assert abs(tasting.mean_absolute_error_vs_ai - mae) < 0.01
    assert "sweetness" in deltas

    # Verify all 5 Plotly flavor charts render cleanly with traces
    fig1 = build_flavor_radar_chart(res.dimensions, cand.product_name, human_scores=human_scores)
    fig2 = build_sensory_intensity_chart(res.dimensions, cand.product_name)
    fig3 = build_ingredient_contribution_chart(res.ingredient_contributions, cand.main_ingredients, cand.product_name)
    fig4 = build_flavor_balance_chart([{"product_name": cand.product_name, "food_category": cand.food_category.value, "dimensions": res.dimensions}])
    fig5 = build_texture_comparison_chart({cand.product_name: res.dimensions})

    for fig in (fig1, fig2, fig3, fig4, fig5):
        assert len(fig.data) >= 1
