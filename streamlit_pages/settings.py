"""Settings page: local AI services, configuration and database maintenance."""
from __future__ import annotations

import streamlit as st
import yaml

from core_kit.comfy_client import ComfyClient
from core_kit.llm_client import PROVIDER_LABELS, START_HINTS, LLMClient
from core_kit.settings import PROJECT_ROOT, Settings
from core_kit.sqlite_store import SQLiteStore


def render(store: SQLiteStore, settings: Settings) -> None:
    """Render settings."""
    st.title("⚙️ Settings")
    st.caption(f"Project root: {PROJECT_ROOT}")

    st.subheader("Local AI services")
    st.caption(
        f"Active text provider: **{PROVIDER_LABELS[settings.llm.provider]}** (switch in the sidebar; "
        "the default is `llm.provider` in config.yaml)."
    )
    if st.button("Check services", type="primary"):
        for provider, label in PROVIDER_LABELS.items():
            client = LLMClient(provider=provider)
            models = client.chat_models()
            if client.is_available():
                st.success(f"{label} at {client.base_url}: {', '.join(models) or 'no chat models yet'}")
            else:
                st.error(f"{label} not reachable at {client.base_url}. {START_HINTS[provider]}")
        comfy = ComfyClient()
        if comfy.is_available():
            checkpoints = comfy.list_checkpoints()
            st.success(f"ComfyUI at {comfy.base_url}: {', '.join(checkpoints) or 'no checkpoints yet'}")
        else:
            st.error(f"ComfyUI not reachable at {comfy.base_url}. See the Image Studio page for setup.")

    st.subheader("Database")
    st.write(f"`{store.db_path}`")
    c1, c2 = st.columns(2)
    if c1.button("Re-apply schema"):
        store.initialize()
        st.success("Schema applied.")
    if c2.button("Back up database"):
        st.success(f"Backup written to {store.backup()}")

    st.subheader("Effective configuration")
    st.caption("Edit config.yaml or .env and restart the app to change these.")
    st.code(yaml.safe_dump(settings.model_dump(), sort_keys=False, allow_unicode=True), language="yaml")
