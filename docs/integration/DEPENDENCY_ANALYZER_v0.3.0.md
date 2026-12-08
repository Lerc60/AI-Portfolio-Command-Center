# MCP Auditor Sprint 2: Dependency Analyzer (v0.3.0)

## Files created
- `projects/mcp_auditor/dependency_analyzer.py`: `Dependency`, `DependencyScanResult`, `DependencySummary` models and the `DependencyAnalyzer` class (scan_dependencies, parse_requirements, parse_pyproject, parse_package_json, save_dependencies, get_dependencies, get_dependency_summary).
- `database/migrations/0002_dependencies.sql`: the `dependencies` table and an index on (repository_id, ecosystem).
- `tests/test_dependency_analyzer.py`: 14 tests.
- `docs/integration/DEPENDENCY_ANALYZER_v0.3.0.md`: this report.

## Files modified
- `projects/mcp_auditor/repository_service.py`:
  - `scan_repository` now runs the dependency analyzer after the file snapshot.
  - `ScanResult` gained `dependency_count`, `manifests_parsed` and `failed_manifests`.
  - New `RepositoryRecord` and `list_repositories()`.
- `streamlit_pages/mcp_auditor.py`:
  - New Dependencies tab: Dependency Count, Unique Packages and Manifest Files metrics, a Python/Node/Other Plotly bar chart, an ecosystem breakdown and a filterable dependency table.
  - Repository selector and Rescan button on the Repository Scanner tab.
  - The MCP Servers tab is unchanged.
- `database/schema.sql`: the same `dependencies` DDL appended, so fresh installs get it.
- `requirements.txt`: added `packaging>=23.0`, which was previously only a transitive dependency.
- `config.yaml` and `core_kit/settings.py`: version 0.3.0.

## Database changes
- New table `dependencies` with these columns:
  - `id`
  - `repository_id` (foreign key to `repositories`, ON DELETE CASCADE)
  - `package_name`
  - `package_version`
  - `ecosystem`
  - `source_file`
  - `created_at`
- New index `idx_dependencies_repository`.
- The live database was backed up to `database/backups/app_20261208_150056.db` first. Migration `0002_dependencies` was then applied through `scripts/update.py` and recorded in `schema_migrations`.
- Each rescan replaces a repository's rows in a single transaction.

## Tests
- 14 new tests cover:
  - Each parser.
  - Invalid TOML and JSON.
  - A full scan, including a broken manifest that is skipped and `node_modules` being excluded.
  - Rescan replacement, guarding against writes to another repository's rows, and an unknown repository.
  - The summary and chart groups, including "Other" and the empty case.
  - Two Streamlit AppTest page tests.
- Full suite: **60 passed** (46 existing + 14 new).
- Live check: rescanning this project found 12 Python dependencies in `requirements.txt`. The Dependencies tab, chart and table render, and `logs/errors.log` is empty.

## Known limitations
- Runtime and dev dependencies are merged because the table has no scope column.
- `-r` and `-c` includes in requirements files are not followed.
- Only exact manifest filenames are matched, so `requirements-dev.txt` is not picked up.
- `[build-system]` requirements are excluded.
- Lock files and ecosystems beyond Python and Node are not supported.
- Duplicate package names within one manifest keep the first occurrence.
- Manifests are found through the scanner index, so the scanner's exclusions apply. A manifest added since the last scan is picked up only after a rescan.
- The `dependencies` schema is simpler than the one in SPEC_MCP_AUDITOR §8.
- The DDL lives in both `schema.sql` and the migration, so the two must be kept in sync by hand.
- `COMPETITOR_ANALYSIS.md` does not exist in the project.
- Scanner limitations carry over: no allowed-roots restriction, and scans run synchronously.

## Recommended Sprint 3 scope (not implemented)
- Add a dependency scope column (runtime, dev, optional) and follow `-r` includes.
- Match `requirements*.txt` variants.
- Parse lock files (`package-lock.json`, `poetry.lock`, `uv.lock`) to get resolved versions.
- Compare dependencies across repositories in a shared-package view.
