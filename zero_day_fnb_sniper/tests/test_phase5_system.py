"""Phase 5 tests: Full 15-step pipeline, PDF/CSV/JSON exports, Telegram alerts, APScheduler, and 6-page Streamlit AppTest."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select
from streamlit.testing.v1 import AppTest

from zero_day_fnb_sniper.config import SENSORY_DIMENSIONS
from zero_day_fnb_sniper.crawler.crawl4ai_engine import Crawl4AIEngine
from zero_day_fnb_sniper.database.database import get_session, init_db, reset_engine_cache
from zero_day_fnb_sniper.database.demo_seed import clear_demo_data, seed_demo_data
from zero_day_fnb_sniper.database.models import (
    CommercialEstimate,
    Discovery,
    ProcessingLog,
    Recipe,
    SensoryProfile,
    Source,
    TrendMetric,
)
from zero_day_fnb_sniper.discovery.exa_search import SearchHit, SearchProvider
from zero_day_fnb_sniper.notifications.telegram_bot import TelegramNotifier, format_discovery_telegram_message
from zero_day_fnb_sniper.pipeline import FnBIntelligencePipeline
from zero_day_fnb_sniper.reports.data_export import export_discoveries_to_csv, export_discoveries_to_json
from zero_day_fnb_sniper.reports.pdf_export import export_discoveries_to_pdf
from zero_day_fnb_sniper.scheduler.jobs import SniperScheduler
from zero_day_fnb_sniper.tests.conftest import FakeLLMProvider


def test_full_15_step_pipeline_end_to_end(temp_db_url: str, tmp_path: Path) -> None:
    class StubPipelineSearch(SearchProvider):
        provider_name = "stub_exa"

        def search(self, query: str, num_results: int = 6, window_hours: int = 24, include_contents: bool = True):
            if "recipe" in query or "레시피" in query or "ratio" in query:
                return (
                    [
                        SearchHit(
                            title="Seongsu Hojicha Black Garlic Brioche Recipe 1",
                            url="https://chef-notes.kr/hojicha-garlic-brioche",
                            raw_content=(
                                "Detailed pastry chef breakdown for Seongsu Hojicha Black Garlic Brioche. "
                                "Ingredients: 120g bread flour, 45g unsalted butter, 6g hojicha powder, "
                                "12g fermented black garlic puree, 1 whole egg, 3g instant yeast. "
                                "Bulk ferment cold overnight, laminate with hojicha butter sheet, proof and bake at 190C."
                            ),
                            published_date="2026-11-24T09:00:00Z",
                        ),
                        SearchHit(
                            title="Hojicha Black Garlic Pastry Technique 2",
                            url="https://baking-lab.jp/hojicha-black-garlic",
                            raw_content=(
                                "Japanese bakery test kitchen ratio for roasted hojicha laminated brioche with aged black garlic. "
                                "Formulation: 110g bread flour, 40g cultured unsalted butter, 5g roasted hojicha powder, "
                                "10g caramelized black garlic puree, 50ml whole milk. Fold twice and bake at 185C for 20 minutes."
                            ),
                            published_date="2026-11-24T12:00:00Z",
                        ),
                    ],
                    False,
                    0.005,
                )
            return (
                [
                    SearchHit(
                        title="Seoul Bakery Launches Black Garlic Hojicha Laminated Brioche",
                        url="https://seoul-eats.kr/black-garlic-hojicha-brioche",
                        raw_content=(
                            "An experimental bakery in Seongsu launched 흑마늘 호지차 브리오슈 combining "
                            "aged black garlic puree with roasted hojicha butter lamination for sweet umami pastry depth."
                        ),
                        published_date="2026-11-25T08:00:00Z",
                        image_urls=["https://seoul-eats.kr/img/brioche.jpg"],
                    ),
                    SearchHit(
                        title="Sponsored Cafe Review",
                        url="https://ads-blog.kr/sponsored-latte",
                        raw_content="Paid partnership #sponsored #ad use promo code CAFE10 for 10% off our iced latte menu today in Seoul!",
                        published_date="2026-11-25T09:00:00Z",
                    ),
                ],
                False,
                0.006,
            )

    dims_payload = {
        dim: {
            "estimated_score": 70.0 if dim in ("umami", "aroma_intensity", "crispiness", "richness") else 35.0,
            "applicable": dim != "spiciness",
            "confidence_level": "medium",
            "supporting_evidence": "Inferred from black garlic, hojicha, and laminated butter.",
            "reasoning": "Maillard + roasted tea + aged garlic aromatics.",
            "validation_status": "AI_PREDICTED_UNTESTED",
        }
        for dim in SENSORY_DIMENSIONS
    }

    fake_llm = FakeLLMProvider(
        responses=[
            # 1. Classification
            {
                "candidates": [
                    {
                        "product_name": "Black Garlic Hojicha Laminated Brioche",
                        "original_name": "흑마늘 호지차 브리오슈",
                        "country_of_origin": "South Korea",
                        "food_category": "Bakery and pastries",
                        "description": "Laminated brioche laminated with roasted hojicha butter and sweet balsamic black garlic glaze.",
                        "main_ingredients": ["bread flour", "unsalted butter", "hojicha powder", "black garlic", "egg"],
                        "flavor_combinations": ["black garlic", "hojicha", "browned butter"],
                        "cooking_techniques": ["laminated brioche", "thermal black garlic aging"],
                        "texture_characteristics": ["flaky exterior", "pillowy crumb"],
                        "presentation_appearance": "Swirled dark charcoal-amber spiral brioche",
                        "original_source_url": "https://seoul-eats.kr/black-garlic-hojicha-brioche",
                        "image_urls": ["https://seoul-eats.kr/img/brioche.jpg"],
                        "supporting_references": [],
                        "base_component": "Laminated Brioche",
                        "flavor_summary": "Black Garlic, Hojicha",
                        "texture_summary": "Crisp layers, tender crumb",
                        "technique_summary": "Laminated brioche with black garlic infusion",
                        "confidence_level": "high",
                        "is_genuine_food_innovation": True,
                    }
                ]
            },
            # 2. Novelty
            {
                "ingredient_originality": 9.0,
                "flavor_uniqueness": 8.8,
                "technique_originality": 8.2,
                "concept_differentiation": 8.6,
                "market_unsaturation": 9.1,
                "overall_novelty_score": 8.8,
                "is_recycled_trend": False,
                "has_new_formulation_or_technique": True,
                "why_it_matters": "Pairs fermented sweet black garlic umami with roasted hojicha in laminated pastry.",
                "reasoning": "Distinct savory-sweet pastry concept unseen in mainstream Indonesian bakeries.",
                "confidence_level": "high",
            },
            # 3. Recipe ref 1 (original discovery doc) - none/false
            {"source_url": "https://seoul-eats.kr/black-garlic-hojicha-brioche", "recipe_found": False, "ingredients": []},
            # 4. Recipe ref 2
            {
                "source_url": "https://chef-notes.kr/hojicha-garlic-brioche",
                "recipe_found": True,
                "title": "Hojicha Black Garlic Brioche",
                "ingredients": [
                    {"ingredient_name": "bread flour", "quantity": 120, "unit": "g", "original_measure_text": "120g", "role": "Base"},
                    {"ingredient_name": "unsalted butter", "quantity": 45, "unit": "g", "original_measure_text": "45g", "role": "Base"},
                    {"ingredient_name": "hojicha powder", "quantity": 6, "unit": "g", "original_measure_text": "6g", "role": "Flavor"},
                    {"ingredient_name": "black garlic", "quantity": 12, "unit": "g", "original_measure_text": "12g", "role": "Flavor"},
                    {"ingredient_name": "egg", "quantity": 1, "unit": "egg", "original_measure_text": "1 egg", "role": "Structure"},
                ],
                "preparation_steps": ["Mix dough", "Laminate with hojicha butter", "Bake 190C"],
                "cooking_temp_c": "190C",
                "cooking_duration_min": "18 min",
                "equipment": ["Dough sheeter", "Deck oven"],
                "expected_yield": "2 pastries",
                "portion_size": "115g",
                "storage_notes": "Ambient 24h",
            },
            # 5. Recipe ref 3
            {
                "source_url": "https://baking-lab.jp/hojicha-black-garlic",
                "recipe_found": True,
                "title": "Hojicha Garlic Laminate",
                "ingredients": [
                    {"ingredient_name": "bread flour", "quantity": 110, "unit": "g", "original_measure_text": "110g", "role": "Base"},
                    {"ingredient_name": "unsalted butter", "quantity": 40, "unit": "g", "original_measure_text": "40g", "role": "Base"},
                    {"ingredient_name": "hojicha powder", "quantity": 5, "unit": "g", "original_measure_text": "5g", "role": "Flavor"},
                    {"ingredient_name": "black garlic", "quantity": 10, "unit": "g", "original_measure_text": "10g", "role": "Flavor"},
                    {"ingredient_name": "whole milk", "quantity": 50, "unit": "ml", "original_measure_text": "50ml", "role": "Structure"},
                ],
                "preparation_steps": ["Cold bulk ferment", "Fold", "Bake 185C"],
                "cooking_temp_c": "185C",
                "cooking_duration_min": "20 min",
                "equipment": ["Stand mixer", "Oven"],
                "expected_yield": "2 pastries",
                "portion_size": "110g",
                "storage_notes": "Ambient 24h",
            },
            # 6. Version A reconstruction
            {
                "product_overview": "Standardized Black Garlic Hojicha Laminated Brioche test formula.",
                "ingredients": [
                    {"ingredient_name": "bread flour", "quantity": 115, "unit": "g", "original_measure_text": "115g", "role": "Base"},
                    {"ingredient_name": "unsalted butter", "quantity": 42, "unit": "g", "original_measure_text": "42g", "role": "Base"},
                    {"ingredient_name": "hojicha powder", "quantity": 5.5, "unit": "g", "original_measure_text": "5.5g", "role": "Flavor"},
                    {"ingredient_name": "black garlic", "quantity": 11, "unit": "g", "original_measure_text": "11g", "role": "Flavor"},
                    {"ingredient_name": "egg", "quantity": 50, "unit": "g", "original_measure_text": "50g", "role": "Structure"},
                ],
                "equipment": ["Stand mixer", "Dough sheeter", "Convection oven"],
                "sop_steps": ["Mix and chill dough", "Fold butter sheet", "Shape spirals and proof", "Bake at 188C"],
                "cooking_temp_c": "188C",
                "cooking_duration_min": "18 min",
                "assembly_instructions": "Brush baked spiral with warm black garlic glaze.",
                "expected_yield": "2 portions",
                "portion_size_g_or_ml": 223.5,
                "storage_food_safety": "Store in airtight display up to 24h.",
                "reconstruction_rationale": "Averaged ratios from 2 retrieved Korean & Japanese pastry references.",
                "formulation_improvements": ["Balance garlic sweetness with sea salt flake finish"],
                "confidence_level": "medium",
            },
            # 7. Dual optimization (Versions B & C)
            {
                "version_b": {
                    "version_name": "VERSION B — INDONESIAN MARKET ADAPTATION",
                    "product_overview": "Indonesian pastry adaptation adding Gula Aren glaze and local Cakra high-protein flour.",
                    "ingredients": [
                        {"ingredient_name": "bread flour", "quantity": 115, "unit": "g", "original_measure_text": "115g", "role": "Base"},
                        {"ingredient_name": "unsalted butter", "quantity": 40, "unit": "g", "original_measure_text": "40g", "role": "Base"},
                        {"ingredient_name": "hojicha powder", "quantity": 5, "unit": "g", "original_measure_text": "5g", "role": "Flavor"},
                        {"ingredient_name": "black garlic", "quantity": 9, "unit": "g", "original_measure_text": "9g", "role": "Flavor"},
                        {"ingredient_name": "gula aren", "quantity": 10, "unit": "g", "original_measure_text": "10g", "role": "Flavor"},
                    ],
                    "equipment": ["Spiral mixer", "Sheeter", "Deck oven"],
                    "sop_steps": ["Incorporate gula aren glaze", "Laminate and proof", "Bake 188C"],
                    "cooking_temp_c": "188C",
                    "cooking_duration_min": "18 min",
                    "assembly_instructions": "Glaze warm from oven.",
                    "expected_yield": "2 portions",
                    "portion_size_g_or_ml": 179.0,
                    "indonesian_substitutions": ["Use local Cakra Kembar flour and Java Gula Aren"],
                    "formulation_improvements": ["Crisp shell protection against humidity"],
                    "storage_food_safety": "Ambient 24h",
                    "ingredient_differences": ["Reduced black garlic to 9g and added 10g Gula Aren"],
                    "expected_sensory_differences": "Sweeter caramel-umami balance tailored to Indonesian cafe guests.",
                    "production_complexity": 6,
                    "advantages": ["Lower cost and friendlier flavor entry point"],
                    "disadvantages": ["Requires humidity-controlled storage"],
                    "confidence_level": "medium",
                },
                "version_c": {
                    "version_name": "VERSION C — COMMERCIAL OPTIMIZATION",
                    "product_overview": "Central-kitchen frozen par-baked dough lamination for cafe bake-off.",
                    "ingredients": [
                        {"ingredient_name": "bread flour", "quantity": 115, "unit": "g", "original_measure_text": "115g", "role": "Base"},
                        {"ingredient_name": "unsalted butter", "quantity": 38, "unit": "g", "original_measure_text": "38g", "role": "Base"},
                        {"ingredient_name": "hojicha powder", "quantity": 5, "unit": "g", "original_measure_text": "5g", "role": "Flavor"},
                        {"ingredient_name": "black garlic", "quantity": 8, "unit": "g", "original_measure_text": "8g", "role": "Flavor"},
                        {"ingredient_name": "gula aren", "quantity": 10, "unit": "g", "original_measure_text": "10g", "role": "Flavor"},
                    ],
                    "equipment": ["Central kitchen sheeter", "Blast freezer", "Outlet bake-off oven"],
                    "sop_steps": ["Laminate 100-unit tray centrally", "Blast freeze", "Proof & bake at outlet"],
                    "cooking_temp_c": "185C",
                    "cooking_duration_min": "16 min",
                    "assembly_instructions": "Apply pump-dosed glaze post-bake.",
                    "expected_yield": "2 portions",
                    "portion_size_g_or_ml": 176.0,
                    "indonesian_substitutions": ["Centralized butter-margarine hybrid for cost"],
                    "formulation_improvements": ["Frozen dough distribution across outlets"],
                    "storage_food_safety": "Frozen dough -18C up to 30 days.",
                    "ingredient_differences": ["Frozen par-proof formulation"],
                    "expected_sensory_differences": "Consistent uniform bake across outlets.",
                    "production_complexity": 4,
                    "advantages": ["Scalable central kitchen workflow"],
                    "disadvantages": ["Requires outlet proof-and-bake oven"],
                    "confidence_level": "medium",
                },
            },
            # 8. Trend
            {
                "commercial_adoption_signals": ["Launched in Seongsu specialty bakery; cross-posted on baking lab"],
                "emerging_vs_established": "Emerging",
                "estimated_momentum_score": 7.8,
                "reasoning": "Savory fermentation in laminated viennoiserie is still nascent in SE Asia.",
                "confidence_level": "medium",
            },
            # 9. Sensory
            {
                "dimensions": dims_payload,
                "base_element": "Laminated Brioche",
                "flavor_elements": ["Black Garlic", "Hojicha", "Browned Butter"],
                "texture_elements": ["Flaky layers", "Pillowy crumb"],
                "technique_elements": ["Butter lamination", "Thermal garlic aging"],
                "synergy": {
                    "why_combination_works": "Aged black garlic melanoidins echo hojicha roasted pyrazines and browned butter lactones.",
                    "dominant_flavor_ingredient": "Hojicha powder",
                    "balancing_ingredient": "Unsalted butter and black garlic",
                    "aroma_ingredient": "Hojicha roasted pyrazines",
                    "texture_ingredient": "Laminated bread flour crumb",
                    "scientific_references_note": "Standard Maillard & roasted tea synergy mechanism.",
                    "ingredient_contributions": {"hojicha powder": {"aroma_intensity": 80, "bitterness": 45}},
                },
                "confidence_level": "medium",
            },
            # 10. Commercial
            {
                "suggested_selling_price_idr": 48000.0,
                "production_difficulty": 6,
                "equipment_requirements": ["Dough sheeter", "Convection oven"],
                "indonesian_ingredient_availability": "Medium",
                "shelf_life_considerations": "24h ambient display; frozen laminated dough keeps 30 days.",
                "scalability_score": 7.4,
                "target_customers": ["Artisan bakery patrons", "Specialty coffee pairings"],
                "why_it_works_indonesia": "High novelty savory-sweet viennoiserie fits Jakarta/Bali specialty bakery boom.",
                "why_it_might_fail_indonesia": "Black garlic name requires consumer education to avoid pungent raw-garlic misconception.",
                "confidence_level": "medium",
            },
        ]
    )

    pipeline = FnBIntelligencePipeline(
        db_url=temp_db_url,
        search_provider=StubPipelineSearch(),
        llm_client=fake_llm,
        crawler=Crawl4AIEngine(check_robots=False),
        notifier=TelegramNotifier(bot_token="", chat_id=""),
    )
    summary = pipeline.run(tiers=["Tier 1"], languages=["ko"], max_queries=1, export_reports=False, send_telegram=False)

    assert summary["qualified_saved"] == 1
    assert summary["sources_rejected"] >= 1  # Sponsored post rejected!

    with get_session(temp_db_url) as session:
        disc = session.scalar(select(Discovery).where(Discovery.status == "qualified"))
        assert disc is not None
        assert disc.is_demo is False
        assert disc.original_source_url == "https://seoul-eats.kr/black-garlic-hojicha-brioche"
        assert session.scalar(select(SensoryProfile).where(SensoryProfile.discovery_id == disc.id)) is not None
        assert session.scalar(select(CommercialEstimate).where(CommercialEstimate.discovery_id == disc.id)) is not None
        assert session.scalar(select(TrendMetric).where(TrendMetric.discovery_id == disc.id)) is not None
        recipes = list(session.scalars(select(Recipe).where(Recipe.discovery_id == disc.id)).all())
        assert {r.version_code for r in recipes} >= {"VERSION_A", "VERSION_B", "VERSION_C"}
        assert len(session.scalars(select(ProcessingLog)).all()) >= 5

        # Verify PDF, CSV, JSON exports
        csv_text = export_discoveries_to_csv(session)
        assert "Black Garlic Hojicha Laminated Brioche" in csv_text
        assert "LIVE_DISCOVERY" in csv_text

        json_data = json.loads(export_discoveries_to_json(session))
        assert len(json_data) == 1
        assert json_data[0]["is_demo"] is False

        pdf_bytes = export_discoveries_to_pdf(session)
        assert pdf_bytes.startswith(b"%PDF-")
        assert len(pdf_bytes) > 1000


def test_telegram_formatting_thresholds_and_demo_blocking(temp_db_url: str) -> None:
    with get_session(temp_db_url) as session:
        # Seed demo data -> Telegram MUST strictly block all is_demo=True records!
        seed_demo_data(session)
        notifier = TelegramNotifier(bot_token="123:abc", chat_id="-100123")
        with patch.object(notifier, "send_text", return_value=True) as mock_send:
            res_demo = notifier.dispatch_high_priority_alerts(session, min_novelty=0.0, min_commercial=0.0)
            assert res_demo["eligible"] == 0
            assert mock_send.call_count == 0

        # Add one real qualified discovery -> sends once, then suppressed on 2nd run
        d = Discovery(
            product_name="Pandanglass Espresso Cloud",
            original_name="Pandan Espresso",
            country_of_origin="Indonesia",
            geographic_tier="Tier 3",
            food_category="Coffee and espresso",
            description="Clarified pandan espresso tonic.",
            original_source_url="https://manual.co.id/pandan-espresso",
            signature_hash="sig_tg_real_1",
            novelty_score=8.5,
            trend_score=7.8,
            commercial_score=8.4,
            opportunity_score=8.2,
            status="qualified",
            is_demo=False,
        )
        session.add(d)
        session.flush()

        msg = format_discovery_telegram_message(d, None, None, None)
        assert "NEW FOOD DISCOVERY" in msg
        assert "Novelty score: 8.5/10" in msg
        assert "https://manual.co.id/pandan-espresso" in msg

        with patch.object(notifier, "send_text", return_value=True) as mock_send:
            r1 = notifier.dispatch_high_priority_alerts(session)
            assert r1["sent"] == 1
            r2 = notifier.dispatch_high_priority_alerts(session)
            assert r2["eligible"] == 0  # Anti-spam: already notified_at!


def test_apscheduler_registers_6h_and_daily_jobs() -> None:
    sched = SniperScheduler(blocking=False)
    sched.configure_jobs()
    ids = sched.get_job_ids()
    assert "rolling_discovery_pipeline" in ids
    assert "daily_consolidated_report" in ids


def test_streamlit_all_6_pages_render_without_exceptions(temp_db_url: str, monkeypatch) -> None:
    db_file = temp_db_url.replace("sqlite:///", "")
    monkeypatch.setenv("DATABASE_PATH", db_file)
    reset_engine_cache()
    from zero_day_fnb_sniper.config import reload_settings

    reload_settings()
    init_db(temp_db_url, seed_reference=True)
    with get_session(temp_db_url) as session:
        seed_demo_data(session)

    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=20)
    at.run()
    assert not at.exception

    for page_name in (
        "1. Global Discovery",
        "2. Trend Intelligence",
        "3. Flavor Intelligence",
        "4. Recipe Lab",
        "5. Product Opportunity",
        "6. Source Library",
    ):
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception, f"Exception on Streamlit page {page_name}: {at.exception}"

    with get_session(temp_db_url) as session:
        clear_demo_data(session)
    reset_engine_cache()
