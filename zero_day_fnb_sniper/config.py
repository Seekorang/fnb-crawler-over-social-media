"""
Central configuration management for ZERO-DAY F&B SNIPER 2.0.
Loads settings strictly from environment variables / .env files without
ever hardcoding sensitive API credentials.
"""

from __future__ import annotations

import logging
import sys
from functools import lru_cache
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT_DIR = PACKAGE_DIR.parent


def _resolve_env_files() -> tuple[str, ...]:
    candidates = [
        PACKAGE_DIR / ".env",
        ROOT_DIR / ".env",
        Path.cwd() / ".env",
    ]
    return tuple(str(p) for p in candidates)


GEOGRAPHIC_TIERS: dict[str, list[dict[str, str]]] = {
    "Tier 1": [
        {"country": "South Korea", "code": "KR", "language": "ko"},
        {"country": "Taiwan", "code": "TW", "language": "zh-TW"},
        {"country": "Japan", "code": "JP", "language": "ja"},
        {"country": "China", "code": "CN", "language": "zh-CN"},
    ],
    "Tier 2": [
        {"country": "United States", "code": "US", "language": "en"},
        {"country": "United Kingdom", "code": "GB", "language": "en"},
        {"country": "France", "code": "FR", "language": "en"},
        {"country": "Italy", "code": "IT", "language": "en"},
        {"country": "Australia", "code": "AU", "language": "en"},
    ],
    "Tier 3": [
        {"country": "Singapore", "code": "SG", "language": "en"},
        {"country": "Thailand", "code": "TH", "language": "en"},
        {"country": "Malaysia", "code": "MY", "language": "en"},
        {"country": "Vietnam", "code": "VN", "language": "en"},
        {"country": "Indonesia", "code": "ID", "language": "id"},
    ],
}

SUPPORTED_LANGUAGES = ("en", "ko", "zh-TW", "zh-CN", "ja", "id")

FOOD_CATEGORIES = (
    "Coffee and espresso",
    "Non-coffee beverages",
    "Tea and matcha",
    "Desserts",
    "Bakery and pastries",
    "Cakes and confectionery",
    "Savory food",
    "Street food",
    "Fusion cuisine",
    "Functional food",
    "Novel ingredients",
    "Cooking techniques",
    "Other food innovations",
)

SOURCE_CATEGORIES = (
    "Social Media",
    "Food Communities",
    "Food Publications",
    "Commercial Sources",
    "Research Sources",
)

SENSORY_DIMENSIONS = (
    "sweetness",
    "saltiness",
    "sourness",
    "bitterness",
    "umami",
    "creaminess",
    "acidity",
    "spiciness",
    "aroma_intensity",
    "crunchiness",
    "crispiness",
    "chewiness",
    "smoothness",
    "richness",
    "refreshing_sensation",
)


class Settings(BaseSettings):
    """Pydantic Settings for ZERO-DAY F&B SNIPER 2.0."""

    model_config = SettingsConfigDict(
        env_file=_resolve_env_files(),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Search Providers
    exa_api_key: str = Field(default="", description="Exa Search API Key")
    search_provider: str = Field(
        default="exa",
        description="Primary search provider: 'exa' or 'duckduckgo'",
    )
    exa_results_per_query: int = Field(default=6, ge=1, le=25)

    # LLM Providers
    groq_api_key: str = Field(default="", description="Groq API Key")
    llm_provider: str = Field(
        default="groq",
        description="Primary LLM provider: 'groq' or 'ollama'",
    )
    groq_model: str = Field(default="llama-3.3-70b-versatile")
    ollama_base_url: str = Field(default="http://localhost:11434")
    ollama_model: str = Field(default="llama3.1:8b")
    llm_temperature: float = Field(default=0.2, ge=0.0, le=1.0)
    llm_max_tokens: int = Field(default=3072, ge=256, le=8192)

    # Database & Caching
    database_path: str = Field(default="data/sniper_v2.db")
    cache_ttl_hours: int = Field(default=6, ge=0, le=168)

    # Scoring & Filtering Thresholds
    novelty_threshold: float = Field(default=7.0, ge=0.0, le=10.0)
    telegram_min_novelty: float = Field(default=7.5, ge=0.0, le=10.0)
    telegram_min_commercial: float = Field(default=6.5, ge=0.0, le=10.0)
    telegram_max_alerts_per_run: int = Field(default=5, ge=1, le=50)
    min_content_chars: int = Field(default=150, ge=50)
    semantic_duplicate_threshold: float = Field(default=0.84, ge=0.5, le=0.99)
    name_duplicate_threshold: float = Field(default=0.86, ge=0.5, le=0.99)

    # Telegram Notifications
    telegram_bot_token: str = Field(default="", description="Telegram Bot API Token")
    telegram_chat_id: str = Field(default="", description="Telegram Chat / Channel ID")
    dashboard_base_url: str = Field(default="http://localhost:8501")

    # Scheduling & Discovery Window
    discovery_window_hours: int = Field(default=24, ge=1, le=168)
    schedule_interval_hours: int = Field(default=6, ge=1, le=24)
    daily_report_hour: int = Field(default=8, ge=0, le=23)
    timezone: str = Field(default="Asia/Jakarta")

    # Commercial Defaults
    default_overhead_pct: float = Field(default=25.0, ge=0.0, le=100.0)
    target_gross_margin_pct: float = Field(default=65.0, ge=10.0, le=95.0)

    # Reliability & Budget
    request_timeout_seconds: int = Field(default=25, ge=5, le=120)
    max_retries: int = Field(default=3, ge=1, le=6)
    max_api_budget_usd_per_run: float = Field(default=2.0, ge=0.05, le=100.0)
    log_level: str = Field(default="INFO")
    dry_run: bool = Field(default=False)

    def resolved_db_path(self) -> Path:
        """Resolve database path relative to package directory unless absolute."""
        raw = Path(self.database_path)
        resolved = raw if raw.is_absolute() else (PACKAGE_DIR / raw)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        return resolved

    def sqlite_url(self) -> str:
        """Return SQLAlchemy SQLite connection URL."""
        return f"sqlite:///{self.resolved_db_path().as_posix()}"

    def api_readiness(self) -> dict[str, bool]:
        """Return non-sensitive boolean status of configured integrations."""
        return {
            "exa_configured": bool(self.exa_api_key.strip()),
            "groq_configured": bool(self.groq_api_key.strip()),
            "telegram_configured": bool(
                self.telegram_bot_token.strip() and self.telegram_chat_id.strip()
            ),
            "ollama_configured": bool(self.ollama_base_url.strip()),
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


def reload_settings() -> Settings:
    """Clear settings cache and reload from environment."""
    get_settings.cache_clear()
    return get_settings()


def setup_logging(level: str | None = None) -> logging.Logger:
    """Configure UTF-8 safe console and rotating file logging."""
    settings = get_settings()
    lvl_name = (level or settings.log_level or "INFO").upper()
    lvl = getattr(logging, lvl_name, logging.INFO)

    log_dir = PACKAGE_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "sniper_v2.log"

    root_logger = logging.getLogger("zero_day_fnb_sniper")
    root_logger.setLevel(lvl)
    if root_logger.handlers:
        return root_logger

    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setLevel(lvl)
    stream_handler.setFormatter(formatter)

    file_handler = RotatingFileHandler(
        log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setLevel(lvl)
    file_handler.setFormatter(formatter)

    root_logger.addHandler(stream_handler)
    root_logger.addHandler(file_handler)
    return root_logger


def get_country_tier_map() -> dict[str, dict[str, Any]]:
    """Lookup map from country name -> {tier, code, language}."""
    mapping: dict[str, dict[str, Any]] = {}
    for tier_name, countries in GEOGRAPHIC_TIERS.items():
        for item in countries:
            mapping[item["country"].lower()] = {
                "tier": tier_name,
                "country": item["country"],
                "code": item["code"],
                "language": item["language"],
            }
    return mapping
