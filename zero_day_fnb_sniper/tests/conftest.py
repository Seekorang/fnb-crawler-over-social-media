"""Shared pytest fixtures for ZERO-DAY F&B SNIPER 2.0."""

from __future__ import annotations

import json
import sys
from pathlib import Path

_PROJECT_PARENT = str(Path(__file__).resolve().parents[2])
if _PROJECT_PARENT not in sys.path:
    sys.path.insert(0, _PROJECT_PARENT)

import pytest

from zero_day_fnb_sniper.database.database import get_session, init_db, reset_engine_cache
from zero_day_fnb_sniper.llm.client import LLMCallMeta, LLMProvider


class FakeLLMProvider(LLMProvider):
    """Deterministic test LLM provider returning pre-configured JSON dicts."""

    provider_name = "mock_llm"
    model_name = "mock-llama-3.3-70b"

    def __init__(self, responses: list[dict] | None = None) -> None:
        self._responses = list(responses or [])
        self.calls: list[dict] = []

    def queue_response(self, payload: dict) -> None:
        self._responses.append(payload)

    def complete_raw(
        self,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool = True,
    ) -> tuple[str, LLMCallMeta]:
        self.calls.append({"system": system_prompt, "user": user_prompt})
        if not self._responses:
            raise AssertionError("FakeLLMProvider has no queued responses left!")
        payload = self._responses.pop(0)
        return json.dumps(payload, ensure_ascii=False), LLMCallMeta(
            provider=self.provider_name,
            model=self.model_name,
            prompt_tokens=150,
            completion_tokens=200,
            estimated_cost_usd=0.00025,
            duration_ms=12,
        )


@pytest.fixture()
def temp_db_url(tmp_path: Path) -> str:
    """Create a fresh temporary SQLite database with all 12 tables and seeded catalog."""
    reset_engine_cache()
    db_file = tmp_path / "test_sniper_v2.db"
    url = f"sqlite:///{db_file.as_posix()}"
    init_db(url, seed_reference=True)
    yield url
    reset_engine_cache()


@pytest.fixture()
def db_session(temp_db_url: str):
    """Provide an active SQLAlchemy Session bound to the temporary database."""
    with get_session(temp_db_url) as session:
        yield session
