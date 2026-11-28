"""
Strict Pydantic v2 schemas for ZERO-DAY F&B SNIPER 2.0 intelligence & recipe stages.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class FoodCategory(str, Enum):
    COFFEE_ESPRESSO = "Coffee and espresso"
    NON_COFFEE_BEVERAGES = "Non-coffee beverages"
    TEA_MATCHA = "Tea and matcha"
    DESSERTS = "Desserts"
    BAKERY_PASTRIES = "Bakery and pastries"
    CAKES_CONFECTIONERY = "Cakes and confectionery"
    SAVORY_FOOD = "Savory food"
    STREET_FOOD = "Street food"
    FUSION_CUISINE = "Fusion cuisine"
    FUNCTIONAL_FOOD = "Functional food"
    NOVEL_INGREDIENTS = "Novel ingredients"
    COOKING_TECHNIQUES = "Cooking techniques"
    OTHER_INNOVATIONS = "Other food innovations"


def normalize_food_category(raw_value: str) -> FoodCategory:
    """Map slightly varied category text safely to one of the 13 exact FoodCategory values."""
    cleaned = (raw_value or "").strip().lower()
    for cat in FoodCategory:
        if cat.value.lower() == cleaned:
            return cat
    keyword_map = {
        "coffee": FoodCategory.COFFEE_ESPRESSO,
        "espresso": FoodCategory.COFFEE_ESPRESSO,
        "non-coffee": FoodCategory.NON_COFFEE_BEVERAGES,
        "beverage": FoodCategory.NON_COFFEE_BEVERAGES,
        "soda": FoodCategory.NON_COFFEE_BEVERAGES,
        "tea": FoodCategory.TEA_MATCHA,
        "matcha": FoodCategory.TEA_MATCHA,
        "dessert": FoodCategory.DESSERTS,
        "ice cream": FoodCategory.DESSERTS,
        "gelato": FoodCategory.DESSERTS,
        "bakery": FoodCategory.BAKERY_PASTRIES,
        "pastry": FoodCategory.BAKERY_PASTRIES,
        "croissant": FoodCategory.BAKERY_PASTRIES,
        "bread": FoodCategory.BAKERY_PASTRIES,
        "cake": FoodCategory.CAKES_CONFECTIONERY,
        "confectionery": FoodCategory.CAKES_CONFECTIONERY,
        "chocolate": FoodCategory.CAKES_CONFECTIONERY,
        "savory": FoodCategory.SAVORY_FOOD,
        "street": FoodCategory.STREET_FOOD,
        "fusion": FoodCategory.FUSION_CUISINE,
        "functional": FoodCategory.FUNCTIONAL_FOOD,
        "ingredient": FoodCategory.NOVEL_INGREDIENTS,
        "technique": FoodCategory.COOKING_TECHNIQUES,
        "fermentation": FoodCategory.COOKING_TECHNIQUES,
    }
    for kw, cat in keyword_map.items():
        if kw in cleaned:
            return cat
    return FoodCategory.OTHER_INNOVATIONS


class DiscoveredFoodCandidate(BaseModel):
    """Structured extraction of all 16 required discovery fields + flavor decomposition."""

    product_name: str = Field(..., min_length=2)
    original_name: str = Field(default="")
    country_of_origin: str = Field(..., min_length=2)
    food_category: FoodCategory
    description: str = Field(..., min_length=15)
    main_ingredients: list[str] = Field(default_factory=list)
    flavor_combinations: list[str] = Field(default_factory=list)
    cooking_techniques: list[str] = Field(default_factory=list)
    texture_characteristics: list[str] = Field(default_factory=list)
    presentation_appearance: str = Field(default="")
    original_source_url: str = Field(default="")
    publication_date: str | None = Field(default=None)
    original_product_launch_date: str | None = Field(default=None)
    image_urls: list[str] = Field(default_factory=list)
    source_credibility: float = Field(default=0.5, ge=0.0, le=1.0)
    supporting_references: list[str] = Field(default_factory=list)

    # Flavor decomposition components
    base_component: str = Field(..., min_length=2)
    flavor_summary: str = Field(..., min_length=2)
    texture_summary: str = Field(default="")
    technique_summary: str = Field(..., min_length=2)

    confidence_level: Literal["low", "medium", "high"] = "medium"
    is_genuine_food_innovation: bool = True
    evidence_excerpt: str = Field(default="")

    @field_validator("food_category", mode="before")
    @classmethod
    def _coerce_category(cls, v: object) -> FoodCategory:
        if isinstance(v, FoodCategory):
            return v
        return normalize_food_category(str(v))


class ExtractionBatchResponse(BaseModel):
    candidates: list[DiscoveredFoodCandidate] = Field(default_factory=list)


class NoveltyEvaluationSchema(BaseModel):
    ingredient_originality: float = Field(..., ge=0.0, le=10.0)
    flavor_uniqueness: float = Field(..., ge=0.0, le=10.0)
    technique_originality: float = Field(..., ge=0.0, le=10.0)
    concept_differentiation: float = Field(..., ge=0.0, le=10.0)
    market_unsaturation: float = Field(..., ge=0.0, le=10.0)
    overall_novelty_score: float = Field(..., ge=0.0, le=10.0)
    is_recycled_trend: bool = False
    has_new_formulation_or_technique: bool = False
    why_it_matters: str = Field(..., min_length=10)
    reasoning: str = Field(..., min_length=10)
    confidence_level: Literal["low", "medium", "high"] = "medium"


class TrendQualitativeSchema(BaseModel):
    commercial_adoption_signals: list[str] = Field(default_factory=list)
    emerging_vs_established: Literal["Emerging", "Early Growth", "Mainstream/Established", "Uncertain"] = "Uncertain"
    estimated_momentum_score: float = Field(..., ge=0.0, le=10.0)
    reasoning: str = Field(..., min_length=10)
    confidence_level: Literal["low", "medium", "high"] = "medium"


class SensoryDimensionScore(BaseModel):
    estimated_score: float = Field(..., ge=0.0, le=100.0)
    applicable: bool = True
    confidence_level: Literal["low", "medium", "high"] = "medium"
    supporting_evidence: str = Field(..., min_length=3)
    reasoning: str = Field(..., min_length=5)
    validation_status: Literal["AI_PREDICTED_UNTESTED"] = "AI_PREDICTED_UNTESTED"


class IngredientSynergySchema(BaseModel):
    why_combination_works: str = Field(..., min_length=10)
    dominant_flavor_ingredient: str = Field(..., min_length=2)
    balancing_ingredient: str = Field(..., min_length=2)
    aroma_ingredient: str = Field(..., min_length=2)
    texture_ingredient: str = Field(..., min_length=2)
    scientific_references_note: str = Field(
        default="Inferred from documented food-chemistry principles; requires sensory bench confirmation."
    )
    ingredient_contributions: dict[str, dict[str, float]] = Field(default_factory=dict)


class SensoryAnalysisLLMOutput(BaseModel):
    dimensions: dict[str, SensoryDimensionScore]
    base_element: str
    flavor_elements: list[str] = Field(default_factory=list)
    texture_elements: list[str] = Field(default_factory=list)
    technique_elements: list[str] = Field(default_factory=list)
    synergy: IngredientSynergySchema
    confidence_level: Literal["low", "medium", "high"] = "medium"


class RawIngredientLine(BaseModel):
    ingredient_name: str
    quantity: float | None = None
    unit: str = ""
    original_measure_text: str = ""
    role: str = "Flavor"


class ExtractedSourceRecipeSchema(BaseModel):
    source_url: str = ""
    recipe_found: bool = True
    title: str = ""
    ingredients: list[RawIngredientLine] = Field(default_factory=list)
    preparation_steps: list[str] = Field(default_factory=list)
    cooking_temp_c: str = "Not documented"
    cooking_duration_min: str = "Not documented"
    equipment: list[str] = Field(default_factory=list)
    expected_yield: str = "Not documented"
    portion_size: str = "Not documented"
    storage_notes: str = "Not documented"


class CommercialQualitativeSchema(BaseModel):
    suggested_selling_price_idr: float | None = Field(default=None, ge=0.0)
    production_difficulty: int = Field(default=5, ge=1, le=10)
    equipment_requirements: list[str] = Field(default_factory=list)
    indonesian_ingredient_availability: Literal["High", "Medium", "Low"] = "Medium"
    shelf_life_considerations: str = Field(default="")
    scalability_score: float = Field(default=5.0, ge=0.0, le=10.0)
    target_customers: list[str] = Field(default_factory=list)
    why_it_works_indonesia: str = Field(..., min_length=10)
    why_it_might_fail_indonesia: str = Field(..., min_length=10)
    confidence_level: Literal["low", "medium", "high"] = "medium"
