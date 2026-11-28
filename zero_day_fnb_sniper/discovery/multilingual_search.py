"""
Global multilingual discovery orchestrator spanning Tier 1, Tier 2, and Tier 3
with rolling 24-hour windows, search_history logging, and URL deduplication.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.orm import Session

from zero_day_fnb_sniper.config import get_settings
from zero_day_fnb_sniper.database.deduplication import canonicalize_url
from zero_day_fnb_sniper.database.models import SearchHistory
from zero_day_fnb_sniper.discovery.exa_search import SearchHit, SearchProvider, SearchProviderFactory
from zero_day_fnb_sniper.discovery.query_generator import DiscoveryQuery, QueryGenerator
from zero_day_fnb_sniper.discovery.source_discovery import classify_source_category

logger = logging.getLogger(__name__)


@dataclass
class DiscoveredSearchRecord:
    hit: SearchHit
    query_meta: DiscoveryQuery
    source_category: str
    canonical_url: str


class MultilingualDiscoveryEngine:
    """Executes targeted multilingual discovery queries and records audit history."""

    def __init__(
        self,
        search_provider: SearchProvider | None = None,
        query_generator: QueryGenerator | None = None,
    ) -> None:
        self.provider = search_provider or SearchProviderFactory.get_provider()
        self.query_generator = query_generator or QueryGenerator()
        self.settings = get_settings()

    def discover(
        self,
        session: Session,
        tiers: list[str] | None = None,
        languages: list[str] | None = None,
        max_queries: int = 12,
        results_per_query: int | None = None,
        window_hours: int | None = None,
    ) -> tuple[list[DiscoveredSearchRecord], dict[str, float | int]]:
        """Run rolling-window multilingual search and return deduplicated SearchRecords."""
        num_res = results_per_query or self.settings.exa_results_per_query
        win_hours = window_hours or self.settings.discovery_window_hours

        planned = self.query_generator.generate_queries(
            tiers=tiers,
            languages=languages,
            max_per_country=1,
            include_research_query=True,
        )[:max_queries]

        seen_canon: set[str] = set()
        records: list[DiscoveredSearchRecord] = []
        total_cost = 0.0
        total_raw_hits = 0

        for q in planned:
            if total_cost >= self.settings.max_api_budget_usd_per_run:
                logger.warning("Stopping discovery queries: run API budget reached ($%.2f)", total_cost)
                break

            hits, cached_hit, cost = self.provider.search(
                query=q.query,
                num_results=num_res,
                window_hours=win_hours,
                include_contents=True,
            )
            total_cost += cost
            total_raw_hits += len(hits)

            new_for_query = 0
            for hit in hits:
                canon = canonicalize_url(hit.url)
                if not canon or canon in seen_canon:
                    continue
                seen_canon.add(canon)
                new_for_query += 1
                cat = classify_source_category(hit.url, hit.title, hit.snippet)
                records.append(
                    DiscoveredSearchRecord(
                        hit=hit,
                        query_meta=q,
                        source_category=cat,
                        canonical_url=canon,
                    )
                )

            session.add(
                SearchHistory(
                    query_string=q.query,
                    language=q.language,
                    country=q.country,
                    tier=q.tier,
                    source_category=q.source_category_hint,
                    provider=self.provider.provider_name,
                    rolling_window_hours=win_hours,
                    results_returned=len(hits),
                    new_candidates_count=new_for_query,
                    cached_hit=cached_hit,
                    estimated_cost_usd=cost,
                )
            )

        session.flush()
        stats = {
            "queries_executed": len(planned),
            "raw_hits": total_raw_hits,
            "unique_urls": len(records),
            "estimated_cost_usd": round(total_cost, 5),
        }
        logger.info("Discovery finished: %s", stats)
        return records, stats
