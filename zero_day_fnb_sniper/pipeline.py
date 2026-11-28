"""
End-to-end 15-step intelligence pipeline for ZERO-DAY F&B SNIPER 2.0:
1. Generate multilingual queries
2. Execute search (Exa primary / configurable fallback)
3. Retrieve URLs, metadata, and extracted contents
4. Secondary crawl via Crawl4AI/Trafilatura when needed
5. Normalize & 5-layer deduplicate
6. Structured extraction & 13-category classification
7. Novelty & trend scoring
8. Reject low-quality/ads/recycled candidates
9. Second-stage recipe research
10. Compare >=3 independent recipe references where available
11. Reconstruct standardized recipes (Versions A/B/C + SOP A-N)
12. Generate 15-dim sensory analysis & Indonesian commercial estimates
13. Store results in SQLite
14. Generate reports (optional export bundle)
15. Dispatch high-quality discoveries to Telegram
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from zero_day_fnb_sniper.config import PACKAGE_DIR, get_settings
from zero_day_fnb_sniper.crawler.content_extractor import ContentExtractor, parse_optional_datetime
from zero_day_fnb_sniper.crawler.crawl4ai_engine import Crawl4AIEngine
from zero_day_fnb_sniper.crawler.deep_spider import DeepCrawledPage, DeepWebSpider
from zero_day_fnb_sniper.crawler.source_validator import SourceValidator
from zero_day_fnb_sniper.database.database import get_session, init_db
from zero_day_fnb_sniper.database.deduplication import (
    DeduplicationEngine,
    canonicalize_url,
    compute_content_hash,
    compute_signature_hash,
)
from zero_day_fnb_sniper.database.models import (
    CommercialEstimate,
    Discovery,
    Ingredient,
    PopularityReview,
    ProcessingLog,
    Recipe,
    RecipeIngredient,
    SearchHistory,
    SensoryProfile,
    Source,
    TrendMetric,
    utc_now,
)
from zero_day_fnb_sniper.discovery.exa_search import SearchHit, SearchProvider, SearchProviderFactory
from zero_day_fnb_sniper.discovery.multilingual_search import (
    DiscoveredSearchRecord,
    MultilingualDiscoveryEngine,
)
from zero_day_fnb_sniper.discovery.query_generator import DiscoveryQuery
from zero_day_fnb_sniper.discovery.social_deep_discovery import (
    compute_engagement_rate,
    detect_social_platform,
    enrich_social_url_deep,
    is_social_media_platform,
)
from zero_day_fnb_sniper.discovery.source_discovery import classify_source_category, extract_domain
from zero_day_fnb_sniper.intelligence.commercial_analyzer import CommercialAnalyzer, _lookup_ingredient
from zero_day_fnb_sniper.intelligence.food_classifier import FoodClassifier
from zero_day_fnb_sniper.intelligence.novelty_scorer import NoveltyScorer
from zero_day_fnb_sniper.intelligence.review_popularity_analyzer import ReviewPopularityAnalyzer
from zero_day_fnb_sniper.intelligence.sensory_analyzer import SensoryAnalyzer
from zero_day_fnb_sniper.intelligence.trend_analyzer import TrendAnalyzer
from zero_day_fnb_sniper.llm.client import LLMCallMeta, LLMProvider, get_llm_client
from zero_day_fnb_sniper.notifications.telegram_bot import TelegramNotifier
from zero_day_fnb_sniper.recipes.recipe_extractor import RecipeExtractor, StandardizedRecipeModel
from zero_day_fnb_sniper.recipes.recipe_optimizer import RecipeOptimizer
from zero_day_fnb_sniper.recipes.recipe_reconstructor import RecipeReconstructor
from zero_day_fnb_sniper.recipes.recipe_search import RecipeReferenceDocument, RecipeSearcher
from zero_day_fnb_sniper.recipes.similarity_calibrator import find_closest_reference_recipe
from zero_day_fnb_sniper.recipes.sop_generator import generate_standard_sop_markdown
from zero_day_fnb_sniper.reports.data_export import export_discoveries_to_csv, export_discoveries_to_json
from zero_day_fnb_sniper.reports.pdf_export import export_discoveries_to_pdf

logger = logging.getLogger(__name__)


def _log_step(
    session: Session,
    run_id: str,
    stage: str,
    status: str = "SUCCESS",
    message: str = "",
    discovery_id: int | None = None,
    meta: LLMCallMeta | None = None,
    evidence_urls: list[str] | None = None,
    level: str = "INFO",
) -> None:
    session.add(
        ProcessingLog(
            run_id=run_id,
            phase_stage=stage,
            level=level,
            discovery_id=discovery_id,
            provider=meta.provider if meta else "system",
            model_used=meta.model if meta else "",
            prompt_tokens=meta.prompt_tokens if meta else 0,
            completion_tokens=meta.completion_tokens if meta else 0,
            estimated_cost_usd=meta.estimated_cost_usd if meta else 0.0,
            duration_ms=meta.duration_ms if meta else 0,
            status=status,
            detail_message=message,
            evidence_urls_json=json.dumps(evidence_urls or []),
        )
    )


def _persist_recipe_model(
    session: Session,
    discovery_id: int,
    model: StandardizedRecipeModel,
    sop_markdown: str,
    model_used: str,
    estimated_portion_cost_idr: float | None = None,
    cost_diff_idr: float | None = None,
) -> Recipe:
    catalog = list(session.scalars(select(Ingredient)).all())
    rec = Recipe(
        discovery_id=discovery_id,
        version_code=model.version_code,
        version_name=model.version_name,
        product_overview=model.product_overview,
        equipment_json=json.dumps(model.equipment, ensure_ascii=False),
        sop_steps_json=json.dumps(model.sop_steps, ensure_ascii=False),
        cooking_temp_c=model.cooking_temp_c,
        cooking_duration_min=model.cooking_duration_min,
        assembly_instructions=model.assembly_instructions,
        expected_yield=model.expected_yield,
        portion_size_g_or_ml=model.portion_size_g_or_ml,
        estimated_portion_cost_idr=estimated_portion_cost_idr,
        indonesian_substitutions_json=json.dumps(model.indonesian_substitutions, ensure_ascii=False),
        formulation_improvements_json=json.dumps(model.formulation_improvements, ensure_ascii=False),
        storage_food_safety=model.storage_food_safety,
        reconstruction_rationale=model.reconstruction_rationale,
        ingredient_differences_json=json.dumps(model.ingredient_differences, ensure_ascii=False),
        cost_difference_idr=cost_diff_idr,
        expected_sensory_differences=model.expected_sensory_differences,
        production_complexity=model.production_complexity,
        advantages_json=json.dumps(model.advantages, ensure_ascii=False),
        disadvantages_json=json.dumps(model.disadvantages, ensure_ascii=False),
        reference_urls_json=json.dumps(model.reference_urls, ensure_ascii=False),
        independent_source_count=model.independent_source_count,
        sop_markdown=sop_markdown,
        similarity_to_original_pct=model.similarity_to_original_pct,
        similarity_breakdown_json=json.dumps(model.similarity_breakdown, ensure_ascii=False),
        line_mapping_json=json.dumps(model.line_mapping, ensure_ascii=False),
        model_used=model_used,
        confidence_level=model.confidence_level,
        validation_status=model.validation_status,
    )
    session.add(rec)
    session.flush()

    for line in model.ingredients:
        matched = _lookup_ingredient(catalog, line.ingredient_name)
        session.add(
            RecipeIngredient(
                recipe_id=rec.id,
                ingredient_id=matched.id if matched else None,
                ingredient_name=line.ingredient_name,
                original_measure_text=line.original_measure_text,
                quantity_value=line.quantity_value,
                unit=line.unit,
                percentage_of_total=line.percentage_of_total,
                role=line.role,
                is_estimated=line.is_estimated,
                estimation_note=line.estimation_note,
                local_substitute=line.local_substitute,
                estimated_cost_idr=line.estimated_cost_idr,
                price_verified=line.price_verified,
            )
        )
    session.flush()
    return rec


def _upsert_linked_source(
    session: Session,
    discovery_id: int,
    url: str,
    title: str = "",
    raw_content: str = "",
    status_tag: str = "linked_reference_crawled",
    crawl_depth: int = 1,
    parent_url: str | None = None,
    country: str = "Global",
    language: str = "en",
) -> None:
    """Persist or attach a verified crawled URL (recipe reference, review, or hop child) to SQLite `sources`."""
    clean_u = (url or "").strip()
    if not clean_u.startswith(("http://", "https://")):
        return
    canon = canonicalize_url(clean_u)
    if not canon:
        return

    existing = session.scalar(select(Source).where(Source.canonical_url == canon))
    now = utc_now()
    if existing is not None:
        existing.last_seen_at = now
        if existing.discovery_id is None:
            existing.discovery_id = discovery_id
        if title and (not existing.title or existing.title == existing.url):
            existing.title = title[:500]
        if raw_content and not existing.raw_content:
            existing.raw_content = raw_content[:12000]
        session.flush()
        return

    dom = extract_domain(clean_u)
    plat = detect_social_platform(clean_u)
    src_cat = classify_source_category(clean_u, title, raw_content[:300])
    v_cnt = 0
    l_cnt = 0
    c_cnt = 0
    sh_cnt = 0
    sv_cnt = 0
    er_val: float | None = None
    c_handle = ""
    if is_social_media_platform(plat):
        soc = enrich_social_url_deep(clean_u, snippet=raw_content[:400])
        v_cnt = soc.views_count
        l_cnt = soc.likes_count
        c_cnt = soc.comment_count
        sh_cnt = soc.shares_count
        sv_cnt = soc.saves_count
        er_val = soc.engagement_rate_pct
        c_handle = soc.author_or_channel
        if soc.enriched_text and not raw_content:
            raw_content = soc.enriched_text

    session.add(
        Source(
            discovery_id=discovery_id,
            url=clean_u,
            canonical_url=canon,
            content_hash=compute_content_hash(raw_content or clean_u),
            title=(title or clean_u)[:500],
            domain=dom,
            social_platform=plat,
            crawl_depth=crawl_depth,
            parent_url=parent_url,
            comments_extracted_count=c_cnt,
            views_count=v_cnt,
            likes_count=l_cnt,
            shares_count=sh_cnt,
            saves_count=sv_cnt,
            engagement_rate_pct=er_val,
            creator_handle=c_handle,
            country=country,
            language=language,
            source_category=src_cat,
            discovered_at=now,
            last_seen_at=now,
            raw_content=(raw_content or "")[:12000],
            credibility_score=0.74,
            credibility_notes=f"Verified via {status_tag}",
            robots_allowed=True,
            extraction_status=status_tag,
        )
    )
    session.flush()


class FnBIntelligencePipeline:
    """Modular orchestrator executing the 15-step autonomous discovery and culinary R&D flow."""

    def __init__(
        self,
        db_url: str | None = None,
        search_provider: SearchProvider | None = None,
        llm_client: LLMProvider | None = None,
        crawler: Crawl4AIEngine | None = None,
        notifier: TelegramNotifier | None = None,
    ) -> None:
        self.settings = get_settings()
        self.db_url = db_url
        init_db(self.db_url, seed_reference=True)

        self.search_provider = search_provider or SearchProviderFactory.get_provider()
        self.llm = llm_client or get_llm_client()
        self.crawler = crawler or Crawl4AIEngine()
        self.notifier = notifier or TelegramNotifier()

        self.discovery_engine = MultilingualDiscoveryEngine(search_provider=self.search_provider)
        self.content_extractor = ContentExtractor()
        self.source_validator = SourceValidator()
        self.classifier = FoodClassifier(self.llm)
        self.novelty_scorer = NoveltyScorer(self.llm)
        self.trend_analyzer = TrendAnalyzer(self.llm)
        self.sensory_analyzer = SensoryAnalyzer(self.llm)
        self.recipe_searcher = RecipeSearcher(self.search_provider, self.crawler)
        self.recipe_extractor = RecipeExtractor(self.llm)
        self.recipe_reconstructor = RecipeReconstructor(self.llm)
        self.recipe_optimizer = RecipeOptimizer(self.llm)
        self.commercial_analyzer = CommercialAnalyzer(self.llm)
        self.review_popularity_analyzer = ReviewPopularityAnalyzer(
            self.search_provider, self.llm, self.crawler
        )

    def run_targeted_hunt(
        self,
        topic: str,
        window_hours: int = 24 * 180,
        export_reports: bool = True,
        send_telegram: bool = False,
        deep_social_crawl: bool = True,
        crawl_depth: int = 2,
        output_pdf_path: Path | None = None,
    ) -> dict:
        """Deep-crawl across all social media & the wide web for a specific dish, trend, or keyword."""
        clean_topic = topic.strip()
        custom_queries = [
            f"{clean_topic} new menu launch specialty cafe bakery innovation",
            f"{clean_topic} customer review taste rating worth it",
            f"{clean_topic} recipe ingredients formulation grams",
        ]
        return self.run(
            custom_queries=custom_queries,
            window_hours_override=window_hours,
            bypass_novelty_gate=True,
            export_reports=export_reports,
            send_telegram=send_telegram,
            deep_social_crawl=deep_social_crawl,
            crawl_depth=crawl_depth,
            topic_for_social=clean_topic,
            output_pdf_path=output_pdf_path,
        )

    def run(
        self,
        tiers: list[str] | None = None,
        languages: list[str] | None = None,
        max_queries: int = 8,
        discovery_only: bool = False,
        export_reports: bool = True,
        send_telegram: bool = True,
        custom_queries: list[str] | None = None,
        window_hours_override: int | None = None,
        bypass_novelty_gate: bool = False,
        deep_social_crawl: bool = False,
        crawl_depth: int = 2,
        max_spider_pages: int = 24,
        topic_for_social: str | None = None,
        output_pdf_path: Path | None = None,
    ) -> dict:
        """Execute discovery -> intelligence -> recipe R&D -> commercial -> DB -> reports -> Telegram."""
        run_id = uuid.uuid4().hex[:12]
        t0 = time.perf_counter()
        summary: dict = {
            "run_id": run_id,
            "queries_executed": 0,
            "unique_urls": 0,
            "sources_accepted": 0,
            "sources_rejected": 0,
            "candidates_extracted": 0,
            "duplicates_skipped": 0,
            "novelty_rejected": 0,
            "qualified_saved": 0,
            "telegram_sent": 0,
            "reports_dir": "",
            "pdf_report_path": "",
            "deep_crawl_telemetry": {},
            "errors": [],
        }

        with get_session(self.db_url) as session:
            # Steps 1-3: Multilingual or Targeted Wide-Internet Search
            try:
                if custom_queries:
                    win_h = window_hours_override or (24 * 90)
                    seen_c: set[str] = set()
                    records = []
                    for q_str in custom_queries:
                        hits, cached_hit, cost = self.search_provider.search(
                            query=q_str,
                            num_results=self.settings.exa_results_per_query,
                            window_hours=win_h,
                            include_contents=True,
                        )
                        q_meta = DiscoveryQuery(
                            query=q_str,
                            language="en",
                            country="Global",
                            tier="Tier 1",
                            concept_theme="targeted_hunt",
                            source_category_hint="Food Publications",
                        )
                        new_cnt = 0
                        for h in hits:
                            canon = canonicalize_url(h.url)
                            if not canon or canon in seen_c:
                                continue
                            seen_c.add(canon)
                            new_cnt += 1
                            records.append(
                                DiscoveredSearchRecord(
                                    hit=h,
                                    query_meta=q_meta,
                                    source_category=classify_source_category(h.url, h.title, h.snippet),
                                    canonical_url=canon,
                                )
                            )
                        session.add(
                            SearchHistory(
                                query_string=q_str,
                                language="en",
                                country="Global",
                                tier="Tier 1",
                                source_category="Targeted Hunt",
                                provider=self.search_provider.provider_name,
                                rolling_window_hours=win_h,
                                results_returned=len(hits),
                                new_candidates_count=new_cnt,
                                cached_hit=cached_hit,
                                estimated_cost_usd=cost,
                            )
                        )
                    summary["queries_executed"] = len(custom_queries)
                    summary["unique_urls"] = len(records)
                else:
                    records, search_stats = self.discovery_engine.discover(
                        session,
                        tiers=tiers,
                        languages=languages,
                        max_queries=max_queries,
                        window_hours=window_hours_override,
                    )
                    summary["queries_executed"] = int(search_stats["queries_executed"])
                    summary["unique_urls"] = int(search_stats["unique_urls"])
                _log_step(
                    session,
                    run_id,
                    "discovery_search",
                    message=f"Queries={summary['queries_executed']}, UniqueURLs={summary['unique_urls']}",
                )
            except Exception as exc:
                err = f"Discovery search failed: {exc}"
                logger.error(err)
                summary["errors"].append(err)
                _log_step(session, run_id, "discovery_search", status="FAILED", message=err, level="ERROR")
                return summary

            dedup = DeduplicationEngine(session)
            qualified_ids: list[int] = []
            deep_page_lookup: dict[str, DeepCrawledPage] = {}

            if deep_social_crawl:
                spider = DeepWebSpider(
                    search_provider=self.search_provider,
                    crawler=self.crawler,
                    max_depth=crawl_depth,
                    max_total_pages=max_spider_pages,
                )
                seed_tuples = [
                    (r.hit, r.query_meta.language, r.query_meta.country) for r in records
                ]
                deep_pages, spider_tel = spider.crawl_ecosystem(
                    topic=topic_for_social,
                    extra_seed_hits=seed_tuples,
                    max_social_queries=10 if topic_for_social else 18,
                    window_hours=window_hours_override or (24 * 60),
                )
                summary["deep_crawl_telemetry"] = spider_tel.to_dict()
                summary["queries_executed"] += spider_tel.queries_executed
                _log_step(
                    session,
                    run_id,
                    "deep_social_spider",
                    message=json.dumps(spider_tel.to_dict()),
                )

                seen_rec_canons = {r.canonical_url for r in records}
                for dp in deep_pages:
                    deep_page_lookup[dp.canonical_url] = dp
                    if dp.canonical_url not in seen_rec_canons:
                        seen_rec_canons.add(dp.canonical_url)
                        records.append(
                            DiscoveredSearchRecord(
                                hit=SearchHit(
                                    title=dp.title,
                                    url=dp.url,
                                    snippet=dp.clean_text[:450],
                                    raw_content=dp.clean_text,
                                    published_date=dp.published_date,
                                    image_urls=dp.image_urls,
                                    provider=f"spider_depth_{dp.depth}",
                                ),
                                query_meta=DiscoveryQuery(
                                    query=topic_for_social or "deep_social_spider",
                                    language=dp.language,
                                    country=dp.country,
                                    tier="Tier 1",
                                    concept_theme="deep_social_crawl",
                                    source_category_hint=dp.source_category,
                                ),
                                source_category=dp.source_category,
                                canonical_url=dp.canonical_url,
                            )
                        )
                summary["unique_urls"] = len(records)

            seen_run_canons: set[str] = set()
            for rec in records:
                hit = rec.hit
                if not rec.canonical_url or rec.canonical_url in seen_run_canons:
                    summary["duplicates_skipped"] += 1
                    continue
                seen_run_canons.add(rec.canonical_url)

                # Pre-check canonical URL in SQLite before fetching or inserting Source
                url_precheck = dedup.check_source(hit.url, "")
                if url_precheck.is_duplicate:
                    summary["duplicates_skipped"] += 1
                    continue

                dp_meta = deep_page_lookup.get(rec.canonical_url)
                raw_text = (dp_meta.clean_text if dp_meta else hit.raw_content or "").strip()
                html_text = dp_meta.raw_html if dp_meta else ""
                images = list(dp_meta.image_urls if dp_meta else hit.image_urls)
                title = dp_meta.title if dp_meta else hit.title
                platform_label = dp_meta.social_platform if dp_meta else detect_social_platform(hit.url)
                hop_depth = dp_meta.depth if dp_meta else 0
                parent_u = dp_meta.parent_url if dp_meta else None
                comments_cnt = dp_meta.public_comments_count if dp_meta else 0
                views_cnt = dp_meta.views_count if dp_meta else 0
                likes_cnt = dp_meta.likes_count if dp_meta else 0
                shares_cnt = dp_meta.shares_count if dp_meta else 0
                saves_cnt = dp_meta.saves_count if dp_meta else 0
                er_pct_val = dp_meta.engagement_rate_pct if dp_meta else None
                creator_h = dp_meta.creator_handle if dp_meta else ""

                # Step 4: Secondary Crawl when content wasn't already deep-crawled
                if dp_meta is None and len(raw_text) < 300 and "news.google.com/rss/articles/" not in hit.url:
                    outcome = self.crawler.fetch(hit.url)
                    if not outcome.robots_allowed or outcome.extraction_status.startswith("BLOCKED"):
                        summary["sources_rejected"] += 1
                        session.add(
                            Source(
                                url=hit.url,
                                canonical_url=rec.canonical_url,
                                content_hash=compute_content_hash(hit.url),
                                title=title or hit.url,
                                domain=extract_domain(hit.url),
                                social_platform=platform_label,
                                crawl_depth=hop_depth,
                                parent_url=parent_u,
                                country=rec.query_meta.country,
                                language=rec.query_meta.language,
                                source_category=rec.source_category,
                                robots_allowed=outcome.robots_allowed,
                                extraction_status=outcome.extraction_status,
                                credibility_score=0.0,
                                credibility_notes=outcome.error_message,
                            )
                        )
                        session.flush()
                        continue
                    if outcome.markdown_or_text:
                        raw_text = outcome.markdown_or_text
                    elif hit.snippet:
                        raw_text = hit.snippet
                    html_text = outcome.raw_html
                    title = outcome.title or title
                    if outcome.image_urls:
                        images.extend(u for u in outcome.image_urls if u not in images)

                    if html_text:
                        from zero_day_fnb_sniper.recipes.recipe_search import extract_schema_org_recipe_card

                        sc_card = extract_schema_org_recipe_card(html_text)
                        if sc_card:
                            raw_text = f"{sc_card}\n{raw_text}".strip()
                    if dp_meta is None and is_social_media_platform(platform_label):
                        soc_f = enrich_social_url_deep(hit.url, snippet=hit.snippet, raw_html=html_text)
                        if soc_f.enriched_text:
                            raw_text = f"{soc_f.enriched_text}\n{raw_text}".strip()
                        views_cnt = soc_f.views_count
                        likes_cnt = soc_f.likes_count
                        comments_cnt = max(comments_cnt, soc_f.comment_count)
                        shares_cnt = soc_f.shares_count
                        saves_cnt = soc_f.saves_count
                        er_pct_val = soc_f.engagement_rate_pct
                        creator_h = soc_f.author_or_channel

                # Step 5 (URL + content fingerprint dedup)
                src_dedup = dedup.check_source(hit.url, raw_text)
                if src_dedup.is_duplicate:
                    summary["duplicates_skipped"] += 1
                    continue

                doc = self.content_extractor.extract(
                    url=hit.url,
                    title=title,
                    text=raw_text,
                    html=html_text,
                    metadata_published_date=hit.published_date,
                    image_urls=images,
                    language=rec.query_meta.language,
                    country=rec.query_meta.country,
                    source_category=rec.source_category,
                )

                verdict = self.source_validator.validate(
                    url=doc.url,
                    title=doc.title,
                    text=doc.clean_text,
                    source_category=doc.source_category,
                    has_published_date=doc.published_at is not None,
                    raw_html=html_text,
                    creator_handle=creator_h,
                    views_count=views_cnt,
                    likes_count=likes_cnt,
                    comments_count=comments_cnt,
                )
                if not creator_h and verdict.human_author:
                    creator_h = verdict.human_author
                ext_status = (
                    "rejected_ai_content"
                    if verdict.is_ai_generated
                    else ("accepted" if verdict.accepted else "rejected")
                )

                src_row = Source(
                    url=doc.url,
                    canonical_url=rec.canonical_url,
                    content_hash=compute_content_hash(doc.clean_text or doc.url),
                    title=doc.title[:500],
                    domain=doc.domain,
                    social_platform=platform_label,
                    crawl_depth=hop_depth,
                    parent_url=parent_u,
                    comments_extracted_count=comments_cnt,
                    views_count=views_cnt,
                    likes_count=likes_cnt,
                    shares_count=shares_cnt,
                    saves_count=saves_cnt,
                    engagement_rate_pct=er_pct_val,
                    creator_handle=creator_h,
                    country=doc.country,
                    language=doc.language,
                    source_category=doc.source_category,
                    published_at=doc.published_at,
                    discovered_at=doc.discovered_at,
                    last_seen_at=doc.last_seen_at,
                    raw_content=doc.clean_text[:12000],
                    credibility_score=verdict.credibility_score,
                    credibility_notes=verdict.notes or verdict.rejection_reason,
                    is_advertisement=verdict.is_advertisement,
                    robots_allowed=True,
                    extraction_status=ext_status,
                )
                session.add(src_row)
                session.flush()

                if not verdict.accepted:
                    summary["sources_rejected"] += 1
                    continue
                summary["sources_accepted"] += 1

                # Step 6: Structured Classification & Extraction
                try:
                    candidates, cls_meta = self.classifier.extract_from_document(doc, verdict)
                    _log_step(
                        session,
                        run_id,
                        "classification",
                        message=f"Extracted {len(candidates)} candidate(s) from {doc.url}",
                        meta=cls_meta,
                        evidence_urls=[doc.url],
                    )
                except Exception as exc:
                    err = f"Classification error on {doc.url}: {exc}"
                    logger.warning(err)
                    summary["errors"].append(err)
                    _log_step(session, run_id, "classification", status="FAILED", message=err, level="WARNING")
                    continue

                for cand in candidates:
                    summary["candidates_extracted"] += 1
                    # Step 5 (Candidate signature + rapidfuzz + semantic dedup)
                    cand_dedup = dedup.check_candidate(
                        product_name=cand.product_name,
                        base=cand.base_component,
                        flavor=cand.flavor_combinations or cand.flavor_summary,
                        technique=cand.cooking_techniques or cand.technique_summary,
                        description=cand.description,
                        source_url=doc.url,
                    )
                    if cand_dedup.is_duplicate:
                        summary["duplicates_skipped"] += 1
                        if src_row.discovery_id is None and cand_dedup.matched_discovery_id:
                            src_row.discovery_id = cand_dedup.matched_discovery_id
                        continue

                    sig_hash = compute_signature_hash(
                        cand.base_component,
                        cand.flavor_combinations or cand.flavor_summary,
                        cand.cooking_techniques or cand.technique_summary,
                    )
                    geo_tier = self.classifier.resolve_geographic_tier(cand.country_of_origin)

                    if discovery_only:
                        disc = Discovery(
                            product_name=cand.product_name,
                            original_name=cand.original_name,
                            country_of_origin=cand.country_of_origin,
                            geographic_tier=geo_tier,
                            food_category=cand.food_category.value,
                            description=cand.description,
                            main_ingredients_json=json.dumps(cand.main_ingredients, ensure_ascii=False),
                            flavor_combinations_json=json.dumps(cand.flavor_combinations, ensure_ascii=False),
                            cooking_techniques_json=json.dumps(cand.cooking_techniques, ensure_ascii=False),
                            texture_characteristics_json=json.dumps(cand.texture_characteristics, ensure_ascii=False),
                            presentation_appearance=cand.presentation_appearance,
                            original_source_url=doc.url,
                            published_at=doc.published_at or parse_optional_datetime(cand.publication_date),
                            original_launch_date=cand.original_product_launch_date,
                            discovered_at=doc.discovered_at,
                            last_seen_at=doc.last_seen_at,
                            image_urls_json=json.dumps(cand.image_urls),
                            source_credibility=verdict.credibility_score,
                            supporting_references_json=json.dumps(cand.supporting_references),
                            base_component=cand.base_component,
                            flavor_summary=cand.flavor_summary,
                            texture_summary=cand.texture_summary,
                            technique_summary=cand.technique_summary,
                            signature_hash=sig_hash,
                            status="pending",
                            model_used=cls_meta.model,
                            confidence_level=cand.confidence_level,
                            evidence_urls_json=json.dumps([doc.url]),
                        )
                        session.add(disc)
                        session.flush()
                        src_row.discovery_id = disc.id
                        summary["qualified_saved"] += 1
                        qualified_ids.append(disc.id)
                        continue

                    # Steps 7-8: Novelty Scoring & Gatekeeper
                    try:
                        nov_verdict, nov_meta = self.novelty_scorer.evaluate(session, cand)
                        _log_step(session, run_id, "novelty_scoring", meta=nov_meta, evidence_urls=[doc.url])
                    except Exception as exc:
                        err = f"Novelty scoring failed for {cand.product_name}: {exc}"
                        summary["errors"].append(err)
                        continue

                    if not nov_verdict.passed and not bypass_novelty_gate:
                        summary["novelty_rejected"] += 1
                        rejected_disc = Discovery(
                            product_name=cand.product_name,
                            original_name=cand.original_name,
                            country_of_origin=cand.country_of_origin,
                            geographic_tier=geo_tier,
                            food_category=cand.food_category.value,
                            description=cand.description,
                            main_ingredients_json=json.dumps(cand.main_ingredients, ensure_ascii=False),
                            flavor_combinations_json=json.dumps(cand.flavor_combinations, ensure_ascii=False),
                            cooking_techniques_json=json.dumps(cand.cooking_techniques, ensure_ascii=False),
                            texture_characteristics_json=json.dumps(cand.texture_characteristics, ensure_ascii=False),
                            presentation_appearance=cand.presentation_appearance,
                            original_source_url=doc.url,
                            published_at=doc.published_at,
                            original_launch_date=cand.original_product_launch_date,
                            discovered_at=doc.discovered_at,
                            last_seen_at=doc.last_seen_at,
                            image_urls_json=json.dumps(cand.image_urls),
                            source_credibility=verdict.credibility_score,
                            supporting_references_json=json.dumps(cand.supporting_references),
                            base_component=cand.base_component,
                            flavor_summary=cand.flavor_summary,
                            texture_summary=cand.texture_summary,
                            technique_summary=cand.technique_summary,
                            signature_hash=sig_hash,
                            novelty_score=nov_verdict.novelty_score,
                            novelty_breakdown_json=json.dumps(
                                {**nov_verdict.breakdown, "why_it_matters": nov_verdict.why_it_matters}
                            ),
                            whitelisted_boost=nov_verdict.whitelisted_boost,
                            status="rejected",
                            rejection_reason=nov_verdict.rejection_reason,
                            model_used=nov_meta.model,
                            confidence_level=nov_verdict.confidence_level,
                            evidence_urls_json=json.dumps([doc.url]),
                        )
                        session.add(rejected_disc)
                        session.flush()
                        src_row.discovery_id = rejected_disc.id
                        continue

                    # Create qualified Discovery row
                    disc = Discovery(
                        product_name=cand.product_name,
                        original_name=cand.original_name,
                        country_of_origin=cand.country_of_origin,
                        geographic_tier=geo_tier,
                        food_category=cand.food_category.value,
                        description=cand.description,
                        main_ingredients_json=json.dumps(cand.main_ingredients, ensure_ascii=False),
                        flavor_combinations_json=json.dumps(cand.flavor_combinations, ensure_ascii=False),
                        cooking_techniques_json=json.dumps(cand.cooking_techniques, ensure_ascii=False),
                        texture_characteristics_json=json.dumps(cand.texture_characteristics, ensure_ascii=False),
                        presentation_appearance=cand.presentation_appearance,
                        original_source_url=doc.url,
                        published_at=doc.published_at,
                        original_launch_date=cand.original_product_launch_date,
                        discovered_at=doc.discovered_at,
                        last_seen_at=doc.last_seen_at,
                        image_urls_json=json.dumps(cand.image_urls),
                        source_credibility=verdict.credibility_score,
                        supporting_references_json=json.dumps(cand.supporting_references),
                        base_component=cand.base_component,
                        flavor_summary=cand.flavor_summary,
                        texture_summary=cand.texture_summary,
                        technique_summary=cand.technique_summary,
                        signature_hash=sig_hash,
                        novelty_score=nov_verdict.novelty_score,
                        novelty_breakdown_json=json.dumps(
                            {**nov_verdict.breakdown, "why_it_matters": nov_verdict.why_it_matters}
                        ),
                        whitelisted_boost=nov_verdict.whitelisted_boost,
                        status="qualified",
                        model_used=nov_meta.model,
                        confidence_level=nov_verdict.confidence_level,
                        validation_status="AI_ANALYZED_UNVALIDATED",
                        evidence_urls_json=json.dumps([doc.url]),
                    )
                    session.add(disc)
                    session.flush()
                    src_row.discovery_id = disc.id

                    # Link any multi-hop child pages spawned from this seed URL
                    child_sources = list(
                        session.scalars(
                            select(Source).where(
                                Source.parent_url == doc.url,
                                Source.discovery_id.is_(None),
                            )
                        ).all()
                    )
                    for ch_src in child_sources:
                        ch_src.discovery_id = disc.id

                    # Steps 9-11: Stage-2 Recipe Research & Versions A/B/C
                    seed_doc = RecipeReferenceDocument(
                        url=doc.url,
                        domain=doc.domain,
                        title=doc.title or cand.product_name,
                        text=doc.clean_text[:5000],
                        source_type="original_discovery",
                    )
                    ref_docs = self.recipe_searcher.search_references(
                        cand, target_sources=3, seed_docs=[seed_doc]
                    )
                    extracted_refs: list[StandardizedRecipeModel] = []
                    for rdoc in ref_docs:
                        if rdoc.url != doc.url:
                            _upsert_linked_source(
                                session,
                                discovery_id=disc.id,
                                url=rdoc.url,
                                title=rdoc.title,
                                raw_content=rdoc.text,
                                status_tag="recipe_reference_crawled",
                                crawl_depth=1,
                                parent_url=doc.url,
                                country=cand.country_of_origin,
                                language=doc.language,
                            )
                        ext_rec, r_meta = self.recipe_extractor.extract_from_reference(cand, rdoc)
                        _log_step(
                            session,
                            run_id,
                            "recipe_extraction",
                            discovery_id=disc.id,
                            meta=r_meta,
                            evidence_urls=[rdoc.url],
                        )
                        if ext_rec is not None:
                            extracted_refs.append(ext_rec)
                            ref_sop = generate_standard_sop_markdown(
                                cand.product_name, cand.original_name, ext_rec
                            )
                            _persist_recipe_model(session, disc.id, ext_rec, ref_sop, r_meta.model)

                    verified_ref_urls = list(
                        dict.fromkeys([doc.url, *(r.url for r in ref_docs)])
                    )
                    disc.supporting_references_json = json.dumps(verified_ref_urls, ensure_ascii=False)

                    ver_a, _comp, rec_meta = self.recipe_reconstructor.reconstruct_version_a(
                        cand, extracted_refs, verified_ref_urls
                    )
                    _log_step(
                        session,
                        run_id,
                        "recipe_reconstruction",
                        discovery_id=disc.id,
                        meta=rec_meta,
                        evidence_urls=verified_ref_urls,
                    )
                    ver_b, ver_c, opt_meta = self.recipe_optimizer.optimize(cand, ver_a)
                    _log_step(
                        session,
                        run_id,
                        "recipe_optimization",
                        discovery_id=disc.id,
                        meta=opt_meta,
                        evidence_urls=verified_ref_urls,
                    )

                    # Identify closest documented public recipe + culinary benchmark archetype
                    closest_match = find_closest_reference_recipe(cand, extracted_refs, ver_a)
                    disc.closest_recipe_title = closest_match.closest_title
                    disc.closest_recipe_url = closest_match.closest_url
                    disc.closest_recipe_match_pct = closest_match.match_pct
                    disc.closest_culinary_archetype = closest_match.closest_culinary_archetype

                    # Step 12a: Trend Analysis
                    trend_res, trend_meta = self.trend_analyzer.evaluate(
                        session,
                        cand,
                        discovery_id=disc.id,
                        extra_source_urls=verified_ref_urls,
                    )
                    _log_step(session, run_id, "trend_analysis", discovery_id=disc.id, meta=trend_meta)
                    disc.trend_score = trend_res.trend_score
                    session.add(
                        TrendMetric(
                            discovery_id=disc.id,
                            independent_source_count=trend_res.independent_source_count,
                            mentions_24h=trend_res.mentions_24h,
                            mentions_7d=trend_res.mentions_7d,
                            mention_growth_rate=trend_res.mention_growth_rate,
                            countries_detected_json=json.dumps(trend_res.countries_detected),
                            geographic_spread_count=trend_res.geographic_spread_count,
                            verified_engagement_json=(
                                json.dumps(trend_res.verified_engagement)
                                if trend_res.verified_engagement is not None
                                else None
                            ),
                            commercial_adoption_signals_json=json.dumps(trend_res.commercial_adoption_signals),
                            emerging_vs_established=trend_res.emerging_vs_established,
                            trend_score=trend_res.trend_score,
                            measured_vs_estimated_summary=trend_res.measured_vs_estimated_summary,
                            evidence_urls_json=json.dumps(trend_res.evidence_urls),
                            model_used=trend_meta.model,
                            confidence_level=trend_res.confidence_level,
                        )
                    )

                    # Step 12b: 15-Dimension Sensory & Synergy
                    recipe_ctx = ", ".join(
                        f"{i.ingredient_name} ({i.quantity_value}{i.unit})" for i in ver_a.ingredients
                    )
                    sens_res, sens_meta = self.sensory_analyzer.analyze(session, cand, recipe_context=recipe_ctx)
                    _log_step(session, run_id, "sensory_analysis", discovery_id=disc.id, meta=sens_meta)
                    session.add(
                        SensoryProfile(
                            discovery_id=disc.id,
                            dimensions_json=json.dumps(sens_res.dimensions),
                            base_element=sens_res.base_element,
                            flavor_elements_json=json.dumps(sens_res.flavor_elements, ensure_ascii=False),
                            texture_elements_json=json.dumps(sens_res.texture_elements, ensure_ascii=False),
                            technique_elements_json=json.dumps(sens_res.technique_elements, ensure_ascii=False),
                            synergy_explanation=sens_res.synergy_explanation,
                            dominant_flavor_ingredient=sens_res.dominant_flavor_ingredient,
                            balancing_ingredient=sens_res.balancing_ingredient,
                            aroma_ingredient=sens_res.aroma_ingredient,
                            texture_ingredient=sens_res.texture_ingredient,
                            scientific_references_note=json.dumps(
                                {
                                    "note": sens_res.scientific_references_note,
                                    "ingredient_contributions": sens_res.ingredient_contributions,
                                }
                            ),
                            model_used=sens_meta.model,
                            confidence_level=sens_res.confidence_level,
                            validation_status=sens_res.validation_status,
                        )
                    )

                    # Step 12c: Commercial Opportunity & Costing
                    comm_res, comm_meta = self.commercial_analyzer.analyze(
                        session,
                        cand,
                        recipe_for_costing=ver_b,
                        novelty_score=disc.novelty_score,
                        trend_score=disc.trend_score,
                    )
                    _log_step(session, run_id, "commercial_analysis", discovery_id=disc.id, meta=comm_meta)
                    disc.commercial_score = comm_res.commercial_score
                    disc.opportunity_score = comm_res.opportunity_score

                    session.add(
                        CommercialEstimate(
                            discovery_id=disc.id,
                            ingredient_cost_per_portion_idr=comm_res.ingredient_cost_per_portion_idr,
                            production_overhead_idr=comm_res.production_overhead_idr,
                            total_production_cost_idr=comm_res.total_production_cost_idr,
                            suggested_selling_price_idr=comm_res.suggested_selling_price_idr,
                            gross_profit_per_portion_idr=comm_res.gross_profit_per_portion_idr,
                            gross_margin_pct=comm_res.gross_margin_pct,
                            unverified_ingredient_count=comm_res.unverified_ingredient_count,
                            pricing_verification_status=comm_res.pricing_verification_status,
                            production_difficulty=comm_res.production_difficulty,
                            equipment_requirements_json=json.dumps(comm_res.equipment_requirements),
                            indonesian_ingredient_availability=comm_res.indonesian_ingredient_availability,
                            shelf_life_considerations=comm_res.shelf_life_considerations,
                            scalability_score=comm_res.scalability_score,
                            target_customers_json=json.dumps(comm_res.target_customers),
                            opportunity_score=comm_res.opportunity_score,
                            why_it_works_indonesia=comm_res.why_it_works_indonesia,
                            why_it_might_fail_indonesia=comm_res.why_it_might_fail_indonesia,
                            model_used=comm_meta.model,
                            confidence_level=comm_res.confidence_level,
                        )
                    )

                    cost_label = (
                        f"IDR {comm_res.ingredient_cost_per_portion_idr:,.0f} / portion ({comm_res.pricing_verification_status})"
                        if comm_res.ingredient_cost_per_portion_idr is not None
                        else "Unverified — requires Indonesian supplier input"
                    )
                    for ver_model, m_name in (
                        (ver_a, rec_meta.model),
                        (ver_b, opt_meta.model),
                        (ver_c, opt_meta.model),
                    ):
                        sop_md = generate_standard_sop_markdown(
                            cand.product_name,
                            cand.original_name,
                            ver_model,
                            estimated_cost_label=cost_label,
                            indonesian_substitutions=ver_b.indonesian_substitutions,
                        )
                        _persist_recipe_model(
                            session,
                            disc.id,
                            ver_model,
                            sop_md,
                            m_name,
                            estimated_portion_cost_idr=comm_res.ingredient_cost_per_portion_idr,
                        )

                    # Step 12d: Popularity Ranking & Customer Enjoyment / Web Review Analysis
                    pop_res, pop_meta = self.review_popularity_analyzer.analyze(
                        candidate=cand,
                        trend_score=disc.trend_score,
                        existing_urls=verified_ref_urls,
                        existing_texts=[doc.clean_text[:1500], *(r.text[:1000] for r in ref_docs[:2])],
                        countries_count=trend_res.geographic_spread_count,
                        geographic_tier=geo_tier,
                    )
                    if pop_meta is not None:
                        _log_step(session, run_id, "popularity_review_analysis", discovery_id=disc.id, meta=pop_meta)
                    disc.popularity_score = pop_res.popularity_score
                    disc.enjoyment_rating_5 = pop_res.enjoyment_rating_5
                    disc.enjoyment_score_100 = pop_res.enjoyment_score_100
                    disc.review_count_observed = pop_res.review_count_observed
                    disc.rating_basis = pop_res.rating_basis

                    review_urls_observed: list[str] = []
                    for sn in pop_res.review_snippets:
                        s_u = (sn.get("source_url") or "").strip()
                        if s_u.startswith(("http://", "https://")) and s_u not in review_urls_observed:
                            review_urls_observed.append(s_u)
                            if s_u != doc.url:
                                _upsert_linked_source(
                                    session,
                                    discovery_id=disc.id,
                                    url=s_u,
                                    title=f"Customer Review — {cand.product_name}",
                                    raw_content=sn.get("quote", ""),
                                    status_tag="customer_review_crawled",
                                    crawl_depth=1,
                                    parent_url=doc.url,
                                    country=cand.country_of_origin,
                                    language=doc.language,
                                )

                    all_evidence_urls = list(
                        dict.fromkeys(
                            u
                            for u in [
                                doc.url,
                                *verified_ref_urls,
                                *(ch.url for ch in child_sources),
                                *review_urls_observed,
                            ]
                            if u
                        )
                    )
                    disc.evidence_urls_json = json.dumps(all_evidence_urls, ensure_ascii=False)
                    disc.supporting_references_json = json.dumps(all_evidence_urls, ensure_ascii=False)

                    # Aggregate real measured social media engagement across all sources linked to this discovery
                    import math
                    from collections import Counter as _PlatCounter

                    linked_srcs = list(
                        session.scalars(select(Source).where(Source.discovery_id == disc.id)).all()
                    )
                    tot_views = sum(int(s.views_count or 0) for s in linked_srcs)
                    tot_likes = sum(int(s.likes_count or 0) for s in linked_srcs)
                    tot_comments = sum(int(s.comments_extracted_count or 0) for s in linked_srcs)
                    tot_shares = sum(int(s.shares_count or 0) for s in linked_srcs)
                    tot_saves = sum(int(s.saves_count or 0) for s in linked_srcs)
                    soc_posts = sum(
                        1 for s in linked_srcs if is_social_media_platform(s.social_platform)
                    )
                    plat_bd = dict(_PlatCounter(s.social_platform for s in linked_srcs if s.social_platform))
                    agg_er = compute_engagement_rate(tot_views, tot_likes, tot_comments, tot_shares, tot_saves)

                    # Incorporate real measured social traffic boost into popularity_score (capped <= 99.0)
                    engagement_signal = tot_views + 8 * tot_likes + 15 * (tot_comments + tot_shares + tot_saves)
                    if engagement_signal > 0:
                        traffic_boost = min(18.0, round(math.log10(1.0 + engagement_signal) * 3.1, 1))
                        disc.popularity_score = round(min(99.0, pop_res.popularity_score + traffic_boost), 1)

                    session.add(
                        PopularityReview(
                            discovery_id=disc.id,
                            popularity_score=disc.popularity_score,
                            enjoyment_rating_5=pop_res.enjoyment_rating_5,
                            enjoyment_score_100=pop_res.enjoyment_score_100,
                            measured_web_rating_5=pop_res.measured_web_rating_5,
                            review_count_observed=max(pop_res.review_count_observed, tot_comments),
                            independent_sources_count=max(pop_res.independent_sources_count, len(linked_srcs)),
                            reddit_upvotes=pop_res.reddit_upvotes,
                            total_views=tot_views,
                            total_likes=tot_likes,
                            total_comments=tot_comments,
                            total_shares=tot_shares,
                            total_saves=tot_saves,
                            avg_engagement_rate_pct=agg_er,
                            social_posts_count=soc_posts,
                            platforms_breakdown_json=json.dumps(plat_bd, ensure_ascii=False),
                            positive_highlights_json=json.dumps(pop_res.positive_highlights, ensure_ascii=False),
                            negative_complaints_json=json.dumps(pop_res.negative_complaints, ensure_ascii=False),
                            review_snippets_json=json.dumps(pop_res.review_snippets, ensure_ascii=False),
                            rating_basis=pop_res.rating_basis,
                            model_used=pop_meta.model if pop_meta else comm_meta.model,
                        )
                    )

                    summary["qualified_saved"] += 1
                    qualified_ids.append(disc.id)

            # Step 14: Export reports (and standalone output_pdf_path if requested)
            if export_reports and qualified_ids:
                export_dir = PACKAGE_DIR / "data" / "exports"
                export_discoveries_to_csv(session, qualified_ids, export_dir / f"run_{run_id}.csv")
                export_discoveries_to_json(session, qualified_ids, export_dir / f"run_{run_id}.json")
                pdf_target = output_pdf_path or (export_dir / f"run_{run_id}.pdf")
                export_discoveries_to_pdf(session, qualified_ids, pdf_target)
                summary["reports_dir"] = str(export_dir)
                summary["pdf_report_path"] = str(pdf_target)
            elif output_pdf_path is not None:
                export_discoveries_to_pdf(session, qualified_ids or None, output_pdf_path)
                summary["pdf_report_path"] = str(output_pdf_path)

            # Step 15: Telegram Alerts
            if send_telegram and not discovery_only and self.notifier.is_configured:
                alert_stats = self.notifier.dispatch_high_priority_alerts(session)
                summary["telegram_sent"] = alert_stats["sent"]

            total_ms = int((time.perf_counter() - t0) * 1000)
            _log_step(
                session,
                run_id,
                "pipeline_complete",
                message=f"Completed in {total_ms}ms: qualified={summary['qualified_saved']}",
            )

        return summary
