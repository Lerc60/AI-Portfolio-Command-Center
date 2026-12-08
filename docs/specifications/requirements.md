# Functional specification

## Must have
- Streamlit dashboard launching every tool from one place
- SQLite persistence for runs, reports, documents, MCP servers and media
- Ollama integration with configurable model and offline fallback
- Multi-agent research pipeline with exportable reports
- MCP server registry and health audit
- Logging to `logs/` (application, agents, errors)

## Should have
- Embedding-based retrieval in the RAG hub
- PDF export
- Power Automate / Copilot Studio integration via webhooks

## Non-functional
- Runs fully offline on a single Windows machine
- Starts with `streamlit run app.py` and no manual DB setup
