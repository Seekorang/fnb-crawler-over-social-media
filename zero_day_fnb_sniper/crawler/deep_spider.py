"""
True Multi-Hop Recursive BFS Culinary & Social Web Spider (`DeepWebSpider`).
Moves beyond surface search snippets by:
  - Hop 0: Collecting seed URLs across 12 social, video, community, and culinary platforms.
  - Hop 1: Fetching full public pages (Crawl4AI / HTTPX + Trafilatura + BeautifulSoup),
           extracting Schema.org JSON-LD (Recipe, Review, AggregateRating, VideoObject),
           expanding Reddit comment trees (.json), and enriching YouTube/TikTok metadata.
  - Hop 2+: Scoring in-page hyperlinks (`<a href>`) for culinary & review signal density
            and recursively crawling high-value child pages with strict politeness,
            per-domain budgets, robots.txt compliance, and CAPTCHA/login abort guards.
"""

from __future__ import annotations

import logging
import re
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from zero_day_fnb_sniper.crawler.authenticity_filter import assess_non_ai_authenticity
from zero_day_fnb_sniper.crawler.crawl4ai_engine import Crawl4AIEngine
from zero_day_fnb_sniper.database.deduplication import canonicalize_url
from zero_day_fnb_sniper.discovery.exa_search import SearchHit, SearchProvider
from zero_day_fnb_sniper.discovery.social_deep_discovery import (
    SocialDorkQuery,
    build_social_media_query_matrix,
    detect_social_platform,
    enrich_social_url_deep,
    is_social_media_platform,
)
from zero_day_fnb_sniper.discovery.source_discovery import classify_source_category, extract_domain
from zero_day_fnb_sniper.intelligence.review_popularity_analyzer import extract_schema_org_ratings

logger = logging.getLogger(__name__)

_CULINARY_LINK_KEYWORDS = (
    "recipe",
    "ingredients",
    "menu",
    "review",
    "tasting",
    "pastry",
    "bakery",
    "croissant",
    "coffee",
    "espresso",
    "matcha",
    "dessert",
    "latte",
    "resep",
    "kuliner",
    "ulasan",
    "레시피",
    "후기",
    "신메뉴",
    "맛집",
    "レシピ",
    "口コミ",
    "新作",
    "食譜",
    "甜點",
    "評價",
)

_SKIP_EXTENSIONS = (
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".mp4",
    ".mp3",
    ".zip",
    ".css",
    ".js",
    ".xml",
)

_SKIP_PATH_TOKENS = (
    "/login",
    "/signin",
    "/signup",
    "/register",
    "/cart",
    "/checkout",
    "/privacy",
    "/terms",
    "/cookie",
    "/contact",
    "/about-us",
    "/advertise",
    "/account",
    "/shopping/",
    "black-friday",
    "cyber-monday",
    "gift-guide",
    "support.google.com",
    "accounts.google.com",
    "policies.google.com",
    "consent.google.com",
    "kartu-kredit",
    "javascript:",
    "mailto:",
    "tel:",
)


@dataclass
class DeepCrawledPage:
    url: str
    canonical_url: str
    parent_url: str | None
    depth: int
    domain: str
    social_platform: str
    source_category: str
    title: str
    clean_text: str
    raw_html: str
    published_date: str | None
    image_urls: list[str] = field(default_factory=list)
    public_comments_count: int = 0
    views_count: int = 0
    likes_count: int = 0
    shares_count: int = 0
    saves_count: int = 0
    engagement_rate_pct: float | None = None
    creator_handle: str = ""
    metrics_source_note: str = ""
    measured_ratings_count: int = 0
    authenticity_badge: str = "NON_AI_PUBLIC_WEB"
    human_authenticity_score: float = 0.70
    language: str = "en"
    country: str = "Global"
    extraction_status: str = "deep_crawled"


@dataclass
class DeepCrawlTelemetry:
    queries_executed: int = 0
    seed_urls_discovered: int = 0
    pages_visited: int = 0
    depth_0_seeds_crawled: int = 0
    depth_1_plus_child_pages: int = 0
    comment_threads_expanded: int = 0
    public_comments_harvested: int = 0
    schema_ratings_found: int = 0
    robots_skipped: int = 0
    access_gate_aborted: int = 0
    ai_content_rejected: int = 0
    non_ai_human_verified: int = 0
    platform_counts: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "queries_executed": self.queries_executed,
            "seed_urls_discovered": self.seed_urls_discovered,
            "pages_visited": self.pages_visited,
            "depth_0_seeds_crawled": self.depth_0_seeds_crawled,
            "depth_1_plus_child_pages": self.depth_1_plus_child_pages,
            "comment_threads_expanded": self.comment_threads_expanded,
            "public_comments_harvested": self.public_comments_harvested,
            "schema_ratings_found": self.schema_ratings_found,
            "robots_skipped": self.robots_skipped,
            "access_gate_aborted": self.access_gate_aborted,
            "ai_content_rejected": self.ai_content_rejected,
            "non_ai_human_verified": self.non_ai_human_verified,
            "platform_counts": dict(self.platform_counts),
        }


def score_candidate_link(
    href: str,
    anchor_text: str,
    base_url: str,
    topic_keywords: list[str] | None = None,
) -> tuple[float, str]:
    """
    Score an outgoing/in-site `<a href>` link for culinary R&D & review value.
    Returns `(score, resolved_absolute_url)`. Score <= 0 means skip.
    """
    raw = (href or "").strip()
    if not raw or any(tok in raw.lower() for tok in _SKIP_PATH_TOKENS):
        return 0.0, ""
    abs_url = urljoin(base_url, raw)
    parsed = urlparse(abs_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return 0.0, ""
    path_low = (parsed.path or "").lower()
    if any(path_low.endswith(ext) for ext in _SKIP_EXTENSIONS):
        return 0.0, ""
    if path_low in ("", "/"):
        return 0.0, ""

    haystack = f"{path_low} {(anchor_text or '').lower()}"
    score = 0.0
    for kw in _CULINARY_LINK_KEYWORDS:
        if kw in haystack:
            score += 2.0

    for t_kw in topic_keywords or []:
        if len(t_kw) >= 3 and t_kw.lower() in haystack:
            score += 3.5

    # Prefer deep article slugs (e.g. /2026/11/matcha-croissant-recipe) over shallow nav links
    segments = [s for s in path_low.split("/") if s]
    if len(segments) >= 2 and len(path_low) >= 16:
        score += 1.2
    if len(anchor_text or "") >= 18:
        score += 0.8

    return score, abs_url


def extract_prioritized_child_links(
    html: str,
    base_url: str,
    topic_keywords: list[str] | None = None,
    max_links: int = 5,
) -> list[str]:
    """Extract and rank high-signal culinary child links from a crawled HTML document."""
    if not html:
        return []
    soup = BeautifulSoup(html, "lxml")
    scored: list[tuple[float, str]] = []
    seen: set[str] = set()
    base_canon = canonicalize_url(base_url)

    for a_tag in soup.find_all("a", href=True)[:160]:
        anchor = a_tag.get_text(" ", strip=True)
        sc, full_url = score_candidate_link(str(a_tag["href"]), anchor, base_url, topic_keywords)
        if sc < 2.5 or not full_url:
            continue
        canon = canonicalize_url(full_url)
        if not canon or canon == base_canon or canon in seen:
            continue
        seen.add(canon)
        scored.append((sc, full_url))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [u for _s, u in scored[:max_links]]


class DeepWebSpider:
    """
    Polite multi-hop BFS spider combining multi-platform social discovery,
    full webpage extraction, deep comment/oEmbed enrichment, and recursive link traversal.
    """

    def __init__(
        self,
        search_provider: SearchProvider,
        crawler: Crawl4AIEngine | None = None,
        max_depth: int = 2,
        max_total_pages: int = 28,
        max_pages_per_domain: int = 4,
        domain_delay_sec: float = 0.2,
    ) -> None:
        self.search = search_provider
        self.crawler = crawler or Crawl4AIEngine(check_robots=True)
        self.max_depth = max(0, max_depth)
        self.max_total_pages = max(1, max_total_pages)
        self.max_pages_per_domain = max(1, max_pages_per_domain)
        self.domain_delay_sec = max(0.0, domain_delay_sec)
        self._domain_last_hit: dict[str, float] = {}

    def _polite_wait(self, domain: str) -> None:
        if self.domain_delay_sec <= 0 or not domain:
            return
        last = self._domain_last_hit.get(domain, 0.0)
        delta = time.time() - last
        if delta < self.domain_delay_sec:
            time.sleep(self.domain_delay_sec - delta)
        self._domain_last_hit[domain] = time.time()

    def crawl_ecosystem(
        self,
        topic: str | None = None,
        extra_seed_hits: list[tuple[SearchHit, str, str]] | None = None,
        max_social_queries: int = 10,
        results_per_query: int = 5,
        window_hours: int = 24 * 60,
    ) -> tuple[list[DeepCrawledPage], DeepCrawlTelemetry]:
        """
        Execute multi-platform social + web discovery and BFS multi-hop deep crawling.
        `extra_seed_hits`: optional list of `(SearchHit, language, country)`.
        """
        telemetry = DeepCrawlTelemetry()
        platform_counter: Counter[str] = Counter()

        # Queue entries: (SearchHit, depth, parent_url, language, country)
        queue: deque[tuple[SearchHit, int, str | None, str, str]] = deque()
        queued_canons: set[str] = set()

        def _enqueue(
            hit: SearchHit,
            depth: int,
            parent: str | None,
            lang: str = "en",
            country: str = "Global",
            priority_front: bool = False,
        ) -> None:
            canon = canonicalize_url(hit.url)
            if not canon or canon in queued_canons:
                return
            queued_canons.add(canon)
            if priority_front:
                queue.appendleft((hit, depth, parent, lang, country))
            else:
                queue.append((hit, depth, parent, lang, country))

        # Priority 1: Enqueue Social-Media-First Matrix (TikTok, IG, X, Lemon8, Threads, Pinterest, YouTube)
        social_queries: list[SocialDorkQuery] = build_social_media_query_matrix(
            topic=topic, max_queries=max_social_queries
        )
        for sq in social_queries:
            try:
                hits, _cached, _cost = self.search.search(
                    query=sq.query,
                    num_results=min(results_per_query, 3),
                    window_hours=window_hours,
                    include_contents=True,
                )
                telemetry.queries_executed += 1
                for h in hits:
                    _enqueue(h, 0, None, sq.language, sq.country)
            except Exception as exc:
                logger.debug("Social matrix query skipped (%s): %s", sq.platform, exc)

        # Priority 2: Enqueue supplementary multilingual seed hits
        for hit, lang, country in extra_seed_hits or []:
            _enqueue(hit, 0, None, lang, country)

        telemetry.seed_urls_discovered = len(queue)
        topic_tokens = [w for w in re.split(r"\W+", topic or "") if len(w) >= 3]

        domain_counts: Counter[str] = Counter()
        crawled_pages: list[DeepCrawledPage] = []

        while queue and len(crawled_pages) < self.max_total_pages:
            hit, depth, parent_url, lang, country = queue.popleft()
            dom = extract_domain(hit.url)
            platform = detect_social_platform(hit.url)
            is_social = is_social_media_platform(platform)
            effective_dom_cap = max(self.max_pages_per_domain, 12) if is_social else self.max_pages_per_domain

            if domain_counts[dom] >= effective_dom_cap:
                continue

            self._polite_wait(dom)
            domain_counts[dom] += 1

            raw_html = ""
            full_text = (hit.raw_content or "").strip()
            title = (hit.title or "").strip()
            images = list(hit.image_urls)
            comments_count = 0
            views_count = 0
            likes_count = 0
            shares_count = 0
            saves_count = 0
            er_pct: float | None = None
            creator_handle = ""
            metrics_note = ""
            status_tag = "deep_crawled"

            # Visit actual webpage via Crawl4AI / HTTPX+Trafilatura (skip opaque news.google.com JS wrappers)
            if "news.google.com/rss/articles/" in hit.url:
                outcome = None
                status_tag = "news_rss_verified_summary"
            else:
                outcome = self.crawler.fetch(hit.url)

            if outcome is not None and not outcome.robots_allowed:
                telemetry.robots_skipped += 1
                if not full_text and not hit.snippet:
                    continue
                status_tag = "snippet_only_robots_restricted"
            elif outcome is not None and outcome.extraction_status == "BLOCKED_ACCESS_CONTROL":
                telemetry.access_gate_aborted += 1
                full_text = full_text or hit.snippet
                status_tag = "public_index_snippet_gate_respected"
            elif outcome is not None:
                raw_html = outcome.raw_html or ""
                if outcome.markdown_or_text and not is_social:
                    full_text = outcome.markdown_or_text
                elif outcome.markdown_or_text and len(outcome.markdown_or_text) > len(full_text):
                    full_text = f"{full_text}\n{outcome.markdown_or_text}".strip()
                if outcome.title and "make your day" not in outcome.title.lower() and "security check" not in outcome.title.lower():
                    title = outcome.title
                for img_u in outcome.image_urls:
                    if img_u not in images:
                        images.append(img_u)

            # Deep Social Media Engagement & Caption Enrichment (TikTok, IG, YouTube, X, Threads, Lemon8, Pinterest, Reddit)
            if is_social:
                soc = enrich_social_url_deep(hit.url, snippet=hit.snippet, raw_html=raw_html)
                if soc.enriched_text:
                    full_text = f"{soc.enriched_text}\n{full_text}".strip()
                    # Replace generic social shell titles (e.g. "TikTok - Make Your Day" or "Threads") with real caption!
                    if not title or any(g in title.lower() for g in ("make your day", "security check")) or title.strip().lower() in ("tiktok", "instagram", "threads", "x"):
                        cap_lines = [
                            ln.strip()
                            for ln in soc.enriched_text.splitlines()
                            if ln.strip() and not ln.strip().startswith("[")
                        ]
                        if cap_lines:
                            title = cap_lines[0][:120]
                views_count = soc.views_count
                likes_count = soc.likes_count
                comments_count = max(soc.comment_count, len(soc.public_comments))
                shares_count = soc.shares_count
                saves_count = soc.saves_count
                er_pct = soc.engagement_rate_pct
                creator_handle = soc.author_or_channel
                metrics_note = soc.metrics_source_note
                if soc.thumbnail_url and soc.thumbnail_url not in images:
                    images.insert(0, soc.thumbnail_url)
                if soc.public_comments:
                    telemetry.comment_threads_expanded += 1
                    telemetry.public_comments_harvested += len(soc.public_comments)
                status_tag = f"social_{platform.lower().split()[0]}_enriched"

            full_text = (full_text or hit.snippet or "").strip()
            min_len = 35 if is_social else 80
            if len(full_text) < min_len:
                continue

            # Non-AI Authenticity & Human Provenance Verification
            auth = assess_non_ai_authenticity(
                url=hit.url,
                title=title,
                text=full_text,
                raw_html=raw_html,
                creator_handle=creator_handle,
                views_count=views_count,
                likes_count=likes_count,
                comments_count=comments_count,
            )
            if auth.is_ai_generated:
                telemetry.ai_content_rejected += 1
                logger.info("Rejected AI/synthetic page %s: %s", hit.url, auth.reason)
                continue
            telemetry.non_ai_human_verified += 1
            if not creator_handle and auth.human_author:
                creator_handle = auth.human_author

            ratings_found = extract_schema_org_ratings(raw_html or full_text, hit.url)
            telemetry.schema_ratings_found += len(ratings_found)
            telemetry.pages_visited += 1
            if depth == 0:
                telemetry.depth_0_seeds_crawled += 1
            else:
                telemetry.depth_1_plus_child_pages += 1
            platform_counter[platform] += 1

            src_cat = classify_source_category(hit.url, title, full_text[:400])
            crawled_pages.append(
                DeepCrawledPage(
                    url=hit.url,
                    canonical_url=canonicalize_url(hit.url),
                    parent_url=parent_url,
                    depth=depth,
                    domain=dom,
                    social_platform=platform,
                    source_category=src_cat,
                    title=title or hit.url,
                    clean_text=full_text[:12000],
                    raw_html=raw_html[:30000],
                    published_date=hit.published_date,
                    image_urls=images[:6],
                    public_comments_count=comments_count,
                    views_count=views_count,
                    likes_count=likes_count,
                    shares_count=shares_count,
                    saves_count=saves_count,
                    engagement_rate_pct=er_pct,
                    creator_handle=creator_handle,
                    metrics_source_note=metrics_note,
                    measured_ratings_count=len(ratings_found),
                    authenticity_badge=auth.authenticity_badge,
                    human_authenticity_score=auth.human_authenticity_score,
                    language=lang,
                    country=country,
                    extraction_status=status_tag,
                )
            )

            # BFS Link-Graph Expansion: follow high-value culinary links to depth + 1
            if raw_html and depth < self.max_depth and len(crawled_pages) < self.max_total_pages:
                child_urls = extract_prioritized_child_links(
                    html=raw_html,
                    base_url=hit.url,
                    topic_keywords=topic_tokens,
                    max_links=3,
                )
                for idx, child_u in enumerate(child_urls):
                    _enqueue(
                        SearchHit(title="", url=child_u, provider="deep_spider_bfs"),
                        depth + 1,
                        hit.url,
                        lang,
                        country,
                        priority_front=(idx == 0),
                    )

        telemetry.platform_counts = dict(platform_counter)
        logger.info("DeepWebSpider completed: %s", telemetry.to_dict())
        return crawled_pages, telemetry
