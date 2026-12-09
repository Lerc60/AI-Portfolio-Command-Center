# MCP Auditor Sprint 6: Report Exporter, Markdown / JSON / Mermaid (v0.7.0)

Sprints 1–5 store everything the MCP Auditor knows about a repository. This sprint gets it out:
- **One Markdown audit report**, for people.
- **One JSON document**, for tools.
- **Two Mermaid diagrams**, for architecture docs.

The exporter only reads. It uses what earlier stages stored; the on-demand Repository Health findings are recomputed from the stored inventory, exactly as the dashboard does. It does not re-scan, re-analyse, write to the database or call a model.

## Brief and assumptions
The Sprint 6 brief was: *Markdown Export, JSON Export, Mermaid Export, `report_exporter.py`*. Where it was silent, these assumptions were used (stated to the user before building):

| Topic | Assumption |
|---|---|
| Mermaid diagrams | A **layer diagram** and a **hotspot module graph**. A full module graph was not built, because it is unreadable at 113–123 modules. |
| Access | A new **Exports** tab, files in `outputs/exports/`, and `RepositoryService` methods. No CLI. |
| Sprint 5 | Built on top of the still-uncommitted Sprint 5. |
| Database | No database changes and no migration (exports are files). |
| Models | `ExportResult` lives in `report_exporter.py` (the brief names one file) rather than a separate `*_models.py`. |

## Files

**Created**
- `projects/mcp_auditor/report_exporter.py`:
  - The `ReportExporter` class: `collect`, `export_directory` and `export`.
  - Pure renderers: `layer_diagram()`, `hotspot_diagram()`, `render_markdown()` and `render_json()`.
  - The `ExportResult` model.
- `tests/test_report_exporter.py` (21 tests)
- `docs/integration/REPORT_EXPORTER_v0.7.0.md` (this report)

**Modified**
- `projects/mcp_auditor/repository_service.py`: new methods `export_repository()`, `export_markdown()`, `export_json()` and `export_mermaid()`.
- `streamlit_pages/mcp_auditor.py`: a new **Exports** tab between Hotspots and MCP Servers.
- `config.yaml` and `core_kit/settings.py`: version 0.7.0 and a new `exports` section (`ExportsConfig`).
- Changes to existing tests:
  - `tests/test_dependency_analyzer.py` and `tests/test_architecture_inventory.py`: the expected tab list includes "Exports".
  - `tests/test_hotspot_analyzer.py`: its version pin moved to `test_export_settings_load_from_config`.
- `docs/project/STATE.md`, `CURRENT_SPRINT.md` and `HANDOFF.md`: updated for Sprint 6.

**Unchanged:** the database schema and the analysis stages.

## Output
Each export goes to `outputs/exports/<id>-<repository-slug>/`. The repository id keeps two repositories with the same name apart, which fixes the overwrite problem of the single-file reports. Each export overwrites that repository's previous files.

| File | Content |
|---|---|
| `audit.md` | Six sections (Summary, Dependencies, Architecture, Repository Health, Architecture Intelligence, Hotspots), with both diagrams embedded as Mermaid blocks |
| `audit.json` | `schema_version` (1), `generator`, `generated_at`, `repository`, `files`, `dependencies`, `architecture`, `repository_health`, `architecture_intelligence`, `hotspots`, `diagrams` |
| `layers.mmd` | `flowchart LR` of layers |
| `hotspots.mmd` | `flowchart LR` of the hotspot module graph |

**More about the Markdown summary:** it covers file, module and dependency counts, the Architecture Health Score and the Repository Risk Score.

**More about the JSON:**
- `architecture` holds the summary, layers, entry points, every module and every relationship.
- `hotspots` holds the full Sprint 5 analysis.
- `repository_id` is dropped from nested records.

**Stages that have not run** are exported as `null` (JSON) or "Not generated" (Markdown and Mermaid), and the Exports tab warns before exporting.

**Determinism:** two exports of the same data are identical apart from `generated_at`. This is tested.

### Mermaid diagrams

**Layer diagram (`layers.mmd`)**
- **Nodes:** layers, in classification order, labelled with the module count and the dependencies inside the layer.
- **Edges:** labelled with the number of module pairs that depend across the two layers. A dependency is an internal `imports` or `references` relationship, and each pair counts once.
- **External packages:** never drawn.

**Hotspot module graph (`hotspots.mmd`)**
- **Nodes:**
  - The top 10 refactoring targets (`exports.hotspot_graph_limit`) and every repository module they directly depend on.
  - Each node shows its rank, hotspot score and risk level, and is coloured by risk level.
  - Dependencies without a hotspot score (tests, non-code files) are grey.
- **Edges:** only the targets' outgoing dependencies.
- **Labels:** double quotes are escaped as `#quot;`, and labels contain no other `#…;` sequences.

Live sizes:

| | AI Portfolio Command Center | Flask |
|---|---|---|
| `layers.mmd` | 8 layers, 17 edges | 7 layers |
| `hotspots.mmd` | 44 edges | 69 edges |

## Exports tab
1. Select the formats (all three by default).
2. Click **Export**.
3. A download button appears for each written file, and each Mermaid file has a preview (an expander with the code).

The result is kept in the session, so the download buttons survive reruns. A warning lists any analysis that has not been generated yet.

## Verification

**Tests**
- 224 tests passed in the cloud workspace: 205 from before plus 19 new non-UI tests.
- 13 Streamlit page tests could not run there:
  - 11 existing page tests.
  - 2 new: `test_exports_tab_exports_all_formats` and `test_exports_tab_selected_format_and_missing_analyses`.
- The Exports tab was run against a recording stand-in for Streamlit. It produced the missing-analysis warning, the format selection, the success message, the downloads with unique keys, the Mermaid previews and downloads that persist across reruns.
- **Expected full-suite result on Windows: 255 passed** (234 + 21).

**Live data** (a copy of `database/app.db`; the real database was not modified)
- Both repositories were exported in every format.

  | | AI Portfolio Command Center | Flask |
  |---|---|---|
  | `audit.json` | 157 KB | 174 KB |
  | `audit.md` | 10 KB | 13 KB |

- Both JSON files parse, with 113 modules / 193 relationships and 123 modules / 280 relationships.
- The Flask audit shows the expected findings: health score 62.6 (D), risk score 65.3 (HIGH) and its 2 layer violations.

**Bug caught during the sprint:** the first version took module and layer counts from `technology_layers`, which the shared test fixture leaves empty. It now counts the stored modules, the same lesson as in Sprint 4 (see `docs/project/HANDOFF.md`).

## Known limitations
- **Mermaid output has not been rendered here.** It was checked against the flowchart grammar by hand, because no Mermaid renderer is available in the build environment. Open `audit.md` in VS Code (with a Mermaid extension) or on GitHub to view the diagrams.
- **One snapshot per repository.** Each export overwrites the repository's previous files; there are no dated history folders.
- **No index of exports.** Exports are not recorded in the database (the spec's `generated_reports` table does not exist yet).
- **Large JSON.** The JSON includes every relationship, about 150–175 KB for these repositories. There is no option to leave out modules or relationships.
- **Unsized hotspot graph.** The graph grows with the targets' fan-out (69 edges for Flask). It is readable, but dense.
