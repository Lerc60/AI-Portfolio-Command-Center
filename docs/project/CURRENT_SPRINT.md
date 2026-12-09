# Current Sprint: AI Orchestrator v0.1, Phase 1 MVP (Human-Governed AI Orchestration)

_Status as of 2026-12-08: **implementation complete, awaiting Windows test run and commit.** MCP Auditor v0.7.0 is committed and unchanged._

## Also in progress: MCP Auditor Sprint 7 (v0.8.0)

- **TASK-001** (headless CLI), **TASK-002** (CLI tests) and **TASK-003** (GitHub Action and workflow) are written; see `docs/integration/CLI_QUALITY_GATE_v0.8.0.md`.
- **To close:**
  1. Run `.venv\Scripts\python -m pytest -q` (expect 362 passed, 5 skipped).
  2. Commit.
  3. Open a pull request to `main` to see the first real Actions run.
- **Still open:** TASK-004 (validation), TASK-005 (release notes and CLI guide) and TASK-006 (architecture review).

## Goal
Build the governance layer and routing framework for orchestrating Claude, Gemini, ChatGPT, Copilot and local LM Studio / Ollama models:

```
task classification → agent recommendation → human approval → prompt generation → execution (by hand) → decision logging
```

Principle: **AI recommends → human approves → AI executes.** In v0.1 the human runs the prompt; nothing executes automatically.

## Scope delivered
| Brief item | Delivered as |
|---|---|
| `src/orchestrator/` models, registry, classifier, governance, prompt_generator, `__init__` | Done, plus `src/__init__.py` |
| Models: AgentProfile, RoutingRecommendation, ApprovalTask, DecisionRecord, TaskStatus, TaskType | `models.py`, plus PromptPackage |
| Registry parses AGENTS.md (Claude, Gemini, ChatGPT, Copilot, Local Models) | `## Agent Profiles` section appended to `AGENTS.md` |
| `classify_request`, `recommend_agent`, `generate_confidence_score`, `suggest_context_files` | Deterministic keyword rules; LLM hook placeholder only |
| Statuses PENDING_APPROVAL … ARCHIVED | Enforced transitions; each step is a human decision |
| APPROVAL_QUEUE.md, ACTIVE_TASKS.md, DECISIONS.md | `docs/project/`; the brief's fields (the queue adds Task Type and Assigned Agent) |
| Claude / Gemini / ChatGPT / Copilot prompt generators | Plus local models and a dispatcher |
| Orchestrator page with all the brief's sections and buttons | `streamlit_pages/orchestrator.py`, in the sidebar |
| Five test files | 77 tests |

## Acceptance criteria
| # | Criterion | Status |
|---|---|---|
| 1–9 | Request → classify → recommend → context → prompt → queue → approve/reject → active → decision | ✅ tested in the engine; page flow checked with a Streamlit stand-in |
| 10 | All tests pass | ⏳ expected **333 passed** on Windows (298 non-UI tests pass in the cloud workspace) |
| 11 | No MCP Auditor functionality modified | ✅ MCP Auditor files byte-identical; import test |

## To close the sprint
1. Run `.venv\Scripts\python -m pytest -q`. Expect 333 passed.
2. Open **🤝 AI Orchestrator**, classify a real request, submit it, then approve and activate it.
3. Review the agent profiles in `docs/project/AGENTS.md` and change any roles you disagree with.
4. Commit, e.g. `AI Orchestrator v0.1 - Phase 1 MVP`.
5. Update `STATE.md` with the commit and test count.

## Stop condition and non-goals
Stop when the governance files exist, the page exists, and classification, prompt generation, the approval workflow and the tests all work.

**Do not begin v0.2.** Out of scope:
- LM Studio or Ollama execution;
- LangGraph, CrewAI or AutoGen;
- an MCP server;
- embeddings or semantic routing;
- agent-to-agent handoffs;
- automatic execution;
- multi-step pipelines.
