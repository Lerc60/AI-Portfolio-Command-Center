# Project State: AI Portfolio Command Center

_Snapshot: 2026-12-08, end of AI Orchestrator v0.1. Update this file at the end of every sprint._

Two subsystems:
- **MCP Auditor v0.7.0** (stable; deterministic repository intelligence). Most of this file describes it.
- **AI Orchestrator v0.1** (new; human-governed routing of tasks to AI agents). See the section near the end of this file.

## At a glance

| | |
|---|---|
| Product | AI Portfolio Command Center: **MCP Auditor** module (stable) + **AI Orchestrator** (v0.1) |
| Version | **v0.8.0** (`config.yaml` → `app.version`, `core_kit/settings.py` → `AppConfig.version`, `pyproject.toml`) |
| Phase | Repository Intelligence |
| Last commit | `9af9f28` Repository Intelligence release v0.7.0 (Sprints 5, 5.5, 6) |
| Uncommitted | AI Orchestrator v0.1 and MCP Auditor Sprint 7 (v0.8.0 CLI and quality gate): see `CURRENT_SPRINT.md` |
| Project root | `C:\Users\andre\OneDrive\Documents\Projects\AI-Portfolio-Command-Center` |
| Database | `database\app.db` (SQLite, gitignored) |
| Dashboard | `streamlit_pages\mcp_auditor.py` (Streamlit, run through `app.py`) |
| Analysis style | Deterministic only. The MCP Auditor makes no LLM calls and uses no RAG. |

## Sprint history

| Sprint | Version | Capability | Integration report | Status |
|---|---|---|---|---|
| 1 | v0.1 | Repository Scanner: file index, languages, sizes | `docs/integration/REPOSITORY_SCANNER_v0.1.md` | ✅ committed |
| 2 | v0.3.0 | Dependency Analyzer: requirements.txt, pyproject.toml, package.json | `docs/integration/DEPENDENCY_ANALYZER_v0.3.0.md` | ✅ committed |
| 3 | v0.4.0 | Architecture Inventory: modules, layers, entry points, relationships | `docs/integration/ARCHITECTURE_INVENTORY_v0.4.0.md` | ✅ committed |
| 3+ | (in v0.4.0 commit) | Repository Health: on-demand connectivity, layer violations, cycles, orphans | `docs/integration/ARCHITECTURE_INTELLIGENCE.md` | ✅ committed |
| 4 | v0.5.0 | Architecture Intelligence: importance scores, dependency hubs, health score, insights | `docs/integration/ARCHITECTURE_INTELLIGENCE_v0.5.0.md` | ✅ committed |
| 4 fix | v0.5.0 | Scan by repository name; stale-session crash; intelligence-tab guard | Bug-fix section of the v0.5.0 report | ✅ committed |
| 5 | v0.6.0 | Hotspot Analyzer: Ca/Ce, instability, hotspot score, repository risk, report | `docs/integration/HOTSPOT_ANALYZER_v0.6.0.md` | ✅ committed (`9af9f28`) |
| 5.5 | n/a | Project docs: STATE, HANDOFF, CURRENT_SPRINT, AGENTS | `docs/project/` | ✅ committed (`9af9f28`) |
| 6 | v0.7.0 | Report Exporter: Markdown, JSON and Mermaid exports | `docs/integration/REPORT_EXPORTER_v0.7.0.md` | ✅ committed (`9af9f28`); 255 tests pass (user) |
| Orch 0.1 | orchestrator 0.1.0 | AI Orchestrator Phase 1 MVP: classify, recommend, approve, prompt, log decisions | `docs/integration/AI_ORCHESTRATOR_v0.1.md` | ⏳ written, not committed |
| 7 | v0.8.0 | Headless `mcp-auditor` CLI, `pyproject.toml`, composite GitHub Action and PR workflow (TASK-001/002/003) | `docs/integration/CLI_QUALITY_GATE_v0.8.0.md` | ⏳ written, not committed |

## Pipeline

`RepositoryService.scan_repository(path_or_name)` runs these stages in order. Every stage after the first reads only what the previous stage stored:

```
resolve_repository_path → discover_files → DependencyAnalyzer → ArchitectureInventory
                        → ArchitectureIntelligence → HotspotAnalyzer
```

Exports (`ReportExporter`, Sprint 6) are on demand, not part of the scan: they read everything above and write files to `outputs/exports/<id>-<slug>/`.

- Each stage replaces its own rows for the repository in its own transaction.
- After the scanner, nothing re-reads repository files except the inventory, which parses imports with `ast` and regexes. Nothing is executed.

## Code map (`projects/mcp_auditor/`)

| File | Role |
|---|---|
| `language_detector.py` | Extension → language category |
| `repository_scanner.py` | `resolve_repository_path()` (absolute path, relative path or bare repository name) and `discover_files()` |
| `dependency_analyzer.py` | Declared dependencies from manifests |
| `architecture_models.py` | Inventory and Repository Health records; layer and relationship constants |
| `architecture_inventory.py` | Modules, layers, entry points and relationships; inventory report |
| `architecture_intelligence.py` | Repository Health (`analyze_inventory`), module scores, hubs, health score, insights |
| `intelligence_models.py` | Sprint 4 records |
| `hotspot_analyzer.py` | Ca, Ce, instability, hotspot score, rankings, repository risk, hotspot report |
| `hotspot_models.py` | Sprint 5 records |
| `report_exporter.py` | Markdown (`audit.md`), JSON (`audit.json`) and Mermaid (`layers.mmd`, `hotspots.mmd`) exports |
| `repository_service.py` | Facade the dashboard uses: scan plus every getter and generator |

## Database

| Introduced | Tables | Migration |
|---|---|---|
| Baseline | `repositories`, `repository_files`, `scan_history`, `mcp_servers` (and platform tables) | `schema.sql` (version 0001) |
| Sprint 2 | `dependencies` | `0002_dependencies.sql` |
| Sprint 3 | `architecture_modules`, `module_relationships`, `technology_layers`, `entry_points` | `0003_architecture_inventory.sql` |
| Sprint 4 | `module_scores`, `architecture_insights` | `0004_architecture_intelligence.sql` |
| Sprint 5 | `hotspots`, `coupling_metrics`, `repository_risk` | `0005_hotspot_analysis.sql` |
| Sprint 6 | none (exports are files) | none |

**Live database, as of this snapshot:**
- `schema_migrations` records only `0002` and `0003`.
- All Sprint 4 and 5 tables exist anyway, because `app.py` runs the idempotent `schema.sql` at startup.
- Running `python scripts/backup.py` and then `python scripts/update.py` records `0004` and `0005`; the DDL is `CREATE … IF NOT EXISTS`, so that is safe.

## Dashboard tabs (MCP Auditor page)

| Tab | Shows |
|---|---|
| Repository Scanner | Scan by path or name, a repository picker, file stats and the language chart |
| Dependencies | Declared dependencies by ecosystem and manifest |
| Architecture | Modules, layers, entry points, relationships; architecture inventory report |
| Repository Health | Connectivity, layer violations, cycles and orphans (computed on demand, not stored) |
| Architecture Intelligence | Stored health score, hubs, importance scores, most referenced modules, insights |
| Hotspots | Repository risk, refactoring targets, hubs, highest risk, most stable and unstable modules; 4 charts; hotspot report |
| Exports | Format selection, Export button, downloads, Mermaid previews |
| MCP Servers | Server registry and reachability checks |

## Configuration (`config.yaml` → `core_kit/settings.py`)

| Section | Purpose |
|---|---|
| `repository_scanner.search_roots` | Extra folders for bare-name lookup. The app's parent folder is always searched. |
| `architecture_intelligence` | `top_limit`, hub z-score thresholds, health-score weights and caps, grade thresholds |
| `hotspots` | `top_limit`, formula weights, `weight_instability_by_dependents`, `include_external_efferent`, `exclude_layers`, `code_only`, risk thresholds |
| `exports` | `subdirectory` (under `outputs/`), `hotspot_graph_limit` |

## Validated results

From the live database or a copy of it.

| Metric | AI Portfolio Command Center | Flask |
|---|---|---|
| Modules / layers / relationships | 107 / 8 / 172 at Sprint 3; **113 / 8 / 193** after the latest rescan | 123 / 7 / 280 |
| Entry points | 1 | 3 |
| Architecture Health Score (Sprint 4) | 81 / 100 (B) | 62.6 / 100 (D) |
| Repository Risk Score (Sprint 5) | **70.6 (HIGH)**: stored in the live database | 65.3 (HIGH): copy only, not yet run on the live database |
| Top hotspot | agents.orchestrator | src.flask |
| Most referenced | core_kit.settings, core_kit.sqlite_store, streamlit | src.flask, werkzeug, pytest |

## Tests

| Point | Result |
|---|---|
| End of Sprint 4 (confirmed on Windows by the user) | 190 passed |
| End of Sprint 5 (confirmed on Windows by the user) | 234 passed |
| Sprint 6 adds | 21 tests (`tests/test_report_exporter.py`) |
| End of Sprint 6 (confirmed on Windows by the user) | 255 passed |
| AI Orchestrator v0.1 adds | 77 tests plus 1 smoke-test case |
| Expected after Orchestrator v0.1 | **333 passed**: not yet confirmed on Windows |
| Expected after Sprint 7 | **362 passed, 5 skipped** (the 5 bash-based action tests run on Linux and CI only) |
| Cloud workspace (no Streamlit/Plotly) | 298 non-UI tests pass; 16 Streamlit page tests and the app smoke test run only on Windows |

## Documentation inventory

| Document | State |
|---|---|
| `docs/specifications/SPEC_MCP_AUDITOR.md` | Present (written for v0.3 MVP, roadmap to 1.0) |
| `docs/architecture/ARCHITECTURE_VISION.md` | Present |
| `docs/research/COMPETITOR_ANALYSIS.md` | **Not at this name.** The closest file is `docs/research/Using COMPETITOR_ANALYSIS.md,__Design the top 20....md` |
| `docs/research/FEATURE_GAP_ANALYSIS.md` | **Not at this name.** The closest file is `docs/research/feature_gap_analysis_roadmap_for_mcp_auditor.md` |
| `docs/roadmap/NEXT_10_SPRINTS.md`, `docs/roadmap/MCP_AUDITOR_RELEASE_PLAN.md` | **Missing**: `docs/roadmap/` does not exist |
| `docs/integration/*` | Present for every sprint (see the history table) |
| `docs/project/*` | This set: STATE, HANDOFF, CURRENT_SPRINT, AGENTS |

## Headless CLI and CI gate (v0.8.0)

- `mcp-auditor audit PATH` (`projects/mcp_auditor/cli.py`) runs the full pipeline in a temporary database. Exit codes: 0 pass, 1 gate failed, 2 error.
- Gates: `--max-repo-risk`, `--max-hotspot-score` (the **raw** hotspot score) and `--fail-on-cycles`.
- `pip install .` installs the command without Streamlit (`pyproject.toml`).
- `.github/workflows/mcp-auditor-gate.yml` gates pull requests to `main` at risk 85 / raw hotspot 40 / no cycles.
- This repository currently scores: risk **80.6**, raw hotspot **27.6** (`repository_service`), **0** cycles.

## AI Orchestrator (v0.1, `src/orchestrator/`)

Principle: AI recommends → human approves → the human runs the prompt. The orchestrator never calls an agent.

| Part | File | Role |
|---|---|---|
| Models | `models.py` | TaskType (9), TaskStatus (6), AgentProfile, RoutingRecommendation, ApprovalTask, DecisionRecord, PromptPackage |
| Registry | `registry.py` | Agents parsed from `docs/project/AGENTS.md` → `## Agent Profiles` (Claude, Gemini, ChatGPT, Copilot, Local Models) |
| Classifier | `classifier.py` | Keyword task type, role-based agent, confidence 0.05–0.95, suggested context files |
| Governance | `governance.py` | PENDING_APPROVAL → APPROVED/REJECTED → ACTIVE → COMPLETED → ARCHIVED; every step is a human decision |
| Prompts | `prompt_generator.py` | Prompt packages embedding STATE, HANDOFF and CURRENT_SPRINT; one layout per agent |
| Page | `streamlit_pages/orchestrator.py` | Sidebar "🤝 AI Orchestrator" |
| Store | `docs/project/APPROVAL_QUEUE.md`, `ACTIVE_TASKS.md`, `DECISIONS.md` | Markdown tables; no database tables |
| Config | `config.yaml` → `orchestrator` | docs folder, default agent, default approver, context and prompt limits |

**Because prompts embed STATE, HANDOFF and CURRENT_SPRINT, keeping these three files current is now part of every sprint.**

## Known limitations

Each integration report lists its own limitations in full; the main ones:

- **Modules are files.** Imports guarded by `TYPE_CHECKING` count as dependencies; `importlib` loading and JS path aliases are not seen.
- **Fixed rules.** Layer rules are fixed path and name heuristics with no per-repository overrides.
- **Relative scores.** Hotspot scores are relative to the repository's top module, which always scores 100.
- **No history yet.** There is no Git churn and no trends; every table holds the latest snapshot only.
- **Shared report files.** `architecture_inventory.md` and `hotspot_report.md` have fixed names, so the last repository reported overwrites the previous one. Sprint 6 exports use per-repository folders instead.
- **Unrendered Mermaid.** Mermaid exports are checked against the grammar but not rendered in the build environment.
- **Synchronous scans.** Scans run in the request, and there is no allowed-roots restriction.
