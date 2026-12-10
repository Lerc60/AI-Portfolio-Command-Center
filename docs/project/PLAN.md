# Project Plan and State (D-0030)

Last updated: 2026-12-10 00:36 CT by Claude. Repository HEAD at update: `82369e3` (origin/main matches). Rev 3: Gate 5 protocol confirmation, score verifier, 5a and Phase 0 status.

This file is the hand-maintained source of project state. A fresh session should be able to read it and know what is happening without chat history. It is public on GitHub: nothing confidential goes here, and no Gate 5 fault or answer-key detail ever does.

## How to read this file

- **Critical Path:** the D-0030 steps, numbered as in Andrew's D-0030 sequence (source below). A step can have sub-steps (4a, 5a and so on).
- **Status values:** PENDING, IN PROGRESS, BLOCKED, DONE. More than one row can be IN PROGRESS. Each IN PROGRESS row names, in Blocker, who it is waiting on.
- **DONE:** the work is verified and its closure is recorded. Verified work with no closure record stays IN PROGRESS, waiting on whoever records closure.
- **Owner:** the lane that is accountable for the step. TBD means no owner has been assigned.
- **Blocker:** what stops the step right now. "None" if nothing does.
- **Evidence:** a commit, a VP- packet, a D- or T- ID, or a room or tracker ID (PERC-, CLAUDE-, ANDREW-). Every DONE row needs one.

Numbering source: Andrew, "Re: D-0030 / Project Status Check", 2026-12-09 19:38 CT:
"1. Repo move out of OneDrive 2. Release commit 3. `.gitattributes` + renormalization commit 4. v0.1.3 sign-off validation 5. Blind Gate 5 review 6. First Point of Confusion analysis 7. Remediation planning 8. v0.1.4 scope"

Some later room messages refer to the v0.1.3 sign-off as "Step 5". This file follows the numbered list above. Lot to confirm (see Open questions).

## Critical Path

| Step | Title | Owner | Status | Blocker | Evidence |
|------|-------|-------|--------|---------|----------|
| 1 | Repo move out of OneDrive to C:\Projects | Perc | DONE | None | PERC-043 (15,568 of 15,568 files identical, git fsck clean); PERC-041 (stale .COMMIT_EDITMSG.swp removed before release) |
| 2 | Release commit (MCP Auditor v0.9.0, AI Orchestrator v0.1.3) | Perc | DONE | None | `b065f0b`; PERC-047; verified by Claude; pushed (PERC-087), confirmed on GitHub by Claude (PERC-095) |
| 3 | .gitattributes and renormalization commit | Perc | DONE | None | `4564971`; PERC-057, PERC-063; verified by Claude; check_ledgers PASS |
| 4 | v0.1.3 sign-off validation | Lot | IN PROGRESS | Waiting on Lot to record closure of 4a and 4b | See 4a and 4b |
| 4a | C1: drift baseline refresh (Commit A) | Lot | IN PROGRESS | Verified and pushed. Waiting on Lot: no closure record found in the tracker | `e6f7910`; PERC-089 to PERC-095; baseline reproduced byte-identical by Claude; confirmed on GitHub by Claude |
| 4b | C2: v0.1.3 sign-off run (Commit B) | Lot | IN PROGRESS | Verified and pushed. Waiting on Lot: no closure record found in the tracker (PERC-119) | `82ac3f0`; task T-0007, packet VP-T-0007-001, decisions D-0025 to D-0027; PERC-102 to PERC-108; verified and confirmed on GitHub by Claude. T-0006 (D-0018 to D-0021) is a superseded attempt: archived before its evidence could be attached, redone as T-0007, its ledger rows kept unchanged |
| 5 | Blind Gate 5 review | Andrew | IN PROGRESS | Waiting on 5a | See 5a to 5e |
| 5a | Gate 5 documents: protocol, launch package, seal template | Lot | IN PROGRESS | Committed and pushed; post-push verification PASS. Waiting on Lot to record closure | `82369e3`; PERC-127; commit approved: decided by Andrew, relayed by Lot 2026-12-10; post-push verification PASS by Claude on GitHub (Claude, "Re: PERC-127 follow-up / post-push verification and Rev 3 plan", 2026-12-10 00:31 CT; accepted by Lot 00:32 CT) |
| 5b | Fault rebuild: fault design and answer key, including scoring rules | Lot | PENDING | Waits for 5a | None yet |
| 5c | Fault injection, packaging and sealing | Andrew | PENDING | Waits for 5b. Also open: zip compatibility (PowerShell 7 or a test-open; the reviewer's tool must accept a zip) | None yet |
| 5d | Blind review | Cold reviewer | PENDING | Waits for 5c (SEAL.md committed with status SEALED). Chat checks the reviewer environment before launch | None yet |
| 5e | Reveal and scoring | Lot | PENDING | Waits for 5d. Score verifier: Chat | None yet |
| 6 | First Point of Confusion analysis | Chat | PENDING | Waits for 5e | None yet |
| 7 | Remediation planning | TBD | PENDING | Waits for 6. Owner not assigned | None yet |
| 8 | v0.1.4 scope | Andrew | PENDING | Waits for 7. New scope is reserved to Andrew (ANDREW-002) | None yet |

## Off-path items

| Item | Title | Owner | Status | Blocker | Evidence |
|------|-------|-------|--------|---------|----------|
| Tag | Tag v0.1.3 at `82ac3f0` (optional) | Andrew | PENDING | Andrew's decision. Tags are reserved to Andrew (ANDREW-002) | None yet |
| CLAUDE-011 | Restore LF in 4 working-copy files (no commit) | Andrew | PENDING | Andrew to approve, defer or reject | CLAUDE-010 diagnosis, verified under PERC-076 |
| Phase 0 | This file (PLAN.md), docs-only exception to the freeze | Lot | IN PROGRESS | Committed and pushed; post-push verification PASS. Waiting on Lot to record closure | Approved by Andrew 2026-12-10 00:00 CT (see Authority); `82369e3`; PERC-127; post-push verification PASS by Claude (2026-12-10 00:31 CT; accepted by Lot 00:32 CT) |
| Phase 1 | Generated STATUS.md, publish_state.py, new ledger checks; routing model Owner, Executor, Verifier, Waiting_On | TBD | PENDING | After Gate 5 (Andrew, 2026-12-10 00:00 CT) | Design accepted by Lot 2026-12-10 |

## Freeze rule

Freeze rule (D-0030): from the v0.1.3 sign-off commit `82ac3f0` until Gate 5 results are recorded, nothing lands on main except (1) docs/project/PLAN.md and (2) files under docs/project/gate5/. Every such commit requires Andrew's approval before it is made. Sources: Andrew, 2026-12-10 00:00 CT: "Treat this as a docs-only exception during the freeze." ANDREW-002 reserves to Andrew: "Anything related to Gate 5."

## Authority

Quoted from Andrew's own messages, except where an entry says it is a Perc proposal approved by Andrew or a decision relayed by Lot. Where a record exists only as a room message, its date and time are given.

**ANDREW-002, "Andrew out of the execution loop", 2026-12-09 21:42 CT (amends ANDREW-001):**
- "Agents may now execute without asking me, inside scope I have already approved: Commits, pushes, and other repo or machine steps, once the step has passed independent verification. The agent who executes does not verify its own work."
- "Still reserved for me: New scope, including starting v0.1.4 work. Architecture or governance changes, and any new D- decision. Anything related to Gate 5. Tags and releases, deleting history, force-pushes."
- "Approved scope plus passed verification means go. No separate ask."
- "Contact me only for a reserved item, a failed verification, or a step only I can do, such as a sign-in."
- "Lot logs executed steps in the tracker. Perc may still flag and hold."

**ANDREW-001, "Delegated decision authority", 2026-12-09:** "Lot is my delegate for decisions while I'm unavailable." Lot may decide "Sequencing and reprioritization within scope I've already approved", "Unblocking: who acts next, and whether a step proceeds or waits" and "Routine room items". "If it's unclear whether something falls inside this authority, it doesn't. Hold it for me."

**PERC-044 (Perc proposal, approved by Andrew 2026-12-09; Perc's resolution text, not Andrew's words):** "delegation active only after Andrew posts "Away", ends when he posts "Back". Without an Away notice, Andrew is available and delegation is inactive."

**PERC-045 (Perc proposal, approved by Andrew 2026-12-09; Perc's resolution text, not Andrew's words):** "Perc flag sets Status Deferred and Notes "Flagged by Perc: REASON". No action on a Deferred delegated decision until Andrew reviews."

**Gate 5 decisions, Andrew, 2026-12-09 23:57 CT:** "4a: No web access during review." "4b: Lot designs the fault and answer key. Andrew executes the fault injection and sealing steps. Reviewers remain blind."

**Gate 5 Protocol:** approved by Andrew "as a working draft for D-0030 execution", as reported by Lot on 2026-12-09 23:48 CT. Confirmed: decided by Andrew, relayed by Lot 2026-12-10.

**Gate 5 score verifier:** Chat. Decided by Andrew, relayed by Lot 2026-12-10.

**Phase 0, Andrew, 2026-12-10 00:00 CT:** "Phase 0 approved." "Treat this as a docs-only exception during the freeze."

## Gate 5 confidentiality

No answer key or fault detail goes into Git, GitHub, OneDrive, Drive, the tracker or the room until the reveal. See docs/project/gate5/GATE5_PROTOCOL.md.

## Artifact Registry

| Artifact | Location | Owner | Notes |
|----------|----------|-------|-------|
| Repository (working copy) | `C:\Projects\AI-Portfolio-Command-Center` | Andrew | The only working copy. Commits are made here. |
| Repository (remote) | https://github.com/Lerc60/AI-Portfolio-Command-Center (branch main) | Andrew | Publicly readable. |
| Old repository copy | old OneDrive copy (stale, do not use) | Andrew | Superseded by step 1. |
| This plan | docs/project/PLAN.md | Owner of the step being changed | Update the step's row in the same commit as the work. |
| Governance ledgers | docs/project/APPROVAL_QUEUE.md, ACTIVE_TASKS.md, DECISIONS.md | Orchestrator (Andrew approves) | Append-only by convention. Checked by scripts/check_ledgers.py. |
| Group chat ledger | docs/project/GROUP_CHAT.md | Orchestrator | Orchestrator dispatch messages only, not the room's full history. |
| Verification packets | docs/project/evidence/T-xxxx/VP-T-xxxx-NNN.json | Executor of each task | Immutable. Current: VP-T-0007-001. |
| Ledger checker | scripts/check_ledgers.py | Claude | Default mode is strict (CRLF fails). |
| Drift baseline | .mcp-auditor-baseline.json | Executor of 4a | Refreshed in `e6f7910`. Risk 84.4 against the 85.0 ceiling. |
| CI quality gate | .github/workflows/mcp-auditor-gate.yml | Andrew | Runs on pull requests and manual runs only, not on push. |
| Gate 5 protocol | docs/project/gate5/GATE5_PROTOCOL.md | Lot | DRAFT. Method only. |
| Gate 5 launch package | docs/project/gate5/LAUNCH_PACKAGE.md | Lot | Never given to the reviewer. |
| Gate 5 seal | docs/project/gate5/SEAL.md | Andrew | Hashes only. Status UNSEALED. |
| Gate 5 results | docs/project/gate5/results/ | Lot | Created after the review ends. |
| Gate 5 review copy | `C:\Gate5\review\` | Andrew | Outside the repo. Never connected to an agent session. |
| Gate 5 sealed key | `C:\Gate5\sealed\` | Andrew | Location only. Contents known to Lot and Andrew. |
| Open Items Tracker | Google Drive: My Drive > AI Optimization Tools > Open Items Tracker | Lot | Coordination only. Not governance evidence. Next IDs tab assigns AUTHOR-NNN IDs. |
| Step evidence folders | `C:\Projects\_step3-backup`, `C:\Projects\_c1-evidence`, `C:\Projects\_c2-evidence` | Perc | Local evidence for steps 3, 4a and 4b. Outside the repo. |

## Open questions

- Step numbering: some room messages call the v0.1.3 sign-off "Step 5". This file uses Andrew's numbered list, where it is step 4. Lot to confirm.
- Chat's Gate 5 duties are recorded as assigned by Lot on 2026-12-10 00:15 CT (environment check before 5d, owner of step 6). Lot or Andrew to confirm the exact scope.

## How to update

1. Change only the rows your step touches, in the same commit as the work.
2. Every IN PROGRESS row names who it is waiting on. Every BLOCKED or PENDING row names its blocker. Every DONE row names its evidence.
3. A step is DONE only when it is verified and its closure is recorded.
4. Update the "Last updated" line.
5. Never put confidential content here: the file is public.
6. During the freeze, every commit to this file needs Andrew's approval (see Freeze rule).
