"""
Automated scheduling via APScheduler:
- Rolling 24-hour discovery & full pipeline processing every 6 hours (configurable).
- Consolidated daily intelligence brief at configured morning hour (Asia/Jakarta).
"""

from __future__ import annotations

import logging
from typing import Callable

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from zero_day_fnb_sniper.config import get_settings
from zero_day_fnb_sniper.database.database import get_session
from zero_day_fnb_sniper.database.models import ProcessingLog
from zero_day_fnb_sniper.notifications.telegram_bot import TelegramNotifier
from zero_day_fnb_sniper.pipeline import FnBIntelligencePipeline

logger = logging.getLogger(__name__)


def run_scheduled_pipeline_job(db_url: str | None = None) -> dict:
    """Safe wrapper executed by APScheduler every 6 hours."""
    try:
        pipeline = FnBIntelligencePipeline(db_url=db_url)
        return pipeline.run()
    except Exception as exc:
        logger.exception("Scheduled pipeline run failed: %s", exc)
        try:
            with get_session(db_url) as session:
                session.add(
                    ProcessingLog(
                        run_id="scheduler",
                        phase_stage="scheduled_pipeline",
                        level="ERROR",
                        status="FAILED",
                        detail_message=str(exc),
                    )
                )
        except Exception:
            pass
        return {"status": "error", "error": str(exc)}


def run_daily_report_job(db_url: str | None = None) -> bool:
    """Safe wrapper executed daily to send consolidated Telegram digest."""
    try:
        notifier = TelegramNotifier()
        with get_session(db_url) as session:
            return notifier.send_daily_consolidated_report(session)
    except Exception as exc:
        logger.exception("Scheduled daily report failed: %s", exc)
        return False


class SniperScheduler:
    """Configures and manages APScheduler jobs for ZERO-DAY F&B SNIPER 2.0."""

    def __init__(
        self,
        db_url: str | None = None,
        blocking: bool = False,
        pipeline_callable: Callable[[], dict] | None = None,
        daily_callable: Callable[[], bool] | None = None,
    ) -> None:
        self.settings = get_settings()
        self.db_url = db_url
        cls = BlockingScheduler if blocking else BackgroundScheduler
        self.scheduler = cls(timezone=self.settings.timezone)
        self._pipeline_fn = pipeline_callable or (lambda: run_scheduled_pipeline_job(self.db_url))
        self._daily_fn = daily_callable or (lambda: run_daily_report_job(self.db_url))

    def configure_jobs(self) -> None:
        """Register the 6-hour rolling discovery job and daily consolidated report job."""
        self.scheduler.add_job(
            self._pipeline_fn,
            trigger=IntervalTrigger(hours=self.settings.schedule_interval_hours),
            id="rolling_discovery_pipeline",
            name="Rolling 24h F&B Discovery & R&D Pipeline",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self.scheduler.add_job(
            self._daily_fn,
            trigger=CronTrigger(hour=self.settings.daily_report_hour, minute=0),
            id="daily_consolidated_report",
            name="Daily Consolidated Telegram Intelligence Report",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

    def get_job_ids(self) -> list[str]:
        return [job.id for job in self.scheduler.get_jobs()]

    def start(self) -> None:
        self.configure_jobs()
        logger.info("Starting SniperScheduler with jobs: %s", self.get_job_ids())
        self.scheduler.start()

    def shutdown(self, wait: bool = False) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=wait)
