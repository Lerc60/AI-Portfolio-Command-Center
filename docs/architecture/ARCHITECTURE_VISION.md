# AI Portfolio Command Center Architecture Vision

**Status** Proposed strategy with an observed current-state baseline  
**Current baseline** Application version 0.2.0 as declared in `config.yaml`  
**Planning horizons** 0.3, 0.5, and 1.0

## System vision

AI Portfolio Command Center is a local-first workspace for inspecting repositories and running focused AI workflows. A developer can inventory a project, choose a workflow, and return to its results with enough context to understand how they were produced. Repository scanning, indexing, and presentation remain available without a running model server. When a workflow uses a model, the selected provider, inputs, and outcome are visible in its run record.

The application should remain straightforward to install on one workstation. Streamlit is the primary interface, SQLite is the authoritative store for local state, and the file system holds exported artifacts. Ollama, LM Studio, and ComfyUI are optional local runtime dependencies for workflows that need them.

## Current State

The working project includes a Streamlit dashboard, project discovery, a shared Core Kit, and SQLite initialization. The local MCP Auditor page exposes separate **Repository Scanner** and **MCP Servers** tabs. The scanner records file metadata and scan counts. Its schema contains `repositories`, `repository_files`, and `scan_history`. A `dependencies` table is also present. Manifest ingestion and dependency reporting are treated as roadmap work until the end-to-end behavior is verified.

Research Factory runs five agents sequentially. Each stage receives the previous stage's output, and the orchestrator persists run status and collected outputs in `agent_runs`. A completed run stores its final report in `reports`. RAG Knowledge Hub, Plex Metadata Engine, and Image Studio have distinct Streamlit entry points. Their release readiness should be assessed independently of page availability.

| Module | Responsibility | Key dependencies |
| --- | --- | --- |
| Dashboard and Streamlit pages | Navigation, input collection, status, charts, and result presentation | Project registry, feature services, configuration |
| Project registry | Tool identity, discovery, and links to feature pages | Project metadata in `projects/` |
| Repository Scanner | Local traversal, exclusion rules, language detection, indexing, and statistics | File system and SQLite through Core Kit; Plotly at the UI boundary |
| MCP Servers | Server registry and reachability checks | SQLite and configured endpoints or local executable lookup |
| Research Factory | Sequential research, analysis, writing, review, and QA | Orchestrator, model client, SQLite, and export helpers |
| Knowledge Hub, Plex, and Image Studio | Retrieval, media metadata workflows, and image generation | Feature-specific storage and provider clients |
| Core Kit | Configuration, logging, persistence, model access, and exports | SQLite, local file system, and optional provider endpoints |

```mermaid
flowchart TD
    UI["Streamlit dashboard and pages"] --> Registry["Project registry"]
    UI --> Scan["Repository Scanner"]
    UI --> Research["Research Factory orchestrator"]
    UI --> Tools["Knowledge Hub, Plex, and Image Studio"]
    Scan --> FS["Local repository folders"]
    Scan --> Core["Core Kit"]
    Research --> Core
    Tools --> Core
    Core --> DB["SQLite"]
    Core --> Providers["Ollama, LM Studio, and ComfyUI"]
```

### Current repository data flow

1. A user submits a local folder through the scanner tab. The scanner validates the root, traverses directories, applies exclusions, and classifies files by extension.
2. The service writes the repository identity, latest file snapshot, and scan history in one SQLite transaction. Unreadable entries are logged and can yield a partial result. A failed database transaction preserves the preceding committed snapshot.
3. The page reads the stored file list and aggregates for the summary cards, file table, and language chart. Scan history preserves aggregate counts. Detailed historical file snapshots are a future capability.

## Version 0.3 — Repository inventory

Make repository inventory a dependable foundation for later workflows. Preserve separate scan and server-health workflows within MCP Auditor, and surface scan outcomes in the dashboard.

- Establish a clear repository and scan identity. Keep inventory results scoped to the selected repository, and show when a scan was partial.
- Verify and, where needed, complete manifest ingestion into the existing dependency schema. Start with Python and JavaScript manifest families, capture the source manifest with each declared dependency, and report parse failures independently of file indexing.
- Keep ingestion deterministic. Missing model providers should have no effect on scanning, dependency inventory, or charting.
- Validate schema upgrades against both an existing database copy and an empty database. Document the snapshot and rescan behavior.

**Exit criteria** A user can scan, rescan, and inspect file and dependency metadata from a Windows workstation. A malformed manifest leaves the file index usable, and a failed database write preserves the prior committed index.

```mermaid
flowchart TD
    Input["Repository folder"] --> Files["File metadata scan"]
    Input --> Manifests["Manifest parsing"]
    Files --> Inventory["Repository inventory service"]
    Manifests --> Inventory
    Inventory --> Store["SQLite inventory and scan history"]
    Store --> Views["File, language, and dependency views"]
```

## Version 0.5 — Tracked workflows and evidence

Introduce a shared workflow model for longer-running operations. Begin with Research Factory and one opt-in repository assessment. Use indexed inventory as a reproducible input, with bounded reads of user-approved files only when the assessment needs source excerpts.

- Store the workflow type, input references, stage outcomes, timestamps, provider and model identity, and output references. Associate repository assessment results with a specific scan or immutable input record.
- Give the UI a job ID and show progress from persisted state. Run longer operations through a local worker so they can survive a Streamlit rerun. Define cancellation, retry, and recovery behavior for interrupted jobs.
- Keep deterministic observations separate from model interpretations in persisted results. Attach file or manifest references to observations and mark findings that require review.
- Maintain model selection behind the shared client. Report provider unavailability explicitly for model-dependent work and keep repository inventory usable.

**Exit criteria** A user can leave and reopen a running workflow, inspect the outcome of each stage, and trace a repository finding back to its input. Retries preserve an intelligible history and produce a single published result per successful attempt.

```mermaid
flowchart TD
    UI["Streamlit workflow controls"] --> Run["Workflow service"]
    Run --> State["Persisted jobs and stage history"]
    State --> Worker["Local worker"]
    Worker --> Evidence["Indexed inventory and approved excerpts"]
    Worker --> Agents["Workflow stages and local models"]
    Evidence --> Results["Findings and source references"]
    Agents --> Results
    Results --> State
```

## Agent responsibilities

| Role | Responsibility | Expected output |
| --- | --- | --- |
| Research | Gather material from the sources authorized for the workflow and note evidence gaps | Source notes and open questions |
| Analyst | Compare evidence, explain implications, and qualify uncertainty | Findings linked to supporting inputs |
| Writer | Assemble findings into the requested deliverable | Draft report or assessment |
| Reviewer | Check evidence alignment, relevance, and completeness | Review findings and requested revisions |
| QA | Check required sections, references, formatting, and acceptance criteria | Final quality assessment |
| Orchestrator | Own stage order, state, provider selection, retries, and persistence | Traceable run record and final result reference |

The roles describe intended contracts. Today, Research Factory passes text between stages in a fixed sequence. By 0.5, stage inputs and outputs should carry explicit references. The orchestrator is the authority for run state. Agents receive scoped context and return results to the workflow. Human approval is required for operations that would change source repositories or publish externally.

## Version 1.0 — Stable extensible platform

Deliver the Command Center as a supported single-workstation application. Keep UI, feature services, workflow runtime, and infrastructure adapters in one deployable project with explicit dependency boundaries.

| Boundary | Target responsibility |
| --- | --- |
| Presentation | Streamlit calls feature services and renders saved state through read interfaces |
| Feature services | Own repository, research, knowledge, media, and image operations and their validation |
| Workflow runtime | Own job execution, stage state, input references, review decisions, and recovery |
| Infrastructure adapters | Provide SQLite, artifact storage, model access, and approved external integrations |
| Project registry | Declare available tools and their prerequisites so the dashboard can explain unavailable capabilities |

```mermaid
flowchart TD
    UI["Streamlit presentation"] --> Services["Feature services"]
    Registry["Project registry"] --> UI
    Services --> Runtime["Workflow runtime"]
    Services --> Ports["Storage and provider interfaces"]
    Runtime --> Ports
    Ports --> SQLite["SQLite state and history"]
    Ports --> Artifacts["Local artifact files"]
    Ports --> Models["Local model providers"]
    Ports --> Integrations["Approved integration adapters"]
```

Feature services depend on storage and provider interfaces. Adapters implement those interfaces. Agents and workers operate without importing Streamlit. Repository inventory can be consumed through a read interface that preserves the scanner's ownership of its tables. Provider adapters contain endpoint details and translate provider failures into workflow outcomes.

### Data ownership and lifecycle

| Data | Authoritative location | Lifecycle |
| --- | --- | --- |
| Repository identity, current files, and dependencies | SQLite inventory tables | Update on a committed scan |
| Historical workflow inputs and outcomes | SQLite run and evidence records | Retain the input version needed to explain a published result |
| Reports and generated assets | Local artifact files with SQLite references | Track type, location, originating run, and retention policy |
| Defaults and machine-specific settings | Configuration file and environment overrides | Keep secrets out of exported reports and diagnostic logs |
| Operational diagnostics | Local rotating logs and persisted job status | Support troubleshooting and retain enough context to diagnose failures |

**Exit criteria** A clean installation, supported database upgrade, backup and restore, provider-offline operation, and recovery from an interrupted workflow are documented and verified. Feature contracts and plugin prerequisites are stable enough for another contributor to extend the platform. SQLite and a local worker remain the baseline. Revisit distributed execution or shared storage when measured workloads or collaboration requirements justify the change.
