"""
Modular web search client abstraction for ZERO-DAY F&B SNIPER 2.0.
Primary provider: Exa Search API (rolling window via startPublishedDate + content extraction).
Optional fallback provider: DuckDuckGo Search (used only when configured or explicitly chosen).
Includes TTL disk caching, rate limiting, retries, and strict no-fake-results policy.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from zero_day_fnb_sniper.config import PACKAGE_DIR, get_settings

logger = logging.getLogger(__name__)


class SearchHit(BaseModel):
    """Normalized public web search hit."""

    title: str = ""
    url: str
    snippet: str = ""
    raw_content: str = ""
    published_date: str | None = None
    author: str | None = None
    image_urls: list[str] = Field(default_factory=list)
    provider: str = "exa"
    score: float | None = None


class SearchError(RuntimeError):
    """Raised when a search provider fails."""


class MissingSearchConfigError(SearchError):
    """Raised when EXA_API_KEY is missing for ExaSearchProvider."""


class DiskTTLCache:
    """Simple JSON file cache with TTL to cut repeated API costs."""

    def __init__(self, cache_dir: Path | None = None, ttl_hours: int = 6) -> None:
        self.cache_dir = cache_dir or (PACKAGE_DIR / "data" / "cache" / "search")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.ttl_seconds = max(0, ttl_hours) * 3600

    def _path_for(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.cache_dir / f"{digest}.json"

    def get(self, key: str) -> dict[str, Any] | None:
        if self.ttl_seconds <= 0:
            return None
        path = self._path_for(key)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            cached_at = float(payload.get("cached_at", 0))
            if (time.time() - cached_at) <= self.ttl_seconds:
                return payload
        except Exception:
            return None
        return None

    def set(self, key: str, hits: list[SearchHit]) -> None:
        if self.ttl_seconds <= 0:
            return
        path = self._path_for(key)
        payload = {
            "cached_at": time.time(),
            "hits": [h.model_dump() for h in hits],
        }
        try:
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            logger.debug("Failed writing search cache: %s", exc)


class SearchProvider(ABC):
    """Abstract interface allowing pluggable search engines."""

    provider_name: str = "base"

    @abstractmethod
    def search(
        self,
        query: str,
        num_results: int = 6,
        window_hours: int = 24,
        include_contents: bool = True,
    ) -> tuple[list[SearchHit], bool, float]:
        """
        Execute web search.
        Returns: (hits, cache_hit, estimated_cost_usd)
        """


class ExaSearchProvider(SearchProvider):
    """Exa Search API client supporting SDK + direct REST fallback with rolling 24h window."""

    provider_name = "exa"
    EXA_SEARCH_URL = "https://api.exa.ai/search"

    def __init__(
        self,
        api_key: str | None = None,
        cache: DiskTTLCache | None = None,
        min_delay_sec: float = 0.25,
    ) -> None:
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else settings.exa_api_key).strip()
        self.timeout = settings.request_timeout_seconds
        self.cache = cache or DiskTTLCache(ttl_hours=settings.cache_ttl_hours)
        self.min_delay_sec = min_delay_sec
        self._last_call_ts = 0.0

    def _respect_rate_limit(self) -> None:
        elapsed = time.time() - self._last_call_ts
        if elapsed < self.min_delay_sec:
            time.sleep(self.min_delay_sec - elapsed)
        self._last_call_ts = time.time()

    @retry(
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1.5, min=1, max=10),
        reraise=True,
    )
    def _post_exa_rest(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {
            "x-api-key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(self.EXA_SEARCH_URL, headers=headers, json=payload)
            resp.raise_for_status()
            return resp.json()

    def search(
        self,
        query: str,
        num_results: int = 6,
        window_hours: int = 24,
        include_contents: bool = True,
    ) -> tuple[list[SearchHit], bool, float]:
        if not self.api_key:
            raise MissingSearchConfigError(
                "EXA_API_KEY is not set. Configure EXA_API_KEY in .env or set SEARCH_PROVIDER=duckduckgo."
            )

        start_dt = datetime.now(timezone.utc) - timedelta(hours=window_hours)
        cache_key = f"exa|{query}|{num_results}|{window_hours}|{include_contents}|{start_dt.strftime('%Y-%m-%d-%H')}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            hits = [SearchHit.model_validate(item) for item in cached.get("hits", [])]
            return hits, True, 0.0

        self._respect_rate_limit()
        payload: dict[str, Any] = {
            "query": query,
            "numResults": num_results,
            "type": "auto",
            "startPublishedDate": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if include_contents:
            payload["contents"] = {
                "text": {"maxCharacters": 4000},
                "highlights": {"numSentences": 3},
            }

        data = self._post_exa_rest(payload)
        raw_results = data.get("results", []) or []
        hits: list[SearchHit] = []
        for item in raw_results:
            url = (item.get("url") or "").strip()
            if not url:
                continue
            text = item.get("text") or ""
            highlights = item.get("highlights") or []
            snippet = " ... ".join(highlights) if highlights else text[:400]
            imgs = []
            if item.get("image"):
                imgs.append(str(item["image"]))
            if isinstance(item.get("extras"), dict) and item["extras"].get("imageLinks"):
                imgs.extend(str(u) for u in item["extras"]["imageLinks"][:4])
            hits.append(
                SearchHit(
                    title=(item.get("title") or "").strip(),
                    url=url,
                    snippet=snippet.strip(),
                    raw_content=text.strip(),
                    published_date=item.get("publishedDate"),
                    author=item.get("author"),
                    image_urls=imgs,
                    provider="exa",
                    score=item.get("score"),
                )
            )

        # Conservative Exa request cost estimate (~$0.005 search + $0.001/content)
        est_cost = round(0.005 + (0.001 * len(hits) if include_contents else 0.0), 5)
        self.cache.set(cache_key, hits)
        return hits, False, est_cost


class DuckDuckGoSearchProvider(SearchProvider):
    """Free optional search provider fallback (zero API key required)."""

    provider_name = "duckduckgo"

    def __init__(self, cache: DiskTTLCache | None = None, min_delay_sec: float = 1.0) -> None:
        settings = get_settings()
        self.cache = cache or DiskTTLCache(ttl_hours=settings.cache_ttl_hours)
        self.min_delay_sec = min_delay_sec
        self._last_call_ts = 0.0

    def search(
        self,
        query: str,
        num_results: int = 6,
        window_hours: int = 24,
        include_contents: bool = True,
    ) -> tuple[list[SearchHit], bool, float]:
        timelimit = "d" if window_hours <= 24 else ("w" if window_hours <= 168 else "m")
        cache_key = f"ddg|{query}|{num_results}|{timelimit}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            hits = [SearchHit.model_validate(item) for item in cached.get("hits", [])]
            return hits, True, 0.0

        elapsed = time.time() - self._last_call_ts
        if elapsed < self.min_delay_sec:
            time.sleep(self.min_delay_sec - elapsed)
        self._last_call_ts = time.time()

        from duckduckgo_search import DDGS

        hits: list[SearchHit] = []
        try:
            with DDGS() as ddgs:
                rows = ddgs.text(keywords=query, timelimit=timelimit, max_results=num_results)
            for row in rows or []:
                url = (row.get("href") or row.get("url") or "").strip()
                if not url:
                    continue
                hits.append(
                    SearchHit(
                        title=(row.get("title") or "").strip(),
                        url=url,
                        snippet=(row.get("body") or "").strip(),
                        raw_content="",
                        published_date=None,
                        provider="duckduckgo",
                    )
                )
        except Exception as exc:
            logger.warning("DuckDuckGo search error for %r: %s", query, exc)
            return [], False, 0.0

        self.cache.set(cache_key, hits)
        return hits, False, 0.0


class SearchProviderFactory:
    """Returns configured SearchProvider without mutating settings."""

    @staticmethod
    def get_provider(provider_name: str | None = None) -> SearchProvider:
        settings = get_settings()
        selected = (provider_name or settings.search_provider or "exa").lower().strip()
        if selected in ("wide", "wide_internet", "all"):
            from zero_day_fnb_sniper.discovery.wide_web_crawler import WideInternetSearchProvider

            return WideInternetSearchProvider()
        if selected == "exa":
            if provider_name is None and not settings.exa_api_key.strip():
                logger.info(
                    "EXA_API_KEY not set; automatically activating WideInternetSearchProvider "
                    "(DuckDuckGo Web+News + Google News RSS + Public Reddit + Crawl4AI/Trafilatura)."
                )
                from zero_day_fnb_sniper.discovery.wide_web_crawler import WideInternetSearchProvider

                return WideInternetSearchProvider(enable_exa=False)
            return ExaSearchProvider()
        if selected == "duckduckgo":
            return DuckDuckGoSearchProvider()
        raise ValueError(
            f"Unsupported SEARCH_PROVIDER: {selected!r}. Choose 'wide_internet', 'exa', or 'duckduckgo'."
        )
