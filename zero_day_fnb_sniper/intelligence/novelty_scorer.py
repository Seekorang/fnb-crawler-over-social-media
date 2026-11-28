"""
Novelty scoring & priority gatekeeper (0-10) with configurable SQLite blacklists/whitelists
and recycled-trend suppression.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.config import get_settings
from zero_day_fnb_sniper.database.models import BlacklistRule
from zero_day_fnb_sniper.intelligence.schemas import (
    DiscoveredFoodCandidate,
    NoveltyEvaluationSchema,
)
from zero_day_fnb_sniper.llm.client import LLMCallMeta, LLMProvider

logger = logging.getLogger(__name__)

NOVELTY_SYSTEM_PROMPT = """You are a senior culinary innovation analyst evaluating whether a food or beverage candidate is genuinely novel for the Indonesian F&B market.

Score each sub-dimension strictly on 0.0 to 10.0:
- ingredient_originality: Are unusual, underutilized, or novel functional ingredients applied?
- flavor_uniqueness: Is the flavor pairing distinctive vs mainstream café offerings?
- technique_originality: Does it use innovative culinary/fermentation/extraction/pastry physics?
- concept_differentiation: Does the product format or experience stand apart?
- market_unsaturation: Is this concept NOT yet saturated in Indonesian cafes/bakeries/restaurants?

CRITICAL RULES:
1. Do NOT award high novelty solely because an article has a recent publication date.
2. Flag `is_recycled_trend=true` if this is merely a slight rebranding of an already viral mainstream staple (e.g., plain croffle, classic dalgona, ordinary brown sugar boba, standard matcha latte).
3. Only set `has_new_formulation_or_technique=true` when there is clear textual evidence of a genuinely distinct technique or ingredient transformation."""


@dataclass
class NoveltyVerdict:
    passed: bool
    novelty_score: float
    breakdown: dict[str, float]
    whitelisted_boost: bool
    matched_whitelist_terms: list[str]
    rejection_reason: str
    why_it_matters: str
    reasoning: str
    confidence_level: str


class NoveltyScorer:
    """Evaluates novelty (0-10) and enforces blacklist/whitelist & >=7.0 threshold rules."""

    def __init__(self, llm_client: LLMProvider, threshold: float | None = None) -> None:
        self.llm = llm_client
        settings = get_settings()
        self.threshold = threshold if threshold is not None else settings.novelty_threshold

    def _load_active_rules(self, session: Session) -> tuple[list[BlacklistRule], list[BlacklistRule]]:
        rules = session.scalars(select(BlacklistRule).where(BlacklistRule.active.is_(True))).all()
        blacklists = [r for r in rules if r.rule_type.upper() == "BLACKLIST"]
        whitelists = [r for r in rules if r.rule_type.upper() == "WHITELIST"]
        return blacklists, whitelists

    @staticmethod
    def _candidate_haystacks(cand: DiscoveredFoodCandidate) -> dict[str, str]:
        return {
            "PRODUCT": f"{cand.product_name} {cand.original_name}".lower(),
            "INGREDIENT": " ".join(cand.main_ingredients + cand.flavor_combinations).lower(),
            "CATEGORY": cand.food_category.value.lower(),
            "TECHNIQUE": " ".join(cand.cooking_techniques + [cand.technique_summary]).lower(),
            "DOMAIN": cand.original_source_url.lower(),
        }

    def evaluate(
        self,
        session: Session,
        candidate: DiscoveredFoodCandidate,
    ) -> tuple[NoveltyVerdict, LLMCallMeta]:
        user_prompt = (
            f"Evaluate novelty for:\n"
            f"Product: {candidate.product_name} ({candidate.original_name})\n"
            f"Origin: {candidate.country_of_origin}\n"
            f"Category: {candidate.food_category.value}\n"
            f"Description: {candidate.description}\n"
            f"Base: {candidate.base_component}\n"
            f"Main Ingredients: {', '.join(candidate.main_ingredients)}\n"
            f"Flavor Combinations: {', '.join(candidate.flavor_combinations)}\n"
            f"Techniques: {', '.join(candidate.cooking_techniques)}\n"
            f"Textures: {', '.join(candidate.texture_characteristics)}\n"
        )
        scored, meta = self.llm.complete_json(
            system_prompt=NOVELTY_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_model=NoveltyEvaluationSchema,
        )

        # Weighted deterministic recomputation blended with LLM holistic score
        weighted = (
            0.25 * scored.ingredient_originality
            + 0.25 * scored.flavor_uniqueness
            + 0.20 * scored.technique_originality
            + 0.15 * scored.concept_differentiation
            + 0.15 * scored.market_unsaturation
        )
        final_score = round(min(10.0, max(0.0, 0.7 * weighted + 0.3 * scored.overall_novelty_score)), 2)

        blacklists, whitelists = self._load_active_rules(session)
        haystacks = self._candidate_haystacks(candidate)

        matched_blacklist: list[BlacklistRule] = []
        for rule in blacklists:
            target = haystacks.get(rule.target_field.upper(), "")
            if rule.term.lower() in target:
                matched_blacklist.append(rule)

        matched_whitelist: list[str] = []
        for rule in whitelists:
            target = haystacks.get(rule.target_field.upper(), "")
            if rule.term.lower() in target:
                matched_whitelist.append(rule.term)

        whitelisted_boost = bool(matched_whitelist)
        if whitelisted_boost:
            final_score = round(min(10.0, final_score + 0.3), 2)

        breakdown = {
            "ingredient_originality": scored.ingredient_originality,
            "flavor_uniqueness": scored.flavor_uniqueness,
            "technique_originality": scored.technique_originality,
            "concept_differentiation": scored.concept_differentiation,
            "market_unsaturation": scored.market_unsaturation,
        }

        # Enforce blacklist & recycled-trend guardrails
        genuine_breakthrough = (
            scored.has_new_formulation_or_technique
            and (scored.technique_originality >= 7.5 or scored.ingredient_originality >= 7.5)
        )
        if matched_blacklist and not genuine_breakthrough:
            terms = ", ".join(r.term for r in matched_blacklist)
            return (
                NoveltyVerdict(
                    passed=False,
                    novelty_score=min(final_score, 5.5),
                    breakdown=breakdown,
                    whitelisted_boost=whitelisted_boost,
                    matched_whitelist_terms=matched_whitelist,
                    rejection_reason=f"Matched blacklist rule(s) [{terms}] without breakthrough technique/formulation",
                    why_it_matters=scored.why_it_matters,
                    reasoning=scored.reasoning,
                    confidence_level=scored.confidence_level,
                ),
                meta,
            )

        if scored.is_recycled_trend and not genuine_breakthrough:
            return (
                NoveltyVerdict(
                    passed=False,
                    novelty_score=min(final_score, 6.0),
                    breakdown=breakdown,
                    whitelisted_boost=whitelisted_boost,
                    matched_whitelist_terms=matched_whitelist,
                    rejection_reason="Recycled mainstream trend without genuinely new formulation or technique",
                    why_it_matters=scored.why_it_matters,
                    reasoning=scored.reasoning,
                    confidence_level=scored.confidence_level,
                ),
                meta,
            )

        passed = final_score >= self.threshold
        rejection = "" if passed else f"Novelty score {final_score:.2f} below threshold {self.threshold:.2f}"
        return (
            NoveltyVerdict(
                passed=passed,
                novelty_score=final_score,
                breakdown=breakdown,
                whitelisted_boost=whitelisted_boost,
                matched_whitelist_terms=matched_whitelist,
                rejection_reason=rejection,
                why_it_matters=scored.why_it_matters,
                reasoning=scored.reasoning,
                confidence_level=scored.confidence_level,
            ),
            meta,
        )
