"""MCP Auditor quality gate GitHub Action tests (v0.8.0).

Static checks: both YAML files parse; inputs, outputs, job summary and every CLI flag match
``projects/mcp_auditor/cli.py``. Behaviour: the action's own bash steps run against the real CLI
(through a small ``mcp-auditor`` wrapper on PATH) to prove exit-code propagation and the job
summary, including on failure. The behaviour tests need bash and are skipped on Windows.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from core_kit.settings import PROJECT_ROOT
from projects.mcp_auditor.cli import build_parser

ACTION = PROJECT_ROOT / ".github" / "actions" / "mcp-auditor-gate" / "action.yml"
WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "mcp-auditor-gate.yml"


def _load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _audit_options() -> set[str]:
    audit = build_parser()._subparsers._group_actions[0].choices["audit"]  # the `audit` subcommand
    return {option for action in audit._actions for option in action.option_strings}


def _steps() -> dict[str, dict]:
    return {step["name"]: step for step in _load(ACTION)["runs"]["steps"]}


# --------------------------------------------------------------------------- action.yml


def test_action_is_a_composite_with_the_required_inputs_and_outputs() -> None:
    action = _load(ACTION)
    assert action["runs"]["using"] == "composite"
    assert {name: spec["default"] for name, spec in action["inputs"].items()} == {
        "target-path": ".", "max-repo-risk": "75.0", "max-hotspot-score": "40.0", "fail-on-cycles": "true",
        "python-version": "3.11", "install-source": "",
    }
    assert action["outputs"]["exit-code"]["value"] == "${{ steps.audit.outputs.exit-code }}"
    assert action["outputs"]["report-path"]["value"] == "${{ steps.audit.outputs.report-path }}"


def test_action_steps_install_audit_summarise_and_propagate() -> None:
    steps = _steps()
    assert list(steps) == ["Set up Python", "Install mcp-auditor", "Run mcp-auditor audit",
                           "Publish report to the job summary", "Propagate the audit exit code"]
    assert steps["Set up Python"]["uses"] == "actions/setup-python@v5"
    install = steps["Install mcp-auditor"]["run"]
    assert 'python -m pip install --quiet "$source"' in install
    assert "$GITHUB_ACTION_PATH/../.." in install            # default: the repository holding the action
    audit = steps["Run mcp-auditor audit"]
    assert audit["id"] == "audit"
    assert "set +e" in audit["run"] and 'echo "exit-code=$code" >> "$GITHUB_OUTPUT"' in audit["run"]
    assert '>> "$GITHUB_STEP_SUMMARY"' in steps["Publish report to the job summary"]["run"]
    for name in ("Publish report to the job summary", "Propagate the audit exit code"):
        assert steps[name]["if"] == "always()"                # run even when the gate fails
    assert 'exit "$code"' in steps["Propagate the audit exit code"]["run"]


def test_action_uses_only_flags_the_cli_defines() -> None:
    script = _steps()["Run mcp-auditor audit"]["run"]
    used = set(re.findall(r"(?<![\w-])--[a-z][a-z-]+", script))
    assert used == {"--format", "--output", "--max-repo-risk", "--max-hotspot-score", "--fail-on-cycles"}
    assert used <= _audit_options()
    assert "--format markdown" in script


def test_inputs_reach_scripts_through_env_not_inline_expressions() -> None:
    """Input values are passed as environment variables, so no input text is pasted into a script."""
    for step in _load(ACTION)["runs"]["steps"]:
        if "run" in step:
            assert "${{" not in step["run"], step["name"]


# --------------------------------------------------------------------------- workflow


def test_workflow_triggers_permissions_and_steps() -> None:
    workflow = _load(WORKFLOW)
    triggers = workflow.get("on", workflow.get(True))         # PyYAML reads the bare key `on` as True
    assert triggers["pull_request"] == {"branches": ["main"]} and "workflow_dispatch" in triggers
    assert workflow["permissions"] == {"contents": "read"}
    steps = workflow["jobs"]["quality-gate"]["steps"]
    assert [s.get("uses") for s in steps] == ["actions/checkout@v4", "actions/setup-python@v5",
                                              "./.github/actions/mcp-auditor-gate", "actions/upload-artifact@v4"]
    gate, upload = steps[2], steps[3]
    assert gate["with"] == {"target-path": ".", "max-repo-risk": "85.0", "max-hotspot-score": "40.0",
                            "fail-on-cycles": "true"}
    assert set(gate["with"]) <= set(_load(ACTION)["inputs"])
    assert upload["if"] == "always()" and upload["with"]["path"] == "mcp-auditor-report.md"


def test_this_repository_passes_its_own_gate_thresholds() -> None:
    """The workflow's thresholds hold for this repository (risk about 81, raw hotspot about 28, no cycles)."""
    from projects.mcp_auditor.cli import main

    gate = _load(WORKFLOW)["jobs"]["quality-gate"]["steps"][2]["with"]
    assert main(["audit", str(PROJECT_ROOT), "--max-repo-risk", gate["max-repo-risk"],
                 "--max-hotspot-score", gate["max-hotspot-score"], "--fail-on-cycles", "--format", "json"]) == 0


# --------------------------------------------------------------------------- the action's bash, run for real

bash_only = pytest.mark.skipif(sys.platform == "win32" or shutil.which("bash") is None,
                               reason="runs the action's bash steps; needs a POSIX bash")


@pytest.fixture
def runner(tmp_path: Path):
    """Run one of the action's bash steps with GitHub's environment files and a CLI wrapper on PATH."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    wrapper = bin_dir / "mcp-auditor"
    wrapper.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" -m projects.mcp_auditor.cli "$@"\n')
    wrapper.chmod(0o755)
    work = tmp_path / "work"
    work.mkdir()
    files = {name: tmp_path / name for name in ("output", "summary")}
    for path in files.values():
        path.touch()

    def run(step: str, **env: str) -> subprocess.CompletedProcess:
        environment = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                       "PYTHONPATH": str(PROJECT_ROOT), "GITHUB_OUTPUT": str(files["output"]),
                       "GITHUB_STEP_SUMMARY": str(files["summary"]), **env}
        return subprocess.run(["bash", "-e", "-c", _steps()[step]["run"]], cwd=work, env=environment,
                              capture_output=True, text=True, timeout=120)

    def outputs() -> dict[str, str]:
        lines = files["output"].read_text().splitlines()
        return dict(line.split("=", 1) for line in lines if "=" in line)

    run.outputs = outputs
    run.summary = lambda: files["summary"].read_text(encoding="utf-8")
    run.work = work
    return run


def _gate(runner, target: str, cycles: str = "true", risk: str = "85.0", hotspot: str = "40.0") -> int:
    audit = runner("Run mcp-auditor audit", TARGET_PATH=target, MAX_REPO_RISK=risk, MAX_HOTSPOT_SCORE=hotspot,
                   FAIL_ON_CYCLES=cycles)
    assert audit.returncode == 0, audit.stderr                # the audit step itself never fails the job
    out = runner.outputs()
    summary = runner("Publish report to the job summary", REPORT_PATH=out["report-path"],
                     EXIT_CODE=out["exit-code"])
    assert summary.returncode == 0
    return runner("Propagate the audit exit code", EXIT_CODE=out["exit-code"]).returncode


@bash_only
def test_action_passes_this_repository(runner) -> None:
    assert _gate(runner, str(PROJECT_ROOT)) == 0
    assert runner.outputs()["exit-code"] == "0"
    assert Path(runner.outputs()["report-path"]) == runner.work / "mcp-auditor-report.md"
    assert runner.summary().startswith("## MCP Auditor quality gate: ✅ PASS")


@bash_only
def test_action_fails_on_a_cycle_but_still_publishes_the_report(runner, tmp_path: Path) -> None:
    repo = tmp_path / "cyclic"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "a.py").write_text("from pkg import b\n")
    (repo / "pkg" / "b.py").write_text("from pkg import a\n")
    assert _gate(runner, str(repo)) == 1
    assert "❌ FAIL" in runner.summary() and "Circular dependencies" in runner.summary()


@bash_only
def test_action_reports_errors_with_exit_code_2(runner, tmp_path: Path) -> None:
    assert _gate(runner, str(tmp_path / "missing")) == 2
    assert "⚠️ ERROR (exit code 2)" in runner.summary()


@bash_only
def test_action_rejects_an_invalid_fail_on_cycles_value(runner) -> None:
    assert _gate(runner, str(PROJECT_ROOT), cycles="sometimes") == 2


@bash_only
def test_action_empty_thresholds_disable_gates(runner) -> None:
    assert _gate(runner, str(PROJECT_ROOT), risk="", hotspot="", cycles="false") == 0
    assert "| Repository risk score | - |" in runner.summary()
