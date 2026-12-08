"""Plex Metadata Engine page: track media items and enrich metadata with an LLM."""
from __future__ import annotations

import json
import os

import streamlit as st

from core_kit.llm_client import LLMClient
from core_kit.settings import Settings
from core_kit.sqlite_store import SQLiteStore

ENRICH_PROMPT = (
    "Return JSON only with keys genre (list), synopsis (string, max 60 words), "
    "mood (string) and similar_titles (list of 3) for the {media_type} '{title}' ({year})."
)


def render(store: SQLiteStore, settings: Settings) -> None:
    """Render the Plex Metadata Engine."""
    st.title("🎬 Plex Metadata Engine")
    plex_url = os.getenv("PLEX_URL", "")
    has_token = bool(os.getenv("PLEX_TOKEN"))
    st.caption(
        f"Plex server: {plex_url or 'not configured'} · token {'set' if has_token else 'not set'} "
        "(configure in .env)"
    )

    with st.form("media_form", clear_on_submit=True):
        c1, c2, c3 = st.columns([3, 1, 1])
        title = c1.text_input("Title")
        year = c2.number_input("Year", min_value=1880, max_value=2100, value=2024, step=1)
        media_type = c3.selectbox("Type", ["movie", "show", "music"])
        if st.form_submit_button("Add") and title:
            store.insert("media_items", {"title": title, "year": int(year), "media_type": media_type})
            st.success(f"Added {title}")

    items = store.query("SELECT * FROM media_items ORDER BY id DESC")
    if not items:
        st.info("No media items yet.")
        return

    for item in items:
        meta = json.loads(item["metadata_json"] or "{}")
        with st.expander(f"{item['title']} ({item['year']}) · {item['media_type']}"):
            if meta:
                st.json(meta)
            if st.button("Enrich with LLM", key=f"enrich_{item['id']}"):
                prompt = ENRICH_PROMPT.format(**item)
                text = LLMClient().generate(prompt).text
                try:
                    meta = json.loads(text[text.find("{"): text.rfind("}") + 1])
                except ValueError:
                    meta = {"raw": text}
                store.update("media_items", item["id"], {"metadata_json": json.dumps(meta)})
                st.rerun()
