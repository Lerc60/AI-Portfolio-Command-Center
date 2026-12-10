# MCP Auditor Sprint 8: Architectural Drift Tracking (v0.9.0)

Backlog task **TASK-013**. v0.8.0 answers "is the repository healthy?" against fixed thresholds. v0.9.0 answers
"did this change make it worse?" by comparing an audit with a committed baseline snapshot, and explains every
change with the dependency edges behind it. The existing analysis modules are unchanged; drift is a new pure
module (`drift.py`) used by the CLI.

## Files

| File | Change |
|---|---|
| `projects/mcp_auditor/drift.py` | **New.** Snapshot build/write/load/validate, comparison, drift gates, Markdown explanation. No database, CLI, Streamlit or clock |
| `projects/mcp_auditor/cli.py` | `baseline` subcommand; `audit --baseline`, `--max-risk-delta`, `--max-hotspot-delta`, `--fail-on-new-cycles`; pipeline split into `analyze()` so both commands share it |
| `.github/actions/mcp-auditor-gate/action.yml` | Inputs `baseline`, `max-risk-delta` (1.0), `max-hotspot-delta` (5.0), `fail-on-new-cycles` (true) |
| `.github/workflows/mcp-auditor-gate.yml` | Fetches the baseline from the **base branch**; new cycles and hotspot delta 5.0 block, risk delta 1.0 advises |
| `tests/test_drift_tracking.py` | **New.** 37 tests |
| `tests/test_github_action_workflow.py` | +8 tests (7 run bash and are skipped on Windows) |
| `config.yaml`, `core_kit/settings.py`, `pyproject.toml` | Version 0.9.0. The version pin moved to `test_drift_tracking.py` |

## Usage

```
mcp-auditor baseline PATH [--output FILE]          # default: .mcp-auditor-baseline.json in the current folder
mcp-auditor audit PATH --baseline FILE [--max-risk-delta N] [--max-hotspot-delta N] [--fail-on-new-cycles]
```

- **Drift flags need `--baseline`:** using one without it is an argument error (exit 2).
- **`--baseline` alone** reports the drift and gates nothing.
- **Bad baselines are errors:** a missing, unreadable, malformed or wrong-schema baseline, or one scored with different hotspot settings, exits with 2. It never passes silently.
- **Absolute gates stay on.** `--max-repo-risk`, `--max-hotspot-score` and `--fail-on-cycles` still apply as backstops.

## Gates

In priority order:

| Gate | Effect | Rule | Notes |
|---|---|---|---|
| `--fail-on-new-cycles` | **Blocks** (exit 1) | A current import cycle is *legacy* when all its modules were in one baseline cycle; otherwise it is new | A legacy cycle that shrinks or splits stays legacy. One that grows or merges with another is new, and the report names the import edges that closed it |
| `--max-hotspot-delta N` | **Blocks** (exit 1) | Largest raw-score increase of a module present in both snapshots ≤ N | New modules are left to `--max-hotspot-score`. Decreases never count |
| `--max-risk-delta N` | **Advisory** | Repository Risk Score increase ≤ N | A breach is a ⚠️ warning in the report and in JSON `warnings`; it never changes the exit code. See "Risk delta limits" |

As in v0.8.0, a value equal to its threshold passes.

## Baseline file

Deterministic: the same code gives the same bytes on any machine and in any folder (tested).
- **Nothing that varies between runs:** no timestamps, absolute paths, repository name or tool version.
- **Stable layout:** sorted keys and lists, floats rounded to 3 decimals, LF line endings even on Windows.
- **One line per edge, cycle and module:** adding an import is a one-line diff.
- **Contents:** `schema_version`, `scoring` (hotspot settings), `repository_risk` (score, top hotspot, top targets), `modules` (raw, Ca, Ce, importance), `edges` (internal `imports` and `references`) and `cycles`.
- **Size:** about 26 KB for this repository.

## CI workflow

- **The baseline comes from the base branch.** On a pull request, the workflow reads `.mcp-auditor-baseline.json` from the branch being merged into (`git show FETCH_HEAD:...`), never from the pull request itself. A pull request therefore cannot loosen its own gate by editing the baseline; updating the baseline is a separate change to `main`.
- **No baseline on the base branch** (bootstrap): the drift gates are off, with a notice. The absolute gates still run.
- **Manual runs** (`workflow_dispatch`) use the checked-out branch's own baseline.

## Measured on this repository (v0.8.0 baseline, single changes)

| Change | Risk Δ | Max hotspot Δ |
|---|---|---|
| New leaf module importing `core_kit.settings` | +0.1 | +0.50 |
| +1 import in a low-coupling module | 0.0 | +3.93 |
| +1 import in `cli.py` | +0.4 | +1.16 |
| +1 import in the top module (`repository_service`) | **−2.8** | +1.11 |
| +3 imports in the top module | **−7.3** | +3.19 |
| Markdown link to `cli.py` in README | +0.1 | +0.50 |
| **All of Sprint 8 (this release)** | **+0.8** | **+1.85** (`cli`) |

## Known limitations

- **Risk delta limits (why it is advisory).** Repository risk is the mean of the top-10 *relative* scores, rescaled against the top module, so making the worst module worse *lowers* risk. The hotspot delta gate catches it, and the drift report flags it with a ⚠️ line. This is why the risk delta warns instead of failing.
- **Losing dependents can raise a score.** Instability is Ce/(Ca+Ce), so removing a module's dependents can increase its raw score (tested and documented). This is the v0.6.0 formula, not drift.
- **Tests and docs move scores.** Test modules count as dependents, and Markdown links are `references` edges, so a tests-only or docs-only change can raise a production module's score. Most of Sprint 8's own drift came from its tests importing `cli` and `settings`.
- **Renames escape the per-module delta.** A renamed or moved module appears as removed plus new, so only the absolute gate checks it. The report lists both.
- **Large legacy cycles hide new edges inside them.** New imports among modules already in one baseline cycle do not count as a new cycle (Flask has a 20-module legacy cycle). The hotspot delta gate still sees them.
- **Generate the baseline from a clean checkout.** The scanner reads the working tree, not git, so files that git ignores locally (outside `.venv`, `outputs`, `logs` and the other excluded folders) can make a local baseline differ from what CI scans.
- **Baseline updates are manual.** As `main` evolves, deltas grow until someone regenerates the baseline. That is intended: each update is a reviewed decision.

## Verification (cloud workspace, Python 3.13, no Streamlit)

| Check | Result |
|---|---|
| Drift, CLI and action tests | 37 + 23 + 19 pass |
| Full suite | 206 passed, 1 skipped; the only failures are the same 5 Streamlit page tests that fail without Streamlit at v0.8.0 (163 passed there) |
| Determinism | Byte-identical baselines across runs and folders, and between Windows (your machine) and Linux for the same code |
| Flask (legacy 20-module cycle) | `--fail-on-cycles` exits 1; `--baseline --fail-on-new-cycles` exits 0 |
| Wheel 0.9.0, installed and run outside the checkout | Baseline and audit pass every gate |
| Existing analysis modules | Unchanged |

**Expected on Windows:** `.venv\Scripts\python -m pytest -q` should give **400 passed, 12 skipped**: 362 + 45 new tests, with the 7 new bash-based tests skipped alongside the earlier 5.
