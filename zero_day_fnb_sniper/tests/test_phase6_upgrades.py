"""Phase 6 tests: Wide-internet multi-channel crawler, popularity & customer review ratings, closest recipe, and 90-95% Indonesian similarity calibration."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select
from streamlit.testing.v1 import AppTest

from zero_day_fnb_sniper.config import SENSORY_DIMENSIONS, reload_settings
from zero_day_fnb_sniper.crawler.crawl4ai_engine import Crawl4AIEngine
from zero_day_fnb_sniper.database.database import get_session, init_db, reset_engine_cache
from zero_day_fnb_sniper.database.demo_seed import clear_demo_data, seed_demo_data
from zero_day_fnb_sniper.database.models import Discovery, PopularityReview, Recipe
from zero_day_fnb_sniper.discovery.exa_search import DiskTTLCache, SearchHit, SearchProvider, SearchProviderFactory
from zero_day_fnb_sniper.discovery.wide_web_crawler import (
    WideInternetSearchProvider,
    parse_google_news_rss_xml,
    parse_reddit_search_json,
)
from zero_day_fnb_sniper.intelligence.review_popularity_analyzer import (
    ReviewPopularityAnalyzer,
    compute_popularity_leaderboard,
    extract_schema_org_ratings,
)
from zero_day_fnb_sniper.intelligence.schemas import DiscoveredFoodCandidate, FoodCategory
from zero_day_fnb_sniper.notifications.telegram_bot import TelegramNotifier
from zero_day_fnb_sniper.pipeline import FnBIntelligencePipeline
from zero_day_fnb_sniper.recipes.recipe_extractor import StandardizedIngredient, StandardizedRecipeModel
from zero_day_fnb_sniper.recipes.similarity_calibrator import (
    calibrate_indonesian_recipe_to_target,
    find_closest_reference_recipe,
)
from zero_day_fnb_sniper.tests.conftest import FakeLLMProvider


def test_wide_internet_parsers_and_multi_channel_dedup(tmp_path: Path, monkeypatch) -> None:
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Seoul Bakery Unveils Pistachio Kataifi Brioche</title>
        <link>https://seoul-news.example.com/pistachio-brioche?utm_source=rss</link>
        <pubDate>Wed, 25 Nov 2026 08:00:00 GMT</pubDate>
        <description>&lt;p&gt;Crispy kataifi pistachio cream inside laminated brioche.&lt;/p&gt;</description>
        <source>Seoul Food Daily</source>
      </item>
    </channel></rss>"""
    rss_hits = parse_google_news_rss_xml(rss_xml)
    assert len(rss_hits) == 1
    assert rss_hits[0].provider == "google_news_rss"
    assert "Crispy kataifi" in rss_hits[0].snippet

    reddit_payload = {
        "data": {
            "children": [
                {
                    "data": {
                        "title": "Tried the Pistachio Kataifi Brioche in Seongsu - 9.5/10",
                        "permalink": "/r/Baking/comments/xyz123/pistachio_kataifi_brioche/",
                        "selftext": "Super flaky and nutty, not overly sweet!",
                        "subreddit_name_prefixed": "r/Baking",
                        "score": 340,
                        "num_comments": 48,
                        "created_utc": 1764050000,
                    }
                }
            ]
        }
    }
    red_hits = parse_reddit_search_json(reddit_payload)
    assert len(red_hits) == 1
    assert "upvotes=340" in red_hits[0].raw_content
    assert red_hits[0].url.startswith("https://www.reddit.com/r/Baking/")

    # Test WideInternetSearchProvider deduplicating identical canonical URLs across channels
    cache = DiskTTLCache(cache_dir=tmp_path / "wide_cache", ttl_hours=1)
    wide = WideInternetSearchProvider(
        cache=cache,
        enable_exa=False,
        enable_bing_rss=False,
        enable_youtube=False,
        enable_specialty_feeds=False,
    )
    with (
        patch(
            "zero_day_fnb_sniper.discovery.wide_web_crawler.fetch_duckduckgo_multi",
            return_value=[SearchHit(title="DDG Hit", url="https://seoul-news.example.com/pistachio-brioche")],
        ),
        patch(
            "zero_day_fnb_sniper.discovery.wide_web_crawler.fetch_google_news_rss",
            return_value=rss_hits,
        ),
        patch(
            "zero_day_fnb_sniper.discovery.wide_web_crawler.fetch_reddit_public_posts",
            return_value=red_hits,
        ),
    ):
        merged, cached, _cost = wide.search("Pistachio Kataifi Brioche", num_results=8)
        assert cached is False
        # Duplicate URL between DDG and Google News RSS must be collapsed to 1 + 1 Reddit = 2
        assert len(merged) == 2

    # Auto-fallback to WideInternetSearchProvider when EXA_API_KEY is empty
    monkeypatch.setenv("EXA_API_KEY", "")
    monkeypatch.setenv("SEARCH_PROVIDER", "exa")
    reload_settings()
    auto_prov = SearchProviderFactory.get_provider()
    assert auto_prov.provider_name == "wide_internet"


def test_schema_org_rating_extraction_and_honest_no_review_handling() -> None:
    html = """
    <html><head>
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "Recipe",
      "name": "Pistachio Kataifi Croissant",
      "aggregateRating": {"@type": "AggregateRating", "ratingValue": "4.8", "bestRating": "5", "reviewCount": "156"}
    }
    </script>
    </head><body>Delicious!</body></html>
    """
    measured = extract_schema_org_ratings(html, "https://recipes.example.com/pistachio")
    assert len(measured) == 1
    assert measured[0].rating_5 == 4.8
    assert measured[0].review_count == 156

    cand = DiscoveredFoodCandidate(
        product_name="Mystery Unreviewed Concept",
        original_name="Mystery Concept",
        country_of_origin="Japan",
        food_category=FoodCategory.DESSERTS,
        description="Brand new concept announced today with zero customer reviews yet.",
        main_ingredients=["cake flour", "unsalted butter"],
        flavor_combinations=["butter"],
        cooking_techniques=["baking"],
        texture_characteristics=["crisp"],
        original_source_url="https://press.example.jp/launch",
        base_component="Pastry",
        flavor_summary="Butter",
        texture_summary="Crisp",
        technique_summary="Baking",
    )

    class EmptyReviewSearch(SearchProvider):
        provider_name = "empty"

        def search(self, query: str, num_results: int = 6, window_hours: int = 24, include_contents: bool = True):
            return ([], False, 0.0)

    fake_llm = FakeLLMProvider(
        responses=[
            {
                "has_real_customer_feedback": False,
                "inferred_hedonic_score_100": None,
                "positive_highlights": [],
                "negative_complaints": [],
                "review_snippets": [],
            }
        ]
    )
    analyzer = ReviewPopularityAnalyzer(
        EmptyReviewSearch(), fake_llm, crawler=Crawl4AIEngine(check_robots=False)
    )
    res, _ = analyzer.analyze(cand, trend_score=7.2, existing_urls=[cand.original_source_url], existing_texts=["Press launch announcement only."])
    assert res.enjoyment_rating_5 is None
    assert res.rating_basis == "NO_PUBLIC_REVIEWS_AVAILABLE"
    assert res.popularity_score > 0.0


def test_closest_recipe_and_90_to_95_pct_indonesian_calibration() -> None:
    cand = DiscoveredFoodCandidate(
        product_name="Yuzu Koji Mascarpone Tart",
        original_name="柚子麹マスカルポーネタルト",
        country_of_origin="Japan",
        food_category=FoodCategory.DESSERTS,
        description="Crisp sable tart filled with yuzu curd, koji caramel, and whipped mascarpone.",
        main_ingredients=["cake flour", "unsalted butter", "mascarpone", "yuzu juice", "koji rice", "mirin"],
        flavor_combinations=["yuzu", "koji", "mascarpone"],
        cooking_techniques=["blind baking", "cold emulsification"],
        texture_characteristics=["crisp shell", "silky cream"],
        original_source_url="https://patisserie.jp/yuzu-koji-tart",
        base_component="Custard Tart",
        flavor_summary="Yuzu, Koji, Mascarpone",
        texture_summary="Crisp crust, smooth cream",
        technique_summary="Baked sable & whipped emulsion",
    )

    ref_low = StandardizedRecipeModel(
        version_code="SOURCE_REF",
        version_name="Plain Lemon Cookie",
        product_overview="Cookie",
        ingredients=[StandardizedIngredient("bread flour", "100g", 100.0, "g")],
        sop_steps=["Bake"],
        reference_urls=["https://other.com/lemon-cookie"],
    )
    ref_high = StandardizedRecipeModel(
        version_code="SOURCE_REF",
        version_name="Tokyo Yuzu Mascarpone Sablé Tart",
        product_overview="Tart",
        ingredients=[
            StandardizedIngredient("cake flour", "80g", 80.0, "g", role="Base"),
            StandardizedIngredient("unsalted butter", "45g", 45.0, "g", role="Base"),
            StandardizedIngredient("mascarpone", "90g", 90.0, "g", role="Structure"),
            StandardizedIngredient("yuzu juice", "25ml", 25.0, "ml", role="Flavor"),
        ],
        sop_steps=["Bake tart shell at 175C", "Whip mascarpone and fold yuzu curd"],
        cooking_temp_c="175C",
        reference_urls=["https://tokyo-baking.jp/yuzu-mascarpone-tart"],
    )
    ver_a = StandardizedRecipeModel(
        version_code="VERSION_A",
        version_name="VERSION A — ORIGINAL RECONSTRUCTION",
        product_overview="Original Yuzu Koji Mascarpone Tart",
        ingredients=[
            StandardizedIngredient("cake flour", "80g", 80.0, "g", role="Base"),
            StandardizedIngredient("unsalted butter", "45g", 45.0, "g", role="Base"),
            StandardizedIngredient("mascarpone", "90g", 90.0, "g", role="Structure"),
            StandardizedIngredient("yuzu juice", "25ml", 25.0, "ml", role="Flavor"),
            StandardizedIngredient("koji rice", "18g", 18.0, "g", role="Flavor"),
            StandardizedIngredient("mirin", "10ml", 10.0, "ml", role="Flavor"),
        ],
        sop_steps=["Bake shell", "Fold filling"],
    )

    closest = find_closest_reference_recipe(cand, [ref_low, ref_high], ver_a)
    assert closest.closest_url == "https://tokyo-baking.jp/yuzu-mascarpone-tart"
    assert closest.match_pct >= 70.0
    assert "Tart" in closest.closest_culinary_archetype

    ver_b, sim_report = calibrate_indonesian_recipe_to_target(ver_a, target_min=90.0, target_max=95.0)
    assert 90.0 <= sim_report.overall_similarity_pct <= 95.0
    assert ver_b.similarity_to_original_pct == sim_report.overall_similarity_pct
    adj_names = {i.ingredient_name for i in ver_b.ingredients}
    # Imported/non-Halal items (yuzu, koji, mirin, mascarpone) replaced with local Halal equivalents!
    assert "calamansi" in adj_names
    assert "cream cheese" in adj_names
    assert "honey" in adj_names
    assert "mirin" not in adj_names
    assert len(ver_b.line_mapping) >= 6


def test_demo_leaderboard_and_targeted_hunt_end_to_end(temp_db_url: str, monkeypatch) -> None:
    with get_session(temp_db_url) as session:
        seed_demo_data(session)
        board = compute_popularity_leaderboard(session, include_demo=True)
        assert len(board) == 4
        assert [row["rank"] for row in board] == [1, 2, 3, 4]
        assert board[0]["popularity_score"] >= board[1]["popularity_score"]
        # Every [DEMO] Version B recipe must be calibrated in [90.0%, 95.0%]
        for row in board:
            assert 90.0 <= float(row["indonesian_similarity_pct"]) <= 95.0

        # Verify updated Streamlit UI with leaderboard & side-by-side 90-95% view renders cleanly
    db_file = temp_db_url.replace("sqlite:///", "")
    monkeypatch.setenv("DATABASE_PATH", db_file)
    reset_engine_cache()
    reload_settings()

    app_path = Path(__file__).resolve().parents[1] / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=20)
    at.run()
    assert not at.exception
    at.sidebar.radio[0].set_value("4. Recipe Lab").run()
    assert not at.exception

    with get_session(temp_db_url) as session:
        clear_demo_data(session)
    reset_engine_cache()
