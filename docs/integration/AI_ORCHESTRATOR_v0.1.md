# AI Orchestrator v0.1: Phase 1 MVP, Human-Governed AI Orchestration

A new subsystem, separate from the MCP Auditor. It routes work to AI agents under the principle **AI recommends → human approves → AI executes**:

```
request → classification → agent recommendation → human approval → prompt → (human runs it) → decision log
```

In v0.1 the "execute" step is manual. The orchestrator produces a complete prompt package, and the human pastes it into the agent. Nothing calls an agent or runs a task.

## Files

**Created**

| File | Purpose |
|---|---|
| `src/__init__.py` | Makes `src` a regular package. This is the first code under `src/`; without it, `src` would be a namespace package. |
| `src/orchestrator/__init__.py` | Package overview and `__version__ = "0.1.0"` |
| `src/orchestrator/models.py` | `TaskType`, `TaskStatus`, `AgentProfile`, `RoutingRecommendation`, `ApprovalTask`, `DecisionRecord`, plus `PromptPackage` |
| `src/orchestrator/registry.py` | Parses `docs/project/AGENTS.md` → `## Agent Profiles`; `AgentRegistry`, `DEFAULT_PROFILES` |
| `src/orchestrator/classifier.py` | `classify_request()`, `recommend_agent()`, `generate_confidence_score()`, `suggest_context_files()` |
| `src/orchestrator/governance.py` | `Governance`: submit, approve, reject, activate, complete, archive; Markdown table storage |
| `src/orchestrator/prompt_generator.py` | `generate_claude_prompt()`, `generate_gemini_prompt()`, `generate_chatgpt_prompt()`, `generate_copilot_prompt()`, plus `generate_local_prompt()` and the `generate_prompt()` dispatcher |
| `streamlit_pages/orchestrator.py` | The Orchestrator page |
| `docs/project/APPROVAL_QUEUE.md`, `ACTIVE_TASKS.md`, `DECISIONS.md` | Governance files (empty tables) |
| `tests/test_orchestrator_models.py`, `test_registry.py`, `test_classifier.py`, `test_governance.py`, `test_prompt_generator.py` | 77 tests |
| `docs/integration/AI_ORCHESTRATOR_v0.1.md` | This report |

**Modified (shared platform files, not the MCP Auditor)**

| File | Change |
|---|---|
| `app.py` | One `PAGES` entry: `"orchestrator": "🤝 AI Orchestrator"` |
| `core_kit/settings.py`, `config.yaml` | New `orchestrator` section (`OrchestratorConfig`). The app version stays 0.7.0; the orchestrator has its own version. |
| `docs/project/AGENTS.md` | New `## Agent Profiles` section, appended. The existing conventions are unchanged. |
| `docs/project/STATE.md`, `HANDOFF.md`, `CURRENT_SPRINT.md` | Updated for this sprint. They are embedded in every prompt, so they must be current. |
| `tests/integration/test_app_smoke.py` | Adds `orchestrator` to the pages that must render without errors |

**MCP Auditor:** unchanged. Every file in `projects/mcp_auditor/` and `streamlit_pages/mcp_auditor.py` is byte-identical before and after (checksums compared). A test checks that nothing under `src/orchestrator/` or the page imports `projects`.

**Database:** unchanged. Governance lives in the Markdown files.

## Design

### Registry: agents from `AGENTS.md`
- **Format:** each `### <Name>` block under `## Agent Profiles` holds five bullets:
  - **Primary Role**
  - **Secondary Role**
  - **Strengths** (separated by `;`)
  - **Invocation Mode**
  - **Context Sources** (separated by `,`)
- **Parsing:** field names are case-insensitive, and the bold markers are optional.
- **Errors:** unknown roles, a missing Primary Role and duplicate names raise `RegistryError`. The page shows that error.
- **Fallback:** when the section is missing, the built-in defaults are used and the page warns.

The starting profiles are judgments, not measurements; edit `AGENTS.md` to change routing.

| Agent | Primary role | Secondary role | Invocation |
|---|---|---|---|
| Claude | Implementation | Architecture | Manual paste |
| Gemini | Research | Roadmap | Manual paste |
| ChatGPT | Documentation | Roadmap | Manual paste |
| Copilot | Bug Fix | Refactoring | Copilot Chat in VS Code |
| Local Models | Validation | Refactoring | LM Studio / Ollama (manual; never executed) |

### Classifier: deterministic keyword rules
- **Classification:**
  - Each task type has a keyword list, matched as whole words: "fix" does not match "fixture". Phrases match across spaces, `_` and `-`.
  - A type's score is its matched keywords; a phrase of two or more words counts double. The highest score wins.
  - Ties go to the more specific kind of work: Bug Fix > Refactoring > Validation > Architecture > Research > Roadmap > Documentation > Implementation.
  - No match means Unknown.
- **Routing:** the first agent whose primary role matches, else the first whose secondary role matches, else `orchestrator.default_agent` (Claude).
- **Confidence:** `0.45 + 0.10 × min(top score, 3) + 0.05 × min(lead over the runner-up, 3)`, multiplied by a role factor (primary 1.0, secondary 0.9, fallback 0.75), and kept within 0.05–0.95. Unknown requests get 0.20.
- **Context files:** only files that exist.
  - Always `STATE.md`, `HANDOFF.md` and `CURRENT_SPRINT.md`, followed by type-specific files: architecture docs for Architecture, `docs/research/*.md` for Research, and so on.
  - Then integration docs and code files the request names, such as `repository_service`, or whose name shares a distinctive word with it ("hotspots" → `hotspot_analyzer.py`).
  - Generic words (repository, service, models…) never pull files in on their own.
  - At most 8 files (`context_file_limit`).
- **Hook:** a classifier function can be passed in as a placeholder for v0.2. It is consulted only when no keyword matches, and the app never passes one.

### Governance: the Markdown files are the store
- **Format:** each file holds one table that the code reads and rewrites. Text above the table survives every write. Cells escape `|` and newlines, and writes are atomic (temporary file, then replace).
- **Status flow:** every step is a human action and appends a row to `DECISIONS.md`.

  ```
  PENDING_APPROVAL ─Approve→ APPROVED ─Move To Active→ ACTIVE ─Mark Complete→ COMPLETED ─Archive→ ARCHIVED
                   ─Reject──→ REJECTED ─────────────────────────────────────────Archive→ ARCHIVED
  ```

- **Rules:** invalid transitions raise `GovernanceError` and record nothing. Every decision needs an approver name.
- **IDs:** task IDs (`T-0001`) and decision IDs (`D-0001`) continue from the highest existing ID.
- **`APPROVAL_QUEUE.md` columns:** the brief's fields, plus **Task Type** (so prompts can be regenerated) and **Assigned Agent** (the human may override the recommendation when submitting or approving).
- **`ACTIVE_TASKS.md` and `DECISIONS.md`:** exactly the columns in the brief.

### Prompt generator: one package per agent
Every package includes:
- `STATE.md`, `HANDOFF.md` and `CURRENT_SPRINT.md` (each trimmed at 12,000 characters);
- the task and its governance status (unapproved tasks are marked as a preview, not to be acted on);
- the files to read;
- four scope rules;
- the expected output for the task type.

| Agent | Layout |
|---|---|
| Claude | XML-tagged sections |
| Gemini | Markdown sections, and an extra instruction to cite sources |
| ChatGPT | Markdown sections: role, governance, task, output and rules first, then context |
| Copilot | `#file:` references instead of embedded documents |
| Local Models | Compact, with documents trimmed to 3,000 characters for small context windows |

Unknown agent names get the ChatGPT-style prompt, relabelled.

### Orchestrator page
- **New Request:**
  1. Describe the task, then click **Classify**. The page shows:
     - **Classification Result:** the task type and matched keywords.
     - **Recommended Agent:** the reason, and alternatives.
     - **Confidence.**
     - **Suggested Context.**
     - **Prompt Preview:** an agent selector, which defaults to the recommendation.
  2. Click **Submit to approval queue**.
- **Approval Queue:**
  - A table of tasks (archived ones are hidden unless ticked), an **Approver** name, a task picker, and an optional note.
  - Only the buttons valid for the task's status appear: **Approve** (with **Assign agent**), **Reject**, **Move To Active**, **Mark Complete** or **Archive**.
  - Decision buttons stay disabled until an approver is entered.
- **Active Tasks** and **Decision History** tables.
- **Copy Prompt:** shows the task's prompt package. Streamlit cannot write to the clipboard from the server, so copying uses the code block's built-in copy icon, and **Download prompt** saves a `.md` file.

## Acceptance criteria
| # | Criterion | Status |
|---|---|---|
| 1 | User enters request | ✅ |
| 2 | System classifies request | ✅ tested on 10 request shapes plus edge cases |
| 3 | System recommends agent | ✅ primary / secondary / fallback routing tested |
| 4 | System identifies context files | ✅ tested on a synthetic project tree |
| 5 | System generates prompt | ✅ all five layouts tested |
| 6 | Task enters approval queue | ✅ |
| 7 | Human approves or rejects | ✅ |
| 8 | Task moves to active list | ✅ |
| 9 | Decision recorded | ✅ every human action, with approver and outcome |
| 10 | All tests pass | ⏳ 74 of 77 new tests pass in the cloud workspace; 3 page tests (and the app smoke test) run only on Windows |
| 11 | No MCP Auditor functionality modified | ✅ checksums identical; import test |

## Verification
- **Tests:** 77 new tests in total.

  | File | Tests |
  |---|---|
  | `test_orchestrator_models.py` | 8 |
  | `test_registry.py` | 8 |
  | `test_classifier.py` | 25 |
  | `test_governance.py` | 26 |
  | `test_prompt_generator.py` | 10 |

- **Cloud run:** 74 of the new tests pass, along with every non-UI test from before (298 non-UI tests in all).
- **Pending on Windows:** the three page tests, plus one new smoke-test case (`orchestrator` was added to its page list). They need Streamlit, which this environment cannot install.
- **Stand-in run:** the page was run end to end against a recording stand-in for Streamlit, from an empty queue through classify, submit, approve (disabled without an approver), activate, copy prompt and complete. Each step wrote the right decision and active-list row.
- **Expected full suite on Windows: 333 passed** (255 + 77 new tests + 1 new smoke-test case).

## Known limitations
- **Keyword rules only.** "Write tests for the exporter" is Validation ("tests") rather than Implementation. The human can still choose another agent before submitting or when approving.
- **Concurrent writes.** Two browser sessions approving at the same moment could overwrite each other's change. The app is single-user.
- **No clipboard button.** Copying uses Streamlit's built-in copy icon.
- **Unmeasured profiles.** The agent profiles are starting judgments; nothing measures how well each agent performs a task type yet.
- **Live governance history.** Governance files under `docs/project/` are committed with the project, so the task history becomes part of git history. That is intended for audit, but it means the queue is shared by everyone working on the repository.
