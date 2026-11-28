"""
Structured food discovery extractor & 13-category classifier.
Extracts all 16 required discovery fields, keeps original-language names alongside
English translations, and enforces strict URL provenance.
"""

from __future__ import annotations

import logging

from zero_day_fnb_sniper.config import FOOD_CATEGORIES, get_country_tier_map
from zero_day_fnb_sniper.crawler.content_extractor import ExtractedWebDocument
from zero_day_fnb_sniper.crawler.source_validator import ValidationVerdict
from zero_day_fnb_sniper.intelligence.schemas import (
    DiscoveredFoodCandidate,
    ExtractionBatchResponse,
)
from zero_day_fnb_sniper.llm.client import LLMCallMeta, LLMProvider, filter_verified_urls

logger = logging.getLogger(__name__)

CLASSIFIER_SYSTEM_PROMPT = f"""You are a senior culinary R&D researcher and food scientist.
Analyze the provided public web document and extract genuinely emerging or distinctive food & beverage products, ingredients, or preparation techniques.

RULES:
1. Classify `food_category` into EXACTLY ONE of these 13 categories:
   {", ".join(FOOD_CATEGORIES)}
2. Always preserve the `original_name` in its native script/language (Korean, Japanese, Traditional/Simplified Chinese, Indonesian, French, Italian, etc.) alongside an accurate English `product_name`.
3. Decompose each product into `base_component`, `flavor_summary`, `texture_summary`, and `technique_summary`.
4. Only extract factual details supported by the document. If a launch date or publication date is NOT explicitly stated in the text/metadata, set it to null — NEVER invent dates.
5. Set `original_source_url` ONLY to the provided document URL. Do NOT invent or guess any URLs.
6. Reject generic restaurant openings, lifestyle fluff, or non-food items by returning an empty `candidates` list (or `is_genuine_food_innovation: false`)."""


class FoodClassifier:
    """Extracts and classifies food innovation candidates from validated web documents."""

    def __init__(self, llm_client: LLMProvider) -> None:
        self.llm = llm_client
        self.tier_map = get_country_tier_map()

    def extract_from_document(
        self,
        doc: ExtractedWebDocument,
        verdict: ValidationVerdict,
    ) -> tuple[list[DiscoveredFoodCandidate], LLMCallMeta]:
        """Extract structured DiscoveredFoodCandidate records from a single validated web document."""
        pub_str = doc.published_at.isoformat() if doc.published_at else "Not documented"
        user_prompt = (
            f"Analyze this public web article and extract up to 2 concrete F&B innovations.\n"
            f"Verified Source URL: {doc.url}\n"
            f"Country Hint: {doc.country}\n"
            f"Language: {doc.language}\n"
            f"Source Category: {doc.source_category}\n"
            f"Source Credibility: {verdict.credibility_score}\n"
            f"Verified Publication Date Metadata: {pub_str}\n"
            f"Title: {doc.title}\n"
        )
        parsed, meta = self.llm.complete_json(
            system_prompt=CLASSIFIER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            schema_model=ExtractionBatchResponse,
            untrusted_blocks=[doc.clean_text],
        )

        allowed_urls = {doc.url, *doc.image_urls}
        verified_candidates: list[DiscoveredFoodCandidate] = []
        for cand in parsed.candidates:
            if not cand.is_genuine_food_innovation:
                continue
            cand.original_source_url = doc.url
            cand.source_credibility = verdict.credibility_score
            if doc.published_at and not cand.publication_date:
                cand.publication_date = doc.published_at.isoformat()
            cand.image_urls = filter_verified_urls(cand.image_urls or doc.image_urls, allowed_urls)
            cand.supporting_references = filter_verified_urls(
                [doc.url, *cand.supporting_references], {doc.url}
            )
            if not cand.original_name:
                cand.original_name = cand.product_name
            verified_candidates.append(cand)

        return verified_candidates, meta

    def resolve_geographic_tier(self, country: str) -> str:
        """Map extracted country name to Tier 1 / Tier 2 / Tier 3."""
        info = self.tier_map.get((country or "").strip().lower())
        if info:
            return info["tier"]
        return "Tier 2"
