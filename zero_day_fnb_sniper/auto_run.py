"""
100% Zero-Input Autonomous Crawler & Executive PDF Dossier Runner.
Run directly without any arguments or user prompts:
    python zero_day_fnb_sniper/auto_run.py
Automatically discovers emerging F&B innovations across global social media & web,
performs multi-hop deep crawling, ranks popularity & customer enjoyment, calibrates
90-95% Indonesian adjusted recipes, and outputs the Master PDF Report.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

_PROJECT_PARENT = str(Path(__file__).resolve().parent.parent)
if _PROJECT_PARENT not in sys.path:
    sys.path.insert(0, _PROJECT_PARENT)

from sqlalchemy import select

from zero_day_fnb_sniper.config import PACKAGE_DIR, setup_logging
from zero_day_fnb_sniper.database.database import get_session, init_db
from zero_day_fnb_sniper.database.demo_seed import clear_demo_data
from zero_day_fnb_sniper.database.models import Discovery
from zero_day_fnb_sniper.discovery.wide_web_crawler import WideInternetSearchProvider
from zero_day_fnb_sniper.pipeline import FnBIntelligencePipeline
from zero_day_fnb_sniper.reports.data_export import (
    export_crawled_links_to_csv,
    export_discoveries_to_csv,
    export_discoveries_to_json,
    fetch_all_crawled_sources,
)
from zero_day_fnb_sniper.reports.pdf_export import export_discoveries_to_pdf


def run_autonomous_crawl_to_pdf(
    max_queries: int = 2,
    max_spider_pages: int = 38,
    crawl_depth: int = 2,
    open_pdf: bool = False,
) -> dict:
    """Execute full zero-touch live crawl and generate standalone Master PDF."""
    setup_logging()
    init_db(seed_reference=True)

    wide_provider = WideInternetSearchProvider()
    pipeline = FnBIntelligencePipeline(search_provider=wide_provider)

    summary = pipeline.run(
        tiers=["Tier 1", "Tier 2", "Tier 3"],
        max_queries=max_queries,
        deep_social_crawl=True,
        crawl_depth=crawl_depth,
        max_spider_pages=max_spider_pages,
        export_reports=False,
        send_telegram=True,
    )

    out_dir = PACKAGE_DIR / "output_pdf"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts_slug = datetime.now().strftime("%Y%m%d_%H%M%S")
    timestamped_pdf = out_dir / f"ZERO_DAY_FNB_MASTER_REPORT_{ts_slug}.pdf"
    latest_pdf = out_dir / "ZERO_DAY_FNB_MASTER_REPORT_LATEST.pdf"

    with get_session() as session:
        live_ids = list(
            session.scalars(
                select(Discovery.id).where(
                    Discovery.is_demo.is_(False),
                    Discovery.status == "qualified",
                )
            ).all()
        )
        if live_ids:
            # Remove synthetic [DEMO] placeholders once real live discoveries exist
            clear_demo_data(session)
            target_ids = live_ids
        else:
            target_ids = None

        pdf_bytes = export_discoveries_to_pdf(session, discovery_ids=target_ids, output_path=timestamped_pdf)
        latest_pdf.write_bytes(pdf_bytes)
        export_discoveries_to_csv(session, discovery_ids=target_ids, output_path=out_dir / "ZERO_DAY_FNB_LATEST.csv")
        export_discoveries_to_json(session, discovery_ids=target_ids, output_path=out_dir / "ZERO_DAY_FNB_LATEST.json")
        export_crawled_links_to_csv(
            session,
            include_demo=not bool(live_ids),
            output_path=out_dir / "ZERO_DAY_FNB_CRAWLED_LINKS_LATEST.csv",
        )
        total_crawled_logged = len(fetch_all_crawled_sources(session, include_demo=not bool(live_ids)))

    result = {
        **summary,
        "live_discoveries_in_pdf": len(live_ids),
        "total_crawled_links_in_pdf": total_crawled_logged,
        "pdf_report_path": str(timestamped_pdf.resolve()),
        "latest_pdf_path": str(latest_pdf.resolve()),
        "crawled_links_csv_path": str((out_dir / "ZERO_DAY_FNB_CRAWLED_LINKS_LATEST.csv").resolve()),
        "pdf_size_bytes": len(pdf_bytes),
    }

    if open_pdf and hasattr(os, "startfile"):
        try:
            os.startfile(str(latest_pdf.resolve()))
        except Exception:
            pass

    return result


if __name__ == "__main__":
    open_flag = "--no-open" not in sys.argv
    res = run_autonomous_crawl_to_pdf(open_pdf=open_flag)
    print(json.dumps(res, indent=2, ensure_ascii=False))
