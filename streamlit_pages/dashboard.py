"""Dashboard page: system status, tool launcher and recent activity."""
from __future__ import annotations

import streamlit as st

from core_kit.llm_client import PROVIDER_LABELS, START_HINTS
from core_kit.settings import Settings
from core_kit.sqlite_store import SQLiteStore
from modules.dashboard.widgets import comfy_online, llm_online, metric_row, online_label, status_badge
from projects import discover_projects


def _open_page(page: str) -> None:
    st.session_state["nav"] = page


def render(store: SQLiteStore, settings: Settings) -> None:
    """Render the dashboard."""
    st.title("🧭 AI Portfolio Command Center")
    st.caption("Local-first launcher for your AI tools · SQLite · Ollama · LM Studio · ComfyUI · MCP")

    provider = settings.llm.provider
    text_online = llm_online(provider)
    metric_row(
        {
            "Projects": store.count("projects"),
            "Agent runs": store.count("agent_runs"),
            "Images": store.count("generated_images"),
            f"{PROVIDER_LABELS[provider]} (text)": online_label(text_online),
            "ComfyUI (images)": online_label(comfy_online()),
        }
    )
    if not text_online:
        st.info(
            f"{PROVIDER_LABELS[provider]} is not reachable at {settings.llm.base_url}. Tools still run "
            f"in offline mode with placeholder output. {START_HINTS[provider]}"
        )

    st.subheader("Tool launcher")
    plugins = discover_projects()
    columns = st.columns(3)
    for index, plugin in enumerate(plugins):
        with columns[index % 3].container(border=True):
            st.markdown(f"#### {plugin.icon} {plugin.name}")
            st.caption(plugin.description)
            st.write(status_badge(plugin.status))
            if plugin.page:
                st.button(
                    "Open",
                    key=f"open_{plugin.slug}",
                    on_click=_open_page,
                    args=(plugin.page,),
                    type="primary",
                )
            else:
                st.button("Coming soon", key=f"open_{plugin.slug}", disabled=True)

    st.subheader("Recent activity")
    activity = store.query_df(
        "SELECT created_at, actor, action, detail FROM audit_log ORDER BY id DESC LIMIT 15"
    )
    if activity.empty:
        st.caption("No activity yet. Run a pipeline from the Research Factory.")
    else:
        st.dataframe(activity, hide_index=True)
