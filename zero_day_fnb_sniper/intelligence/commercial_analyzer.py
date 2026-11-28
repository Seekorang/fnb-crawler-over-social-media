"""
Commercial Opportunity & Indonesian Costing (HPP) Analyzer.
Uses editable `ingredients` table prices, strictly flags unverified or missing
ingredient prices without fabricating supplier quotes, and supports live recalculation.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.config import get_settings
from zero_day_fnb_sniper.database.models import (
    CommercialEstimate,
    Discovery,
    Ingredient,
    Recipe,
    RecipeIngredient,
    utc_now,
)
from zero_day_fnb_sniper.intelligence.schemas import (
    CommercialQualitativeSchema,
    DiscoveredFoodCandidate,
)
from zero_day_fnb_sniper.llm.client import LLMCallMeta, LLMProvider

if TYPE_CHECKING:
    from zero_day_fnb_sniper.recipes.recipe_extractor import StandardizedRecipeModel

logger = logging.getLogger(__name__)

COMMERCIAL_SYSTEM_PROMPT = """You are a quantitative Indonesian F&B commercial analyst and unit-economics advisor.
Evaluate commercial viability specifically for Indonesian cafés, bakeries, dessert bars, and RTD chains.

RULES:
1. Do NOT claim a product or recipe is commercially validated without local test sales.
2. Evaluate real operational constraints: tropical humidity (ice melt, pastry crispness), Halal considerations, cold-chain equipment, ingredient sourcing, and price elasticity across Jakarta/Surabaya/Bali vs Tier-2 cities.
3. Explain clearly BOTH `why_it_works_indonesia` AND `why_it_might_fail_indonesia`."""


@dataclass
class RecipeCostBreakdown:
    ingredient_cost_per_portion_idr: float | None
    production_overhead_idr: float | None
    total_production_cost_idr: float | None
    unverified_ingredient_count: int
    missing_price_ingredients: list[str]
    pricing_verification_status: str
    line_costs: list[tuple[str, float | None, bool]]


@dataclass
class CommercialAssessmentResult:
    ingredient_cost_per_portion_idr: float | None
    production_overhead_idr: float | None
    total_production_cost_idr: float | None
    suggested_selling_price_idr: float | None
    gross_profit_per_portion_idr: float | None
    gross_margin_pct: float | None
    unverified_ingredient_count: int
    pricing_verification_status: str
    production_difficulty: int
    equipment_requirements: list[str]
    indonesian_ingredient_availability: str
    shelf_life_considerations: str
    scalability_score: float
    target_customers: list[str]
    commercial_score: float
    opportunity_score: float
    why_it_works_indonesia: str
    why_it_might_fail_indonesia: str
    confidence_level: str


def _lookup_ingredient(catalog: list[Ingredient], name: str) -> Ingredient | None:
    low = (name or "").strip().lower()
    if not low:
        return None
    for ing in catalog:
        if ing.name.lower() == low:
            return ing
    for ing in catalog:
        if ing.name.lower() in low or low in ing.name.lower():
            return ing
    return None


def compute_recipe_cost(
    session: Session,
    recipe: StandardizedRecipeModel,
    overhead_pct: float | None = None,
) -> RecipeCostBreakdown:
    """Compute metric ingredient HPP from editable SQLite `ingredients` catalog."""
    settings = get_settings()
    oh_pct = settings.default_overhead_pct if overhead_pct is None else overhead_pct
    catalog = list(session.scalars(select(Ingredient)).all())

    known_total = 0.0
    priced_count = 0
    unverified_count = 0
    missing_names: list[str] = []
    line_costs: list[tuple[str, float | None, bool]] = []

    for line in recipe.ingredients:
        match = _lookup_ingredient(catalog, line.ingredient_name)
        if match is None or match.unit_price_idr is None:
            unverified_count += 1
            missing_names.append(line.ingredient_name)
            line.estimated_cost_idr = None
            line.price_verified = False
            line_costs.append((line.ingredient_name, None, False))
            continue

        # Convert g/ml to kg/L basis (1000 units per pricing unit)
        cost_idr = round((line.quantity_value / 1000.0) * float(match.unit_price_idr), 2)
        known_total += cost_idr
        priced_count += 1
        if not match.price_verified:
            unverified_count += 1
        line.estimated_cost_idr = cost_idr
        line.price_verified = bool(match.price_verified)
        line_costs.append((line.ingredient_name, cost_idr, bool(match.price_verified)))

    if priced_count == 0:
        return RecipeCostBreakdown(
            ingredient_cost_per_portion_idr=None,
            production_overhead_idr=None,
            total_production_cost_idr=None,
            unverified_ingredient_count=unverified_count,
            missing_price_ingredients=missing_names,
            pricing_verification_status="UNVERIFIED_NEEDS_USER_INPUT",
            line_costs=line_costs,
        )

    ing_cost = round(known_total, 0)
    overhead = round(ing_cost * (oh_pct / 100.0), 0)
    total_cost = round(ing_cost + overhead, 0)

    if unverified_count == 0:
        status = "VERIFIED_LOCAL_PRICES"
    elif missing_names:
        status = "UNVERIFIED_NEEDS_USER_INPUT"
    else:
        status = "PARTIAL_REFERENCE_ESTIMATE"

    return RecipeCostBreakdown(
        ingredient_cost_per_portion_idr=ing_cost,
        production_overhead_idr=overhead,
        total_production_cost_idr=total_cost,
        unverified_ingredient_count=unverified_count,
        missing_price_ingredients=missing_names,
        pricing_verification_status=status,
        line_costs=line_costs,
    )


class CommercialAnalyzer:
    """Computes Indonesian HPP, gross margins, scalability, and Opportunity Score."""

    def __init__(self, llm_client: LLMProvider) -> None:
        self.llm = llm_client
        self.settings = get_settings()

    def analyze(
        self,
        session: Session,
        candidate: DiscoveredFoodCandidate,
        recipe_for_costing: StandardizedRecipeModel,
        novelty_score: float,
        trend_score: float,
    ) -> tuple[CommercialAssessmentResult, LLMCallMeta]:
        cost_info = compute_recipe_cost(session, recipe_for_costing)

        cost_note = (
            f"IDR {cost_info.total_production_cost_idr:,.0f} (status={cost_info.pricing_verification_status}; "
            f"missing prices: {', '.join(cost_info.missing_price_ingredients) or 'none'})"
            if cost_info.total_production_cost_idr is not None
            else "UNVERIFIED (no local prices available)"
        )

        user_prompt = (
            f"Assess Indonesian commercial opportunity for:\n"
            f"Product: {candidate.product_name} ({candidate.original_name})\n"
            f"Origin: {candidate.country_of_origin}\n"
            f"Category: {candidate.food_category.value}\n"
            f"Ingredients: {', '.join(i.ingredient_name for i in recipe_for_costing.ingredients)}\n"
            f"Complexity (1-10): {recipe_for_costing.production_complexity}\n"
            f"Estimated HPP Status: {cost_note}\n"
        )
        qual, meta = self.llm.complete_json(
            system_prompt=COMMERCIAL_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_model=CommercialQualitativeSchema,
        )

        # Compute deterministic margin figures if cost exists
        total_cost = cost_info.total_production_cost_idr
        selling_price = qual.suggested_selling_price_idr
        if total_cost is not None and (selling_price is None or selling_price <= 0):
            target_margin = self.settings.target_gross_margin_pct / 100.0
            raw_price = total_cost / max(0.1, 1.0 - target_margin)
            selling_price = round(raw_price / 500.0) * 500.0
        elif total_cost is None and cost_info.pricing_verification_status == "UNVERIFIED_NEEDS_USER_INPUT":
            # Do not calculate bogus gross profit without cost basis
            gross_profit = None
            gross_margin_pct = None
        else:
            gross_profit = None
            gross_margin_pct = None

        if total_cost is not None and selling_price and selling_price > 0:
            gross_profit = round(selling_price - total_cost, 0)
            gross_margin_pct = round((gross_profit / selling_price) * 100.0, 2)

        avail_score = {"High": 8.8, "Medium": 6.6, "Low": 3.8}.get(
            qual.indonesian_ingredient_availability, 6.0
        )
        margin_score = (
            min(10.0, max(2.0, (gross_margin_pct / 75.0) * 9.0))
            if gross_margin_pct is not None
            else 5.5
        )
        ease_score = max(1.0, 11.0 - float(qual.production_difficulty))
        commercial_score = round(
            min(
                10.0,
                max(
                    0.0,
                    0.30 * avail_score
                    + 0.25 * margin_score
                    + 0.25 * qual.scalability_score
                    + 0.20 * ease_score,
                ),
            ),
            2,
        )
        opportunity_score = round(
            min(10.0, max(0.0, 0.35 * novelty_score + 0.30 * trend_score + 0.35 * commercial_score)),
            2,
        )

        return (
            CommercialAssessmentResult(
                ingredient_cost_per_portion_idr=cost_info.ingredient_cost_per_portion_idr,
                production_overhead_idr=cost_info.production_overhead_idr,
                total_production_cost_idr=total_cost,
                suggested_selling_price_idr=selling_price,
                gross_profit_per_portion_idr=gross_profit,
                gross_margin_pct=gross_margin_pct,
                unverified_ingredient_count=cost_info.unverified_ingredient_count,
                pricing_verification_status=cost_info.pricing_verification_status,
                production_difficulty=qual.production_difficulty,
                equipment_requirements=qual.equipment_requirements,
                indonesian_ingredient_availability=qual.indonesian_ingredient_availability,
                shelf_life_considerations=qual.shelf_life_considerations,
                scalability_score=qual.scalability_score,
                target_customers=qual.target_customers,
                commercial_score=commercial_score,
                opportunity_score=opportunity_score,
                why_it_works_indonesia=qual.why_it_works_indonesia,
                why_it_might_fail_indonesia=qual.why_it_might_fail_indonesia,
                confidence_level=qual.confidence_level,
            ),
            meta,
        )


def update_ingredient_price_and_recalculate(
    session: Session,
    ingredient_id: int,
    new_price_idr: float | None,
    verified: bool = True,
    source_note: str = "User-verified Indonesian supplier price",
) -> int:
    """
    Update an ingredient's IDR unit price and recalculate all linked RecipeIngredient,
    Recipe, and CommercialEstimate records in SQLite. Returns count of discoveries updated.
    """
    ing = session.get(Ingredient, ingredient_id)
    if ing is None:
        raise ValueError(f"Ingredient id={ingredient_id} not found")

    ing.unit_price_idr = float(new_price_idr) if new_price_idr is not None else None
    ing.price_verified = bool(verified and new_price_idr is not None)
    ing.price_source_note = source_note
    ing.updated_at = utc_now()
    session.flush()

    settings = get_settings()
    catalog = list(session.scalars(select(Ingredient)).all())
    affected_discoveries: set[int] = set()

    # Recompute all recipes whose ingredient names match
    recipes = list(session.scalars(select(Recipe)).all())
    for rec in recipes:
        lines = list(
            session.scalars(select(RecipeIngredient).where(RecipeIngredient.recipe_id == rec.id)).all()
        )
        if not lines:
            continue

        known_total = 0.0
        priced = 0
        unverified = 0
        missing_any = False

        for ln in lines:
            matched = _lookup_ingredient(catalog, ln.ingredient_name)
            if matched and matched.unit_price_idr is not None:
                ln.ingredient_id = matched.id
                cost = round((ln.quantity_value / 1000.0) * float(matched.unit_price_idr), 2)
                ln.estimated_cost_idr = cost
                ln.price_verified = bool(matched.price_verified)
                known_total += cost
                priced += 1
                if not matched.price_verified:
                    unverified += 1
            else:
                ln.estimated_cost_idr = None
                ln.price_verified = False
                unverified += 1
                missing_any = True

        rec.estimated_portion_cost_idr = round(known_total, 0) if priced > 0 else None
        affected_discoveries.add(rec.discovery_id)

        # Update CommercialEstimate if this is VERSION_B (or VERSION_A fallback)
        if rec.version_code in ("VERSION_B", "VERSION_A"):
            comm = session.scalar(
                select(CommercialEstimate).where(CommercialEstimate.discovery_id == rec.discovery_id)
            )
            if comm is not None and (rec.version_code == "VERSION_B" or comm.ingredient_cost_per_portion_idr is None):
                if priced > 0:
                    ing_cost = round(known_total, 0)
                    overhead = round(ing_cost * (settings.default_overhead_pct / 100.0), 0)
                    total_cost = round(ing_cost + overhead, 0)
                    comm.ingredient_cost_per_portion_idr = ing_cost
                    comm.production_overhead_idr = overhead
                    comm.total_production_cost_idr = total_cost
                    comm.unverified_ingredient_count = unverified
                    if unverified == 0:
                        comm.pricing_verification_status = "VERIFIED_LOCAL_PRICES"
                    elif missing_any:
                        comm.pricing_verification_status = "UNVERIFIED_NEEDS_USER_INPUT"
                    else:
                        comm.pricing_verification_status = "PARTIAL_REFERENCE_ESTIMATE"
                    if comm.suggested_selling_price_idr and comm.suggested_selling_price_idr > 0:
                        gp = round(comm.suggested_selling_price_idr - total_cost, 0)
                        comm.gross_profit_per_portion_idr = gp
                        comm.gross_margin_pct = round((gp / comm.suggested_selling_price_idr) * 100.0, 2)
                else:
                    comm.ingredient_cost_per_portion_idr = None
                    comm.production_overhead_idr = None
                    comm.total_production_cost_idr = None
                    comm.gross_profit_per_portion_idr = None
                    comm.gross_margin_pct = None
                    comm.unverified_ingredient_count = unverified
                    comm.pricing_verification_status = "UNVERIFIED_NEEDS_USER_INPUT"

    session.flush()
    return len(affected_discoveries)
