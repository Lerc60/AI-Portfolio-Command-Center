"""Headless MCP Auditor CLI and CI quality gate (Sprint 7 v0.8.0; drift gates Sprint 8 v0.9.0).

    mcp-auditor audit PATH [--format table|json|markdown] [--output FILE]
                           [--max-repo-risk N] [--max-hotspot-score N] [--fail-on-cycles]
                           [--baseline FILE [--max-risk-delta N] [--max-hotspot-delta N] [--fail-on-new-cycles]]
                           [--db FILE] [--verbose]
    mcp-auditor baseline PATH [--output FILE] [--db FILE] [--verbose]

Runs the full deterministic pipeline (scanner, dependencies, inventory,
intelligence, hotspots) on ``PATH`` in a temporary SQLite database, prints a
report and exits with:

* ``0``: every enabled gate passed.
* ``1``: a quality threshold or the cycle check failed.
* ``2``: configuration or execution error (bad arguments, missing path, unexpected failure).

Gates (each is off unless its option is given):

* ``--max-repo-risk``: Repository Risk Score (0-100, mean of the top refactoring targets).
* ``--max-hotspot-score``: the highest **raw** hotspot score of any module. Normalised
  scores are relative (the top module is always 100), so the gate uses the raw formula
  value, which compares across repositories.
* ``--fail-on-cycles``: fail when any circular import dependency exists.

Drift gates (need ``--baseline``, a snapshot written by ``mcp-auditor baseline``; see ``drift.py``):

* ``--fail-on-new-cycles``: fail on import cycles the baseline does not have (legacy cycles pass).
* ``--max-hotspot-delta``: largest raw hotspot increase of any module that exists in both.
* ``--max-risk-delta``: Repository Risk Score increase over the baseline. **Advisory**: a breach is a
  warning in the report and never changes the exit code.

A missing, invalid or incompatible baseline is an error (exit code 2), never a silent pass.

No Streamlit, no model calls. ``audit`` never writes to the target repository; ``baseline`` writes
only its ``--output`` file (default ``.mcp-auditor-baseline.json`` in the current folder).
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

from projects.mcp_auditor import drift

EXIT_PASS = 0
EXIT_GATE_FAILED = 1
EXIT_ERROR = 2
FORMATS = ("table", "json", "markdown")
TOP_TARGETS = 10


class AuditError(Exception):
    """A configuration or execution problem: exit code 2."""


@dataclass
class Gate:
    """One quality gate and its result."""

    name: str
    enabled: bool
    threshold: float | None
    actual: float
    passed: bool
    detail: str
    advisory: bool = False  # a breach is reported as a warning and never fails the gate


# --------------------------------------------------------------------------- schema and store


def schema_path() -> Path:
    """``database/schema.sql`` from the project checkout, else the copy installed with the package."""
    from core_kit.settings import get_settings

    settings = get_settings()
    checkout = settings.resolve(settings.database.schema_path)
    if checkout.is_file():
        return checkout
    try:
        import mcp_auditor_data  # installed from database/ by pyproject.toml (schema.sql only)
    except ImportError:
        raise AuditError(f"database schema not found at {checkout} and mcp_auditor_data is not installed") from None
    for folder in getattr(mcp_auditor_data, "__path__", []):
        installed = Path(folder) / "schema.sql"
        if installed.is_file():
            return installed
    raise AuditError("database schema not found in the installed mcp_auditor_data package")


# --------------------------------------------------------------------------- audit


@dataclass
class Analysis:
    """One pipeline run: what the report and the drift snapshot are built from."""

    result: Any          # ScanResult
    analysis: Any        # HotspotAnalysis
    health: Any          # RepositoryHealth
    repository: dict[str, Any]
    snapshot: dict[str, Any]


def analyze(target: str, db_path: Path) -> Analysis:
    """Run the full pipeline on ``target`` in ``db_path``. Raises :class:`AuditError` on bad input."""
    from core_kit.sqlite_store import SQLiteStore
    from projects.mcp_auditor.hotspot_analyzer import MODULE_EDGES, HotspotAnalyzer
    from projects.mcp_auditor.repository_scanner import RepositoryNotFoundError, RepositoryPathError
    from projects.mcp_auditor.repository_service import RepositoryService

    store = SQLiteStore(db_path)
    store.initialize(schema_path())
    service = RepositoryService(store)
    try:
        result = service.scan_repository(target)
    except (RepositoryNotFoundError, RepositoryPathError, NotADirectoryError, PermissionError) as exc:
        raise AuditError(str(exc)) from None
    rid = result.repository_id
    analyzer = HotspotAnalyzer(store)
    analysis = analyzer.analyze(rid)  # read-only; carries raw scores
    health = service.get_repository_health(rid)
    repository = store.query("SELECT name, path FROM repositories WHERE id = ?", (rid,))[0]

    names = {m.module_name for m in service.get_architecture_modules(rid)}
    edges = [(r.source_module, r.target_module, r.relationship_type) for r in service.get_module_relationships(rid)
             if r.relationship_type in MODULE_EDGES and r.source_module in names and r.target_module in names
             and r.source_module != r.target_module]
    snapshot = drift.build_snapshot(
        modules={h.module_name: drift.ModuleState(h.raw_score, h.afferent_coupling, h.efferent_coupling,
                                                  h.importance_score) for h in analysis.hotspots},
        edges=edges,
        cycles=[c.modules for c in health.circular_dependencies],
        risk_score=analysis.repository_risk.overall_risk_score,
        top_hotspot=analysis.repository_risk.top_hotspot,
        top_targets=[h.module_name for h in analysis.refactoring_targets],
        scoring=analyzer.config.model_dump(exclude={"risk_thresholds"}),  # level labels do not change scores
    )
    return Analysis(result, analysis, health, dict(repository), snapshot)


def run_audit(
    target: str,
    db_path: Path,
    max_repo_risk: float | None = None,
    max_hotspot_score: float | None = None,
    fail_on_cycles: bool = False,
    baseline: Path | None = None,
    max_risk_delta: float | None = None,
    max_hotspot_delta: float | None = None,
    fail_on_new_cycles: bool = False,
) -> dict[str, Any]:
    """Scan ``target`` into ``db_path`` and evaluate the gates. Raises :class:`AuditError` on bad input."""
    base = _load_baseline(baseline) if baseline is not None else None  # fail fast, before the scan
    run = analyze(target, db_path)
    result, analysis, health, repository = run.result, run.analysis, run.health, run.repository

    risk = analysis.repository_risk
    # First maximum in ranking order, so ties name the same module the refactoring targets list first.
    top_raw = max(analysis.hotspots, key=lambda h: h.raw_score, default=None)
    raw_value = round(top_raw.raw_score, 1) if top_raw else 0.0
    cycles = health.circular_dependencies
    gates = [
        Gate("Repository risk score", max_repo_risk is not None, max_repo_risk, risk.overall_risk_score,
             max_repo_risk is None or risk.overall_risk_score <= max_repo_risk,
             f"{risk.overall_risk_score:g} ({risk.risk_level}); top hotspot {risk.top_hotspot or 'none'}"),
        Gate("Max raw hotspot score", max_hotspot_score is not None, max_hotspot_score, raw_value,
             max_hotspot_score is None or raw_value <= max_hotspot_score,
             f"{raw_value:g} ({top_raw.module_name})" if top_raw else "no module has a hotspot score"),
        Gate("Circular dependencies", fail_on_cycles, 0 if fail_on_cycles else None, float(len(cycles)),
             not fail_on_cycles or not cycles,
             f"{len(cycles)} cycle(s)" + (f": largest has {cycles[0].size} modules" if cycles else "")),
    ]
    drift_report = None
    if base is not None:
        try:
            drift_report = drift.compare(base, run.snapshot)
        except drift.DriftError as exc:
            raise AuditError(str(exc)) from None
        drift_report["baseline_path"] = str(baseline)
        gates += [Gate(**vars(g)) for g in drift.evaluate_gates(
            drift_report, max_risk_delta, max_hotspot_delta, fail_on_new_cycles)]
    passed = all(g.passed or g.advisory for g in gates)
    report = {
        "tool": "mcp-auditor",
        "version": _version(),
        "status": "pass" if passed else "fail",
        "exit_code": EXIT_PASS if passed else EXIT_GATE_FAILED,
        "repository": {"name": repository["name"], "path": repository["path"]},
        "summary": {
            "modules": result.module_count,
            "relationships": result.relationship_count,
            "dependencies": result.dependency_count,
            "architecture_health_score": result.health_score,
            "architecture_health_grade": result.health_grade,
            "repository_risk_score": risk.overall_risk_score,
            "repository_risk_level": risk.risk_level,
            "top_hotspot": risk.top_hotspot,
            "max_raw_hotspot_score": raw_value,
            "max_raw_hotspot_module": top_raw.module_name if top_raw else "",
            "circular_dependencies": len(cycles),
            "layer_violations": len(health.layer_violations),
        },
        "gates": [asdict(g) for g in gates],
        "warnings": [f"{g.name}: {g.detail} is above {g.threshold:g}" for g in gates if g.advisory and not g.passed],
        "refactoring_targets": [
            {"rank": i, "module": h.module_name, "hotspot_score": h.hotspot_score, "raw_score": round(h.raw_score, 1),
             "risk_level": h.risk_level, "afferent": h.afferent_coupling, "efferent": h.efferent_coupling,
             "instability": round(h.instability, 2)}
            for i, h in enumerate(analysis.refactoring_targets[:TOP_TARGETS], 1)
        ],
        "cycles": [c.modules for c in cycles],
    }
    if drift_report is not None:
        report["drift"] = drift_report
    return report


def _load_baseline(path: Path) -> dict[str, Any]:
    try:
        return drift.load_baseline(path)
    except drift.DriftError as exc:
        raise AuditError(str(exc)) from None


def _version() -> str:
    from core_kit.settings import get_settings

    return get_settings().app.version


# --------------------------------------------------------------------------- rendering


def _fmt(value: float | None) -> str:
    return "-" if value is None else f"{value:g}"


def _result(gate: dict[str, Any], passed: str, failed: str, warned: str) -> str:
    if not gate["enabled"]:
        return "off"
    if gate["passed"]:
        return passed
    return warned if gate.get("advisory") else failed


def render_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    icon = "✅ PASS" if report["status"] == "pass" else "❌ FAIL"
    lines = [
        f"## MCP Auditor quality gate: {icon}",
        "",
        f"**{report['repository']['name']}** · MCP Auditor {report['version']}",
        "",
        "| Gate | Threshold | Actual | Result |",
        "|---|---|---|---|",
    ]
    for g in report["gates"]:
        result = _result(g, "✅ pass", "❌ fail", "⚠️ warning")
        lines.append(f"| {g['name']} | {_fmt(g['threshold']) if g['enabled'] else '-'} | {g['detail']} | {result} |")
    lines += [f"\n> ⚠️ Advisory: {w}. This does not fail the gate." for w in report.get("warnings", [])]
    lines += [
        "",
        f"- Modules: {s['modules']:,} · relationships: {s['relationships']:,} · declared dependencies: {s['dependencies']:,}",
        f"- Architecture Health Score: {_fmt(s['architecture_health_score'])} ({s['architecture_health_grade'] or '-'})",
        f"- Repository Risk Score: {s['repository_risk_score']:g} ({s['repository_risk_level']})",
        f"- Circular dependencies: {s['circular_dependencies']} · layer violations: {s['layer_violations']}",
    ]
    if report["refactoring_targets"]:
        lines += ["", "### Top refactoring targets", "",
                  "| # | Module | Hotspot | Raw | Risk | Ca | Ce | Instability |",
                  "|---|---|---|---|---|---|---|---|"]
        lines += [f"| {t['rank']} | `{t['module']}` | {t['hotspot_score']:g} | {t['raw_score']:g} | {t['risk_level']} "
                  f"| {t['afferent']} | {t['efferent']} | {t['instability']:.2f} |" for t in report["refactoring_targets"]]
    if report["cycles"]:
        lines += ["", "### Circular dependencies", ""]
        lines += [f"- {len(c)} modules: " + ", ".join(f"`{m}`" for m in c) for c in report["cycles"]]
    if "drift" in report:
        lines += ["", *drift.explain_markdown(report["drift"])]
    return "\n".join(lines) + "\n"


def render_table(report: dict[str, Any]) -> str:
    s = report["summary"]
    rows = [(g["name"], _fmt(g["threshold"]) if g["enabled"] else "-", g["detail"],
             _result(g, "PASS", "FAIL", "WARN")) for g in report["gates"]]
    widths = [max(len(r[i]) for r in [("Gate", "Threshold", "Actual", "Result"), *rows]) for i in range(4)]
    line = lambda r: "  ".join(c.ljust(w) for c, w in zip(r, widths, strict=True)).rstrip()  # noqa: E731
    out = [f"MCP Auditor {report['version']} quality gate: {report['status'].upper()}",
           f"Repository: {report['repository']['name']} ({report['repository']['path']})",
           f"Modules {s['modules']} · relationships {s['relationships']} · risk {s['repository_risk_score']:g} "
           f"({s['repository_risk_level']}) · max raw hotspot {s['max_raw_hotspot_score']:g} · "
           f"cycles {s['circular_dependencies']}",
           "", line(("Gate", "Threshold", "Actual", "Result")), line(tuple("-" * w for w in widths))]
    out += [line(r) for r in rows]
    out += [f"Warning (advisory): {w}" for w in report.get("warnings", [])]
    if report["refactoring_targets"]:
        out += ["", "Top refactoring targets:"]
        out += [f"  {t['rank']:>2}. {t['module']}  hotspot {t['hotspot_score']:g} (raw {t['raw_score']:g}, "
                f"{t['risk_level']})" for t in report["refactoring_targets"]]
    if "drift" in report:
        d = report["drift"]
        out += ["", f"Drift vs baseline {d['baseline_path']}: risk {d['risk']['baseline']:g} → {d['risk']['current']:g}, "
                f"edges +{len(d['added_edges'])}/-{len(d['removed_edges'])}, new cycles {len(d['new_cycles'])}"]
        out += [f"  {c['module']}: raw {c['baseline_raw']:g} → {c['current_raw']:g}"
                + "".join(f"\n      + {s} -> {t}" for s, t, _ in c["added_edges"])
                + "".join(f"\n      - {s} -> {t}" for s, t, _ in c["removed_edges"])
                for c in d["hotspot_changes"] if c["delta"] > 0]
        out += [f"  new cycle: {', '.join(c['modules'])}" + "".join(f"\n      + {s} -> {t}" for s, t in c["introduced_by"])
                for c in d["new_cycles"]]
    return "\n".join(out) + "\n"


RENDERERS = {"table": render_table, "json": render_json, "markdown": render_markdown}


# --------------------------------------------------------------------------- entry point


def _threshold(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number: {text!r}") from None
    if not 0 <= value <= 1000:
        raise argparse.ArgumentTypeError(f"must be between 0 and 1000, got {value:g}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mcp-auditor", description="Headless MCP Auditor and CI quality gate.")
    commands = parser.add_subparsers(dest="command", required=True)
    audit = commands.add_parser("audit", help="Audit a repository and apply quality gates.",
                                description="Exit codes: 0 pass, 1 gate failed, 2 error.")
    audit.add_argument("path", help="Repository folder (absolute, relative, or a scanned repository's name).")
    baseline = commands.add_parser("baseline", help="Write a drift baseline snapshot of a repository.",
                                   description="Writes a deterministic snapshot for `audit --baseline`. "
                                               "Exit codes: 0 written, 2 error.")
    baseline.add_argument("path", help="Repository folder (absolute, relative, or a scanned repository's name).")
    baseline.add_argument("--output", type=Path, default=Path(drift.DEFAULT_BASELINE_FILE),
                          help=f"Snapshot file to write (default: {drift.DEFAULT_BASELINE_FILE}).")
    audit.add_argument("--format", choices=FORMATS, default="table", help="Report format (default: table).")
    audit.add_argument("--output", type=Path, help="Also write the report to this file.")
    audit.add_argument("--max-repo-risk", type=_threshold, metavar="N",
                       help="Fail when the Repository Risk Score (0-100) is above N.")
    audit.add_argument("--max-hotspot-score", type=_threshold, metavar="N",
                       help="Fail when the highest raw hotspot score of any module is above N.")
    audit.add_argument("--fail-on-cycles", action="store_true", help="Fail when circular dependencies exist.")
    audit.add_argument("--baseline", type=Path, metavar="FILE",
                       help="Compare with this snapshot from `mcp-auditor baseline` and report the drift.")
    audit.add_argument("--max-risk-delta", type=_threshold, metavar="N",
                       help="Warn (advisory, never fails) when the Repository Risk Score rose more than N over the baseline.")
    audit.add_argument("--max-hotspot-delta", type=_threshold, metavar="N",
                       help="Fail when any module in the baseline grew more than N raw hotspot points.")
    audit.add_argument("--fail-on-new-cycles", action="store_true",
                       help="Fail on circular dependencies the baseline does not have.")
    for command in (audit, baseline):
        command.add_argument("--db", type=Path, help="Keep the analysis in this SQLite file (default: temporary).")
        command.add_argument("--verbose", action="store_true", help="Show the pipeline's log messages on stderr.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Console entry point. Returns the exit code (argparse exits with 2 on invalid arguments)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "audit" and args.baseline is None and (
            args.max_risk_delta is not None or args.max_hotspot_delta is not None or args.fail_on_new_cycles):
        parser.error("--max-risk-delta, --max-hotspot-delta and --fail-on-new-cycles need --baseline")
    try:
        from core_kit.logger import ROOT_LOGGER, get_logger

        get_logger("cli")  # configures the application's logging (it sets its own level on first use) ...
        logging.getLogger(ROOT_LOGGER).setLevel(logging.INFO if args.verbose else logging.WARNING)  # ... then quieten
        if args.command == "baseline":
            return _write_baseline(args)
        gates = dict(max_repo_risk=args.max_repo_risk, max_hotspot_score=args.max_hotspot_score,
                     fail_on_cycles=args.fail_on_cycles, baseline=args.baseline, max_risk_delta=args.max_risk_delta,
                     max_hotspot_delta=args.max_hotspot_delta, fail_on_new_cycles=args.fail_on_new_cycles)
        if args.db is not None:
            report = run_audit(args.path, args.db, **gates)
        else:
            with tempfile.TemporaryDirectory(prefix="mcp-auditor-") as folder:
                report = run_audit(args.path, Path(folder) / "audit.db", **gates)
        text = RENDERERS[args.format](report)
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
    except AuditError as exc:
        print(f"mcp-auditor: error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except Exception as exc:  # any unexpected failure is an execution error, never a pass
        print(f"mcp-auditor: error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_ERROR
    sys.stdout.write(text)
    return report["exit_code"]


def _write_baseline(args: argparse.Namespace) -> int:
    if args.db is not None:
        snapshot = analyze(args.path, args.db).snapshot
    else:
        with tempfile.TemporaryDirectory(prefix="mcp-auditor-") as folder:
            snapshot = analyze(args.path, Path(folder) / "audit.db").snapshot
    drift.write_baseline(snapshot, args.output)
    print(f"Baseline written to {args.output}: {len(snapshot['modules'])} scored modules, "
          f"{len(snapshot['edges'])} edges, {len(snapshot['cycles'])} cycle(s), "
          f"repository risk {snapshot['repository_risk']['score']:g}.")
    return EXIT_PASS


if __name__ == "__main__":
    sys.exit(main())
