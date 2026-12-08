# MCP Auditor Sprint 3: Architecture Inventory Engine (v0.4.0)

This sprint adds a deterministic architecture inventory. For each scanned repository it records:
- which modules exist and which layer each belongs to;
- which entry points exist;
- how modules relate to one another (internal imports, external packages and file references).

All findings are stored in SQLite. Nothing calls a model.

## Files created
- `projects/mcp_auditor/architecture_models.py`:
  - Typed records `ArchitectureModule`, `ModuleRelationship`, `TechnologyLayer` and `EntryPoint`.
  - Aggregates `ArchitectureInventoryResult` and `ArchitectureSummary`.
  - Layer, relationship-type and language constants.
- `projects/mcp_auditor/architecture_inventory.py`:
  - Pure rule functions: `classify_layer`, `detect_entry_type`, `python_module_name`, `python_imports`, `js_imports`, `link_targets` and `js_package_name`.
  - The `ArchitectureInventory` class: build, save, query, summary and Markdown report.
- `database/migrations/0003_architecture_inventory.sql`
- `tests/test_architecture_inventory.py` (58 tests)
- `docs/integration/ARCHITECTURE_INVENTORY_v0.4.0.md` (this report)

## Files modified
- `projects/mcp_auditor/repository_service.py`:
  - `scan_repository` now also builds the inventory.
  - `ScanResult` gained `module_count`, `relationship_count` and `entry_point_count`.
  - New methods:
    - `build_architecture_inventory()`
    - `get_architecture_summary()`
    - `get_module_relationships()`
    - `get_layer_breakdown()`
    - `get_entry_points()`
    - `get_architecture_modules()`
    - `write_architecture_report()`
- `streamlit_pages/mcp_auditor.py`: new **Architecture** tab between Dependencies and MCP Servers, showing:
  - Module Count, Layers, Entry Point Count and Relationship Count metrics.
  - A Plotly layer distribution chart.
  - A layer breakdown and relationship-type counts.
  - A modules table (filter by layer) and a relationships table (filter by type).
  - An entry points table.
  - A "Generate architecture report" button with a download.

  The scan success message now includes inventory counts.
- `database/schema.sql`: the same four tables, so fresh installs get them.
- `config.yaml` and `core_kit/settings.py`: version 0.4.0.
- `tests/test_dependency_analyzer.py`: the tab-label assertion now includes "Architecture". This is the only change to an existing test.

## Database changes
Four new tables, each with `repository_id` (foreign key to `repositories`, ON DELETE CASCADE), `created_at`, and an index on `repository_id`:

| Table | Columns |
|---|---|
| `architecture_modules` | module_name, module_path, language, layer_name |
| `module_relationships` | source_module, target_module, relationship_type |
| `technology_layers` | layer_name, module_count |
| `entry_points` | file_path, entry_type |

- Each scan replaces a repository's inventory in one transaction.
- The live database was backed up to `database/backups/app_20261208_152849.db` first.
- Migration `0003_architecture_inventory` was then applied with `scripts/update.py` and recorded in `schema_migrations`.

## How it works
- **Modules**:
  - One module per indexed file in a supported language: Python, JavaScript, TypeScript, React, JSON, YAML, Markdown, HTML, CSS or SQL.
  - Files are taken from the Repository Scanner's index, so its exclusions (`node_modules`, `.venv` and so on) apply.
  - Python modules get dotted names (`core_kit/settings.py` becomes `core_kit.settings`); other files are named by their path.
- **Layers**: ordered rules, first match wins.

  | Order | Layer | Matches |
  |---|---|---|
  | 1 | Tests | test folders and test file names |
  | 2 | Documentation | Markdown or a docs folder |
  | 3 | Database | SQL, a database folder, or name words like `sqlite`/`db`/`schema` |
  | 4 | Infrastructure | `scripts`, `.github`, `deploy` and similar folders, or compose files |
  | 5 | Frontend | React, HTML or CSS; a UI folder (except JSON/YAML); or a Python file importing Streamlit, Gradio, Dash and similar |
  | 6 | AI | `agents`/`llm`/`prompts` folders, or name words like `llm`, `ollama`, `agent`, `prompt`, `rag` |
  | 7 | Configuration | JSON/YAML, a config folder, or `config`/`settings` names |
  | 8 | Backend | remaining Python/JS/TS |
  | 9 | Unknown | anything else |

- **Entry points**:
  - The 16 file names from the sprint brief, matched case-insensitively.
  - Files in the Tests layer are excluded.
- **Relationships**:
  - `imports`: Python imports parsed with `ast` (absolute, relative and `src/` layout) and JS/TS relative imports (`import`, `export … from`, `require`, `import()`), each resolved to an internal module.
  - `depends_on`: imports of external third-party packages. Python standard-library and Node built-in modules are excluded.
  - `references`: HTML `src`/`href`, CSS `@import`/`url()` and Markdown links that resolve to another indexed file.
- **Report**:
  - Written to `outputs/reports/architecture_inventory.md`.
  - Uses the existing `core_kit.exporters` report template.
  - Built only from stored rows, as template tables and sentences.

## Tests
- 58 new tests cover:
  - Layer classification: 26 rule cases plus an end-to-end check.
  - Entry point detection: 18 name cases plus an end-to-end check.
  - Relationship generation: parsing helpers, all three relationship types end to end, `src/` layout and parent-relative imports.
  - Database inserts: rows, rescan replacement, an unreadable file, guarding against writes to another repository's rows, and an unknown repository.
  - Architecture summary, including an empty repository.
  - Report generation: content, and identical output apart from the timestamp line.
  - Streamlit page rendering: metrics, charts and filters, the report button, and the empty state.
- Full suite: **118 passed** (60 existing + 58 new).
- Live check on this project:
  - The Rescan found 103 modules in 8 layers, 1 entry point (`app.py`) and 172 relationships (124 imports, 41 `depends_on` relationships on 10 packages, 7 references).
  - The Architecture tab and chart render.
  - The report was generated from the page.
  - `logs/errors.log` is empty.

## Known limitations
- **Modules are files, not packages.** The spec's FR-ARC-01 asks for package-level modules with LOC and public symbols; neither is recorded.
- **Layer rules are path and name heuristics.**
  - The rule that matched is not stored as evidence (the table has no column for it).
  - Some results follow rule order rather than intent: `scripts/initialize_db.py` is Database, not Infrastructure.
  - There is no per-repository layer configuration.
- **Entry points are found by file name only.** `if __name__ == "__main__"` blocks, console scripts, `package.json` `main`/`bin`, and Dockerfile `CMD` are not detected.
- **Python external packages use the import name, not the distribution name** (`yaml`, not `pyyaml`), so they don't join to the `dependencies` table.
- **Some imports are not resolved:**
  - JS/TS path aliases (`@/…`, `~/…`, `tsconfig` paths), so they produce no relationship.
  - Imports inside JS comments are not filtered out.
  - Dynamic Python imports (`importlib`) are not seen.
- **Relationships are deduplicated:** no edge weights (import counts) and no line numbers.
- **One report file:** `architecture_inventory.md` has a fixed name, so reports for different repositories overwrite each other.
- **Repositories scanned before v0.4.0** show an empty Architecture tab until they are rescanned.
- **Schema and DDL:**
  - These tables are simpler than the `ArchitectureFacts` design in SPEC §4.2 and §8.
  - The DDL is duplicated in `schema.sql` and the migration.
- **Shared file reader:** source files are read with the Dependency Analyzer's existing guarded reader (`DependencyAnalyzer._read_manifest`) rather than a separate copy. It is a private method shared across two modules.
- **Missing documents:** `docs/research/COMPETITOR_ANALYSIS.md` and `docs/research/FEATURE_GAP_ANALYSIS.md` do not exist; `docs/research/` is absent.
- **Scanner limits still apply:** scans run synchronously and there is no allowed-roots restriction.

## Recommended Sprint 4 (not implemented)
- Bring the inventory up to SPEC FR-ARC-01 to 05:
  - Group files into package-level modules with file count, LOC and public symbols.
  - Store edge weights and the layer rule that matched.
  - Add entry-point detection from `__main__` blocks, `pyproject` scripts, `package.json` and Dockerfiles.
  - Allow per-repository layer overrides in config.
- Detect cycles (strongly connected components) and layer violations from the stored graph (FR-ARC-03 and 06).
- Map Python import names to declared dependencies, linking `depends_on` to the `dependencies` table.
- Write per-repository report file names.
