"""Architecture Intelligence: health findings computed from a stored architecture inventory.

Reads only ``architecture_modules``, ``module_relationships`` and
``entry_points`` (written by the Architecture Inventory Engine). It never
reads repository files, re-scans or writes to the database, and it calls no
model. Only ``imports`` relationships form the module graph; ``references``
count only toward orphan detection, and ``depends_on`` (external packages) is
ignored.

Findings:

* **Top connected modules**: largest fan-in + fan-out.
* **Most imported modules**: largest fan-in.
* **Layer violations**: imports that break :data:`LAYER_RULES`.
* **Circular dependencies**: strongly connected components of two or more modules.
* **Orphaned modules**: code modules with no internal import in either
  direction and no incoming reference, excluding tests, entry points and
  package ``__init__`` files.
"""
from __future__ import annotations

from typing import Iterable

from core_kit.logger import get_logger
from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.architecture_inventory import ArchitectureInventory
from projects.mcp_auditor.architecture_models import (
    AI, BACKEND, CONFIGURATION, DATABASE, DOCUMENTATION, FRONTEND, IMPORTS, INFRASTRUCTURE, LAYERS,
    REFERENCES, TESTS, ArchitectureModule, CircularDependency, EntryPoint, HealthCheck,
    LayerViolation, ModuleConnectivity, ModuleRelationship, OrphanedModule, RepositoryHealth,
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

    entry_paths = {e.file_path for e in entry_points}
    orphans = [
        OrphanedModule(module_name=m.module_name, module_path=m.module_path,
                       language=m.language, layer_name=m.layer_name)
        for m in sorted(modules, key=lambda m: m.module_path)
        if m.language in CODE_LANGUAGES
        and m.layer_name != TESTS
        and m.module_path not in entry_paths
        and not m.module_path.endswith("__init__.py")
        and not incoming[m.module_name] and not outgoing[m.module_name]
        and m.module_name not in referenced
    ]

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


def _check(name: str, count: int, problem: tuple[str, str], ok: str) -> HealthCheck:
    """``problem`` is (plural, singular) wording."""
    if count:
        return HealthCheck(name=name, count=count, status="warn", detail=f"{count} {problem[count == 1]}")
    return HealthCheck(name=name, count=0, status="pass", detail=ok.capitalize())


class ArchitectureIntelligence:
    """Read a repository's stored inventory and compute its health findings."""

    def __init__(self, store: SQLiteStore) -> None:
        self.inventory = ArchitectureInventory(store)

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
