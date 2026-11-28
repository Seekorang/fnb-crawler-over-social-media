"""
Recipe extractor & deterministic metric unit standardizer (grams and milliliters).
Replaces vague measurements ("a little", "to taste", "secukupnya", "適量") with
explicit bench-testing numeric starting quantities flagged `is_estimated=True`.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from zero_day_fnb_sniper.intelligence.schemas import (
    DiscoveredFoodCandidate,
    ExtractedSourceRecipeSchema,
)
from zero_day_fnb_sniper.llm.client import LLMCallMeta, LLMProvider
from zero_day_fnb_sniper.recipes.recipe_search import RecipeReferenceDocument

logger = logging.getLogger(__name__)

RECIPE_EXTRACT_SYSTEM_PROMPT = """You are a culinary R&D technician extracting exact recipe quantities and instructions from a reference webpage.
RULES:
1. Extract ONLY what is present in the source document. If the page does NOT actually contain a recipe or ingredient details, set `recipe_found=false`.
2. Preserve original units/text in `original_measure_text` (e.g., "1/2 cup", "to taste", "2 tbsp", "150g").
3. Do NOT fabricate ingredients or steps that are not in the document.
4. Set `source_url` strictly to the provided verified reference URL."""

_LIQUID_HINTS = (
    "water",
    "milk",
    "cream",
    "espresso",
    "coffee",
    "tea",
    "juice",
    "syrup",
    "oil",
    "broth",
    "stock",
    "vinegar",
    "soda",
    "sparkling",
    "puree",
    "extract",
    "sauce",
)

_VAGUE_PATTERNS = re.compile(
    r"(to\s+taste|a\s+little|some|pinch|dash|handful|splash|drizzle|garnish|"
    r"secukupnya|sejumput|sedikit|약간|조금|적당량|適量|少許|少々|お好みで)",
    re.IGNORECASE,
)


def _is_liquid(ingredient_name: str) -> bool:
    low = (ingredient_name or "").lower()
    return any(tok in low for tok in _LIQUID_HINTS)


def convert_to_metric(
    quantity: float | None,
    unit: str,
    original_measure_text: str,
    ingredient_name: str,
) -> tuple[float, str, bool, str]:
    """
    Convert culinary measurement deterministically into grams (`g`) or milliliters (`ml`).
    Returns: (value_g_or_ml, metric_unit, is_estimated, estimation_note)
    """
    low_name = (ingredient_name or "").lower()
    raw_unit = (unit or "").strip().lower().rstrip(".")
    raw_text = (original_measure_text or "").strip()
    is_liquid = _is_liquid(low_name)

    if _VAGUE_PATTERNS.search(raw_text) or _VAGUE_PATTERNS.search(raw_unit) or quantity is None or quantity <= 0:
        if any(tok in low_name for tok in ("salt", "garam", "baking powder", "soda", "yeast", "spice", "matcha", "cinnamon")):
            return 1.5, "g", True, f"Estimated starting point for testing (original: {raw_text or 'unspecified'})"
        if is_liquid:
            return 15.0, "ml", True, f"Estimated starting point for testing (original: {raw_text or 'unspecified'})"
        return 10.0, "g", True, f"Estimated starting point for testing (original: {raw_text or 'unspecified'})"

    qty = float(quantity)
    if raw_unit in ("g", "gram", "grams", "gr"):
        return round(qty, 2), "g", False, ""
    if raw_unit in ("kg", "kilogram", "kilograms"):
        return round(qty * 1000.0, 2), "g", False, ""
    if raw_unit in ("mg",):
        return round(qty / 1000.0, 3), "g", False, ""
    if raw_unit in ("ml", "milliliter", "milliliters", "cc"):
        return round(qty, 2), "ml", False, ""
    if raw_unit in ("l", "liter", "liters", "litre", "litres"):
        return round(qty * 1000.0, 2), "ml", False, ""
    if raw_unit in ("oz", "ounce", "ounces"):
        if is_liquid:
            return round(qty * 29.57, 2), "ml", False, "Converted from fl oz"
        return round(qty * 28.35, 2), "g", False, "Converted from oz"
    if raw_unit in ("fl oz", "fluid ounce", "fluid ounces"):
        return round(qty * 29.57, 2), "ml", False, "Converted from fl oz"
    if raw_unit in ("lb", "lbs", "pound", "pounds"):
        return round(qty * 453.59, 2), "g", False, "Converted from lb"
    if raw_unit in ("cup", "cups", "c"):
        if is_liquid:
            return round(qty * 240.0, 2), "ml", True, "Standard 240ml cup conversion"
        if "flour" in low_name or "starch" in low_name:
            return round(qty * 120.0, 2), "g", True, "Cup-to-gram flour density estimate (120g/cup)"
        if "sugar" in low_name:
            return round(qty * 200.0, 2), "g", True, "Cup-to-gram sugar density estimate (200g/cup)"
        if "butter" in low_name:
            return round(qty * 227.0, 2), "g", True, "Cup-to-gram butter density estimate (227g/cup)"
        return round(qty * 150.0, 2), "g", True, "Cup-to-gram dry ingredient estimate (150g/cup)"
    if raw_unit in ("tbsp", "tablespoon", "tablespoons", "sdm"):
        if is_liquid:
            return round(qty * 15.0, 2), "ml", True, "15ml tablespoon conversion"
        if "sugar" in low_name or "butter" in low_name or "paste" in low_name:
            return round(qty * 14.0, 2), "g", True, "14g tablespoon density estimate"
        return round(qty * 8.0, 2), "g", True, "8g dry powder/herb tablespoon estimate"
    if raw_unit in ("tsp", "teaspoon", "teaspoons", "sdt"):
        if is_liquid:
            return round(qty * 5.0, 2), "ml", True, "5ml teaspoon conversion"
        if "salt" in low_name:
            return round(qty * 6.0, 2), "g", True, "6g salt teaspoon estimate"
        return round(qty * 3.0, 2), "g", True, "3g dry teaspoon density estimate"
    if raw_unit in ("shot", "shots"):
        return round(qty * 30.0, 2), "ml", True, "Standard 30ml espresso shot conversion"
    if raw_unit in ("egg", "eggs", "butir", "piece", "pieces", "pcs", "whole", ""):
        if "yolk" in low_name:
            return round(qty * 18.0, 2), "g", True, "18g average egg yolk weight"
        if "white" in low_name:
            return round(qty * 32.0, 2), "g", True, "32g average egg white weight"
        if "egg" in low_name or "telur" in low_name:
            return round(qty * 50.0, 2), "g", True, "50g average whole egg weight"
        if "leaf" in low_name or "leaves" in low_name or "lembar" in low_name:
            return round(qty * 2.0, 2), "g", True, "2g per aromatic leaf estimate"
        return round(qty * 25.0, 2), ("ml" if is_liquid else "g"), True, f"Estimated from piece count ({raw_text or qty})"

    return round(qty, 2), ("ml" if is_liquid else "g"), True, f"Unmapped unit '{unit}' treated as metric test baseline"


@dataclass
class StandardizedIngredient:
    ingredient_name: str
    original_measure_text: str
    quantity_value: float
    unit: str
    percentage_of_total: float = 0.0
    role: str = "Flavor"
    is_estimated: bool = False
    estimation_note: str = ""
    local_substitute: str = ""
    estimated_cost_idr: float | None = None
    price_verified: bool = False


@dataclass
class StandardizedRecipeModel:
    version_code: str
    version_name: str
    product_overview: str
    ingredients: list[StandardizedIngredient] = field(default_factory=list)
    equipment: list[str] = field(default_factory=list)
    sop_steps: list[str] = field(default_factory=list)
    cooking_temp_c: str = "Not documented"
    cooking_duration_min: str = "Not documented"
    assembly_instructions: str = ""
    expected_yield: str = "1 portion"
    portion_size_g_or_ml: float = 0.0
    indonesian_substitutions: list[str] = field(default_factory=list)
    formulation_improvements: list[str] = field(default_factory=list)
    storage_food_safety: str = ""
    reconstruction_rationale: str = ""
    ingredient_differences: list[str] = field(default_factory=list)
    expected_sensory_differences: str = ""
    production_complexity: int = 5
    advantages: list[str] = field(default_factory=list)
    disadvantages: list[str] = field(default_factory=list)
    reference_urls: list[str] = field(default_factory=list)
    independent_source_count: int = 0
    confidence_level: str = "medium"
    validation_status: str = "UNVALIDATED_RND_FORMULATION"
    similarity_to_original_pct: float | None = None
    similarity_breakdown: dict[str, float] = field(default_factory=dict)
    line_mapping: list[dict] = field(default_factory=list)


def recompute_percentages_and_portion(ingredients: list[StandardizedIngredient]) -> float:
    """Populate `percentage_of_total` across all ingredients and return total batch size."""
    total = sum(max(0.0, i.quantity_value) for i in ingredients)
    for ing in ingredients:
        ing.percentage_of_total = round((ing.quantity_value / total) * 100.0, 2) if total > 0 else 0.0
    return round(total, 2)


class RecipeExtractor:
    """Extracts and metric-standardizes recipe lines from each verified culinary reference."""

    def __init__(self, llm_client: LLMProvider) -> None:
        self.llm = llm_client

    def extract_from_reference(
        self,
        candidate: DiscoveredFoodCandidate,
        ref: RecipeReferenceDocument,
    ) -> tuple[StandardizedRecipeModel | None, LLMCallMeta]:
        user_prompt = (
            f"Extract the recipe details for '{candidate.product_name}' from this reference.\n"
            f"Verified Reference URL: {ref.url}\n"
            f"Reference Title: {ref.title}\n"
        )
        raw_recipe, meta = self.llm.complete_json(
            system_prompt=RECIPE_EXTRACT_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_model=ExtractedSourceRecipeSchema,
            untrusted_blocks=[ref.text],
        )
        if not raw_recipe.recipe_found or not raw_recipe.ingredients:
            return None, meta

        std_ings: list[StandardizedIngredient] = []
        for line in raw_recipe.ingredients:
            val, metric_u, is_est, note = convert_to_metric(
                line.quantity,
                line.unit,
                line.original_measure_text,
                line.ingredient_name,
            )
            std_ings.append(
                StandardizedIngredient(
                    ingredient_name=line.ingredient_name.strip().lower(),
                    original_measure_text=line.original_measure_text or f"{line.quantity or ''} {line.unit}".strip(),
                    quantity_value=val,
                    unit=metric_u,
                    role=line.role or "Flavor",
                    is_estimated=is_est,
                    estimation_note=note,
                )
            )
        total_weight = recompute_percentages_and_portion(std_ings)
        return (
            StandardizedRecipeModel(
                version_code="SOURCE_REF",
                version_name=raw_recipe.title or ref.title,
                product_overview=f"Extracted directly from reference: {ref.url}",
                ingredients=std_ings,
                equipment=raw_recipe.equipment,
                sop_steps=raw_recipe.preparation_steps,
                cooking_temp_c=raw_recipe.cooking_temp_c,
                cooking_duration_min=raw_recipe.cooking_duration_min,
                expected_yield=raw_recipe.expected_yield,
                portion_size_g_or_ml=total_weight,
                storage_food_safety=raw_recipe.storage_notes,
                reference_urls=[ref.url],
                independent_source_count=1,
                validation_status="SOURCE_EXTRACTED_REFERENCE",
            ),
            meta,
        )
