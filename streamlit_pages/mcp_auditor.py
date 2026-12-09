"""MCP Auditor page: Repository Scanner, Dependency Analyzer, Architecture Inventory and MCP servers.

* Repository Scanner: index a local folder's file metadata, or pick a
  previously scanned repository. Scanning also extracts dependencies and
  builds the architecture inventory.
* Dependencies: declared dependencies of the selected repository.
* Architecture: modules, layers, entry points and module relationships, plus
  the Markdown inventory report.
* Repository Health: connectivity, layer violations, circular dependencies
  and orphaned modules computed from the stored inventory.
* Architecture Intelligence: the stored Architecture Health Score, module
  importance scores, dependency hubs, most referenced modules and orphans.
* Hotspots: coupling hotspots, refactoring targets and the repository risk
  score, plus the Markdown hotspot report.
* Exports: Markdown, JSON and Mermaid exports of everything stored for the
  repository.
* MCP Servers: server registration and health checks.

The selected repository is shared between tabs through
``st.session_state["active_repository_id"]``.
"""
from __future__ import annotations

import shlex
import shutil
import sqlite3
from datetime import datetime

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

from core_kit.settings import Settings
from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.dependency_analyzer import ECOSYSTEM_LABELS, DependencyAnalyzer
from projects.mcp_auditor.intelligence_models import (
    DEPENDENCY_HUB, MOST_REFERENCED, ORPHANED_MODULE, REPOSITORY_HEALTH, SEVERITIES,
)
from projects.mcp_auditor.report_exporter import FORMATS
from projects.mcp_auditor.repository_scanner import RepositoryNotFoundError, RepositoryPathError
from projects.mcp_auditor.repository_service import RepositoryService, ScanResult

ACTIVE_REPOSITORY = "active_repository_id"
LAST_SCAN = "repository_scan_result"


def render(store: SQLiteStore, settings: Settings) -> None:
    """Render the MCP Auditor page with its tabs."""
    st.title("🛡️ MCP Auditor")
    (tab_scanner, tab_dependencies, tab_architecture, tab_health, tab_intelligence, tab_hotspots, tab_exports,
     tab_servers) = st.tabs(["Repository Scanner", "Dependencies", "Architecture", "Repository Health",
                             "Architecture Intelligence", "Hotspots", "Exports", "MCP Servers"])
    with tab_scanner:
        render_repository_scanner(store, settings)
    with tab_dependencies:
        render_dependencies(store, settings)
    with tab_architecture:
        render_architecture(store, settings)
    with tab_health:
        render_repository_health(store, settings)
    with tab_intelligence:
        render_architecture_intelligence(store, settings)
    with tab_hotspots:
        render_hotspots(store, settings)
    with tab_exports:
        render_exports(store, settings)
    with tab_servers:
        render_mcp_servers(store, settings)


def _run_scan(service: RepositoryService, repository_path: str) -> ScanResult | None:
    """Scan a folder, showing a friendly error instead of raising."""
    try:
        with st.spinner("Scanning repository, extracting dependencies, building the architecture inventory and scoring it…"):
            return service.scan_repository(repository_path)
    except PermissionError:
        st.error("The application cannot access that folder.")
    except (RepositoryNotFoundError, RepositoryPathError, NotADirectoryError) as exc:
        st.error(str(exc))
    except (OSError, ValueError, RuntimeError) as exc:
        st.error(f"Could not scan the folder. {exc}")
    except sqlite3.Error:
        st.error("Could not save the scan to the database. See the application logs.")
    return None


def render_repository_scanner(store: SQLiteStore, settings: Settings) -> None:
    """Scan a new folder or select a scanned repository, then show its stored scan results."""
    service = RepositoryService(store)
    with st.form("repository_scanner"):
        repository_path = st.text_input(
            "Repository folder path",
            placeholder=r"C:\path\to\repository  or  repository-name",
            help="A full path, or just the folder name of a repository next to this app "
            "or one scanned before (e.g. flask).",
        )
        submitted = st.form_submit_button("Scan Repository", type="primary")

    if submitted:
        result = _run_scan(service, repository_path)
        if result is None:
            return
        st.session_state[LAST_SCAN] = result
        st.session_state[ACTIVE_REPOSITORY] = result.repository_id

    try:
        repositories = {repo.id: repo for repo in service.list_repositories()}
    except sqlite3.Error:
        st.error("Could not load scanned repositories. See the application logs.")
        return
    if not repositories:
        return
    if st.session_state.get(ACTIVE_REPOSITORY) not in repositories:
        st.session_state[ACTIVE_REPOSITORY] = next(iter(repositories))  # most recently scanned

    selected, rescan = st.columns([4, 1], vertical_alignment="bottom")
    repository_id = selected.selectbox(
        "Repository",
        options=list(repositories),
        format_func=lambda rid: f"{repositories[rid].name}  ·  {repositories[rid].path}",
        key=ACTIVE_REPOSITORY,
    )
    if rescan.button("Rescan", help="Re-index files, dependencies and architecture of the selected repository"):
        result = _run_scan(service, repositories[repository_id].path)
        if result is not None:
            st.session_state[LAST_SCAN] = result

    result = st.session_state.get(LAST_SCAN)
    if result is not None and result.repository_id == repository_id:
        # A result kept in the browser session from before an upgrade may lack newer fields.
        health_score = getattr(result, "health_score", None)
        risk_score = getattr(result, "repository_risk_score", None)
        st.success(
            f"Scan complete: {result.dependency_count:,} dependencies extracted from "
            f"{result.manifests_parsed} manifest file(s); {result.module_count:,} modules, "
            f"{result.relationship_count:,} relationships and {result.entry_point_count} entry point(s) "
            "inventoried"
            + (f"; Architecture Health Score {health_score:g}/100 (grade {getattr(result, 'health_grade', '')})"
               if health_score is not None else "")
            + (f"; Repository Risk Score {risk_score:g}/100 ({getattr(result, 'repository_risk_level', '')})"
               if risk_score is not None else "")
            + ". See the Dependencies, Architecture, Architecture Intelligence and Hotspots tabs."
        )
        if result.failed_manifests:
            st.warning(
                "Some manifests could not be parsed and were skipped: "
                + ", ".join(result.failed_manifests)
            )

    try:
        stats = service.get_repository_stats(repository_id)
        files = service.get_repository_files(repository_id)
        breakdown = service.get_language_breakdown(repository_id)
    except sqlite3.Error:
        st.error("Could not load the scan results. See the application logs.")
        return

    if result is not None and result.repository_id == repository_id and result.skipped_entries:
        st.warning(f"Scan completed with {result.skipped_entries:,} filesystem errors. See the application logs.")

    total, languages, size = st.columns(3)
    total.metric("Total Files", f"{stats.total_files:,}")
    languages.metric("Languages Detected", f"{stats.total_languages:,}")
    size.metric("Repository Size", f"{stats.size_bytes:,} B")

    if breakdown:
        chart = px.bar(
            [row.model_dump() for row in breakdown],
            x="language",
            y="total_files",
            labels={"language": "Language", "total_files": "Files"},
        )
        st.plotly_chart(chart)

    st.dataframe(
        pd.DataFrame(
            [(f.file_name, f.language, f.extension, f.size_bytes) for f in files],
            columns=["File Name", "Language", "Extension", "Size"],
        ),
        column_config={"Size": st.column_config.NumberColumn("Size", help="Size in bytes")},
        hide_index=True,
    )


# --------------------------------------------------------------------------- dependencies


def render_dependencies(store: SQLiteStore, settings: Settings) -> None:
    """Show the selected repository's declared dependencies."""
    repository_id = st.session_state.get(ACTIVE_REPOSITORY)
    if repository_id is None:
        st.info("Scan or select a repository in the Repository Scanner tab to see its dependencies.")
        return

    analyzer = DependencyAnalyzer(store)
    try:
        summary = analyzer.get_dependency_summary(repository_id)
        dependencies = analyzer.get_dependencies(repository_id)
    except sqlite3.Error:
        st.error("Could not load dependencies. See the application logs.")
        return

    if summary.total_dependencies == 0:
        st.info(
            "No dependencies recorded for this repository. Supported manifests: "
            "requirements.txt, pyproject.toml and package.json. Use Rescan after adding one."
        )
        return

    count, unique, manifests = st.columns(3)
    count.metric("Dependency Count", f"{summary.total_dependencies:,}")
    unique.metric("Unique Packages", f"{summary.unique_packages:,}")
    manifests.metric("Manifest Files", f"{summary.manifest_files:,}")

    chart = px.bar(
        x=list(summary.chart_breakdown),
        y=list(summary.chart_breakdown.values()),
        labels={"x": "Ecosystem", "y": "Dependencies"},
        title="Dependencies by ecosystem",
    )
    st.plotly_chart(chart)

    st.subheader("Ecosystem breakdown")
    by_ecosystem, by_manifest = st.columns(2)
    by_ecosystem.dataframe(
        pd.DataFrame(
            [(ECOSYSTEM_LABELS.get(name, name.title()), n) for name, n in summary.by_ecosystem.items()],
            columns=["Ecosystem", "Dependencies"],
        ),
        hide_index=True,
    )
    by_manifest.dataframe(
        pd.DataFrame(list(summary.by_source_file.items()), columns=["Manifest", "Dependencies"]),
        hide_index=True,
    )

    st.subheader("Dependency table")
    labels = ["All"] + [ECOSYSTEM_LABELS.get(name, name.title()) for name in summary.by_ecosystem]
    chosen = st.selectbox("Ecosystem", labels, key="dependency_ecosystem_filter")
    rows = [
        (d.package_name, d.package_version or "unspecified", ECOSYSTEM_LABELS.get(d.ecosystem, d.ecosystem), d.source_file)
        for d in dependencies
    ]
    if chosen != "All":
        rows = [row for row in rows if row[2] == chosen]
    st.dataframe(
        pd.DataFrame(rows, columns=["Package", "Version", "Ecosystem", "Source File"]),
        hide_index=True,
    )


# --------------------------------------------------------------------------- architecture


def render_architecture(store: SQLiteStore, settings: Settings) -> None:
    """Show the selected repository's stored architecture inventory and write its report."""
    repository_id = st.session_state.get(ACTIVE_REPOSITORY)
    if repository_id is None:
        st.info("Scan or select a repository in the Repository Scanner tab to see its architecture.")
        return

    service = RepositoryService(store)
    try:
        summary = service.get_architecture_summary(repository_id)
        layers = service.get_layer_breakdown(repository_id)
        modules = service.get_architecture_modules(repository_id)
        relationships = service.get_module_relationships(repository_id)
        entry_points = service.get_entry_points(repository_id)
    except sqlite3.Error:
        st.error("Could not load the architecture inventory. See the application logs.")
        return

    if summary.module_count == 0:
        st.info(
            "No architecture inventory for this repository yet. Use Rescan in the Repository Scanner tab "
            "to build it (supported: Python, JavaScript, TypeScript, React, JSON, YAML, Markdown, HTML, CSS, SQL)."
        )
        return

    modules_metric, layers_metric, entry_metric, relationships_metric = st.columns(4)
    modules_metric.metric("Module Count", f"{summary.module_count:,}")
    layers_metric.metric("Layers", f"{summary.layer_count}")
    entry_metric.metric("Entry Point Count", f"{summary.entry_point_count:,}")
    relationships_metric.metric("Relationship Count", f"{summary.relationship_count:,}")

    chart_column, breakdown_column = st.columns([3, 2])
    chart_column.plotly_chart(
        px.bar(
            [layer.model_dump() for layer in layers],
            x="layer_name",
            y="module_count",
            labels={"layer_name": "Layer", "module_count": "Modules"},
            title="Layer distribution",
        )
    )
    with breakdown_column:
        st.subheader("Layer breakdown")
        st.dataframe(
            pd.DataFrame([(l.layer_name, l.module_count) for l in layers], columns=["Layer", "Modules"]),
            hide_index=True,
        )
        st.dataframe(
            pd.DataFrame(list(summary.by_relationship_type.items()), columns=["Relationship", "Count"]),
            hide_index=True,
        )

    st.subheader("Modules")
    layer_filter = st.selectbox("Layer", ["All"] + [l.layer_name for l in layers], key="architecture_layer_filter")
    st.dataframe(
        pd.DataFrame(
            [(m.module_name, m.module_path, m.language, m.layer_name)
             for m in modules if layer_filter in ("All", m.layer_name)],
            columns=["Module", "Path", "Language", "Layer"],
        ),
        hide_index=True,
    )

    st.subheader("Relationships")
    type_filter = st.selectbox(
        "Relationship type", ["All", *summary.by_relationship_type], key="architecture_relationship_filter"
    )
    st.dataframe(
        pd.DataFrame(
            [(r.source_module, r.relationship_type, r.target_module)
             for r in relationships if type_filter in ("All", r.relationship_type)],
            columns=["Source", "Relationship", "Target"],
        ),
        hide_index=True,
    )

    st.subheader("Entry points")
    if entry_points:
        st.dataframe(
            pd.DataFrame([(e.file_path, e.entry_type) for e in entry_points], columns=["File", "Type"]),
            hide_index=True,
        )
    else:
        st.caption("No entry points detected.")

    st.subheader("Report")
    if st.button("Generate architecture report", help="Write outputs/reports/architecture_inventory.md"):
        try:
            path = service.write_architecture_report(
                repository_id, settings.resolve(settings.paths.outputs) / "reports"
            )
        except (OSError, ValueError, sqlite3.Error) as exc:
            st.error(f"Could not write the report. {exc}")
        else:
            st.success(f"Report written to {path}")
            st.download_button(
                "Download architecture_inventory.md",
                data=path.read_text(encoding="utf-8"),
                file_name=path.name,
                mime="text/markdown",
            )


# --------------------------------------------------------------------------- repository health


def render_repository_health(store: SQLiteStore, settings: Settings) -> None:
    """Show architecture intelligence findings for the selected repository's stored inventory."""
    repository_id = st.session_state.get(ACTIVE_REPOSITORY)
    if repository_id is None:
        st.info("Scan or select a repository in the Repository Scanner tab to see its health.")
        return
    try:
        health = RepositoryService(store).get_repository_health(repository_id)
    except sqlite3.Error:
        st.error("Could not load the architecture inventory. See the application logs.")
        return
    if health.module_count == 0:
        st.info("No architecture inventory for this repository yet. Use Rescan in the Repository Scanner tab.")
        return

    modules, imports, violations, cycles, orphans = st.columns(5)
    modules.metric("Modules", f"{health.module_count:,}")
    imports.metric("Internal Imports", f"{health.import_count:,}")
    violations.metric("Layer Violations", f"{len(health.layer_violations):,}")
    cycles.metric("Cycles", f"{len(health.circular_dependencies):,}", help="Circular dependencies: groups of modules that import each other")
    orphans.metric("Orphans", f"{len(health.orphaned_modules):,}", help="Code modules with no internal import in either direction")

    for check in health.checks:
        (st.success if check.status == "pass" else st.warning)(f"**{check.name}:** {check.detail}")

    st.subheader("Top connected modules")
    if health.top_connected:
        connected = pd.DataFrame(
            [(c.module_name, c.layer_name, c.imported_by, c.imports, c.total) for c in health.top_connected],
            columns=["Module", "Layer", "Imported By", "Imports", "Total"],
        )
        chart = px.bar(
            connected.iloc[::-1],  # largest at the top of a horizontal bar chart
            y="Module",
            x=["Imported By", "Imports"],
            orientation="h",
            labels={"value": "Internal import edges", "variable": "Direction"},
            title="Fan-in and fan-out of the most connected modules",
        )
        st.plotly_chart(chart)
        st.dataframe(connected, hide_index=True)
    else:
        st.caption("No internal imports were found.")

    st.subheader("Most imported modules")
    if health.most_imported:
        st.dataframe(
            pd.DataFrame(
                [(c.module_name, c.layer_name, c.imported_by) for c in health.most_imported],
                columns=["Module", "Layer", "Imported By"],
            ),
            hide_index=True,
        )
    else:
        st.caption("No module is imported by another module.")

    st.subheader("Layer violations")
    if health.layer_violations:
        st.dataframe(
            pd.DataFrame(
                [(v.source_module, v.source_layer, v.target_module, v.target_layer, v.rule)
                 for v in health.layer_violations],
                columns=["Source", "Source Layer", "Target", "Target Layer", "Rule"],
            ),
            hide_index=True,
        )
    else:
        st.caption("No layer violations.")

    st.subheader("Circular dependencies")
    if health.circular_dependencies:
        st.dataframe(
            pd.DataFrame(
                [(c.size, ", ".join(c.modules)) for c in health.circular_dependencies],
                columns=["Modules in Cycle", "Members"],
            ),
            hide_index=True,
        )
    else:
        st.caption("No circular dependencies.")

    st.subheader("Orphaned modules")
    if health.orphaned_modules:
        st.dataframe(
            pd.DataFrame(
                [(o.module_name, o.module_path, o.language, o.layer_name) for o in health.orphaned_modules],
                columns=["Module", "Path", "Language", "Layer"],
            ),
            hide_index=True,
        )
    else:
        st.caption("No orphaned modules.")


# --------------------------------------------------------------------------- architecture intelligence


def render_architecture_intelligence(store: SQLiteStore, settings: Settings) -> None:
    """Show the stored Architecture Health Score, module scores, hubs and insights."""
    repository_id = st.session_state.get(ACTIVE_REPOSITORY)
    if repository_id is None:
        st.info("Scan or select a repository in the Repository Scanner tab to see its architecture intelligence.")
        return
    service = RepositoryService(store)
    try:
        insights = service.get_architecture_insights(repository_id)
        # Count the stored modules themselves (as Repository Health does), not the per-layer totals.
        module_count = len(service.get_architecture_modules(repository_id))
    except sqlite3.Error:
        st.error("Could not load the architecture intelligence. See the application logs.")
        return
    if module_count == 0:
        st.info("No architecture inventory for this repository yet. Use Rescan in the Repository Scanner tab.")
        return

    generate = st.button(
        "Regenerate intelligence" if insights else "Generate intelligence",
        help="Score the stored architecture inventory again (no rescan, no model call)",
    )
    if generate:
        try:
            service.generate_architecture_intelligence(repository_id)
            insights = service.get_architecture_insights(repository_id)
        except sqlite3.Error:
            st.error("Could not save the architecture intelligence. See the application logs.")
            return
    if not insights:
        st.info("No architecture intelligence stored for this repository yet. Use Generate intelligence.")
        return

    try:
        scores = service.get_module_scores(repository_id, settings.architecture_intelligence.top_limit)
    except sqlite3.Error:
        st.error("Could not load the module scores. See the application logs.")
        return
    by_type: dict[str, list] = {}
    for insight in insights:
        by_type.setdefault(insight.insight_type, []).append(insight)
    health = by_type.get(REPOSITORY_HEALTH, [None])[0]
    hubs = by_type.get(DEPENDENCY_HUB, [])
    referenced = by_type.get(MOST_REFERENCED, [])
    orphans = by_type.get(ORPHANED_MODULE, [])

    score_metric, hub_metric, high_metric, orphan_metric = st.columns(4)
    if health is not None:
        grade = health.title.rsplit("grade ", 1)[-1].rstrip(")")
        score_metric.metric("Health Score", f"{health.score:g}/100", help=f"Grade {grade}")
    hub_metric.metric("Dependency Hubs", f"{len(hubs):,}")
    high_metric.metric("High Risk Hubs", f"{sum(h.severity == 'HIGH' for h in hubs):,}")
    orphan_metric.metric("Orphaned Modules", f"{len(orphans):,}")
    if health is not None:
        (st.success if health.severity == "INFO" else st.warning)(f"**{health.title}.** {health.description}")
        st.caption(f"Generated {health.created_at} UTC from the stored inventory.")

    st.subheader("Dependency hubs")
    if hubs:
        st.dataframe(
            pd.DataFrame([(h.severity, h.title, int(h.score), h.description) for h in hubs],
                         columns=["Risk", "Hub", "Inbound", "Detail"]),
            hide_index=True,
        )
    else:
        st.caption("No module has an unusually high number of inbound relationships.")

    st.subheader("Top modules by importance score")
    if scores and scores[0].importance_score > 0:
        ranked = pd.DataFrame(
            [(s.module_name, s.layer_name, s.inbound_relationships, s.outbound_relationships, s.importance_score)
             for s in scores if s.importance_score > 0],
            columns=["Module", "Layer", "Inbound", "Outbound", "Importance Score"],
        )
        st.plotly_chart(px.bar(
            ranked.iloc[::-1],  # highest at the top of a horizontal bar chart
            y="Module",
            x=["Inbound", "Outbound"],
            orientation="h",
            labels={"value": "Relationships", "variable": "Direction"},
            title="Importance score = inbound + outbound relationships",
        ))
        st.dataframe(ranked, hide_index=True)
    else:
        st.caption("No module has any relationship.")

    st.subheader("Most referenced modules")
    if referenced:
        st.dataframe(
            pd.DataFrame([(r.title.split(": ", 1)[-1], int(r.score), r.description) for r in referenced],
                         columns=["Module", "Inbound", "Detail"]),
            hide_index=True,
        )
    else:
        st.caption("No relationships point at any module.")

    st.subheader("Orphaned modules")
    if orphans:
        st.dataframe(pd.DataFrame([o.title.split(": ", 1)[-1] for o in orphans], columns=["Path"]), hide_index=True)
    else:
        st.caption("No orphaned modules.")

    st.subheader("All insights")
    severity = st.selectbox("Severity", ["All", *SEVERITIES], key="intelligence_severity_filter")
    st.dataframe(
        pd.DataFrame(
            [(i.severity, i.insight_type, i.title, i.score, i.description)
             for i in insights if severity in ("All", i.severity)],
            columns=["Severity", "Type", "Title", "Score", "Description"],
        ),
        hide_index=True,
    )


# --------------------------------------------------------------------------- hotspots

RISK_COLORS = {"LOW": "#2e7d32", "MEDIUM": "#f9a825", "HIGH": "#ef6c00", "CRITICAL": "#c62828"}


def _hotspot_table(hotspots, columns=("Module", "Layer", "Hotspot", "Risk", "Ca", "Ce", "Instability")):
    values = {
        "Module": lambda h: h.module_name, "Layer": lambda h: h.layer_name, "Hotspot": lambda h: h.hotspot_score,
        "Risk": lambda h: h.risk_level, "Ca": lambda h: h.afferent_coupling, "Ce": lambda h: h.efferent_coupling,
        "Instability": lambda h: round(h.instability, 2), "Importance": lambda h: h.importance_score,
    }
    return pd.DataFrame([[values[c](h) for c in columns] for h in hotspots], columns=list(columns))


def render_hotspots(store: SQLiteStore, settings: Settings) -> None:
    """Show the stored hotspot analysis: risk score, refactoring targets, coupling and stability."""
    repository_id = st.session_state.get(ACTIVE_REPOSITORY)
    if repository_id is None:
        st.info("Scan or select a repository in the Repository Scanner tab to see its hotspots.")
        return
    service = RepositoryService(store)
    try:
        module_count = len(service.get_architecture_modules(repository_id))
        analysis = service.get_hotspot_analysis(repository_id)
    except sqlite3.Error:
        st.error("Could not load the hotspot analysis. See the application logs.")
        return
    if module_count == 0:
        st.info("No architecture inventory for this repository yet. Use Rescan in the Repository Scanner tab.")
        return

    run = st.button(
        "Re-run hotspot analysis" if analysis else "Run hotspot analysis",
        help="Rank coupling hotspots of the stored inventory (no rescan, no model call)",
    )
    if run:
        try:
            analysis = service.run_hotspot_analysis(repository_id)
        except sqlite3.Error:
            st.error("Could not save the hotspot analysis. See the application logs.")
            return
    if analysis is None:
        st.info("No hotspot analysis stored for this repository yet. Use Run hotspot analysis.")
        return

    risk = analysis.repository_risk
    score, level, top, analysed = st.columns(4)
    score.metric("Repository Risk Score", f"{risk.overall_risk_score:g}/100",
                 help="Mean hotspot score of the top refactoring targets")
    level.metric("Risk Level", risk.risk_level)
    top.metric("Top Hotspot", risk.top_hotspot or "none")
    analysed.metric("Modules Analysed", f"{len(analysis.hotspots):,}")
    (st.warning if risk.risk_level in ("HIGH", "CRITICAL") else st.info)(
        "**Start here:** "
        + ", ".join(f"{i}. {h.module_name}" for i, h in enumerate(analysis.refactoring_targets[:3], 1))
        if analysis.refactoring_targets else "No module has any coupling, so there is nothing to rank."
    )
    st.caption(
        "Hotspot score = importance × 0.40 + instability × 30 × Ca/(Ca+1) + Ce × 0.20 + Ca × 0.10, scaled so the "
        "repository's top module is 100. Ca: modules depending on it. Ce: modules it depends on. "
        "Instability = Ce / (Ca + Ce)."
    )

    targets = analysis.refactoring_targets
    st.subheader("Top refactoring targets")
    if targets:
        frame = _hotspot_table(targets, ("Module", "Layer", "Hotspot", "Risk", "Ca", "Ce", "Instability", "Importance"))
        frame.insert(0, "Rank", range(1, len(frame) + 1))
        st.plotly_chart(px.bar(
            frame, x="Hotspot", y="Module", color="Risk", orientation="h",
            color_discrete_map=RISK_COLORS, title="Hotspot score", range_x=[0, 100],
            # Colour groups would otherwise reorder the axis; list bottom-up so rank 1 is on top.
            category_orders={"Module": frame["Module"].tolist()[::-1],
                             "Risk": ["CRITICAL", "HIGH", "MEDIUM", "LOW"]},
        ))
        st.dataframe(frame, hide_index=True)
    else:
        st.caption("No module has a hotspot score above 0.")

    distribution, coupling = st.columns(2)
    distribution.plotly_chart(px.bar(
        x=list(analysis.risk_distribution), y=list(analysis.risk_distribution.values()),
        color=list(analysis.risk_distribution), color_discrete_map=RISK_COLORS,
        labels={"x": "Risk level", "y": "Modules", "color": "Risk"}, title="Risk distribution",
    ))
    if targets:
        coupling.plotly_chart(px.bar(
            _hotspot_table(targets).iloc[::-1], y="Module", x=["Ca", "Ce"], orientation="h", barmode="group",
            labels={"value": "Modules", "variable": "Coupling"},
            title="Coupling of the refactoring targets (Ca in, Ce out)",
        ))
    if analysis.hotspots:
        st.plotly_chart(px.histogram(
            _hotspot_table(analysis.hotspots), x="Instability", nbins=10, range_x=[0, 1],
            labels={"Instability": "Instability (0 stable, 1 unstable)"}, title="Instability of analysed modules",
        ))

    st.subheader("Top dependency hubs")
    if analysis.dependency_hubs:
        st.dataframe(pd.DataFrame(
            [(h.module_name, h.layer_name, h.inbound_relationships, h.z_score, h.risk_level)
             for h in analysis.dependency_hubs],
            columns=["Module", "Layer", "Inbound", "z-score", "Hub Risk"]), hide_index=True)
    else:
        st.caption("No module has an unusually high number of inbound relationships.")

    st.subheader("Highest risk modules")
    if analysis.highest_risk:
        st.dataframe(_hotspot_table(analysis.highest_risk), hide_index=True)
    else:
        st.caption("No module is at HIGH or CRITICAL risk.")

    stable, unstable = st.columns(2)
    with stable:
        st.subheader("Most stable modules")
        if analysis.most_stable:
            st.dataframe(_hotspot_table(analysis.most_stable, ("Module", "Instability", "Ca", "Ce")), hide_index=True)
        else:
            st.caption("No module has dependents.")
    with unstable:
        st.subheader("Most unstable modules")
        if analysis.most_unstable:
            st.dataframe(_hotspot_table(analysis.most_unstable, ("Module", "Instability", "Ca", "Ce")),
                         hide_index=True)
        else:
            st.caption("No module has dependencies.")

    st.subheader("Report")
    if st.button("Generate hotspot report", help="Write outputs/reports/hotspot_report.md"):
        try:
            path = service.write_hotspot_report(repository_id, settings.resolve(settings.paths.outputs) / "reports")
        except (OSError, ValueError, sqlite3.Error) as exc:
            st.error(f"Could not write the report. {exc}")
        else:
            st.success(f"Report written to {path}")
            st.download_button(
                "Download hotspot_report.md",
                data=path.read_text(encoding="utf-8"),
                file_name=path.name,
                mime="text/markdown",
            )


# --------------------------------------------------------------------------- exports

LAST_EXPORT = "repository_export_result"
FORMAT_LABELS = {"markdown": "Markdown (audit.md)", "json": "JSON (audit.json)",
                 "mermaid": "Mermaid (layers.mmd, hotspots.mmd)"}
MIME_TYPES = {".md": "text/markdown", ".json": "application/json", ".mmd": "text/plain"}


def render_exports(store: SQLiteStore, settings: Settings) -> None:
    """Export the selected repository's stored findings as Markdown, JSON and Mermaid files."""
    repository_id = st.session_state.get(ACTIVE_REPOSITORY)
    if repository_id is None:
        st.info("Scan or select a repository in the Repository Scanner tab to export it.")
        return
    service = RepositoryService(store)
    try:
        module_count = len(service.get_architecture_modules(repository_id))
        has_intelligence = bool(service.get_architecture_insights(repository_id))
        has_hotspots = service.get_hotspot_analysis(repository_id) is not None
    except sqlite3.Error:
        st.error("Could not load the stored analysis. See the application logs.")
        return
    if module_count == 0:
        st.info("No architecture inventory for this repository yet. Use Rescan in the Repository Scanner tab.")
        return

    st.write("Exports contain everything stored for this repository. Nothing is re-scanned or re-analysed.")
    missing = [name for name, present in (("Architecture Intelligence", has_intelligence),
                                          ("Hotspots", has_hotspots)) if not present]
    if missing:
        st.warning("Not generated yet, so exported as empty: " + ", ".join(missing)
                   + ". Generate them in their tabs, or Rescan, for a complete export.")
    formats = st.multiselect("Formats", list(FORMATS), default=list(FORMATS),
                             format_func=FORMAT_LABELS.get, key="export_formats")
    if st.button("Export", type="primary", disabled=not formats,
                 help="Write the files to outputs/exports/<id>-<repository>/"):
        try:
            st.session_state[LAST_EXPORT] = service.export_repository(
                repository_id, formats, settings.resolve(settings.paths.outputs) / settings.exports.subdirectory)
        except (OSError, ValueError, sqlite3.Error) as exc:
            st.error(f"Could not write the export. {exc}")
            return

    result = st.session_state.get(LAST_EXPORT)
    if result is None or result.repository_id != repository_id:
        return
    st.success(f"Exported to {result.directory}")
    for fmt, paths in result.files.items():
        for path in paths:
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8")
            st.download_button(f"Download {path.name}", data=text, file_name=path.name,
                               mime=MIME_TYPES.get(path.suffix, "text/plain"), key=f"download_{path.name}")
            if fmt == "mermaid":
                with st.expander(f"Preview {path.name}"):
                    st.code(text, language="mermaid")


# --------------------------------------------------------------------------- MCP servers
# Server registry and health audit, unchanged from the page's previous version.


def audit_server(server: dict, timeout: float) -> str:
    """Return a short health status for one registered server."""
    endpoint = server["endpoint"].strip()
    if server["transport"] == "stdio":
        try:
            executable = shlex.split(endpoint, posix=False)[0]
        except (ValueError, IndexError):
            return "❌ invalid command"
        return "✅ executable found" if shutil.which(executable) else f"❌ '{executable}' not on PATH"
    try:
        resp = requests.get(endpoint, timeout=timeout)
        return f"✅ HTTP {resp.status_code}" if resp.status_code < 500 else f"⚠️ HTTP {resp.status_code}"
    except requests.RequestException as exc:
        return f"❌ {type(exc).__name__}"


def render_mcp_servers(store: SQLiteStore, settings: Settings) -> None:
    """Register MCP servers and check that they are reachable."""
    st.write("Keep an inventory of Model Context Protocol servers and verify they are reachable.")

    with st.expander("Register a server", expanded=False):
        with st.form("mcp_form", clear_on_submit=True):
            name = st.text_input("Name")
            transport = st.selectbox("Transport", ["stdio", "http", "sse"])
            endpoint = st.text_input("Command (stdio) or URL (http/sse)")
            description = st.text_area("Description", height=80)
            if st.form_submit_button("Save"):
                if name and endpoint:
                    try:
                        store.insert(
                            "mcp_servers",
                            {"name": name, "transport": transport, "endpoint": endpoint, "description": description},
                        )
                        store.log_audit("mcp.register", name)
                        st.success(f"Registered {name}")
                    except Exception as exc:
                        st.error(f"Could not save: {exc}")
                else:
                    st.error("Name and endpoint are required.")

    servers = store.query("SELECT * FROM mcp_servers ORDER BY name")
    if not servers:
        st.info("No MCP servers registered yet.")
        return

    if st.button("Run audit", type="primary"):
        now = datetime.now().isoformat(timespec="seconds")
        for server in servers:
            status = audit_server(server, settings.mcp.audit_timeout_seconds)
            store.update("mcp_servers", server["id"], {"last_status": status, "last_checked": now})
        store.log_audit("mcp.audit", f"{len(servers)} servers")
        servers = store.query("SELECT * FROM mcp_servers ORDER BY name")

    st.dataframe(
        [
            {k: s[k] for k in ("name", "transport", "endpoint", "last_status", "last_checked")}
            for s in servers
        ],
        hide_index=True,
    )
