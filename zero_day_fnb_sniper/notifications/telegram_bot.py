"""
Telegram notification dispatcher for ZERO-DAY F&B SNIPER 2.0.
Formats high-priority discoveries in the exact Section 12 intelligence format,
prevents notification spam, and strictly blocks synthetic [DEMO] records.
"""

from __future__ import annotations

import json
import logging
from datetime import timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from zero_day_fnb_sniper.config import get_settings
from zero_day_fnb_sniper.database.models import (
    CommercialEstimate,
    Discovery,
    Recipe,
    SensoryProfile,
    utc_now,
)

logger = logging.getLogger(__name__)


def format_discovery_telegram_message(
    discovery: Discovery,
    sensory: SensoryProfile | None,
    recipe: Recipe | None,
    commercial: CommercialEstimate | None,
    dashboard_base_url: str = "http://localhost:8501",
) -> str:
    """Format discovery alert matching exact Section 12 specification."""
    flavors = ", ".join(json.loads(discovery.flavor_combinations_json or "[]")) or discovery.flavor_summary
    textures = ", ".join(json.loads(discovery.texture_characteristics_json or "[]")) or discovery.texture_summary

    breakdown = {}
    try:
        breakdown = json.loads(discovery.novelty_breakdown_json or "{}")
    except Exception:
        breakdown = {}
    why_matters = breakdown.get("why_it_matters") or discovery.description[:240]

    why_id = (
        commercial.why_it_works_indonesia
        if commercial and commercial.why_it_works_indonesia
        else "Pending Indonesian commercial evaluation."
    )

    if recipe:
        sim_tag = (
            f", kemiripan ID={recipe.similarity_to_original_pct:.1f}%"
            if recipe.similarity_to_original_pct is not None
            else ""
        )
        recipe_summary = (
            f"{recipe.version_name} ({recipe.independent_source_count} source ref(s), "
            f"portion {recipe.portion_size_g_or_ml:.0f} g/ml{sim_tag}, status={recipe.validation_status})"
        )
    else:
        recipe_summary = "Recipe reconstruction pending."

    if commercial and commercial.ingredient_cost_per_portion_idr is not None:
        cost_line = (
            f"IDR {commercial.ingredient_cost_per_portion_idr:,.0f} / portion "
            f"[{commercial.pricing_verification_status}]"
        )
    else:
        cost_line = "Unverified — pending local ingredient pricing"

    refs: list[str] = []
    for raw_url in [discovery.original_source_url, *json.loads(discovery.supporting_references_json or "[]")]:
        if raw_url and raw_url not in refs:
            refs.append(raw_url)
    if recipe:
        for ref_u in json.loads(recipe.reference_urls_json or "[]"):
            if ref_u and ref_u not in refs:
                refs.append(ref_u)
    top_refs = refs[:3]
    sources_block = "\n".join(f"{idx}. {u}" for idx, u in enumerate(top_refs, start=1)) or "1. Unavailable"

    disc_date = discovery.discovered_at.strftime("%Y-%m-%d %H:%M UTC")
    dash_link = f"{dashboard_base_url.rstrip('/')}/?discovery_id={discovery.id}"

    return "\n".join(
        [
            "NEW FOOD DISCOVERY",
            "",
            f"Product: {discovery.product_name}" + (f" ({discovery.original_name})" if discovery.original_name and discovery.original_name != discovery.product_name else ""),
            f"Country: {discovery.country_of_origin}",
            f"Category: {discovery.food_category}",
            f"Discovery date: {disc_date}",
            "",
            f"Novelty score: {discovery.novelty_score:.1f}/10",
            f"Trend potential: {discovery.trend_score:.1f}/10",
            f"Commercial potential: {discovery.commercial_score:.1f}/10",
            f"Popularity score: {discovery.popularity_score:.1f}/100",
            f"Customer enjoyment rating: "
            + (
                f"{discovery.enjoyment_rating_5:.2f}/5.0 ({discovery.rating_basis})"
                if discovery.enjoyment_rating_5 is not None
                else f"Unavailable ({discovery.rating_basis})"
            ),
            f"Closest recipe: {discovery.closest_recipe_title or discovery.closest_culinary_archetype or 'N/A'}",
            "",
            f"Flavor profile: {flavors or 'N/A'}",
            f"Texture profile: {textures or 'N/A'}",
            "",
            f"Why it matters: {why_matters}",
            f"Why it might work in Indonesia: {why_id}",
            "",
            f"Recipe: {recipe_summary}",
            f"Estimated ingredient cost: {cost_line}",
            "",
            "Original sources:",
            sources_block,
            "",
            "Dashboard:",
            dash_link,
        ]
    )


class TelegramNotifier:
    """Sends discovery alerts and consolidated daily briefs to Telegram Bot API."""

    def __init__(
        self,
        bot_token: str | None = None,
        chat_id: str | None = None,
    ) -> None:
        settings = get_settings()
        self.bot_token = (bot_token if bot_token is not None else settings.telegram_bot_token).strip()
        self.chat_id = (chat_id if chat_id is not None else settings.telegram_chat_id).strip()
        self.settings = settings

    @property
    def is_configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    @retry(
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1.5, min=1, max=8),
        reraise=True,
    )
    def send_text(self, message: str) -> bool:
        """Send plain text message via Telegram sendMessage API (respects dry_run)."""
        if self.settings.dry_run:
            logger.info("[DRY_RUN] Telegram send skipped (%d chars).", len(message))
            return False
        if not self.is_configured:
            logger.warning("Telegram credentials missing; cannot send notification.")
            return False

        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            "chat_id": self.chat_id,
            "text": message[:4096],
            "disable_web_page_preview": True,
        }
        with httpx.Client(timeout=self.settings.request_timeout_seconds) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
        return True

    def dispatch_high_priority_alerts(
        self,
        session: Session,
        min_novelty: float | None = None,
        min_commercial: float | None = None,
        max_alerts: int | None = None,
    ) -> dict[str, int]:
        """Find unnotified, non-demo qualified discoveries meeting thresholds and dispatch alerts."""
        nov_th = self.settings.telegram_min_novelty if min_novelty is None else min_novelty
        com_th = self.settings.telegram_min_commercial if min_commercial is None else min_commercial
        limit = self.settings.telegram_max_alerts_per_run if max_alerts is None else max_alerts

        candidates = list(
            session.scalars(
                select(Discovery)
                .where(
                    Discovery.is_demo.is_(False),
                    Discovery.status == "qualified",
                    Discovery.notified_at.is_(None),
                    Discovery.novelty_score >= nov_th,
                    Discovery.commercial_score >= com_th,
                )
                .order_by(Discovery.opportunity_score.desc(), Discovery.novelty_score.desc())
                .limit(limit)
            ).all()
        )

        sent = 0
        skipped = 0
        for d in candidates:
            sensory = session.scalar(select(SensoryProfile).where(SensoryProfile.discovery_id == d.id))
            recipe = session.scalar(
                select(Recipe).where(Recipe.discovery_id == d.id, Recipe.version_code == "VERSION_B")
            ) or session.scalar(
                select(Recipe).where(Recipe.discovery_id == d.id, Recipe.version_code == "VERSION_A")
            )
            comm = session.scalar(
                select(CommercialEstimate).where(CommercialEstimate.discovery_id == d.id)
            )
            msg = format_discovery_telegram_message(
                d, sensory, recipe, comm, self.settings.dashboard_base_url
            )
            if self.send_text(msg):
                d.notified_at = utc_now()
                sent += 1
            else:
                skipped += 1

        session.flush()
        return {"eligible": len(candidates), "sent": sent, "skipped": skipped}

    def send_daily_consolidated_report(self, session: Session) -> bool:
        """Send daily summary of qualified real discoveries from the last 24 hours."""
        since = utc_now() - timedelta(hours=24)
        rows = list(
            session.scalars(
                select(Discovery)
                .where(
                    Discovery.is_demo.is_(False),
                    Discovery.status == "qualified",
                    Discovery.discovered_at >= since,
                )
                .order_by(Discovery.opportunity_score.desc())
                .limit(10)
            ).all()
        )
        lines = [
            f"ZERO-DAY F&B SNIPER 2.0 — DAILY INTELLIGENCE DIGEST ({utc_now().strftime('%Y-%m-%d')})",
            f"Qualified discoveries in last 24h: {len(rows)}",
            "",
        ]
        if not rows:
            lines.append("No new qualified discoveries exceeded thresholds in the past 24 hours.")
        else:
            for idx, d in enumerate(rows, start=1):
                lines.append(
                    f"{idx}. {d.product_name} [{d.country_of_origin} | {d.food_category}] "
                    f"— Novelty {d.novelty_score:.1f} | Trend {d.trend_score:.1f} | Opp {d.opportunity_score:.1f}"
                )
                lines.append(f"   Source: {d.original_source_url}")
        lines.extend(["", f"Dashboard: {self.settings.dashboard_base_url}"])
        return self.send_text("\n".join(lines))
