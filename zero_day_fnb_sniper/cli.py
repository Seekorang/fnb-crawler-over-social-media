"""
Command-line interface for ZERO-DAY F&B SNIPER 2.0.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path

_PROJECT_PARENT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_PARENT not in sys.path:
    sys.path.insert(0, _PROJECT_PARENT)

from sqlalchemy import func, select

from zero_day_fnb_sniper.config import PACKAGE_DIR, get_settings, setup_logging
from zero_day_fnb_sniper.database.database import get_session, init_db
from zero_day_fnb_sniper.database.demo_seed import clear_demo_data, seed_demo_data
from zero_day_fnb_sniper.database.models import (
    BlacklistRule,
    CommercialEstimate,
    Discovery,
    Ingredient,
    ProcessingLog,
    Recipe,
    SearchHistory,
    Source,
)
from zero_day_fnb_sniper.notifications.telegram_bot import TelegramNotifier
from zero_day_fnb_sniper.discovery.exa_search import SearchProviderFactory
from zero_day_fnb_sniper.intelligence.review_popularity_analyzer import compute_popularity_leaderboard
from zero_day_fnb_sniper.pipeline import FnBIntelligencePipeline
from zero_day_fnb_sniper.reports.data_export import export_discoveries_to_csv, export_discoveries_to_json
from zero_day_fnb_sniper.reports.pdf_export import export_discoveries_to_pdf
from zero_day_fnb_sniper.scheduler.jobs import SniperScheduler


def cmd_status() -> None:
    settings = get_settings()
    init_db(seed_reference=True)
    with get_session() as session:
        counts = {
            "discoveries_total": session.scalar(select(func.count(Discovery.id))) or 0,
            "discoveries_live": session.scalar(select(func.count(Discovery.id)).where(Discovery.is_demo.is_(False))) or 0,
            "discoveries_demo": session.scalar(select(func.count(Discovery.id)).where(Discovery.is_demo.is_(True))) or 0,
            "sources": session.scalar(select(func.count(Source.id))) or 0,
            "recipes": session.scalar(select(func.count(Recipe.id))) or 0,
            "ingredients": session.scalar(select(func.count(Ingredient.id))) or 0,
            "commercial_estimates": session.scalar(select(func.count(CommercialEstimate.id))) or 0,
            "blacklist_whitelist_rules": session.scalar(select(func.count(BlacklistRule.id))) or 0,
            "search_history": session.scalar(select(func.count(SearchHistory.id))) or 0,
            "processing_logs": session.scalar(select(func.count(ProcessingLog.id))) or 0,
        }
        api_cost = float(session.scalar(select(func.sum(ProcessingLog.estimated_cost_usd))) or 0.0)
        search_cost = float(session.scalar(select(func.sum(SearchHistory.estimated_cost_usd))) or 0.0)

    payload = {
        "database_path": str(settings.resolved_db_path()),
        "api_readiness": settings.api_readiness(),
        "table_counts": counts,
        "cumulative_estimated_cost_usd": round(api_cost + search_cost, 5),
    }
    print(json.dumps(payload, indent=2))


def main() -> None:
    setup_logging()
    parser = argparse.ArgumentParser(description="ZERO-DAY F&B SNIPER 2.0 CLI")
    parser.add_argument("--init-db", action="store_true", help="Initialize 12 SQLite tables and reference catalog")
    parser.add_argument("--auto", action="store_true", help="100%% zero-input autonomous multi-hop social/web crawl -> Master PDF")
    parser.add_argument("--status", action="store_true", help="Show database counts and non-sensitive API readiness")
    parser.add_argument("--discover", action="store_true", help="Run Phase 1 live multilingual discovery only")
    parser.add_argument("--run-pipeline", action="store_true", help="Run full 15-step live intelligence pipeline")
    parser.add_argument("--wide-crawl", action="store_true", help="Force multi-source wide internet crawler (Exa + DDG + News RSS + Reddit)")
    parser.add_argument("--social-deep", action="store_true", help="Enable 12-platform social media matrix + multi-hop BFS deep web spider")
    parser.add_argument("--crawl-depth", type=int, default=2, help="Recursive BFS link-following depth (default: 2)")
    parser.add_argument("--hunt", type=str, metavar="TOPIC", help="Deep-crawl across all social media & web for a specific item/trend")
    parser.add_argument("--leaderboard", action="store_true", help="Print Popularity Ranking, Customer Rating, Closest Recipe & 90-95%% ID Similarity")
    parser.add_argument("--generate-pdf", action="store_true", help="Generate standalone Executive Master PDF Dossier (no localhost needed)")
    parser.add_argument("--output-pdf", type=str, metavar="PDF_PATH", help="Custom output file path for generated Master PDF")
    parser.add_argument("--open-pdf", action="store_true", help="Automatically open generated PDF file in system viewer")
    parser.add_argument("--max-queries", type=int, default=6, help="Maximum search queries per run")
    parser.add_argument("--seed-demo", action="store_true", help="Load clearly badged [DEMO] UI preview dataset")
    parser.add_argument("--clear-demo", action="store_true", help="Remove all [DEMO] preview records")
    parser.add_argument("--export-all", type=str, metavar="DIR", help="Export PDF, CSV, and JSON reports to DIR")
    parser.add_argument("--daily-report", action="store_true", help="Send consolidated 24h Telegram brief")
    parser.add_argument("--schedule", action="store_true", help="Start APScheduler continuous automation daemon")
    args = parser.parse_args()

    if args.init_db:
        res = init_db(seed_reference=True)
        print(f"Database initialized cleanly (rules_added={res['rules_added']}, ingredients_added={res['ingredients_added']}).")

    if args.auto:
        from zero_day_fnb_sniper.auto_run import run_autonomous_crawl_to_pdf

        res_auto = run_autonomous_crawl_to_pdf(
            max_queries=args.max_queries,
            crawl_depth=args.crawl_depth,
            open_pdf=args.open_pdf,
        )
        print(json.dumps(res_auto, indent=2, ensure_ascii=False))
        return

    if args.seed_demo:
        init_db(seed_reference=True)
        with get_session() as session:
            n = seed_demo_data(session)
        print(f"Seeded {n} visibly badged [DEMO] UI preview discoveries.")

    if args.clear_demo:
        init_db(seed_reference=True)
        with get_session() as session:
            n = clear_demo_data(session)
        print(f"Removed {n} [DEMO] preview discoveries.")

    provider_override = (
        SearchProviderFactory.get_provider("wide_internet")
        if (args.wide_crawl or args.social_deep)
        else None
    )

    default_pdf_dir = PACKAGE_DIR / "output_pdf"
    ts_slug = datetime.now().strftime("%Y%m%d_%H%M%S")
    resolved_pdf_path = (
        Path(args.output_pdf)
        if args.output_pdf
        else (default_pdf_dir / f"ZERO_DAY_FNB_MASTER_REPORT_{ts_slug}.pdf")
    )

    if args.discover:
        pipeline = FnBIntelligencePipeline(search_provider=provider_override)
        summary = pipeline.run(
            max_queries=args.max_queries,
            discovery_only=True,
            send_telegram=False,
            deep_social_crawl=args.social_deep,
            crawl_depth=args.crawl_depth,
        )
        print(json.dumps(summary, indent=2))

    if args.run_pipeline:
        pipeline = FnBIntelligencePipeline(search_provider=provider_override)
        summary = pipeline.run(
            max_queries=args.max_queries,
            discovery_only=False,
            send_telegram=True,
            deep_social_crawl=args.social_deep,
            crawl_depth=args.crawl_depth,
            output_pdf_path=resolved_pdf_path if (args.generate_pdf or args.output_pdf) else None,
        )
        print(json.dumps(summary, indent=2))

    if args.hunt:
        wide_prov = SearchProviderFactory.get_provider("wide_internet")
        pipeline = FnBIntelligencePipeline(search_provider=wide_prov)
        summary = pipeline.run_targeted_hunt(
            args.hunt,
            deep_social_crawl=True,
            crawl_depth=args.crawl_depth,
            output_pdf_path=resolved_pdf_path,
        )
        print(json.dumps(summary, indent=2, ensure_ascii=False))

    if args.generate_pdf or args.output_pdf:
        init_db(seed_reference=True)
        latest_copy = default_pdf_dir / "ZERO_DAY_FNB_MASTER_REPORT_LATEST.pdf"
        with get_session() as session:
            pdf_bytes = export_discoveries_to_pdf(session, output_path=resolved_pdf_path)
            latest_copy.parent.mkdir(parents=True, exist_ok=True)
            latest_copy.write_bytes(pdf_bytes)
        print(
            json.dumps(
                {
                    "pdf_generated": str(resolved_pdf_path.resolve()),
                    "latest_pdf_copy": str(latest_copy.resolve()),
                    "pdf_size_bytes": len(pdf_bytes),
                },
                indent=2,
            )
        )
        if args.open_pdf and hasattr(os, "startfile"):
            os.startfile(str(resolved_pdf_path.resolve()))

    if args.leaderboard:
        init_db(seed_reference=True)
        with get_session() as session:
            board = compute_popularity_leaderboard(session, include_demo=True)
        print(json.dumps(board, indent=2, ensure_ascii=False))

    if args.export_all:
        init_db(seed_reference=True)
        out_dir = Path(args.export_all)
        with get_session() as session:
            export_discoveries_to_csv(session, output_path=out_dir / "sniper_v2_report.csv")
            export_discoveries_to_json(session, output_path=out_dir / "sniper_v2_report.json")
            export_discoveries_to_pdf(session, output_path=out_dir / "sniper_v2_report.pdf")
        print(f"Exported CSV, JSON, and PDF reports to {out_dir}")

    if args.daily_report:
        notifier = TelegramNotifier()
        with get_session() as session:
            sent = notifier.send_daily_consolidated_report(session)
        print(f"Daily consolidated Telegram report sent={sent}")

    if args.status or not any(
        [
            args.init_db,
            args.seed_demo,
            args.clear_demo,
            args.discover,
            args.run_pipeline,
            args.hunt,
            args.leaderboard,
            args.generate_pdf,
            args.output_pdf,
            args.export_all,
            args.daily_report,
            args.schedule,
        ]
    ):
        cmd_status()

    if args.schedule:
        scheduler = SniperScheduler(blocking=True)
        scheduler.start()


if __name__ == "__main__":
    main()
