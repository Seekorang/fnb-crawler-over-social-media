"""Phase 7 tests: 12-platform social media discovery, Reddit comment tree & YouTube deep parsers, multi-hop BFS web spider, and chart-embedded Executive PDF Dossier."""

from __future__ import annotations

from pathlib import Path

from zero_day_fnb_sniper.crawler.content_extractor import ExtractedWebDocument
from zero_day_fnb_sniper.crawler.crawl4ai_engine import Crawl4AIEngine, CrawlOutcome
from zero_day_fnb_sniper.crawler.deep_spider import DeepWebSpider, extract_prioritized_child_links
from zero_day_fnb_sniper.crawler.source_validator import ValidationVerdict
from zero_day_fnb_sniper.database.database import get_session
from zero_day_fnb_sniper.database.demo_seed import seed_demo_data
from zero_day_fnb_sniper.discovery.exa_search import SearchHit, SearchProvider
from zero_day_fnb_sniper.discovery.social_deep_discovery import (
    build_social_media_query_matrix,
    detect_social_platform,
    parse_reddit_thread_comments_json,
    parse_youtube_watch_html,
)
from zero_day_fnb_sniper.discovery.wide_web_crawler import (
    parse_google_news_rss_xml,
    parse_youtube_search_html,
)
from zero_day_fnb_sniper.intelligence.food_classifier import FoodClassifier
from zero_day_fnb_sniper.llm.client import FallbackLLMClient, LLMProvider, MissingLLMConfigError
from zero_day_fnb_sniper.recipes.recipe_optimizer import RecipeOptimizer
from zero_day_fnb_sniper.recipes.recipe_reconstructor import RecipeReconstructor
from zero_day_fnb_sniper.reports.data_export import (
    build_export_records,
    export_crawled_links_to_csv,
    fetch_all_crawled_sources,
)
from zero_day_fnb_sniper.reports.pdf_charts import (
    render_crawl_funnel_and_domain_atlas_png,
    render_cross_product_sensory_heatmap_png,
    render_economics_and_calibration_comparison_png,
    render_executive_leaderboard_chart,
    render_global_origin_and_quadrant_png,
    render_platform_crawl_chart,
    render_recipe_similarity_and_cost_png,
    render_sensory_radar_png,
)
from zero_day_fnb_sniper.reports.pdf_export import export_discoveries_to_pdf


def test_social_query_matrix_and_deep_social_parsers() -> None:
    matrix = build_social_media_query_matrix("Black Sesame Mochi Croissant", max_queries=14)
    platforms = {q.platform for q in matrix}
    assert {"TikTok", "Instagram", "YouTube", "Reddit", "Pinterest", "Naver Blog"}.issubset(platforms)

    assert detect_social_platform("https://www.tiktok.com/@chef/video/123") == "TikTok"
    assert detect_social_platform("https://www.instagram.com/reel/abc/") == "Instagram"
    assert detect_social_platform("https://youtu.be/xyz987") == "YouTube"
    assert detect_social_platform("https://blog.naver.com/seoulbakery/223") == "Naver Blog"
    assert detect_social_platform("https://tabelog.com/tokyo/A1304/") == "Tabelog JP"

    # Test deep Reddit nested comment tree parser
    reddit_thread_json = [
        {
            "data": {
                "children": [
                    {
                        "data": {
                            "author": "seoul_foodie",
                            "title": "Honest review of Seongsu Black Sesame Mochi Croissant",
                            "selftext": "Waited 25 mins, crust stayed super crisp!",
                            "score": 412,
                            "num_comments": 35,
                        }
                    }
                ]
            }
        },
        {
            "data": {
                "children": [
                    {
                        "kind": "t1",
                        "data": {
                            "body": "I tried recreating the recipe: 25g roasted black sesame paste + 20g glutinous rice flour!",
                            "score": 88,
                            "replies": {
                                "data": {
                                    "children": [
                                        {
                                            "kind": "t1",
                                            "data": {
                                                "body": "Confirmed! Adding a pinch of sea salt balances the nutty bitterness.",
                                                "score": 29,
                                                "replies": "",
                                            },
                                        }
                                    ]
                                }
                            },
                        },
                    }
                ]
            }
        },
    ]
    red_enrichment = parse_reddit_thread_comments_json(reddit_thread_json)
    assert red_enrichment.view_or_upvote_count == 412
    assert len(red_enrichment.public_comments) == 2
    assert "25g roasted black sesame paste" in red_enrichment.enriched_text

    # Test YouTube watch HTML ytInitialPlayerResponse recipe description parser
    yt_html = """
    <html><script>
    var ytInitialPlayerResponse = {"videoDetails": {
      "title": "How We Laminate Matcha Strawberry Croissants",
      "author": "Tokyo Pastry Atelier",
      "viewCount": "185400",
      "shortDescription": "Full Recipe: 500g T55 flour, 250g cultured butter, 18g Uji matcha, 120g strawberry compote."
    }};
    </script></html>
    """
    yt_enrichment = parse_youtube_watch_html(yt_html)
    assert yt_enrichment.author_or_channel == "Tokyo Pastry Atelier"
    assert yt_enrichment.view_or_upvote_count == 185400
    assert "500g T55 flour" in yt_enrichment.enriched_text


def test_multi_hop_bfs_deep_web_spider_follows_child_links() -> None:
    seed_url = "https://culinary-roundup.example.com/2026/seoul-new-bakery-launches"
    hop1_url = "https://culinary-roundup.example.com/recipes/black-sesame-croissant-recipe"
    hop2_url = "https://culinary-roundup.example.com/reviews/black-sesame-croissant-tasting-review"

    pages_html = {
        seed_url: f"""
            <html><head><title>Top Seoul Bakery Launches</title></head><body>
            <p>A comprehensive guide to new laminated pastries and espresso drinks in Seongsu Seoul this month.</p>
            <a href="/recipes/black-sesame-croissant-recipe">Full Black Sesame Croissant Recipe & Ingredients</a>
            <a href="/login">Sign in</a>
            </body></html>
        """,
        hop1_url: f"""
            <html><head><title>Black Sesame Croissant Recipe</title></head><body>
            <p>Detailed pastry formulation: 250g bread flour, 125g butter, 35g black sesame paste, baked at 190C for 18 minutes.</p>
            <a href="{hop2_url}">Read Customer Tasting Review & Star Ratings</a>
            </body></html>
        """,
        hop2_url: """
            <html><head><title>Customer Tasting Review</title>
            <script type="application/ld+json">
            {"@context":"https://schema.org","@type":"Recipe","aggregateRating":{"@type":"AggregateRating","ratingValue":"4.9","bestRating":"5","reviewCount":"92"}}
            </script></head><body>
            <p>Tasting notes: shatteringly crisp exterior, deep roasted sesame aroma, balanced sweetness 4.9/5.</p>
            </body></html>
        """,
    }

    extracted_links = extract_prioritized_child_links(pages_html[seed_url], seed_url, ["sesame"])
    assert hop1_url in extracted_links
    assert all("/login" not in u for u in extracted_links)

    class StubSpiderSearch(SearchProvider):
        provider_name = "stub"

        def search(self, query: str, num_results: int = 5, window_hours: int = 24, include_contents: bool = True):
            return ([SearchHit(title="Seed Roundup", url=seed_url)], False, 0.0)

    class StubMultiHopCrawler(Crawl4AIEngine):
        def fetch(self, url: str) -> CrawlOutcome:
            html = pages_html.get(url, "")
            return CrawlOutcome(
                url=url,
                title=url.split("/")[-1],
                raw_html=html,
                markdown_or_text=html,
                robots_allowed=True,
                extraction_status="extracted_trafilatura",
                http_status=200,
            )

    spider = DeepWebSpider(
        search_provider=StubSpiderSearch(),
        crawler=StubMultiHopCrawler(check_robots=False),
        max_depth=2,
        max_total_pages=10,
        max_pages_per_domain=5,
        domain_delay_sec=0.0,
    )
    crawled, tel = spider.crawl_ecosystem(topic="Black Sesame Croissant", max_social_queries=1)
    crawled_urls = [p.url for p in crawled]
    assert seed_url in crawled_urls
    assert hop1_url in crawled_urls
    assert hop2_url in crawled_urls
    assert tel.depth_0_seeds_crawled == 1
    assert tel.depth_1_plus_child_pages == 2
    assert tel.schema_ratings_found >= 1


def test_chart_embedded_executive_pdf_dossier_generation(temp_db_url: str, tmp_path: Path) -> None:
    with get_session(temp_db_url) as session:
        seed_demo_data(session)
        records = build_export_records(session)
        assert len(records) == 4

        # Verify all 4 high-DPI PNG chart builders output valid PNG bytes
        png1 = render_executive_leaderboard_chart(records).getvalue()
        png2 = render_platform_crawl_chart(records[0]["sources"]).getvalue()
        png3 = render_sensory_radar_png(records[0]["sensory_profile"]["dimensions"], records[0]["product_name"]).getvalue()
        ver_b = next(r for r in records[0]["recipes"] if r["version_code"] == "VERSION_B")
        png4 = render_recipe_similarity_and_cost_png(ver_b["similarity_breakdown"], records[0]["commercial_estimate"]).getvalue()

        for png in (png1, png2, png3, png4):
            assert png.startswith(b"\x89PNG")
            assert len(png) > 5000

        # Verify full crawled link registry + 4 end-of-report visual analytics charts
        all_crawled = fetch_all_crawled_sources(session, include_demo=True)
        assert len(all_crawled) >= 4
        csv_links = export_crawled_links_to_csv(session, include_demo=True)
        assert "https://" in csv_links

        end_png1 = render_crawl_funnel_and_domain_atlas_png(all_crawled, records).getvalue()
        end_png2 = render_cross_product_sensory_heatmap_png(records).getvalue()
        end_png3 = render_economics_and_calibration_comparison_png(records).getvalue()
        end_png4 = render_global_origin_and_quadrant_png(records).getvalue()
        for epng in (end_png1, end_png2, end_png3, end_png4):
            assert epng.startswith(b"\x89PNG")
            assert len(epng) > 8000

        out_pdf = tmp_path / "Master_Executive_Report.pdf"
        pdf_bytes = export_discoveries_to_pdf(session, output_path=out_pdf)
        assert out_pdf.exists()
        assert pdf_bytes.startswith(b"%PDF-")
        # Verify clickable /URI hyperlink annotations are embedded in the PDF
        assert b"/URI" in pdf_bytes
        # Verify standalone end-of-report visualizations folder is exported alongside PDF
        vis_dir = tmp_path / "visualizations"
        assert (vis_dir / "01_crawl_funnel_and_domains.png").exists()
        assert (vis_dir / "03_sensory_15dim_heatmap.png").exists()
        # Rich chart-embedded multi-page Unicode dossier must be substantial (> 250 KB)
        assert len(pdf_bytes) > 250_000


def test_zero_input_autonomous_nlp_fallback_and_resilient_feed_parsers() -> None:
    # 1. Verify Tier-3 AutonomousCulinaryNLPEngine activates seamlessly when Groq & Ollama are absent
    class OfflineProvider(LLMProvider):
        provider_name = "offline"
        model_name = "none"

        def complete_raw(self, system_prompt: str, user_prompt: str, json_mode: bool = True):
            raise MissingLLMConfigError("No API key configured")

    client = FallbackLLMClient(
        primary=OfflineProvider(),
        fallback=OfflineProvider(),
        allow_heuristic_fallback=True,
    )
    classifier = FoodClassifier(llm_client=client)
    doc = ExtractedWebDocument(
        url="https://seoul-bakery.example.kr/2026/yuzu-matcha-croissant",
        domain="seoul-bakery.example.kr",
        title="Seongsu Yuzu Matcha Laminated Croissant (성수 유자 말차 크루아상)",
        clean_text=(
            "Our new laminated pastry pairs ceremonial matcha cream with bright yuzu curd "
            "inside a flaky butter croissant shell. Customers praised the crispy exterior and "
            "refreshing citrus aroma without being too sweet."
        ),
        country="South Korea",
        published_at=None,
    )
    verdict = ValidationVerdict(accepted=True, credibility_score=0.78, is_advertisement=False)
    candidates, meta = classifier.extract_from_document(doc=doc, verdict=verdict)
    assert meta.provider == "autonomous_nlp"
    assert meta.model == "autonomous-culinary-nlp-v2"
    assert len(candidates) == 1
    assert candidates[0].country_of_origin == "South Korea"
    assert candidates[0].publication_date is None  # Never fabricates missing dates
    assert candidates[0].original_source_url == "https://seoul-bakery.example.kr/2026/yuzu-matcha-croissant"
    assert "matcha" in " ".join(candidates[0].main_ingredients).lower()

    # Verify Version A reconstruction + Version B/C DualOptimization dispatch cleanly under Autonomous NLP
    reconstructor = RecipeReconstructor(llm_client=client)
    ver_a, _comp, _ = reconstructor.reconstruct_version_a(
        candidates[0], source_recipes=[], verified_urls=[doc.url]
    )
    optimizer = RecipeOptimizer(llm_client=client)
    ver_b, ver_c, opt_meta = optimizer.optimize(candidates[0], ver_a)
    assert opt_meta.provider == "autonomous_nlp"
    assert ver_b.version_code == "VERSION_B"
    assert ver_c.version_code == "VERSION_C"
    assert len(ver_b.ingredients) >= 3

    # 2. Verify Atom <entry> feed parser (e.g. Eater XML) & YouTube ytInitialData search parser
    atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <title>Tokyo Hojicha Mochi Tart Launches in Shibuya</title>
        <link href="https://www.eater.com/2026/11/hojicha-mochi-tart" />
        <published>2026-11-27T10:00:00Z</published>
        <summary>Roasted hojicha ganache layered over chewy rice flour mochi in a crisp butter tart.</summary>
      </entry>
    </feed>
    """
    atom_hits = parse_google_news_rss_xml(atom_xml, provider_tag="specialty_feed:Eater")
    assert len(atom_hits) == 1
    assert atom_hits[0].url == "https://www.eater.com/2026/11/hojicha-mochi-tart"
    assert "hojicha" in atom_hits[0].snippet.lower()

    yt_search_html = """
    <html><script>
    var ytInitialData = {"contents":{"twoColumnSearchResultsRenderer":{"primaryContents":{"sectionListRenderer":{"contents":[{"itemSectionRenderer":{"contents":[{"videoRenderer":{"videoId":"abc987xyz","title":{"runs":[{"text":"Viral Pistachio Kunafa Espresso Latte Recipe"}]},"ownerText":{"runs":[{"text":"Barista Lab Seoul"}]},"viewCountText":{"simpleText":"94,200 views"},"detailedMetadataSnippets":[{"snippetText":{"runs":[{"text":"30g pistachio paste, 60ml espresso, 150ml whole milk, crispy kataifi topping."}]}}]}}]}}]}}}}};
    </script></html>
    """
    yt_hits = parse_youtube_search_html(yt_search_html)
    assert len(yt_hits) == 1
    assert yt_hits[0].url == "https://www.youtube.com/watch?v=abc987xyz"
    assert "30g pistachio paste" in yt_hits[0].raw_content


def test_social_engagement_parsers_dish_matched_recipes_and_macro_division() -> None:
    from zero_day_fnb_sniper.discovery.social_deep_discovery import (
        parse_instagram_public_html,
        parse_tiktok_public_html,
    )
    from zero_day_fnb_sniper.recipes.recipe_extractor import RecipeExtractor
    from zero_day_fnb_sniper.recipes.recipe_search import (
        RecipeReferenceDocument,
        extract_schema_org_recipe_card,
    )
    from zero_day_fnb_sniper.reports.data_export import classify_macro_division

    # 1. TikTok public rehydration stats extraction
    tt_html = """
    <html><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">
    {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": {
      "desc": "Strawberry Matcha Cloud Latte Recipe: 4g ceremonial matcha, 40ml warm water, 150ml oat milk, 45g strawberry puree!",
      "stats": {"playCount": 29400, "diggCount": 4597, "commentCount": 15, "shareCount": 248, "collectCount": "410"},
      "author": {"uniqueId": "mindfulronnie"},
      "authorStats": {"followerCount": 1200}
    }}}}}
    </script></html>
    """
    tt_soc = parse_tiktok_public_html(tt_html)
    assert tt_soc.views_count == 29400
    assert tt_soc.likes_count == 4597
    assert tt_soc.comment_count == 15
    assert tt_soc.shares_count == 248
    assert tt_soc.saves_count == 410
    assert tt_soc.author_or_channel == "@mindfulronnie"
    assert tt_soc.engagement_rate_pct is not None and tt_soc.engagement_rate_pct > 15.0

    # 2. Instagram public OpenGraph likes/comments/caption extraction
    ig_html = """
    <html><head>
      <meta property="og:title" content='Aladdin on Instagram: "Pistachio croissant recipe"' />
      <meta property="og:description" content='1,250 likes, 34 comments - tryaladdin on March 5, 2026: "Crispy pistachio kunafa croissant recipe: 85g bread flour, 45g butter, 35g pistachio paste."' />
    </head></html>
    """
    ig_soc = parse_instagram_public_html(ig_html)
    assert ig_soc.likes_count == 1250
    assert ig_soc.comment_count == 34
    assert ig_soc.author_or_channel == "@tryaladdin"

    # 3. Dish-matched Schema.org/Recipe extraction (Savory Chicken NEVER turns into Matcha Tea!)
    class OfflineProvider(LLMProvider):
        provider_name = "offline"
        model_name = "none"

        def complete_raw(self, system_prompt: str, user_prompt: str, json_mode: bool = True):
            raise MissingLLMConfigError("No API key")

    client = FallbackLLMClient(primary=OfflineProvider(), fallback=OfflineProvider(), allow_heuristic_fallback=True)
    classifier = FoodClassifier(llm_client=client)
    chicken_doc = ExtractedWebDocument(
        url="https://www.justonecookbook.com/yuzu-kosho-chicken/",
        domain="justonecookbook.com",
        title="Yuzu Kosho Chicken 柚子胡椒チキン",
        clean_text="Crispy pan-seared chicken thighs glazed with sake, ponzu, and citrusy yuzu kosho paste.",
        country="Japan",
    )
    cands, _ = classifier.extract_from_document(
        chicken_doc, ValidationVerdict(accepted=True, credibility_score=0.82, is_advertisement=False)
    )
    assert len(cands) == 1
    assert cands[0].food_category.value == "Savory food"
    assert classify_macro_division(cands[0].food_category.value, cands[0].product_name) == "MAKANAN"
    assert classify_macro_division("Tea and matcha", "Strawberry Matcha Cloud Latte") == "MINUMAN"

    recipe_html = """
    <html><script type="application/ld+json">
    {"@context":"https://schema.org","@type":"Recipe","name":"Yuzu Kosho Chicken",
     "recipeIngredient":["450 g boneless chicken thighs","15 ml sake","30 ml ponzu sauce","8 g yuzu kosho paste"],
     "recipeInstructions":[{"@type":"HowToStep","text":"Sear chicken skin-side down until golden crisp."},{"@type":"HowToStep","text":"Deglaze pan with sake, ponzu, and yuzu kosho."}]}
    </script></html>
    """
    card_txt = extract_schema_org_recipe_card(recipe_html)
    assert "450 g boneless chicken thighs" in card_txt
    extractor = RecipeExtractor(llm_client=client)
    ext_rec, _ = extractor.extract_from_reference(
        cands[0],
        RecipeReferenceDocument(
            url=chicken_doc.url, domain="justonecookbook.com", title="Yuzu Kosho Chicken", text=card_txt, source_type="recipe"
        ),
    )
    assert ext_rec is not None
    reconstructor = RecipeReconstructor(llm_client=client)
    ver_a, _c, _ = reconstructor.reconstruct_version_a(cands[0], [ext_rec], [chicken_doc.url])
    ing_names_joined = " ".join(i.ingredient_name for i in ver_a.ingredients)
    assert "chicken" in ing_names_joined
    assert "matcha" not in ing_names_joined


def test_non_ai_authenticity_gate_and_human_test_kitchen_verification() -> None:
    from zero_day_fnb_sniper.crawler.authenticity_filter import assess_non_ai_authenticity
    from zero_day_fnb_sniper.crawler.source_validator import SourceValidator

    validator = SourceValidator()

    # 1. Explicit AI hashtags, Midjourney prompts, TikTok aigcLabelType & Pinterest AI-modified must be REJECTED
    ai_hashtag_eval = assess_non_ai_authenticity(
        url="https://www.instagram.com/reel/xyz/",
        title="Dreamy Neon Croissant #aifood #midjourney",
        text="Created with AI --ar 9:16 --v 6",
    )
    assert ai_hashtag_eval.is_ai_generated is True
    assert ai_hashtag_eval.authenticity_badge == "REJECTED_AI_SYNTHETIC"

    tiktok_aigc_verdict = validator.validate(
        url="https://www.tiktok.com/@bot/video/999",
        title="Floating Cake",
        text="A surreal pastry concept shared online with dramatic lighting and glaze.",
        source_category="Social Media",
        raw_html='<script>{"aigcLabelType":1}</script>',
    )
    assert tiktok_aigc_verdict.accepted is False
    assert tiktok_aigc_verdict.is_ai_generated is True

    # 2. Anonymous zero-engagement AI-slop Pinterest pin must be REJECTED
    anon_pin = assess_non_ai_authenticity(
        url="https://www.pinterest.com/pin/123456/",
        title="Irresistible Pistachio Cream Croissants with a Delightful Perfection",
        text="Embark on a flavorful journey that will tantalize your taste buds.",
        creator_handle="",
        views_count=0,
        likes_count=0,
    )
    assert anon_pin.is_ai_generated is True

    # 3. Words containing 'ai' (Thai, Chai, Dairy, Grain) must NEVER false-trigger!
    human_chai = validator.validate(
        url="https://www.seriouseats.com/dirty-chai-thai-tea-espresso-latte",
        title="Dirty Masala Chai & Thai Tea Espresso Latte",
        text=(
            "Tested in our kitchen: steep 18g whole-grain roasted barley and black tea in 200ml whole dairy milk "
            "at 88C for 6 minutes before pulling a 36g double espresso shot."
        ),
        source_category="Food Publications",
        raw_html='<script type="application/ld+json">{"@type":"Recipe","author":{"@type":"Person","name":"Sho Spaeth"}}</script>',
    )
    assert human_chai.accepted is True
    assert human_chai.is_ai_generated is False
    assert human_chai.authenticity_badge == "HUMAN_TEST_KITCHEN"
    assert human_chai.human_author == "Sho Spaeth"

    # 4. Verified human social creator with real measured engagement
    human_creator = assess_non_ai_authenticity(
        url="https://www.tiktok.com/@mister.lewis/video/7661024733504310558",
        title="250g T55 flour, 125g cultured butter pistachio croissant lamination",
        text="Bake at 195C for 18 mins until honeycomb crumb sets.",
        creator_handle="@mister.lewis",
        views_count=508800,
        likes_count=36400,
    )
    assert human_creator.is_ai_generated is False
    assert human_creator.authenticity_badge == "HUMAN_CREATOR_VERIFIED"
    assert human_creator.human_authenticity_score >= 0.80

