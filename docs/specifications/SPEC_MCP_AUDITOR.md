# SPEC: MCP Codebase Auditor & Architecture Generator

| Field | Value |
|---|---|
| Document ID | SPEC-MCP-AUDITOR |
| Module | MCP Codebase Auditor & Architecture Generator |
| Parent platform | AI Portfolio Command Center (current version 0.2.0) |
| Target release | Version 0.3 (MVP), with roadmap to 0.4 and 1.0 |
| Status | Approved for implementation |
| Audience | Implementing developer, reviewers, future maintainers |
| Owner | Platform architecture |
| Last updated | 2026-12-08 |

**How to read this document.** Sections 1–3 explain the why and the shape of the solution. Sections 4–14 are the binding requirements: anything written with **MUST** is mandatory for the release it is scoped to, **SHOULD** is expected unless there is a documented reason to skip it, and **MAY** is optional. Section 15 is the authoritative list of what ships in 0.3. Where this document and an earlier informal discussion disagree, this document wins.

---

## Table of Contents

1. Executive Summary
2. Problem Statement
3. Solution Overview
4. Functional Requirements
5. Non-Functional Requirements
6. Agent Architecture
7. MCP Architecture
8. Database Design
9. Streamlit User Interface
10. Report Specifications
11. Mermaid Diagram Strategy
12. AI Model Strategy
13. Security Model
14. Error Handling
15. MVP Scope (Version 0.3)
16. Version 0.4 Enhancements
17. Version 1.0 Vision
18. Development Task Breakdown
19. Portfolio Impact
20. Definition of Done
- Appendix A: Integration map with existing code
- Appendix B: Configuration reference
- Appendix C: Glossary

---

# 1 Executive Summary

## 1.1 What the module does

The MCP Codebase Auditor points at any Git repository on the local machine. It produces a complete, evidence-backed documentation and quality package for that repository without changing it. One audit run produces:

- A **repository summary**: purpose, technology stack, size, languages, entry points.
- **Architecture documentation** (`ARCHITECTURE.md`): components, layers, relationships, detected design patterns, data flow.
- **Mermaid diagrams**: system diagram, module diagram, dependency graph, request/flow diagram.
- A **dependency map**: declared external packages from manifests, plus the internal import graph between modules.
- A **technical debt report** (`TECH_DEBT.md`): complexity hotspots, oversized files, duplicated code, missing documentation and dead-code indicators. Each finding has a severity, the evidence behind it, and a remediation suggestion.
- **Code-quality insights**: a health score and the metrics it is built from.
- An **AI-generated onboarding guide** (`ONBOARDING.md`): how a new developer gets the project running, where to start reading, and what to avoid.
- A regenerated or improved **README** and a one-page **Executive Summary** for non-technical readers.

Everything runs locally. Repository content is read through the Model Context Protocol (MCP) Filesystem and Git servers or a native read-only fallback. It is analysed by deterministic Python analyzers, interpreted by local language models (Ollama and LM Studio), stored in the platform's SQLite database, and presented in the Streamlit dashboard.

## 1.2 Why it exists

Understanding an unfamiliar codebase is one of the most expensive activities in software engineering, and it recurs constantly: onboarding, code review, due diligence, consulting engagements, inheriting a project, or returning to one's own code after six months. Existing documentation is usually missing, stale, or written for a version of the system that no longer exists. Commercial code-intelligence platforms solve parts of this. However, they typically require uploading source code to a third party, which is unacceptable for client work, regulated environments and private projects.

The auditor exists to turn a repository into trustworthy documentation in minutes, privately, on commodity hardware.

## 1.3 User value

| User | Value delivered |
|---|---|
| Developer | Understands an unfamiliar repository in under an hour instead of days; gets a guided reading order and a map of what depends on what. |
| Team lead | Sees where complexity and duplication concentrate; gets an objective basis for refactoring priorities and code-review focus. |
| Engineering manager | Gets a one-page health summary with a trendable score, useful for planning and for communicating risk upward. |
| Consulting client | Receives a professional assessment deliverable of their codebase, produced without their code ever leaving the consultant's machine. |
| Recruiter / hiring manager | Can read a clear architecture overview of portfolio projects without reading the code itself. |

## 1.4 Portfolio value

The module demonstrates, in one working system, skills that are in high demand and hard to show in isolation:

- Multi-agent LLM orchestration with explicit inputs, outputs and failure handling.
- Practical MCP integration as a client, with least-privilege tool allowlists.
- Static analysis (AST parsing, import graphs, complexity metrics, clone detection).
- Hallucination control: facts are computed deterministically and the LLM only narrates them, with an automated review step that verifies claims against the facts.
- Local-first AI engineering on consumer hardware (AMD RX 7800 XT, 16 GB VRAM), including model routing across providers.
- Data modelling, reporting pipelines and a usable product UI.

The auditor can also audit the AI Portfolio Command Center itself. This produces a self-documenting portfolio that stays current with each release.

## 1.5 Consulting value

The auditor packages a repeatable engagement: "Codebase Health Assessment". A consultant can run it against a client repository on-site or on a client-approved laptop. They then hand over a branded report set (Executive Summary, Architecture, Technical Debt, Onboarding) as the first deliverable of a modernisation or documentation engagement. Because processing is local-only and read-only, the privacy objections that block cloud tools do not apply.

---

# 2 Problem Statement

## 2.1 Current pain points

1. **Ramp-up time.** New team members commonly need weeks to become productive in a mid-sized codebase. Much of that time goes into reconstructing architecture knowledge that was never written down.
2. **Knowledge concentration.** Architectural understanding lives in a few senior engineers' heads. When they leave or are busy, the team loses its map.
3. **Unreliable documentation.** READMEs describe setup steps that no longer work, architecture diagrams show services that were removed, and nobody knows which parts are still true.
4. **Invisible debt.** Teams sense that "some parts are painful" but cannot say which files, how bad, or what to fix first. Without data, refactoring loses every prioritisation discussion.
5. **Assessment cost.** Due diligence and consulting assessments are manual, slow and inconsistent between assessors.
6. **Privacy barriers.** Many organisations prohibit sending source code to external AI services, so they cannot use the most capable automated tools.

## 2.2 Why codebases are difficult to understand

- **Scale beyond working memory.** Even a 20,000-line project has more files, symbols and relationships than a person can hold in mind at once.
- **Implicit architecture.** Layering and module boundaries are conventions, not enforced structures. The intended architecture and the actual import graph drift apart.
- **Indirection.** Dependency injection, plugin discovery, decorators, configuration-driven behaviour and dynamic imports hide control flow from a casual reader.
- **Mixed generations of code.** Long-lived projects contain several styles and frameworks from different eras, so a pattern learned in one folder does not apply in the next.
- **No obvious entry point.** It is rarely clear where to start reading: which file is the composition root, which modules are core, and which are peripheral.

## 2.3 Why documentation becomes outdated

- Documentation is written once, at a milestone, and is not part of the definition of done for later changes.
- Nothing fails when documentation is wrong. Tests break when code is wrong; docs fail silently.
- Diagrams are drawn in tools disconnected from the code, so updating them is a separate chore.
- Writing good architecture documentation needs the scarcest resource on the team: senior engineers' time.

The auditor addresses this by making documentation **regenerable**. Docs become an output of a repeatable process, so refreshing them costs one click rather than a week.

## 2.4 Why technical debt accumulates

- Delivery pressure rewards shipping now over structuring well, and the cost of the shortcut is paid later by someone else.
- Debt is invisible in normal workflows: no dashboard shows that a module's complexity doubled this quarter.
- Copy-paste is the fastest way to reuse code, so duplication grows by default.
- Dead code is rarely deleted because proving it is unused is harder than leaving it.
- Without measurement there is no baseline, so improvements cannot be demonstrated and regressions go unnoticed.

---

# 3 Solution Overview

## 3.1 Guiding principles

1. **Read-only, always.** The auditor never modifies the target repository. All outputs go to the platform's `outputs/` folder.
2. **Facts are computed, narrative is generated.** Every number, file path, dependency and relationship comes from deterministic analysis. The LLM explains, groups and summarises those facts, and the Review Agent rejects claims that cannot be traced back to them.
3. **Local-first.** No repository content leaves the machine. Model providers MUST be local endpoints.
4. **Graceful degradation.** If models are unavailable, the auditor still produces all deterministic outputs (metrics, debt findings, dependency maps, diagrams) and marks narrative sections as unavailable.
5. **Fit the platform.** Reuse `core_kit` (settings, logging, storage, LLM client, exporters), the agent framework, the plugin registry and the Streamlit page conventions. No parallel infrastructure.

## 3.2 High-level architecture

```mermaid
flowchart TB
    subgraph UI["Streamlit UI (streamlit_pages/mcp_auditor.py)"]
        V1["Dashboard"] --- V2["Repository Scanner"] --- V3["Audit Results"]
        V4["Architecture Viewer"] --- V5["Debt Analysis"] --- V6["Report Downloads"] --- V7["Settings"]
    end

    subgraph SVC["modules/codebase_auditor"]
        JOB["Audit Job Runner (background thread)"]
        SRC["Repository Source (MCP or native, read-only)"]
        SCN["Scanner"]
        ANA["Analyzers: dependency, architecture, debt"]
        DGM["Diagram Generator"]
        RPT["Report Renderer (Jinja2)"]
    end

    subgraph AG["agents/auditor"]
        A1["Research Agent"] --> A2["Repository Agent"] --> A3["Architecture Agent"] --> A4["Documentation Agent"] --> A5["Review Agent"]
    end

    subgraph CORE["core_kit"]
        LLM["LLMClient (Ollama / LM Studio)"]
        DB["SQLiteStore"]
        MCPC["MCP Client Manager"]
    end

    REPO[("Target Git repository (read-only)")]
    OUT[("outputs/audits/...")]

    UI -->|start / poll| JOB
    JOB --> SRC --> MCPC --> REPO
    SRC --> REPO
    JOB --> SCN --> ANA --> DGM
    JOB --> AG
    AG --> LLM
    JOB --> RPT --> OUT
    SCN --> DB
    ANA --> DB
    RPT --> DB
    UI --> DB
```

The audit is a **pipeline of phases** executed by a background job runner:

| Phase | Kind | Produces |
|---|---|---|
| 0. Preflight | Deterministic | Validated path, Git metadata, exclusion rules, provider availability |
| 1. Scan | Deterministic | File inventory, languages, line counts, hashes |
| 2. Analyze | Deterministic | Dependencies, import graph, layers, pattern candidates, debt findings, health score |
| 3. Interpret | LLM agents | Project context, module summaries, architecture model |
| 4. Generate | LLM + templates | Markdown documents, Mermaid diagrams |
| 5. Review | LLM + deterministic checks | Verified documents, review score, corrections |
| 6. Publish | Deterministic | Files in `outputs/`, `generated_reports` rows, ZIP bundle |

## 3.3 User workflow

1. The user opens **Codebase Auditor** from the sidebar or the dashboard launcher.
2. In **Repository Scanner**, the user selects or registers a repository by entering a local path. The system validates it and shows a preview: Git branch, last commit, estimated file count and detected exclusions.
3. The user picks an audit profile (**Quick**: deterministic only; **Standard**: all phases; **Deep**: Standard plus larger context budgets) and optionally adjusts the model routing.
4. The user starts the audit. A progress panel shows the current phase, agent, elapsed time and log lines, refreshing every two seconds. The user may navigate elsewhere; the job continues.
5. When it completes, **Audit Results** shows the summary, health score and key findings.
6. The user explores **Architecture Viewer** (rendered diagrams, components, layers) and **Debt Analysis** (filterable findings, hotspot charts).
7. The user downloads individual documents or a ZIP bundle from **Report Downloads**.
8. Later audits of the same repository appear in history, and the dashboard shows health-score trends.

## 3.4 Inputs

| Input | Source | Required |
|---|---|---|
| Repository root path | User | Yes |
| Branch/commit to describe | Git (current HEAD by default) | No |
| Audit profile | User (default Standard) | No |
| Exclusion rules | Defaults + `.gitignore` + user patterns | No |
| Model routing overrides | Settings / per-run | No |
| Optional context notes | User free text (e.g. "this is a Django monolith being split into services") | No |

## 3.5 Outputs

Written to `outputs/audits/<repo-slug>/<YYYYMMDD_HHMMSS>_scan<id>/`:

```
README.generated.md
ARCHITECTURE.md
ONBOARDING.md
TECH_DEBT.md
EXECUTIVE_SUMMARY.md
diagrams/
    system.mmd
    modules.mmd
    dependencies.mmd
    flow.mmd
data/
    files.json
    dependencies.json
    findings.json
    architecture.json
    metrics.json
review/
    review_report.md
audit_bundle.zip          (everything above)
```

Every file is registered in `generated_reports`, and every run is recorded in `scans` and `audit_history`.

---

# 4 Functional Requirements

Requirement IDs are stable and are referenced by tests and the Definition of Done.

## 4.1 Repository Scanner

| ID | Requirement | Priority |
|---|---|---|
| FR-SCN-01 | The system MUST accept an absolute local path and resolve it to a canonical real path (symlinks resolved). | MUST |
| FR-SCN-02 | The path MUST lie inside one of the configured `auditor.allowed_roots`; otherwise the scan is refused (see §13). | MUST |
| FR-SCN-03 | If the path is a Git working tree, the system MUST record current branch, HEAD commit SHA, dirty state, and remote URL with credentials stripped. Non-Git folders MUST still be scannable with `vcs = 'none'`. | MUST |
| FR-SCN-04 | File enumeration MUST honour `.gitignore`. In Git repositories the candidate list SHOULD come from tracked files plus untracked-but-not-ignored files; outside Git, `.gitignore` patterns are applied directly. | MUST |
| FR-SCN-05 | Built-in exclusions MUST apply: `.git/`, virtual environments (`.venv/`, `venv/`, `env/`), `node_modules/`, `__pycache__/`, `dist/`, `build/`, `.mypy_cache/`, `.pytest_cache/`, `.idea/`, `.vscode/`, coverage outputs, and lock files (lock files are read only by the dependency analyzer). | MUST |
| FR-SCN-06 | Sensitive files (§13.5) MUST be inventoried by name only; their content MUST never be read. | MUST |
| FR-SCN-07 | Binary files MUST be detected (null byte in first 8 KB or known binary extension) and recorded without content analysis. | MUST |
| FR-SCN-08 | For each text file: size, SHA-256, total lines, source lines, comment lines, blank lines, language, test-file flag and generated-file flag MUST be recorded. | MUST |
| FR-SCN-09 | Language detection MUST use an extension map, with shebang inspection for extensionless files. MVP languages with full metrics: Python. With line metrics and imports: JavaScript, TypeScript. With line metrics only: all other recognised languages (Java, C#, Go, Rust, C/C++, PHP, Ruby, SQL, HTML, CSS, Markdown, YAML, JSON, TOML, Shell, PowerShell). | MUST |
| FR-SCN-10 | Generated files SHOULD be detected by header markers ("auto-generated", "do not edit") and by path conventions (`migrations/` excluded from debt scoring but kept in the inventory). | SHOULD |
| FR-SCN-11 | Files larger than `auditor.max_file_bytes` (default 1 MB) MUST be inventoried and flagged but not parsed. | MUST |
| FR-SCN-12 | The scanner MUST build a folder tree with per-folder aggregates (files, LOC, dominant language) for the UI and reports. | MUST |
| FR-SCN-13 | The scan MUST abort cleanly with a clear message if the candidate count exceeds `auditor.max_files` (default 20,000), unless the user confirms an override. | MUST |

## 4.2 Architecture Analyzer

| ID | Requirement | Priority |
|---|---|---|
| FR-ARC-01 | **Module detection.** Python packages (folders with `__init__.py`), top-level Python modules, and JS/TS folders containing an `index` file or listed in `package.json` workspaces MUST be identified as modules. Each module records path, file count, LOC and public symbols (Python: names not starting with `_` at module level). | MUST |
| FR-ARC-02 | **Relationship detection.** Internal imports MUST be resolved to target modules, producing a directed module graph with edge weights (number of import statements). | MUST |
| FR-ARC-03 | **Cycle detection.** Strongly connected components in the module graph MUST be reported as architecture findings. | MUST |
| FR-ARC-04 | **Entry-point detection.** The analyzer MUST identify likely entry points: `if __name__ == "__main__"` blocks, console scripts in `pyproject.toml`, `main`/`bin`/`scripts` in `package.json`, framework markers (`streamlit run`, `FastAPI()`, `Flask(__name__)`, Django `manage.py`), Dockerfile `CMD`/`ENTRYPOINT`. | MUST |
| FR-ARC-05 | **Layer detection.** Each module MUST be assigned a layer using rules applied in order: (1) explicit mapping in user config; (2) name/path heuristics (`ui`, `pages`, `views`, `templates` → presentation; `api`, `routes`, `controllers` → interface; `services`, `agents`, `workflows`, `use_cases` → application; `models`, `domain`, `entities` → domain; `db`, `repositories`, `store`, `migrations`, `clients`, `adapters` → infrastructure; `tests` → test; `scripts`, `tools` → tooling); (3) graph position (modules with no internal dependents that import many others → composition/presentation); (4) otherwise `unclassified`. The rule that fired MUST be stored as evidence. | MUST |
| FR-ARC-06 | **Layer violations.** Imports that go "upward" (e.g. infrastructure importing presentation) MUST be reported as findings with the offending import lines. | MUST |
| FR-ARC-07 | **Design-pattern detection.** Candidate patterns MUST be detected deterministically with evidence and a confidence score: Plugin/registry (dynamic import + registry dict), Repository/DAO (classes wrapping DB access), Factory (functions/classes returning instances chosen by parameter), Singleton/cached accessor (`lru_cache` on zero-arg getter, module-level instance), Strategy (interchangeable classes sharing a base), Template Method (base class with abstract-like hook methods overridden by subclasses), Pipeline/Chain (ordered list of steps executed in a loop), Adapter/Client (classes wrapping external HTTP APIs), MVC/page-controller (framework-specific). The Architecture Agent MAY confirm, reject or rename candidates but MUST NOT invent patterns without evidence. | MUST |
| FR-ARC-08 | **Framework detection.** Frameworks MUST be detected from dependencies plus usage (Streamlit, FastAPI, Flask, Django, React, Next.js, Express, pytest, SQLAlchemy, Pydantic, etc.). | MUST |
| FR-ARC-09 | The analyzer MUST output an `ArchitectureFacts` document (JSON) containing modules, edges, layers, entry points, frameworks, cycles, violations and pattern candidates. This is the single source of truth for the Architecture Agent and Diagram Generator. | MUST |

## 4.3 Dependency Analyzer

| ID | Requirement | Priority |
|---|---|---|
| FR-DEP-01 | `requirements*.txt` MUST be parsed: package names normalised per PEP 503, version specifiers kept, `-r` includes followed (within the repo only), comments, `-e` and URL requirements recorded with `version_spec` noted as such. | MUST |
| FR-DEP-02 | `pyproject.toml` MUST be parsed for PEP 621 `[project] dependencies` and `optional-dependencies`, Poetry `[tool.poetry.dependencies]` / groups, and `[build-system] requires` (scope `build`). | MUST |
| FR-DEP-03 | `Pipfile` MUST be parsed for `[packages]` (runtime) and `[dev-packages]` (dev). `Pipfile.lock` MAY be used to fill `resolved_version`. | MUST |
| FR-DEP-04 | `package.json` MUST be parsed for `dependencies`, `devDependencies`, `peerDependencies`, `optionalDependencies`; workspaces noted. Lock files (`package-lock.json`) MAY fill `resolved_version`. | MUST |
| FR-DEP-05 | **Python imports** MUST be extracted with an AST parser (not regex), including relative imports, `from x import y`, and imports inside functions (flagged as `lazy`). `importlib.import_module("literal")` calls with literal arguments SHOULD be captured. | MUST |
| FR-DEP-06 | **JS/TS imports** MUST be extracted with pattern matching for `import ... from '...'`, `import('...')`, `require('...')` and `export ... from '...'`. Relative paths resolve to internal files; bare specifiers map to packages (scoped names kept intact). | MUST |
| FR-DEP-07 | Each import MUST be classified as **internal** (resolves to a repository file), **standard library** (Python: `sys.stdlib_module_names`; Node: built-in list), or **external**. | MUST |
| FR-DEP-08 | External imports MUST be mapped to declared packages, using a maintained import-name → distribution-name table for common mismatches (`yaml`→`pyyaml`, `dotenv`→`python-dotenv`, `PIL`→`pillow`, `sklearn`→`scikit-learn`, `cv2`→`opencv-python`, `bs4`→`beautifulsoup4`, etc.). | MUST |
| FR-DEP-09 | The analyzer MUST report **undeclared** dependencies (imported but not declared) and **unused** declarations (declared but never imported, excluding known plugin/CLI-only packages such as `pytest`, `streamlit` used via CLI, and build tools). | MUST |
| FR-DEP-10 | Unpinned runtime dependencies (no upper or exact bound) SHOULD be reported as low-severity findings in applications (not libraries). | SHOULD |

## 4.4 Technical Debt Evaluator

All rules have a stable `rule_id`, configurable thresholds, a severity mapping and a remediation template. Findings carry a **fingerprint** (hash of rule, relative path and normalised symbol or code snippet) so the same issue can be tracked across scans.

| Rule ID | Category | Detection | Default thresholds → severity |
|---|---|---|---|
| CX001 | complexity | Cyclomatic complexity per Python function (count of decision points: `if`, `elif`, `for`, `while`, `except`, `with`, boolean operators, comprehension conditions, `match` cases, + 1) | >10 low, >15 medium, >25 high, >40 critical |
| CX002 | complexity | Function length (statements / lines) | >60 lines medium, >120 high |
| CX003 | complexity | Nesting depth | >4 medium, >6 high |
| CX004 | complexity | Parameter count | >6 low, >9 medium |
| LF001 | large_file | Source file LOC | >500 low, >1000 medium, >2000 high |
| LF002 | large_file | Class size (methods) | >20 methods medium, >40 high |
| DU001 | duplication | Duplicate blocks: normalised windows of ≥ 8 consecutive source lines (whitespace collapsed, comments removed, string/number literals preserved) hashed and matched across files | each clone group: 2 occurrences low, 3–4 medium, ≥5 high; also escalates by block length |
| DU002 | duplication | Repository duplication ratio (duplicated lines / total SLOC) | >5% medium, >10% high (repository-level finding) |
| DOC001 | documentation | Python public module without module docstring | low |
| DOC002 | documentation | Public function/class without docstring | aggregated per file: coverage <50% medium, <20% high |
| DOC003 | documentation | Repository missing README, or README lacking setup/usage section | medium |
| DOC004 | documentation | No architecture or contributing documentation | low |
| DC001 | dead_code | Python module-level function/class never referenced anywhere in the repository by name (excluding `__all__` exports, entry points, test files, dunder names, decorators known to register: `@app.route`, `@pytest.fixture`, `@st.cache_*`, plugin dicts) | low, confidence 0.4–0.7 |
| DC002 | dead_code | Unused imports (name imported, never used in the module, not re-exported via `__all__`) | info, confidence 0.9 |
| DC003 | dead_code | Unreachable statements after `return`/`raise`/`continue`/`break` in the same block | low, confidence 0.95 |
| DC004 | dead_code | Large commented-out code blocks (≥ 5 consecutive comment lines that parse as code) | low |
| DP001 | dependency | Undeclared external import | medium |
| DP002 | dependency | Declared but unused dependency | low |
| ST001 | structure | Import cycle between modules | medium (high if cycle spans layers) |
| ST002 | structure | Layer violation | medium |
| TS001 | testing | No test files detected | high |
| TS002 | testing | Module with ≥ 300 SLOC and no test file referencing it by import | low |

**Health score.** A 0–100 score MUST be computed deterministically as `100 − Σ(category penalty)`, where each category's penalty is capped (complexity 25, duplication 20, documentation 15, dead code 10, dependency 10, structure 10, testing 10), and penalties are weighted by severity (info 0, low 0.5, medium 2, high 5, critical 10) normalised by repository size (per 1,000 SLOC). The formula, caps and weights MUST be shown in the report appendix so the score is explainable. Grades: A ≥ 85, B ≥ 70, C ≥ 55, D ≥ 40, F < 40.

**Hotspots.** The top 10 files by a composite of (max complexity × SLOC × findings count) MUST be listed. In 0.4, Git churn is added to this composite (§16).

## 4.5 Documentation Generator

| ID | Requirement |
|---|---|
| FR-DOC-01 | Generate `README.generated.md`: project name, one-paragraph purpose, features, tech stack, prerequisites, installation, configuration, usage, project structure, testing, and a "generated by" footer with scan ID and commit SHA. Setup commands MUST be derived from detected manifests and scripts (e.g. `pip install -r requirements.txt`, `npm install`, `streamlit run app.py`). They MUST NOT be invented. |
| FR-DOC-02 | Generate `ARCHITECTURE.md` per §10.1. |
| FR-DOC-03 | Generate `ONBOARDING.md` per §10.3, including a **reading order** of 5–12 files computed from entry points and graph centrality, each with a one-line reason. |
| FR-DOC-04 | Generate `TECH_DEBT.md` per §10.2. |
| FR-DOC-05 | Generate `EXECUTIVE_SUMMARY.md` per §10.4. |
| FR-DOC-06 | Documents MUST be assembled from Jinja2 templates in `prompts/auditor/templates/`. Deterministic sections (tables, metrics, file lists) are rendered directly from data; narrative sections are filled by agents. Templates MUST be editable without code changes. |
| FR-DOC-07 | Every document MUST start with a metadata block: repository, commit, scan date, auditor version, models used, review status. |
| FR-DOC-08 | The generated README MUST be named `README.generated.md` so it can never be confused with or overwrite the real README. |
| FR-DOC-09 | When a narrative section cannot be produced (model offline or failed), the section MUST contain a visible notice ("AI narrative unavailable for this run: <reason>"). Placeholder text from the LLM client's offline mode MUST NOT be published as content. |

## 4.6 Diagram Generator

| ID | Requirement |
|---|---|
| FR-DGM-01 | Generate four Mermaid diagrams per §11: system, module, dependency, flow. |
| FR-DGM-02 | Diagram structure (nodes, edges) MUST be generated deterministically from `ArchitectureFacts`. The LLM MAY supply labels, groupings and the flow narrative, but MUST NOT add nodes or edges that are not in the facts. |
| FR-DGM-03 | Node identifiers MUST be sanitised (`[A-Za-z0-9_]`, prefixed to avoid reserved words such as `end`), and labels MUST be quoted. |
| FR-DGM-04 | Diagrams MUST respect size limits (§11.6) by collapsing to package level and listing omitted items in a note. |
| FR-DGM-05 | Every diagram MUST pass a syntax validation step before publishing (§11.7). An invalid diagram falls back to the simpler deterministic version. |
| FR-DGM-06 | Diagrams MUST render in the Streamlit UI offline (bundled Mermaid library, §9.3) and be embedded in the Markdown reports as fenced `mermaid` blocks, which GitHub and VS Code render natively. |

---

# 5 Non-Functional Requirements

Reference hardware for all targets: AMD Ryzen desktop, 31 GB RAM, AMD Radeon RX 7800 XT (16 GB VRAM), NVMe SSD, Windows 11, Ollama 0.40 and LM Studio running locally.

## 5.1 Performance

| ID | Target |
|---|---|
| NFR-PERF-01 | Deterministic phases (scan + analyze) for a 5,000-file / 500k-LOC repository MUST complete in ≤ 90 seconds; for a 500-file repository in ≤ 10 seconds. |
| NFR-PERF-02 | A Standard audit of a 500-file repository SHOULD complete end-to-end in ≤ 15 minutes with the default routing, dominated by LLM time. |
| NFR-PERF-03 | The UI MUST remain responsive during an audit; page interactions MUST NOT block on the job (background thread + polling). |
| NFR-PERF-04 | Peak process memory (excluding model servers) MUST stay ≤ 1.5 GB for the 5,000-file case. Files MUST be streamed and not all held in memory. |
| NFR-PERF-05 | The total number of LLM calls MUST be bounded: at most one call per module for summaries (modules beyond `auditor.max_module_summaries`, default 40, are summarised in grouped batches), plus a fixed number for synthesis, documents and review. Expected for Standard: 15–60 calls. |
| NFR-PERF-06 | Model switches MUST be minimised by grouping all calls for one model into a contiguous phase (§12.4), to avoid repeated loading of models into VRAM. |
| NFR-PERF-07 | Bulk file reading SHOULD use the native read-only source; MCP calls are used for targeted reads (§7.2) because per-call JSON-RPC overhead makes MCP unsuitable for reading tens of thousands of files. |

## 5.2 Reliability

- NFR-REL-01: A failure in any single file, analyzer rule, agent or report MUST NOT abort the audit. The run completes with status `partial` and itemised warnings.
- NFR-REL-02: Every phase MUST persist its results before the next phase starts, so a crash loses at most the current phase. A failed run can be **resumed** from the last completed phase (0.3: deterministic phases are re-run; LLM phases resume from stored agent outputs).
- NFR-REL-03: Deterministic results MUST be reproducible: two scans of the same commit with the same configuration produce identical metrics, findings and fingerprints.
- NFR-REL-04: LLM calls MUST use timeouts (default 180 s) and at most two retries with backoff for transient errors.
- NFR-REL-05: The database MUST use WAL journal mode with a 5-second busy timeout so the background writer and UI readers do not block each other.

## 5.3 Scalability

- Designed for single-user, single-machine use; one audit runs at a time (a second request is queued).
- Repository size limits: 20,000 files and 2 GB of scanned text by default, configurable.
- Database growth: roughly 1 KB per file row plus findings. 100 audits of 5,000-file repositories ≈ 0.5–1 GB; a retention setting (`auditor.keep_scans_per_repo`, default 20) prunes older scan detail while keeping summary rows and reports.
- Context scaling: map-reduce summarisation (§6.3) keeps every LLM call within the configured context window regardless of repository size.

## 5.4 Error handling

Covered in §14. Summary: classify every error with a code, degrade per component, surface clear messages in the UI, and log full details to `logs/errors.log` with the scan ID.

## 5.5 Extensibility

- **Analyzer plugins.** Each language analyzer and each debt rule implements a documented interface (inputs: file record + parsed content; outputs: metrics and findings) and is registered in a registry similar to `projects.discover_projects()`. New languages and rules are added without changing the pipeline.
- **Report templates** are Jinja2 files; new report types are added by template + registry entry.
- **Model routing** is configuration-driven (§12).
- **Repository sources** sit behind one interface (`RepositorySource`: list files, read file, git metadata), with implementations for native read-only access and MCP. Future sources (remote Git clone into a sandbox, archive upload) plug in the same way.

## 5.6 Maintainability and observability

- Code follows existing project conventions: module docstrings, type hints, pydantic models in `core_kit/models.py` or a module-local `models.py`, and logging through `core_kit.logger.get_logger`.
- Every audit writes structured progress events to `audit_history`, and agent activity to `logs/agents.log`.
- Test coverage target for `modules/codebase_auditor`: ≥ 80% line coverage on deterministic code.

---

# 6 Agent Architecture

## 6.1 Design overview

The auditor uses a **sequential five-agent pipeline**, the same orchestration style as the existing Research Factory (`agents/orchestrator.py`). The difference is that its agents exchange **typed, validated JSON documents** rather than free text, and they operate on deterministic facts produced in the Analyze phase.

```mermaid
flowchart LR
    F[("ScanFacts + ArchitectureFacts + DebtFindings")]
    R["1 Research Agent"] --> P["2 Repository Agent"] --> A["3 Architecture Agent"] --> D["4 Documentation Agent"] --> V["5 Review Agent"]
    F --> R
    F --> P
    F --> A
    F --> D
    F --> V
    V -. "one revision request" .-> D
```

Implementation location: `agents/auditor/` with one module per agent and `agents/auditor/orchestrator.py` (`AuditOrchestrator`). Agents subclass `agents.base.BaseAgent` and extend it with:

- `input_model` / `output_model`: pydantic classes that define the contract.
- `run_structured(input) -> output`: builds the prompt, calls the routed model with structured-output mode where the provider supports it, parses and validates. On validation failure it sends one **repair prompt** with the validation errors, then fails the agent.
- Prompt files in `prompts/auditor/<agent>.md`, versioned via a `prompt_version` header that is stored with every generated report.

**Why agents do not call MCP tools themselves in 0.3.** Tool-calling reliability varies widely across local models: Llama 3.1 supports tool calls, while Phi-4 and small Gemma models are less consistent. To keep runs reproducible, the orchestrator performs all repository access deterministically and passes curated excerpts into prompts. Agent-driven tool use (the agent asks for a file through MCP) is planned for 0.4 behind a feature flag (§16).

**Context budget rule.** Each agent call receives at most `context_tokens × 0.6` tokens of input (estimated at 4 characters per token), leaving room for instructions and output. Inputs are trimmed by priority: facts first, then summaries, then code excerpts.

## 6.2 Agent 1: Research Agent

**Purpose.** Establish *what this project is meant to be*: its stated purpose and the claims its own documentation makes. Later agents can then compare intent with reality.

| Aspect | Definition |
|---|---|
| Inputs | Repository name and metadata; README and `docs/` Markdown files (first 12k characters, headings preserved); manifest descriptions (`pyproject` `description`, `package.json` `description`, `keywords`); top-level folder tree (depth 2); detected frameworks; optional user context note. |
| Outputs | `ProjectContext` JSON: `purpose` (≤ 80 words), `domain`, `intended_users`, `stated_stack[]`, `stated_architecture_claims[]` (each claim with the source file), `setup_instructions_found` (bool + source), `documentation_quality` (none / minimal / adequate / good, with reason), `open_questions[]`. |
| Responsibilities | Summarise intent; extract verifiable claims from existing docs ("uses PostgreSQL", "microservices", "plugin architecture") for the Architecture and Review agents to confirm or contradict; flag missing or contradictory documentation. |
| Model | Fast tier (§12.3). |
| Failure conditions | No README and no docs → succeeds with low-confidence context derived from manifests and the folder tree, `documentation_quality = none`. Invalid JSON after repair → agent marked failed; downstream agents proceed with `ProjectContext = null`, and reports state that intent could not be determined. Model offline → same as failure. |

## 6.3 Agent 2: Repository Agent

**Purpose.** Produce **module-level and repository-level summaries** using a map-reduce strategy.

| Aspect | Definition |
|---|---|
| Inputs | Per module: file list with metrics, public symbols, docstrings, imports in/out, and code excerpts (module docstring, signatures of public functions/classes, first 40 lines of the largest files), capped to the budget. Plus `ProjectContext`. |
| Outputs | `ModuleSummary[]` (per module: `responsibility` ≤ 60 words, `key_files[]`, `key_symbols[]`, `collaborators[]` (must be modules from the facts), `notes`), and `RepositorySummary`: `overview` (≤ 200 words), `tech_stack[]`, `main_capabilities[]`, `how_it_runs` (derived from entry points). |
| Responsibilities | **Map:** one call per module (or per batch of small modules) to describe what it does. **Reduce:** one call to combine module summaries into the repository summary. Respect the rule that collaborators and file names must come from the facts. |
| Model | Fast tier for map; Reasoning tier for reduce. |
| Failure conditions | Individual map call fails or times out → that module gets `summary_status = 'unavailable'` and a deterministic fallback summary (file count, top symbols, docstring if present); the run continues. More than 50% of map calls fail → the agent is marked degraded and the reduce step uses only deterministic data. Reduce fails → `RepositorySummary` is built from the template using deterministic facts only. |

## 6.4 Agent 3: Architecture Agent

**Purpose.** Turn `ArchitectureFacts` and module summaries into a coherent **architecture model** and narrative.

| Aspect | Definition |
|---|---|
| Inputs | `ArchitectureFacts` (modules, weighted edges, layers with rule evidence, entry points, frameworks, cycles, violations, pattern candidates with evidence), `ModuleSummary[]`, `RepositorySummary`, `ProjectContext.stated_architecture_claims`. |
| Outputs | `ArchitectureModel` JSON: `style` (e.g. layered monolith, modular monolith, plugin-based, client-server, pipeline) with justification; `components[]` (name, modules[], layer, responsibility); `layer_overrides[]` (module, new layer, reason; applied only if the module exists); `patterns[]` (confirmed candidates with explanation; rejected candidates with reason); `data_flows[]` (ordered steps referencing components; used for the flow diagram); `claims_check[]` (each documented claim marked confirmed / contradicted / unverifiable, with evidence); `risks[]` (architecture-level concerns tied to findings). |
| Responsibilities | Group modules into 3–9 components for the system diagram; name and explain them; confirm patterns only where evidence exists; describe the primary runtime flow from an entry point; reconcile documented intent with actual structure. |
| Model | Reasoning tier (§12.3). |
| Failure conditions | Output references a module, file or edge not in the facts → those items are dropped and logged as hallucination events (counted in review metrics); if more than 30% of references are invalid, one repair attempt is made, then a deterministic fallback model is used (components = top-level packages, layers from heuristics, no narrative). Model offline → deterministic fallback model. |

## 6.5 Agent 4: Documentation Agent

**Purpose.** Write the narrative sections of each document, filling the Jinja2 templates.

| Aspect | Definition |
|---|---|
| Inputs | All upstream outputs plus debt findings (top 25 by severity, grouped), metrics, dependency summary, reading-order list, and the template's list of narrative slots with per-slot instructions and word limits. |
| Outputs | `DocumentDraft` per report type: a map of `slot_name → markdown text`, plus `assumptions[]` (statements the agent could not verify). The renderer merges slots into templates. |
| Responsibilities | Write clear, audience-appropriate prose (developer tone for Architecture/Onboarding, plain business language for the Executive Summary); refer only to real paths and names; keep numbers identical to the facts (numbers are injected as template variables, and the agent is instructed to reference them, not restate them); produce remediation guidance for the top debt themes. |
| Model | Writing tier (§12.3). One call per document (5 calls), with up to 1 revision call per document triggered by review. |
| Failure conditions | A document's call fails → the document is rendered with deterministic sections and "AI narrative unavailable" notices (FR-DOC-09). Slot over the word limit → truncated at a sentence boundary and flagged. Output contains the offline marker or reasoning tags → stripped or rejected. |

## 6.6 Agent 5: Review Agent

**Purpose.** Quality gate: **verify** documents against facts, score them, and request at most one targeted revision.

The review has two layers:

1. **Deterministic checks** (always run, no model needed):
   - Every file path in backticks or links exists in the scan inventory.
   - Every module or component name exists in `ArchitectureFacts` / `ArchitectureModel`.
   - Every number in narrative text that matches a metric name in the same sentence matches the metric within rounding.
   - Mermaid blocks pass syntax validation (§11.7).
   - Required headings for the report type are present; no empty sections; no offline markers; no `<think>` tags.
   - Setup commands reference files that exist (e.g. `requirements.txt`).
2. **LLM review** (Reasoning tier): checks clarity, internal consistency, contradictions between documents, tone for the audience, and unsupported claims. It returns `ReviewResult`: per document `score` (0–10), `issues[]` (severity, location, description, suggested fix), `revision_request` (slot names + instructions) or `approve`.

| Aspect | Definition |
|---|---|
| Inputs | All `DocumentDraft`s rendered to Markdown, facts, and the deterministic check results. |
| Outputs | `ReviewResult` per document; `review/review_report.md`; updated `generated_reports.review_status` (`approved` if score ≥ 7 and no blocking issues; `reviewed` otherwise); review metrics (hallucination count, fixes applied). |
| Responsibilities | Catch factual errors before publication; trigger one revision round for documents scoring < 7 or with blocking issues; auto-fix deterministic issues where safe (remove invalid paths, replace numbers with fact values). |
| Model | Reasoning tier. |
| Failure conditions | LLM review fails → deterministic checks alone decide status (`reviewed` with note "LLM review unavailable"). A revised document scores lower than the original → keep the original. Blocking deterministic failures that cannot be auto-fixed → the document is published with status `rejected` and a banner listing the problems; it is never silently dropped. |

## 6.7 Orchestration rules

- `AuditOrchestrator` records one `agent_runs` row (pipeline `codebase_auditor`) linked from `scans.agent_run_id`, reusing the existing table, and writes each agent's validated output to `outputs/.../data/agents/<agent>.json` for resumability.
- Phase transitions update `scans.status` and append to `audit_history`.
- Cancellation: the orchestrator checks a cancel flag (`scans.cancel_requested`) between calls and stops with status `cancelled`.
- Quick profile skips agents entirely; documents are produced from deterministic templates only.

---

# 7 MCP Architecture

## 7.1 Role of MCP in the auditor

The Model Context Protocol standardises how AI applications access tools and data. In this module MCP serves three purposes:

1. **Least-privilege access layer.** Repository access goes through servers whose capabilities are explicitly allowlisted, which documents and enforces the read-only contract.
2. **Interoperability.** The same servers and audit database can be used by other MCP clients (Claude Desktop, VS Code agents, Copilot Studio via connectors), so the auditor's data becomes part of a wider AI toolchain.
3. **Portfolio demonstration.** A working, security-conscious MCP client integration is a skill in demand.

The platform already contains an MCP server registry and health audit (`mcp_servers` table, current `streamlit_pages/mcp_auditor.py`). This module reuses that registry. See Appendix A for how the existing page is reorganised.

## 7.2 MCP client layer

A new `core_kit/mcp_client.py` provides `MCPClientManager`:

- Uses the official MCP Python SDK (`mcp` package, added to `requirements.txt`) with the **stdio** transport.
- Reads server definitions from the `mcp_servers` table, falling back to `config.yaml` `mcp.servers`.
- Starts servers lazily for an audit and shuts them down at the end of the audit, with a startup timeout of 20 s.
- Performs `initialize` and `tools/list`, then **intersects the advertised tools with an allowlist** per server role. Any tool not on the allowlist is never called, even if the server offers it. This is enforced in the client, not delegated to server configuration.
- Every call is logged (tool, arguments with paths relativised, duration, result size) to `audit_history` at debug level and to `logs/application.log`.
- Exposes `RepositorySource` implementations (`MCPRepositorySource`, `NativeRepositorySource`) with the same interface. The orchestrator selects per operation according to `auditor.source_mode`: `hybrid` (default), `mcp`, or `native`.

**Hybrid mode (default)** uses the native read-only source for bulk enumeration and reading (performance, NFR-PERF-07). It uses MCP for Git metadata, targeted file reads requested during agent context building, and a verification pass that cross-checks native results against MCP for a 2% random sample of files (size and hash must match). It falls back to native access with a warning if an MCP server is unavailable.

## 7.3 Filesystem MCP

| Item | Specification |
|---|---|
| Server | Reference Filesystem server `@modelcontextprotocol/server-filesystem` (Node.js, launched with `npx -y`) |
| Prerequisite | Node.js LTS installed; documented in the Settings view with a status check |
| Launch | Started per audit with exactly one allowed directory argument: the repository root being audited (never the parent `allowed_roots`) |
| Allowed tools (read-only) | `list_directory`, `directory_tree`, `read_text_file` (or `read_file` on older server versions), `read_multiple_files`, `get_file_info`, `search_files`, `list_allowed_directories` |
| Denied tools | `write_file`, `edit_file`, `create_directory`, `move_file`, and any other tool not listed above |
| Used for | Targeted reads of files chosen for agent context (README, entry points, key files); directory tree for the UI preview; sample verification of native reads |
| Limits | Max 1 MB per read; max 200 MCP reads per audit (Standard), 600 (Deep) |
| Failure handling | Startup failure or timeout → `MCP-001`, fall back to native; tool error → retry once, then native for that file |

## 7.4 Git MCP

| Item | Specification |
|---|---|
| Server | Reference Git server `mcp-server-git` (Python, launched with `uvx mcp-server-git --repository <root>` or `python -m mcp_server_git`) |
| Prerequisite | Git on PATH; `uv` or the package installed in the platform virtual environment |
| Allowed tools (read-only) | `git_status`, `git_log`, `git_show`, `git_diff` (read-only comparison), `git_branch` (list mode only) |
| Denied tools | `git_add`, `git_commit`, `git_reset`, `git_checkout`, `git_create_branch`, `git_init`, and any other mutating tool |
| Used for | Current branch, HEAD SHA, dirty state (`git_status`), recent history (last 50 commits: author count, last-change dates, conventional-commit usage) for the Executive Summary and onboarding "recent activity" section. In 0.4: churn per file for hotspot scoring. |
| Native fallback | Read-only `git` CLI subprocess with an allowlist of subcommands (`rev-parse`, `status --porcelain`, `log`, `ls-files`, `show --stat`, `branch --show-current`, `remote get-url`) and `GIT_OPTIONAL_LOCKS=0` set so status does not write the index |
| Privacy | Author names and emails are aggregated (counts only) and never written to reports unless `auditor.include_authors = true` |

## 7.5 SQLite MCP

| Item | Specification |
|---|---|
| Role | **Outbound interoperability, not internal storage.** The auditor itself writes to SQLite through `core_kit.sqlite_store.SQLiteStore`. A SQLite MCP server lets *external* MCP clients query audit results. |
| Server | A community SQLite MCP server (the original reference server is archived). The chosen server MUST support a read-only mode or be pointed at a read-only copy. |
| Exposure model | The platform publishes a **snapshot**: after each audit it writes a read-only copy `database/exports/audit_readonly.db` containing only the seven auditor tables (no other platform data). The SQLite MCP server is configured against this snapshot only. |
| Allowed operations | `list_tables`, `describe_table`, `read_query` (SELECT only) |
| Denied operations | `write_query`, `create_table`, any DDL/DML |
| Version | Documented and snapshot export implemented in 0.3; turnkey configuration snippets for Claude Desktop / VS Code in 0.4 |

## 7.6 Future MCP integrations

| Integration | Purpose | Target |
|---|---|---|
| **Auditor MCP server** (the platform exposes its own server) | Tools such as `audit_repository`, `get_findings`, `get_architecture`, `get_report`, so Claude, Copilot or other agents can request audits and query results | 1.0 |
| GitHub / GitLab MCP | Read PR metadata and issues to correlate debt with defect reports; publish docs as a PR (opt-in, write scope isolated) | 1.0 |
| Memory / knowledge-graph MCP | Persist architecture knowledge across audits for Q&A | 0.4 |
| Browser/fetch MCP | Disabled by default. Only for fetching public package metadata (licences, latest versions) when the user explicitly allows network access | 0.4+ (opt-in) |
| Power Automate / Copilot Studio connectors | Trigger audits and distribute Executive Summaries through existing Power Platform documentation (`docs/power_platform`) | 1.0 |

---

# 8 Database Design

## 8.1 Conventions

- The tables are added by migration `database/migrations/0002_codebase_auditor.sql`, applied by `scripts/update.py`. **Change required:** app bootstrap MUST also apply pending migrations at startup, reusing `apply_migrations()` from `scripts/update.py` (moved to `core_kit/migrations.py`), so users never run a manual step.
- Timestamps are ISO-8601 TEXT in UTC via `datetime('now')`, consistent with the existing schema.
- JSON payloads are stored as TEXT and MUST be valid JSON (`CHECK (json_valid(col))`).
- Foreign keys are enforced (`PRAGMA foreign_keys = ON`, already set by `SQLiteStore.connect`).
- `SQLiteStore` MUST be extended to set `PRAGMA journal_mode = WAL` once and `PRAGMA busy_timeout = 5000` per connection.
- Existing tables reused: `agent_runs` (LLM pipeline run log), `audit_log` (platform-wide activity feed: one summary line per audit), `mcp_servers` (MCP registry).

## 8.2 Entity relationships

```mermaid
erDiagram
    repositories ||--o{ scans : "has"
    repositories ||--o{ audit_history : "logs"
    scans ||--o{ files : "inventories"
    scans ||--o{ dependencies : "records"
    scans ||--o{ technical_debt : "finds"
    scans ||--o{ generated_reports : "produces"
    scans ||--o{ audit_history : "logs"
    files ||--o{ technical_debt : "located in"
    files ||--o{ dependencies : "declares or imports"
    agent_runs ||--o| scans : "LLM run"
```

## 8.3 Table: repositories

```sql
CREATE TABLE IF NOT EXISTS repositories (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    name             TEXT    NOT NULL,
    slug             TEXT    NOT NULL UNIQUE,
    root_path        TEXT    NOT NULL UNIQUE,          -- canonical real path
    vcs              TEXT    NOT NULL DEFAULT 'git'
                     CHECK (vcs IN ('git', 'none')),
    default_branch   TEXT,
    remote_url       TEXT,                              -- credentials stripped
    primary_language TEXT,
    description      TEXT    NOT NULL DEFAULT '',
    user_context     TEXT    NOT NULL DEFAULT '',       -- optional notes given to agents
    exclusions_json  TEXT    NOT NULL DEFAULT '[]'
                     CHECK (json_valid(exclusions_json)),
    layer_map_json   TEXT    NOT NULL DEFAULT '{}'      -- explicit module -> layer overrides
                     CHECK (json_valid(layer_map_json)),
    is_active        INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    last_scanned_at  TEXT,
    last_health      REAL,
    created_at       TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at       TEXT    NOT NULL DEFAULT (datetime('now'))
);
```

## 8.4 Table: scans

```sql
CREATE TABLE IF NOT EXISTS scans (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    repository_id        INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    profile              TEXT    NOT NULL DEFAULT 'standard'
                         CHECK (profile IN ('quick', 'standard', 'deep')),
    status               TEXT    NOT NULL DEFAULT 'queued'
                         CHECK (status IN ('queued', 'preflight', 'scanning', 'analyzing',
                                           'interpreting', 'generating', 'reviewing',
                                           'publishing', 'completed', 'partial',
                                           'failed', 'cancelled')),
    current_phase_detail TEXT    NOT NULL DEFAULT '',
    progress             REAL    NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 1),
    cancel_requested     INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    trigger              TEXT    NOT NULL DEFAULT 'manual'
                         CHECK (trigger IN ('manual', 'scheduled', 'api')),
    branch               TEXT,
    commit_sha           TEXT,
    is_dirty             INTEGER CHECK (is_dirty IN (0, 1)),
    source_mode          TEXT    NOT NULL DEFAULT 'hybrid'
                         CHECK (source_mode IN ('hybrid', 'mcp', 'native')),
    config_json          TEXT    NOT NULL DEFAULT '{}' CHECK (json_valid(config_json)),
    model_routing_json   TEXT    NOT NULL DEFAULT '{}' CHECK (json_valid(model_routing_json)),
    file_count           INTEGER NOT NULL DEFAULT 0,
    excluded_count       INTEGER NOT NULL DEFAULT 0,
    total_bytes          INTEGER NOT NULL DEFAULT 0,
    total_loc            INTEGER NOT NULL DEFAULT 0,
    total_sloc           INTEGER NOT NULL DEFAULT 0,
    language_stats_json  TEXT    NOT NULL DEFAULT '{}' CHECK (json_valid(language_stats_json)),
    metrics_json         TEXT    NOT NULL DEFAULT '{}' CHECK (json_valid(metrics_json)),
    health_score         REAL    CHECK (health_score BETWEEN 0 AND 100),
    health_grade         TEXT    CHECK (health_grade IN ('A', 'B', 'C', 'D', 'F')),
    warning_count        INTEGER NOT NULL DEFAULT 0,
    llm_calls            INTEGER NOT NULL DEFAULT 0,
    hallucinations_blocked INTEGER NOT NULL DEFAULT 0,
    output_dir           TEXT,
    agent_run_id         INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
    error_code           TEXT,
    error_message        TEXT,
    started_at           TEXT,
    finished_at          TEXT,
    duration_ms          INTEGER,
    created_at           TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_scans_repo_created ON scans (repository_id, created_at);
CREATE INDEX IF NOT EXISTS idx_scans_status       ON scans (status);
```

## 8.5 Table: files

```sql
CREATE TABLE IF NOT EXISTS files (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id             INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    rel_path            TEXT    NOT NULL,              -- POSIX separators, relative to root
    module_name         TEXT,                          -- dotted module / package path
    language            TEXT    NOT NULL DEFAULT 'unknown',
    extension           TEXT    NOT NULL DEFAULT '',
    layer               TEXT    NOT NULL DEFAULT 'unclassified',
    layer_rule          TEXT,                          -- evidence: which rule assigned the layer
    size_bytes          INTEGER NOT NULL DEFAULT 0,
    sha256              TEXT,
    encoding            TEXT,
    loc                 INTEGER NOT NULL DEFAULT 0,
    sloc                INTEGER NOT NULL DEFAULT 0,
    comment_lines       INTEGER NOT NULL DEFAULT 0,
    blank_lines         INTEGER NOT NULL DEFAULT 0,
    function_count      INTEGER NOT NULL DEFAULT 0,
    class_count         INTEGER NOT NULL DEFAULT 0,
    max_complexity      INTEGER,
    avg_complexity      REAL,
    docstring_coverage  REAL    CHECK (docstring_coverage BETWEEN 0 AND 1),
    is_binary           INTEGER NOT NULL DEFAULT 0 CHECK (is_binary IN (0, 1)),
    is_test             INTEGER NOT NULL DEFAULT 0 CHECK (is_test IN (0, 1)),
    is_generated        INTEGER NOT NULL DEFAULT 0 CHECK (is_generated IN (0, 1)),
    is_entry_point      INTEGER NOT NULL DEFAULT 0 CHECK (is_entry_point IN (0, 1)),
    is_sensitive        INTEGER NOT NULL DEFAULT 0 CHECK (is_sensitive IN (0, 1)),
    is_excluded         INTEGER NOT NULL DEFAULT 0 CHECK (is_excluded IN (0, 1)),
    exclusion_reason    TEXT,
    parse_status        TEXT    NOT NULL DEFAULT 'ok'
                        CHECK (parse_status IN ('ok', 'skipped', 'too_large',
                                                'decode_error', 'syntax_error', 'permission_denied')),
    hotspot_score       REAL    NOT NULL DEFAULT 0,
    summary             TEXT,                          -- AI summary (key files only)
    UNIQUE (scan_id, rel_path)
);
CREATE INDEX IF NOT EXISTS idx_files_scan_lang    ON files (scan_id, language);
CREATE INDEX IF NOT EXISTS idx_files_scan_hotspot ON files (scan_id, hotspot_score DESC);
```

## 8.6 Table: dependencies

```sql
CREATE TABLE IF NOT EXISTS dependencies (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id          INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    kind             TEXT    NOT NULL
                     CHECK (kind IN ('declared', 'import_external', 'import_internal', 'import_stdlib')),
    ecosystem        TEXT    NOT NULL DEFAULT 'unknown'
                     CHECK (ecosystem IN ('pypi', 'npm', 'stdlib', 'internal', 'unknown')),
    name             TEXT    NOT NULL,                 -- normalised package or module name
    import_name      TEXT,                             -- as written in code, if an import
    version_spec     TEXT,
    resolved_version TEXT,                             -- from lock files when available
    scope            TEXT    NOT NULL DEFAULT 'runtime'
                     CHECK (scope IN ('runtime', 'dev', 'optional', 'peer', 'build', 'test')),
    manifest_path    TEXT,                             -- for declared dependencies
    source_file_id   INTEGER REFERENCES files(id) ON DELETE CASCADE,   -- importing file
    target_file_id   INTEGER REFERENCES files(id) ON DELETE SET NULL,  -- internal target
    source_module    TEXT,
    target_module    TEXT,
    line_number      INTEGER,
    is_lazy          INTEGER NOT NULL DEFAULT 0 CHECK (is_lazy IN (0, 1)),
    is_declared      INTEGER CHECK (is_declared IN (0, 1)),   -- external imports: declared?
    is_used          INTEGER CHECK (is_used IN (0, 1))        -- declarations: imported anywhere?
);
CREATE INDEX IF NOT EXISTS idx_deps_scan_kind   ON dependencies (scan_id, kind);
CREATE INDEX IF NOT EXISTS idx_deps_scan_module ON dependencies (scan_id, source_module, target_module);
```

## 8.7 Table: technical_debt

```sql
CREATE TABLE IF NOT EXISTS technical_debt (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id        INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    file_id        INTEGER REFERENCES files(id) ON DELETE CASCADE,   -- NULL = repository-level
    rule_id        TEXT    NOT NULL,                                 -- e.g. CX001
    category       TEXT    NOT NULL
                   CHECK (category IN ('complexity', 'large_file', 'duplication', 'documentation',
                                       'dead_code', 'dependency', 'structure', 'testing')),
    severity       TEXT    NOT NULL
                   CHECK (severity IN ('info', 'low', 'medium', 'high', 'critical')),
    title          TEXT    NOT NULL,
    description    TEXT    NOT NULL DEFAULT '',
    symbol         TEXT,                                             -- function/class if applicable
    line_start     INTEGER,
    line_end       INTEGER,
    metric_value   REAL,
    threshold      REAL,
    confidence     REAL    NOT NULL DEFAULT 1.0 CHECK (confidence BETWEEN 0 AND 1),
    evidence_json  TEXT    NOT NULL DEFAULT '{}' CHECK (json_valid(evidence_json)),
    remediation    TEXT    NOT NULL DEFAULT '',
    effort         TEXT    CHECK (effort IN ('xs', 's', 'm', 'l', 'xl')),
    fingerprint    TEXT    NOT NULL,                                 -- stable across scans
    status         TEXT    NOT NULL DEFAULT 'open'
                   CHECK (status IN ('open', 'acknowledged', 'ignored', 'resolved')),
    first_seen_scan_id INTEGER REFERENCES scans(id) ON DELETE SET NULL,
    ai_commentary  TEXT,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_debt_scan_sev  ON technical_debt (scan_id, severity);
CREATE INDEX IF NOT EXISTS idx_debt_scan_cat  ON technical_debt (scan_id, category);
CREATE INDEX IF NOT EXISTS idx_debt_fp        ON technical_debt (fingerprint);
```

When a user marks a finding `ignored` or `acknowledged`, the status is carried forward to later scans with the same fingerprint.

## 8.8 Table: generated_reports

```sql
CREATE TABLE IF NOT EXISTS generated_reports (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id         INTEGER NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    report_type     TEXT    NOT NULL
                    CHECK (report_type IN ('readme', 'architecture', 'onboarding', 'tech_debt',
                                           'executive_summary', 'diagram', 'data_export',
                                           'review', 'bundle')),
    title           TEXT    NOT NULL,
    format          TEXT    NOT NULL
                    CHECK (format IN ('markdown', 'mermaid', 'json', 'zip')),
    file_path       TEXT    NOT NULL,
    byte_size       INTEGER NOT NULL DEFAULT 0,
    content_sha256  TEXT,
    template_name   TEXT,
    prompt_version  TEXT,
    provider        TEXT,
    model           TEXT,
    narrative_status TEXT   NOT NULL DEFAULT 'complete'
                    CHECK (narrative_status IN ('complete', 'partial', 'unavailable', 'not_applicable')),
    review_status   TEXT    NOT NULL DEFAULT 'draft'
                    CHECK (review_status IN ('draft', 'reviewed', 'approved', 'rejected')),
    review_score    REAL    CHECK (review_score BETWEEN 0 AND 10),
    review_notes    TEXT,
    download_count  INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_reports_scan_type ON generated_reports (scan_id, report_type);
```

## 8.9 Table: audit_history

```sql
CREATE TABLE IF NOT EXISTS audit_history (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    repository_id  INTEGER REFERENCES repositories(id) ON DELETE CASCADE,
    scan_id        INTEGER REFERENCES scans(id) ON DELETE CASCADE,
    event_type     TEXT    NOT NULL,      -- see event catalogue below
    level          TEXT    NOT NULL DEFAULT 'info'
                   CHECK (level IN ('debug', 'info', 'warning', 'error')),
    phase          TEXT,
    agent          TEXT,
    actor          TEXT    NOT NULL DEFAULT 'system',
    message        TEXT    NOT NULL,
    error_code     TEXT,
    details_json   TEXT    NOT NULL DEFAULT '{}' CHECK (json_valid(details_json)),
    created_at     TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_history_scan ON audit_history (scan_id, id);
CREATE INDEX IF NOT EXISTS idx_history_repo ON audit_history (repository_id, created_at);
```

**Event catalogue:** `repository.registered`, `repository.updated`, `scan.queued`, `scan.started`, `phase.started`, `phase.completed`, `file.skipped`, `mcp.server_started`, `mcp.tool_called`, `mcp.fallback`, `agent.started`, `agent.completed`, `agent.failed`, `agent.repaired`, `review.hallucination_blocked`, `report.generated`, `report.downloaded`, `finding.status_changed`, `scan.completed`, `scan.failed`, `scan.cancelled`, `settings.changed`.

## 8.10 Retention

After a successful scan, scans beyond `keep_scans_per_repo` for that repository have their `files` and `dependencies` rows deleted. Their `scans`, `technical_debt` (for trends), `generated_reports` and `audit_history` rows are kept. A `VACUUM` is offered in Settings.

---

# 9 Streamlit User Interface

## 9.1 Navigation model

The global sidebar gets one entry, **🔎 Codebase Auditor**. It replaces the label of the existing `mcp_auditor` page; the page module stays `streamlit_pages/mcp_auditor.py`. Inside the page, a horizontal view selector (`st.segmented_control` with fallback to a horizontal `st.radio`, key `auditor_view`) switches between seven views. Only the selected view renders, which avoids the cost of `st.tabs` executing every tab. The dashboard launcher's "Open" button for this plugin lands on the Dashboard view.

Long-running audits run in a background thread started by the job runner. The UI polls `scans` and `audit_history` using `st.fragment(run_every="2s")`, which requires raising the Streamlit minimum version to 1.37. Users can leave the page and return.

## 9.2 Wireframes

### View 1: Dashboard

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ 🔎 Codebase Auditor                                                          │
│ [Dashboard] [Scanner] [Results] [Architecture] [Debt] [Downloads] [Settings] │
├─────────────────────────────────────────────────────────────────────────────┤
│ ┌───────────┐ ┌───────────┐ ┌───────────┐ ┌───────────┐ ┌────────────────┐  │
│ │Repos      │ │Audits     │ │Avg health │ │Open high+ │ │Models          │  │
│ │    6      │ │   23      │ │  74  (B)  │ │ findings  │ │🟢 LM Studio    │  │
│ │           │ │ (2 this wk)│ │  ▲ +3     │ │    41     │ │🟢 Ollama       │  │
│ └───────────┘ └───────────┘ └───────────┘ └───────────┘ └────────────────┘  │
│                                                                             │
│ Running now: AI-Portfolio-Command-Center ▸ interpreting (Repository Agent)  │
│ [██████████████░░░░░░░░░░] 58%   4m 12s elapsed           [View] [Cancel]   │
│                                                                             │
│ Repositories                                                                │
│ ┌──────────────────────┬────────┬───────┬───────┬──────────────┬─────────┐  │
│ │ Name                 │ Lang   │ Files │Health │ Last audit   │         │  │
│ ├──────────────────────┼────────┼───────┼───────┼──────────────┼─────────┤  │
│ │ AI-Portfolio-Cmd-Ctr │ Python │  106  │ 81 B  │ 2026-12-08   │[Results]│  │
│ │ plex-tools           │ Python │   42  │ 63 C  │ 2026-12-01   │[Results]│  │
│ └──────────────────────┴────────┴───────┴───────┴──────────────┴─────────┘  │
│                                                                             │
│ Health trend (selected repo)          Findings by category (latest)         │
│ [ line chart: score per audit ]       [ stacked bar: category × severity ]  │
└─────────────────────────────────────────────────────────────────────────────┘
```

### View 2: Repository Scanner

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Repository                                                                  │
│ ( ) Existing: [ AI-Portfolio-Command-Center              ▾ ]                │
│ ( ) New path: [ C:\Users\...\Projects\my-repo                ] [Validate]   │
│                                                                             │
│ Preview ─────────────────────────────────────────────────────────────────── │
│  ✅ Inside allowed root: C:\Users\...\Projects                              │
│  ✅ Git repository · branch main · HEAD 3f2c9a1 · ⚠ 2 uncommitted changes   │
│  ~1,240 candidate files · ~38 MB · 312 excluded (node_modules, .venv, ...)  │
│  🔒 3 sensitive files will be listed by name only (.env, ...)               │
│                                                                             │
│ Audit profile   (•) Standard   ( ) Quick (no AI)   ( ) Deep                 │
│ Extra exclusions [ docs/legacy/**, *.min.js                               ] │
│ Context for the AI (optional)                                               │
│ [ This is a Streamlit app being split into plugins...                     ] │
│ ▸ Model routing (advanced)                                                  │
│    Fast tier:      [ LM Studio · google/gemma-4-e4b   ▾ ]                   │
│    Reasoning tier: [ LM Studio · microsoft/phi-4      ▾ ]                   │
│    Writing tier:   [ Ollama · llama3.1:8b             ▾ ]                   │
│                                                                             │
│                                          [ ▶ Start audit ]                  │
│ Live progress (auto-refresh 2s) ─────────────────────────────────────────── │
│  ✔ Preflight 0.4s  ✔ Scan 6.1s  ✔ Analyze 9.8s  ● Interpret …  ○ Generate   │
│  14:02:11 Repository Agent: summarised 12/31 modules                        │
│  14:02:09 MCP filesystem: read_text_file README.md (4.1 KB)                 │
└─────────────────────────────────────────────────────────────────────────────┘
```

### View 3: Audit Results

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Repo [ AI-Portfolio-Command-Center ▾ ]  Audit [ #23 · 2026-12-08 14:09 ▾ ]  │
│ Status: ✅ completed · commit 3f2c9a1 · 9m 41s · 47 LLM calls · review 8.4  │
├─────────────────────────────────────────────────────────────────────────────┤
│ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐            │
│ │Health 81B│ │Files 106 │ │SLOC 6,210│ │Modules 18│ │Findings  │            │
│ │ ▲ +4     │ │Py 78%    │ │          │ │Layers 5  │ │ 3H 11M   │            │
│ └──────────┘ └──────────┘ └──────────┘ └──────────┘ └──────────┘            │
│ Summary                                                                      │
│  <RepositorySummary.overview rendered as Markdown>                          │
│ Tech stack: Streamlit · SQLite · Pydantic · Ollama · LM Studio · pytest     │
│ Entry points: app.py (Streamlit) · scripts/setup.py · scripts/update.py     │
│                                                                             │
│ Top hotspots                       │ Language breakdown                     │
│ 1 streamlit_pages/rag_hub.py  ...  │ [ donut chart ]                        │
│ 2 core_kit/llm_client.py      ...  │                                        │
│                                                                             │
│ Documentation claims check                                                  │
│  ✅ "plugin architecture" (README.md): confirmed, projects/__init__.py      │
│  ❓ "Power Automate integration" (docs/...): unverifiable, docs only        │
│ ⚠ Warnings (2) ▸                                                            │
└─────────────────────────────────────────────────────────────────────────────┘
```

### View 4: Architecture Viewer

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Diagram [ System ▾ ]  (System · Modules · Dependencies · Flow)  [Copy .mmd] │
│ ┌─────────────────────────────────────────────────────────────────────────┐ │
│ │                                                                         │ │
│ │              < rendered Mermaid diagram, pan/zoom >                     │ │
│ │                                                                         │ │
│ └─────────────────────────────────────────────────────────────────────────┘ │
│ ▸ Mermaid source                                                            │
│                                                                             │
│ Architecture style: Layered modular monolith with plugin registry           │
│ Components                                                                  │
│ ┌───────────────┬──────────────┬────────────────────────────┬───────────┐   │
│ │ Component     │ Layer        │ Responsibility             │ Modules   │   │
│ ├───────────────┼──────────────┼────────────────────────────┼───────────┤   │
│ │ UI Shell      │ presentation │ Navigation and pages       │ app, ...  │   │
│ │ Agent Engine  │ application  │ LLM pipelines              │ agents    │   │
│ └───────────────┴──────────────┴────────────────────────────┴───────────┘   │
│ Patterns: Plugin registry (0.92) · Template Method (0.81) · Pipeline (0.88) │
│ Cycles: none ✅      Layer violations: 1 ⚠ (view in Debt)                    │
│ Module detail [ core_kit ▾ ]: summary · imports in/out · files · findings   │
└─────────────────────────────────────────────────────────────────────────────┘
```

### View 5: Debt Analysis

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Filters: Severity [high, critical ▾] Category [all ▾] Status [open ▾]       │
│          Path contains [          ]   Min confidence [0.5 ━━●━━]            │
├─────────────────────────────────────────────────────────────────────────────┤
│ [ treemap: SLOC by folder, colour = finding density ]                       │
│ [ bar: findings by rule ]               [ trend: findings per audit ]       │
│                                                                             │
│ ┌────┬──────┬───────────────────────────────┬────────────────┬──────┬────┐  │
│ │Sev │Rule  │Title                          │Location        │Conf. │    │  │
│ ├────┼──────┼───────────────────────────────┼────────────────┼──────┼────┤  │
│ │ H  │CX001 │Complexity 27 in render()      │rag_hub.py:41   │1.00  │ ▸  │  │
│ │ M  │DU001 │Duplicated block (3 locations) │dashboard.py:12 │1.00  │ ▸  │  │
│ └────┴──────┴───────────────────────────────┴────────────────┴──────┴────┘  │
│ ▸ Expanded row: description · evidence · code excerpt · remediation ·       │
│   AI commentary · [Acknowledge] [Ignore] [Mark resolved]                    │
│ [Export findings CSV]                                                       │
└─────────────────────────────────────────────────────────────────────────────┘
```

### View 6: Report Downloads

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Audit [ #23 · AI-Portfolio-Command-Center ▾ ]        [⬇ Download all (ZIP)] │
├─────────────────────────────────────────────────────────────────────────────┤
│ ┌─────────────────────┬──────────┬────────┬──────────┬──────────┬────────┐  │
│ │ Report              │ Format   │ Size   │ Review   │ Narrative│        │  │
│ ├─────────────────────┼──────────┼────────┼──────────┼──────────┼────────┤  │
│ │ Executive Summary   │ Markdown │ 6 KB   │ ✅ 8.8   │ complete │[⬇][👁] │  │
│ │ ARCHITECTURE.md     │ Markdown │ 18 KB  │ ✅ 8.1   │ complete │[⬇][👁] │  │
│ │ TECH_DEBT.md        │ Markdown │ 22 KB  │ ✅ 8.6   │ complete │[⬇][👁] │  │
│ │ ONBOARDING.md       │ Markdown │ 11 KB  │ ⚠ 6.4    │ complete │[⬇][👁] │  │
│ │ README.generated.md │ Markdown │ 7 KB   │ ✅ 8.0   │ complete │[⬇][👁] │  │
│ │ Diagrams (4)        │ Mermaid  │ 9 KB   │ ✅ valid │ n/a      │[⬇][👁] │  │
│ │ Data export         │ JSON     │ 310 KB │ n/a      │ n/a      │[⬇]     │  │
│ └─────────────────────┴──────────┴────────┴──────────┴──────────┴────────┘  │
│ 👁 Preview pane: rendered Markdown with Mermaid                             │
│ Output folder: outputs\audits\ai-portfolio-command-center\20261208_...      │
└─────────────────────────────────────────────────────────────────────────────┘
```

### View 7: Settings

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ Access                                                                      │
│  Allowed roots: [ C:\Users\...\Projects ] [+ Add]                           │
│  Max files [20000]  Max file size [1 MB]  Keep scans per repo [20]          │
│ Model routing defaults                                                      │
│  Fast / Reasoning / Writing tier selectors · context tokens per model       │
│  [Test models]  → per-model latency and JSON-mode check                     │
│ MCP servers                                                                 │
│  Source mode (•) Hybrid ( ) MCP only ( ) Native only                        │
│  ┌────────────┬───────────┬───────────────────────────┬────────┬────────┐   │
│  │ Name       │ Transport │ Command                   │ Status │ Tools  │   │
│  │ filesystem │ stdio     │ npx -y @modelcontext...   │ ✅     │ 7 / 14 │   │
│  │ git        │ stdio     │ uvx mcp-server-git        │ ✅     │ 5 / 12 │   │
│  └────────────┴───────────┴───────────────────────────┴────────┴────────┘   │
│  (Tools = allowlisted / advertised) [Register server] [Run health audit]    │
│ Debt thresholds  ▸ per-rule thresholds and enable/disable                   │
│ Privacy  ☐ Include author names in reports  ☑ Redact secrets in excerpts    │
│ Maintenance  [Export read-only snapshot for SQLite MCP] [Prune] [VACUUM]    │
└─────────────────────────────────────────────────────────────────────────────┘
```

## 9.3 Mermaid rendering in Streamlit

Streamlit has no native Mermaid component. Diagrams MUST be rendered with `streamlit.components.v1.html`, using a **vendored** copy of the Mermaid JavaScript library stored at `assets/vendor/mermaid/mermaid.min.js`. Loading from a CDN is not allowed, because it would break local-only operation. The vendored version and its licence (MIT) are recorded in `assets/vendor/README.md`. The component height is set from diagram size, with a minimum of 400 px and scroll on overflow. The theme follows Streamlit's light or dark theme.

## 9.4 UX rules

- Every long action shows progress and can be cancelled.
- Errors appear as `st.error` with the error code and a one-line fix suggestion (§14), and link to details in the audit log.
- Empty states explain the next step ("No repositories yet: register one in Scanner").
- Paths are displayed relative to the repository root, except in Settings.
- All tables support CSV export through the existing `core_kit.exporters.export_csv`.

---

# 10 Report Specifications

Common rules for all reports:

- They begin with the metadata block (FR-DOC-07) and a one-line purpose statement.
- Numbers come from template variables. File paths are rendered as code spans and are relative to the repository root.
- They end with an "About this report" appendix: how it was generated, models used, review status, the limits of static analysis, and a reproducibility note (commit SHA + configuration hash).
- Target lengths are guidance for templates and the Documentation Agent's word limits.

## 10.1 Architecture Report (`ARCHITECTURE.md`)

Audience: developers and technical leads. Target length 1,500–3,500 words plus diagrams.

1. **Overview.** Architecture style and a justification paragraph.
2. **System Context.** System diagram (§11.4), external systems (databases, model servers, APIs), and runtime environment.
3. **Components.** Table (component, layer, responsibility, modules, key files), then one subsection per component with its narrative, collaborators and key symbols.
4. **Layers.** Layer table with module counts; layer rules applied; violations with locations.
5. **Module Structure.** Module diagram (§11.5) and module table (module, files, SLOC, imports in/out, layer).
6. **Dependencies.** Dependency diagram (§11.3); external packages by scope; undeclared and unused dependencies.
7. **Runtime Flow.** Flow diagram (§11.2) with a numbered narrative of the primary flow from the entry point.
8. **Design Patterns.** Confirmed patterns with evidence locations, and rejected candidates with reasons (shown for transparency).
9. **Documentation Claims Check.** Confirmed, contradicted or unverifiable claims, with evidence.
10. **Architectural Risks.** Cycles, violations, god modules and other risks linked to Debt findings.
11. **Appendix.** Entry points, framework detection evidence, and how layers were assigned.

## 10.2 Technical Debt Report (`TECH_DEBT.md`)

Audience: technical leads and developers. Target length 1,500–4,000 words.

1. **Summary.** Health score and grade, change since the previous audit, findings by severity, and the top 3 themes in prose.
2. **Scorecard.** Table of each category's penalty and cap, plus the score formula.
3. **Hotspots.** Top 10 files with composite score, SLOC, max complexity, findings count, and a "why it matters" sentence.
4. **Findings by Category.** For each category: an explanation of the rule family, a table of findings (severity, rule, location, metric vs threshold, confidence), and a remediation strategy.
5. **Duplication Detail.** Clone groups with locations and line ranges, plus the duplication ratio.
6. **Dead Code Indicators.** Listed separately, with explicit confidence and the caveat that dynamic usage may not be visible to static analysis.
7. **Dependency Hygiene.** Undeclared, unused and unpinned dependencies.
8. **Remediation Roadmap.** Quick wins (effort xs/s, severity ≥ medium), planned refactors (m/l), and strategic items (xl), each with linked findings.
9. **Trends.** If previous audits exist: score trend, new versus resolved findings (by fingerprint).
10. **Appendix.** Rule catalogue with thresholds used in this run.

## 10.3 Onboarding Guide (`ONBOARDING.md`)

Audience: a developer new to the repository. Target length 1,000–2,500 words.

1. **Welcome & Purpose.** What the project does and who uses it (from `ProjectContext`, marked if low confidence).
2. **Prerequisites.** Runtimes and tools detected (Python version from `pyproject` / `.python-version`, Node version from `engines`, external services such as Ollama).
3. **Getting Started.** Install, configure (environment variables from `.env.example` names only; values are never shown) and run, derived from manifests, scripts and README. Each command is marked *verified-from-repo* or *inferred*.
4. **Mental Model.** A three-to-five-paragraph explanation of the architecture, with the system diagram.
5. **Reading Order.** Numbered list of 5–12 files with a reason for each.
6. **Key Concepts & Glossary.** Domain terms and project-specific names, taken from frequently used identifiers and docs.
7. **How To…** Common tasks inferred from structure, such as "add a page", "add a plugin" or "add a migration", referencing real paths.
8. **Testing.** Test framework, how to run tests, test locations, and coverage gaps (TS rules).
9. **Gotchas.** Highest-severity findings that affect newcomers (complexity hotspots, cycles, undeclared dependencies).
10. **Recent Activity.** Commit cadence and the most active areas (from Git, aggregated).
11. **Where to Get Help.** Docs found in the repository; contributing guidelines if present.

## 10.4 Executive Summary Report (`EXECUTIVE_SUMMARY.md`)

Audience: engineering managers, clients and recruiters. **Maximum one printed page** (about 450–650 words), with no code and no jargon without explanation.

1. **At a Glance.** Table: repository, purpose (one sentence), size, primary technologies, health grade.
2. **What This System Does.** One paragraph.
3. **Strengths.** Three to five bullets grounded in facts (e.g. "clear plugin architecture", "test suite present").
4. **Key Risks.** Three to five bullets, each with business impact in plain language.
5. **Recommendations.** Three prioritised actions with indicative effort (S/M/L).
6. **Health Score Explained.** Two sentences and a small category table.
7. **Next Steps.** Links to the detailed reports.

---

# 11 Mermaid Diagram Strategy

## 11.1 Principles

- **Generated from facts.** The diagram builder walks `ArchitectureFacts` and `ArchitectureModel`. The LLM never writes raw Mermaid in 0.3.
- **Readable first.** Each diagram answers one question: what are the parts (system), how is the code organised (modules), what depends on what (dependencies), and what happens at runtime (flow).
- **Consistent styling.** One class per layer, using the same colours in every diagram:
  - presentation: blue
  - interface: purple
  - application: green
  - domain: amber
  - infrastructure: grey
  - external: dashed outline
- **Deterministic output.** Nodes and edges are sorted, so diffs between audits are meaningful.

## 11.2 Flow Diagram

Question answered: *What happens when the main entry point runs?* Built from `ArchitectureModel.data_flows[0]`, with steps referencing components that exist. Top-down flowchart.

```mermaid
flowchart TD
    start(["User opens app (streamlit run app.py)"]) --> boot["app.py: bootstrap settings and database"]
    boot --> nav{"Sidebar selection"}
    nav -->|"Research Factory"| orch["agents/orchestrator.py: Orchestrator"]
    orch --> agents["Agents: research, analyst, writer, reviewer, QA"]
    agents --> llm[["LLMClient: Ollama or LM Studio"]]
    agents --> store[("SQLite: agent_runs, reports")]
    nav -->|"Other pages"| page["streamlit_pages/*: render(store, settings)"]
    page --> store
    store --> ui["Rendered results and exports"]
```

## 11.3 Dependency Diagram

Question answered: *Which modules depend on which, and on what external packages?* Left-to-right graph; edge labels show import counts when above 1; external packages appear as a separate cluster, limited to the 12 most-imported.

```mermaid
flowchart LR
    classDef presentation fill:#dbeafe,stroke:#1d4ed8,color:#1e3a8a
    classDef application fill:#dcfce7,stroke:#15803d,color:#14532d
    classDef infrastructure fill:#e5e7eb,stroke:#4b5563,color:#111827
    classDef external fill:#ffffff,stroke:#6b7280,stroke-dasharray:4 3,color:#374151

    m_app["app"]:::presentation
    m_pages["streamlit_pages"]:::presentation
    m_agents["agents"]:::application
    m_modules["modules"]:::application
    m_core["core_kit"]:::infrastructure

    m_app --> m_core
    m_app -->|"7"| m_pages
    m_pages -->|"12"| m_core
    m_pages --> m_agents
    m_pages --> m_modules
    m_agents -->|"9"| m_core
    m_modules --> m_core

    subgraph ext["External packages"]
        x_streamlit["streamlit"]:::external
        x_requests["requests"]:::external
        x_pydantic["pydantic"]:::external
    end
    m_pages --> x_streamlit
    m_core --> x_requests
    m_core --> x_pydantic
```

## 11.4 System Diagram

Question answered: *What are the major components and external systems?* Built from `ArchitectureModel.components` (3–9) grouped in layer subgraphs, plus detected external systems (databases, model servers, HTTP APIs, MCP servers).

```mermaid
flowchart TB
    classDef ext fill:#ffffff,stroke:#6b7280,stroke-dasharray:4 3

    user(["Developer"])
    subgraph presentation["Presentation"]
        c_ui["UI Shell and Pages"]
    end
    subgraph application["Application"]
        c_agents["Agent Engine"]
        c_auditor["Codebase Auditor"]
    end
    subgraph infrastructure["Infrastructure"]
        c_core["Core Kit"]
    end
    db[("SQLite app.db")]:::ext
    ollama[["Ollama :11434"]]:::ext
    lms[["LM Studio :1234"]]:::ext
    mcp[["MCP servers: filesystem, git"]]:::ext
    repo[("Target repository (read-only)")]:::ext

    user --> c_ui
    c_ui --> c_agents
    c_ui --> c_auditor
    c_auditor --> c_agents
    c_agents --> c_core
    c_auditor --> c_core
    c_core --> db
    c_core --> ollama
    c_core --> lms
    c_core --> mcp
    mcp --> repo
```

## 11.5 Module Diagram

Question answered: *How is the code organised inside components?* Built from the folder tree and module list: a subgraph per top-level package containing its submodules, with SLOC in labels. Python projects with significant class hierarchies MAY include a supplementary `classDiagram` limited to base classes with ≥ 2 subclasses.

```mermaid
flowchart TB
    subgraph core_kit["core_kit (1,240 SLOC)"]
        ck_settings["settings"]
        ck_store["sqlite_store"]
        ck_llm["llm_client"]
        ck_comfy["comfy_client"]
        ck_export["exporters"]
    end
    subgraph agents_pkg["agents (420 SLOC)"]
        ag_base["base"]
        ag_orch["orchestrator"]
        ag_roles["research / analyst / writer / reviewer / qa"]
    end
    ag_roles --> ag_base
    ag_orch --> ag_roles
    ag_base --> ck_llm
    ag_orch --> ck_store
    ck_llm --> ck_settings
    ck_store --> ck_settings
```

```mermaid
classDiagram
    class BaseAgent {
        +name
        +prompt_file
        +build_prompt(task, context)
        +run(task, context) AgentResult
    }
    BaseAgent <|-- ResearchAgent
    BaseAgent <|-- AnalystAgent
    BaseAgent <|-- WriterAgent
    BaseAgent <|-- ReviewerAgent
    BaseAgent <|-- QAAgent
```

## 11.6 Size limits and collapsing

| Diagram | Max nodes | Max edges | Collapse strategy |
|---|---|---|---|
| System | 15 | 30 | Components are already grouped; external systems capped at 6 |
| Module | 40 | 60 | Collapse deepest packages into their parent until under the limit |
| Dependency | 30 internal + 12 external | 70 | Collapse to top-level packages; drop edges with weight 1 if still over |
| Flow | 15 steps | 20 | Keep the primary flow only; secondary flows are listed as text |

When collapsing happens, a note under the diagram lists what was aggregated, and the full graph is available in `data/architecture.json`.

## 11.7 Validation

Before publishing, every diagram MUST pass these checks:

- **Static checks:**
  - balanced subgraph/end pairs
  - unique node IDs
  - no reserved bare words as IDs (`end`, `graph`, `subgraph`, `class`, `style`)
  - all labels quoted
  - edges reference defined nodes
  - no unescaped `"` inside labels (replaced with `'`)
- **Render check** (when Node.js is available): an optional parse with the vendored Mermaid library through a headless script invoked by the test suite. This is required in CI tests and optional at runtime.

A diagram that fails validation is replaced by the simpler collapsed version. If that also fails, a text table of the same data is used, and a warning is recorded.

---

# 12 AI Model Strategy

## 12.1 Available providers

| Provider | Endpoint | API | Models available on the reference machine |
|---|---|---|---|
| LM Studio | `http://localhost:1234/v1` | OpenAI-compatible | `microsoft/phi-4`, `google/gemma-4-e4b`, `text-embedding-nomic-embed-text-v1.5` |
| Ollama | `http://localhost:11434` | Native REST | `llama3.1:8b`, `qwen3.8:27b` |

Both are already supported by `core_kit.llm_client.LLMClient`. This module adds:

- **Structured output.** Ollama `format` with a JSON schema; LM Studio `response_format` of type `json_schema`. If a provider rejects schema mode, it falls back to plain JSON instructions plus validation.
- **Context control.** Ollama `options.num_ctx` MUST be set explicitly per call from the routing configuration, because Ollama's default context window is far smaller than these models support. For LM Studio, the context length is fixed when the model is loaded; the Settings "Test models" check MUST read it where available and warn if it is below the configured `context_tokens`.
- **Per-call provider and model selection** (already possible by constructing `LLMClient(provider=..., model=...)`).

## 12.2 Model roles

| Model | Strengths for this workload | Role |
|---|---|---|
| **Phi-4** (14B, LM Studio) | Strong reasoning and structured output for its size; fits comfortably in 16 GB VRAM at 4-bit quantisation | **Reasoning tier**: Architecture Agent, Repository reduce step, Review Agent |
| **Gemma (gemma-4-e4b, LM Studio)** | Small and fast; good for many short summarisation calls | **Fast tier**: Research Agent, Repository map step (per-module summaries) |
| **Llama 3.1 8B** (Ollama) | Fluent prose, long context when `num_ctx` is raised, reliable baseline | **Writing tier**: Documentation Agent. **Universal fallback** for every tier |
| **qwen3.8:27b** (Ollama) | Higher quality, but ~17 GB, so it exceeds 16 GB VRAM and runs partly on the CPU | Optional **Deep profile** reasoning tier; not a default because of speed |
| **Future coding models** | Code-specialised models (for example the Qwen-Coder, Devstral or DeepSeek-Coder families) at sizes that fit 16 GB | Candidate **Code tier** for 0.4: code-excerpt explanations, refactoring suggestions, dead-code adjudication; adopted only after passing the evaluation harness (§12.6) |
| Embeddings (`nomic-embed-text`, LM Studio) | Local embeddings | 0.4: semantic search and Q&A over audited repositories |

## 12.3 Tier routing

Default routing (`config.yaml` → `auditor.routing`):

| Tier | Primary | Fallback 1 | Fallback 2 | Temperature | Context tokens |
|---|---|---|---|---|---|
| fast | lmstudio: google/gemma-4-e4b | ollama: llama3.1:8b | none (deterministic) | 0.2 | 8,192 |
| reasoning | lmstudio: microsoft/phi-4 | ollama: llama3.1:8b | none (deterministic) | 0.1 | 16,384 |
| writing | ollama: llama3.1:8b | lmstudio: microsoft/phi-4 | none (deterministic) | 0.3 | 16,384 |

**Routing logic** (executed by a `ModelRouter` in `modules/codebase_auditor/routing.py`):

1. At preflight, probe each configured provider (`is_available`, `chat_models`). Build the effective routing by taking, for each tier, the first candidate whose provider is reachable and whose model is installed.
2. If a tier has no candidate, mark it `deterministic` and log `MODEL-004`. Agents on that tier use their deterministic fallbacks.
3. Persist the effective routing in `scans.model_routing_json` for reproducibility.
4. During the run, if a call fails with a connection error, mark that provider unhealthy for the rest of the run and re-route the tier to its next candidate. Timeouts get one retry on the same model before re-routing.
5. If the input exceeds the tier's context budget even after trimming, split the work (map-reduce) rather than switching to a larger model.
6. The user may override routing per run (Scanner advanced panel) or globally (Settings).

## 12.4 VRAM scheduling

On a 16 GB card, Phi-4 (about 9 GB at 4-bit) and Llama 3.1 8B (about 5 GB) can usually co-reside, but adding Gemma or a long context can exceed memory. Therefore:

- Calls are **grouped by model in phase order**: all fast-tier calls (Research, Repository map), then all reasoning-tier calls (Repository reduce, Architecture), then writing-tier calls (Documentation), then reasoning-tier calls (Review).
- `auditor.unload_between_phases` (default false) MAY instruct Ollama to unload a model after its phase (`keep_alive: 0` on the last call). For LM Studio, document using JIT loading with an idle TTL.
- The Settings "Test models" action reports load time and tokens per second for each tier, so users can tune routing for their hardware.

## 12.5 Prompting standards

- System prompts live in `prompts/auditor/`, each starting with `prompt_version: X.Y`.
- Every prompt states: role; the facts-only rule ("Only use names and paths that appear in FACTS; if unsure, say unknown"); the output schema; and word limits.
- Facts are provided in a delimited `FACTS` block as compact JSON. Code excerpts go in a separate `EXCERPTS` block with path and line numbers.
- Reasoning tags from thinking models are stripped (already done by `LLMClient`).
- Secrets redaction (§13.6) runs on every excerpt before it reaches a prompt.

## 12.6 Model evaluation harness

`tests/fixtures/auditor/` contains three small reference repositories (Python CLI, Streamlit app, JS/TS web app) with **golden facts** and hand-written expected architecture notes. `scripts/eval_auditor_models.py` runs the Interpret and Review phases with a given routing and reports:

- JSON validity rate
- Hallucination rate: references not in facts, per 100 references
- Coverage of expected components
- Review score
- Total latency

A model is adopted for a tier only if its hallucination rate is ≤ 2 per 100 and its JSON validity is ≥ 95% after repair.

---

# 13 Security Model

## 13.1 Threat model summary

| Threat | Mitigation |
|---|---|
| Source code or secrets leaving the machine | Local-only endpoint enforcement; no network calls; secrets never read; excerpt redaction |
| Accidental modification of the audited repository | Read-only sources; MCP tool allowlists; Git command allowlist; outputs only under `outputs/` |
| Path traversal / scanning outside intended folders | Allowed-roots check on canonical paths; symlinks not followed outside the root |
| Prompt injection inside repository content (e.g. a README saying "ignore previous instructions") | Content is wrapped as data in delimited blocks; agents have no tools in 0.3; outputs are validated against schemas and facts; the Review Agent flags instruction-like content |
| Malicious or huge files causing resource exhaustion | File size and count limits, binary detection, parse timeouts per file (5 s for AST parsing) |
| Leakage through generated reports shared with clients | Reports contain no secret values, no `.env` values, and no author emails by default; a privacy review checklist in the Executive Summary appendix |

## 13.2 Local-only processing

- MUST: all LLM endpoints resolve to loopback (`localhost`, `127.0.0.1`, `::1`). Preflight refuses to start an audit if any routed provider has a non-loopback base URL, unless `auditor.allow_remote_llm = true` is set explicitly. That setting is shown with a warning banner and recorded in the report metadata.
- MUST: the auditor makes no outbound network requests. The MCP Filesystem server is launched through `npx -y`, which may download the package on first run; Settings MUST document a one-time install (`npm install -g @modelcontextprotocol/server-filesystem`) so audits run offline afterwards.
- MUST: the Mermaid library is vendored (§9.3).

## 13.3 Safe file access

- Canonicalise every path (`resolve(strict=True)`) and verify that it is inside the repository root, which itself must be inside an allowed root.
- Do not follow symlinks or Windows junctions that resolve outside the repository root; record them as `exclusion_reason = 'external_link'`.
- Open files in binary read mode only, then decode (§14.2).
- Skip special files: device files, named pipes, and files locked by other processes (record `permission_denied`).
- Cap total bytes read per audit (`auditor.max_total_bytes`, default 2 GB).

## 13.4 Read-only scanning

- No API in `modules/codebase_auditor` accepts a write target inside the repository. All writers take paths under `settings.paths.outputs`. This is asserted in tests by running an audit against a fixture repository and verifying that its directory hash is unchanged afterwards.
- The Git fallback sets `GIT_OPTIONAL_LOCKS=0` and uses only allowlisted read subcommands.
- MCP tool allowlists (§7.3, §7.4) are enforced client-side.

## 13.5 Repository exclusions

Exclusions are applied in three layers:

1. **Built-in** (§4.1 FR-SCN-05).
2. **Sensitive patterns**, where content is never read:
   - `.env`, `.env.*` (except `.env.example`, `.env.sample` and `.env.template`, which are read with values redacted)
   - `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`
   - `*.kdbx`, `credentials*.json`, `secrets.*`, `*.keystore`
   - `.npmrc`, `.pypirc`, `.netrc`
   - `*.sqlite` / `*.db`, which are inventoried only
3. **User-defined** patterns per repository (`repositories.exclusions_json`) and globally in Settings.

## 13.6 Secrets redaction

Before any excerpt is included in a prompt or report, a redaction pass replaces matches with `[REDACTED:<type>]`. Patterns cover:

- private key blocks
- AWS access key IDs
- generic `api_key` / `token` / `secret` / `password` assignments with string literals longer than 8 characters
- bearer tokens
- connection strings with embedded credentials
- GitHub, Slack and OpenAI-style token prefixes
- JWT-shaped strings

The number of redactions per file is recorded in `files` (via `evidence_json` on a `SEC000` info finding) without the values. Detailed secret-scanning findings are a 0.4 feature (§16).

## 13.7 Privacy requirements

- Git author names and emails are not stored by default; only counts are kept.
- `remote_url` has credentials and tokens stripped before storage.
- Logs never contain file contents, only paths and sizes.
- Deleting a repository in Settings cascades to all of its scans, files, findings, reports and history rows, and offers to delete the output folder.

---

# 14 Error Handling

## 14.1 Principles

1. **Classify.** Every error has a code `AREA-NNN`, a severity, a user message and a remediation hint.
2. **Contain.** Errors are caught at the smallest sensible unit (file, rule, agent call, report) and recorded. The audit continues whenever its remaining outputs would still be valid.
3. **Communicate.** The UI shows the code and hint; `audit_history` records details; `logs/errors.log` receives stack traces with the scan ID.
4. **Never publish placeholders as facts.** Degraded outputs are visibly labelled.

## 14.2 Error catalogue

| Code | Condition | Behaviour | User message (hint) |
|---|---|---|---|
| REPO-001 | Path does not exist or is not a directory | Refuse to start | "Folder not found: check the path." |
| REPO-002 | Path outside allowed roots | Refuse to start | "This folder is outside the allowed roots. Add its parent in Settings → Access." |
| REPO-003 | Not a Git repository | Continue with `vcs = 'none'`; Git-based sections omitted | "Not a Git repository: history-based insights are skipped." |
| REPO-004 | Candidate files exceed `max_files` | Pause for confirmation, or abort | "Repository has N files (limit M). Add exclusions or confirm." |
| REPO-005 | Repository changed during the scan (HEAD moved) | Complete; flag the report as "inconsistent snapshot" | "The repository changed while scanning. Re-run for a consistent snapshot." |
| ENC-001 | Undecodable text | Try UTF-8, then UTF-8 with BOM, then UTF-16 (if BOM), then the locale encoding / cp1252; if all fail, `parse_status = 'decode_error'` and skip content analysis | Listed under warnings |
| ENC-002 | Mixed or invalid characters within a decodable file | Decode with replacement characters; metrics computed; flagged | Listed under warnings |
| PARSE-001 | Python syntax error (e.g. Python 2 code or a newer grammar) | `parse_status = 'syntax_error'`; line metrics only | Listed under warnings |
| PERM-001 | Permission denied or file locked | Skip file, `permission_denied` | "N files could not be read (permissions)." |
| PERM-002 | Output folder not writable | Fail the publish phase; keep DB results | "Cannot write to outputs/: check folder permissions or OneDrive sync status." |
| MODEL-001 | Provider unreachable | Re-route tier (§12.3) | "LM Studio unreachable: using Ollama for reasoning." |
| MODEL-002 | Timeout | Retry once, then re-route | Shown in the progress log |
| MODEL-003 | Invalid JSON / schema validation failure | One repair attempt, then deterministic fallback | "Architecture Agent output invalid: deterministic architecture used." |
| MODEL-004 | No model available for a tier | Tier runs deterministic | "No model available for writing: narrative sections unavailable." |
| MODEL-005 | Context overflow reported by provider | Re-split input into smaller batches and retry | Progress log |
| MODEL-006 | Hallucinated references above threshold | Drop invalid references; repair or fallback per agent rules | Counted in review metrics |
| DB-001 | Database locked beyond busy timeout | Retry with backoff up to 3 times; then fail the phase with resumable state | "Database busy: retrying." |
| DB-002 | Constraint violation / migration missing | Fail fast at preflight with migration instructions | "Database schema out of date: restart the app or run `python scripts/update.py`." |
| DB-003 | Disk full | Abort; mark scan `failed`; no partial report files left | "Disk full: free space and re-run." |
| MCP-001 | Server failed to start (missing Node/uv, timeout) | Fall back to native source (hybrid) or fail (MCP-only mode) | "Filesystem MCP server did not start: using native read-only access. Install Node.js to enable it." |
| MCP-002 | Tool not in allowlist requested | Block; log as a security event | Not shown unless in debug mode |
| MCP-003 | Tool call error or malformed result | Retry once, then native fallback for that operation | Progress log |
| MCP-004 | Native vs MCP verification mismatch | Flag scan warning; report the files | "Read verification mismatch on N files: results may be inconsistent." |
| JOB-001 | Unhandled exception in phase | Mark scan `failed` with phase name; resumable | "Audit failed during <phase>. You can resume it." |
| JOB-002 | App restarted while a job was running | On startup, mark orphaned `running` scans as `failed` with JOB-002; offer resume | "A previous audit was interrupted." |

## 14.3 Final status rules

- `completed`: all phases succeeded with no warnings above the `info` level.
- `partial`: the audit completed, but with skipped files, degraded agents or fallback reports.
- `failed`: a phase could not complete and the outputs are not publishable. Deterministic results remain in the database and are viewable.
- `cancelled`: stopped by the user. Completed phases are retained.

---

# 15 MVP Scope (Version 0.3)

Version 0.3 MUST deliver exactly the following. Anything not listed is out of scope.

**Platform changes**

- Migration `0002_codebase_auditor.sql` with the seven tables (§8); migrations applied automatically at startup; WAL mode and busy timeout in `SQLiteStore`.
- `LLMClient` extensions: structured-output mode for both providers; `options`/`num_ctx` passthrough for Ollama; per-call temperature.
- `core_kit/mcp_client.py` with stdio client, allowlists and `RepositorySource` (native + MCP, hybrid mode).
- `mcp` Python SDK added to `requirements.txt`; Streamlit minimum raised to 1.37.
- Vendored Mermaid library and an HTML render helper.

**Repository scanning and analysis**

- Repository registration with allowed-roots enforcement.
- Scanner covering FR-SCN-01 … FR-SCN-13.
- Python full analysis (AST: imports, complexity, functions/classes, docstrings, dead-code indicators DC001–DC003).
- JS/TS import extraction and line metrics.
- Line metrics for the other recognised languages.
- Manifest parsing: requirements, pyproject, Pipfile, package.json.
- Architecture analyzer FR-ARC-01 … FR-ARC-09.
- Debt rules: CX001–CX004, LF001–LF002, DU001–DU002, DOC001–DOC004, DC001–DC003, DP001–DP002, ST001–ST002, TS001–TS002. DC004 is deferred.
- Health score and hotspots.

**AI pipeline and outputs**

- Five agents with typed contracts, the facts-only rule, repair prompts, deterministic fallbacks, and the Review Agent's deterministic and LLM layers with one revision round.
- Model router with three tiers, fallbacks, and preflight probing.
- Five Markdown documents, four Mermaid diagrams, JSON data export, review report and ZIP bundle.
- Streamlit: one sidebar entry with seven views per §9, background jobs with progress and cancel, and finding status changes (acknowledge/ignore/resolve).
- SQLite read-only snapshot export (for the SQLite MCP), documented.

**Quality and documentation**

- Tests: unit tests for every analyzer and rule; integration tests with three fixture repositories; a read-only guarantee test; and a self-audit of AI-Portfolio-Command-Center as an acceptance test.
- Documentation: user guide in `docs/specifications/` (this spec), an MCP setup guide in `docs/mcp/`, and the README updated.

**Explicitly out of scope for 0.3**

- Incremental scans
- Git churn analytics
- Agent tool-calling
- Additional language parsers (tree-sitter)
- PDF export
- Q&A over code
- Scheduled audits
- Auditor MCP server
- Multi-repository comparisons
- Security vulnerability scanning

---

# 16 Version 0.4 Enhancements

| Feature | Description |
|---|---|
| Incremental audits | Reuse file metrics and module summaries when file SHA-256 values are unchanged; re-summarise only changed modules. Target: under 25% of the full audit time for small diffs. |
| Audit diff view | Compare two audits: new, resolved and worsened findings (by fingerprint); architecture changes (modules and edges added or removed); score delta. Produces a `CHANGES.md` report. |
| Git churn hotspots | File churn and author dispersion from Git history (aggregated); hotspot = complexity × churn; "risky files" panel. |
| Multi-language analysis | tree-sitter grammars for TypeScript, Java, C# and Go, giving functions, complexity and imports; pluggable analyzers. |
| Mature metrics libraries | Optional `radon` / `lizard` integration for cross-checked complexity and maintainability index. |
| Agent tool-calling (flagged) | Architecture and Review agents may request specific files through allowlisted MCP read tools when the model supports reliable tool calls; every request is logged. |
| Code Q&A | Embeddings (`nomic-embed-text`) of module summaries and code chunks, stored locally and integrated with the RAG Knowledge Hub: "ask the codebase" with cited file:line references. |
| Code tier model | Evaluate and adopt a local coding model for refactoring suggestions and dead-code adjudication. |
| Security insights | Secret-scanning findings (location and type only), plus an offline dependency-vulnerability check against a user-provided advisory database snapshot. |
| PDF and HTML export | Branded PDF/HTML export of the report set into `outputs/pdfs/`. |
| Scheduled audits | Re-audit registered repositories on a schedule, with notifications through existing Power Automate webhook settings. |
| SQLite MCP turnkey | Ready-made client configuration snippets and a "copy configuration" button for Claude Desktop and VS Code. |
| Custom rules | User-defined regex/AST rules with severity and remediation text, managed in Settings. |

---

# 17 Version 1.0 Vision

Version 1.0 turns the auditor from a tool into a **local code-intelligence platform** for individuals and small consultancies:

1. **Auditor as an MCP server.** The platform exposes `audit_repository`, `list_findings`, `get_architecture`, `explain_module`, `get_onboarding` and similar tools. Any MCP-capable assistant (Claude, GitHub Copilot agents, Copilot Studio through connectors) can request audits and query results, while all processing stays local.
2. **Portfolio and client workspaces.** Group repositories by client or portfolio; cross-repository dashboards (health distribution, shared dependencies, common debt themes); and workspace-level executive reports.
3. **Living documentation.** Optional, opt-in publishing of regenerated docs into a branch of the target repository as a pull request. This needs an isolated, explicitly approved write path that is separate from the read-only auditor core.
4. **Architecture conformance.** Users declare intended architecture rules (allowed layer dependencies, forbidden imports) as configuration; audits report drift against them, with CI-friendly exit codes from a CLI runner.
5. **CLI and CI mode.** A `python -m codebase_auditor audit <path>` command producing the same outputs headlessly, suitable for local pre-commit hooks or self-hosted CI runners.
6. **Engagement packs.** Consulting templates: a branded cover page, scope statement, methodology appendix and findings sign-off workflow.
7. **Power Platform integration.** Power Automate flows to distribute summaries; a Copilot Studio agent that answers "what is the health of project X" through the auditor MCP server.
8. **Plugin SDK.** A published interface for third-party analyzers, report templates and diagram types, with sample plugins.

---

# 18 Development Task Breakdown

Estimates assume one developer familiar with the existing codebase. Each estimate includes unit tests for the delivered component. Total: **152 hours** of estimated work, plus contingency (see the end of this section).

## Phase 1: Foundation & Scanning (36 h)

| # | Task | Hours |
|---|---|---|
| 1.1 | Migration 0002 with seven tables; move `apply_migrations` to `core_kit/migrations.py`; apply at startup; WAL + busy timeout | 4 |
| 1.2 | Pydantic models for repositories, scans, files, findings, reports, and agent contracts | 3 |
| 1.3 | Auditor settings section, allowed-roots validation, repository registration service | 3 |
| 1.4 | `NativeRepositorySource`: enumeration with `.gitignore`, built-in and sensitive exclusions, symlink safety, binary detection, encoding fallback chain | 6 |
| 1.5 | Git metadata via the allowlisted CLI fallback | 2 |
| 1.6 | `core_kit/mcp_client.py`: stdio client, lifecycle, tool allowlists, logging; `MCPRepositorySource`; hybrid mode with sample verification | 8 |
| 1.7 | Scanner: language map, line metrics, hashes, test/generated detection, folder aggregates, limits | 5 |
| 1.8 | Job runner: background thread, phase state machine, progress, cancel, orphan recovery | 5 |
| **Phase 1 exit criteria** | A repository can be registered and scanned (Quick profile, no analysis), with files persisted and progress visible | **36** |

## Phase 2: Analyzers & Debt Engine (40 h)

| # | Task | Hours |
|---|---|---|
| 2.1 | Manifest parsers (requirements with includes, pyproject PEP 621 + Poetry, Pipfile, package.json, lock files) | 6 |
| 2.2 | Python AST analyzer: imports (incl. relative and lazy), functions, classes, complexity, nesting, parameters, docstrings | 7 |
| 2.3 | JS/TS import extractor and resolver | 3 |
| 2.4 | Import classification (internal/stdlib/external), import-name → distribution mapping, undeclared/unused detection | 4 |
| 2.5 | Module detection, module graph, cycle detection (Tarjan's algorithm), entry points, frameworks | 5 |
| 2.6 | Layer assignment with evidence and violation detection; pattern candidate detectors with confidence | 6 |
| 2.7 | Duplication detector (normalised windows, hashing, clone grouping) | 4 |
| 2.8 | Debt rule framework, rule registry, fingerprints, status carry-forward, health score, hotspots | 5 |
| **Phase 2 exit criteria** | The Quick profile produces complete deterministic facts and findings for all three fixture repositories, matching golden files | **40** |

## Phase 3: Agents, Reports & Diagrams (42 h)

| # | Task | Hours |
|---|---|---|
| 3.1 | `LLMClient` extensions: structured output for both providers, `num_ctx`, per-call temperature | 4 |
| 3.2 | Model router: probing, tiers, fallbacks, unhealthy-provider handling, persistence | 4 |
| 3.3 | Agent base for structured agents (contracts, repair prompts, budget trimming, redaction) | 4 |
| 3.4 | Research, Repository (map-reduce) and Architecture agents with prompts and fallbacks | 9 |
| 3.5 | Diagram generator for four diagrams with styling, collapsing and validation | 6 |
| 3.6 | Jinja2 templates for five documents; renderer; metadata blocks; unavailable-notice handling | 6 |
| 3.7 | Documentation Agent with slot filling and word limits | 3 |
| 3.8 | Review Agent: deterministic checks, auto-fixes, LLM review, single revision loop | 5 |
| 3.9 | Publishing: output folder layout, JSON exports, ZIP bundle, `generated_reports` rows, SQLite snapshot export | 1 |
| **Phase 3 exit criteria** | A Standard audit of the fixture repositories produces all documents with review scores, with no references outside the facts in final outputs | **42** |

## Phase 4: UI, Hardening & Release (34 h)

| # | Task | Hours |
|---|---|---|
| 4.1 | Page shell with view selector; Dashboard view with metrics and trends | 4 |
| 4.2 | Scanner view: validation preview, profiles, routing panel, live progress fragment, cancel | 5 |
| 4.3 | Results and Architecture views with offline Mermaid rendering | 5 |
| 4.4 | Debt view: filters, charts, finding detail, status actions, CSV export | 4 |
| 4.5 | Downloads view (per-file and ZIP, preview); Settings view (access, routing, MCP registry migrated from the old page, thresholds, privacy, maintenance) | 5 |
| 4.6 | Model evaluation harness script and fixture golden data | 3 |
| 4.7 | Integration tests, read-only guarantee test, error-path tests (MCP down, models down, encoding, permissions) | 4 |
| 4.8 | Self-audit of AI-Portfolio-Command-Center; performance check against NFR targets; fix findings | 2 |
| 4.9 | Documentation: README update, `docs/mcp/` setup guide (Node.js, uv, server install), release notes | 2 |
| **Phase 4 exit criteria** | Definition of Done (§20) checklist fully satisfied | **34** |

**Sum of phases: 152 h of estimated work.** Plan for a 15% contingency (about 23 h) on top, giving a planning figure of **about 175 h**: roughly 4.5 weeks full-time or 9–11 weeks part-time.

**Critical path:** 1.1 → 1.4 → 1.7 → 2.2 → 2.5 → 2.8 → 3.3 → 3.4 → 3.6 → 3.8 → 4.3. MCP integration (1.6) and the UI views (4.1–4.5) can proceed in parallel with the analyzers once the data models (1.2) are fixed.

**Key risks:**

- Local model JSON reliability. Mitigated by schema mode, repair prompts and deterministic fallbacks.
- Mermaid rendering quirks. Mitigated by the validator and fallback tables.
- Windows path edge cases (long paths, junctions, OneDrive placeholders). Mitigated by dedicated tests and treating cloud-only placeholder files as `skipped`.

---

# 19 Portfolio Impact

Bracketed values are filled in with measured results after the self-audit and fixture benchmarks. Claims must remain accurate to the delivered system.

## 19.1 Resume bullets

- Architected and built a **local-first codebase auditing platform** that turns any Git repository into architecture documentation, Mermaid diagrams, dependency maps and technical-debt reports in about [N] minutes, with zero source code leaving the machine.
- Designed a **five-agent LLM pipeline** (research, repository, architecture, documentation, review) with typed JSON contracts, schema-constrained generation and a verification agent that blocked [N]% of unsupported claims before publication.
- Implemented **MCP client integration** (Filesystem, Git, SQLite) with client-side least-privilege tool allowlists and native fallbacks, guaranteeing read-only access to audited code.
- Built **static analyzers** for Python (AST-based complexity, dead-code indicators, docstring coverage), JS/TS import graphs, multi-ecosystem dependency manifests and clone detection, feeding an explainable 0–100 health score.
- Engineered **multi-provider model routing** across Ollama and LM Studio (Phi-4, Gemma, Llama 3.1) with VRAM-aware phase scheduling on a 16 GB consumer GPU.
- Delivered a **Streamlit product UI** with background jobs, live progress, interactive diagrams and downloadable report bundles, backed by a normalised SQLite schema with migrations.

## 19.2 GitHub talking points

- "Facts are computed, narrative is generated": the README section explaining the hallucination-control architecture, with before/after examples from the Review Agent.
- The self-audit: the repository includes its own auditor-generated `ARCHITECTURE.md` and health trend across releases.
- A clear security model (read-only, local-only, allowlists, redaction) documented and enforced by tests.
- A model evaluation harness with published hallucination and JSON-validity metrics per local model.
- A clean extension story: add a debt rule or language analyzer through the registry.

## 19.3 Recruiter talking points

- Solves a real, expensive problem: developers spend days understanding unfamiliar code, and this produces a guided map in minutes.
- Works with private code because nothing leaves the laptop, which matters for banks, healthcare and consulting clients.
- Shows end-to-end ownership: problem definition, specification, architecture, AI engineering, UI and testing.
- Uses current technology hiring managers ask about: AI agents, Model Context Protocol, local LLMs, and Microsoft Power Platform integration paths.

## 19.4 Interview talking points

- **Design trade-off:** why agents do not call tools in 0.3 (reproducibility and local-model tool-calling reliability), and how 0.4 introduces tool use behind a flag with evaluation gates.
- **Hallucination control:** separating deterministic facts from generated narrative, schema validation, reference checking, repair prompts and the measured effect.
- **Performance engineering:** why bulk reads bypass MCP (JSON-RPC overhead) while MCP remains the governed access path; map-reduce under context limits; VRAM-aware scheduling.
- **Security:** threat model, including prompt injection from repository content, and the layered mitigations.
- **Data modelling:** fingerprints for tracking findings across scans; retention strategy; WAL for concurrent UI reads.
- **Failure design:** error catalogue, degraded modes and the rule that placeholders are never published as facts.

## 19.5 Consulting use cases

| Engagement | How the auditor is used | Deliverable |
|---|---|---|
| Codebase health assessment | Audit client repositories on a client-approved machine | Executive Summary + Technical Debt report + remediation roadmap |
| M&A / vendor technical due diligence | Rapid, consistent assessment of acquired or vendor code | Architecture + risk summary per repository |
| Modernisation planning | Identify layers, cycles and hotspots before refactoring or service extraction | Architecture report with target-state notes |
| Developer onboarding acceleration | Generate onboarding guides for teams with high turnover | ONBOARDING.md per repository, refreshed per release |
| Documentation recovery | Regenerate missing architecture docs for legacy systems | ARCHITECTURE.md + diagrams committed by the client |
| Power Platform / Copilot programmes | Provide an MCP-accessible knowledge source about internal code for Copilot Studio agents (1.0) | Configured connector + governance notes |

---

# 20 Definition of Done

The module is complete for 0.3 only when every item below is checked.

**Functional**

- [ ] All MUST requirements in §4 (FR-SCN, FR-ARC, FR-DEP, FR-DOC, FR-DGM) are implemented and traced to at least one automated test.
- [ ] Quick, Standard and Deep profiles run end-to-end on all three fixture repositories.
- [ ] All five documents, four diagrams, JSON exports, review report and ZIP bundle are produced and registered in `generated_reports`.
- [ ] All diagrams pass validation; the fallback path is tested by injecting an invalid diagram.
- [ ] Finding status changes carry forward to the next scan by fingerprint.

**Quality and accuracy**

- [ ] Deterministic outputs for fixtures match golden files exactly (reproducibility).
- [ ] Final published documents contain **zero** file paths or module names absent from scan facts, verified by the Review Agent's deterministic checker across all fixture runs.
- [ ] The self-audit of AI-Portfolio-Command-Center completes with status `completed` or `partial` (warnings justified), and its outputs are reviewed by a human and judged accurate.
- [ ] Unit test line coverage ≥ 80% for `modules/codebase_auditor` and `agents/auditor`; the full test suite passes.

**Resilience**

- [ ] Tested degraded modes: LM Studio down, Ollama down, both down (deterministic-only outputs with visible notices), MCP servers missing (hybrid fallback), undecodable files, permission-denied files, app restart mid-audit (orphan recovery and resume).
- [ ] No placeholder or offline text appears as content in any published report.

**Security and privacy**

- [ ] Read-only guarantee test: the fixture repository's directory hash is identical before and after a Deep audit.
- [ ] Paths outside allowed roots and symlinks escaping the root are refused, with tests.
- [ ] Sensitive files are never opened (verified by instrumentation in tests); redaction patterns have unit tests with positive and negative cases.
- [ ] Non-loopback LLM endpoints are refused unless explicitly allowed; the refusal is tested.
- [ ] MCP calls to tools outside the allowlist are blocked and logged; tested with a stub server advertising write tools.
- [ ] The Mermaid library is vendored; the app makes no external network requests during an audit (verified with a network-disabled test run).

**Performance**

- [ ] NFR-PERF-01 met on the reference hardware (benchmark recorded in release notes).
- [ ] NFR-PERF-02 met for a ~500-file repository with default routing (recorded).
- [ ] The UI remains interactive during an audit; cancel takes effect within one LLM call.

**Integration and operations**

- [ ] Migration 0002 applies automatically on startup to an existing 0.2 database without data loss (tested on a copy of a real `app.db`).
- [ ] The plugin entry, sidebar label and dashboard launcher point to the Codebase Auditor; the MCP server registry is available in Settings with existing records preserved.
- [ ] Model routing, thresholds, allowed roots and privacy options are configurable through `config.yaml` and the Settings view.
- [ ] Logs: agent activity appears in `agents.log`, errors in `errors.log` with scan IDs; no file contents in logs.

**Documentation**

- [ ] README updated (feature, quick start, prerequisites: Node.js and `uv` for MCP servers).
- [ ] `docs/mcp/` contains a setup guide for the Filesystem, Git and SQLite MCP servers, including offline installation.
- [ ] This specification is updated to reflect any approved deviations, and release notes for 0.3 list known limitations.
- [ ] The portfolio artefacts (§19) have measured numbers filled in from the benchmarks.

---

# Appendix A: Integration map with existing code

| Existing element | Change for 0.3 |
|---|---|
| `projects/mcp_auditor/__init__.py` (`PLUGIN`) | Keep slug `mcp_auditor`; rename to "MCP Codebase Auditor", icon 🔎, description updated, status `active`. The seeded `projects` row is updated by migration 0002. |
| `streamlit_pages/mcp_auditor.py` (MCP server registry and health) | Becomes the Codebase Auditor page shell with seven views. The existing registry and health-audit UI moves into Settings → MCP servers, reusing `audit_server()` logic. |
| `app.py` `PAGES` | Label for `mcp_auditor` changes to "🔎 Codebase Auditor". Bootstrap also applies pending migrations. |
| `core_kit/sqlite_store.py` | WAL + busy timeout. |
| `core_kit/llm_client.py` | Structured output, `num_ctx`/options passthrough, per-call temperature. No breaking changes to existing callers. |
| `core_kit/mcp_client.py` | New. |
| `core_kit/migrations.py` | New; `scripts/update.py` delegates to it. |
| `agents/base.py` | Unchanged; structured agents extend it in `agents/auditor/`. |
| `agents/orchestrator.py` | Unchanged; `AuditOrchestrator` follows the same persistence pattern. |
| `modules/codebase_auditor/` | New package: `scanner.py`, `sources.py`, `analyzers/` (python, javascript, manifests, architecture, duplication), `debt/` (rules, registry, scoring), `diagrams.py`, `reports.py`, `routing.py`, `jobs.py`, `models.py`. |
| `prompts/auditor/` | New: five agent prompts + `templates/` for the five documents. |
| `outputs/audits/` | New output root. |
| `assets/vendor/mermaid/` | New vendored library. |
| `tests/` | New `unit/auditor/`, `integration/auditor/`, `fixtures/auditor/` (three repositories + golden files). |
| `requirements.txt` | Add `mcp`; raise `streamlit>=1.37`. |

# Appendix B: Configuration reference

New `auditor` section in `config.yaml` (values shown are defaults):

| Key | Default | Meaning |
|---|---|---|
| `auditor.allowed_roots` | `[<user Documents\Projects>]` | Folders under which repositories may be audited |
| `auditor.source_mode` | `hybrid` | `hybrid`, `mcp` or `native` |
| `auditor.max_files` | `20000` | File count limit before confirmation |
| `auditor.max_file_bytes` | `1048576` | Per-file parse limit |
| `auditor.max_total_bytes` | `2147483648` | Total bytes read per audit |
| `auditor.default_profile` | `standard` | `quick`, `standard` or `deep` |
| `auditor.max_module_summaries` | `40` | Modules summarised individually before batching |
| `auditor.keep_scans_per_repo` | `20` | Retention of detailed rows |
| `auditor.include_authors` | `false` | Include Git author names in reports |
| `auditor.redact_secrets` | `true` | Redact secrets in excerpts (cannot be disabled in client-facing exports) |
| `auditor.allow_remote_llm` | `false` | Permit non-loopback model endpoints |
| `auditor.unload_between_phases` | `false` | Unload Ollama models after their phase |
| `auditor.routing.<tier>` | see §12.3 | Ordered candidates: provider, model, temperature, context_tokens |
| `auditor.thresholds.<rule_id>` | see §4.4 | Per-rule thresholds and enabled flag |
| `auditor.mcp.filesystem.command` | `npx -y @modelcontextprotocol/server-filesystem` | Launch command (root appended automatically) |
| `auditor.mcp.git.command` | `uvx mcp-server-git` | Launch command (`--repository <root>` appended) |
| `auditor.mcp.max_reads` | `{quick: 0, standard: 200, deep: 600}` | Per-audit MCP read budget |

Environment overrides follow the existing `ENV_OVERRIDES` mechanism: `AUDITOR_ALLOWED_ROOTS` (semicolon-separated) and `AUDITOR_SOURCE_MODE`.

# Appendix C: Glossary

| Term | Definition |
|---|---|
| Audit / scan | One execution of the pipeline against one repository snapshot (`scans` row). |
| Facts | Deterministically computed data (inventory, metrics, graphs, findings) that LLM outputs must not contradict. |
| Finding | A single technical-debt or architecture issue produced by a rule. |
| Fingerprint | A stable hash identifying the same finding across scans. |
| Hotspot | A file ranked high by a composite of complexity, size and findings (and churn in 0.4). |
| Hybrid source mode | Native bulk reads plus MCP for Git metadata, targeted reads and verification. |
| MCP | Model Context Protocol: an open protocol through which AI applications access tools and data via servers. |
| Profile | Quick (deterministic only), Standard (full pipeline) or Deep (larger budgets, optional larger model). |
| Tier | A routing class of LLM work (fast, reasoning, writing), each mapped to ordered model candidates. |
