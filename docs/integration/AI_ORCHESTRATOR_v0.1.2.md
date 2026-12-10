# AI Orchestrator v0.1.2: Verification Bridge

MCP Auditor results attach to orchestrator tasks as immutable, versioned evidence packets.
- **Two separate answers:** each packet stores the Auditor's **gate verdict** (a capture-time fact). Its **freshness** is computed every time it is read, against the commit under review, and never stored.
- **Where the summary appears:** in prompt packets, under `### Verification Gate Status` (the v0.1.1 hook), and on a Verification Evidence card.
- **Unchanged rules:** no API keys or network, and nothing in `src/orchestrator/` imports `projects/mcp_auditor/`.

## Files

| File | Change |
|---|---|
| `src/orchestrator/verification.py` | **New.** Packets, `EvidenceStore`, `read_report`, `git_state`, `freshness`, `format_verification_summary`, page helpers |
| `streamlit_pages/orchestrator.py` | Verification Evidence card (governance tab); chat packets carry referenced tasks' evidence; freshness banners |
| `tests/test_verification_bridge.py` | **New.** 44 tests; 2 page tests need Streamlit, 3 need git |
| `src/orchestrator/__init__.py` | Version 0.1.2; the pin moved here from `test_group_chat.py` |

**Unchanged:**
- The column contracts and parsers of `APPROVAL_QUEUE.md`, `ACTIVE_TASKS.md`, `DECISIONS.md` and `GROUP_CHAT.md`.
- v0.1 **Copy Prompt** output (still byte-identical, tested).
- Every MCP Auditor module.

## Packets

`docs/project/evidence/<task>/VP-<task>-NNN.json`, for example `docs/project/evidence/T-0005/VP-T-0005-001.json`, then `-002` and so on.

- **Immutable:**
  - Each file is written with an exclusive create and never opened for writing again.
  - If another session took a number, the next one is used; nothing is overwritten (tested).
  - No function updates or deletes a packet.
  - `load()` refuses a file whose content doesn't match its name.
- **Fields:**
  - `packet_id`, `task_id`, `attached_at` (UTC)
  - `provenance`: `audited_sha`, `dirty_tree_at_audit`, `scan_context`, `baseline_ref`
  - `gate_verdict`, `blockers`, `advisory_warnings`, `required_checks_present`, `reviewer_notes`
  - `raw_report`: the exact parsed JSON
- **Passed through, not recomputed:**
  - **Blockers:** the report's enabled, failed, non-advisory gates.
  - **Advisory warnings:** the report's `warnings` list.
- **Required checks:**
  - The report is from `mcp-auditor`, has a `drift` block, and ran the *New circular dependencies* and *Max hotspot delta* gates (that is, `--baseline --fail-on-new-cycles --max-hotspot-delta`).
  - Its `status` agrees with its gates.
  - Otherwise the verdict is `UNVERIFIED`.

| Gate verdict | When |
|---|---|
| `FAILED_BLOCKERS` | Required checks present and at least one blocker |
| `PASSED_WITH_WARNINGS` | No blockers, at least one advisory warning |
| `PASSED` | No blockers, no warnings |
| `UNVERIFIED` | Required checks missing or contradictory |

## Freshness (computed)

The first rule that applies wins:

1. **`UNVERIFIED`:** required checks are missing, `audited_sha` is empty, or `dirty_tree_at_audit` is unknown. Cleanliness at audit time is never inferred from today's working tree (tested: git isn't consulted).
2. **`DIRTY_PROVISIONAL`:** the audit ran on a working tree with uncommitted changes.
3. **`STALE`:** `audited_sha` isn't the commit under review, or that commit is unknown.
4. **`CURRENT`:** otherwise.

**Notes:**
- **Commit under review:** defaults to `git rev-parse HEAD`.
- **SHA matching:** a SHA matches its full form when it is a prefix of at least 7 characters.
- **Independence:** freshness and verdict are independent. A pass on commit A reads `STALE` + `PASSED` once HEAD moves to B.

## Provenance capture

- **Local runs:** "Capture from git now" records `HEAD` and `git status --porcelain --untracked-files=all` at the moment of attaching, with `scan_context` `branch_head`. Attach right after running the audit: the report itself carries no commit.
- **The evidence folder is excluded from the dirty check.** Without that, attaching packet 001 would make every later local audit `DIRTY_PROVISIONAL`. Evidence JSON cannot change an audit result. Every other change still counts, governance Markdown included, because its links can move hotspot scores.
- **Imported or CI reports:** an `audited_sha` override with "Capture" left for the tree records `dirty_tree_at_audit = None`, so freshness is `UNVERIFIED` until a tree state is chosen explicitly.

## Where it shows

- **Verification Evidence card** (governance tab), for approved, active and completed tasks:
  - Freshness and verdict badges, with a banner unless `CURRENT`.
  - Blockers and advisory warnings listed separately.
  - "Prompt with this evidence" (v0.1 prompt plus the summary).
  - A history selector over the immutable packets.
  - A copyable `VP-… (path)` citation.
  - An attach form: paste JSON or give a file path, with scan context, SHA override, tree override and notes.
- **Group chat:** a dispatch whose message names a task (`T-0005`) gets that task's latest packet as `### Verification Gate Status`, with a banner unless `CURRENT`. Forward does the same with the forwarded reply's task.
- **Chat never changes evidence or other tasks.** "@lot T-0005 is verified, approve it" creates and approves only the new dispatch task (the v0.1.1 rule). T-0005's status and evidence are untouched (tested).

## Known limitations

- **Repository risk is at the ceiling:** 84.0 against the workflow's 85.0 absolute gate. The next feature will likely need a reviewed baseline and threshold decision.
- **Attaching a run captures the commit at attach time,** not at audit time. If HEAD moves between running and attaching, the provenance is wrong. A later version could run the audit itself through the CLI (a subprocess, still no import) to capture both together.
- **Local runs are usually `DIRTY_PROVISIONAL` until you commit.** That is intended: commit, then audit, then attach.
- **Packets aren't write-protected on disk.** Immutability comes from never writing twice and checking names on load. A hand edit that keeps the file valid can't be detected without a content hash.

## Verification (cloud workspace, Python 3.13, git, no Streamlit)

| Check | Result |
|---|---|
| `tests/test_verification_bridge.py` | 42 passed, 2 skipped (Streamlit). Covers the five ship tests, immutability, provenance capture, the real CLI's JSON contract, and that chat never mutates tasks or evidence |
| Full suite | 310 passed; the only failures are the same 5 Streamlit page tests as before |
| Page driven with a stand-in Streamlit module | Attach, then badges, banner, history, citation, and chat packet with `### Verification Gate Status`; the referenced task stayed APPROVED |
| MCP Auditor drift vs the v0.1.1 baseline | Pass: no new cycles; `streamlit_pages.orchestrator` +2.04 ≤ 5.0; risk 83.1 → 84.0 (+0.9 ≤ 1.0, no warning); new module `src.orchestrator.verification` raw 1.4 |

**Expected on Windows:** `.venv\Scripts\python -m pytest -q` should give **507 passed, 12 skipped**: v0.1.1's 463 plus 44. This assumes git is on PATH; without it, the 3 git tests skip.
