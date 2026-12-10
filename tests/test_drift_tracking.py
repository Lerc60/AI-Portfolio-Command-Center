"""MCP Auditor architectural drift tracking tests (Sprint 8, v0.9.0).

``mcp-auditor baseline`` writes a deterministic snapshot; ``audit --baseline`` compares with it. New
cycles and per-module hotspot growth block (exit 1); repository risk movement is advisory (a warning,
never a failure). Each change is explained with the dependency edges behind it. A missing, invalid or
incompatible baseline is exit code 2.
"""
from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

import pytest

from core_kit.settings import PROJECT_ROOT, get_settings
from projects.mcp_auditor import drift
from projects.mcp_auditor.cli import EXIT_ERROR, EXIT_GATE_FAILED, EXIT_PASS, main

DRIFT_GATES = ["New circular dependencies", "Max hotspot delta (existing modules)", "Risk delta vs baseline (advisory)"]
RISK_GATE = DRIFT_GATES[2]


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """core <- service <- a, b, c; one legacy cycle x <-> y."""
    return _write(tmp_path / "repo", {
        "pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "pkg/service.py": "from pkg import core\n",
        "pkg/a.py": "from pkg import service\n", "pkg/b.py": "from pkg import service\n",
        "pkg/c.py": "from pkg import service\n",
        "pkg/x.py": "from pkg import y\n", "pkg/y.py": "from pkg import x\n",
    })


@pytest.fixture
def baseline(repo: Path, tmp_path: Path, capsys) -> Path:
    path = tmp_path / "baseline.json"
    assert main(["baseline", str(repo), "--output", str(path)]) == EXIT_PASS
    capsys.readouterr()
    return path


def _audit(repo: Path, baseline: Path, capsys, *flags: str) -> tuple[int, dict]:
    code = main(["audit", str(repo), "--format", "json", "--baseline", str(baseline), *flags])
    return code, json.loads(capsys.readouterr().out)


def _gate(report: dict, name: str) -> dict:
    return next(g for g in report["gates"] if g["name"] == name)


# =========================================================================== baseline file


def test_baseline_is_byte_identical_across_runs_and_folders(repo: Path, tmp_path: Path, capsys) -> None:
    copy = shutil.copytree(repo, tmp_path / "elsewhere" / "other-name")
    outputs = []
    for i, target in enumerate((repo, repo, copy)):
        out = tmp_path / f"b{i}.json"
        assert main(["baseline", str(target), "--output", str(out)]) == EXIT_PASS
        outputs.append(out.read_bytes())
    assert outputs[0] == outputs[1] == outputs[2]  # no timestamps, paths or repository names
    text = outputs[0].decode("utf-8")
    assert "\r" not in text and text.endswith("}\n") and "-0.0" not in text
    assert str(tmp_path) not in text and "other-name" not in text and "repo" not in json.loads(text)
    assert "Baseline written to" in capsys.readouterr().out


def test_baseline_content_and_one_line_per_edge(baseline: Path) -> None:
    text = baseline.read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["schema_version"] == drift.SCHEMA_VERSION
    assert set(data) == {"schema_version", "scoring", "repository_risk", "modules", "edges", "cycles"}
    assert data["cycles"] == [["pkg.x", "pkg.y"]]
    assert ["pkg.service", "pkg.core", "imports"] in data["edges"]
    assert data["edges"] == sorted(data["edges"]) and list(data["modules"]) == sorted(data["modules"])
    assert '    ["pkg.service", "pkg.core", "imports"],\n' in text  # an added import is a one-line diff
    assert "risk_thresholds" not in data["scoring"] and data["scoring"]["top_limit"] == 10


def test_baseline_default_output_is_the_current_folder(repo: Path, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert main(["baseline", str(repo)]) == EXIT_PASS
    assert (tmp_path / drift.DEFAULT_BASELINE_FILE).is_file()


def test_baseline_exit_2_on_invalid_path(tmp_path: Path, capsys) -> None:
    assert main(["baseline", str(tmp_path / "missing"), "--output", str(tmp_path / "b.json")]) == EXIT_ERROR
    assert "error" in capsys.readouterr().err and not (tmp_path / "b.json").exists()


def test_snapshot_ignores_input_order() -> None:
    state = drift.ModuleState(1.23456, 1, 2, 3.0)
    args = dict(risk_score=50.04, top_hotspot="a", top_targets=["a", "b"], scoring={"w": [3, 1], "x": 0.1 + 0.2})
    one = drift.build_snapshot({"b": state, "a": state}, [("b", "a", "imports"), ("a", "b", "imports")],
                               [["b", "a"]], **args)
    two = drift.build_snapshot({"a": state, "b": state}, [("a", "b", "imports"), ("b", "a", "imports"),
                                                          ("a", "b", "imports")], [["a", "b"]], **args)
    assert drift.render_snapshot(one) == drift.render_snapshot(two)
    assert one["modules"]["a"]["raw"] == 1.235 and one["scoring"] == {"w": [1, 3], "x": 0.3}
    assert json.loads(drift.render_snapshot(one)) == json.loads(json.dumps(one))


# =========================================================================== baseline errors (exit 2)


@pytest.mark.parametrize("content, message", [
    (None, "baseline not found"),
    ("{not json", "not valid JSON"),
    ("[]", "not a JSON object"),
    ('{"schema_version": 99}', "schema_version 99"),
    ('{"schema_version": 1, "scoring": {}, "repository_risk": {"score": 1, "top_targets": []}, '
     '"modules": {"m": {"raw": "high"}}, "edges": [], "cycles": []}', "malformed"),
])
def test_unusable_baseline_is_exit_2(repo: Path, tmp_path: Path, capsys, content, message) -> None:
    path = tmp_path / "bad.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    assert main(["audit", str(repo), "--baseline", str(path), "--fail-on-new-cycles"]) == EXIT_ERROR
    assert message in capsys.readouterr().err


def test_baseline_scored_with_other_settings_is_exit_2(repo: Path, baseline: Path, capsys) -> None:
    data = json.loads(baseline.read_text(encoding="utf-8"))
    data["scoring"]["weights"]["importance"] = 0.5
    baseline.write_text(json.dumps(data), encoding="utf-8")
    assert main(["audit", str(repo), "--baseline", str(baseline)]) == EXIT_ERROR
    err = capsys.readouterr().err
    assert "different hotspot settings (weights)" in err and "mcp-auditor baseline" in err


def test_drift_flags_need_a_baseline(repo: Path) -> None:
    for flags in (["--max-risk-delta", "1"], ["--max-hotspot-delta", "1"], ["--fail-on-new-cycles"]):
        with pytest.raises(SystemExit) as exc:
            main(["audit", str(repo), *flags])
        assert exc.value.code == EXIT_ERROR


# =========================================================================== gates through the CLI


def test_unchanged_repository_passes_every_drift_gate(repo: Path, baseline: Path, capsys) -> None:
    code, report = _audit(repo, baseline, capsys, "--max-risk-delta", "0", "--max-hotspot-delta", "0",
                          "--fail-on-new-cycles")
    assert code == EXIT_PASS
    assert [g["name"] for g in report["gates"]][3:] == DRIFT_GATES
    assert all(g["enabled"] and g["passed"] for g in report["gates"][3:])
    d = report["drift"]
    assert d["risk"]["delta"] == 0 and d["hotspot_changes"] == [] and d["new_cycles"] == []
    assert d["added_edges"] == d["removed_edges"] == [] and d["legacy_cycles"] == 1


def test_baseline_without_drift_flags_reports_but_gates_nothing(repo: Path, baseline: Path, capsys) -> None:
    _write(repo, {"pkg/z.py": "from pkg import x\n", "pkg/x.py": "from pkg import y, z\n"})
    code, report = _audit(repo, baseline, capsys)
    assert code == EXIT_PASS and "drift" in report
    assert not any(g["enabled"] for g in report["gates"])


def test_legacy_cycle_passes_new_cycle_fails_and_names_the_edge(repo: Path, baseline: Path, capsys) -> None:
    code, report = _audit(repo, baseline, capsys, "--fail-on-new-cycles")
    assert code == EXIT_PASS  # x <-> y is in the baseline
    _write(repo, {"pkg/core.py": "from pkg import a\nX = 1\n"})  # core -> a -> service -> core
    code, report = _audit(repo, baseline, capsys, "--fail-on-new-cycles")
    assert code == EXIT_GATE_FAILED
    assert report["drift"]["new_cycles"] == [{"modules": ["pkg.a", "pkg.core", "pkg.service"],
                                              "introduced_by": [["pkg.core", "pkg.a"]]}]
    gate = _gate(report, "New circular dependencies")
    assert (gate["actual"], gate["detail"]) == (1.0, "1 new, 1 legacy")


def test_growing_a_legacy_cycle_counts_as_new(repo: Path, baseline: Path, capsys) -> None:
    _write(repo, {"pkg/z.py": "from pkg import x\n", "pkg/x.py": "from pkg import y, z\n"})
    code, report = _audit(repo, baseline, capsys, "--fail-on-new-cycles")
    assert code == EXIT_GATE_FAILED
    assert report["drift"]["new_cycles"][0]["modules"] == ["pkg.x", "pkg.y", "pkg.z"]
    assert report["drift"]["new_cycles"][0]["introduced_by"] == [["pkg.x", "pkg.z"], ["pkg.z", "pkg.x"]]


def test_hotspot_growth_of_an_existing_module_fails_with_its_edges(repo: Path, baseline: Path, capsys) -> None:
    _write(repo, {"pkg/service.py": "from pkg import core, x, y\n"})
    code, report = _audit(repo, baseline, capsys, "--max-hotspot-delta", "0.5")
    assert code == EXIT_GATE_FAILED
    change = report["drift"]["hotspot_changes"][0]
    assert change["module"] == "pkg.service" and change["delta"] > 0.5
    assert change["efferent"] == [1, 3]
    assert change["added_edges"] == [["pkg.service", "pkg.x", "imports"], ["pkg.service", "pkg.y", "imports"]]
    assert _gate(report, "Max hotspot delta (existing modules)")["detail"].endswith("(pkg.service)")


def test_new_modules_are_left_to_the_absolute_hotspot_gate(repo: Path, baseline: Path, capsys) -> None:
    _write(repo, {"pkg/big.py": "from pkg import a, b, c, core, x, y\n"})
    code, report = _audit(repo, baseline, capsys, "--max-hotspot-delta", "0")
    d = report["drift"]
    assert [m["module"] for m in d["new_modules"]] == ["pkg.big"]
    assert all(c["module"] != "pkg.big" for c in d["hotspot_changes"])
    # its imports raise the Ca of existing modules, which the delta gate does see
    assert code == EXIT_GATE_FAILED and d["max_hotspot_delta_module"] in {"pkg.a", "pkg.b", "pkg.c", "pkg.core"}


def test_shrinking_modules_never_fail_the_hotspot_gate(repo: Path, baseline: Path, capsys) -> None:
    _write(repo, {"pkg/service.py": "X = 1\n"})  # service drops its only import
    code, report = _audit(repo, baseline, capsys, "--max-hotspot-delta", "0")
    assert code == EXIT_PASS
    assert _gate(report, "Max hotspot delta (existing modules)")["actual"] == 0.0
    assert all(c["delta"] < 0 for c in report["drift"]["hotspot_changes"])
    assert report["drift"]["removed_edges"] == [["pkg.service", "pkg.core", "imports"]]


def test_losing_dependents_can_raise_a_raw_score(repo: Path, baseline: Path, capsys) -> None:
    """Documents the v0.6.0 formula, not a drift bug: fewer dependents means higher instability (Ce/(Ca+Ce)).

    service: Ca 3 -> 1, Ce 1, so I 0.25 -> 0.5 and the instability term outweighs the lost Ca points.
    """
    _write(repo, {"pkg/a.py": "X = 1\n", "pkg/b.py": "X = 1\n"})
    code, report = _audit(repo, baseline, capsys, "--max-hotspot-delta", "0")
    change = next(c for c in report["drift"]["hotspot_changes"] if c["module"] == "pkg.service")
    assert change["afferent"] == [3, 1] and change["delta"] > 0 and code == EXIT_GATE_FAILED
    assert change["removed_edges"] == [["pkg.a", "pkg.service", "imports"], ["pkg.b", "pkg.service", "imports"]]


def test_risk_delta_is_advisory(repo: Path, baseline: Path, capsys) -> None:
    _write(repo, {"pkg/a.py": "from pkg import service, core\n"})  # risk +1.9, hotspot +0.6
    code, report = _audit(repo, baseline, capsys, "--max-risk-delta", "1.0", "--max-hotspot-delta", "5",
                          "--fail-on-new-cycles")
    risk, gate = report["drift"]["risk"], _gate(report, RISK_GATE)
    assert gate["actual"] == risk["delta"] == round(risk["current"] - risk["baseline"], 3) > 1.0
    assert (gate["passed"], gate["advisory"]) == (False, True)
    assert code == EXIT_PASS and report["status"] == "pass"  # a breach warns, never fails
    assert report["warnings"] == [f"{RISK_GATE}: {gate['detail']} is above 1"]


def test_blocking_gates_still_fail_alongside_an_advisory_warning(repo: Path, baseline: Path, capsys) -> None:
    _write(repo, {"pkg/a.py": "from pkg import service, core\n"})
    code, report = _audit(repo, baseline, capsys, "--max-risk-delta", "1.0", "--max-hotspot-delta", "0.5")
    assert code == EXIT_GATE_FAILED and report["warnings"]
    assert not _gate(report, "Max hotspot delta (existing modules)")["passed"]


def test_advisory_warning_in_markdown_and_table(repo: Path, baseline: Path, capsys) -> None:
    _write(repo, {"pkg/a.py": "from pkg import service, core\n"})
    assert main(["audit", str(repo), "--format", "markdown", "--baseline", str(baseline),
                 "--max-risk-delta", "1"]) == EXIT_PASS
    text = capsys.readouterr().out
    assert text.startswith("## MCP Auditor quality gate: ✅ PASS")
    assert f"| {RISK_GATE} | 1 |" in text and "| ⚠️ warning |" in text and "> ⚠️ Advisory:" in text
    assert main(["audit", str(repo), "--baseline", str(baseline), "--max-risk-delta", "1"]) == EXIT_PASS
    out = capsys.readouterr().out
    assert "WARN" in out and "Warning (advisory):" in out


def test_removed_modules_are_reported(repo: Path, baseline: Path, capsys) -> None:
    (repo / "pkg" / "c.py").unlink()
    _, report = _audit(repo, baseline, capsys)
    assert report["drift"]["removed_modules"] == ["pkg.c"]


# =========================================================================== explanations


def test_markdown_explains_what_changed_and_why(repo: Path, baseline: Path, capsys) -> None:
    _write(repo, {"pkg/service.py": "from pkg import core, x\n", "pkg/core.py": "from pkg import a\nX = 1\n"})
    code = main(["audit", str(repo), "--format", "markdown", "--baseline", str(baseline),
                 "--max-hotspot-delta", "100", "--fail-on-new-cycles"])
    text = capsys.readouterr().out
    assert code == EXIT_GATE_FAILED
    assert "### Drift vs baseline" in text and "#### New circular dependencies" in text
    assert "Introduced by: `pkg.core` → `pkg.a`" in text
    assert "| `pkg.service` |" in text and "+ `pkg.service` → `pkg.x`" in text


def test_table_output_lists_the_edges(repo: Path, baseline: Path, capsys) -> None:
    _write(repo, {"pkg/service.py": "from pkg import core, x\n"})
    main(["audit", str(repo), "--baseline", str(baseline)])
    out = capsys.readouterr().out
    assert "Drift vs baseline" in out and "+ pkg.service -> pkg.x" in out


# =========================================================================== pure comparison rules


def _snap(cycles: list[list[str]], edges: list[tuple[str, str, str]] = ()) -> dict:
    return drift.build_snapshot({}, edges, cycles, 0.0, "", [], {})


@pytest.mark.parametrize("before, after, new", [
    ([["a", "b", "c"]], [["a", "b", "c"]], 0),          # unchanged
    ([["a", "b", "c"]], [["a", "b"]], 0),               # shrank
    ([["a", "b", "c", "d"]], [["a", "b"], ["c", "d"]], 0),  # split
    ([["a", "b"]], [["a", "b", "c"]], 1),               # grew
    ([["a", "b"], ["c", "d"]], [["a", "b", "c", "d"]], 1),  # two legacy cycles merged
    ([], [["e", "f"]], 1),                              # brand new
])
def test_cycle_classification(before, after, new) -> None:
    result = drift.compare(_snap(before), _snap(after))
    assert len(result["new_cycles"]) == new and result["legacy_cycles"] == len(after) - new


def test_resolved_cycles() -> None:
    result = drift.compare(_snap([["a", "b"], ["c", "d"]]), _snap([["c", "d"]]))
    assert result["resolved_cycles"] == [["a", "b"]] and result["new_cycles"] == []


def test_cycle_cause_uses_import_edges_only() -> None:
    edges = [("a", "b", "imports"), ("b", "a", "imports"), ("a", "b", "references")]
    result = drift.compare(_snap([]), _snap([["a", "b"]], edges))
    assert result["new_cycles"][0]["introduced_by"] == [["a", "b"], ["b", "a"]]


def test_gate_thresholds_are_inclusive() -> None:
    d = {"risk": {"baseline": 80.0, "current": 81.0, "delta": 1.0}, "max_hotspot_delta": 2.0,
         "max_hotspot_delta_module": "m", "new_cycles": [], "legacy_cycles": 0}
    gates = drift.evaluate_gates(d, max_risk_delta=1.0, max_hotspot_delta=2.0, fail_on_new_cycles=True)
    assert all(g.passed for g in gates) and [g.name for g in gates] == DRIFT_GATES
    assert [g.advisory for g in gates] == [False, False, True]  # cycles, then hotspots block; risk advises
    assert not drift.evaluate_gates(d, max_risk_delta=0.999)[2].passed
    assert not drift.evaluate_gates(d, max_hotspot_delta=1.999)[1].passed


# =========================================================================== boundaries and release


def test_drift_module_is_pure() -> None:
    source = (PROJECT_ROOT / "projects" / "mcp_auditor" / "drift.py").read_text(encoding="utf-8")
    for forbidden in ("import streamlit", "sqlite", "projects.mcp_auditor.cli", "src.orchestrator", "datetime"):
        assert forbidden not in source


def test_version_is_0_9_0() -> None:
    project = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == get_settings().app.version == "0.9.0"
