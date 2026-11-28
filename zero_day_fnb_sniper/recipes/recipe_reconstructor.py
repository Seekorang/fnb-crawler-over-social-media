"""
Multi-source recipe comparison and standardized Version A reconstruction engine.
"""

from __future__ import annotations

import logging
from statistics import median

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


class ReconstructedRecipeLLMOutput(BaseModel):
    product_overview: str
    ingredients: list[RawIngredientLine] = Field(default_factory=list)
    equipment: list[str] = Field(default_factory=list)
    sop_steps: list[str] = Field(default_factory=list)
    cooking_temp_c: str = "Not documented"
    cooking_duration_min: str = "Not documented"
    assembly_instructions: str = ""
    expected_yield: str = "1 portion"
    portion_size_g_or_ml: float = 200.0
    storage_food_safety: str = ""
    reconstruction_rationale: str = ""
    formulation_improvements: list[str] = Field(default_factory=list)
    confidence_level: str = "medium"


RECONSTRUCT_SYSTEM_PROMPT = """You are a lead Culinary R&D Formulator.
Reconstruct a standardized, reproducible VERSION A — ORIGINAL RECONSTRUCTION test recipe in metric units (grams `g` and milliliters `ml` ONLY).

RULES:
1. Never use vague quantities like "a little", "some", or "to taste". Give explicit numeric metric starting quantities for bench R&D testing.
2. When multiple source recipes are provided, compare their ingredient ratios and techniques and explain why the standardized proportions were chosen in `reconstruction_rationale`.
3. When ZERO public recipes were found, honestly state in `reconstruction_rationale` that the formulation is a culinary R&D inference from the product description (never claim it came from an official recipe!)."""


class RecipeReconstructor:
    """Compares 0..N source recipes and synthesizes standardized Version A formulation."""

    def __init__(self, llm_client: LLMProvider) -> None:
        self.llm = llm_client

    @staticmethod
    def summarize_source_comparison(source_recipes: list[StandardizedRecipeModel]) -> dict:
        """Compute deterministic ingredient overlap & ratio ranges across extracted sources."""
        if not source_recipes:
            return {
                "source_count": 0,
                "common_ingredients": [],
                "quantity_ranges": {},
                "technique_differences": ["No public recipe references found; R&D inference required."],
            }

        by_ing: dict[str, list[tuple[float, str]]] = {}
        for rec in source_recipes:
            for line in rec.ingredients:
                by_ing.setdefault(line.ingredient_name.lower(), []).append(
                    (line.quantity_value, line.unit)
                )

        common = [name for name, vals in by_ing.items() if len(vals) >= min(2, len(source_recipes))]
        ranges: dict[str, str] = {}
        for name, vals in by_ing.items():
            nums = [v[0] for v in vals]
            unit = vals[0][1]
            ranges[name] = f"{min(nums):.1f}–{max(nums):.1f}{unit} (median {median(nums):.1f}{unit})"

        temps = sorted({r.cooking_temp_c for r in source_recipes if r.cooking_temp_c != "Not documented"})
        return {
            "source_count": len(source_recipes),
            "common_ingredients": sorted(common),
            "quantity_ranges": ranges,
            "technique_differences": temps or ["Consistent preparation temperatures or undocumented"],
        }

    def reconstruct_version_a(
        self,
        candidate: DiscoveredFoodCandidate,
        source_recipes: list[StandardizedRecipeModel],
        verified_urls: list[str],
    ) -> tuple[StandardizedRecipeModel, dict, LLMCallMeta]:
        comparison = self.summarize_source_comparison(source_recipes)
        source_blocks: list[str] = []
        for idx, rec in enumerate(source_recipes, start=1):
            ing_text = ", ".join(
                f"{i.ingredient_name}: {i.quantity_value}{i.unit}" for i in rec.ingredients
            )
            steps_text = " | ".join(rec.sop_steps[:6])
            source_blocks.append(
                f"Reference {idx} ({rec.reference_urls[0] if rec.reference_urls else 'N/A'}):\n"
                f"Ingredients: {ing_text}\nTemp/Time: {rec.cooking_temp_c} / {rec.cooking_duration_min}\nSteps: {steps_text}"
            )

        user_prompt = (
            f"Product: {candidate.product_name} ({candidate.original_name})\n"
            f"Category: {candidate.food_category.value}\n"
            f"Description: {candidate.description}\n"
            f"Base: {candidate.base_component}\n"
            f"Main Ingredients: {', '.join(candidate.main_ingredients)}\n"
            f"Techniques: {', '.join(candidate.cooking_techniques)}\n"
            f"Independent Recipe References Found: {len(source_recipes)}\n"
            f"Comparison Summary: {comparison}\n\n"
            + ("\n\n".join(source_blocks) if source_blocks else "No public recipe references found; build an explicit starting test formulation.")
        )

        parsed, meta = self.llm.complete_json(
            system_prompt=RECONSTRUCT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_model=ReconstructedRecipeLLMOutput,
        )

        std_ings: list[StandardizedIngredient] = []
        no_recipe_mode = len(source_recipes) == 0
        for line in parsed.ingredients:
            val, metric_u, is_est, note = convert_to_metric(
                line.quantity,
                line.unit,
                line.original_measure_text,
                line.ingredient_name,
            )
            if no_recipe_mode and not is_est:
                is_est = True
                note = "Estimated starting point for testing (no public recipe found)"
            std_ings.append(
                StandardizedIngredient(
                    ingredient_name=line.ingredient_name.strip().lower(),
                    original_measure_text=line.original_measure_text or f"{val}{metric_u}",
                    quantity_value=val,
                    unit=metric_u,
                    role=line.role or "Flavor",
                    is_estimated=is_est,
                    estimation_note=note,
                )
            )
        total_batch = recompute_percentages_and_portion(std_ings)
        portion_val = parsed.portion_size_g_or_ml if parsed.portion_size_g_or_ml > 0 else total_batch

        if len(source_recipes) >= 3:
            val_status = "MULTI_SOURCE_RECONSTRUCTED_UNVALIDATED"
        elif len(source_recipes) >= 1:
            val_status = "LIMITED_SOURCE_RECONSTRUCTED_UNVALIDATED"
        else:
            val_status = "CONCEPTUAL_CULINARY_INFERENCE_NO_PUBLIC_RECIPE"

        model = StandardizedRecipeModel(
            version_code="VERSION_A",
            version_name="VERSION A — ORIGINAL RECONSTRUCTION",
            product_overview=parsed.product_overview,
            ingredients=std_ings,
            equipment=parsed.equipment,
            sop_steps=parsed.sop_steps,
            cooking_temp_c=parsed.cooking_temp_c,
            cooking_duration_min=parsed.cooking_duration_min,
            assembly_instructions=parsed.assembly_instructions,
            expected_yield=parsed.expected_yield,
            portion_size_g_or_ml=round(portion_val, 2),
            formulation_improvements=parsed.formulation_improvements,
            storage_food_safety=parsed.storage_food_safety,
            reconstruction_rationale=parsed.reconstruction_rationale,
            production_complexity=6,
            advantages=["Closest practical reproduction of original culinary concept"],
            disadvantages=["May rely on imported or labor-intensive specialty ingredients"],
            reference_urls=verified_urls,
            independent_source_count=len(source_recipes),
            confidence_level=parsed.confidence_level,
            validation_status=val_status,
        )
        return model, comparison, meta
