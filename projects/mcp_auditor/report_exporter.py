"""Report Exporter: Markdown, JSON and Mermaid exports of a repository's stored MCP Auditor data.

Everything comes from what earlier stages stored (scanner, dependencies,
architecture inventory, Architecture Intelligence, Hotspot Analyzer). The
on-demand Repository Health findings are recomputed from the stored
inventory, as the dashboard does. Nothing is re-scanned or re-analysed,
nothing is written to the database, and no model is called.

One export writes, into ``outputs/exports/<id>-<repository-slug>/``:

* ``audit.md``: one Markdown audit report with embedded Mermaid diagrams.
* ``audit.json``: the same data, machine-readable (``schema_version`` 1).
* ``layers.mmd``: layers and the dependency counts between them.
* ``hotspots.mmd``: the top refactoring targets and their direct
  dependencies, coloured by risk level.

Output is deterministic apart from the generation timestamp. Stages that
have not run for a repository are exported as ``null`` (JSON) or "not
generated" (Markdown, Mermaid).
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from pydantic import BaseModel, Field

from core_kit.exporters import REPORT_TEMPLATE, render_template, slugify
from core_kit.logger import get_logger
from core_kit.settings import ExportsConfig, get_settings
from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.architecture_intelligence import ArchitectureIntelligence
from projects.mcp_auditor.architecture_inventory import ArchitectureInventory
from projects.mcp_auditor.architecture_models import LAYERS, ArchitectureModule, ModuleRelationship
from projects.mcp_auditor.dependency_analyzer import ECOSYSTEM_LABELS, DependencyAnalyzer
from projects.mcp_auditor.hotspot_analyzer import MODULE_EDGES, HotspotAnalyzer, review_reason
from projects.mcp_auditor.hotspot_models import HOTSPOT_RISK_LEVELS, HotspotAnalysis

log = get_logger(__name__)

SCHEMA_VERSION = 1
MARKDOWN = "markdown"
JSON = "json"
MERMAID = "mermaid"
FORMATS: tuple[str, ...] = (MARKDOWN, JSON, MERMAID)
FILE_NAMES = {MARKDOWN: ("audit.md",), JSON: ("audit.json",), MERMAID: ("layers.mmd", "hotspots.mmd")}

# Mermaid class per hotspot risk level (fill, stroke); modules without a hotspot score use "other".
RISK_STYLES = {
    "CRITICAL": ("#ffcdd2", "#c62828"), "HIGH": ("#ffe0b2", "#ef6c00"),
    "MEDIUM": ("#fff9c4", "#f9a825"), "LOW": ("#c8e6c9", "#2e7d32"), "OTHER": ("#eceff1", "#90a4ae"),
}


class ExportResult(BaseModel):
    """Files written by one export."""

    repository_id: int
    directory: Path
    files: dict[str, list[Path]] = Field(default_factory=dict)  # format -> written paths


# =========================================================================== Mermaid


def _label(text: object) -> str:
    """A Mermaid node label safe inside double quotes."""
    return str(text).replace('"', "#quot;")


def layer_diagram(modules: list[ArchitectureModule], relationships: list[ModuleRelationship]) -> str:
    """``flowchart LR`` of layers (module counts) with dependency counts between layers as edge labels.

    Dependencies are internal ``imports`` and ``references`` between distinct
    modules; those inside one layer are shown in the layer's label.
    """
    layer_of = {m.module_name: m.layer_name for m in modules}
    counts: dict[str, int] = {}
    for m in modules:
        counts[m.layer_name] = counts.get(m.layer_name, 0) + 1
    order = [layer for layer in LAYERS if layer in counts] + sorted(set(counts) - set(LAYERS))
    ids = {layer: f"L{i}" for i, layer in enumerate(order)}
    edges: dict[tuple[str, str], int] = {}
    seen: set[tuple[str, str]] = set()
    for r in relationships:
        if r.relationship_type not in MODULE_EDGES or r.source_module == r.target_module:
            continue
        if r.source_module not in layer_of or r.target_module not in layer_of:
            continue
        if (r.source_module, r.target_module) in seen:
            continue
        seen.add((r.source_module, r.target_module))
        key = (layer_of[r.source_module], layer_of[r.target_module])
        edges[key] = edges.get(key, 0) + 1

    lines = ["flowchart LR"]
    if not order:
        return "\n".join(lines + ['    empty["No modules in the inventory"]'])
    for layer in order:
        inside = edges.get((layer, layer), 0)
        detail = f"{counts[layer]} module{'s' * (counts[layer] != 1)}" + (
            f" · {inside} internal dep{'s' * (inside != 1)}" if inside else "")
        lines.append(f'    {ids[layer]}["{_label(layer)}<br/>{detail}"]')
    for (source, target), n in sorted(edges.items(), key=lambda item: (order.index(item[0][0]), order.index(item[0][1]))):
        if source != target:
            lines.append(f"    {ids[source]} -->|{n}| {ids[target]}")
    return "\n".join(lines)


def hotspot_diagram(analysis: HotspotAnalysis | None, relationships: list[ModuleRelationship], limit: int = 10) -> str:
    """``flowchart LR`` of the top refactoring targets and the modules they directly depend on.

    Nodes show the hotspot score and are coloured by risk level; dependencies
    without a hotspot score (tests, non-code files) are grey.
    """
    lines = ["flowchart LR"]
    if analysis is None:
        return "\n".join(lines + ['    none["No hotspot analysis stored"]'])
    targets = analysis.refactoring_targets[:limit]
    if not targets:
        return "\n".join(lines + ['    none["No module has a hotspot score above 0"]'])
    scored = {h.module_name: h for h in analysis.hotspots}
    target_names = [t.module_name for t in targets]
    edges = sorted({
        (r.source_module, r.target_module) for r in relationships
        if r.relationship_type in MODULE_EDGES and r.source_module in target_names
        and r.source_module != r.target_module
    }, key=lambda e: (target_names.index(e[0]), e[1]))
    names = target_names + sorted({t for _, t in edges} - set(target_names))
    ids = {name: f"n{i}" for i, name in enumerate(names)}
    for level, (fill, stroke) in RISK_STYLES.items():
        lines.append(f"    classDef {level.lower()} fill:{fill},stroke:{stroke},color:#000")
    for name in names:
        h = scored.get(name)
        if h is None:
            lines.append(f'    {ids[name]}["{_label(name)}"]:::other')
        else:
            rank = f"rank {target_names.index(name) + 1} · " if name in target_names else ""
            lines.append(f'    {ids[name]}["{_label(name)}<br/>{rank}{h.hotspot_score:g} {h.risk_level}"]'
                         f":::{h.risk_level.lower()}")
    lines += [f"    {ids[source]} --> {ids[target]}" for source, target in edges]
    return "\n".join(lines)


# =========================================================================== data collection


def _dump(records: Iterable[BaseModel]) -> list[dict[str, Any]]:
    return [r.model_dump(mode="json", exclude={"repository_id"}) for r in records]


class ReportExporter:
    """Collect a repository's stored MCP Auditor data and write Markdown, JSON and Mermaid exports."""

    def __init__(self, store: SQLiteStore, config: ExportsConfig | None = None) -> None:
        self.store = store
        self.config = config or get_settings().exports
        self.inventory = ArchitectureInventory(store)

    def collect(self, repository_id: int) -> dict[str, Any]:
        """Every stored finding of the repository as one JSON-ready dict (read-only)."""
        rows = self.store.query(
            "SELECT r.id, r.name, r.path, MAX(h.scan_timestamp) AS last_scanned FROM repositories r "
            "LEFT JOIN scan_history h ON h.repository_id = r.id WHERE r.id = ? GROUP BY r.id", (repository_id,))
        if not rows:
            raise ValueError(f"Unknown repository id {repository_id}")
        files = self.store.query(
            "SELECT COUNT(*) AS total_files, COUNT(DISTINCT language) AS total_languages, "
            "COALESCE(SUM(size_bytes), 0) AS size_bytes FROM repository_files WHERE repository_id = ?",
            (repository_id,))[0]
        languages = self.store.query(
            "SELECT language, COUNT(*) AS files FROM repository_files WHERE repository_id = ? "
            "GROUP BY language ORDER BY files DESC, language", (repository_id,))
        analyzer = DependencyAnalyzer(self.store)
        modules = self.inventory.get_modules(repository_id)
        relationships = self.inventory.get_module_relationships(repository_id)
        intelligence = ArchitectureIntelligence(self.store)
        insights = intelligence.get_insights(repository_id)
        hotspots = HotspotAnalyzer(self.store).load_analysis(repository_id)
        limit = self.config.hotspot_graph_limit
        return {
            "schema_version": SCHEMA_VERSION,
            "generator": f"AI Portfolio Command Center MCP Auditor {get_settings().app.version}",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "repository": dict(rows[0]),
            "files": {**files, "languages": languages},
            "dependencies": {
                "summary": analyzer.get_dependency_summary(repository_id).model_dump(exclude={"repository_id"}),
                "items": _dump(analyzer.get_dependencies(repository_id)),
            },
            "architecture": {
                "summary": self.inventory.get_architecture_summary(repository_id).model_dump(
                    mode="json", exclude={"repository_id"}),
                "layers": _dump(self.inventory.get_layer_breakdown(repository_id)),
                "entry_points": _dump(self.inventory.get_entry_points(repository_id)),
                "modules": _dump(modules),
                "relationships": _dump(relationships),
            },
            "repository_health": intelligence.get_repository_health(repository_id).model_dump(
                mode="json", exclude={"repository_id"}),
            "architecture_intelligence": {
                "insights": _dump(insights),
                "module_scores": _dump(intelligence.get_module_scores(repository_id)),
            } if insights else None,
            "hotspots": hotspots.model_dump(mode="json", exclude={"repository_id"}) if hotspots else None,
            "diagrams": {
                "layers": layer_diagram(modules, relationships),
                "hotspots": hotspot_diagram(hotspots, relationships, limit),
            },
            "_hotspot_analysis": hotspots,  # model for the Markdown renderer; never serialised
        }

    # ------------------------------------------------------------------ writers
    def export_directory(self, repository_id: int, output_dir: Path | None = None) -> Path:
        """``<outputs>/exports/<id>-<slug>/``, unique per repository."""
        rows = self.store.query("SELECT name FROM repositories WHERE id = ?", (repository_id,))
        if not rows:
            raise ValueError(f"Unknown repository id {repository_id}")
        if output_dir is None:
            settings = get_settings()
            output_dir = settings.resolve(settings.paths.outputs) / self.config.subdirectory
        return output_dir / f"{repository_id}-{slugify(rows[0]['name'])}"

    def export(
        self, repository_id: int, formats: Iterable[str] = FORMATS, output_dir: Path | None = None
    ) -> ExportResult:
        """Write the requested formats (``markdown``, ``json``, ``mermaid``) and return the paths."""
        formats = list(dict.fromkeys(formats))
        unknown = set(formats) - set(FORMATS)
        if unknown or not formats:
            raise ValueError(f"Choose one or more of {', '.join(FORMATS)}; got {sorted(unknown) or 'none'}")
        data = self.collect(repository_id)
        directory = self.export_directory(repository_id, output_dir)
        directory.mkdir(parents=True, exist_ok=True)
        contents = {
            MARKDOWN: lambda: {"audit.md": render_markdown(data)},
            JSON: lambda: {"audit.json": render_json(data)},
            MERMAID: lambda: {"layers.mmd": data["diagrams"]["layers"] + "\n",
                              "hotspots.mmd": data["diagrams"]["hotspots"] + "\n"},
        }
        result = ExportResult(repository_id=repository_id, directory=directory)
        for fmt in formats:
            for name, text in contents[fmt]().items():
                path = directory / name
                path.write_text(text, encoding="utf-8")
                result.files.setdefault(fmt, []).append(path)
        log.info("report_export.written repository_id=%s formats=%s directory=%s",
                 repository_id, ",".join(formats), directory)
        return result


# =========================================================================== renderers


def render_json(data: dict[str, Any]) -> str:
    """Pretty, key-stable JSON of the collected data."""
    return json.dumps({k: v for k, v in data.items() if not k.startswith("_")}, indent=2, ensure_ascii=False) + "\n"


def _md(value: object) -> str:
    return str(value).replace("|", "\\|")


def _table(headers: list[str], rows: Iterable[Iterable[object]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(_md(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


def _mermaid(code: str) -> str:
    return f"```mermaid\n{code}\n```"


def render_markdown(data: dict[str, Any]) -> str:
    """One Markdown audit report: summary, dependencies, architecture, health, intelligence, hotspots."""
    repo, files = data["repository"], data["files"]
    deps, arch = data["dependencies"], data["architecture"]
    health, intel = data["repository_health"], data["architecture_intelligence"]
    analysis: HotspotAnalysis | None = data["_hotspot_analysis"]
    summary_arch = arch["summary"]
    # Count layers from the stored modules themselves; technology_layers rows can be absent.
    layer_counts: dict[str, int] = {}
    for m in arch["modules"]:
        layer_counts[m["layer_name"]] = layer_counts.get(m["layer_name"], 0) + 1
    layer_rows = sorted(layer_counts.items(), key=lambda item: (-item[1], item[0]))

    health_insight = next((i for i in (intel or {}).get("insights", []) if i["insight_type"] == "repository_health"),
                          None)
    risk = analysis.repository_risk if analysis else None
    summary = "\n".join([
        f"**{_md(repo['name'])}**  \nPath: `{repo['path']}`  \nLast scanned: {repo['last_scanned'] or 'never'}",
        "",
        f"- Files: {files['total_files']:,} in {files['total_languages']} languages ({files['size_bytes']:,} bytes)",
        f"- Modules: {len(arch['modules']):,} in {len(layer_counts)} layers; "
        f"{summary_arch['relationship_count']:,} relationships; {summary_arch['entry_point_count']} entry point(s)",
        f"- Declared dependencies: {deps['summary']['total_dependencies']:,} "
        f"({deps['summary']['unique_packages']:,} unique packages)",
        "- Architecture Health Score: " + (f"**{health_insight['title'].split(': ', 1)[-1]}**"
                                           if health_insight else "not generated"),
        "- Repository Risk Score: " + (f"**{risk.overall_risk_score:g} / 100 ({risk.risk_level})**, top hotspot "
                                       f"**{_md(risk.top_hotspot) or 'none'}**" if risk else "not generated"),
    ])

    if deps["items"]:
        dependencies = _table(["Ecosystem", "Dependencies"],
                              [(ECOSYSTEM_LABELS.get(k, k), v) for k, v in deps["summary"]["by_ecosystem"].items()])
        dependencies += "\n\n" + _table(["Package", "Version", "Ecosystem", "Manifest"], [
            (d["package_name"], d["package_version"] or "unspecified", ECOSYSTEM_LABELS.get(d["ecosystem"], d["ecosystem"]),
             d["source_file"]) for d in deps["items"]])
    else:
        dependencies = "No declared dependencies (requirements.txt, pyproject.toml or package.json)."

    architecture = (_table(["Layer", "Modules"], layer_rows) if layer_rows else "No architecture inventory.")
    architecture += "\n\nLayer dependencies (internal imports and references between modules):\n\n"
    architecture += _mermaid(data["diagrams"]["layers"])
    architecture += "\n\nEntry points: " + (", ".join(f"`{e['file_path']}`" for e in arch["entry_points"])
                                            or "none detected") + "."

    checks = "\n".join(f"- **{c['name']}** ({c['status']}): {c['detail']}" for c in health["checks"])
    health_body = checks or "No checks."
    if health["layer_violations"]:
        health_body += "\n\nLayer violations:\n\n" + _table(["Source", "Target", "Rule"], [
            (f"{v['source_module']} ({v['source_layer']})", f"{v['target_module']} ({v['target_layer']})", v["rule"])
            for v in health["layer_violations"]])
    if health["circular_dependencies"]:
        health_body += "\n\nCircular dependencies:\n\n" + "\n".join(
            f"- {c['size']} modules: {', '.join(c['modules'])}" for c in health["circular_dependencies"])
    if health["orphaned_modules"]:
        health_body += "\n\nOrphaned modules: " + ", ".join(f"`{o['module_path']}`"
                                                             for o in health["orphaned_modules"]) + "."

    if intel:
        intelligence = (f"**{health_insight['title']}.** {health_insight['description']}\n\n" if health_insight else "")
        intelligence += _table(["Severity", "Type", "Insight"], [
            (i["severity"], i["insight_type"], i["title"]) for i in intel["insights"]
            if i["insight_type"] != "repository_health"])
    else:
        intelligence = "Not generated. Rescan, or use Generate intelligence in the Architecture Intelligence tab."

    if analysis:
        hotspot_body = (f"Repository Risk Score **{risk.overall_risk_score:g} / 100 ({risk.risk_level})**. Risk "
                        "distribution: " + ", ".join(f"{level} {analysis.risk_distribution.get(level, 0)}"
                                                    for level in HOTSPOT_RISK_LEVELS) + ".\n\n")
        hotspot_body += _table(["Rank", "Module", "Hotspot", "Risk", "Ca", "Ce", "Instability"], [
            (i, h.module_name, f"{h.hotspot_score:g}", h.risk_level, h.afferent_coupling, h.efferent_coupling,
             f"{h.instability:.2f}") for i, h in enumerate(analysis.refactoring_targets, 1)])
        hotspot_body += "\n\nTop refactoring targets and their direct dependencies:\n\n"
        hotspot_body += _mermaid(data["diagrams"]["hotspots"])
        hotspot_body += "\n\nRecommended review order:\n\n" + "\n".join(
            f"{i}. **{_md(h.module_name)}**: {review_reason(h)}" for i, h in enumerate(analysis.refactoring_targets, 1))
    else:
        hotspot_body = "Not generated. Rescan, or use Run hotspot analysis in the Hotspots tab."

    return render_template(
        REPORT_TEMPLATE,
        title=f"MCP Auditor Audit: {repo['name']}",
        generated=data["generated_at"].replace("T", " ")[:16],
        sections=[
            {"heading": "Summary", "body": summary},
            {"heading": "Dependencies", "body": dependencies},
            {"heading": "Architecture", "body": architecture},
            {"heading": "Repository Health", "body": health_body},
            {"heading": "Architecture Intelligence", "body": intelligence},
            {"heading": "Hotspots", "body": hotspot_body},
        ],
    )
