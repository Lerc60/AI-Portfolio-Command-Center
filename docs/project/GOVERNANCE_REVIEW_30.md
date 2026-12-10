# AI Orchestrator — D-0030 Governance Review Scorecard

- **Review Scope:** `D-0001` through `D-0030` (snapshot seeded through `D-0017`, the last decision in `DECISIONS.md` on 2026-12-09 00:38; `D-0018`–`D-0030` open)
- **Orchestrator / Auditor Baseline:** AI Orchestrator `v0.1.3` + MCP Auditor `v0.9.0` (both uncommitted at seeding)
- **Current Macro-Risk Ceiling:** `85.0` inclusive (`84.4` at `v0.1.3`; `0.6` headroom)
- **Control Plane Verdict:** `[ ] PASS — Ready for v0.2a Shadow Routing` | `[ ] HOLD — Fix Traceability / Context / Risk First`

**Snapshot sources (read-only, 2026-12-09):** `DECISIONS.md` (17 rows), `APPROVAL_QUEUE.md` (5 tasks), `ACTIVE_TASKS.md` (4 rows), `GROUP_CHAT.md` (3 messages), `docs/project/evidence/` (does not exist yet: 0 packets). Integrity checks were run by replaying every decision through the governance transition rules (`src/orchestrator/governance.py`).

**Review rules (agreed in the room):**
- **Timestamps:** ledger times are America/Chicago local time without an offset; packet `attached_at` is UTC. Events in the same minute are ordered by D-number and packet number, not by time.
- **Prompt provenance:** where the exact approved prompt was never saved (everything before `v0.1.4`), mark it *unverifiable*, not failed.
- **Rework cause:** a rework cause counts only when the REJECT or re-dispatch note says `rework: context` or `rework: routing`.

---

## Primary Deciding Bar — Gate 5: Cold-Reviewer Self-Sufficiency
> **Test:** Starting from any decision ID, can a reviewer answer **(1) what was reviewed, (2) what evidence was used, (3) what commit was evaluated, and (4) what Andrew approved** across Verification Packets, `GROUP_CHAT.md`, and Decision Logging without asking another person?

| Metric | Target | Observed (`D-0001`–`D-0030`) | Status |
| :--- | :--- | :--- | :--- |
| Cold-review sample pass rate (post-`v0.1.3` decisions) | 100% self-sufficient | `0 / 1` fully self-sufficient so far (`D-0017`: questions 1 and 4 answerable; question 2 none attached; question 3 none; exact prompt *unverifiable*) | `[PENDING]` |
| Missing-context incidents requiring human clarification | `0` | `[N]` | `[PENDING]` |
| Unresolved `VP-T-xxxx-NNN` or `T-xxxx` links in `GROUP_CHAT.md` | `0` | `0` (1 task reference, resolves to `T-0005`; 0 packet references) | `[PENDING]` |

**Gate 5 Notes & Friction Log:**
- `D-0017` (`T-0005`, "@claude Test") is an approval for a UI smoke test. Its trail reaches the task, the APPROVE decision and the dispatching chat message, but no commit or packet (none expected for an approval). The approved prompt text was not saved (`v0.1.4` gap).
- `[Record any step where a reviewer had to hunt across files or ask for context]`

---

## Gate 1: Evidence & Ledger Integrity (Hard Gate)
*Separate pre-verification lifecycle actions from post-verification sign-offs so early intake entries are audited against the right trail.*

| Record Class | Audit Rule | Count | Violations | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Pre-Verification Entries** (Intake Approvals, Activations, Archivals) | Reconciles cleanly with `APPROVAL_QUEUE.md` and `ACTIVE_TASKS.md` prompt/task trail | `17` (`D-0001`–`D-0017`: 5 APPROVE, 4 ACTIVATE, 4 COMPLETE, 4 ARCHIVE; all before any evidence existed) | `0` (no invalid transitions; prompt text *unverifiable* for all 17) | `[PENDING]` |
| **Evidence-Backed Sign-Offs** (`v0.1.2+` completions) | Cites an immutable `VP-T-xxxx-NNN` packet on disk with matching `audited_sha` and unmodified hash | `0` (no packets attached yet) | `0` | `[PENDING]` |
| **Cross-Ledger Reconciliation** (`DECISIONS.md` vs. `APPROVAL_QUEUE.md` vs. `GROUP_CHAT.md`) | Zero unexplained status drift or accidental chat-driven state mutations | `17 / 30` (all queue statuses equal the replayed decisions; all 4 `ACTIVE_TASKS.md` rows match; the chat's one task reference resolves) | `0` | `[PENDING]` |

---

## Gate 2: Context vs. Routing Root-Cause Breakdown
*If rework occurred, classify why before changing routing logic.*

| Rework Cause | Incident Count | Example Task / Decision IDs | Required Action |
| :--- | :--- | :--- | :--- |
| **Missing or Ambiguous Context / Evidence** | `0` so far (no `rework:` notes; no REJECT decisions) | `[T-xxxx / D-xxxx]` | Keep `v0.2` parked; tighten prompt/context handoff first |
| **Wrong Agent Assignment (Routing Error)** | `0` so far | `[T-xxxx / D-xxxx]` | Candidate signal for `v0.2a` shadow-mode evaluation |
| **Other (Environment / External Tooling)** | `0` so far | `[T-xxxx / D-xxxx]` | Note operational fix |

---

## Gate 3: Routing Telemetry (Unique Choices vs. Ledger Volume)
*Count one observation per unique routing choice or override—never inflate counts with multi-step task lifecycle logs (`Approve -> Activate -> Complete -> Archive`).*

- **Total Ledger Entries Reviewed:** `17 / 30`
- **Unique Routing Choices Extracted:** `5` *(Bootstrap/Orchestrator-Build: `5` | General Domain Work: `0`)*
  - `T-0001`–`T-0004`: v0.1 calibration smoke tests, all logged within 4 minutes on 2026-12-08.
  - `T-0005`: v0.1.1 Group Chat UI smoke test ("@claude Test").

| Routing Breakdown | Count | Share | Notes |
| :--- | :--- | :--- | :--- |
| Classifier recommendation accepted (`classifier.py`) | `4` | `80%` | All bootstrap (`T-0001` Gemini, `T-0002` ChatGPT, `T-0003` Copilot, `T-0004` Claude) |
| Explicit human `@mention` / manual override | `1` | `20%` | Bootstrap: `T-0005` Copilot → Claude, trigger `'test'` (the Validation keyword "test" in a UI smoke test). Known collision to watch: `'verification'` → Validation |

- **Sample Adequacy Call:** `[ ] Sufficient domain routing choices to evaluate v0.2a shadow mode` | `[ ] Close Integrity/Context/Risk review now; keep collecting routing samples` *(at seeding: 0 domain routing choices)*

---

## Gate 4: Architectural Risk & Baseline Discipline

| Check | Threshold / Expectation | Observed | Status |
| :--- | :--- | :--- | :--- |
| Current repository macro-risk score | `<= 85.0` inclusive | `84.4` (measured on the uncommitted `v0.1.3` tree; re-measure after the sign-off commit) | `[PASS]` |
| `streamlit_pages/orchestrator.py` hotspot delta | `< 5.0` per change; no unrefactored UI bloat | `+0.97` at `v0.1.3`. Per release: `+4.13` (v0.1.1), `+2.04` (v0.1.2), `+0.97` (v0.1.3): each under 5.0, but **+7.15 cumulative** (raw 19.43 → 26.58; now the #2 hotspot) | `[PENDING]` |
| `.mcp-auditor-baseline.json` refreshes reviewed | Every refresh justified by a clean milestone, never masking structural growth | `0` committed refreshes (the file is still untracked; the local copy is the Sprint 8 baseline, risk 81.4) | `[PENDING]` |

---

## Final D-0030 Sign-Off Decision

- **Signed off by:** Andrew (`@andrew`) | **Date:** `[YYYY-MM-DD]`
- **Next Gate Authorized:**
  - `[ ]` Authorize `v0.2a` shadow-mode local routing comparison (no autonomous dispatch)
  - `[ ]` Open `v0.1.4` traceability / context-handoff fix before `v0.2a`
  - `[ ]` Run targeted refactoring pass on `streamlit_pages/orchestrator.py` to recover macro-risk headroom
