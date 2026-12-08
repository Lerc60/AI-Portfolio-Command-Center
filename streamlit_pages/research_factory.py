"""Research Factory page: run the multi-agent research pipeline."""
from __future__ import annotations

import streamlit as st

from agents.orchestrator import Orchestrator
from core_kit.llm_client import START_HINTS, LLMClient
from core_kit.settings import Settings
from core_kit.sqlite_store import SQLiteStore
from modules.citation_engine.citations import bibliography
from modules.reporting.report_builder import export_run


def render(store: SQLiteStore, settings: Settings) -> None:
    """Render the Research Factory."""
    st.title("🔬 Research Factory")
    client = LLMClient()
    st.write(f"Research → Analysis → Writing → Review → QA, powered by **{client.label}**.")

    models = client.chat_models() if client.is_available() else []
    if not models:
        st.warning(
            f"{client.label} is offline or has no models: the pipeline will run with placeholder "
            f"output. {START_HINTS[client.provider]}"
        )

    with st.form("research_form"):
        topic = st.text_input("Research topic", placeholder="e.g. State of local LLMs for RAG in 2026")
        if models:
            default = client.model if client.model in models else models[0]
            model = st.selectbox(f"Model ({client.label})", models, index=models.index(default))
        else:
            model = st.text_input("Model", value=settings.llm.default_model)
        submitted = st.form_submit_button("Run pipeline", type="primary")

    if submitted:
        if not topic.strip():
            st.error("Enter a topic first.")
        else:
            orchestrator = Orchestrator(llm=LLMClient(model=model or None), store=store)
            total = len(orchestrator.pipeline)
            progress = st.progress(0.0, text="Starting pipeline…")

            def on_step(index, result):
                progress.progress((index + 1) / total, text=f"{result.agent} finished")

            with st.spinner("Agents at work…"):
                st.session_state["last_run"] = orchestrator.run(topic.strip(), on_step=on_step)

    run = st.session_state.get("last_run")
    if not run:
        st.caption("Results will appear here.")
        return

    model_used = run.results[0].model if run.results else ""
    st.success(f"Run #{run.id} {run.status}: {run.topic} ({model_used})")
    tab_report, tab_steps, tab_sources = st.tabs(["Final report", "Agent steps", "Sources"])
    with tab_report:
        st.markdown(run.final_output)
    with tab_steps:
        for result in run.results:
            label = f"{result.agent} · {result.duration_ms} ms" + (" · offline" if result.offline else "")
            with st.expander(label):
                st.markdown(result.output)
    with tab_sources:
        st.markdown(bibliography("\n".join(r.output for r in run.results)))

    if st.button("Export report to Markdown"):
        path = export_run(run)
        store.log_audit("report.export", str(path))
        st.success(f"Saved to {path}")
