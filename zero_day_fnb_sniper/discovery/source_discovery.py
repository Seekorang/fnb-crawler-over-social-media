"""
Source category taxonomy & domain classifier for ZERO-DAY F&B SNIPER 2.0.
Classifies discovered public URLs into the 5 prompt-defined source categories:
  A. Social Media
  B. Food Communities
  C. Food Publications
  D. Commercial Sources
  E. Research Sources
"""

from __future__ import annotations

from urllib.parse import urlparse

SOCIAL_DOMAINS = {
    "tiktok.com",
    "instagram.com",
    "youtube.com",
    "youtu.be",
    "pinterest.com",
    "threads.net",
    "xiaohongshu.com",
}

COMMUNITY_DOMAINS = {
    "reddit.com",
    "old.reddit.com",
    "dcard.tw",
    "ptt.cc",
    "cookpad.com",
    "icook.tw",
    "10000recipe.com",
    "xiachufang.com",
    "egullet.org",
    "thefreshloaf.com",
    "reddit.com",
    "quora.com",
    "cookidoo.international",
}

RESEARCH_DOMAINS = {
    "scholar.google.com",
    "sciencedirect.com",
    "springer.com",
    "link.springer.com",
    "nature.com",
    "mdpi.com",
    "pubmed.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov",
    "frontiersin.org",
    "wiley.com",
    "tandfonline.com",
    "acs.org",
    "pubs.acs.org",
    "arxiv.org",
    "researchgate.net",
}

PUBLICATION_DOMAINS = {
    "eater.com",
    "bonappetit.com",
    "seriouseats.com",
    "foodandwine.com",
    "timeout.com",
    "sprudge.com",
    "dailycoffeenews.com",
    "perfectdailygrind.com",
    "tabelog.com",
    "catchtable.co.kr",
    "finedininglovers.com",
    "foodnavigator.com",
    "foodnavigator-asia.com",
    "taste.com.au",
    "broadsheet.com.au",
    "michelin.com",
    "guide.michelin.com",
    "sethlui.com",
    "danielfooddiary.com",
    "manual.co.id",
    "pergikuliner.com",
    "kompas.com",
    "kumparan.com",
}


def extract_domain(url: str) -> str:
    """Return normalized lowercase domain without www."""
    host = urlparse(url or "").netloc.lower().strip()
    if host.startswith("www."):
        host = host[4:]
    return host.split(":")[0]


def classify_source_category(url: str, title: str = "", snippet: str = "") -> str:
    """Classify a public URL into one of the 5 source categories."""
    domain = extract_domain(url)
    combined = f"{url} {title} {snippet}".lower()

    for d in SOCIAL_DOMAINS:
        if domain == d or domain.endswith(f".{d}"):
            return "Social Media"

    for d in RESEARCH_DOMAINS:
        if domain == d or domain.endswith(f".{d}") or domain.endswith(".edu") or ".ac." in domain:
            return "Research Sources"

    for d in COMMUNITY_DOMAINS:
        if domain == d or domain.endswith(f".{d}"):
            return "Food Communities"

    for d in PUBLICATION_DOMAINS:
        if domain == d or domain.endswith(f".{d}"):
            return "Food Publications"

    if any(
        kw in combined
        for kw in (
            "menu",
            "new launch",
            "flagship",
            "bakery",
            "roastery",
            "cafe",
            "patisserie",
            "press release",
            "official store",
            "신메뉴",
            "新メニュー",
            "新品上市",
            "menu baru",
        )
    ):
        return "Commercial Sources"

    if any(
        kw in combined
        for kw in ("forum", "community", "thread", "r/", "discussion", "home barista", "baking club")
    ):
        return "Food Communities"

    if any(
        kw in combined
        for kw in ("journal", "doi", "food science", "sensory evaluation", "fermentation study", "volatile compound")
    ):
        return "Research Sources"

    return "Food Publications"
