# MCP Auditor Sprint 7: Headless CLI and GitHub Action Quality Gate (v0.8.0)

This sprint covers backlog tasks **TASK-001** (CLI), **TASK-002** (CLI tests) and **TASK-003** (reusable GitHub Action and workflow). TASK-003 depended on TASK-001, which did not exist yet, so the user approved building TASK-001 first.

The pipeline runs headless: `mcp-auditor audit` runs the existing deterministic analysis in a temporary database, prints a report, and exits with a CI-friendly code. A composite GitHub Action and a workflow use it to block pull requests. The MCP Auditor's existing analysis code is unchanged.

## Files

**Created**

| File | Purpose |
|---|---|
| `projects/mcp_auditor/cli.py` | `mcp-auditor audit`: gates, table/JSON/Markdown output, exit codes |
| `pyproject.toml` | Installable `mcp-auditor` package: console script, headless dependencies only, bundles `schema.sql` |
| `.github/actions/mcp-auditor-gate/action.yml` | Composite action: install, audit, job summary, exit-code propagation |
| `.github/workflows/mcp-auditor-gate.yml` | Runs the gate on pull requests to `main` and on manual dispatch |
| `tests/test_cli_quality_gate.py` | 23 CLI tests (TASK-002's scope, plus packaging and headless checks) |
| `tests/test_github_action_workflow.py` | 11 tests: YAML structure, flags checked against the real CLI parser, and the action's own bash run for real |
| `docs/integration/CLI_QUALITY_GATE_v0.8.0.md` | This report |

**Modified**
- `config.yaml` and `core_kit/settings.py`: version 0.8.0.
- `tests/test_report_exporter.py`: its version pin moved to `test_pyproject_packages_the_headless_cli`.
- `docs/project/STATE.md`, `HANDOFF.md` and `CURRENT_SPRINT.md`: updated for this sprint.

**Unchanged:** every existing file in `projects/mcp_auditor/` (checksums compared), the dashboard and the database. The CLI imports no Streamlit or Plotly, and a test checks this in a fresh interpreter.

## Decisions (each approved by the user)

| Decision | Why |
|---|---|
| CLI lives at `projects/mcp_auditor/cli.py`, not `src/mcp_auditor/cli.py` as the briefs say | It sits next to the analysis code it calls; no second `mcp_auditor` package |
| `--max-hotspot-score` checks the highest **raw** hotspot score | Normalised scores are relative (the top module is always 100), so a normalised threshold below 100 fails every repository |
| Action default `max-hotspot-score` is 40.0 (the brief said 85.0) | On the raw scale, 85 would never trigger. This repository's highest is 27.6 and Flask's 33.8 |
| Workflow `max-repo-risk` is 85.0 (the action default stays 75.0) | The full repository scores **80.6**, not the Sprint 5 value of 70.6. At 75, every pull request would fail from day one; 85 leaves 4.4 points of headroom |

## CLI

```
mcp-auditor audit PATH [--format table|json|markdown] [--output FILE]
                       [--max-repo-risk N] [--max-hotspot-score N] [--fail-on-cycles]
                       [--db FILE] [--verbose]
```

**Exit codes**

| Code | Meaning |
|---|---|
| 0 | Every enabled gate passed |
| 1 | A threshold or the cycle check failed |
| 2 | Bad arguments, a missing or invalid path, or any unexpected failure (never a silent pass) |

**Gates:** each is off unless its option is given. A value equal to the threshold passes.

**Run:**
- Runs the full scan, dependencies, inventory, intelligence and hotspot pipeline in a temporary SQLite database. `--db` keeps that database.
- The target repository is never written to (tested).
- The pipeline's log lines are suppressed unless `--verbose`, so `--format json` gives clean JSON on stdout.

**Report:**
- The report always prints. `--output` also writes it to a file; the action uses this for the job summary.
- Contents: summary counts, Architecture Health Score, Repository Risk Score, each gate's threshold, actual value and result, the top 10 refactoring targets (normalised and raw scores), and the members of every cycle.

## Packaging (`pip install .`)
- **What installs:** the package `mcp-auditor` 0.8.0 (requires Python ≥ 3.11, because the dependency analyzer uses `tomllib`) with the console script `mcp-auditor = projects.mcp_auditor.cli:main`.
- **Dependencies:** `pydantic`, `pyyaml`, `python-dotenv`, `pandas`, `jinja2` and `packaging` only. Streamlit and Plotly are not installed. The dashboard still installs from `requirements.txt`.
- **Contents:** `core_kit`, `projects`, `projects.mcp_auditor`, and `database/` installed as the data-only package `mcp_auditor_data` (`schema.sql` only, never `app.db`).
- **Schema lookup:** `cli.schema_path()` uses `database/schema.sql` from a checkout, else the installed copy.
- **Verified:** a wheel was built from a full mirror of the repository, installed into a separate folder, and run from outside the checkout:
  - the bundled schema is used;
  - the full repository passes the workflow's thresholds (exit 0);
  - a repository with a cycle fails (exit 1).

## GitHub Action (`.github/actions/mcp-auditor-gate/action.yml`)

**Inputs**

| Input | Default |
|---|---|
| `target-path` | `.` |
| `max-repo-risk` | `75.0` |
| `max-hotspot-score` | `40.0` |
| `fail-on-cycles` | `true` |
| `python-version` | `3.11` |
| `install-source` | empty: the repository holding the action, via `$GITHUB_ACTION_PATH/../..` |

Empty thresholds disable a gate.

**Outputs:** `exit-code` and `report-path`.

**Composite steps**

| Step | What it does |
|---|---|
| Set up Python | Skipped when `python-version` is empty |
| Install | `pip install --quiet` |
| Audit | Runs under `set +e`, records `exit-code` and `report-path`; never fails the job itself. An invalid `fail-on-cycles` value records exit code 2 |
| Job summary | Always runs. Appends the Markdown report to `$GITHUB_STEP_SUMMARY`, or an error notice if no report exists |
| Exit | Always runs. Exits with the recorded code, defaulting to 2 if the audit never ran |

**Input handling:** inputs reach the scripts as environment variables; no `${{ }}` expression appears inside a script. This avoids script injection through input values.

**Default install source:** `install-source` defaults to empty and is resolved in the shell, not with the brief's `"${{ github.action_path }}/../.."`. Using `github.action_path` inside an input default is not reliably supported, while `$GITHUB_ACTION_PATH` is always set in composite steps. The behaviour is the same.

## Workflow (`.github/workflows/mcp-auditor-gate.yml`)
- **Triggers:** `pull_request` to `main` and `workflow_dispatch`.
- **Permissions:** `contents: read` only.
- **Steps:**
  1. Checkout v4.
  2. setup-python v5 (3.11).
  3. The local action with thresholds 85.0 / 40.0 / cycles.
  4. Upload `mcp-auditor-report.md` with upload-artifact v4, always, warning if missing.

## Verification

| Check | Result |
|---|---|
| New tests (cloud workspace) | 34/34 pass: 23 CLI and 11 action/workflow. Five of these run the action's real bash steps through a wrapper around the CLI: pass, cycle failure with the summary still written, missing path (2), invalid input (2), and disabled gates |
| Full suite on a complete mirror of the repository | 341 passed; the only failures are the 16 Streamlit page tests, which need Windows |
| Installed wheel on the full repository with the workflow's thresholds | exit 0: risk 80.6 ≤ 85, raw hotspot 27.6 ≤ 40, 0 cycles |
| Existing MCP Auditor modules | 13/13 byte-identical |

**Expected on Windows:** `.venv\Scripts\python -m pytest -q` should report **362 passed, 5 skipped**: the earlier 333 plus 29 new tests. The 5 bash-based action tests are skipped on Windows and run on Linux and CI.

**Not run:** an actual GitHub Actions run. It needs a push to GitHub; the first pull request to `main` will exercise it.

## Known limitations
- **The risk score drifts as the code grows.** Repository Risk is the mean of the top-10 relative scores, so it rises as coupling spreads across more modules, even when no single module gets worse. It moved from 70.6 to 80.6 between Sprint 5 and now; the threshold may need revisiting.
- **Generic package names.** Installing `mcp-auditor` adds the top-level packages `core_kit` and `projects` to the environment. In a shared environment they could clash with another project using the same names.
- **Logs land in site-packages.** When installed, `core_kit.logger` creates `logs/` beside site-packages (empty unless something logs at WARNING or above). It cannot be redirected without changing `core_kit`.
- **New CLI module is a hotspot.** `cli.py` itself ranks #7 among refactoring targets (raw 20.0): it depends on six modules, which is expected for an entry point.
