"""
Secondary public web crawler using Crawl4AI when installed with automatic
Trafilatura + HTTPX fallback. Strictly respects robots.txt and aborts on
paywalls, login walls, CAPTCHAs, or access controls without bypassing them.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
import trafilatura
from bs4 import BeautifulSoup
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from zero_day_fnb_sniper.config import get_settings

logger = logging.getLogger(__name__)

USER_AGENT = "ZeroDayFnBSniper/2.0 (+public-food-research)"

_ACCESS_GATE_PATTERNS = re.compile(
    r"(cf-turnstile|g-recaptcha|h-captcha|hcaptcha\.com|recaptcha/api\.js|"
    r"verify you are human|subscribe to continue reading|paywall|"
    r"sign in to read|log in to view|access denied|bot detection|"
    r"enable javascript and cookies to continue)",
    re.IGNORECASE,
)


@dataclass
class CrawlOutcome:
    url: str
    title: str = ""
    raw_html: str = ""
    markdown_or_text: str = ""
    image_urls: list[str] = field(default_factory=list)
    robots_allowed: bool = True
    extraction_status: str = "extracted"
    http_status: int | None = None
    error_message: str = ""


class Crawl4AIEngine:
    """Polite secondary crawler honoring robots.txt and access controls."""

    def __init__(self, check_robots: bool = True) -> None:
        self.settings = get_settings()
        self.check_robots = check_robots
        self._robots_cache: dict[str, RobotFileParser | None] = {}

    def is_robots_allowed(self, url: str) -> bool:
        """Check domain robots.txt before fetching. Fail open only if robots.txt is 404/unreachable."""
        if not self.check_robots:
            return True
        parsed = urlparse(url)
        if not parsed.scheme or not parsed.netloc:
            return False
        base = f"{parsed.scheme}://{parsed.netloc}"
        if base not in self._robots_cache:
            robots_url = f"{base}/robots.txt"
            rp = RobotFileParser()
            rp.set_url(robots_url)
            try:
                with httpx.Client(timeout=6, headers={"User-Agent": USER_AGENT}) as client:
                    resp = client.get(robots_url, follow_redirects=True)
                if resp.status_code == 200 and resp.text:
                    rp.parse(resp.text.splitlines())
                    self._robots_cache[base] = rp
                else:
                    self._robots_cache[base] = None
            except Exception:
                self._robots_cache[base] = None
        cached = self._robots_cache.get(base)
        if cached is None:
            return True
        return bool(cached.can_fetch(USER_AGENT, url) and cached.can_fetch("*", url))

    @staticmethod
    def has_access_gate(html: str) -> bool:
        """Detect CAPTCHA, paywall, or anti-bot gates in HTML."""
        if not html:
            return False
        return bool(_ACCESS_GATE_PATTERNS.search(html[:25000]))

    def _extract_images_from_html(self, html: str, base_url: str) -> list[str]:
        if not html:
            return []
        soup = BeautifulSoup(html, "lxml")
        urls: list[str] = []
        seen: set[str] = set()
        for meta_attr in (("property", "og:image"), ("name", "twitter:image")):
            tag = soup.find("meta", attrs={meta_attr[0]: meta_attr[1]})
            if tag and tag.get("content"):
                abs_u = urljoin(base_url, str(tag["content"]).strip())
                if abs_u not in seen:
                    seen.add(abs_u)
                    urls.append(abs_u)
        for img in soup.find_all("img", src=True)[:8]:
            src = str(img["src"]).strip()
            if src.startswith("data:"):
                continue
            abs_u = urljoin(base_url, src)
            if abs_u not in seen:
                seen.add(abs_u)
                urls.append(abs_u)
        return urls[:6]

    @retry(
        retry=retry_if_exception_type((httpx.TimeoutException, httpx.ConnectError)),
        stop=stop_after_attempt(2),
        wait=wait_exponential(multiplier=1, min=1, max=4),
        reraise=True,
    )
    def _fetch_httpx(self, url: str) -> httpx.Response:
        with httpx.Client(
            timeout=self.settings.request_timeout_seconds,
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
            follow_redirects=True,
        ) as client:
            return client.get(url)

    def _try_crawl4ai(self, url: str) -> CrawlOutcome | None:
        """Use crawl4ai.AsyncWebCrawler if installed; return None if unavailable."""
        try:
            from crawl4ai import AsyncWebCrawler
        except ImportError:
            return None

        async def _run() -> CrawlOutcome:
            async with AsyncWebCrawler(verbose=False) as crawler:
                result = await crawler.arun(url=url)
                html = getattr(result, "html", "") or ""
                if self.has_access_gate(html):
                    return CrawlOutcome(
                        url=url,
                        robots_allowed=True,
                        extraction_status="BLOCKED_ACCESS_CONTROL",
                        error_message="Detected paywall/CAPTCHA/login gate; aborted per policy.",
                    )
                md = getattr(result, "markdown", "") or ""
                if not md and html:
                    md = trafilatura.extract(html, include_comments=False) or ""
                title = ""
                if html:
                    soup = BeautifulSoup(html, "lxml")
                    if soup.title and soup.title.string:
                        title = soup.title.string.strip()
                return CrawlOutcome(
                    url=url,
                    title=title,
                    raw_html=html,
                    markdown_or_text=md.strip(),
                    image_urls=self._extract_images_from_html(html, url),
                    robots_allowed=True,
                    extraction_status="extracted_crawl4ai",
                    http_status=200,
                )

        try:
            return asyncio.run(_run())
        except Exception as exc:
            logger.debug("Crawl4AI execution skipped for %s (%s); using HTTPX+Trafilatura fallback.", url, exc)
            return None

    def fetch(self, url: str) -> CrawlOutcome:
        """Fetch and extract public URL safely with robots.txt and access-control guards."""
        if not self.is_robots_allowed(url):
            return CrawlOutcome(
                url=url,
                robots_allowed=False,
                extraction_status="BLOCKED_ROBOTS_TXT",
                error_message="Disallowed by robots.txt",
            )

        c4a_outcome = self._try_crawl4ai(url)
        if c4a_outcome is not None and (
            c4a_outcome.extraction_status == "BLOCKED_ACCESS_CONTROL" or c4a_outcome.markdown_or_text
        ):
            return c4a_outcome

        try:
            resp = self._fetch_httpx(url)
        except Exception as exc:
            return CrawlOutcome(
                url=url,
                robots_allowed=True,
                extraction_status="FAILED_FETCH",
                error_message=str(exc),
            )

        if resp.status_code in (401, 402, 403, 429):
            return CrawlOutcome(
                url=url,
                robots_allowed=True,
                http_status=resp.status_code,
                extraction_status="BLOCKED_ACCESS_CONTROL",
                error_message=f"HTTP {resp.status_code} access control encountered; aborted.",
            )
        if resp.status_code >= 400:
            return CrawlOutcome(
                url=url,
                robots_allowed=True,
                http_status=resp.status_code,
                extraction_status="FAILED_HTTP_ERROR",
                error_message=f"HTTP {resp.status_code}",
            )

        html = resp.text or ""
        if self.has_access_gate(html):
            return CrawlOutcome(
                url=url,
                robots_allowed=True,
                http_status=resp.status_code,
                extraction_status="BLOCKED_ACCESS_CONTROL",
                error_message="Detected CAPTCHA/paywall/login wall in HTML; aborted.",
            )

        text = trafilatura.extract(html, include_comments=False, include_tables=True) or ""
        soup = BeautifulSoup(html, "lxml")
        title = soup.title.string.strip() if soup.title and soup.title.string else ""
        if not text.strip():
            paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all(["p", "article"])]
            text = "\n".join(p for p in paragraphs if p)

        return CrawlOutcome(
            url=url,
            title=title,
            raw_html=html,
            markdown_or_text=text.strip(),
            image_urls=self._extract_images_from_html(html, url),
            robots_allowed=True,
            http_status=resp.status_code,
            extraction_status="extracted_trafilatura",
        )
