"""AI Portfolio Command Center - Streamlit entry point.

Run with:

    streamlit run app.py

This module configures the page, makes sure the SQLite database exists,
and routes the sidebar navigation to the page modules in ``streamlit_pages``.
Every page module exposes ``render(store, settings)``.
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core_kit.llm_client import PROVIDER_LABELS  # noqa: E402
from core_kit.logger import get_logger  # noqa: E402
from core_kit.settings import get_settings  # noqa: E402
from core_kit.sqlite_store import SQLiteStore  # noqa: E402

# Page module name -> sidebar label. Add new pages here.
PAGES: dict[str, str] = {
    "dashboard": "🧭 Dashboard",
    "research_factory": "🔬 Research Factory",
    "mcp_auditor": "🛡️ MCP Auditor",
    "orchestrator": "🤝 AI Orchestrator",
    "rag_hub": "📚 RAG Knowledge Hub",
    "plex": "🎬 Plex Metadata Engine",
    "image_studio": "🎨 Image Studio",
    "analytics": "📈 Analytics",
    "settings": "⚙️ Settings",
}

st.set_page_config(
    page_title="AI Portfolio Command Center",
    page_icon="🧭",
    layout="wide",
)

log = get_logger("app")


@st.cache_resource
def bootstrap() -> SQLiteStore:
    """Create or upgrade the database from schema.sql (idempotent) and return the store."""
    store = SQLiteStore()
    store.initialize()
    log.info("Database ready at %s", store.db_path)
    return store


def main() -> None:
    """Render the sidebar and the selected page."""
    settings = get_settings()
    store = bootstrap()

    st.sidebar.title("🧭 Command Center")
    st.sidebar.caption(f"v{settings.app.version} · {settings.app.environment}")
    if "nav" not in st.session_state:
        st.session_state["nav"] = "dashboard"
    page_key = st.sidebar.radio(
        "Navigate",
        options=list(PAGES),
        format_func=lambda key: PAGES[key],
        key="nav",
    )
    st.sidebar.divider()
    providers = list(PROVIDER_LABELS)
    settings.llm.provider = st.sidebar.selectbox(
        "Text model provider",
        options=providers,
        format_func=PROVIDER_LABELS.get,
        index=providers.index(settings.llm.provider),
        key="llm_provider",
    )
    st.sidebar.caption("Local-first · SQLite · Ollama · LM Studio · ComfyUI · MCP")

    module = importlib.import_module(f"streamlit_pages.{page_key}")
    try:
        module.render(store=store, settings=settings)
    except Exception as exc:  # keep the shell alive if one page breaks
        log.exception("Page %s failed", page_key)
        st.error(f"This page hit an error: {exc}")


main()
