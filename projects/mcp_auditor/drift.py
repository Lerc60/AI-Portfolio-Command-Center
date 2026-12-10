"""Architectural drift tracking (MCP Auditor Sprint 8, v0.9.0).

Answers "did this change make the repository worse?" by comparing an audit with a committed
baseline snapshot (``.mcp-auditor-baseline.json``) instead of only with fixed thresholds.

Pure functions over plain data: no database, no CLI, no Streamlit, no model calls. ``cli.py``
builds a snapshot from an audit, and this module writes, loads, compares and gates it.

Snapshot (schema 1), deterministic by construction:

* no timestamps, absolute paths, repository names or tool versions (nothing that changes
  between machines or runs when the architecture does not);
* sorted keys, sorted lists, floats rounded to 3 decimals, LF line endings, trailing newline;
* ``scoring``: the hotspot settings the scores were computed with. Deltas are meaningless across
  different weights, so a mismatch is an error, not a drift.

Drift gates:

* **new cycles**: a current import cycle (strongly connected component) is *legacy* when all of
  its modules sat in one baseline cycle; otherwise it is new. A legacy cycle that shrinks or
  splits stays legacy; one that grows or merges with another is new.
* **hotspot delta**: per-module raw score growth, for modules in both snapshots only. Raw scores
  are absolute (relationship counts and coupling), so one module's score moves only when its own
  edges change. New modules are left to the absolute ``--max-hotspot-score`` gate.
* **risk delta** (advisory): Repository Risk Score movement, reported as a warning and never a failure.
  It is the mean of the top-10 *relative* scores, so it can move without any single module changing
  much, and it can drop when the top module grows; the hotspot delta gate covers that case.

Priority: new cycles, then hotspot delta (both block), then risk delta (advisory).

Every change is explained with the dependency edges added or removed around it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 1
DEFAULT_BASELINE_FILE = ".mcp-auditor-baseline.json"
IMPORTS = "imports"  # cycles are computed on import edges only (as Architecture Intelligence does)
PRECISION = 3


class DriftError(ValueError):
    """The baseline is missing, unreadable, invalid or incompatible: an error (exit code 2), never a pass."""


@dataclass(frozen=True)
class ModuleState:
    """The coupling facts of one scored module."""

    raw: float
    afferent: int
    efferent: int
    importance: float


# =========================================================================== snapshot


def build_snapshot(
    modules: dict[str, ModuleState],
    edges: Iterable[tuple[str, str, str]],
    cycles: Iterable[Iterable[str]],
    risk_score: float,
    top_hotspot: str,
    top_targets: Iterable[str],
    scoring: dict[str, Any],
) -> dict[str, Any]:
    """A deterministic snapshot: everything drift needs to compare and explain, nothing else."""
    return {
        "schema_version": SCHEMA_VERSION,
        "scoring": _canonical(scoring),
        "repository_risk": {"score": _r(risk_score), "top_hotspot": top_hotspot, "top_targets": list(top_targets)},
        "modules": {
            name: {"raw": _r(s.raw), "afferent": s.afferent, "efferent": s.efferent, "importance": _r(s.importance)}
            for name, s in sorted(modules.items())
        },
        "edges": sorted({(s, t, kind) for s, t, kind in edges}),
        "cycles": sorted(sorted(c) for c in cycles),
    }


LINE_PER_ITEM = ("cycles", "edges", "modules")  # one line per edge, cycle and module: one-line git diffs


def render_snapshot(snapshot: dict[str, Any]) -> str:
    """Stable JSON text: sorted keys, one line per edge, cycle and module, one trailing newline."""
    def compact(value: Any) -> str:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(", ", ": "))

    parts = []
    for key in sorted(snapshot):
        value = snapshot[key]
        if key in LINE_PER_ITEM and value:
            if isinstance(value, dict):
                items = [f"    {compact(k)}: {compact(v)}" for k, v in sorted(value.items())]
                body = "{\n" + ",\n".join(items) + "\n  }"
            else:
                body = "[\n" + ",\n".join(f"    {compact(v)}" for v in value) + "\n  ]"
        else:
            body = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False).replace("\n", "\n  ")
        parts.append(f"  {compact(key)}: {body}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


def write_baseline(snapshot: dict[str, Any], path: Path) -> None:
    """Write the snapshot with LF line endings on every platform."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(render_snapshot(snapshot))


def load_baseline(path: Path) -> dict[str, Any]:
    """Read and validate a baseline. Raises :class:`DriftError` on any problem."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise DriftError(f"baseline not found: {path}") from None
    except OSError as exc:
        raise DriftError(f"cannot read baseline {path}: {exc}") from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise DriftError(f"baseline {path} is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise DriftError(f"baseline {path} is not a JSON object")
    if data.get("schema_version") != SCHEMA_VERSION:
        raise DriftError(f"baseline {path} has schema_version {data.get('schema_version')!r}; "
                         f"this version of mcp-auditor reads {SCHEMA_VERSION}. Regenerate it with `mcp-auditor baseline`.")
    _validate(data, path)
    data["edges"] = [tuple(e) for e in data["edges"]]
    return data


def _validate(data: dict[str, Any], path: Path) -> None:
    def fail(what: str) -> None:
        raise DriftError(f"baseline {path} is malformed: {what}")

    if not isinstance(data.get("scoring"), dict):
        fail("'scoring' must be an object")
    risk = data.get("repository_risk")
    if not isinstance(risk, dict) or not _is_number(risk.get("score")) or not isinstance(risk.get("top_targets"), list):
        fail("'repository_risk' needs a numeric 'score' and a 'top_targets' list")
    modules = data.get("modules")
    if not isinstance(modules, dict):
        fail("'modules' must be an object")
    for name, state in modules.items():
        if not isinstance(state, dict) or not all(_is_number(state.get(k)) for k in ("raw", "afferent", "efferent", "importance")):
            fail(f"module {name!r} needs numeric raw, afferent, efferent and importance")
    edges = data.get("edges")
    if not isinstance(edges, list) or not all(
            isinstance(e, list) and len(e) == 3 and all(isinstance(x, str) for x in e) for e in edges):
        fail("'edges' must be a list of [source, target, type]")
    cycles = data.get("cycles")
    if not isinstance(cycles, list) or not all(isinstance(c, list) and all(isinstance(m, str) for m in c) for c in cycles):
        fail("'cycles' must be a list of module-name lists")


def check_compatible(baseline: dict[str, Any], current: dict[str, Any]) -> None:
    """Raise :class:`DriftError` when the two snapshots were scored with different settings."""
    if baseline["scoring"] != current["scoring"]:
        changed = sorted(k for k in set(baseline["scoring"]) | set(current["scoring"])
                         if baseline["scoring"].get(k) != current["scoring"].get(k))
        raise DriftError("the baseline was scored with different hotspot settings (" + ", ".join(changed)
                         + "); scores are not comparable. Regenerate it with `mcp-auditor baseline`.")


# =========================================================================== comparison


def compare(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Every difference between two compatible snapshots, with the edges that explain it."""
    check_compatible(baseline, current)
    base_mods, cur_mods = baseline["modules"], current["modules"]
    base_edges, cur_edges = set(map(tuple, baseline["edges"])), set(map(tuple, current["edges"]))
    added, removed = sorted(cur_edges - base_edges), sorted(base_edges - cur_edges)

    changes = []
    for name in sorted(set(base_mods) & set(cur_mods)):
        b, c = base_mods[name], cur_mods[name]
        delta = _r(c["raw"] - b["raw"])
        touching_added = [e for e in added if name in e[:2]]
        touching_removed = [e for e in removed if name in e[:2]]
        if delta == 0 and not touching_added and not touching_removed:
            continue
        changes.append({
            "module": name, "baseline_raw": b["raw"], "current_raw": c["raw"], "delta": delta,
            "afferent": [b["afferent"], c["afferent"]], "efferent": [b["efferent"], c["efferent"]],
            "importance": [b["importance"], c["importance"]],
            "added_edges": [list(e) for e in touching_added], "removed_edges": [list(e) for e in touching_removed],
        })
    changes.sort(key=lambda ch: (-ch["delta"], ch["module"]))

    new_modules = sorted(set(cur_mods) - set(base_mods))
    risk_b, risk_c = baseline["repository_risk"], current["repository_risk"]
    top_b, top_c = risk_b["top_targets"], risk_c["top_targets"]
    new_cycles, resolved = _cycle_changes(baseline["cycles"], current["cycles"], base_edges, cur_edges)
    return {
        "risk": {
            "baseline": risk_b["score"], "current": risk_c["score"], "delta": _r(risk_c["score"] - risk_b["score"]),
            "top_hotspot": [risk_b.get("top_hotspot", ""), risk_c.get("top_hotspot", "")],
            "entered_top": [m for m in top_c if m not in top_b], "left_top": [m for m in top_b if m not in top_c],
        },
        "hotspot_changes": changes,
        "max_hotspot_delta": max([0.0, *(ch["delta"] for ch in changes)]),  # shrinking modules never count
        "max_hotspot_delta_module": changes[0]["module"] if changes and changes[0]["delta"] > 0 else "",
        "new_modules": [{"module": m, "raw": cur_mods[m]["raw"]} for m in new_modules],
        "removed_modules": sorted(set(base_mods) - set(cur_mods)),
        "new_cycles": new_cycles,
        "resolved_cycles": resolved,
        "legacy_cycles": len(current["cycles"]) - len(new_cycles),
        "added_edges": [list(e) for e in added],
        "removed_edges": [list(e) for e in removed],
    }


def _cycle_changes(
    base_cycles: list[list[str]], cur_cycles: list[list[str]],
    base_edges: set[tuple[str, str, str]], cur_edges: set[tuple[str, str, str]],
) -> tuple[list[dict[str, Any]], list[list[str]]]:
    """New cycles (with the import edges inside them that the baseline lacks) and fully resolved baseline cycles."""
    base_sets = [set(c) for c in base_cycles]
    new = []
    for cycle in cur_cycles:
        members = set(cycle)
        if any(members <= b for b in base_sets):
            continue  # legacy: the same cycle, or a smaller part of one
        introduced = sorted([s, t] for s, t, kind in cur_edges - base_edges
                            if kind == IMPORTS and s in members and t in members)
        new.append({"modules": sorted(cycle), "introduced_by": introduced})
    cur_members = set().union(*map(set, cur_cycles)) if cur_cycles else set()
    resolved = [sorted(c) for c in base_cycles if not set(c) & cur_members]
    return new, resolved


# =========================================================================== gates


@dataclass
class DriftGate:
    name: str
    enabled: bool
    threshold: float | None
    actual: float
    passed: bool
    detail: str
    advisory: bool = False  # a breach is a warning: it never changes the exit code


def evaluate_gates(
    drift: dict[str, Any],
    max_risk_delta: float | None = None,
    max_hotspot_delta: float | None = None,
    fail_on_new_cycles: bool = False,
) -> list[DriftGate]:
    """The drift gates, highest priority first. Equal to the threshold passes; decreases always pass.

    New cycles and hotspot delta block; the risk delta is advisory.
    """
    risk = drift["risk"]
    worst, worst_module = drift["max_hotspot_delta"], drift["max_hotspot_delta_module"]
    new_cycles = drift["new_cycles"]
    return [
        DriftGate("New circular dependencies", fail_on_new_cycles, 0 if fail_on_new_cycles else None,
                  float(len(new_cycles)), not fail_on_new_cycles or not new_cycles,
                  f"{len(new_cycles)} new, {drift['legacy_cycles']} legacy"),
        DriftGate("Max hotspot delta (existing modules)", max_hotspot_delta is not None, max_hotspot_delta, worst,
                  max_hotspot_delta is None or worst <= max_hotspot_delta,
                  f"{_signed(worst)} ({worst_module})" if worst_module else "no existing module grew"),
        DriftGate("Risk delta vs baseline (advisory)", max_risk_delta is not None, max_risk_delta, risk["delta"],
                  max_risk_delta is None or risk["delta"] <= max_risk_delta,
                  f"{risk['baseline']:g} → {risk['current']:g} ({_signed(risk['delta'])})", advisory=True),
    ]


# =========================================================================== explanation (Markdown)


EDGE_LIMIT = 6


def explain_markdown(drift: dict[str, Any], limit: int = 10) -> list[str]:
    """Markdown lines saying what changed, why, and which modules caused it."""
    risk = drift["risk"]
    lines = ["### Drift vs baseline", ""]
    lines.append(f"- Repository risk: {risk['baseline']:g} → {risk['current']:g} ({_signed(risk['delta'])})")
    if risk["top_hotspot"][0] != risk["top_hotspot"][1]:
        lines.append(f"- Top hotspot changed: `{risk['top_hotspot'][0]}` → `{risk['top_hotspot'][1]}` "
                     "(every relative score is rescaled against it)")
    top_change = next((c for c in drift["hotspot_changes"] if c["module"] == risk["top_hotspot"][1]), None)
    if top_change and top_change["delta"] > 0 and risk["delta"] <= 0:
        lines.append(f"- ⚠️ Risk did not rise although the top hotspot `{top_change['module']}` grew "
                     f"{_signed(top_change['delta'])} raw: relative scores are rescaled against it, so a worse top "
                     "module lowers the others. The hotspot delta gate covers this case.")
    if risk["entered_top"]:
        lines.append("- Entered the top refactoring targets: " + ", ".join(f"`{m}`" for m in risk["entered_top"]))
    if risk["left_top"]:
        lines.append("- Left the top refactoring targets: " + ", ".join(f"`{m}`" for m in risk["left_top"]))
    lines.append(f"- Dependency edges: +{len(drift['added_edges'])} added, -{len(drift['removed_edges'])} removed · "
                 f"modules: +{len(drift['new_modules'])} new, -{len(drift['removed_modules'])} removed")

    if drift["new_cycles"]:
        lines += ["", "#### New circular dependencies", ""]
        for cycle in drift["new_cycles"]:
            cause = ", ".join(f"`{s}` → `{t}`" for s, t in cycle["introduced_by"]) or "new modules joined the cycle"
            lines.append(f"- {len(cycle['modules'])} modules: " + ", ".join(f"`{m}`" for m in cycle["modules"])
                         + f". Introduced by: {cause}")

    changed = [c for c in drift["hotspot_changes"] if c["delta"] != 0]
    if changed:
        shown = sorted(changed, key=lambda c: (-abs(c["delta"]), c["module"]))[:limit]
        lines += ["", "#### Hotspot changes (existing modules)", "",
                  "| Module | Raw | Δ | Ca | Ce | Caused by |", "|---|---|---|---|---|---|"]
        for c in shown:
            lines.append(f"| `{c['module']}` | {c['baseline_raw']:g} → {c['current_raw']:g} | {_signed(c['delta'])} "
                         f"| {c['afferent'][0]} → {c['afferent'][1]} | {c['efferent'][0]} → {c['efferent'][1]} "
                         f"| {_edge_cause(c)} |")
        if len(changed) > limit:
            lines.append(f"\n_{len(changed) - limit} more changed modules in the JSON report._")

    if drift["new_modules"]:
        lines += ["", "New modules (checked by the absolute hotspot gate only): "
                  + ", ".join(f"`{m['module']}` ({m['raw']:g})" for m in drift["new_modules"][:limit])
                  + (f" and {len(drift['new_modules']) - limit} more" if len(drift["new_modules"]) > limit else "")]
    if drift["removed_modules"]:
        lines += ["", "Removed or renamed modules: " + ", ".join(f"`{m}`" for m in drift["removed_modules"][:limit])
                  + (f" and {len(drift['removed_modules']) - limit} more" if len(drift["removed_modules"]) > limit else "")]
    return lines


def _edge_cause(change: dict[str, Any]) -> str:
    parts = [f"+ `{s}` → `{t}`" for s, t, _ in change["added_edges"]]
    parts += [f"− `{s}` → `{t}`" for s, t, _ in change["removed_edges"]]
    if not parts:
        return "other relationships (external packages or links)"
    more = len(parts) - EDGE_LIMIT
    return "<br>".join(parts[:EDGE_LIMIT]) + (f"<br>… {more} more" if more > 0 else "")


# =========================================================================== helpers


def _r(value: float) -> float:
    rounded = round(float(value), PRECISION)
    return 0.0 if rounded == 0 else rounded  # no "-0.0" in the snapshot


def _signed(value: float) -> str:
    return f"+{value:g}" if value > 0 else f"{value:g}"


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _canonical(value: Any) -> Any:
    """JSON-ready copy with sorted lists of scalars and sorted dict keys, so settings compare reliably."""
    if isinstance(value, dict):
        return {str(k): _canonical(v) for k, v in sorted(value.items())}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [_canonical(v) for v in value]
        return sorted(items) if all(isinstance(v, (str, int, float)) for v in items) else items
    if isinstance(value, float):
        return _r(value)
    return value
