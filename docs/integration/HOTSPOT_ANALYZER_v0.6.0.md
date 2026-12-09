# MCP Auditor Sprint 5: Technical Debt & Coupling Hotspot Scorer (v0.6.0)

Sprint 4 told us what matters. This sprint answers **"What should I change first?"** with:
- a ranked list of refactoring targets;
- a 0–100 Repository Risk Score;
- a recommended review order.

Everything is deterministic. The analysis reads only the stored architecture inventory (`architecture_modules`, `module_relationships`), and it calls no model and uses no RAG. It writes only the three new tables, and each run replaces the repository's previous rows.

## Files

**Created**
- `projects/mcp_auditor/hotspot_models.py`: `CouplingMetric`, `Hotspot`, `RepositoryRisk` and `HotspotAnalysis`, plus the risk-level constants.
- `projects/mcp_auditor/hotspot_analyzer.py`:
  - The eight required functions: `calculate_afferent_coupling()`, `calculate_efferent_coupling()`, `calculate_instability()`, `calculate_hotspot_score()`, `identify_hotspots()`, `rank_refactoring_targets()`, `generate_repository_risk()` and `generate_hotspot_report()`.
  - Helpers: `risk_level_for()`, `most_stable_modules()`, `most_unstable_modules()`, `review_reason()` and `build_analysis()`.
  - The `HotspotAnalyzer` class: analyze, run, save, load and write the report.
- `database/migrations/0005_hotspot_analysis.sql`
- `tests/test_hotspot_analyzer.py` (44 tests)
- `docs/integration/HOTSPOT_ANALYZER_v0.6.0.md` (this report)
- `outputs/reports/hotspot_report.md`: generated output. `outputs/` is gitignored, and the Hotspots tab regenerates the file.

**Modified**
- `projects/mcp_auditor/repository_service.py`:
  - `scan_repository()` runs the hotspot analysis after Architecture Intelligence.
  - `ScanResult` gained `repository_risk_score`, `repository_risk_level` and `top_hotspot`.
  - New methods: `run_hotspot_analysis()`, `get_hotspot_analysis()` and `write_hotspot_report()`.
- `streamlit_pages/mcp_auditor.py`:
  - A new **Hotspots** tab between Architecture Intelligence and MCP Servers.
  - The risk score in the scan success message.
- `database/schema.sql`: the same three tables, so fresh installs get them.
- `config.yaml` and `core_kit/settings.py`: version 0.6.0 and a new `hotspots` section (`HotspotConfig`, `HotspotWeightsConfig`).
- Changes to existing tests:
  - `tests/test_dependency_analyzer.py` and `tests/test_architecture_inventory.py`: the expected tab list includes "Hotspots".
  - `tests/test_architecture_intelligence.py`: a Sprint 4 test pinned the version to 0.5.0. That check moved to `test_hotspot_settings_load_from_config`.

## Database changes
All three tables have exactly the columns in the brief, plus CHECK constraints (scores 0–100, instability 0–1, valid risk levels). Each has a foreign key to `repositories` with ON DELETE CASCADE, and an index on `repository_id`.

| Table | Rows |
|---|---|
| `coupling_metrics` | One per inventory module: relationship rows in and out, and the importance score. |
| `hotspots` | One per analysed module: hotspot score, risk level, Ca, Ce and instability. |
| `repository_risk` | One per repository: overall risk score and top hotspot. The risk level is derived from the score with the configured thresholds. |

**Applying it:**
- The app runs `schema.sql` at startup, so the tables appear on the next launch.
- To record the migration, run `python scripts/backup.py`, then `python scripts/update.py`.
- Existing repositories get hotspots on their next **Rescan**, or from **Run hotspot analysis** in the Hotspots tab.

## The analysis

**Scope:**
- Hotspot scores cover code modules (Python, JavaScript, TypeScript and React) outside the Tests layer.
- Test modules still count as dependents of the code they import.
- Both settings are configurable (`exclude_layers`, `code_only`).

### Coupling and instability (Robert C. Martin, per module)
| Metric | Definition |
|---|---|
| Afferent coupling (Ca) | Distinct repository modules that depend on the module (`imports` or `references` pointing at it). |
| Efferent coupling (Ce) | Distinct repository modules the module depends on. External packages are excluded unless `include_external_efferent: true`. |
| Instability | `I = Ce / (Ca + Ce)`, from 0.0 (stable) to 1.0 (highly unstable). A module with no coupling gets 0.0. |
| Importance | The Sprint 4 importance score: inbound + outbound relationship rows of every type. |

### Hotspot score
```
raw     = Importance × 0.40 + Instability × 30 × Ca/(Ca+1) + Ce × 0.20 + Ca × 0.10
hotspot = 100 × raw / (highest raw score in the repository)
```

**Deviation from the brief (approved before building):**
- **The damping term.** The brief's formula has `Instability × 30` with no `Ca/(Ca+1)`.
  - Taken literally, every module nothing depends on (Streamlit pages, scripts, `app.py`, package `__init__` files) gets about 30 points for instability alone. Those modules top the list, even though changing them affects nobody.
  - On this project the literal top 5 was `agents` (a package `__init__`) and four Streamlit pages.
  - On Flask, three example apps outranked `src.flask.app`.
- **What the damping does.** It is 0 when nothing depends on the module, 0.5 with one dependent and 0.9 with nine. It reproduces the brief's example findings.
- **Getting the literal formula back.** Set `weight_instability_by_dependents: false`. All weights are in `config.yaml`.

**Normalisation (approved):** scores are relative to the repository's top module, which is always 100. This ranks well within one repository, but hotspot scores are not comparable across repositories.

### Risk levels and repository risk
- **Risk levels:**

  | Score | Level |
  |---|---|
  | ≤ 25 | LOW |
  | ≤ 50 | MEDIUM |
  | ≤ 75 | HIGH |
  | above 75 | CRITICAL |

  The thresholds are configurable.
- **Repository Risk Score:** the mean hotspot score of the top 10 refactoring targets. It is high when risk is spread across many modules and lower when one module dominates.

### Outputs
| Output | Definition |
|---|---|
| Top refactoring targets | The top 10 by hotspot score (ties: more dependents first, then name); modules scoring 0 are left out. This is the recommended review order. |
| Top dependency hubs | The Sprint 4 z-score hub rule, applied to the stored coupling metrics. |
| Highest risk modules | Every CRITICAL and HIGH module. |
| Most stable modules | Modules with dependents, lowest instability first. |
| Most unstable modules | Modules with dependencies, highest instability first. |

The report adds a template sentence for each review-order entry:

| Condition | Sentence |
|---|---|
| Depended on and instability ≥ 0.5 | "Unstable yet depended on" |
| 5 or more dependents | "Stable core" |
| No dependents | "changes stay local" |
| Otherwise | "Moderately coupled" |

## Hotspots tab
- **Metrics:** Repository Risk Score, Risk Level, Top Hotspot and Modules Analysed.
- **"Start here" banner:** the top 3 modules.
- **Formula caption:** the hotspot formula, as applied.
- **Four Plotly charts:**
  - Hotspot score, coloured by risk.
  - Risk distribution.
  - Coupling of the refactoring targets (Ca and Ce).
  - An instability histogram.
- **Tables:** refactoring targets, dependency hubs, highest risk, most stable and most unstable modules.
- **Buttons:** Run / Re-run hotspot analysis, which re-scores without rescanning, and Generate hotspot report, with a download.

## Report
`outputs/reports/hotspot_report.md` contains:
- Repository Summary
- Top 10 Refactoring Targets
- Risk Analysis (distribution, highest risk, most stable and unstable)
- Dependency Hubs
- Recommended Review Order

It uses the existing `core_kit.exporters` report template, the same as the architecture inventory report.

## Verification

**Tests**
- 205 tests passed in the cloud workspace: 161 non-UI tests from before plus 44 new.
- 11 Streamlit page tests could not run there, because Streamlit and Plotly are not installed and package installs are blocked:
  - 9 existing page tests.
  - 2 new: `test_hotspots_tab_runs_analysis_on_demand` and `test_hotspots_tab_writes_report`.
- The Hotspots tab was run against a recording stand-in for Streamlit. It produced:
  - The metrics, banner, sections and four charts.
  - The Run, Re-run and report buttons, and the file write.
- The new tests cover:
  - Ca and Ce, including duplicates, self-edges, external packages and unknown modules.
  - Instability (6 cases).
  - The hotspot formula, both damped and literal.
  - Risk-level boundaries (8 cases), normalisation and scope.
  - Rankings and repository risk.
  - Persistence: replace, cascade, rollback and other repositories left untouched.
  - The scan pipeline.
  - The report: content, determinism and edge cases.
  - Migration compatibility: the schema matches the brief, and a v0.5.0 database is upgraded once.
  - Settings, and the dashboard.
- **Expected full-suite result on Windows: 234 passed.**

**Live data** (a copy of `database/app.db` with migrations 0004 and 0005 applied; the real database was not modified)

| | AI Portfolio Command Center | Flask |
|---|---|---|
| Repository Risk Score | **70.6 (HIGH)** (brief's example: 72 HIGH) | **65.3 (HIGH)** (brief's example: 65 HIGH) |
| Modules analysed | 58 code modules | 35 code modules |
| Start here | 1. agents.orchestrator · 2. mcp_auditor.repository_service · 3. streamlit_pages.mcp_auditor | 1. src.flask · 2. src.flask.app · 3. src.flask.sansio.app · 4. src.flask.ctx |
| Risk distribution | 5 CRITICAL, 4 HIGH, 14 MEDIUM, 35 LOW | 2 CRITICAL, 6 HIGH, 16 MEDIUM, 11 LOW |
| Most stable | core_kit.settings (I = 0, 24 dependents) | src.flask.typing, src.flask.signals |

The brief's examples put `core_kit.settings` third (it ranks 8th, at 53.2 HIGH) and `flask.cli` third (it ranks 8th, at 52.3 HIGH). Both are in the top 10.

## Known limitations
- **Relative scores.** Hotspot scores are relative to each repository's top module, which always scores 100 (CRITICAL) even in a clean codebase. The repository risk score is a mean of relative scores, so it measures how widely risk is spread, not an absolute quality level.
- **No change history.** There is no Git churn yet (excluded by the brief). "Hotspot" here means coupling risk; how often a module changes is not considered.
- **No abstractness.** Martin's main-sequence distance needs abstractness (the share of abstract classes), which the inventory does not record.
- **Inherited inventory limitations:**
  - Modules are files.
  - Imports guarded by `TYPE_CHECKING` count as dependencies.
  - Modules loaded with `importlib`, and JS path aliases, are not seen.
- **Fixed report file name.** `hotspot_report.md` is overwritten by whichever repository's report was written last, as with `architecture_inventory.md`.
- **Snapshot only.** `repository_risk` keeps only the latest row per repository, so there is no risk trend over time yet.
- **Missing roadmap documents.** `docs/roadmap/NEXT_10_SPRINTS.md` and `docs/roadmap/MCP_AUDITOR_RELEASE_PLAN.md`, listed in the brief, do not exist in the repository.
