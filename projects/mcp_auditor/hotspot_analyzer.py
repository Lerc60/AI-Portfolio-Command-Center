"""Hotspot Analyzer: technical-debt and coupling hotspots from the stored architecture inventory.

Answers "what should I change first?" with deterministic coupling metrics
(no model is called, no repository file is read, nothing is re-scanned).
Reads ``architecture_modules`` and ``module_relationships``; writes only
``coupling_metrics``, ``hotspots`` and ``repository_risk``.

Metrics (Robert C. Martin's package coupling metrics, applied per module):

* **Afferent coupling (Ca)**: distinct repository modules that depend on the
  module (``imports`` or ``references`` pointing at it).
* **Efferent coupling (Ce)**: distinct repository modules the module depends on.
  External packages count only with ``hotspots.include_external_efferent``.
* **Instability**: ``I = Ce / (Ca + Ce)``; 0.0 is stable, 1.0 highly unstable.
  A module with no coupling at all gets 0.0.
* **Importance**: the Architecture Intelligence importance score (inbound +
  outbound relationship rows of every type).

Hotspot score (weights in ``config.yaml``)::

    raw = importance * 0.40 + I * 30 * Ca / (Ca + 1) + Ce * 0.20 + Ca * 0.10
    hotspot_score = 100 * raw / (highest raw score in the repository)

The ``Ca / (Ca + 1)`` damping keeps modules nothing depends on (pages,
scripts, entry points) from scoring 30 points for instability alone: they are
unstable, but changing them affects nobody. Set
``hotspots.weight_instability_by_dependents: false`` for the undamped formula.

Risk levels: 0-25 LOW, 26-50 MEDIUM, 51-75 HIGH, 76-100 CRITICAL.
Repository risk score: the mean hotspot score of the top refactoring targets.

Only code modules outside the Tests layer are scored (configurable); test
modules still count as dependents of the code they import.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator

from core_kit.exporters import REPORT_TEMPLATE, render_template
from core_kit.logger import get_logger
from core_kit.settings import HotspotConfig, HotspotWeightsConfig, get_settings
from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.architecture_intelligence import (
    CODE_LANGUAGES, calculate_module_scores, identify_dependency_hubs,
)
from projects.mcp_auditor.architecture_inventory import ArchitectureInventory
from projects.mcp_auditor.architecture_models import (
    DEPENDS_ON, IMPORTS, REFERENCES, ArchitectureModule, ModuleRelationship,
)
from projects.mcp_auditor.hotspot_models import (
    CRITICAL, HIGH, HOTSPOT_RISK_LEVELS, LOW, MEDIUM, REPORT_FILE_NAME, CouplingMetric, Hotspot,
    HotspotAnalysis, RepositoryRisk,
)
from projects.mcp_auditor.intelligence_models import ModuleScore

log = get_logger(__name__)

MODULE_EDGES = (IMPORTS, REFERENCES)  # relationship types that make one repository module depend on another


# =========================================================================== coupling metrics


def _internal_edges(
    modules: Iterable[ArchitectureModule], relationships: Iterable[ModuleRelationship]
) -> tuple[set[str], set[tuple[str, str]]]:
    names = {m.module_name for m in modules}
    edges = {
        (r.source_module, r.target_module) for r in relationships
        if r.relationship_type in MODULE_EDGES and r.source_module in names and r.target_module in names
        and r.source_module != r.target_module
    }
    return names, edges


def calculate_afferent_coupling(
    modules: list[ArchitectureModule], relationships: list[ModuleRelationship]
) -> dict[str, int]:
    """Ca of every module: the number of distinct repository modules that depend on it."""
    names, edges = _internal_edges(modules, relationships)
    ca = dict.fromkeys(names, 0)
    for _, target in edges:
        ca[target] += 1
    return ca


def calculate_efferent_coupling(
    modules: list[ArchitectureModule], relationships: list[ModuleRelationship], include_external: bool = False
) -> dict[str, int]:
    """Ce of every module: the number of distinct repository modules it depends on.

    With ``include_external``, distinct external packages (``depends_on``) count too.
    """
    names, edges = _internal_edges(modules, relationships)
    ce = dict.fromkeys(names, 0)
    for source, _ in edges:
        ce[source] += 1
    if include_external:
        external = {(r.source_module, r.target_module) for r in relationships
                    if r.relationship_type == DEPENDS_ON and r.source_module in names}
        for source, _ in external:
            ce[source] += 1
    return ce


def calculate_instability(afferent: int, efferent: int) -> float:
    """``I = Ce / (Ca + Ce)``, from 0.0 (stable) to 1.0 (unstable); 0.0 for a module with no coupling."""
    total = afferent + efferent
    return efferent / total if total else 0.0


def calculate_hotspot_score(
    importance: float,
    instability: float,
    efferent: int,
    afferent: int,
    weights: HotspotWeightsConfig | None = None,
    weight_instability_by_dependents: bool = True,
) -> float:
    """Raw (un-normalised) hotspot score of one module.

    ``importance*0.40 + instability*30*damping + Ce*0.20 + Ca*0.10``, where
    ``damping = Ca / (Ca + 1)`` (or 1 when ``weight_instability_by_dependents`` is off).
    """
    w = weights or HotspotWeightsConfig()
    damping = afferent / (afferent + 1) if weight_instability_by_dependents else 1.0
    return (importance * w.importance + instability * w.instability * damping
            + efferent * w.efferent + afferent * w.afferent)


def risk_level_for(score: float, thresholds: dict[str, float] | None = None) -> str:
    """LOW (<= 25), MEDIUM (<= 50), HIGH (<= 75) or CRITICAL, with configurable upper bounds."""
    thresholds = thresholds or HotspotConfig().risk_thresholds
    for level in (LOW, MEDIUM, HIGH):
        if score <= thresholds[level]:
            return level
    return CRITICAL


# =========================================================================== hotspots and rankings


def calculate_coupling_metrics(
    repository_id: int, modules: list[ArchitectureModule], relationships: list[ModuleRelationship]
) -> list[CouplingMetric]:
    """Relationship counts of every module (the Architecture Intelligence importance score)."""
    return [
        CouplingMetric(repository_id=repository_id, module_name=s.module_name,
                       incoming_relationships=s.inbound_relationships,
                       outgoing_relationships=s.outbound_relationships, importance_score=s.importance_score)
        for s in calculate_module_scores(repository_id, modules, relationships)
    ]


def hotspot_candidates(modules: list[ArchitectureModule], config: HotspotConfig) -> list[ArchitectureModule]:
    """Modules that get a hotspot score: code modules outside the excluded layers (by default)."""
    return [m for m in modules
            if m.layer_name not in config.exclude_layers and (not config.code_only or m.language in CODE_LANGUAGES)]


def identify_hotspots(
    repository_id: int,
    modules: list[ArchitectureModule],
    relationships: list[ModuleRelationship],
    config: HotspotConfig | None = None,
) -> list[Hotspot]:
    """Score every candidate module, normalise to 0-100 and assign a risk level, highest first."""
    config = config or HotspotConfig()
    ca = calculate_afferent_coupling(modules, relationships)
    ce = calculate_efferent_coupling(modules, relationships, config.include_external_efferent)
    importance = {m.module_name: m.importance_score
                  for m in calculate_coupling_metrics(repository_id, modules, relationships)}
    scored = []
    for m in hotspot_candidates(modules, config):
        name = m.module_name
        instability = calculate_instability(ca[name], ce[name])
        raw = calculate_hotspot_score(importance[name], instability, ce[name], ca[name],
                                      config.weights, config.weight_instability_by_dependents)
        scored.append((m, raw, instability))
    top = max((raw for _, raw, _ in scored), default=0.0)
    hotspots = []
    for m, raw, instability in scored:
        score = round(100 * raw / top, 1) if top > 0 else 0.0
        hotspots.append(Hotspot(
            repository_id=repository_id, module_name=m.module_name, layer_name=m.layer_name,
            hotspot_score=score, raw_score=round(raw, 3), risk_level=risk_level_for(score, config.risk_thresholds),
            afferent_coupling=ca[m.module_name], efferent_coupling=ce[m.module_name],
            instability=round(instability, 4), importance_score=importance[m.module_name],
        ))
    return sorted(hotspots, key=_by_score)


def _by_score(h: Hotspot) -> tuple:
    return (-h.hotspot_score, -h.afferent_coupling, h.module_name)


def rank_refactoring_targets(hotspots: list[Hotspot], limit: int = 10) -> list[Hotspot]:
    """The recommended review order: highest hotspot scores first (modules scoring 0 are left out)."""
    return [h for h in sorted(hotspots, key=_by_score) if h.hotspot_score > 0][:limit]


def most_stable_modules(hotspots: list[Hotspot], limit: int = 10) -> list[Hotspot]:
    """Depended-on modules with the lowest instability (most dependents first on ties)."""
    ranked = [h for h in hotspots if h.afferent_coupling > 0]
    return sorted(ranked, key=lambda h: (h.instability, -h.afferent_coupling, h.module_name))[:limit]


def most_unstable_modules(hotspots: list[Hotspot], limit: int = 10) -> list[Hotspot]:
    """Modules with dependencies and the highest instability (most dependencies first on ties)."""
    ranked = [h for h in hotspots if h.efferent_coupling > 0]
    return sorted(ranked, key=lambda h: (-h.instability, -h.efferent_coupling, h.module_name))[:limit]


def generate_repository_risk(
    repository_id: int, hotspots: list[Hotspot], config: HotspotConfig | None = None
) -> RepositoryRisk:
    """Repository risk score: mean hotspot score of the top refactoring targets, with its risk level."""
    config = config or HotspotConfig()
    targets = rank_refactoring_targets(hotspots, config.top_limit)
    score = round(sum(h.hotspot_score for h in targets) / len(targets), 1) if targets else 0.0
    return RepositoryRisk(
        repository_id=repository_id, overall_risk_score=score,
        risk_level=risk_level_for(score, config.risk_thresholds),
        top_hotspot=targets[0].module_name if targets else "",
    )


def build_analysis(
    repository_id: int,
    coupling_metrics: list[CouplingMetric],
    hotspots: list[Hotspot],
    repository_risk: RepositoryRisk,
    config: HotspotConfig | None = None,
) -> HotspotAnalysis:
    """Derive every ranking shown in the dashboard and report from the scored modules."""
    config = config or HotspotConfig()
    hotspots = sorted(hotspots, key=_by_score)
    layers = {h.module_name: h.layer_name for h in hotspots}
    scores = [ModuleScore(repository_id=repository_id, module_name=c.module_name, layer_name=layers.get(c.module_name, ""),
                          importance_score=c.importance_score, inbound_relationships=c.incoming_relationships,
                          outbound_relationships=c.outgoing_relationships) for c in coupling_metrics]
    return HotspotAnalysis(
        repository_id=repository_id,
        coupling_metrics=coupling_metrics,
        hotspots=hotspots,
        refactoring_targets=rank_refactoring_targets(hotspots, config.top_limit),
        highest_risk=[h for h in hotspots if h.risk_level in (CRITICAL, HIGH)],
        most_stable=most_stable_modules(hotspots, config.top_limit),
        most_unstable=most_unstable_modules(hotspots, config.top_limit),
        dependency_hubs=identify_dependency_hubs(scores, get_settings().architecture_intelligence.hubs),
        risk_distribution={level: sum(h.risk_level == level for h in hotspots) for level in HOTSPOT_RISK_LEVELS},
        repository_risk=repository_risk,
    )


# =========================================================================== report


def review_reason(h: Hotspot) -> str:
    """One template sentence on why a module is worth reviewing (no AI)."""
    coupling = (f"{h.afferent_coupling} module(s) depend on it and it depends on {h.efferent_coupling} "
                f"(instability {h.instability:.2f}).")
    if h.afferent_coupling and h.instability >= 0.5:
        advice = "Unstable yet depended on: reduce its outgoing dependencies or put a stable interface in front of it."
    elif h.afferent_coupling >= 5:
        advice = "Stable core: a change here ripples to its dependents, so review its interface and tests first."
    elif not h.afferent_coupling:
        advice = "Nothing depends on it, so changes stay local."
    else:
        advice = "Moderately coupled: review after the modules above."
    return f"{coupling} {advice}"


def generate_hotspot_report(
    repository_name: str, repository_path: str, analysis: HotspotAnalysis, generated: str | None = None
) -> str:
    """Render the Markdown hotspot report from an analysis (template text only)."""
    risk = analysis.repository_risk
    dist = analysis.risk_distribution
    summary = (
        f"**{_md(repository_name)}**  \nPath: `{repository_path}`\n\n"
        f"- Repository Risk Score: **{risk.overall_risk_score:g} / 100 ({risk.risk_level})**\n"
        f"- Top hotspot: **{_md(risk.top_hotspot) or 'none'}**\n"
        f"- Modules analysed: {len(analysis.hotspots)} code modules "
        f"({len(analysis.coupling_metrics)} modules in the inventory)\n\n"
        "Hotspot score = importance x 0.40 + instability x 30 x Ca/(Ca+1) + Ce x 0.20 + Ca x 0.10, "
        "scaled so this repository's highest-scoring module is 100. Ca: modules that depend on it; "
        "Ce: modules it depends on; instability = Ce/(Ca+Ce). The repository risk score is the mean hotspot "
        "score of the top refactoring targets. Risk levels: 0-25 LOW, 26-50 MEDIUM, 51-75 HIGH, 76-100 CRITICAL."
    )
    if analysis.refactoring_targets:
        targets = _table(
            ["Rank", "Module", "Layer", "Hotspot", "Risk", "Ca", "Ce", "Instability", "Importance"],
            [(i, h.module_name, h.layer_name, f"{h.hotspot_score:g}", h.risk_level, h.afferent_coupling,
              h.efferent_coupling, f"{h.instability:.2f}", f"{h.importance_score:g}")
             for i, h in enumerate(analysis.refactoring_targets, 1)],
        )
    else:
        targets = "No module has any coupling, so there is nothing to rank."
    risk_body = _table(["Risk Level", "Modules"], [(level, dist.get(level, 0)) for level in HOTSPOT_RISK_LEVELS])
    if analysis.highest_risk:
        risk_body += "\n\nHighest risk modules (CRITICAL and HIGH): " + ", ".join(
            f"{_md(h.module_name)} ({h.hotspot_score:g})" for h in analysis.highest_risk) + "."
    if analysis.most_stable:
        risk_body += "\n\nMost stable modules (many dependents, few dependencies):\n\n" + _table(
            ["Module", "Instability", "Ca", "Ce"],
            [(h.module_name, f"{h.instability:.2f}", h.afferent_coupling, h.efferent_coupling)
             for h in analysis.most_stable])
    if analysis.most_unstable:
        risk_body += "\n\nMost unstable modules (many dependencies, few dependents):\n\n" + _table(
            ["Module", "Instability", "Ca", "Ce"],
            [(h.module_name, f"{h.instability:.2f}", h.afferent_coupling, h.efferent_coupling)
             for h in analysis.most_unstable])
    hubs = _table(
        ["Module", "Layer", "Inbound", "z-score", "Risk"],
        [(h.module_name, h.layer_name, h.inbound_relationships, f"{h.z_score:g}", h.risk_level)
         for h in analysis.dependency_hubs],
    ) if analysis.dependency_hubs else "No module has an unusually high number of inbound relationships."
    order = "\n".join(
        f"{i}. **{_md(h.module_name)}** (hotspot {h.hotspot_score:g}, {h.risk_level}): {review_reason(h)}"
        for i, h in enumerate(analysis.refactoring_targets, 1)
    ) or "Nothing to review."
    return render_template(
        REPORT_TEMPLATE,
        title=f"Hotspot Report: {repository_name}",
        generated=generated or datetime.now().strftime("%Y-%m-%d %H:%M"),
        sections=[
            {"heading": "Repository Summary", "body": summary},
            {"heading": f"Top {len(analysis.refactoring_targets)} Refactoring Targets", "body": targets},
            {"heading": "Risk Analysis", "body": risk_body},
            {"heading": "Dependency Hubs", "body": hubs},
            {"heading": "Recommended Review Order", "body": order},
        ],
    )


def _md(value: object) -> str:
    return str(value).replace("|", "\\|")


def _table(headers: list[str], rows: Iterable[Iterable[object]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(_md(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)


# =========================================================================== persistence


class HotspotAnalyzer:
    """Analyze a repository's stored inventory, persist the hotspots and write the report."""

    def __init__(self, store: SQLiteStore, config: HotspotConfig | None = None) -> None:
        self.store = store
        self.inventory = ArchitectureInventory(store)
        self.config = config or get_settings().hotspots

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        try:
            with self.store.connect() as conn:
                yield conn
        except sqlite3.Error:
            log.exception("Hotspot database operation failed")
            raise

    def analyze(self, repository_id: int) -> HotspotAnalysis:
        """Compute coupling metrics, hotspots and the repository risk. Writes nothing."""
        modules = self.inventory.get_modules(repository_id)
        relationships = self.inventory.get_module_relationships(repository_id)
        hotspots = identify_hotspots(repository_id, modules, relationships, self.config)
        return build_analysis(
            repository_id,
            calculate_coupling_metrics(repository_id, modules, relationships),
            hotspots,
            generate_repository_risk(repository_id, hotspots, self.config),
            self.config,
        )

    def run_analysis(self, repository_id: int) -> HotspotAnalysis:
        """Analyze the stored inventory and replace the repository's hotspot rows."""
        analysis = self.analyze(repository_id)
        self.save_analysis(analysis)
        risk = analysis.repository_risk
        log.info(
            "hotspot_analysis.completed repository_id=%s modules=%d risk=%.1f level=%s top=%s",
            repository_id, len(analysis.hotspots), risk.overall_risk_score, risk.risk_level, risk.top_hotspot,
        )
        return analysis

    def save_analysis(self, analysis: HotspotAnalysis) -> None:
        """Replace ``coupling_metrics``, ``hotspots`` and ``repository_risk`` rows in one transaction."""
        rid = analysis.repository_id
        records = [*analysis.coupling_metrics, *analysis.hotspots, analysis.repository_risk]
        if any(record.repository_id != rid for record in records):
            raise ValueError(f"Hotspot analysis contains records of another repository than {rid}")
        with self._connect() as conn:
            for table in ("coupling_metrics", "hotspots", "repository_risk"):
                conn.execute(f"DELETE FROM {table} WHERE repository_id = ?", (rid,))
            conn.executemany(
                "INSERT INTO coupling_metrics (repository_id, module_name, incoming_relationships, "
                "outgoing_relationships, importance_score) VALUES (?, ?, ?, ?, ?)",
                [(rid, c.module_name, c.incoming_relationships, c.outgoing_relationships, c.importance_score)
                 for c in analysis.coupling_metrics],
            )
            conn.executemany(
                "INSERT INTO hotspots (repository_id, module_name, hotspot_score, risk_level, afferent_coupling, "
                "efferent_coupling, instability) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(rid, h.module_name, h.hotspot_score, h.risk_level, h.afferent_coupling, h.efferent_coupling,
                  h.instability) for h in analysis.hotspots],
            )
            conn.execute(
                "INSERT INTO repository_risk (repository_id, overall_risk_score, top_hotspot) VALUES (?, ?, ?)",
                (rid, analysis.repository_risk.overall_risk_score, analysis.repository_risk.top_hotspot),
            )

    # ------------------------------------------------------------------ queries
    def get_repository_risk(self, repository_id: int) -> RepositoryRisk | None:
        """The stored repository risk, or None when no analysis has run."""
        rows = self.store.query(
            "SELECT repository_id, overall_risk_score, top_hotspot, created_at FROM repository_risk "
            "WHERE repository_id = ? ORDER BY id DESC LIMIT 1", (repository_id,))
        if not rows:
            return None
        row = rows[0]
        return RepositoryRisk(**row, risk_level=risk_level_for(row["overall_risk_score"], self.config.risk_thresholds))

    def get_hotspots(self, repository_id: int) -> list[Hotspot]:
        """Stored hotspots, highest score first, with layer and importance joined back in."""
        rows = self.store.query(
            "SELECT h.repository_id, h.module_name, COALESCE(m.layer_name, '') AS layer_name, h.hotspot_score, "
            "h.risk_level, h.afferent_coupling, h.efferent_coupling, h.instability, "
            "COALESCE(c.importance_score, 0) AS importance_score FROM hotspots h "
            "LEFT JOIN architecture_modules m ON m.repository_id = h.repository_id AND m.module_name = h.module_name "
            "LEFT JOIN coupling_metrics c ON c.repository_id = h.repository_id AND c.module_name = h.module_name "
            "WHERE h.repository_id = ? ORDER BY h.hotspot_score DESC, h.afferent_coupling DESC, h.module_name",
            (repository_id,))
        return [Hotspot(**row) for row in rows]

    def get_coupling_metrics(self, repository_id: int) -> list[CouplingMetric]:
        """Stored coupling metrics, highest importance first."""
        rows = self.store.query(
            "SELECT repository_id, module_name, incoming_relationships, outgoing_relationships, importance_score "
            "FROM coupling_metrics WHERE repository_id = ? ORDER BY importance_score DESC, module_name",
            (repository_id,))
        return [CouplingMetric(**row) for row in rows]

    def load_analysis(self, repository_id: int) -> HotspotAnalysis | None:
        """Rebuild the full analysis (rankings included) from stored rows, or None when none is stored."""
        risk = self.get_repository_risk(repository_id)
        if risk is None:
            return None
        return build_analysis(repository_id, self.get_coupling_metrics(repository_id),
                              self.get_hotspots(repository_id), risk, self.config)

    def write_report(self, repository_id: int, output_dir: Path | None = None) -> Path:
        """Write ``hotspot_report.md`` (default: ``outputs/reports``) from the stored analysis.

        Runs the analysis first when none is stored. The file is overwritten by each run.
        """
        repository = self.store.query("SELECT name, path FROM repositories WHERE id = ?", (repository_id,))
        if not repository:
            raise ValueError(f"Unknown repository id {repository_id}")
        analysis = self.load_analysis(repository_id) or self.run_analysis(repository_id)
        text = generate_hotspot_report(repository[0]["name"], repository[0]["path"], analysis)
        if output_dir is None:
            settings = get_settings()
            output_dir = settings.resolve(settings.paths.outputs) / "reports"
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / REPORT_FILE_NAME
        path.write_text(text, encoding="utf-8")
        log.info("hotspot_report.written repository_id=%s path=%s", repository_id, path)
        return path


__all__ = [
    "HotspotAnalyzer", "calculate_afferent_coupling", "calculate_efferent_coupling",
    "calculate_instability", "calculate_hotspot_score", "identify_hotspots", "rank_refactoring_targets",
    "generate_repository_risk", "generate_hotspot_report",
]
