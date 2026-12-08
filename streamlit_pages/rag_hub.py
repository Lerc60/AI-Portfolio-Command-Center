"""RAG Knowledge Hub page: add documents, search them and ask grounded questions."""
from __future__ import annotations

import re

import streamlit as st

from core_kit.llm_client import LLMClient
from core_kit.settings import Settings
from core_kit.sqlite_store import SQLiteStore


def search_documents(store: SQLiteStore, query: str, limit: int = 5) -> list[dict]:
    """Rank documents by keyword hits (starter retrieval; replace with embeddings)."""
    terms = [t.lower() for t in re.findall(r"\w+", query) if len(t) > 2]
    if not terms:
        return []
    scored = []
    for doc in store.query("SELECT id, title, content, source FROM documents"):
        text = f"{doc['title']} {doc['content']}".lower()
        score = sum(text.count(term) for term in terms)
        if score:
            scored.append({**doc, "score": score})
    return sorted(scored, key=lambda d: d["score"], reverse=True)[:limit]


def render(store: SQLiteStore, settings: Settings) -> None:
    """Render the RAG hub."""
    st.title("📚 RAG Knowledge Hub")
    st.write("Store notes and documents locally, retrieve relevant passages and ask questions.")

    with st.expander("Add documents"):
        uploads = st.file_uploader("Text or Markdown files", type=["txt", "md"], accept_multiple_files=True)
        if uploads and st.button("Import files"):
            for upload in uploads:
                content = upload.getvalue().decode("utf-8", errors="replace")
                store.insert("documents", {"title": upload.name, "content": content, "source": "upload"})
            store.log_audit("rag.import", f"{len(uploads)} files")
            st.success(f"Imported {len(uploads)} file(s).")
        with st.form("note_form", clear_on_submit=True):
            title = st.text_input("Note title")
            content = st.text_area("Content", height=150)
            if st.form_submit_button("Save note") and title and content:
                store.insert("documents", {"title": title, "content": content, "source": "note"})
                st.success("Saved.")

    st.caption(f"{store.count('documents')} document(s) in the hub.")
    question = st.text_input("Search or ask a question")
    if not question:
        return

    hits = search_documents(store, question)
    if not hits:
        st.warning("No matching documents.")
        return
    for hit in hits:
        with st.expander(f"{hit['title']} · score {hit['score']}"):
            st.markdown(hit["content"][:2000])

    if st.button("Answer with LLM", type="primary"):
        context = "\n\n---\n\n".join(f"# {h['title']}\n{h['content'][:3000]}" for h in hits)
        prompt = (
            "Answer the question using only the context. Cite document titles.\n\n"
            f"Context:\n{context}\n\nQuestion: {question}"
        )
        with st.spinner("Thinking…"):
            st.markdown(LLMClient().generate(prompt).text)
