"""Global multilingual discovery engine exports."""

from zero_day_fnb_sniper.discovery.exa_search import (
    DuckDuckGoSearchProvider,
    ExaSearchProvider,
    MissingSearchConfigError,
    SearchError,
    SearchHit,
    SearchProvider,
    SearchProviderFactory,
)
from zero_day_fnb_sniper.discovery.multilingual_search import (
    DiscoveredSearchRecord,
    MultilingualDiscoveryEngine,
)
from zero_day_fnb_sniper.discovery.query_generator import DiscoveryQuery, QueryGenerator
from zero_day_fnb_sniper.discovery.social_deep_discovery import (
    SocialDorkQuery,
    SocialEnrichment,
    build_social_media_query_matrix,
    detect_social_platform,
    parse_reddit_thread_comments_json,
    parse_youtube_watch_html,
)
from zero_day_fnb_sniper.discovery.source_discovery import classify_source_category, extract_domain
from zero_day_fnb_sniper.discovery.wide_web_crawler import (
    WideInternetSearchProvider,
    parse_google_news_rss_xml,
    parse_reddit_search_json,
)

__all__ = [
    "DiscoveredSearchRecord",
    "DiscoveryQuery",
    "DuckDuckGoSearchProvider",
    "ExaSearchProvider",
    "MissingSearchConfigError",
    "MultilingualDiscoveryEngine",
    "QueryGenerator",
    "SearchError",
    "SearchHit",
    "SearchProvider",
    "SearchProviderFactory",
    "WideInternetSearchProvider",
    "classify_source_category",
    "extract_domain",
    "parse_google_news_rss_xml",
    "parse_reddit_search_json",
]
