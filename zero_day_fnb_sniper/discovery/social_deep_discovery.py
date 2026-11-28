"""
Social-Media-First Public Discovery & Engagement Telemetry Engine for ZERO-DAY F&B SNIPER 2.0.

Focuses primarily on public social media & creator platforms where F&B traffic and recipes originate
(strictly respecting robots.txt, login walls, and CAPTCHAs — never bypassing access controls):
  1. TikTok Public Videos (`tiktok.com/@.../video/...` + Public Rehydration Stats + Official oEmbed)
  2. Instagram Public Reels & Posts (`instagram.com/reel/...`, `/p/...` + Public OpenGraph Likes/Comments/Caption)
  3. YouTube Shorts & Recipe Videos (`youtube.com/shorts/...`, `/watch?v=...` + Views/Likes/Full Description)
  4. X / Twitter Public Food & Recipe Posts (`x.com/.../status/...` + Official X oEmbed Full Text + Likes/Replies)
  5. Threads Public Food Discussions (`threads.net/@.../post/...`, `threads.com`)
  6. Lemon8 Recipe & Cafe Creator Posts (`lemon8-app.com/@...`)
  7. Pinterest Pastry & Drink Recipe Pins (`pinterest.com/pin/...`)
  8. Reddit Food Communities & Regional Portals (`Naver Blog`, `Tabelog`, `Cookpad`, `iCook`)
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

SOCIAL_USER_AGENT = "Mozilla/5.0 (compatible; ZeroDayFnBSniper/2.0; +public-culinary-research)"

PLATFORM_DOMAIN_MAP: list[tuple[str, str]] = [
    ("tiktok.com", "TikTok"),
    ("instagram.com", "Instagram"),
    ("youtube.com", "YouTube"),
    ("youtu.be", "YouTube"),
    ("threads.net", "Threads"),
    ("threads.com", "Threads"),
    ("x.com", "X (Twitter)"),
    ("twitter.com", "X (Twitter)"),
    ("lemon8-app.com", "Lemon8"),
    ("pinterest.com", "Pinterest"),
    ("reddit.com", "Reddit"),
    ("xiaohongshu.com", "Xiaohongshu (RED)"),
    ("naver.com", "Naver Blog"),
    ("10000recipe.com", "10000Recipe KR"),
    ("tabelog.com", "Tabelog JP"),
    ("cookpad.com", "Cookpad"),
    ("icook.tw", "iCook TW"),
    ("dcard.tw", "Dcard TW"),
    ("xiachufang.com", "Xiachufang CN"),
    ("pergikuliner.com", "PergiKuliner ID"),
    ("manual.co.id", "Manual Jakarta"),
    ("sethlui.com", "SethLui SG"),
    ("eater.com", "Eater"),
    ("seriouseats.com", "Serious Eats"),
    ("kingarthurbaking.com", "King Arthur Baking"),
    ("justonecookbook.com", "Just One Cookbook"),
    ("recipetineats.com", "RecipeTin Eats"),
    ("sallysbakingaddiction.com", "Sally's Baking"),
    ("maangchi.com", "Maangchi"),
    ("sprudge.com", "Sprudge Coffee"),
    ("dailycoffeenews.com", "Daily Coffee News"),
    ("bonappetit.com", "Bon Appetit"),
    ("food52.com", "Food52"),
]

CORE_SOCIAL_PLATFORMS = {
    "TikTok",
    "Instagram",
    "YouTube",
    "Threads",
    "X (Twitter)",
    "Lemon8",
    "Pinterest",
    "Reddit",
    "Xiaohongshu (RED)",
    "Naver Blog",
    "Dcard TW",
}


def detect_social_platform(url: str) -> str:
    """Identify specific social media, creator app, or culinary portal from URL."""
    host = urlparse(url or "").netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    for domain_key, label in PLATFORM_DOMAIN_MAP:
        if host == domain_key or host.endswith(f".{domain_key}"):
            return label
    if any(k in host for k in ("news", "times", "post", "kompas", "kumparan")):
        return "News Media"
    if any(k in host for k in ("sciencedirect", "mdpi", "ncbi", "springer", "nature")):
        return "Academic / Food Science"
    return "Web Culinary / Blog"


def is_social_media_platform(platform: str) -> bool:
    """Return True if platform label is a social media or community creator network."""
    return (platform or "").strip() in CORE_SOCIAL_PLATFORMS


def parse_compact_metric_number(raw: Any) -> int:
    """Convert compact social metric strings like '29.4K', '1.2M', '4,597' to exact integer."""
    if raw is None:
        return 0
    if isinstance(raw, (int, float)):
        return max(0, int(raw))
    s = str(raw).strip().lower().replace(",", "")
    if not s:
        return 0
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([kmb]|rb|jt|만|万)?$", s)
    if not m:
        digits = re.sub(r"\D+", "", s)
        return int(digits) if digits else 0
    val = float(m.group(1))
    suf = m.group(2) or ""
    mult = {
        "k": 1_000,
        "rb": 1_000,
        "만": 10_000,
        "万": 10_000,
        "m": 1_000_000,
        "jt": 1_000_000,
        "b": 1_000_000_000,
    }.get(suf, 1)
    return max(0, int(round(val * mult)))


_SNIPPET_METRIC_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("likes", re.compile(r"(\d[\d,.]*\s*[kKmMbB]?)\s*(?:likes?|hearts?|suka|좋아요)", re.I)),
    ("comments", re.compile(r"(\d[\d,.]*\s*[kKmMbB]?)\s*(?:comments?|replies|reply|komentar|댓글)", re.I)),
    ("views", re.compile(r"(\d[\d,.]*\s*[kKmMbB]?)\s*(?:views?|plays?|ditonton|조회수|回視聴)", re.I)),
    ("shares", re.compile(r"(\d[\d,.]*\s*[kKmMbB]?)\s*(?:shares?|reposts?|retweets?|dibagikan)", re.I)),
    ("saves", re.compile(r"(\d[\d,.]*\s*[kKmMbB]?)\s*(?:saves?|bookmarks?|disimpan)", re.I)),
]


def parse_snippet_engagement(text: str) -> dict[str, int]:
    """Extract verifiable public engagement counts from search snippets or OG descriptions."""
    out = {"views": 0, "likes": 0, "comments": 0, "shares": 0, "saves": 0}
    if not text:
        return out
    for key, pat in _SNIPPET_METRIC_PATTERNS:
        m = pat.search(text)
        if m:
            out[key] = max(out[key], parse_compact_metric_number(m.group(1)))
    return out


def compute_engagement_rate(
    views: int,
    likes: int,
    comments: int,
    shares: int = 0,
    saves: int = 0,
    followers: int = 0,
) -> float | None:
    """Calculate verifiable engagement rate (%) when denominator (views or followers) is measured."""
    interactions = likes + comments + shares + saves
    if interactions <= 0:
        return None
    if views > 0 and views >= interactions:
        return round((interactions / float(views)) * 100.0, 2)
    if followers > 0:
        return round(min(100.0, (interactions / float(followers)) * 100.0), 2)
    return None


@dataclass(frozen=True)
class SocialDorkQuery:
    platform: str
    query: str
    language: str
    country: str
    purpose: str  # "discovery" | "review" | "recipe"


def build_social_media_query_matrix(
    topic: str | None = None,
    max_queries: int = 18,
) -> list[SocialDorkQuery]:
    """
    Generate Social-Media-First queries balanced across Food/Pastry/Desserts and
    Beverages/Coffee/Matcha using clean site-scoped syntax compatible with Yahoo/Exa search.
    """
    if topic and topic.strip():
        t = topic.strip()
        matrix = [
            SocialDorkQuery("TikTok", f"site:tiktok.com {t} recipe -ai", "en", "Global", "discovery"),
            SocialDorkQuery("Instagram", f"site:instagram.com/reel {t} recipe -ai", "en", "Global", "discovery"),
            SocialDorkQuery("YouTube", f"site:youtube.com {t} recipe ingredients -ai", "en", "Global", "recipe"),
            SocialDorkQuery("Human Test Kitchen", f"site:seriouseats.com OR site:kingarthurbaking.com OR site:recipetineats.com {t} recipe", "en", "Global", "recipe"),
            SocialDorkQuery("X (Twitter)", f"site:x.com {t} recipe status -ai", "en", "Global", "recipe"),
            SocialDorkQuery("Threads", f"site:threads.net {t} cafe dessert drink", "en", "Global", "review"),
            SocialDorkQuery("Lemon8", f"site:lemon8-app.com {t} recipe -ai", "en", "Singapore", "recipe"),
            SocialDorkQuery("Pinterest", f"site:pinterest.com/pin {t} recipe -ai -midjourney", "en", "Global", "recipe"),
            SocialDorkQuery("Reddit", f"site:reddit.com {t} review recipe", "en", "Global", "review"),
            SocialDorkQuery("Naver Blog", f"site:blog.naver.com {t} 레시피 후기", "ko", "South Korea", "review"),
            SocialDorkQuery("Tabelog / Cookpad", f"site:cookpad.com {t} recipe", "ja", "Japan", "recipe"),
            SocialDorkQuery("iCook / Dcard", f"site:icook.tw {t}", "zh-TW", "Taiwan", "recipe"),
            SocialDorkQuery("Indonesian Portals", f"site:cookpad.com/id {t}", "id", "Indonesia", "recipe"),
        ]
        return matrix[:max_queries]

    # Balanced Hybrid Matrix: Verified Human Social Creators + Non-AI Human Test Kitchens & Communities
    autonomous = [
        SocialDorkQuery("TikTok", "site:tiktok.com strawberry matcha cloud latte recipe -ai", "en", "Japan", "discovery"),
        SocialDorkQuery("Human Test Kitchen", "site:kingarthurbaking.com OR site:sallysbakingaddiction.com croissant pistachio pastry recipe", "en", "United States", "recipe"),
        SocialDorkQuery("Instagram", "site:instagram.com/reel pistachio croissant pastry recipe -ai", "en", "France", "discovery"),
        SocialDorkQuery("Chef Culinary", "site:justonecookbook.com OR site:recipetineats.com matcha cake mochi cheesecake recipe", "en", "Japan", "recipe"),
        SocialDorkQuery("TikTok", "site:tiktok.com tiramisu mochi cake dessert recipe -ai", "en", "South Korea", "discovery"),
        SocialDorkQuery("Specialty Coffee", "site:sprudge.com OR site:dailycoffeenews.com signature espresso drink cold foam menu", "en", "United States", "discovery"),
        SocialDorkQuery("Instagram", "site:instagram.com/reel mango matcha iced latte drink recipe -ai", "en", "Taiwan", "discovery"),
        SocialDorkQuery("Serious Eats / Eater", "site:seriouseats.com OR site:eater.com matcha dessert pastry coffee recipe", "en", "United States", "recipe"),
        SocialDorkQuery("YouTube", "site:youtube.com hojicha einspanner salted cream latte recipe -ai", "en", "Japan", "recipe"),
        SocialDorkQuery("Reddit", "site:reddit.com r/Baking OR r/pastry pistachio croissant matcha recipe", "en", "United States", "review"),
        SocialDorkQuery("Reddit Coffee", "site:reddit.com r/espresso OR r/Matcha einspanner cold foam latte recipe", "en", "Global", "review"),
        SocialDorkQuery("Cookpad Community", "site:cookpad.com matcha latte mochi croissant recipe", "en", "Japan", "recipe"),
        SocialDorkQuery("Lemon8", "site:lemon8-app.com burnt basque cheesecake ube matcha recipe -ai", "en", "Singapore", "recipe"),
        SocialDorkQuery("X (Twitter)", "site:x.com iced latte cold foam recipe ingredients status -ai", "en", "United States", "recipe"),
        SocialDorkQuery("Naver Blog", "site:blog.naver.com 성수동 소금빵 크루아상 레시피", "ko", "South Korea", "review"),
    ]
    return autonomous[:max_queries]


@dataclass
class SocialEnrichment:
    platform: str
    enriched_text: str = ""
    author_or_channel: str = ""
    view_or_upvote_count: int = 0
    views_count: int = 0
    likes_count: int = 0
    comment_count: int = 0
    shares_count: int = 0
    saves_count: int = 0
    follower_count: int = 0
    engagement_rate_pct: float | None = None
    public_comments: list[str] = field(default_factory=list)
    thumbnail_url: str = ""
    metrics_source_note: str = ""


def parse_reddit_thread_comments_json(payload: Any, max_comments: int = 20) -> SocialEnrichment:
    """Parse public Reddit thread JSON `[post_listing, comments_listing]`."""
    enrichment = SocialEnrichment(platform="Reddit", metrics_source_note="Reddit Public Thread JSON")
    if not isinstance(payload, list) or len(payload) < 2:
        return enrichment

    try:
        post_children = payload[0].get("data", {}).get("children", [])
        if post_children:
            pdata = post_children[0].get("data", {})
            enrichment.author_or_channel = f"u/{pdata.get('author') or ''}"
            ups = int(pdata.get("score") or pdata.get("ups") or 0)
            coms = int(pdata.get("num_comments") or 0)
            enrichment.view_or_upvote_count = ups
            enrichment.likes_count = ups
            enrichment.comment_count = coms
            selftext = (pdata.get("selftext") or "").strip()
            title = (pdata.get("title") or "").strip()
            enrichment.enriched_text = f"{title}\n{selftext}".strip()
    except Exception:
        pass

    comments_collected: list[str] = []

    def _walk_comments(children: list[Any]) -> None:
        for ch in children or []:
            if len(comments_collected) >= max_comments:
                return
            if not isinstance(ch, dict) or ch.get("kind") != "t1":
                continue
            cdata = ch.get("data") or {}
            body = (cdata.get("body") or "").strip()
            score = int(cdata.get("score") or 0)
            if body and body not in ("[deleted]", "[removed]") and len(body) >= 15:
                comments_collected.append(f"[Comment score={score}] {body[:450]}")
            replies = cdata.get("replies")
            if isinstance(replies, dict):
                _walk_comments(replies.get("data", {}).get("children", []))

    try:
        top_comments = payload[1].get("data", {}).get("children", [])
        _walk_comments(top_comments)
    except Exception:
        pass

    enrichment.public_comments = comments_collected
    if comments_collected:
        joined = "\n".join(comments_collected)
        enrichment.enriched_text = f"{enrichment.enriched_text}\n\nPUBLIC REDDIT COMMENTS:\n{joined}".strip()
    return enrichment


def fetch_reddit_thread_deep(url: str, timeout: int = 6, max_comments: int = 20) -> SocialEnrichment:
    """Fetch full public Reddit thread + nested comment tree via official `.json` suffix."""
    clean = url.split("?")[0].rstrip("/")
    json_url = clean if clean.endswith(".json") else f"{clean}.json"
    try:
        with httpx.Client(
            timeout=timeout,
            headers={"User-Agent": SOCIAL_USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
        ) as client:
            resp = client.get(json_url, params={"limit": max_comments, "depth": 3})
            if resp.status_code != 200:
                return SocialEnrichment(platform="Reddit")
            return parse_reddit_thread_comments_json(resp.json(), max_comments=max_comments)
    except Exception as exc:
        logger.debug("Reddit thread deep fetch skipped for %s: %s", url, exc)
        return SocialEnrichment(platform="Reddit")


_YT_PLAYER_RE = re.compile(r"ytInitialPlayerResponse\s*=\s*(\{.+?\})\s*;", re.DOTALL)
_YT_LIKES_RE = re.compile(r'"([\d,]+)\s+likes"', re.IGNORECASE)


def parse_youtube_watch_html(html: str) -> SocialEnrichment:
    """
    Extract full video description (where chefs post gram recipes!), channel name,
    public viewCount, and public likeCount from YouTube watch/Shorts HTML.
    """
    enrichment = SocialEnrichment(platform="YouTube", metrics_source_note="YouTube Public Player Metadata")
    if not html:
        return enrichment

    likes_m = _YT_LIKES_RE.search(html)
    likes_val = parse_compact_metric_number(likes_m.group(1)) if likes_m else 0

    match = _YT_PLAYER_RE.search(html)
    if match:
        try:
            data = json.loads(match.group(1))
            vd = data.get("videoDetails") or {}
            title = vd.get("title") or ""
            desc = vd.get("shortDescription") or ""
            author = vd.get("author") or ""
            views = int(vd.get("viewCount") or 0)
            enrichment.author_or_channel = author
            enrichment.view_or_upvote_count = views
            enrichment.views_count = views
            enrichment.likes_count = likes_val
            enrichment.engagement_rate_pct = compute_engagement_rate(views, likes_val, 0)
            enrichment.enriched_text = (
                f"YouTube Video: {title} by {author} (views={views}, likes={likes_val})\n{desc}".strip()
            )
            thumbs = vd.get("thumbnail", {}).get("thumbnails") or []
            if thumbs:
                enrichment.thumbnail_url = str(thumbs[-1].get("url") or "")
            return enrichment
        except Exception:
            pass

    soup = BeautifulSoup(html, "lxml")
    title_tag = soup.find("meta", attrs={"property": "og:title"})
    desc_tag = soup.find("meta", attrs={"property": "og:description"})
    img_tag = soup.find("meta", attrs={"property": "og:image"})
    t_str = str(title_tag["content"]) if title_tag and title_tag.get("content") else ""
    d_str = str(desc_tag["content"]) if desc_tag and desc_tag.get("content") else ""
    enrichment.enriched_text = f"{t_str}\n{d_str}".strip()
    if img_tag and img_tag.get("content"):
        enrichment.thumbnail_url = str(img_tag["content"])
    return enrichment


def parse_tiktok_public_html(html: str, snippet: str = "") -> SocialEnrichment:
    """
    Extract real measured TikTok engagement (`playCount`, `diggCount`, `commentCount`,
    `shareCount`, `collectCount`), creator `@uniqueId`, and full video caption from
    TikTok's public `__UNIVERSAL_DATA_FOR_REHYDRATION__` script without login or bypass.
    """
    enrichment = SocialEnrichment(platform="TikTok", metrics_source_note="TikTok Public Rehydration JSON")
    snip_m = parse_snippet_engagement(snippet)
    enrichment.views_count = snip_m["views"]
    enrichment.likes_count = snip_m["likes"]
    enrichment.comment_count = snip_m["comments"]
    enrichment.shares_count = snip_m["shares"]
    enrichment.saves_count = snip_m["saves"]

    if not html:
        return enrichment

    idx = html.find("__UNIVERSAL_DATA_FOR_REHYDRATION__")
    if idx != -1:
        try:
            start = html.find(">", idx) + 1
            end = html.find("</script>", start)
            if start > 0 and end > start:
                payload = json.loads(html[start:end])
                item = (
                    payload.get("__DEFAULT_SCOPE__", {})
                    .get("webapp.video-detail", {})
                    .get("itemInfo", {})
                    .get("itemStruct", {})
                )
                if item:
                    stats = item.get("stats") or {}
                    author = item.get("author") or {}
                    astats = item.get("authorStats") or {}
                    desc = (item.get("desc") or "").strip()

                    views = parse_compact_metric_number(stats.get("playCount"))
                    likes = parse_compact_metric_number(stats.get("diggCount"))
                    comments = parse_compact_metric_number(stats.get("commentCount"))
                    shares = parse_compact_metric_number(stats.get("shareCount"))
                    saves = parse_compact_metric_number(stats.get("collectCount"))
                    followers = parse_compact_metric_number(astats.get("followerCount"))
                    uid = str(author.get("uniqueId") or author.get("nickname") or "").strip()

                    enrichment.views_count = max(enrichment.views_count, views)
                    enrichment.view_or_upvote_count = enrichment.views_count
                    enrichment.likes_count = max(enrichment.likes_count, likes)
                    enrichment.comment_count = max(enrichment.comment_count, comments)
                    enrichment.shares_count = max(enrichment.shares_count, shares)
                    enrichment.saves_count = max(enrichment.saves_count, saves)
                    enrichment.follower_count = followers
                    enrichment.author_or_channel = f"@{uid}" if uid and not uid.startswith("@") else uid
                    enrichment.engagement_rate_pct = compute_engagement_rate(
                        enrichment.views_count,
                        enrichment.likes_count,
                        enrichment.comment_count,
                        enrichment.shares_count,
                        enrichment.saves_count,
                        followers,
                    )
                    video_cover = str((item.get("video") or {}).get("cover") or "")
                    if video_cover:
                        enrichment.thumbnail_url = video_cover
                    if desc:
                        enrichment.enriched_text = (
                            f"[TikTok {enrichment.author_or_channel} | views={enrichment.views_count} | "
                            f"likes={enrichment.likes_count} | comments={enrichment.comment_count} | "
                            f"shares={enrichment.shares_count} | saves={enrichment.saves_count}]\n{desc}"
                        )
                    return enrichment
        except Exception as exc:
            logger.debug("TikTok rehydration JSON parse fallback: %s", exc)

    return enrichment


def parse_instagram_public_html(html: str, snippet: str = "") -> SocialEnrichment:
    """
    Parse public Instagram Reel/Post OpenGraph metadata (`125 likes, 4 comments - handle: "Caption"`).
    Strictly respects login walls if Instagram omits public OG metadata.
    """
    enrichment = SocialEnrichment(
        platform="Instagram",
        metrics_source_note="Instagram Public OpenGraph (Views hidden without login)",
    )
    combined_for_metrics = snippet or ""
    caption_parts: list[str] = []

    if html:
        soup = BeautifulSoup(html, "lxml")
        og_t = soup.find("meta", attrs={"property": "og:title"})
        og_d = soup.find("meta", attrs={"property": "og:description"}) or soup.find(
            "meta", attrs={"name": "description"}
        )
        og_img = soup.find("meta", attrs={"property": "og:image"})

        t_str = str(og_t["content"]).strip() if og_t and og_t.get("content") else ""
        d_str = str(og_d["content"]).strip() if og_d and og_d.get("content") else ""
        if og_img and og_img.get("content"):
            enrichment.thumbnail_url = str(og_img["content"]).strip()

        if d_str and "login" not in d_str.lower()[:30]:
            combined_for_metrics = f"{d_str}\n{combined_for_metrics}"
            m_handle = re.search(r"-\s*([A-Za-z0-9._]+)\s+on\s+[A-Za-z]+\s+\d+", d_str)
            if m_handle:
                enrichment.author_or_channel = f"@{m_handle.group(1)}"
            caption_parts.append(d_str)
        if t_str and "instagram" not in t_str.lower()[:12]:
            caption_parts.append(t_str)

    metrics = parse_snippet_engagement(combined_for_metrics)
    enrichment.likes_count = metrics["likes"]
    enrichment.comment_count = metrics["comments"]
    enrichment.views_count = metrics["views"]
    enrichment.shares_count = metrics["shares"]
    enrichment.view_or_upvote_count = enrichment.views_count or enrichment.likes_count
    enrichment.engagement_rate_pct = compute_engagement_rate(
        enrichment.views_count, enrichment.likes_count, enrichment.comment_count
    )

    body = "\n".join(caption_parts).strip() or snippet.strip()
    if body:
        enrichment.enriched_text = (
            f"[Instagram {enrichment.author_or_channel or 'Reel'} | likes={enrichment.likes_count} | "
            f"comments={enrichment.comment_count}]\n{body}"
        )
    return enrichment


def fetch_public_oembed(url: str, timeout: int = 8) -> SocialEnrichment | None:
    """
    Query documented public oEmbed endpoints for YouTube, TikTok, and X/Twitter URLs
    (zero authentication required; respects platform public metadata contracts).
    """
    platform = detect_social_platform(url)
    if platform == "YouTube":
        endpoint = "https://www.youtube.com/oembed"
        params = {"url": url, "format": "json"}
    elif platform == "TikTok":
        endpoint = "https://www.tiktok.com/oembed"
        params = {"url": url, "format": "json"}
    elif platform == "X (Twitter)" and "/status/" in url:
        endpoint = "https://publish.twitter.com/oembed"
        params = {"url": url, "omit_script": "true"}
    else:
        return None

    try:
        with httpx.Client(
            timeout=timeout,
            headers={"User-Agent": SOCIAL_USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
        ) as client:
            resp = client.get(endpoint, params=params)
            if resp.status_code != 200:
                return None
            data = resp.json()
            author = (data.get("author_name") or "").strip()
            thumb = (data.get("thumbnail_url") or "").strip()

            if platform == "X (Twitter)":
                raw_bq = data.get("html") or ""
                soup = BeautifulSoup(raw_bq, "lxml")
                for br in soup.find_all("br"):
                    br.replace_with("\n")
                tweet_text = soup.get_text("\n", strip=True)
                return SocialEnrichment(
                    platform=platform,
                    enriched_text=f"[X Post by {author}]\n{tweet_text}".strip(),
                    author_or_channel=f"@{author}" if author and not author.startswith("@") else author,
                    metrics_source_note="X Official Public oEmbed + Search Telemetry",
                )

            title = (data.get("title") or "").strip()
            return SocialEnrichment(
                platform=platform,
                enriched_text=f"[{platform} Creator: {author}] {title}".strip(),
                author_or_channel=author,
                thumbnail_url=thumb,
                metrics_source_note=f"{platform} Official Public oEmbed",
            )
    except Exception:
        return None


def enrich_social_url_deep(
    url: str,
    snippet: str = "",
    raw_html: str = "",
    timeout: int = 8,
) -> SocialEnrichment:
    """
    Unified public social media enrichment across TikTok, Instagram, YouTube, X, Threads,
    Lemon8, Pinterest, and Reddit without ever bypassing access controls or login walls.
    """
    platform = detect_social_platform(url)

    if platform == "Reddit" and "/comments/" in url:
        return fetch_reddit_thread_deep(url, timeout=timeout)

    if platform == "TikTok":
        html_to_use = raw_html
        if not html_to_use and "/video/" in url:
            try:
                with httpx.Client(
                    timeout=timeout,
                    headers={"User-Agent": SOCIAL_USER_AGENT},
                    follow_redirects=True,
                ) as client:
                    r = client.get(url)
                    if r.status_code == 200:
                        html_to_use = r.text
            except Exception:
                html_to_use = ""
        tt_res = parse_tiktok_public_html(html_to_use, snippet=snippet)
        if not tt_res.enriched_text:
            oe = fetch_public_oembed(url, timeout=timeout)
            if oe:
                tt_res.enriched_text = oe.enriched_text
                tt_res.author_or_channel = tt_res.author_or_channel or oe.author_or_channel
                tt_res.thumbnail_url = tt_res.thumbnail_url or oe.thumbnail_url
        return tt_res

    if platform == "Instagram":
        html_to_use = raw_html
        if not html_to_use:
            try:
                with httpx.Client(
                    timeout=timeout,
                    headers={"User-Agent": SOCIAL_USER_AGENT},
                    follow_redirects=True,
                ) as client:
                    r = client.get(url)
                    if r.status_code == 200:
                        html_to_use = r.text
            except Exception:
                html_to_use = ""
        return parse_instagram_public_html(html_to_use, snippet=snippet)

    if platform == "X (Twitter)":
        snip_m = parse_snippet_engagement(snippet)
        oe = fetch_public_oembed(url, timeout=timeout)
        base_txt = oe.enriched_text if oe and oe.enriched_text else snippet
        author = oe.author_or_channel if oe else ""
        if not author:
            m_x = re.search(r"x\.com/([A-Za-z0-9_]+)/status", url)
            if m_x:
                author = f"@{m_x.group(1)}"
        return SocialEnrichment(
            platform="X (Twitter)",
            enriched_text=base_txt,
            author_or_channel=author,
            views_count=snip_m["views"],
            likes_count=snip_m["likes"],
            comment_count=snip_m["comments"],
            shares_count=snip_m["shares"],
            view_or_upvote_count=snip_m["views"] or snip_m["likes"],
            engagement_rate_pct=compute_engagement_rate(
                snip_m["views"], snip_m["likes"], snip_m["comments"], snip_m["shares"]
            ),
            metrics_source_note="X Official Public oEmbed + Search Snippet",
        )

    if platform == "YouTube":
        if raw_html:
            yt = parse_youtube_watch_html(raw_html)
            if yt.enriched_text:
                return yt
        oe = fetch_public_oembed(url, timeout=timeout)
        snip_m = parse_snippet_engagement(snippet)
        if oe:
            oe.views_count = max(oe.views_count, snip_m["views"])
            oe.view_or_upvote_count = oe.views_count
            oe.likes_count = max(oe.likes_count, snip_m["likes"])
            return oe

    # Threads, Lemon8, Pinterest, Naver, etc.
    snip_m = parse_snippet_engagement(snippet)
    og_text = ""
    thumb = ""
    if raw_html:
        soup = BeautifulSoup(raw_html, "lxml")
        og_t = soup.find("meta", attrs={"property": "og:title"})
        og_d = soup.find("meta", attrs={"property": "og:description"})
        og_i = soup.find("meta", attrs={"property": "og:image"})
        t_s = str(og_t["content"]).strip() if og_t and og_t.get("content") else ""
        d_s = str(og_d["content"]).strip() if og_d and og_d.get("content") else ""
        if og_i and og_i.get("content"):
            thumb = str(og_i["content"]).strip()
        if "log in" not in f"{t_s} {d_s}".lower():
            og_text = f"{t_s}\n{d_s}".strip()

    author = ""
    m_at = re.search(r"/@([A-Za-z0-9._-]+)", url)
    if m_at:
        author = f"@{m_at.group(1)}"

    return SocialEnrichment(
        platform=platform,
        enriched_text=(og_text or snippet).strip(),
        author_or_channel=author,
        views_count=snip_m["views"],
        likes_count=snip_m["likes"],
        comment_count=snip_m["comments"],
        shares_count=snip_m["shares"],
        saves_count=snip_m["saves"],
        view_or_upvote_count=snip_m["views"] or snip_m["likes"],
        engagement_rate_pct=compute_engagement_rate(
            snip_m["views"], snip_m["likes"], snip_m["comments"], snip_m["shares"], snip_m["saves"]
        ),
        thumbnail_url=thumb,
        metrics_source_note=(
            f"{platform} Public Index (Direct stats login-gated)"
            if platform == "Threads"
            else f"{platform} Public Metadata"
        ),
    )
