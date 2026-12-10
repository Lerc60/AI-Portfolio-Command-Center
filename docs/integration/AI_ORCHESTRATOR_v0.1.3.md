# AI Orchestrator v0.1.3: Packet Links and Review Trail

Verification packet ids (`VP-T-xxxx-NNN`) are now first-class links.

- **Live status pill:** wherever a packet id appears (in the group chat, on the Verification Evidence card, and in Decision History), it gets a pill showing its verdict, its freshness computed against today's `HEAD`, and its audited commit.
- **Packet Snapshot drawer:** shows the packet's immutable capture-time facts.
- **Review trail:** one hop links task → approved dispatch → audited commit → packet → human decisions.
- **Share to Group Chat:** posts a packet note into the room.

All of it is read-only except Share, which appends a single chat row. No API keys or network; nothing in `src/orchestrator/` imports the MCP Auditor.

## Layers (unchanged, enforced)

| Layer | Files | v0.1.3 |
|---|---|---|
| Evidence | `docs/project/evidence/T-xxxx/VP-T-xxxx-NNN.json` | Read only; freshness is never written |
| Workflow and approvals | `APPROVAL_QUEUE.md`, `ACTIVE_TASKS.md`, `DECISIONS.md` | Read only |
| Conversation | `GROUP_CHAT.md` | Read; **Share** appends one row with no @mention, so it dispatches nothing and logs nothing |

## Files

| File | Change |
|---|---|
| `src/orchestrator/trace_links.py` | **New.** `packet_ids_in`, `PacketRef` / `resolve_packet`, `share_note` / `share_packet`, `ReviewTrail` / `resolve_review_trail`, `drawer_markdown` |
| `streamlit_pages/orchestrator.py` | One new import. Chat pills and drawers, a pill plus Share button and Review trail on the evidence card, an "Evidence (live)" column plus Review trail in Decision History |
| `tests/test_orchestrator_trace_links.py` | **New.** 17 tests; 2 page tests need Streamlit |
| `src/orchestrator/__init__.py` | Version 0.1.3; the pin moved from `test_verification_bridge.py` |

## Behaviour

- **Finding packet ids:** whole `VP-T-dddd-ddd` tokens, in order, without repeats. Look-alikes such as `VP-T-12-001`, `VP-T-0006-01` and `VP-T-0006-005-2` are ignored.
- **Missing or broken packets show a pill instead of raising.** A missing, malformed or mismatched packet shows a NOT FOUND pill, and the trail lists it under problems.
- **Freshness is computed at render.** A chat message citing `VP-T-0006-001` shows CURRENT on Commit A and STALE on Commit B, while the drawer still opens Commit A's exact snapshot (tested with a real git repository; the file's bytes never change).
- **Review trail** (`resolve_review_trail("VP-…" | "D-…")`):
  1. The task from the queue (status, type, recommended and assigned agent, active-since).
  2. The approved dispatch: the task's APPROVE decision and the group-chat message that dispatched it.
  3. For each cited packet: the commit (`audited_sha`, scan context, tree state) and its pill.
  4. Every decision on the task, with those that cite packets spelled out.

  A decision that cites no packet falls back to the task's evidence. Unknown ids, unreadable files and packets cited under the wrong task are listed as problems. The same files and review commit always give the same trail (tested).
- **Share note:** `Verification evidence for T-0001: VP-T-0001-001 · PASSED_WITH_WARNINGS · audited 94c8a2262b64 · 0 blocker(s), 1 advisory warning(s). Freshness when shared: CURRENT. Evidence: docs/project/evidence/T-0001/VP-T-0001-001.json`. The freshness in the text is labelled "when shared"; the feed's pill next to it is always live.

## Limits

- **The prompt text isn't stored.** The "approved prompt" step is the APPROVE decision plus the dispatching chat message. Prompt packets are generated on demand, so the exact text pasted into an agent isn't kept.
- **Decision-to-packet links come from ids written in decision notes,** for example `Verification evidence VP-T-0006-001`. A decision with no id written in its note links to the task's evidence instead.
- **Risk headroom is 0.6 points.** Repository risk is 84.4 against the 85.0 absolute gate. The next change that adds coupling to `streamlit_pages.orchestrator` (#2 hotspot, raw 26.6) will probably cross it. Plan a reviewed baseline and threshold decision, or split the page, before v0.1.4.

## Verification (cloud workspace, Python 3.13, git, no Streamlit)

| Check | Result |
|---|---|
| `tests/test_orchestrator_trace_links.py` | 15 passed, 2 skipped (Streamlit) |
| Full suite | 325 passed; the only failures are the same 5 Streamlit page tests as before |
| Page driven with a stand-in Streamlit module | Pills (including NOT FOUND), drawers, trails from chat, card and history; Share posts one note and leaves `APPROVAL_QUEUE.md` unchanged |
| MCP Auditor drift vs the v0.1.2 baseline | Pass: 0 new cycles; max hotspot delta +1.0 (`src.orchestrator.models`); page +0.97; risk 84.0 → 84.4 (+0.4 ≤ 1.0); new module `trace_links` raw 16.7 |

**Expected on Windows:** `.venv\Scripts\python -m pytest -q` should give **524 passed, 12 skipped**: v0.1.2's 507 plus 17. This assumes the v0.9.0 `.github` files are in place and git is on PATH.
