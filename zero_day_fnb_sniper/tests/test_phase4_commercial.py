"""Phase 4 tests: Indonesian HPP costing, unverified price flagging, margin math, and live recalculation."""

from __future__ import annotations

from sqlalchemy import select

from zero_day_fnb_sniper.database.models import CommercialEstimate, Discovery, Ingredient, Recipe, RecipeIngredient
from zero_day_fnb_sniper.intelligence.commercial_analyzer import (
    CommercialAnalyzer,
    compute_recipe_cost,
    update_ingredient_price_and_recalculate,
)
from zero_day_fnb_sniper.intelligence.schemas import DiscoveredFoodCandidate, FoodCategory
from zero_day_fnb_sniper.recipes.recipe_extractor import StandardizedIngredient, StandardizedRecipeModel
from zero_day_fnb_sniper.tests.conftest import FakeLLMProvider


def _sample_cand() -> DiscoveredFoodCandidate:
    return DiscoveredFoodCandidate(
        product_name="Shiso Yuzu Espresso Fizz",
        original_name="紫蘇ゆずエスプレッソフィズ",
        country_of_origin="Japan",
        food_category=FoodCategory.COFFEE_ESPRESSO,
        description="Double espresso layered over sparkling calamansi-shiso cordial.",
        main_ingredients=["espresso", "shiso leaf", "sparkling water", "gula aren"],
        flavor_combinations=["espresso", "shiso", "citrus"],
        cooking_techniques=["cold infusion"],
        texture_characteristics=["effervescent"],
        original_source_url="https://tokyo-roast.jp/shiso-fizz",
        base_component="Espresso Soda",
        flavor_summary="Espresso, Shiso, Citrus",
        texture_summary="Sparkling crisp",
        technique_summary="Cold herbal infusion",
    )


def test_unverified_missing_price_flagged_and_never_fabricated(db_session) -> None:
    # Seeded `koji rice` and `shiso leaf` intentionally have unit_price_idr=None
    recipe = StandardizedRecipeModel(
        version_code="VERSION_B",
        version_name="Indonesian Market Adaptation",
        product_overview="Test beverage",
        ingredients=[
            StandardizedIngredient("espresso", "60ml", 60.0, "ml", role="Base"),
            StandardizedIngredient("shiso leaf", "10g", 10.0, "g", role="Flavor"),
            StandardizedIngredient("sparkling water", "150ml", 150.0, "ml", role="Base"),
        ],
    )
    cost = compute_recipe_cost(db_session, recipe)
    assert cost.pricing_verification_status == "UNVERIFIED_NEEDS_USER_INPUT"
    assert "shiso leaf" in cost.missing_price_ingredients
    assert cost.unverified_ingredient_count >= 1
    # Known subtotal for espresso (60/1000 * 240000 = 14400) + sparkling water (150/1000 * 12000 = 1800) = 16200
    assert cost.ingredient_cost_per_portion_idr == 16200.0

    # All-unpriced recipe returns None cost rather than fake IDR number
    unpriced_recipe = StandardizedRecipeModel(
        version_code="VERSION_A",
        version_name="Unpriced",
        product_overview="Unknown ingredients",
        ingredients=[StandardizedIngredient("shiso leaf", "10g", 10.0, "g")],
    )
    unpriced_cost = compute_recipe_cost(db_session, unpriced_recipe)
    assert unpriced_cost.ingredient_cost_per_portion_idr is None
    assert unpriced_cost.total_production_cost_idr is None
    assert unpriced_cost.pricing_verification_status == "UNVERIFIED_NEEDS_USER_INPUT"


def test_commercial_analyzer_and_live_price_recalculation(db_session) -> None:
    cand = _sample_cand()
    recipe = StandardizedRecipeModel(
        version_code="VERSION_B",
        version_name="VERSION B — INDONESIAN MARKET ADAPTATION",
        product_overview="Espresso fizz with local calamansi and verified ingredients",
        ingredients=[
            StandardizedIngredient("espresso", "50ml", 50.0, "ml", role="Base"),
            StandardizedIngredient("calamansi", "30g", 30.0, "g", role="Flavor"),
            StandardizedIngredient("gula aren", "20g", 20.0, "g", role="Flavor"),
            StandardizedIngredient("sparkling water", "150ml", 150.0, "ml", role="Base"),
        ],
    )

    fake_llm = FakeLLMProvider(
        responses=[
            {
                "suggested_selling_price_idr": 38000.0,
                "production_difficulty": 3,
                "equipment_requirements": ["Espresso machine", "Soda siphon / chilled soda"],
                "indonesian_ingredient_availability": "High",
                "shelf_life_considerations": "Pre-batched calamansi-palm cordial keeps 5 days at 4C.",
                "scalability_score": 8.5,
                "target_customers": ["Urban specialty coffee drinkers", "Gen-Z non-sweet coffee seekers"],
                "why_it_works_indonesia": "Refreshing citrus-espresso profile fits tropical weather and affordable local ingredients.",
                "why_it_might_fail_indonesia": "Consumers expecting creamy sweet milk drinks may find sparkling espresso tart.",
                "confidence_level": "medium",
            }
        ]
    )

    analyzer = CommercialAnalyzer(fake_llm)
    res, _ = analyzer.analyze(db_session, cand, recipe, novelty_score=8.2, trend_score=7.5)

    # Espresso (50ml->12000) + Calamansi (30g->840) + Gula Aren (20g->720) + Sparkling (150ml->1800) = 15360
    assert res.ingredient_cost_per_portion_idr == 15360.0
    assert res.production_overhead_idr == 3840.0  # 25% overhead
    assert res.total_production_cost_idr == 19200.0
    assert res.suggested_selling_price_idr == 38000.0
    assert res.gross_profit_per_portion_idr == 18800.0
    assert res.gross_margin_pct == 49.47
    assert res.opportunity_score >= 7.0

    # Persist records and test live recalculation when user verifies & edits `espresso` price
    d = Discovery(
        product_name=cand.product_name,
        original_name=cand.original_name,
        country_of_origin="Japan",
        geographic_tier="Tier 1",
        food_category=cand.food_category.value,
        description=cand.description,
        original_source_url=cand.original_source_url,
        signature_hash="sig_comm_test_1",
        novelty_score=8.2,
        trend_score=7.5,
        commercial_score=res.commercial_score,
        opportunity_score=res.opportunity_score,
        status="qualified",
    )
    db_session.add(d)
    db_session.flush()

    rec_row = Recipe(
        discovery_id=d.id,
        version_code="VERSION_B",
        version_name=recipe.version_name,
        product_overview=recipe.product_overview,
        estimated_portion_cost_idr=res.ingredient_cost_per_portion_idr,
    )
    db_session.add(rec_row)
    db_session.flush()

    for ln in recipe.ingredients:
        db_session.add(
            RecipeIngredient(
                recipe_id=rec_row.id,
                ingredient_name=ln.ingredient_name,
                original_measure_text=ln.original_measure_text,
                quantity_value=ln.quantity_value,
                unit=ln.unit,
                estimated_cost_idr=ln.estimated_cost_idr,
                price_verified=ln.price_verified,
            )
        )

    comm_row = CommercialEstimate(
        discovery_id=d.id,
        ingredient_cost_per_portion_idr=res.ingredient_cost_per_portion_idr,
        production_overhead_idr=res.production_overhead_idr,
        total_production_cost_idr=res.total_production_cost_idr,
        suggested_selling_price_idr=res.suggested_selling_price_idr,
        gross_profit_per_portion_idr=res.gross_profit_per_portion_idr,
        gross_margin_pct=res.gross_margin_pct,
        unverified_ingredient_count=res.unverified_ingredient_count,
        pricing_verification_status=res.pricing_verification_status,
        opportunity_score=res.opportunity_score,
    )
    db_session.add(comm_row)
    db_session.flush()

    espresso_ing = db_session.scalar(select(Ingredient).where(Ingredient.name == "espresso"))
    assert espresso_ing is not None
    # User updates espresso beans price to Rp 180,000/kg verified
    updated = update_ingredient_price_and_recalculate(
        db_session, espresso_ing.id, 180000.0, verified=True
    )
    assert updated == 1

    db_session.refresh(comm_row)
    # New espresso cost: 50/1000 * 180000 = 9000 -> total ing = 12360 (vs 15360)
    assert comm_row.ingredient_cost_per_portion_idr == 12360.0
    assert comm_row.gross_profit_per_portion_idr > 18800.0
