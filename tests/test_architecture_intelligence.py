"""Architecture Intelligence tests.

Sprint 3 findings (connectivity, layer violations, cycles, orphans, read-only service and page) and
Sprint 4 intelligence (module scores, hubs, health score, insights, persistence, migration and page).
"""
from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core_kit.sqlite_store import SQLiteStore
from core_kit.settings import ArchitectureIntelligenceConfig, HubRiskConfig, PROJECT_ROOT, get_settings
from projects.mcp_auditor.architecture_intelligence import (
    ArchitectureIntelligence, analyze_inventory, calculate_module_scores, generate_insights,
    generate_repository_health, grade_for, identify_dependency_hubs, identify_most_referenced_modules,
    identify_orphaned_modules, identify_top_modules, strongly_connected_components, violated_rule,
)
from projects.mcp_auditor.architecture_inventory import ArchitectureInventory
from projects.mcp_auditor.architecture_models import (
    ArchitectureInventoryResult, ArchitectureModule, EntryPoint, ModuleRelationship,
)
from projects.mcp_auditor.intelligence_models import (
    DEPENDENCY_HUB, MOST_REFERENCED, ORPHANED_MODULE, REPOSITORY_HEALTH, TOP_MODULE, DependencyHub, ModuleScore,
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


# =========================================================================== Sprint 4: intelligence


def _scores():
    inv = _inventory()
    return calculate_module_scores(RID, inv.modules, inv.relationships)


def _scores_from_inbound(counts: list[int]) -> list[ModuleScore]:
    return [ModuleScore(repository_id=RID, module_name=f"m{i:02d}", importance_score=float(n),
                        inbound_relationships=n, outbound_relationships=0) for i, n in enumerate(counts)]


def test_module_scores_count_every_relationship_row() -> None:
    scores = {s.module_name: s for s in _scores()}
    assert len(scores) == len(MODULES)  # one per repository module; external packages get none
    assert "streamlit" not in scores and "react" not in scores
    service = scores["core.service"]
    assert (service.inbound_relationships, service.outbound_relationships, service.importance_score) == (3, 4, 7)
    assert (scores["app"].inbound_relationships, scores["app"].outbound_relationships) == (0, 3)  # incl. depends_on
    assert scores["web/linked.js"].inbound_relationships == 1          # an incoming reference counts
    assert scores["docs/readme.md"].outbound_relationships == 1        # an outgoing reference counts
    assert scores["core.unused"].importance_score == 0
    assert all(s.importance_score == s.inbound_relationships + s.outbound_relationships for s in scores.values())
    assert scores["core.db"].layer_name == "Database"


def test_top_modules_ranked_by_score_then_inbound_then_name() -> None:
    top = identify_top_modules(_scores())
    assert [s.module_name for s in top] == [
        "core.service", "core.llm", "core.db", "app", "ui.page", "core.helpers", "core.settings",
        "scripts.tool", "tests.test_x", "web/linked.js",
    ]
    assert [s.module_name for s in identify_top_modules(_scores(), limit=2)] == ["core.service", "core.llm"]
    assert identify_top_modules(_scores_from_inbound([0, 0])) == []  # zero scores are not "top"


def test_most_referenced_includes_external_packages() -> None:
    inv = _inventory()
    ranked = identify_most_referenced_modules(inv.modules, inv.relationships, limit=20)
    assert [(r.module_name, r.inbound_relationships) for r in ranked[:3]] == [
        ("core.service", 3), ("core.llm", 2), ("ui.page", 2),
    ]
    external = {r.module_name for r in ranked if r.is_external}
    assert external == {"react", "streamlit"}
    assert next(r for r in ranked if r.module_name == "react").layer_name == ""
    assert next(r for r in ranked if r.module_name == "ui.page").layer_name == "Frontend"
    assert len(identify_most_referenced_modules(inv.modules, inv.relationships)) == 10


def test_orphaned_modules_match_repository_health_definition() -> None:
    inv = _inventory()
    orphans = identify_orphaned_modules(inv.modules, inv.relationships, inv.entry_points)
    assert [o.module_path for o in orphans] == ["core/unused.py", "web/lonely.ts"]
    assert orphans == _analyze().orphaned_modules


def test_dependency_hubs_use_z_score_risk_levels() -> None:
    # mean 3.4, population stdev 6.64: 30 -> z 4.01 (HIGH), 12 -> z 1.30 (LOW), 6 -> z 0.39 (not a hub)
    hubs = identify_dependency_hubs(_scores_from_inbound([30, 12, 6, 4] + [1] * 16))
    assert [(h.module_name, h.inbound_relationships, h.z_score, h.risk_level) for h in hubs] == [
        ("m00", 30, 4.01, "HIGH"), ("m01", 12, 1.3, "LOW"),
    ]
    fixture_hubs = identify_dependency_hubs(_scores())
    assert [(h.module_name, h.risk_level) for h in fixture_hubs] == [("core.service", "MEDIUM")]


@pytest.mark.parametrize(
    ("counts", "config", "expected"),
    [
        ([2] + [0] * 9, None, []),                 # z = 3 but fewer than min_inbound (3) relationships
        ([5] * 10, None, []),                      # no spread: nobody is unusual
        ([], None, []),
        ([2] + [0] * 9, HubRiskConfig(min_inbound=1), [("m00", "HIGH")]),
        ([5, 0, 0, 0], HubRiskConfig(high_z=10, medium_z=1.5), [("m00", "MEDIUM")]),  # z = 1.73
    ],
)
def test_dependency_hub_thresholds(counts, config, expected) -> None:
    hubs = identify_dependency_hubs(_scores_from_inbound(counts), config)
    assert [(h.module_name, h.risk_level) for h in hubs] == expected


def _hub(risk: str) -> DependencyHub:
    return DependencyHub(module_name=f"hub_{risk}", layer_name="Backend", inbound_relationships=9,
                         z_score=2.0, risk_level=risk)


def test_repository_health_score_deductions() -> None:
    health = generate_repository_health(
        RID, [_hub("HIGH"), _hub("MEDIUM"), _hub("LOW")], orphaned_count=1, orphan_candidate_count=20,
        cycle_count=1, layer_violation_count=2,
    )
    points = {d.factor: d.points for d in health.deductions}
    assert points == {"Dependency hubs": 9, "Orphaned modules": 5, "Circular dependencies": 10, "Layer violations": 6}
    assert (health.score, health.grade) == (70.0, "C")


def test_repository_health_score_caps_and_bounds() -> None:
    perfect = generate_repository_health(RID, [], 0, 0, 0, 0)
    assert (perfect.score, perfect.grade) == (100.0, "A")
    assert [d.points for d in perfect.deductions] == [0, 0, 0, 0]  # every factor is listed
    worst = generate_repository_health(RID, [_hub("HIGH")] * 50, 10, 10, 50, 50)
    assert [d.points for d in worst.deductions] == [20, 20, 25, 20]
    assert (worst.score, worst.grade) == (15.0, "F")
    weighted = generate_repository_health(
        RID, [], 0, 0, 0, 40, ArchitectureIntelligenceConfig.model_validate(
            {"health_weights": {"per_layer_violation": 10, "layer_violation_cap": 200}}),
    )
    assert weighted.score == 0  # never below zero


@pytest.mark.parametrize(("score", "grade"), [(100, "A"), (90, "A"), (89.9, "B"), (80, "B"), (70, "C"),
                                              (60, "D"), (59.9, "F"), (0, "F")])
def test_grades(score: float, grade: str) -> None:
    assert grade_for(score, ArchitectureIntelligenceConfig().grade_thresholds) == grade


def test_fixture_health_and_insights() -> None:
    inv = _inventory()
    scores = _scores()
    hubs = identify_dependency_hubs(scores)
    orphans = identify_orphaned_modules(inv.modules, inv.relationships, inv.entry_points)
    health = generate_repository_health(RID, hubs, len(orphans), 10, 1, 4)
    # 1 MEDIUM hub (3) + 2/10 orphans = 20% (20, the cap) + 1 cycle (10) + 4 violations (12) = 45
    assert (health.score, health.grade) == (55.0, "F")
    top = identify_top_modules(scores, 3)
    referenced = identify_most_referenced_modules(inv.modules, inv.relationships, 2)
    insights = generate_insights(RID, health, top, referenced, hubs, orphans)
    assert [i.insight_type for i in insights] == (
        [REPOSITORY_HEALTH, DEPENDENCY_HUB] + [TOP_MODULE] * 3 + [MOST_REFERENCED] * 2 + [ORPHANED_MODULE] * 2
    )
    first = insights[0]
    assert (first.title, first.score, first.severity) == ("Architecture Health Score: 55/100 (grade F)", 55.0, "HIGH")
    assert "Dependency hubs -3" in first.description and "Layer violations -12" in first.description
    assert (insights[1].title, insights[1].severity, insights[1].score) == (
        "core.service is a MEDIUM risk dependency hub", "MEDIUM", 3.0)
    assert insights[2].title == "#1 most connected: core.service"
    assert "7 = 3 inbound + 4 outbound" in insights[2].description
    assert insights[-1].title == "Orphaned module: web/lonely.ts" and insights[-1].severity == "LOW"
    clean = generate_insights(RID, generate_repository_health(RID, [], 0, 0, 0, 0), [], [], [], [])
    assert [(i.insight_type, i.severity, i.description) for i in clean] == [(REPOSITORY_HEALTH, "INFO", "No deductions.")]


# --------------------------------------------------------------------------- persistence


def test_generate_intelligence_persists_scores_and_insights(store: SQLiteStore, stored: int) -> None:
    inventory_tables = ("architecture_modules", "module_relationships", "technology_layers", "entry_points",
                        "repository_files", "scan_history")
    before = {t: store.count(t) for t in inventory_tables}
    service = RepositoryService(store)
    result = service.generate_architecture_intelligence(stored)
    assert {t: store.count(t) for t in inventory_tables} == before  # only the two new tables are written
    assert store.count("module_scores") == len(MODULES)
    assert store.count("architecture_insights") == len(result.insights)
    assert (result.health.score, result.health.grade) == (55.0, "F")

    scores = service.get_module_scores(stored)
    assert [s.module_name for s in scores[:3]] == ["core.service", "core.llm", "core.db"]
    assert scores[0].layer_name == "Backend"  # joined from the inventory
    assert [s.module_name for s in service.get_module_scores(stored, limit=2)] == ["core.service", "core.llm"]

    insights = service.get_architecture_insights(stored)
    assert [i.title for i in insights] == [i.title for i in result.insights]  # stored in generation order
    assert all(i.created_at for i in insights)
    hubs = service.get_architecture_insights(stored, DEPENDENCY_HUB)
    assert [(h.title, h.severity) for h in hubs] == [("core.service is a MEDIUM risk dependency hub", "MEDIUM")]


def test_generate_intelligence_replaces_previous_rows(store: SQLiteStore, stored: int) -> None:
    service = RepositoryService(store)
    service.generate_architecture_intelligence(stored)
    with store.connect() as conn:
        conn.execute("INSERT INTO repositories (path, name) VALUES ('/other', 'other')")
        other = conn.execute("SELECT id FROM repositories WHERE path = '/other'").fetchone()["id"]
        conn.execute("INSERT INTO module_scores (repository_id, module_name, importance_score, inbound_relationships, "
                     "outbound_relationships) VALUES (?, 'x', 1, 1, 0)", (other,))
    counts = (store.count("module_scores"), store.count("architecture_insights"))
    service.generate_architecture_intelligence(stored)
    assert (store.count("module_scores"), store.count("architecture_insights")) == counts
    assert len(service.get_module_scores(other)) == 1  # another repository's rows are untouched


def test_save_rejects_records_of_another_repository(store: SQLiteStore, stored: int) -> None:
    intelligence = ArchitectureIntelligence(store)
    result = intelligence.analyze(stored)
    result.module_scores[0].repository_id = stored + 1
    with pytest.raises(ValueError):
        intelligence.save_intelligence(result)
    assert store.count("module_scores") == 0


def test_scan_generates_intelligence(store: SQLiteStore, tmp_path: Path) -> None:
    root = tmp_path / "scanned"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "core.py").write_text("import requests\n")
    for name in "abcd":
        (root / "pkg" / f"{name}.py").write_text("from pkg import core\n")
    service = RepositoryService(store)
    result = service.scan_repository(root)
    assert result.health_score is not None and result.health_grade
    assert result.insight_count == len(service.get_architecture_insights(result.repository_id)) > 0
    top = service.get_module_scores(result.repository_id, limit=1)[0]
    assert (top.module_name, top.inbound_relationships, top.outbound_relationships) == ("pkg.core", 4, 1)


def test_repository_deletion_cascades(store: SQLiteStore, stored: int) -> None:
    RepositoryService(store).generate_architecture_intelligence(stored)
    with store.connect() as conn:
        conn.execute("DELETE FROM repositories WHERE id = ?", (stored,))
    assert store.count("module_scores") == store.count("architecture_insights") == 0


def _columns(sql: str) -> dict[str, list[tuple]]:
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE repositories (id INTEGER PRIMARY KEY)")
    conn.executescript(sql)
    return {t: [tuple(c) for c in conn.execute(f"PRAGMA table_info({t})")]
            for t in ("architecture_insights", "module_scores")}


def test_migration_matches_schema() -> None:
    migration = (PROJECT_ROOT / "database" / "migrations" / "0004_architecture_intelligence.sql").read_text("utf-8")
    schema = (PROJECT_ROOT / "database" / "schema.sql").read_text("utf-8")
    block = schema[schema.index("-- MCP Auditor architecture intelligence"):]
    assert _columns(migration) == _columns(block)
    names = [c[1] for c in _columns(migration)["module_scores"]]
    assert names == ["id", "repository_id", "module_name", "importance_score", "inbound_relationships",
                     "outbound_relationships", "created_at"]


def test_intelligence_settings_load_from_config() -> None:
    settings = get_settings()
    assert settings.app.version == "0.5.0"
    config = settings.architecture_intelligence
    assert config.top_limit == 10
    assert (config.hubs.min_inbound, config.hubs.low_z, config.hubs.medium_z, config.hubs.high_z) == (3, 1, 2, 3)
    assert config.grade_thresholds == {"A": 90, "B": 80, "C": 70, "D": 60}


# --------------------------------------------------------------------------- Streamlit


def _intelligence_app(store: SQLiteStore, repository_id: int) -> AppTest:
    at = AppTest.from_function(_render_mcp_auditor, args=(str(store.db_path),), default_timeout=30)
    at.session_state["active_repository_id"] = repository_id
    return at.run()


def test_intelligence_tab_generates_on_demand(store: SQLiteStore, stored: int) -> None:
    at = _intelligence_app(store, stored)
    assert not at.exception
    assert "Architecture Intelligence" in [tab.label for tab in at.tabs]
    assert any("No architecture intelligence stored" in i.value for i in at.info)
    assert store.count("architecture_insights") == 0  # rendering alone writes nothing

    next(b for b in at.button if b.label == "Generate intelligence").click()
    at.run()
    assert not at.exception
    assert store.count("architecture_insights") > 0
    metrics = {metric.label: metric.value for metric in at.metric}
    assert metrics["Health Score"] == "55/100"
    assert metrics["Dependency Hubs"] == "1"
    assert metrics["High Risk Hubs"] == "0"
    assert metrics["Orphaned Modules"] == "2"
    assert any("Architecture Health Score: 55/100 (grade F)" in w.value for w in at.warning)
    subheaders = [h.value for h in at.subheader]
    for heading in ("Dependency hubs", "Top modules by importance score", "Most referenced modules", "All insights"):
        assert heading in subheaders
    assert len(at.get("plotly_chart")) == 2  # Repository Health fan-in/out chart + importance chart
    at.run()  # the label reflects stored insights from the next run on
    assert any(b.label == "Regenerate intelligence" for b in at.button)


def test_intelligence_tab_severity_filter(store: SQLiteStore, stored: int) -> None:
    RepositoryService(store).generate_architecture_intelligence(stored)
    at = _intelligence_app(store, stored)
    assert not at.exception
    severity = next(s for s in at.selectbox if s.key == "intelligence_severity_filter")
    severity.set_value("MEDIUM").run()
    assert not at.exception
    table = at.dataframe[-1].value
    assert list(table["Severity"]) == ["MEDIUM"]
