# Product & Routing Calibration Backlog (`PRODUCT_BACKLOG.md`)

**Project:** AI Portfolio Command Center (`MCP Auditor v0.8.0` + `AI Orchestrator v0.1`)  
**Layer:** Product Management & Roadmap Planning (separate from runtime governance state in `APPROVAL_QUEUE.md`, `ACTIVE_TASKS.md`, and `DECISIONS.md`).  
**Lifecycle Flow:** `PRODUCT_BACKLOG.md` (Planned Work) → `APPROVAL_QUEUE.md` (Pending Human Review) → `ACTIVE_TASKS.md` (Approved & Active) → `DECISIONS.md` (`D-00xx` Audit Archive).

---

## Status Legend
- `[ ]` Planned / Ready to Queue
- `[~]` Queued or Active in Governance Layer
- `[x]` Implemented & Verified

---

## Tier 1: MCP Auditor Sprint 7 (`v0.8.0` CLI & Quality Gate)

- [x] **TASK-001** | **Expected:** `Claude` | **Category:** `Implementation`  
  **Prompt:** `Implement MCP Auditor Sprint 7 S7-01: build projects/mcp_auditor/cli.py with an audit subcommand, --format [table|json|markdown], --max-repo-risk, --max-hotspot-score, --fail-on-cycles, and CI exit codes 0, 1, and 2.` *(Implemented in v0.8.0: `projects/mcp_auditor/cli.py`, packaged by `pyproject.toml`; see `docs/integration/CLI_QUALITY_GATE_v0.8.0.md`)*
- [x] **TASK-002** | **Expected:** `Claude` | **Category:** `Implementation` *(Tests `unit tests` keyword conflict)*  
  **Prompt:** `Write unit tests in tests/test_cli_quality_gate.py covering exit code 0 on passing repos, exit code 1 on threshold or cycle breaches, exit code 2 on invalid paths, and JSON/Markdown output.` *(Implemented alongside TASK-001: `tests/test_cli_quality_gate.py`, 23 tests)*
- [x] **TASK-003** | **Expected:** `Claude` | **Category:** `Implementation`  
  **Prompt:** `Create the reusable GitHub Action quality gate in .github/actions/mcp-auditor-gate/action.yml and .github/workflows/mcp-auditor-gate.yml for automated pull request checks.` *(Implemented; composite action & workflow generated, tested by `tests/test_github_action_workflow.py`; both files still to be placed in `.github/` by hand)*
- [ ] **TASK-004** | **Expected:** `Copilot` | **Category:** `Validation`  
  **Prompt:** `Run pytest across the full repository (target: 362 passed, 5 skipped) after placing the two .github/ YAML files, and validate that mcp-auditor audit . passes against our updated 80.6 baseline risk score and 27.6 raw hotspot ceiling.`
- [ ] **TASK-005** | **Expected:** `ChatGPT` | **Category:** `Documentation`  
  **Prompt:** `Write v0.8.0 release notes and CLI reference documentation for MCP Auditor in README.md and docs/CLI_GUIDE.md.`
- [ ] **TASK-006** | **Expected:** `Copilot` | **Category:** `Architecture Review`  
  **Prompt:** `Conduct an architecture review of projects/mcp_auditor/cli.py to verify zero Streamlit imports or session-state leakage in headless CI execution.`

---

## Tier 2: AI Orchestrator Dogfooding & Governance Calibration (`v0.1` -> `v0.2`)

- [ ] **TASK-007** | **Expected:** `Gemini` | **Category:** `Research / Evaluation`  
  **Prompt:** `Analyze the logged entries in docs/project/DECISIONS.md and identify which trigger phrases caused human overrides.`
- [ ] **TASK-008** | **Expected:** `Claude` | **Category:** `Refactoring`  
  **Prompt:** `Refactor src/orchestrator/prompt_generator.py so generated prompt packets include concise target file contexts instead of oversized full-file dumps.`
- [ ] **TASK-009** | **Expected:** `Copilot` | **Category:** `Integration` *(Tests `wire into` keyword conflict)*  
  **Prompt:** `Wire the Sprint 7 quality gate status summary into the Streamlit dashboard sidebar without modifying MCP Auditor internals.`
- [ ] **TASK-010** | **Expected:** `Gemini` | **Category:** `Research / Trade-Off`  
  **Prompt:** `Evaluate whether AI Orchestrator governance state should remain Markdown-based (DECISIONS.md) or transition to SQLite in v0.2.`
- [ ] **TASK-011** | **Expected:** `Gemini` | **Category:** `Product Planning`  
  **Prompt:** `Design the v0.2 local LLM routing evaluation rubric comparing qwen3-coder, gemma, and phi4 in LM Studio against rule-based routing.`
- [ ] **TASK-012** | **Expected:** `ChatGPT` | **Category:** `Documentation`  
  **Prompt:** `Create a one-page Standard Operating Procedure (SOP) and architecture whitepaper documenting our Data Plane / Control Plane workflow for portfolio recruiters.`

---

## Tier 3: MCP Auditor Sprint 8 (`v0.9.0` Drift Tracking) & Post-Sprint Roadmap (`v1.0`)

- [ ] **TASK-013** | **Expected:** `Claude` | **Category:** `Implementation`  
  **Prompt:** `Implement MCP Auditor Sprint 8 (v0.9.0 Architectural Drift Tracking): build projects/mcp_auditor/drift.py, add --baseline, --max-risk-delta, --max-hotspot-delta, and --fail-on-new-cycles to cli.py, update action.yml inputs, and add tests/test_drift_tracking.py.`
- [ ] **TASK-014** | **Expected:** `Copilot` | **Category:** `Validation`  
  **Prompt:** `Validate MCP Auditor v0.9.0 drift tracking against a committed .mcp-auditor-baseline.json snapshot, verifying exit code 0 on clean deltas, exit code 1 on risk or new-cycle regressions, and Markdown drift tables in CI summaries.`
- [ ] **TASK-015** | **Expected:** `ChatGPT` | **Category:** `Documentation`  
  **Prompt:** `Update docs/CLI_GUIDE.md and README.md with v0.9.0 Architectural Drift Tracking usage, baseline snapshot workflows, and pull-request regression gating examples.`
- [ ] **TASK-016** | **Expected:** `Gemini` | **Category:** `Research`  
  **Prompt:** `Research SARIF v2.1.0 schema requirements and compare MCP Auditor quality gates against SonarQube, CodeScene, Sourcegraph, and Qodana.`
- [ ] **TASK-017** | **Expected:** `Claude` | **Category:** `Implementation`  
  **Prompt:** `Implement --format sarif exporter in projects/mcp_auditor/exporters/sarif_exporter.py following the SARIF v2.1.0 specification.`
- [ ] **TASK-018** | **Expected:** `Gemini` | **Category:** `Benchmarking` *(Tests `benchmark` keyword)*  
  **Prompt:** `Benchmark MCP Auditor scan speed and memory usage on a 500-module Python repository to identify bottlenecks before v1.0.`
- [ ] **TASK-019** | **Expected:** `Copilot` | **Category:** `Workflow Planning` *(Tests `workflow planning` keyword conflict)*  
  **Prompt:** `Plan the Sprint 9 execution workflow and integration checkpoints for declarative .mcp-auditor.yml policy rules and historical trend persistence.`
- [ ] **TASK-020** | **Expected:** `ChatGPT` | **Category:** `Documentation`  
  **Prompt:** `Create an MCP Auditor v0.8.0–v0.9.0 case study documenting lessons learned from validating 123 modules in Flask and gating architectural drift in CI.`

---

## Tier 4: Cross-Project Dogfooding — Plex Music Metadata Pipeline

- [ ] **TASK-021** | **Expected:** `Gemini` | **Category:** `Research`  
  **Prompt:** `Research MusicBrainz release-group disambiguation strategies to prevent overwriting deluxe editions, remasters, or multi-disc albums.`
- [ ] **TASK-022** | **Expected:** `Claude` | **Category:** `Implementation`  
  **Prompt:** `Implement confidence-threshold auto-approval and fuzzy album-title matching in the Plex music metadata correction script.`
- [ ] **TASK-023** | **Expected:** `Copilot` | **Category:** `Validation`  
  **Prompt:** `Validate the updated metadata enrichment script against the sandbox FLAC and MP3 test folders and verify review_queue.csv output.`
- [ ] **TASK-024** | **Expected:** `ChatGPT` | **Category:** `Documentation`  
  **Prompt:** `Write a clean README.md and setup guide for the Plex Music Metadata Automation repository for my GitHub portfolio.`

---

## Tier 5: Deliberately Ambiguous Edge-Case Probes (Multi-Intent Override Tests)

> Multi-intent prompts designed to test how `classifier.py` resolves role collisions and generate high-signal override data in `DECISIONS.md` before `v0.1.1`.

- [ ] **TASK-025** | **Expected:** `ChatGPT` *(vs. Copilot)*  
  **Prompt:** `Create release notes for Sprint 7 and confirm all associated tests still pass.`
- [ ] **TASK-026** | **Expected:** `Claude` *(vs. Copilot)*  
  **Prompt:** `Investigate invalid Mermaid diagram exports and implement a fix in the exporter module.`
- [ ] **TASK-027** | **Expected:** `Gemini` *(vs. ChatGPT)*  
  **Prompt:** `Generate a Sprint 11 roadmap and an executive presentation summary.`
- [ ] **TASK-028** | **Expected:** `Copilot` *(vs. Claude)*  
  **Prompt:** `Review Sprint 7 implementation against MCP Auditor architecture and identify missing edge-case tests.`
- [ ] **TASK-029** | **Expected:** `ChatGPT` *(vs. Gemini)*  
  **Prompt:** `Write Hotspot Analyzer documentation and recommend future scoring improvements.`
- [ ] **TASK-030** | **Expected:** `Gemini` *(vs. Copilot)*  
  **Prompt:** `Evaluate the hotspot formula's ability to model long-term maintainability risk.`
- [ ] **TASK-031** | **Expected:** `Gemini` *(vs. Claude)*  
  **Prompt:** `Review enterprise deployment implications and architectural trade-offs of MCP Auditor.`
- [ ] **TASK-032** | **Expected:** `ChatGPT` *(vs. Claude)*  
  **Prompt:** `Create GitHub Action workflow documentation and usage examples.`
- [ ] **TASK-033** | **Expected:** `Gemini` *(vs. Copilot)*  
  **Prompt:** `Recommend the next subsystem to prioritize inside the AI Portfolio Command Center.`
