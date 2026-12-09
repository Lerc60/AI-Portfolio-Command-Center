# Handoff: MCP Auditor

_For whoever picks up the work next, human or AI. Last updated 2026-12-08 after Sprint 6._

## Where things stand
- **Committed through Sprint 4** (`f3ebe6c`, v0.5.0).
- **Uncommitted, stacked in one working tree:**
  - Sprint 5 (v0.6.0, Hotspot Analyzer): 234 tests passed on Windows (reported by the user).
  - Sprint 5.5 (`docs/project/`).
  - Sprint 6 (v0.7.0, Report Exporter).
- **Sprint 6 files:**
  - New: `projects/mcp_auditor/report_exporter.py`, `tests/test_report_exporter.py`, `docs/integration/REPORT_EXPORTER_v0.7.0.md`.
  - Modified: `repository_service.py`, `streamlit_pages/mcp_auditor.py`, `config.yaml`, `core_kit/settings.py`, and 3 test files (tab lists, version pin).
- **Waiting on:** a Windows test run (expect 255), recording migrations 0004 and 0005, a Flask rescan, and commits. The steps are in `CURRENT_SPRINT.md`.

## Read first
1. `docs/project/STATE.md`: what exists.
2. `docs/project/CURRENT_SPRINT.md`: what is open.
3. `docs/project/AGENTS.md`: how to work in this repo.
4. The integration report of the layer you are touching (`docs/integration/`).
5. `docs/specifications/SPEC_MCP_AUDITOR.md`: the original product spec. Note that it describes later LLM phases that the deterministic sprints deliberately do not build.

## Decisions on record
| Sprint | Decision | Why |
|---|---|---|
| 4 | Sprint 4 extended the existing `architecture_intelligence.py` instead of recreating it | A read-only intelligence layer already shipped inside the Sprint 3 commit |
| 4 | Orphans exclude tests, entry points, `__init__.py` and non-code files | The literal "0 in / 0 out" rule flagged 46 of 107 modules, almost all docs and SQL |
| 4 | `architecture_insights.severity` column added | Keeps hub risk queryable; it was not in the brief's column list |
| 4 | Health-score weights chosen by the engineer | The brief was cut off at "Simple deterministic"; the weights live in `config.yaml` |
| 4 fix | Bare repository names resolve via working folder → scanned repositories → their parents → `search_roots` → the app's parent folder | User request; an ambiguous name asks for the full path |
| 5 | Instability term damped by `Ca/(Ca+1)` | **Approved by the user.** The literal formula put leaf modules first |
| 5 | Relative normalisation; risk = mean of top-10 scores | **Approved by the user.** Reproduces the brief's example scores (72 → 70.6, 65 → 65.3) |
| 5 | Ca/Ce count repository modules only (`imports` and `references`) | External packages are optional (`include_external_efferent`) |
| 6 | Brief was 4 lines; assumed a layer diagram plus a hotspot module graph, an Exports tab and stacking on Sprint 5 | **The user confirmed the brief was complete**; assumptions stated before building |
| 6 | No full module graph | Unreadable at 113–123 modules |
| 6 | Exports go to `outputs/exports/<id>-<slug>/`, read-only, with no database table | Unique per repository; no schema change needed |

## Gotchas learned the hard way
- **The cloud workspace can't run the page tests.**
  - It has no Streamlit or Plotly, package installs are blocked, and Streamlit's `pyarrow` dependency is compiled.
  - Page tests (`AppTest`) only run on the user's Windows `.venv`, which runs Streamlit 1.68.
  - Verify page logic with a recording stand-in, and say clearly that the real run is pending.
- **`AppTest` renders every tab.** Tabs are not lazy unless `on_change` is set. A new tab's charts change `len(at.get("plotly_chart"))` in other page tests: count them per fixture.
- **The hand-built `stored` fixture writes no `technology_layers` rows.** `get_architecture_summary().module_count` and `get_layer_breakdown()` are therefore empty for it. Count `get_architecture_modules()` instead. This bug hit Sprint 4 (a round trip with the user) and Sprint 6 (caught by tests before delivery).
- **Session-state objects outlive code changes.** A `ScanResult` stored in `st.session_state` before an upgrade lacks newer fields. Read new fields with `getattr(result, "field", None)`.
- **Bare names resolve against the working folder.** The app runs from the project root, so a bare name used to resolve inside it. Bare names now go through `resolve_repository_path()`.
- **Migrations and `schema.sql` must stay identical.** The startup `schema.sql` run creates new tables without recording the migration. Each sprint has a test comparing the two DDL blocks column by column.
- **Version pins in tests break on the next bump.** Keep the version assertion in the newest sprint's test file only.
- **The live database is gitignored and in OneDrive.** Work on a copy for validation, and never write to `database/app.db` from analysis scripts.

## Validation recipe (any sprint)
1. Copy `database/app.db`.
2. On the copy, run `SQLiteStore.initialize()` and then `scripts.update.apply_migrations()`.
3. Run the new stage for repositories 1 (this project) and 3 (Flask). Repository 2 (`Projects`) is the parent folder of both, scanned as a repository; skip it.
4. Compare the results with the brief's example findings, and report any differences honestly.

## Open questions for the user
- **Sprint 7 scope.** Undefined, and the roadmap docs are missing.
- **Commit split.** Should Sprints 5, 5.5 and 6 be committed separately? They share files (`repository_service.py`, the page, `settings.py`, `config.yaml`), so separate commits need `git add -p`.
- **Misnamed research docs.** Should `docs/research/*` be renamed to the names the briefs use (`COMPETITOR_ANALYSIS.md`, `FEATURE_GAP_ANALYSIS.md`)?
- **Stray repository row.** Should repository 2 (`Projects`, the parent folder) be deleted from the live database?
- **Intended hubs.** Should shared utilities (`core_kit.settings`, `core_kit.sqlite_store`) be allow-listed, so that they stop costing health-score points?
