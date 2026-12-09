# Working on the MCP Auditor

_Conventions for engineers and AI coding agents working in this repository. These are documentation only: nothing here is automated or enforced by tooling._

## Ground rules
1. **Deterministic only.** MCP Auditor analysis makes no LLM calls and uses no RAG or embeddings. Facts are computed. If prose is needed, use template sentences.
2. **Build on, never rebuild.**
   - Each sprint reads what the previous layer stored.
   - Do not re-scan, re-parse or redesign the scanner, dependency analyzer, inventory, intelligence or hotspot layers unless the brief says so.
3. **The target repository is read-only.** Outputs go to SQLite and `outputs/`.
4. **Stay inside the brief.**
   - Do only what the sprint brief lists.
   - Honour its "DO NOT BUILD" and stop-condition sections.
   - Do not start the next sprint.
5. **Ask about contradictions; don't resolve them silently.** If a brief's formula or rule contradicts its own examples, or produces nonsense on real data, show the evidence and ask the user before changing it (Sprint 5 precedent). For small gaps, pick a sensible default, make it configurable, and record it in the integration report.
6. **Never touch the live database from analysis work.** Validate on a copy of `database/app.db`.

## Where things go
| Kind | Location / pattern |
|---|---|
| Records | `projects/mcp_auditor/<feature>_models.py`: pydantic models, one per table row, plus computed aggregates |
| Analysis | `projects/mcp_auditor/<feature>.py`: **pure functions** over inventory rows (no I/O), plus one class that reads, saves and queries |
| Persistence | Each run **replaces** a repository's rows in **one transaction**; refuse records of another `repository_id` with `ValueError` |
| Service | `RepositoryService` gets thin delegating methods; `scan_repository()` calls the new stage after the previous one |
| Schema | `database/migrations/000N_<name>.sql` **and** the same block appended to `database/schema.sql`, with a "keep both in sync" comment. Use `CREATE … IF NOT EXISTS`, `repository_id … REFERENCES repositories(id) ON DELETE CASCADE`, `created_at DEFAULT (datetime('now'))`, an index on `repository_id`, and CHECK constraints for ranges |
| Thresholds and weights | A pydantic config class in `core_kit/settings.py` plus a commented section in `config.yaml`. No magic numbers in analysis code |
| Dashboard | One tab per capability in `streamlit_pages/mcp_auditor.py`. Read only stored rows. Guard on a missing repository, then on a missing inventory (count modules), then on a missing analysis (offer a run button). Catch `sqlite3.Error` and show a friendly message |
| Reports | `outputs/reports/<name>.md`, rendered with `core_kit.exporters.REPORT_TEMPLATE`; deterministic apart from the timestamp |
| Docs | `docs/integration/<FEATURE>_v<version>.md`: files, database changes, formulas, deviations from the brief, verification, known limitations |

## Tests
- Run the suite: `.venv\Scripts\python -m pytest -q` on Windows.
- **One test file per sprint:** `tests/test_<feature>.py`. Reuse the hand-built inventory from `tests/test_architecture_intelligence.py` (`MODULES`, `_inventory()`, `RID`) and hand-check expected numbers.
- **Cover:**
  - every formula, at its boundaries;
  - persistence: replace, other repositories untouched, cascade, rollback, wrong `repository_id`;
  - the scan pipeline;
  - migration ↔ `schema.sql` parity, plus applying the migration to a previous-version database;
  - settings loading;
  - the report;
  - the dashboard via `streamlit.testing.v1.AppTest`.
- **When adding a tab:**
  - update the two tab-list assertions in `tests/test_dependency_analyzer.py` and `tests/test_architecture_inventory.py`;
  - re-check `plotly_chart` counts in other page tests, because `AppTest` renders every tab.
- **Fixtures without `technology_layers`:** the shared fixture writes none, so don't rely on `get_architecture_summary()` counts in pages.
- **Version pins:** keep the version assertion only in the newest sprint's tests.

## Environment notes
- The user's machine runs Windows with Python 3.12, and the `.venv` has Streamlit 1.68.
- The repository lives in OneDrive.
- A cloud or agent workspace may lack Streamlit and Plotly and be unable to install packages. If so, run the non-UI tests there, check page logic with a stand-in, and state that the `AppTest` run is pending on Windows.
- After any change to session-stored models, the user must restart Streamlit fully, not just refresh the browser.

## Definition of done (per sprint)
- [ ] Every item in the brief's CREATE / MODIFY / IMPLEMENT lists exists.
- [ ] The migration and the `schema.sql` block match, and both are tested.
- [ ] Config values are in `config.yaml` and `settings.py`, and the version is bumped in both.
- [ ] All tests pass on Windows, and none were deleted or weakened to pass.
- [ ] The stage has been validated on a database copy for this project and for Flask, and compared with the brief's examples.
- [ ] The integration report is written, including deviations and limitations.
- [ ] `docs/project/STATE.md`, `CURRENT_SPRINT.md` and `HANDOFF.md` are updated.
- [ ] The user has committed the work. Agents do not commit unless asked.

## Agent Profiles

_Read by the AI Orchestrator (`src/orchestrator/registry.py`) to recommend an agent for each request._

**How routing works:**
- The parser reads exactly two routing fields per agent: **Primary Role** and **Secondary Role**. Each holds **one** task type from this list: Implementation, Architecture, Research, Documentation, Validation, Roadmap, Bug Fix, Refactoring, Unknown. Never list several task types in one field: that raises `RegistryError`, and the Orchestrator page stops with an error.
- A request goes to the first agent whose **Primary Role** matches its task type, then to the first whose **Secondary Role** matches. Otherwise it goes to `orchestrator.default_agent` in `config.yaml` (Claude). That is how Claude also receives **Bug Fix** and **Refactoring**: no other agent lists them, so they fall back to Claude, at reduced confidence (×0.75).
- **Routing Roles** and **Keywords** are documentation only in v0.1. The parser ignores them, and the classifier uses its own per-task-type keyword rules (`KEYWORDS` in `src/orchestrator/classifier.py`).
- Keep the field names; edit the values. Strengths are separated by `;`, context sources by `,`.
- **Local Models are deactivated in v0.1:** no profile is listed, so the Orchestrator never recommends them.

### Claude
- **Primary Role:** Implementation
- **Secondary Role:** Architecture
- **Routing Roles:** Implementation; Architecture; Refactoring; Bug Fix
- **Keywords:** `implement`, `build`, `create module`, `architect`, `refactor`, `bug fix`, `fix bug`, `repair`, `patch`, `decouple`, `scaffold`, `unit tests`, `test suite`
- **Strengths:** multi-file implementation; architecture design; refactoring; root-cause bug fixing with regression tests
- **Invocation Mode:** Manual: paste the prompt into Claude (app or Claude Code)
- **Context Sources:** docs/project/STATE.md, docs/project/HANDOFF.md, docs/project/CURRENT_SPRINT.md, docs/project/AGENTS.md, repository files

### Gemini
- **Primary Role:** Research
- **Secondary Role:** Roadmap
- **Routing Roles:** Research; Product Planning; Roadmaps (R&D)
- **Keywords:** `research`, `compare`, `evaluate`, `benchmark`, `analyze`, `roadmap`, `product plan`, `milestone`, `strategy`, `trade-off`, `routing rules`, `handoff contract`, `post-mortem`
- **Strengths:** research and comparison; product planning; roadmaps and trade-off analysis
- **Invocation Mode:** Manual: paste the prompt into Gemini
- **Context Sources:** docs/project/STATE.md, docs/project/HANDOFF.md, docs/project/CURRENT_SPRINT.md, docs/research/

### ChatGPT
- **Primary Role:** Documentation
- **Secondary Role:** none
- **Routing Roles:** Documentation; Portfolio Assets; Release Notes
- **Keywords:** `document`, `documentation`, `readme`, `release notes`, `changelog`, `case study`, `portfolio`, `summary`, `guide`, `write copy`, `template`, `narrative`
- **Strengths:** documentation; portfolio assets and case studies; release notes and changelogs
- **Invocation Mode:** Manual: paste the prompt into ChatGPT
- **Context Sources:** docs/project/STATE.md, docs/project/HANDOFF.md, docs/project/CURRENT_SPRINT.md, docs/

### Copilot
- **Primary Role:** Validation
- **Secondary Role:** Architecture
- **Routing Roles:** Validation; Integration; Architecture Review; Workflow Planning
- **Keywords:** `validate`, `verify`, `run tests`, `pytest`, `regression check`, `integrate`, `wire into`, `update imports`, `streamlit navigation`, `architecture review`, `workflow planning`, `plan sprint`, `resolve conflict`
- **Strengths:** validation and test runs; integration and wiring in the editor; architecture review; workflow planning
- **Invocation Mode:** Manual: paste the prompt into Copilot Chat in VS Code
- **Context Sources:** open editor files, docs/project/AGENTS.md, docs/project/CURRENT_SPRINT.md
