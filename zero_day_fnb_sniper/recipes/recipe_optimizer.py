"""
Culinary R&D Optimization Engine: generates VERSION B (Indonesian Market Adaptation)
and VERSION C (Commercial Optimization) alongside differences, complexity, and trade-offs.
"""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from zero_day_fnb_sniper.intelligence.schemas import DiscoveredFoodCandidate, RawIngredientLine
from zero_day_fnb_sniper.llm.client import LLMCallMeta, LLMProvider
from zero_day_fnb_sniper.recipes.recipe_extractor import (
    StandardizedIngredient,
    StandardizedRecipeModel,
    convert_to_metric,
    recompute_percentages_and_portion,
)

logger = logging.getLogger(__name__)


class OptimizedVariantLLMOutput(BaseModel):
    version_name: str
    product_overview: str
    ingredients: list[RawIngredientLine] = Field(default_factory=list)
    equipment: list[str] = Field(default_factory=list)
    sop_steps: list[str] = Field(default_factory=list)
    cooking_temp_c: str = "Not documented"
    cooking_duration_min: str = "Not documented"
    assembly_instructions: str = ""
    expected_yield: str = "1 portion"
    portion_size_g_or_ml: float = 200.0
    indonesian_substitutions: list[str] = Field(default_factory=list)
    formulation_improvements: list[str] = Field(default_factory=list)
    storage_food_safety: str = ""
    ingredient_differences: list[str] = Field(default_factory=list)
    expected_sensory_differences: str = ""
    production_complexity: int = Field(default=5, ge=1, le=10)
    advantages: list[str] = Field(default_factory=list)
    disadvantages: list[str] = Field(default_factory=list)
    confidence_level: str = "medium"


class DualOptimizationLLMOutput(BaseModel):
    version_b: OptimizedVariantLLMOutput
    version_c: OptimizedVariantLLMOutput


OPTIMIZER_SYSTEM_PROMPT = """You are an Indonesian Culinary R&D Director specializing in F&B commercialization and Halal-friendly local ingredient adaptation.

Given VERSION A — ORIGINAL RECONSTRUCTION, synthesize TWO distinct R&D variants in strict metric units (grams `g` and milliliters `ml`):
1. `version_b` (VERSION B — INDONESIAN MARKET ADAPTATION):
   - Replace rare/costly imported items with accessible Indonesian ingredients (e.g., yuzu -> jeruk kunci/calamansi + zest; imported palm syrup -> gula aren; pork/alcohol gelatin -> Halal seaweed agar/pectin; local pandan/single-origin coffee/coconut cream).
   - Adjust sweetness, ice-dilution resilience, and tropical humidity stability.
2. `version_c` (VERSION C — COMMERCIAL OPTIMIZATION):
   - Optimize for cafe/central-kitchen scalability, batch prep (pre-batched syrups/creams), speed of service (<90s assembly), consistent portioning, and lower waste/HPP.

CRITICAL RULES:
- Never claim either formulation is commercially validated without actual bench & market testing.
- Provide `ingredient_differences`, `expected_sensory_differences`, `production_complexity` (1-10), `advantages`, and `disadvantages` for BOTH versions."""


class RecipeOptimizer:
    """Produces Version B (Indonesian Adaptation) and Version C (Commercial Optimization)."""

    def __init__(self, llm_client: LLMProvider) -> None:
        self.llm = llm_client

    def optimize(
        self,
        candidate: DiscoveredFoodCandidate,
        version_a: StandardizedRecipeModel,
    ) -> tuple[StandardizedRecipeModel, StandardizedRecipeModel, LLMCallMeta]:
        ing_summary = "\n".join(
            f"- {i.ingredient_name}: {i.quantity_value}{i.unit} ({i.role})"
            for i in version_a.ingredients
        )
        user_prompt = (
            f"Product: {candidate.product_name} ({candidate.original_name})\n"
            f"Category: {candidate.food_category.value}\n"
            f"Version A Ingredients:\n{ing_summary}\n"
            f"Version A SOP Steps: {' | '.join(version_a.sop_steps)}\n"
            f"Version A Portion Size: {version_a.portion_size_g_or_ml} g/ml\n"
        )
        parsed, meta = self.llm.complete_json(
            system_prompt=OPTIMIZER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_model=DualOptimizationLLMOutput,
        )

        ver_b = self._to_model("VERSION_B", "VERSION B — INDONESIAN MARKET ADAPTATION", parsed.version_b, version_a)
        ver_c = self._to_model("VERSION_C", "VERSION C — COMMERCIAL OPTIMIZATION", parsed.version_c, version_a)

        # Calibrate Version B quantitatively into the 90.0% - 95.0% similarity band vs Version A
        from zero_day_fnb_sniper.recipes.similarity_calibrator import (
            calculate_recipe_similarity,
            calibrate_indonesian_recipe_to_target,
        )

        ver_b, _sim_b = calibrate_indonesian_recipe_to_target(
            original=version_a,
            draft_b=ver_b,
            target_min=90.0,
            target_max=95.0,
        )
        sim_c = calculate_recipe_similarity(version_a, ver_c)
        ver_c.similarity_to_original_pct = sim_c.overall_similarity_pct
        ver_c.similarity_breakdown = {
            "overall_similarity_pct": sim_c.overall_similarity_pct,
            "sensory_similarity_pct": sim_c.sensory_similarity_pct,
            "macro_ratio_similarity_pct": sim_c.macro_ratio_similarity_pct,
            "texture_technique_similarity_pct": sim_c.texture_technique_similarity_pct,
            "substitution_fidelity_pct": sim_c.substitution_fidelity_pct,
        }
        version_a.similarity_to_original_pct = 100.0
        return ver_b, ver_c, meta

    @staticmethod
    def _to_model(
        code: str,
        default_title: str,
        raw: OptimizedVariantLLMOutput,
        version_a: StandardizedRecipeModel,
    ) -> StandardizedRecipeModel:
        std_ings: list[StandardizedIngredient] = []
        for line in raw.ingredients:
            val, metric_u, is_est, note = convert_to_metric(
                line.quantity,
                line.unit,
                line.original_measure_text,
                line.ingredient_name,
            )
            std_ings.append(
                StandardizedIngredient(
                    ingredient_name=line.ingredient_name.strip().lower(),
                    original_measure_text=line.original_measure_text or f"{val}{metric_u}",
                    quantity_value=val,
                    unit=metric_u,
                    role=line.role or "Flavor",
                    is_estimated=is_est or True,
                    estimation_note=note or "R&D bench formulation target — validate via trial batch",
                )
            )
        total = recompute_percentages_and_portion(std_ings)
        return StandardizedRecipeModel(
            version_code=code,
            version_name=raw.version_name or default_title,
            product_overview=raw.product_overview,
            ingredients=std_ings,
            equipment=raw.equipment or version_a.equipment,
            sop_steps=raw.sop_steps or version_a.sop_steps,
            cooking_temp_c=raw.cooking_temp_c,
            cooking_duration_min=raw.cooking_duration_min,
            assembly_instructions=raw.assembly_instructions,
            expected_yield=raw.expected_yield,
            portion_size_g_or_ml=raw.portion_size_g_or_ml if raw.portion_size_g_or_ml > 0 else total,
            indonesian_substitutions=raw.indonesian_substitutions,
            formulation_improvements=raw.formulation_improvements,
            storage_food_safety=raw.storage_food_safety or version_a.storage_food_safety,
            reconstruction_rationale=f"Derived from Version A for {default_title}.",
            ingredient_differences=raw.ingredient_differences,
            expected_sensory_differences=raw.expected_sensory_differences,
            production_complexity=raw.production_complexity,
            advantages=raw.advantages,
            disadvantages=raw.disadvantages,
            reference_urls=list(version_a.reference_urls),
            independent_source_count=version_a.independent_source_count,
            confidence_level=raw.confidence_level,
            validation_status="UNVALIDATED_RND_FORMULATION",
        )
