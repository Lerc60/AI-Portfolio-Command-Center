"""MCP Auditor CLI and quality gate tests (Sprint 7, v0.8.0).

Exit code 0 on a passing repository, 1 on threshold or cycle breaches, 2 on invalid paths or arguments;
JSON, Markdown and table output; ``--output``; no Streamlit import; schema lookup; packaging metadata.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from core_kit.settings import PROJECT_ROOT, get_settings
from projects.mcp_auditor import cli
from projects.mcp_auditor.cli import EXIT_ERROR, EXIT_GATE_FAILED, EXIT_PASS, main


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def clean_repo(tmp_path: Path) -> Path:
    """core is used by service, which three handlers use: no cycles."""
    return _write(tmp_path / "clean", {
        "pkg/__init__.py": "", "pkg/core.py": "X = 1\n", "pkg/service.py": "from pkg import core\n",
        "pkg/a.py": "from pkg import service\n", "pkg/b.py": "from pkg import service\n",
        "pkg/c.py": "from pkg import service\n",
    })


@pytest.fixture
def cyclic_repo(tmp_path: Path) -> Path:
    return _write(tmp_path / "cyclic", {
        "pkg/__init__.py": "", "pkg/a.py": "from pkg import b\n", "pkg/b.py": "from pkg import a\n",
    })


def _json(capsys) -> dict:
    return json.loads(capsys.readouterr().out)


# --------------------------------------------------------------------------- exit codes


def test_exit_0_when_every_gate_passes(clean_repo: Path, capsys) -> None:
    code = main(["audit", str(clean_repo), "--format", "json", "--max-repo-risk", "75",
                 "--max-hotspot-score", "40", "--fail-on-cycles"])
    report = _json(capsys)
    assert code == EXIT_PASS == report["exit_code"] and report["status"] == "pass"
    assert [g["name"] for g in report["gates"]] == ["Repository risk score", "Max raw hotspot score",
                                                    "Circular dependencies"]
    assert all(g["enabled"] and g["passed"] for g in report["gates"])
    assert report["summary"]["top_hotspot"] == "pkg.service"
    assert report["refactoring_targets"][0]["module"] == "pkg.service"


def test_gates_are_off_unless_requested(cyclic_repo: Path, capsys) -> None:
    assert main(["audit", str(cyclic_repo), "--format", "json"]) == EXIT_PASS   # a cycle alone never fails
    assert not any(g["enabled"] for g in _json(capsys)["gates"])


def test_exit_1_on_cycles(cyclic_repo: Path, capsys) -> None:
    assert main(["audit", str(cyclic_repo), "--format", "json", "--fail-on-cycles"]) == EXIT_GATE_FAILED
    report = _json(capsys)
    cycles = next(g for g in report["gates"] if g["name"] == "Circular dependencies")
    assert (cycles["passed"], cycles["actual"]) == (False, 1.0)
    assert report["cycles"] == [["pkg.a", "pkg.b"]]


def test_exit_1_on_repository_risk(clean_repo: Path, capsys) -> None:
    assert main(["audit", str(clean_repo), "--format", "json", "--max-repo-risk", "10"]) == EXIT_GATE_FAILED
    gate = _json(capsys)["gates"][0]
    assert (gate["threshold"], gate["passed"]) == (10.0, False) and gate["actual"] > 10


def test_exit_1_on_raw_hotspot_score(clean_repo: Path, capsys) -> None:
    """The hotspot gate uses the raw score; the normalised top score is always 100."""
    assert main(["audit", str(clean_repo), "--format", "json", "--max-hotspot-score", "1"]) == EXIT_GATE_FAILED
    report = _json(capsys)
    gate = report["gates"][1]
    assert gate["passed"] is False and 1 < gate["actual"] < 100
    assert gate["actual"] == report["summary"]["max_raw_hotspot_score"]
    assert report["refactoring_targets"][0]["hotspot_score"] == 100


def test_threshold_equal_to_actual_passes(clean_repo: Path, capsys) -> None:
    main(["audit", str(clean_repo), "--format", "json"])
    risk = _json(capsys)["summary"]["repository_risk_score"]
    assert main(["audit", str(clean_repo), "--format", "json", "--max-repo-risk", str(risk)]) == EXIT_PASS


def test_exit_2_on_invalid_paths(tmp_path: Path, capsys) -> None:
    assert main(["audit", str(tmp_path / "missing")]) == EXIT_ERROR
    assert "mcp-auditor: error: Folder not found" in capsys.readouterr().err
    (tmp_path / "file.txt").write_text("x")
    assert main(["audit", str(tmp_path / "file.txt")]) == EXIT_ERROR
    assert main(["audit", "  "]) == EXIT_ERROR


@pytest.mark.parametrize("argv", [
    [], ["audit"], ["scan", "."], ["audit", ".", "--format", "pdf"], ["audit", ".", "--max-repo-risk", "abc"],
    ["audit", ".", "--max-hotspot-score", "-1"],
])
def test_exit_2_on_invalid_arguments(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(argv)
    assert exit_info.value.code == EXIT_ERROR


def test_exit_2_on_unexpected_failure(clean_repo: Path, monkeypatch, capsys) -> None:
    def boom(*args, **kwargs):
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(cli, "run_audit", boom)
    assert main(["audit", str(clean_repo)]) == EXIT_ERROR        # never a silent pass
    assert "RuntimeError: disk on fire" in capsys.readouterr().err


# --------------------------------------------------------------------------- output


def test_markdown_and_output_file(cyclic_repo: Path, tmp_path: Path, capsys) -> None:
    out = tmp_path / "reports" / "gate.md"
    assert main(["audit", str(cyclic_repo), "--format", "markdown", "--fail-on-cycles", "--output", str(out)]) == 1
    printed = capsys.readouterr().out
    assert out.read_text(encoding="utf-8") == printed
    assert printed.startswith("## MCP Auditor quality gate: ❌ FAIL")
    assert "| Circular dependencies | 0 | 1 cycle(s): largest has 2 modules | ❌ fail |" in printed
    assert "| Repository risk score | - |" in printed and "| off |" in printed
    assert "- 2 modules: `pkg.a`, `pkg.b`" in printed


def test_table_output(clean_repo: Path, capsys) -> None:
    assert main(["audit", str(clean_repo), "--max-repo-risk", "75"]) == EXIT_PASS
    text = capsys.readouterr().out
    assert text.startswith(f"MCP Auditor {get_settings().app.version} quality gate: PASS")
    assert "Repository risk score" in text and "Top refactoring targets:" in text


def test_db_option_keeps_the_analysis(clean_repo: Path, tmp_path: Path, capsys) -> None:
    from core_kit.sqlite_store import SQLiteStore

    db = tmp_path / "keep.db"
    assert main(["audit", str(clean_repo), "--db", str(db), "--format", "json"]) == EXIT_PASS
    assert SQLiteStore(db).count("hotspots") > 0


def test_target_repository_is_not_written(clean_repo: Path, capsys) -> None:
    before = sorted(p.relative_to(clean_repo) for p in clean_repo.rglob("*"))
    main(["audit", str(clean_repo)])
    assert sorted(p.relative_to(clean_repo) for p in clean_repo.rglob("*")) == before


# --------------------------------------------------------------------------- headless and packaging


def test_cli_never_imports_streamlit(clean_repo: Path) -> None:
    code = ("import sys; from projects.mcp_auditor.cli import main; rc = main(['audit', sys.argv[1]]); "
            "print('STREAMLIT' if any(m.split('.')[0] in ('streamlit', 'plotly') for m in sys.modules) else 'CLEAN')")
    result = subprocess.run([sys.executable, "-c", code, str(clean_repo)], cwd=PROJECT_ROOT, capture_output=True,
                            text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().endswith("CLEAN")


def test_logs_stay_quiet_unless_verbose(clean_repo: Path, capsys) -> None:
    main(["audit", str(clean_repo), "--format", "json"])
    assert "INFO" not in capsys.readouterr().err


def test_schema_comes_from_the_checkout() -> None:
    assert cli.schema_path() == PROJECT_ROOT / "database" / "schema.sql"


def test_schema_error_when_neither_checkout_nor_package_has_it(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(get_settings().database, "schema_path", str(tmp_path / "none.sql"))
    monkeypatch.setitem(sys.modules, "mcp_auditor_data", None)  # import fails
    with pytest.raises(cli.AuditError, match="schema not found"):
        cli.schema_path()


def test_pyproject_packages_the_headless_cli() -> None:
    project = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["name"] == "mcp-auditor"
    assert project["project"]["version"] == get_settings().app.version  # the pin lives in the newest sprint's tests
    assert project["project"]["scripts"] == {"mcp-auditor": "projects.mcp_auditor.cli:main"}
    dependencies = " ".join(project["project"]["dependencies"]).lower()
    assert "streamlit" not in dependencies and "plotly" not in dependencies
    setuptools = project["tool"]["setuptools"]
    assert set(setuptools["packages"]) == {"core_kit", "projects", "projects.mcp_auditor", "mcp_auditor_data"}
    assert setuptools["package-dir"] == {"mcp_auditor_data": "database"}
    assert project["tool"]["setuptools"]["package-data"] == {"mcp_auditor_data": ["schema.sql"]}
