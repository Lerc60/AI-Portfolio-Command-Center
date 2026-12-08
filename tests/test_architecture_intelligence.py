"""Architecture Intelligence tests: connectivity, layer violations, cycles, orphans, read-only service and page."""
from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.architecture_intelligence import (
    analyze_inventory, strongly_connected_components, violated_rule,
)
from projects.mcp_auditor.architecture_inventory import ArchitectureInventory
from projects.mcp_auditor.architecture_models import (
    ArchitectureInventoryResult, ArchitectureModule, EntryPoint, ModuleRelationship,
)
from projects.mcp_auditor.repository_service import RepositoryService

RID = 1

MODULES = [  # (name, path, language, layer)
    ("app", "app.py", "Python", "Frontend"),
    ("ui.page", "ui/page.py", "Python", "Frontend"),
    ("core", "core/__init__.py", "Python", "Backend"),
    ("core.service", "core/service.py", "Python", "Backend"),
    ("core.helpers", "core/helpers.py", "Python", "Backend"),
    ("core.unused", "core/unused.py", "Python", "Backend"),
    ("core.db", "core/db.py", "Python", "Database"),
    ("core.settings", "core/settings.py", "Python", "Configuration"),
    ("core.llm", "core/llm.py", "Python", "AI"),
    ("scripts.tool", "scripts/tool.py", "Python", "Infrastructure"),
    ("run", "run.py", "Python", "Backend"),
    ("tests.test_x", "tests/test_x.py", "Python", "Tests"),
    ("tests.fixture", "tests/fixture.py", "Python", "Tests"),
    ("web/lonely.ts", "web/lonely.ts", "TypeScript", "Frontend"),
    ("web/linked.js", "web/linked.js", "JavaScript", "Frontend"),
    ("docs/readme.md", "docs/readme.md", "Markdown", "Documentation"),
    ("config.yaml", "config.yaml", "YAML", "Configuration"),
]
IMPORTS = [
    ("app", "ui.page"), ("app", "core.service"),
    ("core.service", "core.db"), ("core.service", "core.llm"), ("core.service", "core.helpers"),
    ("core.service", "tests.test_x"),            # Backend -> Tests
    ("core.helpers", "core.service"),
    ("core.db", "core.settings"), ("core.db", "core.service"),  # Database -> Backend
    ("core.llm", "ui.page"),                     # AI -> Frontend
    ("core.settings", "scripts.tool"),           # Configuration -> Infrastructure
    ("scripts.tool", "core.llm"),                # tooling may import anything but tests
]
OTHER_RELATIONSHIPS = [
    ("docs/readme.md", "web/linked.js", "references"),
    ("app", "streamlit", "depends_on"),
    ("web/lonely.ts", "react", "depends_on"),    # external packages do not connect a module
]
ENTRY_POINTS = [("app.py", "python"), ("run.py", "python")]


def _inventory(repository_id: int = RID) -> ArchitectureInventoryResult:
    return ArchitectureInventoryResult(
        repository_id=repository_id,
        modules=[ArchitectureModule(repository_id=repository_id, module_name=n, module_path=p,
                                    language=lang, layer_name=layer) for n, p, lang, layer in MODULES],
        relationships=[ModuleRelationship(repository_id=repository_id, source_module=s, target_module=t,
                                          relationship_type="imports") for s, t in IMPORTS]
        + [ModuleRelationship(repository_id=repository_id, source_module=s, target_module=t,
                              relationship_type=kind) for s, t, kind in OTHER_RELATIONSHIPS],
        entry_points=[EntryPoint(repository_id=repository_id, file_path=p, entry_type=kind)
                      for p, kind in ENTRY_POINTS],
    )


def _analyze(limit: int = 10):
    inv = _inventory()
    return analyze_inventory(RID, inv.modules, inv.relationships, inv.entry_points, limit)


# --------------------------------------------------------------------------- graph and rules


def test_strongly_connected_components() -> None:
    edges = {"a": {"b"}, "b": {"c"}, "c": {"a", "d"}, "d": set(), "e": {"e"}, "f": {"g"}, "g": {"f"}}
    components = sorted(strongly_connected_components(edges, edges))
    assert components == [["a", "b", "c"], ["d"], ["e"], ["f", "g"]]


def test_scc_handles_deep_graphs_without_recursion() -> None:
    n = 5000
    edges = {f"m{i}": {f"m{(i + 1) % n}"} for i in range(n)}
    assert [len(c) for c in strongly_connected_components(edges, edges)] == [n]


@pytest.mark.parametrize(
    ("source", "target", "fragment"),
    [
        ("Backend", "Tests", "test modules"),
        ("Frontend", "Tests", "test modules"),
        ("Backend", "Frontend", "frontend modules"),
        ("AI", "Frontend", "frontend modules"),
        ("Frontend", "Infrastructure", "infrastructure scripts"),
        ("Database", "Backend", "database layer"),
        ("Configuration", "Database", "Configuration must not"),
        ("Frontend", "Backend", None),
        ("Backend", "Database", None),
        ("AI", "Configuration", None),
        ("Infrastructure", "Frontend", None),
        ("Tests", "Frontend", None),
        ("Infrastructure", "Tests", "test modules"),
    ],
)
def test_layer_rules(source: str, target: str, fragment: str | None) -> None:
    rule = violated_rule(source, target)
    assert (rule is None) if fragment is None else (fragment in rule)


# --------------------------------------------------------------------------- findings


def test_top_connected_and_most_imported() -> None:
    health = _analyze()
    assert health.module_count == len(MODULES)
    assert health.import_count == len(IMPORTS)
    assert [c.module_name for c in health.top_connected] == [
        "core.service", "core.llm", "core.db", "ui.page", "core.helpers", "core.settings",
        "scripts.tool", "app", "tests.test_x",
    ]
    service = health.top_connected[0]
    assert (service.imported_by, service.imports, service.total) == (3, 4, 7)
    assert [(c.module_name, c.imported_by) for c in health.most_imported[:3]] == [
        ("core.service", 3), ("core.llm", 2), ("ui.page", 2),
    ]
    limited = _analyze(limit=3)
    assert [c.module_name for c in limited.top_connected] == ["core.service", "core.llm", "core.db"]
    assert len(limited.most_imported) == 3


def test_layer_violations() -> None:
    violations = _analyze().layer_violations
    assert [(v.source_module, v.target_module, v.source_layer, v.target_layer) for v in violations] == [
        ("core.db", "core.service", "Database", "Backend"),
        ("core.llm", "ui.page", "AI", "Frontend"),
        ("core.service", "tests.test_x", "Backend", "Tests"),
        ("core.settings", "scripts.tool", "Configuration", "Infrastructure"),
    ]
    assert all(v.rule for v in violations)


def test_circular_dependencies() -> None:
    cycles = _analyze().circular_dependencies
    assert [(c.size, c.modules) for c in cycles] == [(3, ["core.db", "core.helpers", "core.service"])]


def test_orphaned_modules() -> None:
    # Excluded: package __init__, tests, entry points (run.py), referenced files, non-code files,
    # and modules that only depend on external packages are still orphans.
    assert [o.module_path for o in _analyze().orphaned_modules] == ["core/unused.py", "web/lonely.ts"]


def test_health_checks() -> None:
    checks = {c.name: (c.status, c.count) for c in _analyze().checks}
    assert checks == {
        "Layer violations": ("warn", 4),
        "Circular dependencies": ("warn", 1),
        "Orphaned modules": ("warn", 2),
    }
    clean = analyze_inventory(RID, [], [], [])
    assert [c.status for c in clean.checks] == ["pass", "pass", "pass"]
    assert clean.top_connected == clean.most_imported == []


# --------------------------------------------------------------------------- stored inventory


@pytest.fixture
def stored(store: SQLiteStore, tmp_path: Path) -> int:
    """Store the hand-built inventory for a real (empty) repository row, without the scanner."""
    (tmp_path / "repo").mkdir()
    with store.connect() as conn:
        conn.execute("INSERT INTO repositories (path, name) VALUES (?, ?)", (str(tmp_path / "repo"), "repo"))
        repository_id = conn.execute("SELECT id FROM repositories").fetchone()["id"]
    ArchitectureInventory(store).save_inventory(_inventory(repository_id))
    return repository_id


def test_service_reads_stored_inventory_only(store: SQLiteStore, stored: int) -> None:
    tables = ("architecture_modules", "module_relationships", "technology_layers", "entry_points",
              "repository_files", "scan_history")
    before = {t: store.count(t) for t in tables}
    health = RepositoryService(store).get_repository_health(stored)
    assert {t: store.count(t) for t in tables} == before  # nothing written, nothing scanned
    assert len(health.layer_violations) == 4
    assert health.circular_dependencies[0].size == 3
    assert [o.module_name for o in health.orphaned_modules] == ["core.unused", "web/lonely.ts"]


def test_health_after_real_scan(store: SQLiteStore, tmp_path: Path) -> None:
    root = tmp_path / "scanned"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "a.py").write_text("from pkg import b\n")
    (root / "pkg" / "b.py").write_text("from pkg import a\n")
    (root / "pkg" / "spare.py").write_text("import os\n")
    service = RepositoryService(store)
    health = service.get_repository_health(service.scan_repository(root).repository_id)
    assert [c.modules for c in health.circular_dependencies] == [["pkg.a", "pkg.b"]]
    assert [o.module_name for o in health.orphaned_modules] == ["pkg.spare"]


# --------------------------------------------------------------------------- Streamlit


def _render_mcp_auditor(db_path: str) -> None:
    from core_kit.settings import get_settings
    from core_kit.sqlite_store import SQLiteStore
    from streamlit_pages import mcp_auditor

    mcp_auditor.render(SQLiteStore(db_path), get_settings())


def test_repository_health_tab(store: SQLiteStore, stored: int) -> None:
    at = AppTest.from_function(_render_mcp_auditor, args=(str(store.db_path),), default_timeout=30)
    at.session_state["active_repository_id"] = stored
    at.run()

    assert not at.exception
    assert "Repository Health" in [tab.label for tab in at.tabs]
    metrics = {metric.label: metric.value for metric in at.metric}
    assert metrics["Internal Imports"] == str(len(IMPORTS))
    assert metrics["Layer Violations"] == "4"
    assert metrics["Cycles"] == "1"
    assert metrics["Orphans"] == "2"
    warnings = [w.value for w in at.warning]
    assert any("Layer violations" in w and "4 imports" in w for w in warnings)
    assert any("Circular dependencies" in w and "1 group of modules imports" in w for w in warnings)
    assert any(h.value == "Top connected modules" for h in at.subheader)
    # The fixture stores no files, dependencies or layer rows, so the only chart is the fan-in/fan-out chart.
    assert len(at.get("plotly_chart")) == 1
