# Architecture overview

```
┌──────────────────────────── Streamlit (app.py) ────────────────────────────┐
│ streamlit_pages/*  ── render(store, settings)                              │
└───────────────┬───────────────────────────┬────────────────────────────────┘
                │                           │
        agents/ (orchestrator)        modules/ (analytics, reporting,
                │                       citation_engine, workflow_engine)
                ▼                           │
        core_kit/  ── settings · logger · sqlite_store · llm_client · exporters · models
                │                           │
   Ollama :11434 | LM Studio :1234     SQLite (database/app.db)
   ComfyUI :8188 (images)
```

## Layers

| Layer | Folder | Responsibility |
|---|---|---|
| UI | `app.py`, `streamlit_pages/` | Navigation and pages; no business logic |
| Plugins | `projects/` | Self-describing tools discovered at runtime |
| Agents | `agents/` | LLM roles and the pipeline orchestrator |
| Modules | `modules/` | Reusable feature logic |
| Core | `core_kit/` | Config, logging, persistence, LLM access, exports |
| Data | `database/`, `outputs/`, `logs/` | Local state |

## Principles

- **Local-first:** all data in SQLite and local files; text models via Ollama or LM Studio,
  images via ComfyUI (see [local_ai_providers.md](local_ai_providers.md)).
- **Graceful offline mode:** the LLM client returns placeholders if Ollama is down.
- **Extensible:** add a folder under `projects/` with a `PLUGIN` dict to appear in the launcher.
