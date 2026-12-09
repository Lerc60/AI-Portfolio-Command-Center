# Current Sprint: Sprint 6, Report Exporter: Markdown / JSON / Mermaid (v0.7.0)

_Status as of 2026-12-08: **implementation complete, awaiting Windows test run and commit.** Sprint 5 (234 tests passing) is still uncommitted underneath it._

## Brief
> Sprint 6: Markdown Export, JSON Export, Mermaid Export, `report_exporter.py`

The user confirmed this was the full brief. These assumptions were stated before building:
- Two Mermaid diagrams: a layer diagram and a hotspot module graph.
- An Exports tab, `RepositoryService` methods and `outputs/exports/`.
- Built on top of the uncommitted Sprint 5.

## Scope delivered
| Brief item | Delivered as |
|---|---|
| `report_exporter.py` | `projects/mcp_auditor/report_exporter.py`: the `ReportExporter` class, pure renderers and `ExportResult` |
| Markdown export | `audit.md`: Summary, Dependencies, Architecture, Repository Health, Architecture Intelligence, Hotspots; both diagrams embedded |
| JSON export | `audit.json`: `schema_version` 1; every stored finding, including all modules and relationships |
| Mermaid export | `layers.mmd` (layers and cross-layer dependency counts) and `hotspots.mmd` (top-10 targets and their dependencies, coloured by risk) |
| Access | Exports tab (format choice, Export, downloads, Mermaid previews) and `export_repository()`, `export_markdown()`, `export_json()`, `export_mermaid()` |
| Tests | `tests/test_report_exporter.py` (21) |
| Report | `docs/integration/REPORT_EXPORTER_v0.7.0.md` |
| Config and version | `config.yaml` → `exports`; v0.7.0 |

## Status
| Check | Status |
|---|---|
| Exports write all formats to `outputs/exports/<id>-<slug>/` | ✅ tested; run on a copy of the live database for both repositories |
| Exports are read-only and deterministic apart from the timestamp | ✅ tested |
| Missing analyses are exported as empty, with a warning | ✅ tested |
| Exports tab works | ⏳ verified with a Streamlit stand-in; `AppTest` run pending on Windows |
| Mermaid renders | ⏳ grammar checked by hand; open `audit.md` in VS Code or GitHub to view |
| All tests pass | ⏳ expected **255 passed** on Windows (224 non-UI tests pass in the cloud workspace) |

## To close Sprints 5 and 6
1. Restart Streamlit fully.
2. Run `.venv\Scripts\python -m pytest -q`. Expect 255 passed.
3. Run `python scripts/backup.py`, then `python scripts/update.py`, so that `0004` and `0005` are recorded.
4. Rescan `flask`, so its hotspots are stored in the live database.
5. In the Exports tab, export both repositories and open `audit.md` to check that the diagrams render.
6. Commit. Either:
   - one commit, e.g. `Sprints 5-6 - Hotspot Analyzer v0.6.0 and Report Exporter v0.7.0`, or
   - separate commits with `git add -p` (the sprints share several files).
7. Update `STATE.md`: last commit and test count.

## Out of scope
- A CLI.
- PDF or HTML export.
- Export history.
- A `generated_reports` table.
- Scheduled or automated exports.
- A policy engine, GraphRAG and Portfolio Mesh.

## Next sprint
Not defined. Sprint 7 scope must come from the user.
