"""Smoke test: every Streamlit page renders without exceptions."""
from pathlib import Path

import pytest

pytest.importorskip("streamlit.testing.v1")
from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(Path(__file__).resolve().parents[2] / "app.py")
PAGES = ["dashboard", "research_factory", "mcp_auditor", "orchestrator", "rag_hub", "plex", "image_studio", "analytics",
         "settings"]


@pytest.mark.parametrize("page", PAGES)
def test_page_renders(page):
    at = AppTest.from_file(APP, default_timeout=30)
    at.session_state["nav"] = page
    at.run()
    assert not at.exception
    assert not at.error
