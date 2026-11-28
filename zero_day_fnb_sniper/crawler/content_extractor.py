"""
Content normalizer and timestamp separator for discovered web documents.
Strictly separates original publication dates from system discovery timestamps,
and never fabricates missing publication dates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from bs4 import BeautifulSoup
from dateutil import parser as dateutil_parser

from zero_day_fnb_sniper.database.models import utc_now
from zero_day_fnb_sniper.discovery.source_discovery import extract_domain


@dataclass
class ExtractedWebDocument:
    url: str
    domain: str
    title: str
    clean_text: str
    image_urls: list[str] = field(default_factory=list)
    published_at: datetime | None = None
    original_launch_date: str | None = None
    discovered_at: datetime = field(default_factory=utc_now)
    last_seen_at: datetime = field(default_factory=utc_now)
    language: str = "en"
    country: str = "Unknown"
    source_category: str = "Food Publications"


def parse_optional_datetime(raw_value: str | None) -> datetime | None:
    """Parse ISO/date string to naive UTC datetime; returns None if missing or unparseable."""
    if not raw_value or not str(raw_value).strip():
        return None
    try:
        dt = dateutil_parser.parse(str(raw_value).strip())
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except Exception:
        return None


def extract_publication_datetime(
    html: str = "",
    metadata_date: str | None = None,
    url: str = "",
) -> datetime | None:
    """
    Extract verified original publication timestamp without ever inventing a date.
    Checks search metadata -> meta tags -> htmldate (original_date=True).
    """
    dt = parse_optional_datetime(metadata_date)
    if dt is not None:
        return dt

    if html:
        soup = BeautifulSoup(html, "lxml")
        for key, attr_val in (
            ("property", "article:published_time"),
            ("property", "og:published_time"),
            ("name", "pubdate"),
            ("name", "publishdate"),
            ("name", "date"),
            ("itemprop", "datePublished"),
        ):
            tag = soup.find("meta", attrs={key: attr_val})
            if tag and tag.get("content"):
                dt = parse_optional_datetime(str(tag["content"]))
                if dt is not None:
                    return dt

        try:
            import htmldate

            found = htmldate.find_date(html, original_date=True, url=url or None)
            dt = parse_optional_datetime(found)
            if dt is not None:
                return dt
        except Exception:
            pass

    return None


class ContentExtractor:
    """Builds clean, sanitized ExtractedWebDocument instances from search + crawl data."""

    def extract(
        self,
        url: str,
        title: str,
        text: str,
        html: str = "",
        metadata_published_date: str | None = None,
        image_urls: list[str] | None = None,
        language: str = "en",
        country: str = "Unknown",
        source_category: str = "Food Publications",
    ) -> ExtractedWebDocument:
        clean = re.sub(r"\s+", " ", (text or "")).strip()
        pub_dt = extract_publication_datetime(
            html=html,
            metadata_date=metadata_published_date,
            url=url,
        )
        now = utc_now()
        return ExtractedWebDocument(
            url=url,
            domain=extract_domain(url),
            title=(title or "").strip(),
            clean_text=clean,
            image_urls=list(image_urls or []),
            published_at=pub_dt,
            original_launch_date=None,
            discovered_at=now,
            last_seen_at=now,
            language=language,
            country=country,
            source_category=source_category,
        )
