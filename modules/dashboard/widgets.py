"""Reusable Streamlit widgets and cached service checks for the dashboard."""
from __future__ import annotations

import streamlit as st

from core_kit.comfy_client import ComfyClient
from core_kit.llm_client import LLMClient

STATUS_BADGES = {
    "active": "🟢 Active",
    "planned": "🟡 Planned",
    "archived": "⚪ Archived",
}


def status_badge(status: str) -> str:
    """Human-friendly label for a project status."""
    return STATUS_BADGES.get(status, status)


def online_label(online: bool) -> str:
    """Green/red status text."""
    return "🟢 Online" if online else "🔴 Offline"


@st.cache_data(ttl=10, show_spinner=False)
def llm_online(provider: str) -> bool:
    """Whether a text-model provider answers (cached for 10 s)."""
    return LLMClient(provider=provider).is_available()


@st.cache_data(ttl=10, show_spinner=False)
def comfy_online() -> bool:
    """Whether ComfyUI answers (cached for 10 s)."""
    return ComfyClient().is_available()


def metric_row(metrics: dict[str, object]) -> None:
    """Render a row of ``st.metric`` tiles from a label -> value mapping."""
    for column, (label, value) in zip(st.columns(len(metrics)), metrics.items()):
        column.metric(label, value)
