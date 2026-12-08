"""Shared pytest fixtures."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core_kit.llm_client import LLMResponse  # noqa: E402
from core_kit.sqlite_store import SQLiteStore  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True, scope="session")
def _keep_test_logs_out_of_app_logs():
    """Detach the app's log-file handlers so tests never write to logs/*.log."""
    detached = []
    for name in ("aipcc", "aipcc.agents"):
        logger = logging.getLogger(name)
        for handler in list(logger.handlers):
            if isinstance(handler, logging.FileHandler):
                logger.removeHandler(handler)
                detached.append((logger, handler))
    yield
    for logger, handler in detached:
        logger.addHandler(handler)


@pytest.fixture
def store(tmp_path) -> SQLiteStore:
    """A fresh, initialised database in a temp folder."""
    db = SQLiteStore(tmp_path / "test.db")
    db.initialize()
    return db


class FakeLLM:
    """Deterministic stand-in for LLMClient."""

    model = "fake-model"

    def generate(self, prompt: str, system: str | None = None, model: str | None = None) -> LLMResponse:
        return LLMResponse(text=f"echo: {prompt[:40]}", model=self.model)


@pytest.fixture
def fake_llm() -> FakeLLM:
    """A fake LLM client."""
    return FakeLLM()
