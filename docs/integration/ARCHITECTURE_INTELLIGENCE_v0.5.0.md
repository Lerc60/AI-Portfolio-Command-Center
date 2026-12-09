# MCP Auditor Sprint 4: Architecture Intelligence Engine (v0.5.0)

Sprint 3 told us **what exists**: modules, layers, entry points and relationships. This sprint tells us **what matters**: which modules carry the most weight, which ones many others depend on, which ones nothing touches, and one health score for the repository.

Everything is computed from the stored architecture inventory (`architecture_modules`, `module_relationships`, `entry_points`). The engine does not read repository files, re-scan, or call any model. Results are stored in two new tables, and each run replaces the repository's previous rows.

## What was already there

The Sprint 3 commit already contained a read-only Architecture Intelligence layer and a **Repository Health** tab. They compute top connected and most imported modules, layer violations, cycles and orphans on demand (see `ARCHITECTURE_INTELLIGENCE.md`). This sprint builds on that layer rather than replacing it:

- The new functions live in the existing `architecture_intelligence.py`, beside `analyze_inventory()`.
- The orphan rule was moved into `identify_orphaned_modules()`. The Repository Health tab and the new engine now share one definition, with unchanged behaviour.
- Cycle and layer-violation counts for the health score come from the existing `analyze_inventory()`. No new guardrail logic was added.

## Files

**Created**
- `projects/mcp_auditor/intelligence_models.py`: `ModuleScore`, `ReferencedModule`, `DependencyHub`, `HealthDeduction`, `ArchitectureHealthScore`, `ArchitectureInsight` and `ArchitectureIntelligenceResult`, plus the risk-level, severity and insight-type constants.
- `database/migrations/0004_architecture_intelligence.sql`
- `docs/integration/ARCHITECTURE_INTELLIGENCE_v0.5.0.md` (this report)

**Extended** (these already existed from the Sprint 3 commit)
- `projects/mcp_auditor/architecture_intelligence.py`:
  - Seven functions: `calculate_module_scores()`, `identify_top_modules()`, `identify_most_referenced_modules()`, `identify_orphaned_modules()`, `identify_dependency_hubs()`, `generate_repository_health()` and `generate_insights()`.
  - Helpers: `orphan_candidates()` and `grade_for()`.
  - `ArchitectureIntelligence` gained `analyze()` (read-only), `generate_intelligence()`, `save_intelligence()`, `get_module_scores()` and `get_insights()`.
- `tests/test_architecture_intelligence.py`: 30 new tests (28 engine, persistence and settings tests, plus 2 page tests).

**Modified**
- `projects/mcp_auditor/repository_service.py`:
  - `scan_repository()` now generates intelligence after the inventory.
  - `ScanResult` gained `health_score`, `health_grade` and `insight_count`.
  - New methods: `generate_architecture_intelligence()`, `get_module_scores()` and `get_architecture_insights()`.
- `streamlit_pages/mcp_auditor.py`: a new **Architecture Intelligence** tab, and the health score in the scan success message.
- `database/schema.sql`: the same two tables, so fresh installs get them.
- `config.yaml` and `core_kit/settings.py`:
  - Version 0.5.0.
  - A new `architecture_intelligence` section (`ArchitectureIntelligenceConfig`, `HubRiskConfig` and `HealthWeightsConfig`).
- `tests/test_dependency_analyzer.py` and `tests/test_architecture_inventory.py`: the expected tab list now includes the new tab. This is the only change to existing tests.

## Database changes

Both tables have `repository_id` (foreign key to `repositories`, ON DELETE CASCADE), `created_at`, and an index.

| Table | Columns |
|---|---|
| `module_scores` | module_name, importance_score, inbound_relationships, outbound_relationships |
| `architecture_insights` | insight_type, title, description, score, **severity** |

`severity` (`INFO` / `LOW` / `MEDIUM` / `HIGH`, CHECK-constrained) is the one column not in the sprint brief. The brief asks for a hub's risk level to be stored, and a column keeps it queryable (`WHERE severity = 'HIGH'`) instead of buried in a title.

**Applying it:**
- The app runs `schema.sql` at startup, so the tables appear on the next launch.
- To record the migration the usual way, back up first, then run:

  ```
  python scripts/backup.py
  python scripts/update.py
  ```

- Existing repositories get intelligence on their next **Rescan**, or from **Generate intelligence** in the new tab, which does not rescan.

## The analysis

### Module importance score
```
importance_score = inbound_relationships + outbound_relationships
```
- **What counts:** every stored relationship row (`imports`, `depends_on`, `references`). A module that imports `streamlit` gets +1 outbound.
- **What gets a score:** only repository modules. External packages get no score.
- **Sort order:** score, then inbound count (both descending), then name.

### Top modules
The 10 highest importance scores; modules scoring 0 are left out.

### Most referenced modules
The 10 targets with the most incoming relationship rows. These include external packages, so `pytest` and `werkzeug` appear, as they did in the Sprint 3 query. Each entry is flagged internal or external.

### Dependency hubs
"Unusually high" is measured against the repository itself rather than a fixed number:
```
z = (inbound - mean(inbound of all modules)) / population_stdev(inbound)
hub   if inbound >= 3 and z >= 1
LOW   1 <= z < 2
MEDIUM 2 <= z < 3
HIGH  z >= 3
```
A repository where every module has the same inbound count has no hubs. All four thresholds are in `config.yaml`.

### Orphaned modules
Orphans use the existing Repository Health definition:
- A module is an orphan when it has 0 inbound and 0 outbound relationships with other repository modules (imports, or incoming references).
- Only code modules count. Tests, entry points and package `__init__.py` files are excluded.

Taken literally, "0 relationships of any kind" flags 46 of this project's 107 modules and 43 of Flask's 123, almost all Markdown, SQL, HTML and `__init__.py` files. That is noise rather than insight. A `depends_on` row to an external package does not connect a module to the rest of the repository.

### Architecture Health Score
The score starts at 100 and subtracts capped deductions. All weights are in `config.yaml`.

| Factor | Points | Cap |
|---|---|---|
| Dependency hubs | HIGH 5, MEDIUM 3, LOW 1 | 20 |
| Orphaned modules | 1 per percent of code modules (excluding tests, entry points and `__init__.py`) | 20 |
| Circular dependencies (existing analysis) | 10 per cycle | 25 |
| Layer violations (existing analysis) | 3 per violation | 20 |

- **Grades:** A ≥ 90, B ≥ 80, C ≥ 70, D ≥ 60, otherwise F.
- **Explainability:** every factor is listed with its points, even when they are zero, so the score can always be explained.

### Insights
`generate_insights()` turns the findings into template-worded rows, stored in this order:

| Order | Type | Severity |
|---|---|---|
| 1 | `repository_health` | INFO for A/B, LOW for C, MEDIUM for D, HIGH for F |
| 2 | `dependency_hub` | the hub's risk level |
| 3 | `top_module` | INFO |
| 4 | `most_referenced` | INFO |
| 5 | `orphaned_module` | LOW |

## Architecture Intelligence tab
- **Metrics:** Health Score, Dependency Hubs, High Risk Hubs and Orphaned Modules.
- **Health banner:** a success or warning banner with the deductions.
- **Dependency hubs table:** risk, inbound count and detail for each hub.
- **Top modules:** a Plotly chart of inbound and outbound counts, plus a table.
- **More tables:** most referenced modules, orphaned modules, and all insights with a severity filter.
- **Generate / Regenerate intelligence button:** re-scores the stored inventory without rescanning.

## Verification

**Tests**
- 146 tests passed in the cloud workspace: 118 existing plus 28 new.
- 7 Streamlit page tests could not run there, because Streamlit and Plotly are not installed and package installs are blocked:
  - 5 existing page tests.
  - 2 new page tests: `test_intelligence_tab_generates_on_demand` and `test_intelligence_tab_severity_filter`.
- **Run the full suite on Windows before committing:**

  ```
  .venv\Scripts\python -m pytest -q
  ```

  The expected result is **148 passed**: 118 existing plus 30 new.

**Live data** (a copy of `database/app.db` with migration 0004 applied; the real database was not modified)

| | AI Portfolio Command Center | Flask |
|---|---|---|
| Health score | **81 / 100 (B)** | **62.6 / 100 (D)** |
| Deductions | hubs −19 | hubs −14, orphans −7.4, 1 cycle −10, 2 layer violations −6 |
| Top 3 modules | core_kit.settings (25), core_kit.sqlite_store (24), core_kit.llm_client (15) | src.flask (55), src.flask.globals (22), src.flask.app (22) |
| Hubs | HIGH: core_kit.settings, core_kit.sqlite_store, core_kit.llm_client · MEDIUM: core_kit.logger · LOW: agents.base | HIGH: src.flask, src.flask.globals · LOW: helpers, wrappers, testing, sansio.app |
| Most referenced (top 3) | core_kit.settings 22, core_kit.sqlite_store 22, streamlit 13 (ext) | src.flask 45, werkzeug 26 (ext), pytest 23 (ext) |
| Orphans | none | docs/conf.py, examples/celery/make_celery.py |
| Rows stored | 107 scores, 26 insights | 123 scores, 29 insights |

## Bug fix: scanning by repository name (v0.5.0)

**Symptom:**
- Entering `AI-Portfolio-Command-Center` failed; the full path worked.
- `logs/errors.log` shows the bare name was resolved against the app's working folder, giving `...\AI-Portfolio-Command-Center\AI-Portfolio-Command-Center` (`FileNotFoundError`).
- No database error was logged for those attempts.

**Fix:**
- `repository_scanner.resolve_repository_path()` normalises the input before scanning:
  - It strips whitespace and quotes.
  - Absolute and relative paths resolve exactly as before.
  - A bare name is looked up in this order, and the match must be unique:
    1. The working folder.
    2. Already scanned repositories, by folder name, case-insensitive.
    3. Their parent folders.
    4. `repository_scanner.search_roots` in `config.yaml`.
    5. The folder holding the app (`...\Projects`).
- `RepositoryService.scan_repository()` calls the resolver first, so a name and the full path update the same `repositories` row.

**Clean errors:**

| Case | Message |
|---|---|
| Missing folder | "No folder named 'x' was found in: …" |
| Malformed path (e.g. a path pasted twice, `WinError 123`) | "… is not a valid folder path." |
| Name matching two different folders | "… matches several folders: …" |

The page shows these messages as they are.

**Also fixed:**
- A scan result kept in the browser session from before the upgrade crashed the Repository Scanner tab with `AttributeError: 'ScanResult' object has no attribute 'health_score'` (logged at 17:52).
- The tab now tolerates older results.

**Tests:**
- 19 new tests in `tests/test_repository_scanner.py`:
  - Repository name.
  - Name of a scanned repository.
  - Absolute path, with and without quotes.
  - Relative path.
  - Missing repository, as a name and as a path.
  - Invalid path (5 cases, plus a path the OS rejects).
  - A file instead of a folder.
  - An ambiguous name.
  - Service scans by name.
  - 2 page tests.
- The expected full-suite result on Windows is now **167 passed**.

## Known limitations
- **Shared utilities are expected hubs.** `core_kit.settings` being imported by 22 modules is by design, yet it costs points. There is no allow-list for intentional hubs yet.
- **Relationship rows are deduplicated.** A module that both imports and references another counts twice, and repeated imports of the same target count once. Scores inherit every Sprint 3 limitation: no `importlib`, no JS path aliases, and `TYPE_CHECKING` imports are counted.
- **One snapshot per repository.** Rows are replaced on each run and `created_at` marks only the latest run. There is no history or trend yet.
- **The tab parses two values from stored text.** The health grade and the hub and orphan names shown in the tab come from the template-worded `title` text. Adding grade and subject columns would remove that coupling.
- **Severity is not in the brief.** The `severity` column is an addition to the brief's table definition (see Database changes).
- **The score formula is a judgment call.** The brief's health-score section was cut off at "Simple deterministic". The weights above are a first proposal and can be changed in `config.yaml` without a code change.
