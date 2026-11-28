"""Phase 3 tests: Stage-2 recipe search, metric conversion, 3-source reconstruction, Versions A/B/C, and SOP A-N."""

from __future__ import annotations

from zero_day_fnb_sniper.crawler.crawl4ai_engine import Crawl4AIEngine
from zero_day_fnb_sniper.discovery.exa_search import SearchHit, SearchProvider
from zero_day_fnb_sniper.intelligence.schemas import DiscoveredFoodCandidate, FoodCategory
from zero_day_fnb_sniper.recipes.recipe_extractor import RecipeExtractor, convert_to_metric
from zero_day_fnb_sniper.recipes.recipe_optimizer import RecipeOptimizer
from zero_day_fnb_sniper.recipes.recipe_reconstructor import RecipeReconstructor
from zero_day_fnb_sniper.recipes.recipe_search import RecipeReferenceDocument, RecipeSearcher
from zero_day_fnb_sniper.recipes.sop_generator import generate_standard_sop_markdown
from zero_day_fnb_sniper.tests.conftest import FakeLLMProvider


def _cand() -> DiscoveredFoodCandidate:
    return DiscoveredFoodCandidate(
        product_name="Black Sesame Mochi Latte",
        original_name="黒ごま餅ラテ",
        country_of_origin="Japan",
        food_category=FoodCategory.COFFEE_ESPRESSO,
        description="Double espresso topped with black sesame cream and stretchable rice mochi cloud.",
        main_ingredients=["espresso", "whole milk", "black sesame paste", "rice flour"],
        flavor_combinations=["roasted sesame", "espresso", "sweet cream"],
        cooking_techniques=["mochi steaming", "espresso extraction"],
        texture_characteristics=["creamy", "chewy mochi"],
        original_source_url="https://tokyo-cafe.jp/sesame-mochi-latte",
        base_component="Espresso Milk Beverage",
        flavor_summary="Black Sesame, Espresso",
        texture_summary="Velvety cream, chewy mochi",
        technique_summary="Steamed mochi paste & espresso",
    )


def test_metric_unit_standardization_and_vague_measure_guard() -> None:
    v1, u1, est1, _ = convert_to_metric(0.5, "kg", "0.5 kg", "bread flour")
    assert (v1, u1, est1) == (500.0, "g", False)

    v2, u2, est2, _ = convert_to_metric(1.0, "cup", "1 cup", "whole milk")
    assert (v2, u2, est2) == (240.0, "ml", True)

    v3, u3, est3, _ = convert_to_metric(1.0, "cup", "1 cup", "cake flour")
    assert (v3, u3, est3) == (120.0, "g", True)

    v4, u4, est4, note4 = convert_to_metric(None, "", "to taste", "sea salt")
    assert u4 == "g" and v4 > 0 and est4 is True
    assert "Estimated starting point" in note4

    v5, u5, est5, _ = convert_to_metric(None, "", "secukupnya", "gula aren syrup")
    assert u5 == "ml" and v5 > 0 and est5 is True


def test_recipe_searcher_never_fabricates_missing_sources() -> None:
    class SingleSourceSearch(SearchProvider):
        provider_name = "stub"

        def search(self, query: str, num_results: int = 6, window_hours: int = 24, include_contents: bool = True):
            return (
                [
                    SearchHit(
                        title="Original Black Sesame Mochi Latte",
                        url="https://only-one-blog.jp/sesame-latte",
                        raw_content="Ingredients: 60ml espresso, 150ml whole milk, 25g black sesame paste, 30g rice flour mochi. Whisk and layer.",
                    )
                ],
                False,
                0.0,
            )

    crawler = Crawl4AIEngine(check_robots=False)
    searcher = RecipeSearcher(SingleSourceSearch(), crawler=crawler)
    refs = searcher.search_references(_cand(), target_sources=3)
    # Only 1 unique domain exists -> must return strictly 1, NEVER fabricate 3!
    assert len(refs) == 1
    assert refs[0].url == "https://only-one-blog.jp/sesame-latte"


def test_three_source_reconstruction_versions_abc_and_sop_sections() -> None:
    cand = _cand()
    refs = [
        RecipeReferenceDocument("https://site-a.jp/r1", "site-a.jp", "Ref 1", "Espresso 60ml, milk 150ml, black sesame paste 20g", "search"),
        RecipeReferenceDocument("https://site-b.kr/r2", "site-b.kr", "Ref 2", "Espresso 50ml, milk 160ml, black sesame paste 25g", "search"),
        RecipeReferenceDocument("https://site-c.com/r3", "site-c.com", "Ref 3", "Espresso 60ml, milk 140ml, black sesame paste 30g", "search"),
    ]

    ref_recipe_payload = lambda esp, ses: {
        "source_url": "https://ref",
        "recipe_found": True,
        "title": "Sesame Mochi Latte",
        "ingredients": [
            {"ingredient_name": "espresso", "quantity": esp, "unit": "ml", "original_measure_text": f"{esp}ml", "role": "Base"},
            {"ingredient_name": "whole milk", "quantity": 150, "unit": "ml", "original_measure_text": "150ml", "role": "Base"},
            {"ingredient_name": "black sesame paste", "quantity": ses, "unit": "g", "original_measure_text": f"{ses}g", "role": "Flavor"},
            {"ingredient_name": "sea salt", "quantity": None, "unit": "", "original_measure_text": "a pinch", "role": "Flavor"},
        ],
        "preparation_steps": ["Pull double espresso.", "Steam milk and sesame cream.", "Top with warm mochi."],
        "cooking_temp_c": "93C espresso / 65C milk",
        "cooking_duration_min": "4 min",
        "equipment": ["Espresso machine", "Milk frother"],
        "expected_yield": "1 cup",
        "portion_size": "280 ml",
        "storage_notes": "Serve fresh; store mochi paste chilled up to 24h.",
    }

    reconstruct_payload = {
        "product_overview": "Layered black sesame cream espresso topped with molten mochi foam.",
        "ingredients": [
            {"ingredient_name": "espresso", "quantity": 60, "unit": "ml", "original_measure_text": "60ml", "role": "Base"},
            {"ingredient_name": "whole milk", "quantity": 150, "unit": "ml", "original_measure_text": "150ml", "role": "Base"},
            {"ingredient_name": "black sesame paste", "quantity": 25, "unit": "g", "original_measure_text": "25g", "role": "Flavor"},
            {"ingredient_name": "rice flour", "quantity": 20, "unit": "g", "original_measure_text": "20g", "role": "Texture"},
            {"ingredient_name": "sea salt", "quantity": 1.0, "unit": "g", "original_measure_text": "1g", "role": "Flavor"},
        ],
        "equipment": ["Espresso machine", "Small whisk", "Saucepan"],
        "sop_steps": ["Cook glutinous mochi slurry.", "Blend sesame paste into cold cream.", "Layer over iced milk and espresso."],
        "cooking_temp_c": "93C espresso; 85C mochi gelatinization",
        "cooking_duration_min": "6 min",
        "assembly_instructions": "Pour cold milk + sesame cream, add espresso shot, crown with mochi foam.",
        "expected_yield": "1 serving",
        "portion_size_g_or_ml": 256.0,
        "storage_food_safety": "Keep sesame cream below 4C; use within 48h.",
        "reconstruction_rationale": "Selected median 25g black sesame paste and 60ml double espresso across 3 references.",
        "formulation_improvements": ["Stabilize cream with 0.2% xanthan for delivery."],
        "confidence_level": "high",
    }

    dual_opt_payload = {
        "version_b": {
            "version_name": "VERSION B — INDONESIAN MARKET ADAPTATION",
            "product_overview": "Adapted with local single-origin Arabica, Gula Aren syrup, and local tepung ketan.",
            "ingredients": [
                {"ingredient_name": "espresso", "quantity": 60, "unit": "ml", "original_measure_text": "60ml", "role": "Base"},
                {"ingredient_name": "whole milk", "quantity": 150, "unit": "ml", "original_measure_text": "150ml", "role": "Base"},
                {"ingredient_name": "black sesame paste", "quantity": 22, "unit": "g", "original_measure_text": "22g", "role": "Flavor"},
                {"ingredient_name": "gula aren", "quantity": 15, "unit": "g", "original_measure_text": "15g", "role": "Flavor"},
                {"ingredient_name": "rice flour", "quantity": 20, "unit": "g", "original_measure_text": "20g", "role": "Texture"},
            ],
            "equipment": ["Espresso machine", "Blender"],
            "sop_steps": ["Infuse gula aren with local roasted sesame.", "Layer over iced milk and espresso."],
            "cooking_temp_c": "92C",
            "cooking_duration_min": "4 min",
            "assembly_instructions": "Pour gula aren base, ice, milk, sesame cream, espresso.",
            "expected_yield": "1 cup",
            "portion_size_g_or_ml": 267.0,
            "indonesian_substitutions": ["Replace imported syrup with local Gula Aren", "Use local Java Arabica"],
            "formulation_improvements": ["Higher ice tolerance for tropical takeout"],
            "storage_food_safety": "Refrigerate cream base at 4C.",
            "ingredient_differences": ["Added 15g Gula Aren; reduced black sesame from 25g to 22g"],
            "expected_sensory_differences": "Caramel palm notes soften sesame bitterness for local palate.",
            "production_complexity": 4,
            "advantages": ["Lower cost and accessible Indonesian pantry ingredients"],
            "disadvantages": ["Slightly darker color profile"],
            "confidence_level": "medium",
        },
        "version_c": {
            "version_name": "VERSION C — COMMERCIAL OPTIMIZATION",
            "product_overview": "Central-kitchen pre-batched black sesame emulsion and pump-dosed mochi cream.",
            "ingredients": [
                {"ingredient_name": "espresso", "quantity": 60, "unit": "ml", "original_measure_text": "60ml", "role": "Base"},
                {"ingredient_name": "whole milk", "quantity": 145, "unit": "ml", "original_measure_text": "145ml", "role": "Base"},
                {"ingredient_name": "black sesame paste", "quantity": 20, "unit": "g", "original_measure_text": "20g", "role": "Flavor"},
                {"ingredient_name": "gula aren", "quantity": 15, "unit": "g", "original_measure_text": "15g", "role": "Flavor"},
                {"ingredient_name": "heavy whipping cream", "quantity": 30, "unit": "ml", "original_measure_text": "30ml", "role": "Texture"},
            ],
            "equipment": ["Espresso machine", "iSi Whipper / Batch Tank"],
            "sop_steps": ["Batch 5L sesame cream daily.", "Dose 30ml cream + espresso in under 60s."],
            "cooking_temp_c": "4C cold batching",
            "cooking_duration_min": "1 min per order",
            "assembly_instructions": "Pump 15g gula aren, milk, espresso, top with 30ml whipped sesame cream.",
            "expected_yield": "1 cup (scales to 50 portions/batch)",
            "portion_size_g_or_ml": 270.0,
            "indonesian_substitutions": ["Batch-ready local dairy cream"],
            "formulation_improvements": ["60-second bar ticket speed"],
            "storage_food_safety": "72h refrigerated shelf life in sanitized dispenser.",
            "ingredient_differences": ["Swapped cooked mochi layer for cold-stabilized cream topping"],
            "expected_sensory_differences": "Lighter foam texture; faster mouthfeel dispersion.",
            "production_complexity": 3,
            "advantages": ["High consistency and multi-branch scalability"],
            "disadvantages": ["Loses warm elastic mochi pull"],
            "confidence_level": "medium",
        },
    }

    fake_llm = FakeLLMProvider(
        responses=[
            ref_recipe_payload(60, 20),
            ref_recipe_payload(50, 25),
            ref_recipe_payload(60, 30),
            reconstruct_payload,
            dual_opt_payload,
        ]
    )

    extractor = RecipeExtractor(fake_llm)
    extracted = [extractor.extract_from_reference(cand, ref)[0] for ref in refs]
    assert len(extracted) == 3

    reconstructor = RecipeReconstructor(fake_llm)
    ver_a, comparison, _ = reconstructor.reconstruct_version_a(
        cand, extracted, [r.url for r in refs]
    )
    assert ver_a.independent_source_count == 3
    assert ver_a.validation_status == "MULTI_SOURCE_RECONSTRUCTED_UNVALIDATED"
    assert "black sesame paste" in comparison["common_ingredients"]
    assert all(i.unit in ("g", "ml") for i in ver_a.ingredients)

    optimizer = RecipeOptimizer(fake_llm)
    ver_b, ver_c, _ = optimizer.optimize(cand, ver_a)
    assert ver_b.version_code == "VERSION_B"
    assert ver_c.version_code == "VERSION_C"

    sop_md = generate_standard_sop_markdown(cand.product_name, cand.original_name, ver_a)
    for letter in "ABCDEFGHIJKLMN":
        assert f"## {letter}." in sop_md


def test_zero_source_reconstruction_labeled_honestly() -> None:
    cand = _cand()
    fake_llm = FakeLLMProvider(
        responses=[
            {
                "product_overview": "Conceptual R&D starting formulation.",
                "ingredients": [
                    {"ingredient_name": "espresso", "quantity": 60, "unit": "ml", "original_measure_text": "60ml", "role": "Base"}
                ],
                "equipment": ["Espresso machine"],
                "sop_steps": ["Pull shot and test."],
                "cooking_temp_c": "93C",
                "cooking_duration_min": "3 min",
                "assembly_instructions": "Layer over ice.",
                "expected_yield": "1 cup",
                "portion_size_g_or_ml": 60.0,
                "storage_food_safety": "Serve immediately.",
                "reconstruction_rationale": "Inferred starting baseline; zero public recipes found.",
                "formulation_improvements": [],
                "confidence_level": "low",
            }
        ]
    )
    reconstructor = RecipeReconstructor(fake_llm)
    ver_a, _comp, _ = reconstructor.reconstruct_version_a(cand, [], [])
    assert ver_a.independent_source_count == 0
    assert ver_a.validation_status == "CONCEPTUAL_CULINARY_INFERENCE_NO_PUBLIC_RECIPE"
    assert ver_a.ingredients[0].is_estimated is True
