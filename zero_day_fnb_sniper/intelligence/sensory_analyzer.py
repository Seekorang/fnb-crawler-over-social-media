"""
Flavor & Sensory Intelligence Engine (15 dimensions, BASE/FLAVOR/TEXTURE/TECHNIQUE
decomposition, ingredient chemistry pairing synergy, and Human vs AI bench evaluation).
Strictly labels AI sensory scores as predictions (AI_PREDICTED_UNTESTED) and never
claims physical tasting.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.config import SENSORY_DIMENSIONS
from zero_day_fnb_sniper.database.models import HumanTastingResult, Ingredient, SensoryProfile
from zero_day_fnb_sniper.intelligence.schemas import (
    DiscoveredFoodCandidate,
    SensoryAnalysisLLMOutput,
    SensoryDimensionScore,
)
from zero_day_fnb_sniper.llm.client import LLMCallMeta, LLMProvider

logger = logging.getLogger(__name__)

SENSORY_SYSTEM_PROMPT = f"""You are a food scientist and sensory analyst.
Analyze the food/beverage formulation strictly from its ingredients, preparation techniques, and documented text.

MANDATORY REQUIREMENTS:
1. Score ALL 15 sensory dimensions (0-100): {", ".join(SENSORY_DIMENSIONS)}.
2. Every dimension MUST set `validation_status: "AI_PREDICTED_UNTESTED"` and include `applicable` (bool), `confidence_level` ("low"/"medium"/"high"), `supporting_evidence`, and `reasoning`.
3. NEVER claim you physically tasted the product.
4. Decompose into `base_element`, `flavor_elements`, `texture_elements`, `technique_elements`.
5. Provide `synergy` explaining WHY the ingredient combination works chemically/sensorially (e.g., astringency buffering via fats/proteins, volatile terpene lift, Maillard aromatics, acid-sugar contrast). Do NOT fabricate fake journal DOIs or citations.
6. In `synergy.ingredient_contributions`, map up to 5 key ingredients to their relative contribution weights across key sensory axes (e.g., {{"matcha": {{"bitterness": 75, "umami": 65, "aroma_intensity": 80}}}})."""


@dataclass
class SensoryEvaluationResult:
    dimensions: dict[str, dict]
    base_element: str
    flavor_elements: list[str]
    texture_elements: list[str]
    technique_elements: list[str]
    synergy_explanation: str
    dominant_flavor_ingredient: str
    balancing_ingredient: str
    aroma_ingredient: str
    texture_ingredient: str
    scientific_references_note: str
    ingredient_contributions: dict[str, dict[str, float]]
    confidence_level: str
    validation_status: str = "AI_PREDICTED_UNTESTED"


class SensoryAnalyzer:
    """Produces 15-dimension sensory predictions, ingredient synergy, and human-tasting comparisons."""

    def __init__(self, llm_client: LLMProvider) -> None:
        self.llm = llm_client

    def analyze(
        self,
        session: Session,
        candidate: DiscoveredFoodCandidate,
        recipe_context: str = "",
    ) -> tuple[SensoryEvaluationResult, LLMCallMeta]:
        user_prompt = (
            f"Produce a full 15-dimension sensory prediction and ingredient synergy breakdown for:\n"
            f"Product: {candidate.product_name} ({candidate.original_name})\n"
            f"Category: {candidate.food_category.value}\n"
            f"Base: {candidate.base_component}\n"
            f"Ingredients: {', '.join(candidate.main_ingredients)}\n"
            f"Flavors: {', '.join(candidate.flavor_combinations)}\n"
            f"Techniques: {', '.join(candidate.cooking_techniques)}\n"
            f"Textures: {', '.join(candidate.texture_characteristics)}\n"
            f"Description: {candidate.description}\n"
            f"{f'Recipe Context: {recipe_context}' if recipe_context else ''}"
        )
        parsed, meta = self.llm.complete_json(
            system_prompt=SENSORY_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_model=SensoryAnalysisLLMOutput,
        )

        # Normalize to ensure all 15 dimensions are present and strictly tagged AI_PREDICTED_UNTESTED
        normalized_dims: dict[str, dict] = {}
        raw_lookup = {k.lower().strip(): v for k, v in parsed.dimensions.items()}
        for dim in SENSORY_DIMENSIONS:
            score_obj = raw_lookup.get(dim)
            if score_obj is None:
                score_obj = SensoryDimensionScore(
                    estimated_score=0.0,
                    applicable=False,
                    confidence_level="low",
                    supporting_evidence="Not indicated in source recipe/description",
                    reasoning=f"Dimension '{dim}' is not a prominent factor in this product formulation.",
                    validation_status="AI_PREDICTED_UNTESTED",
                )
            d = score_obj.model_dump()
            d["validation_status"] = "AI_PREDICTED_UNTESTED"
            normalized_dims[dim] = d

        # Upsert any newly observed ingredients into the ingredient intelligence database
        self._upsert_ingredients(session, candidate)

        return (
            SensoryEvaluationResult(
                dimensions=normalized_dims,
                base_element=parsed.base_element or candidate.base_component,
                flavor_elements=parsed.flavor_elements or candidate.flavor_combinations,
                texture_elements=parsed.texture_elements or candidate.texture_characteristics,
                technique_elements=parsed.technique_elements or candidate.cooking_techniques,
                synergy_explanation=parsed.synergy.why_combination_works,
                dominant_flavor_ingredient=parsed.synergy.dominant_flavor_ingredient,
                balancing_ingredient=parsed.synergy.balancing_ingredient,
                aroma_ingredient=parsed.synergy.aroma_ingredient,
                texture_ingredient=parsed.synergy.texture_ingredient,
                scientific_references_note=parsed.synergy.scientific_references_note,
                ingredient_contributions=parsed.synergy.ingredient_contributions,
                confidence_level=parsed.confidence_level,
                validation_status="AI_PREDICTED_UNTESTED",
            ),
            meta,
        )

    @staticmethod
    def _upsert_ingredients(session: Session, candidate: DiscoveredFoodCandidate) -> None:
        for raw_ing in candidate.main_ingredients:
            name = (raw_ing or "").strip().lower()
            if not name or len(name) < 2:
                continue
            existing = session.scalar(select(Ingredient).where(Ingredient.name == name))
            if existing is None:
                session.add(
                    Ingredient(
                        name=name,
                        category=candidate.food_category.value,
                        flavor_characteristics_json=json.dumps(candidate.flavor_combinations[:3]),
                        texture_contributions_json=json.dumps(candidate.texture_characteristics[:2]),
                        common_pairings_json=json.dumps(
                            [i.lower() for i in candidate.main_ingredients if i.lower() != name][:5]
                        ),
                        indonesian_availability="Unknown",
                        unit_price_idr=None,
                        pricing_unit="kg",
                        price_verified=False,
                        price_source_note="Unverified — discovered ingredient without supplier price; edit in Dashboard",
                        culinary_science_notes="Discovered from product extraction; verify culinary properties.",
                    )
                )
        session.flush()


def compare_human_vs_ai(
    ai_dimensions: dict[str, dict],
    human_scores: dict[str, float],
) -> tuple[dict[str, dict[str, float]], float]:
    """Compute per-dimension AI vs human tasting deltas and Mean Absolute Error (MAE)."""
    deltas: dict[str, dict[str, float]] = {}
    abs_errors: list[float] = []
    for dim in SENSORY_DIMENSIONS:
        if dim not in human_scores or dim not in ai_dimensions:
            continue
        ai_entry = ai_dimensions[dim]
        if not ai_entry.get("applicable", True) and human_scores[dim] == 0:
            continue
        ai_val = float(ai_entry.get("estimated_score", 0.0))
        human_val = float(human_scores[dim])
        err = abs(human_val - ai_val)
        abs_errors.append(err)
        deltas[dim] = {
            "ai_predicted": round(ai_val, 1),
            "human_measured": round(human_val, 1),
            "delta_human_minus_ai": round(human_val - ai_val, 1),
            "abs_error": round(err, 1),
        }
    mae = round(sum(abs_errors) / len(abs_errors), 2) if abs_errors else 0.0
    return deltas, mae


def record_human_tasting(
    session: Session,
    discovery_id: int,
    version_tested: str,
    panelist_name: str,
    dimension_scores: dict[str, float],
    overall_score: float,
    sensory_notes: str = "",
) -> HumanTastingResult:
    """Persist actual bench tasting evaluation and compute MAE against AI sensory prediction."""
    profile = session.scalar(
        select(SensoryProfile).where(SensoryProfile.discovery_id == discovery_id)
    )
    ai_dims = json.loads(profile.dimensions_json) if profile else {}
    _, mae = compare_human_vs_ai(ai_dims, dimension_scores)

    row = HumanTastingResult(
        discovery_id=discovery_id,
        version_tested=version_tested,
        panelist_name=panelist_name.strip() or "R&D Panelist",
        dimensions_scores_json=json.dumps(dimension_scores),
        overall_score=round(float(overall_score), 1),
        sensory_notes=sensory_notes.strip(),
        mean_absolute_error_vs_ai=mae,
    )
    session.add(row)
    session.flush()
    return row
