"""Architecture Intelligence: health findings computed from a stored architecture inventory.

Reads only ``architecture_modules``, ``module_relationships`` and
``entry_points`` (written by the Architecture Inventory Engine). It never
reads repository files or re-scans, and it calls no model.

Repository Health findings (computed on demand, never stored). Only
``imports`` relationships form the module graph; ``references`` count only
toward orphan detection, and ``depends_on`` (external packages) is ignored:

* **Top connected modules**: largest fan-in + fan-out.
* **Most imported modules**: largest fan-in.
* **Layer violations**: imports that break :data:`LAYER_RULES`.
* **Circular dependencies**: strongly connected components of two or more modules.
* **Orphaned modules**: code modules with no internal import in either
  direction and no incoming reference, excluding tests, entry points and
  package ``__init__`` files.

Sprint 4 (v0.5.0) adds stored intelligence on top of those findings:

* **Module importance scores**: ``inbound + outbound`` over every stored
  relationship row (:func:`calculate_module_scores`), stored in ``module_scores``.
* **Top modules / most referenced modules**: top 10 by score and by incoming
  relationships (external packages included in the latter).
* **Dependency hubs**: modules whose inbound count is unusually high (z-score),
  with a LOW / MEDIUM / HIGH risk level.
* **Architecture Health Score**: 100 minus capped, configurable deductions.
* **Insights**: template-worded findings stored in ``architecture_insights``.

``analyze_inventory`` and :meth:`ArchitectureIntelligence.analyze` are
read-only; only :meth:`ArchitectureIntelligence.generate_intelligence` writes,
and only to ``module_scores`` and ``architecture_insights``. Thresholds and
weights come from ``architecture_intelligence`` in ``config.yaml``.
"""
from __future__ import annotations

import statistics
from typing import Iterable

from core_kit.logger import get_logger
from core_kit.settings import ArchitectureIntelligenceConfig, HubRiskConfig, get_settings
from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.architecture_inventory import ArchitectureInventory
from projects.mcp_auditor.architecture_models import (
    AI, BACKEND, CONFIGURATION, DATABASE, DOCUMENTATION, FRONTEND, IMPORTS, INFRASTRUCTURE, LAYERS,
    REFERENCES, TESTS, ArchitectureModule, CircularDependency, EntryPoint, HealthCheck,
    LayerViolation, ModuleConnectivity, ModuleRelationship, OrphanedModule, RepositoryHealth,
)
from projects.mcp_auditor.intelligence_models import (
    DEPENDENCY_HUB, HIGH, INFO, LOW, MEDIUM, MOST_REFERENCED, ORPHANED_MODULE, REPOSITORY_HEALTH, RISK_LEVELS,
    TOP_MODULE, ArchitectureHealthScore, ArchitectureInsight, ArchitectureIntelligenceResult, DependencyHub,
    HealthDeduction, ModuleScore, ReferencedModule,
)

log = get_logger(__name__)

DEFAULT_LIMIT = 10
CODE_LANGUAGES = frozenset({"Python", "JavaScript", "TypeScript", "React"})

# (source layers, forbidden target layers, rule). The first matching rule names the violation.
# Tests may import anything; Infrastructure (scripts, CI) may import anything except tests.
LAYER_RULES: tuple[tuple[frozenset[str], frozenset[str], str], ...] = (
    (frozenset(LAYERS) - {TESTS}, frozenset({TESTS}),
     "Production code must not import test modules"),
    (frozenset({BACKEND, AI, DATABASE, CONFIGURATION, DOCUMENTATION}), frozenset({FRONTEND}),
     "Only the frontend and tooling may import frontend modules"),
    (frozenset({FRONTEND, BACKEND, AI, DATABASE, CONFIGURATION}), frozenset({INFRASTRUCTURE}),
     "Application code must not import infrastructure scripts"),
    (frozenset({DATABASE}), frozenset({BACKEND, AI}),
     "The database layer must not import application layers"),
    (frozenset({CONFIGURATION}), frozenset({BACKEND, AI, DATABASE}),
     "Configuration must not import application or database layers"),
)


def violated_rule(source_layer: str, target_layer: str) -> str | None:
    """The first layer rule an import from ``source_layer`` to ``target_layer`` breaks, if any."""
    for sources, targets, rule in LAYER_RULES:
        if source_layer in sources and target_layer in targets:
            return rule
    return None


def strongly_connected_components(nodes: Iterable[str], edges: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan's algorithm, iterative (no recursion limit). Components are returned sorted."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[list[str]] = []
    counter = 0

    for root in sorted(nodes):
        if root in index:
            continue
        work: list[tuple[str, Iterable[str]]] = [(root, iter(sorted(edges.get(root, ()))))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, children = work[-1]
            advanced = False
            for child in children:
                if child not in index:
                    index[child] = low[child] = counter
                    counter += 1
                    stack.append(child)
                    on_stack.add(child)
                    work.append((child, iter(sorted(edges.get(child, ())))))
                    advanced = True
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            if advanced:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                components.append(sorted(component))
    return components


def analyze_inventory(
    repository_id: int,
    modules: list[ArchitectureModule],
    relationships: list[ModuleRelationship],
    entry_points: list[EntryPoint],
    limit: int = DEFAULT_LIMIT,
) -> RepositoryHealth:
    """Compute every health finding from inventory rows (pure function, no I/O)."""
    by_name = {m.module_name: m for m in modules}
    outgoing: dict[str, set[str]] = {name: set() for name in by_name}
    incoming: dict[str, set[str]] = {name: set() for name in by_name}
    referenced: set[str] = set()
    for rel in relationships:
        if rel.source_module not in by_name or rel.target_module not in by_name:
            continue
        if rel.relationship_type == IMPORTS:
            outgoing[rel.source_module].add(rel.target_module)
            incoming[rel.target_module].add(rel.source_module)
        elif rel.relationship_type == REFERENCES:
            referenced.add(rel.target_module)

    connectivity = [
        ModuleConnectivity(
            module_name=name,
            layer_name=by_name[name].layer_name,
            imported_by=len(incoming[name]),
            imports=len(outgoing[name]),
            total=len(incoming[name]) + len(outgoing[name]),
        )
        for name in by_name
    ]
    top_connected = sorted(
        (c for c in connectivity if c.total), key=lambda c: (-c.total, -c.imported_by, c.module_name)
    )[:limit]
    most_imported = sorted(
        (c for c in connectivity if c.imported_by), key=lambda c: (-c.imported_by, c.module_name)
    )[:limit]

    violations = []
    for source in sorted(outgoing):
        for target in sorted(outgoing[source]):
            source_layer, target_layer = by_name[source].layer_name, by_name[target].layer_name
            if rule := violated_rule(source_layer, target_layer):
                violations.append(LayerViolation(
                    source_module=source, source_layer=source_layer,
                    target_module=target, target_layer=target_layer, rule=rule,
                ))

    cycles = sorted(
        (CircularDependency(modules=component, size=len(component))
         for component in strongly_connected_components(by_name, outgoing) if len(component) > 1),
        key=lambda c: (-c.size, c.modules),
    )

    orphans = _orphans(modules, incoming, outgoing, referenced, entry_points)

    import_count = sum(len(targets) for targets in outgoing.values())
    checks = [
        _check("Layer violations", len(violations), ("imports break the layer rules", "import breaks the layer rules"),
               "every import follows the layer rules"),
        _check("Circular dependencies", len(cycles), ("groups of modules import each other", "group of modules imports each other"),
               "the import graph has no cycles"),
        _check("Orphaned modules", len(orphans), ("code modules are not connected by any import", "code module is not connected by any import"),
               "every code module is connected"),
    ]
    return RepositoryHealth(
        repository_id=repository_id,
        module_count=len(modules),
        import_count=import_count,
        top_connected=top_connected,
        most_imported=most_imported,
        layer_violations=violations,
        circular_dependencies=cycles,
        orphaned_modules=orphans,
        checks=checks,
    )


def _orphans(
    modules: list[ArchitectureModule],
    incoming: dict[str, set[str]],
    outgoing: dict[str, set[str]],
    referenced: set[str],
    entry_points: list[EntryPoint],
) -> list[OrphanedModule]:
    """Code modules with no internal import either way and no incoming reference (see module docstring)."""
    return [
        OrphanedModule(module_name=m.module_name, module_path=m.module_path,
                       language=m.language, layer_name=m.layer_name)
        for m in orphan_candidates(modules, entry_points)
        if not incoming.get(m.module_name) and not outgoing.get(m.module_name)
        and m.module_name not in referenced
    ]


def orphan_candidates(modules: list[ArchitectureModule], entry_points: list[EntryPoint]) -> list[ArchitectureModule]:
    """Modules that can be orphans: code outside the Tests layer, not an entry point or package ``__init__``."""
    entry_paths = {e.file_path for e in entry_points}
    return [
        m for m in sorted(modules, key=lambda m: m.module_path)
        if m.language in CODE_LANGUAGES
        and m.layer_name != TESTS
        and m.module_path not in entry_paths
        and not m.module_path.endswith("__init__.py")
    ]


def _check(name: str, count: int, problem: tuple[str, str], ok: str) -> HealthCheck:
    """``problem`` is (plural, singular) wording."""
    if count:
        return HealthCheck(name=name, count=count, status="warn", detail=f"{count} {problem[count == 1]}")
    return HealthCheck(name=name, count=0, status="pass", detail=ok.capitalize())


# =========================================================================== Sprint 4 (v0.5.0)
# Importance scores, dependency hubs, the Architecture Health Score and insights.
# Pure functions over inventory rows; ArchitectureIntelligence persists their output.


def calculate_module_scores(
    repository_id: int, modules: list[ArchitectureModule], relationships: list[ModuleRelationship]
) -> list[ModuleScore]:
    """Score every repository module: ``importance = inbound + outbound`` relationship rows.

    Every stored relationship counts (imports, depends_on and references), so a
    ``depends_on`` row adds one outbound relationship to its source module.
    External packages are not repository modules and get no score. Sorted by
    score, then inbound count (both descending), then name.
    """
    names = {m.module_name: m.layer_name for m in modules}
    inbound = dict.fromkeys(names, 0)
    outbound = dict.fromkeys(names, 0)
    for rel in relationships:
        if rel.source_module in outbound:
            outbound[rel.source_module] += 1
        if rel.target_module in inbound:
            inbound[rel.target_module] += 1
    scores = [
        ModuleScore(
            repository_id=repository_id, module_name=name, layer_name=layer,
            importance_score=float(inbound[name] + outbound[name]),
            inbound_relationships=inbound[name], outbound_relationships=outbound[name],
        )
        for name, layer in names.items()
    ]
    return sorted(scores, key=lambda s: (-s.importance_score, -s.inbound_relationships, s.module_name))


def identify_top_modules(scores: list[ModuleScore], limit: int = DEFAULT_LIMIT) -> list[ModuleScore]:
    """The ``limit`` modules with the highest importance score (modules scoring 0 are left out)."""
    ranked = sorted(scores, key=lambda s: (-s.importance_score, -s.inbound_relationships, s.module_name))
    return [s for s in ranked if s.importance_score > 0][:limit]


def identify_most_referenced_modules(
    modules: list[ArchitectureModule], relationships: list[ModuleRelationship], limit: int = DEFAULT_LIMIT
) -> list[ReferencedModule]:
    """Relationship targets with the most incoming relationships, external packages included."""
    layers = {m.module_name: m.layer_name for m in modules}
    counts: dict[str, int] = {}
    for rel in relationships:
        counts[rel.target_module] = counts.get(rel.target_module, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]
    return [
        ReferencedModule(module_name=name, inbound_relationships=count,
                         is_external=name not in layers, layer_name=layers.get(name, ""))
        for name, count in ranked
    ]


def identify_orphaned_modules(
    modules: list[ArchitectureModule], relationships: list[ModuleRelationship], entry_points: list[EntryPoint]
) -> list[OrphanedModule]:
    """Code modules with 0 inbound and 0 outbound relationships to other repository modules.

    Same definition as the Repository Health view: only ``imports`` and
    incoming ``references`` between repository modules connect a module, and
    tests, entry points, package ``__init__`` files and non-code files are
    never orphans (see the module docstring).
    """
    names = {m.module_name for m in modules}
    incoming: dict[str, set[str]] = {}
    outgoing: dict[str, set[str]] = {}
    referenced: set[str] = set()
    for rel in relationships:
        if rel.source_module not in names or rel.target_module not in names:
            continue
        if rel.relationship_type == IMPORTS:
            outgoing.setdefault(rel.source_module, set()).add(rel.target_module)
            incoming.setdefault(rel.target_module, set()).add(rel.source_module)
        elif rel.relationship_type == REFERENCES:
            referenced.add(rel.target_module)
    return _orphans(modules, incoming, outgoing, referenced, entry_points)


def identify_dependency_hubs(scores: list[ModuleScore], config: HubRiskConfig | None = None) -> list[DependencyHub]:
    """Modules whose inbound count is unusually high for this repository.

    ``z = (inbound - mean) / stdev`` over the inbound counts of all modules
    (population standard deviation). A module is a hub when it has at least
    ``min_inbound`` inbound relationships and ``z >= low_z``; ``medium_z`` and
    ``high_z`` raise the risk level. A repository where every module has the
    same inbound count has no hubs.
    """
    config = config or HubRiskConfig()
    if not scores:
        return []
    counts = [s.inbound_relationships for s in scores]
    mean = statistics.fmean(counts)
    stdev = statistics.pstdev(counts)
    if stdev == 0:
        return []
    hubs = []
    for s in scores:
        z = (s.inbound_relationships - mean) / stdev
        if s.inbound_relationships < config.min_inbound or z < config.low_z:
            continue
        risk = HIGH if z >= config.high_z else MEDIUM if z >= config.medium_z else LOW
        hubs.append(DependencyHub(
            module_name=s.module_name, layer_name=s.layer_name,
            inbound_relationships=s.inbound_relationships, z_score=round(z, 2), risk_level=risk,
        ))
    return sorted(hubs, key=lambda h: (-h.inbound_relationships, h.module_name))


def generate_repository_health(
    repository_id: int,
    dependency_hubs: list[DependencyHub],
    orphaned_count: int,
    orphan_candidate_count: int,
    cycle_count: int,
    layer_violation_count: int,
    config: ArchitectureIntelligenceConfig | None = None,
) -> ArchitectureHealthScore:
    """Architecture Health Score: 100 minus capped deductions, rounded to one decimal.

    * Dependency hubs: points per hub by risk level.
    * Orphaned modules: points per percent of orphan candidates that are orphaned.
    * Circular dependencies and layer violations: points per finding (both
      computed by the existing Repository Health analysis).

    Every factor appears in ``deductions``, zero or not, so the score is explainable.
    """
    config = config or ArchitectureIntelligenceConfig()
    w = config.health_weights
    risk_counts = {level: sum(h.risk_level == level for h in dependency_hubs) for level in RISK_LEVELS}
    hub_points = risk_counts[HIGH] * w.hub_high + risk_counts[MEDIUM] * w.hub_medium + risk_counts[LOW] * w.hub_low
    orphan_percent = 100 * orphaned_count / orphan_candidate_count if orphan_candidate_count else 0.0
    deductions = [
        HealthDeduction(
            factor="Dependency hubs", count=len(dependency_hubs), points=min(hub_points, w.hub_cap),
            detail=f"{risk_counts[HIGH]} high, {risk_counts[MEDIUM]} medium, {risk_counts[LOW]} low risk",
        ),
        HealthDeduction(
            factor="Orphaned modules", count=orphaned_count,
            points=min(orphan_percent * w.orphan_per_percent, w.orphan_cap),
            detail=f"{orphan_percent:.1f}% of {orphan_candidate_count} code modules",
        ),
        HealthDeduction(
            factor="Circular dependencies", count=cycle_count,
            points=min(cycle_count * w.per_cycle, w.cycle_cap),
            detail=f"{cycle_count} group(s) of modules import each other",
        ),
        HealthDeduction(
            factor="Layer violations", count=layer_violation_count,
            points=min(layer_violation_count * w.per_layer_violation, w.layer_violation_cap),
            detail=f"{layer_violation_count} import(s) break the layer rules",
        ),
    ]
    for d in deductions:
        d.points = round(d.points, 1)
    score = round(max(0.0, 100 - sum(d.points for d in deductions)), 1)
    return ArchitectureHealthScore(
        repository_id=repository_id, score=score, grade=grade_for(score, config.grade_thresholds),
        deductions=deductions,
    )


def grade_for(score: float, thresholds: dict[str, float]) -> str:
    """The first grade whose minimum the score reaches (highest minimum first), else F."""
    for grade, minimum in sorted(thresholds.items(), key=lambda item: -item[1]):
        if score >= minimum:
            return grade
    return "F"


GRADE_SEVERITY = {"A": INFO, "B": INFO, "C": LOW, "D": MEDIUM}  # F -> HIGH


def generate_insights(
    repository_id: int,
    health: ArchitectureHealthScore,
    top_modules: list[ModuleScore],
    most_referenced: list[ReferencedModule],
    dependency_hubs: list[DependencyHub],
    orphaned_modules: list[OrphanedModule],
) -> list[ArchitectureInsight]:
    """Turn the findings into ranked, template-worded insights (no model is called).

    Order: the health score, dependency hubs, top modules, most referenced
    modules, then orphaned modules.
    """
    lost = [f"{d.factor} -{d.points:g}" for d in health.deductions if d.points]
    insights = [ArchitectureInsight(
        repository_id=repository_id, insight_type=REPOSITORY_HEALTH,
        title=f"Architecture Health Score: {health.score:g}/100 (grade {health.grade})",
        description=("Points deducted: " + ", ".join(lost) + ".") if lost else "No deductions.",
        score=health.score, severity=GRADE_SEVERITY.get(health.grade, HIGH),
    )]
    insights += [
        ArchitectureInsight(
            repository_id=repository_id, insight_type=DEPENDENCY_HUB,
            title=f"{h.module_name} is a {h.risk_level} risk dependency hub",
            description=(
                f"{h.inbound_relationships} inbound relationships, {h.z_score:g} standard deviations above "
                "the repository mean. A change here reaches many modules: keep its interface stable and tested."
            ),
            score=float(h.inbound_relationships), severity=h.risk_level,
        )
        for h in dependency_hubs
    ]
    insights += [
        ArchitectureInsight(
            repository_id=repository_id, insight_type=TOP_MODULE,
            title=f"#{rank} most connected: {s.module_name}",
            description=(f"Importance score {s.importance_score:g} = {s.inbound_relationships} inbound + "
                         f"{s.outbound_relationships} outbound relationships ({s.layer_name} layer)."),
            score=s.importance_score,
        )
        for rank, s in enumerate(top_modules, 1)
    ]
    insights += [
        ArchitectureInsight(
            repository_id=repository_id, insight_type=MOST_REFERENCED,
            title=f"#{rank} most referenced: {r.module_name}",
            description=f"{r.inbound_relationships} relationships point at this "
            + ("external package." if r.is_external else f"module ({r.layer_name} layer)."),
            score=float(r.inbound_relationships),
        )
        for rank, r in enumerate(most_referenced, 1)
    ]
    insights += [
        ArchitectureInsight(
            repository_id=repository_id, insight_type=ORPHANED_MODULE,
            title=f"Orphaned module: {o.module_path}",
            description=("No other module imports it and it imports no other module. "
                         "It may be dead code, or loaded dynamically (for example with importlib)."),
            score=0.0, severity=LOW,
        )
        for o in orphaned_modules
    ]
    return insights


class ArchitectureIntelligence:
    """Read a repository's stored inventory, compute its findings and persist the intelligence."""

    def __init__(self, store: SQLiteStore, config: ArchitectureIntelligenceConfig | None = None) -> None:
        self.store = store
        self.inventory = ArchitectureInventory(store)
        self.config = config or get_settings().architecture_intelligence

    def get_repository_health(self, repository_id: int, limit: int = DEFAULT_LIMIT) -> RepositoryHealth:
        health = analyze_inventory(
            repository_id,
            self.inventory.get_modules(repository_id),
            self.inventory.get_module_relationships(repository_id),
            self.inventory.get_entry_points(repository_id),
            limit,
        )
        log.info(
            "architecture_health.computed repository_id=%s modules=%d imports=%d violations=%d cycles=%d orphans=%d",
            repository_id, health.module_count, health.import_count, len(health.layer_violations),
            len(health.circular_dependencies), len(health.orphaned_modules),
        )
        return health

    # ------------------------------------------------------------------ Sprint 4: scores and insights
    def analyze(self, repository_id: int) -> ArchitectureIntelligenceResult:
        """Compute module scores, hubs, orphans, the health score and insights. Writes nothing."""
        modules = self.inventory.get_modules(repository_id)
        relationships = self.inventory.get_module_relationships(repository_id)
        entry_points = self.inventory.get_entry_points(repository_id)
        limit = self.config.top_limit

        scores = calculate_module_scores(repository_id, modules, relationships)
        top_modules = identify_top_modules(scores, limit)
        most_referenced = identify_most_referenced_modules(modules, relationships, limit)
        hubs = identify_dependency_hubs(scores, self.config.hubs)
        orphans = identify_orphaned_modules(modules, relationships, entry_points)
        findings = analyze_inventory(repository_id, modules, relationships, entry_points, limit)
        health = generate_repository_health(
            repository_id, hubs, len(orphans), len(orphan_candidates(modules, entry_points)),
            len(findings.circular_dependencies), len(findings.layer_violations), self.config,
        )
        return ArchitectureIntelligenceResult(
            repository_id=repository_id,
            module_scores=scores,
            top_modules=top_modules,
            most_referenced=most_referenced,
            dependency_hubs=hubs,
            orphaned_modules=orphans,
            health=health,
            insights=generate_insights(repository_id, health, top_modules, most_referenced, hubs, orphans),
        )

    def generate_intelligence(self, repository_id: int) -> ArchitectureIntelligenceResult:
        """Analyze the stored inventory and replace the repository's scores and insights."""
        result = self.analyze(repository_id)
        self.save_intelligence(result)
        log.info(
            "architecture_intelligence.generated repository_id=%s modules=%d hubs=%d orphans=%d "
            "health=%.1f grade=%s insights=%d",
            repository_id, len(result.module_scores), len(result.dependency_hubs),
            len(result.orphaned_modules), result.health.score, result.health.grade, len(result.insights),
        )
        return result

    def save_intelligence(self, result: ArchitectureIntelligenceResult) -> None:
        """Replace the repository's ``module_scores`` and ``architecture_insights`` rows in one transaction."""
        rid = result.repository_id
        if any(r.repository_id != rid for r in [*result.module_scores, *result.insights]):
            raise ValueError(f"Intelligence contains records of another repository than {rid}")
        with self.store.connect() as conn:
            for table in ("module_scores", "architecture_insights"):
                conn.execute(f"DELETE FROM {table} WHERE repository_id = ?", (rid,))
            conn.executemany(
                "INSERT INTO module_scores (repository_id, module_name, importance_score, "
                "inbound_relationships, outbound_relationships) VALUES (?, ?, ?, ?, ?)",
                [(rid, s.module_name, s.importance_score, s.inbound_relationships, s.outbound_relationships)
                 for s in result.module_scores],
            )
            conn.executemany(
                "INSERT INTO architecture_insights (repository_id, insight_type, title, description, score, severity) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(rid, i.insight_type, i.title, i.description, i.score, i.severity) for i in result.insights],
            )

    def get_module_scores(self, repository_id: int, limit: int | None = None) -> list[ModuleScore]:
        """Stored module scores, highest first, with each module's layer from the inventory."""
        sql = (
            "SELECT s.repository_id, s.module_name, COALESCE(m.layer_name, '') AS layer_name, s.importance_score, "
            "s.inbound_relationships, s.outbound_relationships FROM module_scores s "
            "LEFT JOIN architecture_modules m ON m.repository_id = s.repository_id AND m.module_name = s.module_name "
            "WHERE s.repository_id = ? "
            "ORDER BY s.importance_score DESC, s.inbound_relationships DESC, s.module_name"
        )
        params: tuple = (repository_id,)
        if limit is not None:
            sql += " LIMIT ?"
            params += (limit,)
        return [ModuleScore(**row) for row in self.store.query(sql, params)]

    def get_insights(self, repository_id: int, insight_type: str | None = None) -> list[ArchitectureInsight]:
        """Stored insights in the order they were generated, optionally of one type."""
        sql = ("SELECT repository_id, insight_type, title, description, score, severity, created_at "
               "FROM architecture_insights WHERE repository_id = ?")
        params: tuple = (repository_id,)
        if insight_type is not None:
            sql += " AND insight_type = ?"
            params += (insight_type,)
        return [ArchitectureInsight(**row) for row in self.store.query(sql + " ORDER BY id", params)]
