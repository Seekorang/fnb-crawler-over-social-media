"""
Multi-Channel Wide-Internet & ISP-Resilient Social Discovery Provider.
Aggregates live public web and social results across:
  1. Exa Search API (when EXA_API_KEY is configured)
  2. Bing Web & Social RSS Search (unblocked on Indonesian ISPs; indexes TikTok, Instagram,
     Reddit, Pinterest, Lemon8, Threads, Naver Blog, Tabelog, Cookpad, iCook)
  3. YouTube Direct Public Search (`ytInitialData` extracting real Watch/Shorts URLs,
     channel names, view counts, and recipe descriptions)
  4. Google News Multilingual Public RSS Feeds (KR, JP, TW, US, GB, SG, ID)
  5. Direct Specialty Culinary RSS Feeds (Eater, Sprudge Specialty Coffee, Daily Coffee News)
  6. DuckDuckGo Web + News & Public Reddit Search (when reachable on network)
All URLs are canonically deduplicated and passed downstream to DeepWebSpider / Crawl4AI.
"""

from __future__ import annotations

import json
import logging
import re
import warnings
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

import httpx
from bs4 import BeautifulSoup

warnings.filterwarnings("ignore", message=".*duckduckgo_search.*")

from zero_day_fnb_sniper.config import get_settings
from zero_day_fnb_sniper.database.deduplication import canonicalize_url
from zero_day_fnb_sniper.discovery.exa_search import (
    DiskTTLCache,
    ExaSearchProvider,
    SearchHit,
    SearchProvider,
)

logger = logging.getLogger(__name__)

WIDE_USER_AGENT = "Mozilla/5.0 (compatible; ZeroDayFnBSniper/2.0; +public-culinary-intelligence)"

CURATED_SPECIALTY_FEEDS: list[tuple[str, str]] = [
    ("Just One Cookbook", "https://www.justonecookbook.com/feed/"),
    ("Sally's Baking Addiction", "https://sallysbakingaddiction.com/feed/"),
    ("RecipeTin Eats", "https://www.recipetineats.com/feed/"),
    ("Maangchi Korean", "https://www.maangchi.com/feed"),
    ("Sprudge Coffee", "https://sprudge.com/feed"),
    ("Daily Coffee News", "https://dailycoffeenews.com/feed/"),
    ("Eater", "https://www.eater.com/rss/index.xml"),
]

_EXCLUDED_NON_CULINARY_URL_TOKENS = (
    "support.google.com",
    "accounts.google.com",
    "policies.google.com",
    "consent.google.com",
    "microsoft.com/",
    "/shopping/",
    "black-friday",
    "cyber-monday",
    "gift-guide",
    "fancy-food-gifts",
    "coffee-machine",
    "coffee-maker",
    "espresso-machine",
    "kartu-kredit",
    "credit-card",
    "wikipedia.org/",
    "halodoc.com/",
    "alodokter.com/",
    "tiktok.com/@/",
    "tiktok.com/tag/",
    "shop.tiktok.com/",
    "lemon8-app.com/topic/",
    "lemon8-app.com/discover/",
    "daangn.com/",
    "threads.com/search",
    "instagram.com/accounts/",
)

_DDG_CONSECUTIVE_FAILS = 0
_REDDIT_CONSECUTIVE_FAILS = 0


def _is_relevant_culinary_url(url: str, title: str = "") -> bool:
    u_clean = (url or "").strip().rstrip("/")
    low = f"{u_clean} {title}".lower()
    if any(bad in low for bad in _EXCLUDED_NON_CULINARY_URL_TOKENS):
        return False
    # Reject explicit AI-generated / synthetic food content at discovery gate
    from zero_day_fnb_sniper.crawler.authenticity_filter import assess_non_ai_authenticity

    if assess_non_ai_authenticity(url=u_clean, title=title).is_ai_generated:
        return False
    # Filter bare root/profile homepages on social sites so we keep actual posts/reels/videos/pins
    if u_clean in (
        "https://www.tiktok.com",
        "https://www.instagram.com",
        "https://www.threads.net",
        "https://www.threads.com",
        "https://x.com",
        "https://www.pinterest.com",
    ):
        return False
    if "tiktok.com/@" in low and "/video/" not in low and "/photo/" not in low:
        return False
    if ("://x.com/" in low or "://www.x.com/" in low or "twitter.com/" in low) and "/status/" not in low:
        return False
    return True


def _simplify_query_for_rss(query: str) -> str:
    """Convert complex multi-OR dorks into crisp search keywords for RSS/YouTube endpoints."""
    q = re.sub(r"site:[^\s)]+", "", query)
    q = re.sub(r"\bOR\b", " ", q)
    q = re.sub(r'[()""]', " ", q)
    tokens = [t for t in q.split() if len(t) >= 2]
    return " ".join(tokens[:8]).strip() or query


def _infer_rss_locale(query: str) -> tuple[str, str, str]:
    """Select regional Google News RSS parameters matching query script/language."""
    if re.search(r"[\uac00-\ud7af]", query):
        return "ko", "KR", "KR:ko"
    if re.search(r"[\u3040-\u30ff]", query):
        return "ja", "JP", "JP:ja"
    if any(ch in query for ch in ("台", "臺", "甜點", "飲品", "烘焙")):
        return "zh-TW", "TW", "TW:zh-Hant"
    if re.search(r"[\u4e00-\u9fff]", query):
        return "zh-CN", "SG", "SG:zh-Hans"
    if any(w in query.lower() for w in ("kuliner", "resep", "kafe", "minuman", "makanan", "indonesia")):
        return "id", "ID", "ID:id"
    return "en-US", "US", "US:en"


def parse_google_news_rss_xml(xml_text: str, max_items: int = 6, provider_tag: str = "google_news_rss") -> list[SearchHit]:
    """Parse standard RSS 2.0 / Atom XML string into normalized SearchHit objects."""
    if not xml_text or not xml_text.strip():
        return []
    hits: list[SearchHit] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        logger.debug("Invalid RSS XML skipped (%s): %s", provider_tag, exc)
        return []

    # RSS 2.0 <item>
    items = root.findall(".//item")
    for item in items[:max_items]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date = (item.findtext("pubDate") or "").strip() or None
        raw_desc = item.findtext("description") or ""
        clean_desc = BeautifulSoup(raw_desc, "lxml").get_text(" ", strip=True) if raw_desc else ""
        source_el = item.find("source")
        author = source_el.text.strip() if source_el is not None and source_el.text else None
        if not link:
            continue
        hits.append(
            SearchHit(
                title=title,
                url=link,
                snippet=clean_desc[:450],
                raw_content=f"{title}. {clean_desc}".strip(),
                published_date=pub_date,
                author=author,
                provider=provider_tag,
            )
        )

    # Atom <entry> fallback (used by Eater / Vox Media feeds)
    if not hits:
        atom_ns = "{http://www.w3.org/2005/Atom}"
        for entry in root.findall(f".//{atom_ns}entry")[:max_items]:
            title = (entry.findtext(f"{atom_ns}title") or "").strip()
            link_el = entry.find(f"{atom_ns}link")
            link = (link_el.get("href") if link_el is not None else "") or ""
            pub_date = (
                entry.findtext(f"{atom_ns}published")
                or entry.findtext(f"{atom_ns}updated")
                or None
            )
            content_raw = (
                entry.findtext(f"{atom_ns}content")
                or entry.findtext(f"{atom_ns}summary")
                or ""
            )
            clean_body = BeautifulSoup(content_raw, "lxml").get_text(" ", strip=True) if content_raw else ""
            if link:
                hits.append(
                    SearchHit(
                        title=title,
                        url=link.strip(),
                        snippet=clean_body[:450],
                        raw_content=f"{title}. {clean_body[:3500]}".strip(),
                        published_date=pub_date,
                        provider=provider_tag,
                    )
                )
    return hits


def fetch_google_news_rss(
    query: str,
    max_items: int = 6,
    timeout: int = 10,
) -> list[SearchHit]:
    """Fetch public Google News RSS items for a discovery or review query."""
    hl, gl, ceid = _infer_rss_locale(query)
    params = {"q": query, "hl": hl, "gl": gl, "ceid": ceid}
    try:
        with httpx.Client(
            timeout=timeout,
            headers={"User-Agent": WIDE_USER_AGENT},
            follow_redirects=True,
        ) as client:
            resp = client.get("https://news.google.com/rss/search", params=params)
            if resp.status_code != 200:
                return []
            return parse_google_news_rss_xml(resp.text, max_items=max_items, provider_tag="google_news_rss")
    except Exception as exc:
        logger.debug("Google News RSS fetch skipped for %r: %s", query, exc)
        return []


def fetch_bing_rss_search(
    query: str,
    max_items: int = 6,
    timeout: int = 10,
) -> list[SearchHit]:
    """
    Fetch Bing Web/Social RSS search results (`format=rss`).
    Works reliably on Indonesian ISPs to discover indexed TikTok, Instagram, Reddit,
    Pinterest, Naver Blog, Tabelog, Cookpad, and culinary articles.
    """
    params = {"q": query, "format": "rss", "count": str(max_items)}
    try:
        with httpx.Client(
            timeout=timeout,
            headers={"User-Agent": WIDE_USER_AGENT},
            follow_redirects=True,
        ) as client:
            resp = client.get("https://www.bing.com/search", params=params)
            if resp.status_code != 200:
                return []
            return parse_google_news_rss_xml(resp.text, max_items=max_items, provider_tag="bing_social_rss")
    except Exception as exc:
        logger.debug("Bing RSS search skipped for %r: %s", query, exc)
        return []


_YT_INIT_DATA_RE = re.compile(r"var\s+ytInitialData\s*=\s*(\{.+?\})\s*;", re.DOTALL)


def parse_youtube_search_html(html: str, max_items: int = 5) -> list[SearchHit]:
    """Extract videoRenderer items from public YouTube search results HTML."""
    if not html:
        return []
    m = _YT_INIT_DATA_RE.search(html)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except Exception:
        return []

    renderers: list[dict[str, Any]] = []

    def _walk(node: Any) -> None:
        if len(renderers) >= max_items:
            return
        if isinstance(node, dict):
            if "videoRenderer" in node and isinstance(node["videoRenderer"], dict):
                renderers.append(node["videoRenderer"])
                return
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(data)
    hits: list[SearchHit] = []
    for vr in renderers[:max_items]:
        vid = (vr.get("videoId") or "").strip()
        if not vid:
            continue
        title_runs = vr.get("title", {}).get("runs") or []
        title = "".join(str(r.get("text", "")) for r in title_runs).strip()
        owner_runs = vr.get("ownerText", {}).get("runs") or []
        channel = "".join(str(r.get("text", "")) for r in owner_runs).strip()
        view_txt = (vr.get("viewCountText", {}).get("simpleText") or "").strip()
        snippet_runs = []
        for s_item in vr.get("detailedMetadataSnippets") or []:
            snippet_runs.extend(s_item.get("snippetText", {}).get("runs") or [])
        desc = "".join(str(r.get("text", "")) for r in snippet_runs).strip()
        url = f"https://www.youtube.com/watch?v={vid}"
        body = f"[YouTube Channel: {channel} | {view_txt}] {title}. {desc}".strip()
        hits.append(
            SearchHit(
                title=title or url,
                url=url,
                snippet=body[:450],
                raw_content=body,
                author=channel or None,
                provider="youtube_public",
            )
        )
    return hits


def fetch_youtube_public_search(
    query: str,
    max_items: int = 4,
    timeout: int = 10,
) -> list[SearchHit]:
    """Search public YouTube videos & Shorts directly without API keys."""
    try:
        with httpx.Client(
            timeout=timeout,
            headers={"User-Agent": WIDE_USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
            follow_redirects=True,
        ) as client:
            resp = client.get("https://www.youtube.com/results", params={"search_query": query})
            if resp.status_code != 200:
                return []
            return parse_youtube_search_html(resp.text, max_items=max_items)
    except Exception as exc:
        logger.debug("YouTube public search skipped for %r: %s", query, exc)
        return []


def fetch_specialty_culinary_feeds(max_per_feed: int = 3, timeout: int = 9) -> list[SearchHit]:
    """Fetch latest articles from curated global culinary & specialty coffee RSS feeds."""
    collected: list[SearchHit] = []
    for label, feed_url in CURATED_SPECIALTY_FEEDS:
        try:
            with httpx.Client(
                timeout=timeout,
                headers={"User-Agent": WIDE_USER_AGENT},
                follow_redirects=True,
            ) as client:
                resp = client.get(feed_url)
                if resp.status_code == 200:
                    collected.extend(
                        parse_google_news_rss_xml(
                            resp.text,
                            max_items=max_per_feed,
                            provider_tag=f"rss_{label.lower().replace(' ', '_')}",
                        )
                    )
        except Exception as exc:
            logger.debug("Specialty feed %s skipped: %s", label, exc)
    return collected


def parse_reddit_search_json(payload: dict[str, Any], max_items: int = 6) -> list[SearchHit]:
    """Parse public Reddit search JSON response, preserving verifiable upvote & comment counts."""
    children = (payload or {}).get("data", {}).get("children", []) or []
    hits: list[SearchHit] = []
    for child in children[:max_items]:
        post = child.get("data") or {}
        permalink = (post.get("permalink") or "").strip()
        external_url = (post.get("url") or "").strip()
        url = f"https://www.reddit.com{permalink}" if permalink else external_url
        if not url:
            continue
        title = (post.get("title") or "").strip()
        selftext = (post.get("selftext") or "").strip()
        subreddit = (post.get("subreddit_name_prefixed") or "r/food").strip()
        upvotes = int(post.get("score") or post.get("ups") or 0)
        comments = int(post.get("num_comments") or 0)
        created_utc = post.get("created_utc")
        pub_iso = None
        if created_utc:
            try:
                pub_iso = datetime.fromtimestamp(float(created_utc), tz=timezone.utc).isoformat()
            except Exception:
                pub_iso = None

        meta_prefix = f"[{subreddit} | upvotes={upvotes} | comments={comments}]"
        body = f"{meta_prefix} {title}. {selftext}".strip()
        thumb = post.get("thumbnail") or ""
        imgs = [thumb] if isinstance(thumb, str) and thumb.startswith("http") else []

        hits.append(
            SearchHit(
                title=f"{title} ({subreddit})",
                url=url,
                snippet=body[:450],
                raw_content=body[:4000],
                published_date=pub_iso,
                author=str(post.get("author") or ""),
                image_urls=imgs,
                provider="reddit_public",
                score=float(upvotes),
            )
        )
    return hits


def fetch_reddit_public_posts(
    query: str,
    max_items: int = 5,
    timeout: int = 5,
) -> list[SearchHit]:
    """Query public Reddit JSON search endpoint (circuit-breaks fast if ISP blocks reddit.com)."""
    global _REDDIT_CONSECUTIVE_FAILS
    if _REDDIT_CONSECUTIVE_FAILS >= 2:
        return []
    params = {
        "q": query,
        "sort": "relevance",
        "t": "year",
        "limit": max_items,
        "include_over_18": "off",
    }
    try:
        with httpx.Client(
            timeout=timeout,
            headers={"User-Agent": WIDE_USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
        ) as client:
            resp = client.get("https://www.reddit.com/search.json", params=params)
            if resp.status_code != 200:
                _REDDIT_CONSECUTIVE_FAILS += 1
                return []
            _REDDIT_CONSECUTIVE_FAILS = 0
            return parse_reddit_search_json(resp.json(), max_items=max_items)
    except Exception as exc:
        _REDDIT_CONSECUTIVE_FAILS += 1
        logger.debug("Reddit public search skipped for %r: %s", query, exc)
        return []


def fetch_duckduckgo_multi(
    query: str,
    max_items: int = 6,
    window_hours: int = 24,
) -> list[SearchHit]:
    """
    Execute fast public social & recipe web search via `ddgs` (`backend="yahoo"`),
    which reliably indexes `site:tiktok.com`, `site:instagram.com/reel`, `site:x.com`,
    `site:threads.net`, `site:lemon8-app.com`, `site:pinterest.com`, and recipe sites
    without hitting ISP-blocked `html.duckduckgo.com`.
    """
    global _DDG_CONSECUTIVE_FAILS
    if _DDG_CONSECUTIVE_FAILS >= 4:
        return []

    hits: list[SearchHit] = []
    try:
        try:
            from ddgs import DDGS as ModernDDGS

            with ModernDDGS(timeout=10) as client:
                web_rows = client.text(query, backend="yahoo", max_results=max_items) or []
        except ImportError:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                from duckduckgo_search import DDGS as LegacyDDGS

                timelimit = "d" if window_hours <= 24 else ("w" if window_hours <= 168 else "m")
                with LegacyDDGS() as client:
                    web_rows = client.text(keywords=query, timelimit=timelimit, max_results=max_items) or []

        for row in web_rows:
            u = (row.get("href") or row.get("url") or "").strip()
            if u:
                title = (row.get("title") or "").strip()
                body = (row.get("body") or "").strip()
                hits.append(
                    SearchHit(
                        title=title,
                        url=u,
                        snippet=body,
                        raw_content=f"{title}\n{body}".strip(),
                        provider="social_web_index",
                    )
                )
        _DDG_CONSECUTIVE_FAILS = 0
    except Exception as exc:
        if "no results" not in str(exc).lower():
            _DDG_CONSECUTIVE_FAILS += 1
        logger.debug("Public index search skipped for %r: %s", query, exc)
    return hits


class WideInternetSearchProvider(SearchProvider):
    """
    Aggregates public internet & social discovery across Exa (if configured),
    Bing Social/Web RSS, YouTube Public Search, Google News Multilingual RSS,
    Curated Specialty Feeds, DuckDuckGo, and Reddit.
    """

    provider_name = "wide_internet"

    def __init__(
        self,
        cache: DiskTTLCache | None = None,
        enable_exa: bool = True,
        enable_ddg: bool = True,
        enable_bing_rss: bool = False,
        enable_youtube: bool = True,
        enable_news_rss: bool = False,
        enable_reddit: bool = True,
        enable_specialty_feeds: bool = True,
        social_first_mode: bool = True,
    ) -> None:
        self.settings = get_settings()
        self.cache = cache or DiskTTLCache(ttl_hours=self.settings.cache_ttl_hours)
        self.enable_exa = enable_exa
        self.enable_ddg = enable_ddg
        self.enable_bing_rss = enable_bing_rss
        self.enable_youtube = enable_youtube
        self.enable_news_rss = enable_news_rss
        self.enable_reddit = enable_reddit
        self.enable_specialty_feeds = enable_specialty_feeds
        self.social_first_mode = social_first_mode
        self._specialty_seeded = False

    def search(
        self,
        query: str,
        num_results: int = 8,
        window_hours: int = 24,
        include_contents: bool = True,
    ) -> tuple[list[SearchHit], bool, float]:
        cache_key = f"social_non_ai_v5|{self.social_first_mode}|{query}|{num_results}|{window_hours}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            hits = [SearchHit.model_validate(item) for item in cached.get("hits", [])]
            return hits, True, 0.0

        collected: list[SearchHit] = []
        seen_canons: set[str] = set()
        total_cost = 0.0

        def _merge(batch: list[SearchHit]) -> None:
            for h in batch:
                if not _is_relevant_culinary_url(h.url, h.title):
                    continue
                canon = canonicalize_url(h.url)
                if not canon or canon in seen_canons:
                    continue
                seen_canons.add(canon)
                collected.append(h)

        # 1. Exa API if key is configured
        if self.enable_exa and self.settings.exa_api_key.strip():
            try:
                exa_hits, _c, cost = ExaSearchProvider(cache=self.cache).search(
                    query=query,
                    num_results=max(3, num_results // 2),
                    window_hours=window_hours,
                    include_contents=include_contents,
                )
                total_cost += cost
                _merge(exa_hits)
            except Exception as exc:
                logger.warning("Exa channel skipped in wide crawl (%s); continuing other channels.", exc)

        simple_q = _simplify_query_for_rss(query)

        # 2. Primary Social & Recipe Search (`ddgs` Yahoo backend — honors `site:tiktok.com`, `site:instagram.com`, `site:x.com`, etc.)
        if self.enable_ddg:
            _merge(fetch_duckduckgo_multi(query, max_items=num_results, window_hours=window_hours))
            # If general multilingual query has no `site:`, also inject targeted TikTok & Instagram Reel sub-queries!
            if self.social_first_mode and "site:" not in query and len(collected) < num_results:
                _merge(fetch_duckduckgo_multi(f"site:tiktok.com {simple_q} recipe", max_items=3, window_hours=window_hours))
                _merge(fetch_duckduckgo_multi(f"site:instagram.com/reel {simple_q} recipe", max_items=3, window_hours=window_hours))

        # 3. YouTube Direct Public Search (Shorts & Recipe Videos with views + descriptions)
        if self.enable_youtube and ("site:youtube.com" in query or "site:" not in query):
            _merge(fetch_youtube_public_search(simple_q, max_items=4))

        # 4. Bing RSS (only when explicitly enabled and not a `site:` query)
        if self.enable_bing_rss and "site:" not in query:
            _merge(fetch_bing_rss_search(simple_q, max_items=max(3, num_results // 2)))

        # 5. Google News Multilingual RSS (optional editorial supplement)
        if self.enable_news_rss and "site:" not in query:
            _merge(fetch_google_news_rss(simple_q, max_items=max(3, num_results // 2)))

        # 6. Curated Specialty Culinary Feeds (optional)
        if self.enable_specialty_feeds and not self._specialty_seeded and "site:" not in query:
            self._specialty_seeded = True
            _merge(fetch_specialty_culinary_feeds(max_per_feed=3))

        # 7. Reddit Public JSON (when reachable)
        if self.enable_reddit and ("site:reddit.com" in query or "site:" not in query):
            clean_red_q = query.replace("site:reddit.com", "").strip()
            _merge(fetch_reddit_public_posts(clean_red_q, max_items=3))

        trimmed = collected[: max(num_results, 12)]
        if trimmed:
            self.cache.set(cache_key, trimmed)
        return trimmed, False, round(total_cost, 5)
