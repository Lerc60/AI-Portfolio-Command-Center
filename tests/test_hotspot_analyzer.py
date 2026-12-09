"""Hotspot Analyzer tests (Sprint 5, v0.6.0).

Coupling (Ca, Ce), instability, hotspot score and risk levels, rankings, the
repository risk score, persistence, the report, the migration and the
Hotspots tab. Values are checked against the hand-built inventory of
``test_architecture_intelligence`` (17 modules, 12 imports).
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from core_kit.settings import PROJECT_ROOT, HotspotConfig, get_settings
from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.architecture_inventory import ArchitectureInventory
from projects.mcp_auditor.architecture_models import ArchitectureModule, ModuleRelationship
from projects.mcp_auditor.hotspot_analyzer import (
    HotspotAnalyzer, calculate_afferent_coupling, calculate_efferent_coupling, calculate_hotspot_score,
    calculate_instability, generate_hotspot_report, generate_repository_risk, identify_hotspots,
    most_stable_modules, most_unstable_modules, rank_refactoring_targets, review_reason, risk_level_for,
)
from projects.mcp_auditor.hotspot_models import Hotspot
from projects.mcp_auditor.repository_service import RepositoryService
from tests.test_architecture_intelligence import MODULES, RID, _inventory, _render_mcp_auditor


def _hotspots(config: HotspotConfig | None = None) -> list[Hotspot]:
    inv = _inventory()
    return identify_hotspots(RID, inv.modules, inv.relationships, config)


def _by_name(config: HotspotConfig | None = None) -> dict[str, Hotspot]:
    return {h.module_name: h for h in _hotspots(config)}


def _module(name: str) -> ArchitectureModule:
    return ArchitectureModule(repository_id=RID, module_name=name, module_path=f"{name}.py", language="Python",
                              layer_name="Backend")


def _rel(source: str, target: str, kind: str = "imports") -> ModuleRelationship:
    return ModuleRelationship(repository_id=RID, source_module=source, target_module=target, relationship_type=kind)


# --------------------------------------------------------------------------- coupling and instability


def test_afferent_coupling_counts_distinct_dependent_modules() -> None:
    inv = _inventory()
    ca = calculate_afferent_coupling(inv.modules, inv.relationships)
    assert ca["core.service"] == 3                # app, core.helpers, core.db
    assert ca["ui.page"] == 2                     # app, core.llm
    assert ca["web/linked.js"] == 1               # an incoming Markdown reference counts
    assert ca["tests.test_x"] == 1                # imported by core.service
    assert ca["app"] == 0 and ca["core.unused"] == 0
    assert "streamlit" not in ca                  # external packages are not modules
    assert len(ca) == len(MODULES)


def test_efferent_coupling_counts_distinct_dependencies() -> None:
    inv = _inventory()
    ce = calculate_efferent_coupling(inv.modules, inv.relationships)
    assert ce["core.service"] == 4                # db, llm, helpers, tests.test_x
    assert ce["app"] == 2                         # ui.page, core.service; streamlit is external
    assert ce["docs/readme.md"] == 1              # an outgoing reference counts
    assert ce["web/lonely.ts"] == 0               # depends only on the external package react
    with_external = calculate_efferent_coupling(inv.modules, inv.relationships, include_external=True)
    assert (with_external["app"], with_external["web/lonely.ts"]) == (3, 1)


def test_coupling_ignores_duplicates_self_edges_and_unknown_modules() -> None:
    modules = [_module("a"), _module("b")]
    rels = [_rel("a", "b"), _rel("a", "b", "references"), _rel("a", "a"), _rel("a", "ghost"), _rel("x", "b")]
    assert calculate_afferent_coupling(modules, rels) == {"a": 0, "b": 1}
    assert calculate_efferent_coupling(modules, rels) == {"a": 1, "b": 0}


@pytest.mark.parametrize(("ca", "ce", "expected"), [
    (0, 0, 0.0), (5, 0, 0.0), (0, 5, 1.0), (3, 1, 0.25), (1, 3, 0.75), (4, 4, 0.5),
])
def test_instability(ca: int, ce: int, expected: float) -> None:
    assert calculate_instability(ca, ce) == expected


# --------------------------------------------------------------------------- hotspot score and risk


def test_hotspot_score_formula() -> None:
    # core.service: importance 7, Ca 3, Ce 4, I = 4/7
    damped = calculate_hotspot_score(7, 4 / 7, 4, 3)
    assert damped == pytest.approx(7 * 0.40 + (4 / 7) * 30 * (3 / 4) + 4 * 0.20 + 3 * 0.10)
    literal = calculate_hotspot_score(7, 4 / 7, 4, 3, weight_instability_by_dependents=False)
    assert literal == pytest.approx(7 * 0.40 + (4 / 7) * 30 + 4 * 0.20 + 3 * 0.10)
    # Nothing depends on the module: instability adds nothing unless the damping is off.
    assert calculate_hotspot_score(3, 1.0, 2, 0) == pytest.approx(3 * 0.40 + 2 * 0.20)
    assert calculate_hotspot_score(3, 1.0, 2, 0, weight_instability_by_dependents=False) == pytest.approx(31.6)


@pytest.mark.parametrize(("score", "level"), [
    (0, "LOW"), (25, "LOW"), (25.1, "MEDIUM"), (50, "MEDIUM"), (50.5, "HIGH"), (75, "HIGH"),
    (75.1, "CRITICAL"), (100, "CRITICAL"),
])
def test_risk_levels(score: float, level: str) -> None:
    assert risk_level_for(score) == level


def test_identify_hotspots_normalises_and_scopes() -> None:
    hotspots = _hotspots()
    names = [h.module_name for h in hotspots]
    # Tests, Markdown and YAML modules are not scored; every code module outside Tests is.
    assert set(names) == {"app", "ui.page", "core", "core.service", "core.helpers", "core.unused", "core.db",
                          "core.settings", "core.llm", "scripts.tool", "run", "web/lonely.ts", "web/linked.js"}
    top = hotspots[0]
    assert (top.module_name, top.hotspot_score, top.risk_level) == ("core.service", 100.0, "CRITICAL")
    assert (top.afferent_coupling, top.efferent_coupling, top.instability) == (3, 4, round(4 / 7, 4))
    assert top.raw_score == pytest.approx(16.757, abs=1e-3)
    scores = {h.module_name: (h.hotspot_score, h.risk_level) for h in hotspots}
    assert scores["core.db"] == (69.8, "HIGH")         # 11.7 / 16.757
    assert scores["core.llm"] == (49.3, "MEDIUM")
    assert scores["app"] == (9.5, "LOW")               # unstable, but nothing depends on it
    assert scores["core.unused"] == (0.0, "LOW")
    assert all(0 <= h.hotspot_score <= 100 for h in hotspots)


def test_literal_formula_is_configurable() -> None:
    literal = _by_name(HotspotConfig(weight_instability_by_dependents=False))
    damped = _by_name()
    assert literal["app"].raw_score == pytest.approx(31.6)  # 30 points for instability alone
    assert literal["app"].hotspot_score > damped["app"].hotspot_score


def test_scope_is_configurable() -> None:
    everything = _by_name(HotspotConfig(exclude_layers=[], code_only=False))
    assert {"tests.test_x", "docs/readme.md", "config.yaml"} <= set(everything)


def test_no_coupling_scores_zero() -> None:
    hotspots = identify_hotspots(RID, [_module("a"), _module("b")], [])
    assert [(h.hotspot_score, h.risk_level) for h in hotspots] == [(0.0, "LOW"), (0.0, "LOW")]
    assert rank_refactoring_targets(hotspots) == []
    risk = generate_repository_risk(RID, hotspots)
    assert (risk.overall_risk_score, risk.risk_level, risk.top_hotspot) == (0.0, "LOW", "")
    assert identify_hotspots(RID, [], []) == []


# --------------------------------------------------------------------------- rankings and repository risk


def test_refactoring_targets_and_repository_risk() -> None:
    hotspots = _hotspots()
    targets = rank_refactoring_targets(hotspots)
    assert [t.module_name for t in targets] == [
        "core.service", "core.db", "core.helpers", "core.settings", "scripts.tool", "core.llm", "app", "ui.page",
        "web/linked.js", "web/lonely.ts",
    ]  # ties broken by Ca, then name; zero scores left out
    assert [t.module_name for t in rank_refactoring_targets(hotspots, 2)] == ["core.service", "core.db"]
    risk = generate_repository_risk(RID, hotspots)
    # mean of 100, 69.8, 51.3 x3, 49.3, 9.5, 6, 3, 2.4
    assert (risk.overall_risk_score, risk.risk_level, risk.top_hotspot) == (39.4, "MEDIUM", "core.service")


def test_stable_and_unstable_rankings() -> None:
    hotspots = _hotspots()
    assert [h.module_name for h in most_stable_modules(hotspots, 3)] == ["ui.page", "web/linked.js", "core.llm"]
    assert [h.module_name for h in most_unstable_modules(hotspots, 2)] == ["app", "core.db"]
    assert all(h.afferent_coupling > 0 for h in most_stable_modules(hotspots))
    assert all(h.efferent_coupling > 0 for h in most_unstable_modules(hotspots))


@pytest.mark.parametrize(("ca", "ce", "fragment"), [
    (3, 4, "Unstable yet depended on"), (6, 1, "Stable core"), (0, 2, "changes stay local"),
    (2, 1, "Moderately coupled"),
])
def test_review_reason(ca: int, ce: int, fragment: str) -> None:
    h = Hotspot(repository_id=RID, module_name="m", hotspot_score=50, risk_level="MEDIUM", afferent_coupling=ca,
                efferent_coupling=ce, instability=calculate_instability(ca, ce))
    assert fragment in review_reason(h)


# --------------------------------------------------------------------------- persistence


@pytest.fixture
def stored(store: SQLiteStore, tmp_path: Path) -> int:
    (tmp_path / "repo").mkdir()
    with store.connect() as conn:
        conn.execute("INSERT INTO repositories (path, name) VALUES (?, ?)", (str(tmp_path / "repo"), "repo"))
        repository_id = conn.execute("SELECT id FROM repositories").fetchone()["id"]
    ArchitectureInventory(store).save_inventory(_inventory(repository_id))
    return repository_id


def test_run_analysis_persists_all_three_tables(store: SQLiteStore, stored: int) -> None:
    inventory_tables = ("architecture_modules", "module_relationships", "module_scores", "architecture_insights")
    before = {t: store.count(t) for t in inventory_tables}
    service = RepositoryService(store)
    analysis = service.run_hotspot_analysis(stored)
    assert {t: store.count(t) for t in inventory_tables} == before  # inventory and intelligence untouched
    assert store.count("coupling_metrics") == len(MODULES)
    assert store.count("hotspots") == 13
    assert store.count("repository_risk") == 1
    row = store.query("SELECT * FROM hotspots WHERE module_name = 'core.service'")[0]
    assert (row["hotspot_score"], row["risk_level"], row["afferent_coupling"], row["efferent_coupling"]) == (
        100.0, "CRITICAL", 3, 4)
    risk_row = store.query("SELECT overall_risk_score, top_hotspot, created_at FROM repository_risk")[0]
    assert (risk_row["overall_risk_score"], risk_row["top_hotspot"]) == (39.4, "core.service")
    assert risk_row["created_at"]
    coupling = store.query("SELECT * FROM coupling_metrics WHERE module_name = 'app'")[0]
    assert (coupling["incoming_relationships"], coupling["outgoing_relationships"], coupling["importance_score"]) == (
        0, 3, 3.0)  # all relationship rows, the external depends_on included

    loaded = service.get_hotspot_analysis(stored)
    assert loaded is not None
    assert [h.module_name for h in loaded.refactoring_targets] == [h.module_name for h in analysis.refactoring_targets]
    assert loaded.repository_risk == analysis.repository_risk.model_copy(update={"created_at": loaded.repository_risk.created_at})
    assert loaded.hotspots[0].layer_name == "Backend" and loaded.hotspots[0].importance_score == 7
    assert loaded.risk_distribution == analysis.risk_distribution == {"LOW": 7, "MEDIUM": 1, "HIGH": 4, "CRITICAL": 1}
    assert [h.module_name for h in loaded.dependency_hubs] == ["core.service"]  # Sprint 4 hub rule


def test_rerun_replaces_rows_and_leaves_other_repositories(store: SQLiteStore, stored: int) -> None:
    service = RepositoryService(store)
    service.run_hotspot_analysis(stored)
    with store.connect() as conn:
        conn.execute("INSERT INTO repositories (path, name) VALUES ('/other', 'other')")
        other = conn.execute("SELECT id FROM repositories WHERE path = '/other'").fetchone()["id"]
        conn.execute("INSERT INTO repository_risk (repository_id, overall_risk_score, top_hotspot) VALUES (?, 12, 'x')",
                     (other,))
    counts = [store.count(t) for t in ("coupling_metrics", "hotspots", "repository_risk")]
    service.run_hotspot_analysis(stored)
    assert [store.count(t) for t in ("coupling_metrics", "hotspots", "repository_risk")] == counts
    assert HotspotAnalyzer(store).get_repository_risk(other).overall_risk_score == 12


def test_no_stored_analysis_returns_none(store: SQLiteStore, stored: int) -> None:
    assert RepositoryService(store).get_hotspot_analysis(stored) is None


def test_save_rejects_records_of_another_repository(store: SQLiteStore, stored: int) -> None:
    analyzer = HotspotAnalyzer(store)
    analysis = analyzer.analyze(stored)
    analysis.hotspots[0].repository_id = stored + 1
    with pytest.raises(ValueError):
        analyzer.save_analysis(analysis)
    assert store.count("hotspots") == 0


def test_failed_save_keeps_previous_rows(store: SQLiteStore, stored: int) -> None:
    analyzer = HotspotAnalyzer(store)
    analyzer.run_analysis(stored)
    store.execute("CREATE TRIGGER reject BEFORE INSERT ON repository_risk BEGIN SELECT RAISE(ABORT, 'x'); END;")
    with pytest.raises(sqlite3.IntegrityError):
        analyzer.run_analysis(stored)
    assert store.count("hotspots") == 13 and store.count("repository_risk") == 1


def test_scan_runs_hotspot_analysis(store: SQLiteStore, tmp_path: Path) -> None:
    root = tmp_path / "scanned"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "core.py").write_text("x = 1\n")
    (root / "pkg" / "service.py").write_text("from pkg import core\n")
    for name in "abc":
        (root / "pkg" / f"{name}.py").write_text("from pkg import service\n")
    service = RepositoryService(store)
    result = service.scan_repository(root)
    # pkg.service scores 100; a, b, c score 7.8 and pkg.core 6.5, so the mean of the five is 26 (MEDIUM).
    assert (result.top_hotspot, result.repository_risk_score, result.repository_risk_level) == (
        "pkg.service", 26.0, "MEDIUM")
    stored = service.get_hotspot_analysis(result.repository_id)
    assert stored.refactoring_targets[0].module_name == "pkg.service"  # depended on and depends on core


def test_deleting_repository_cascades(store: SQLiteStore, stored: int) -> None:
    RepositoryService(store).run_hotspot_analysis(stored)
    with store.connect() as conn:
        conn.execute("DELETE FROM repositories WHERE id = ?", (stored,))
    assert store.count("hotspots") == store.count("coupling_metrics") == store.count("repository_risk") == 0


# --------------------------------------------------------------------------- report


def test_report_sections_and_content(store: SQLiteStore, stored: int, tmp_path: Path) -> None:
    path = RepositoryService(store).write_hotspot_report(stored, tmp_path / "reports")
    assert path == tmp_path / "reports" / "hotspot_report.md"
    text = path.read_text(encoding="utf-8")
    for heading in ("# Hotspot Report: repo", "## Repository Summary", "## Top 10 Refactoring Targets",
                    "## Risk Analysis", "## Dependency Hubs", "## Recommended Review Order"):
        assert heading in text
    assert "Repository Risk Score: **39.4 / 100 (MEDIUM)**" in text
    assert "| 1 | core.service | Backend | 100 | CRITICAL | 3 | 4 | 0.57 | 7 |" in text
    assert "1. **core.service** (hotspot 100, CRITICAL)" in text
    assert store.count("repository_risk") == 1  # no stored analysis yet, so the report ran it


def test_report_is_deterministic_apart_from_timestamp(store: SQLiteStore, stored: int) -> None:
    analysis = RepositoryService(store).run_hotspot_analysis(stored)
    first = generate_hotspot_report("repo", "/repo", analysis, generated="T")
    assert first == generate_hotspot_report("repo", "/repo", analysis, generated="T")


def test_report_for_repository_without_coupling(store: SQLiteStore, tmp_path: Path) -> None:
    analysis = HotspotAnalyzer(store).analyze(0)  # no modules at all
    text = generate_hotspot_report("empty", "/empty", analysis, generated="T")
    assert "nothing to rank" in text and "Nothing to review." in text


def test_report_unknown_repository(store: SQLiteStore, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        HotspotAnalyzer(store).write_report(999, tmp_path)


# --------------------------------------------------------------------------- migration and settings


def _columns(sql: str) -> dict[str, list[tuple]]:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE repositories (id INTEGER PRIMARY KEY)")
    conn.executescript(sql)
    return {t: [tuple(c) for c in conn.execute(f"PRAGMA table_info({t})")]
            for t in ("hotspots", "coupling_metrics", "repository_risk")}


def test_migration_matches_schema_and_brief() -> None:
    migration = (PROJECT_ROOT / "database" / "migrations" / "0005_hotspot_analysis.sql").read_text("utf-8")
    schema = (PROJECT_ROOT / "database" / "schema.sql").read_text("utf-8")
    columns = _columns(migration)
    assert columns == _columns(schema[schema.index("-- MCP Auditor hotspot analysis"):])
    names = {table: [c[1] for c in cols] for table, cols in columns.items()}
    assert names == {
        "hotspots": ["id", "repository_id", "module_name", "hotspot_score", "risk_level", "afferent_coupling",
                     "efferent_coupling", "instability", "created_at"],
        "coupling_metrics": ["id", "repository_id", "module_name", "incoming_relationships",
                             "outgoing_relationships", "importance_score", "created_at"],
        "repository_risk": ["id", "repository_id", "overall_risk_score", "top_hotspot", "created_at"],
    }


def test_migration_applies_to_a_v050_database(tmp_path: Path) -> None:
    """A database created before v0.6.0 gains the tables through scripts/update.py, once."""
    from scripts.update import apply_migrations

    db = SQLiteStore(tmp_path / "old.db")
    schema = (PROJECT_ROOT / "database" / "schema.sql").read_text("utf-8")
    with db.connect() as conn:
        conn.executescript(schema[:schema.index("-- MCP Auditor hotspot analysis")])
        conn.executemany("INSERT INTO schema_migrations (version) VALUES (?)",
                         [("0002_dependencies",), ("0003_architecture_inventory",),
                          ("0004_architecture_intelligence",)])
    assert apply_migrations(db) == ["0005_hotspot_analysis"]
    assert apply_migrations(db) == []
    assert db.count("hotspots") == 0


def test_hotspot_settings_load_from_config() -> None:
    config = get_settings().hotspots
    assert config.top_limit == 10 and config.weight_instability_by_dependents is True
    assert (config.weights.importance, config.weights.instability, config.weights.efferent,
            config.weights.afferent) == (0.40, 30, 0.20, 0.10)
    assert config.risk_thresholds == {"LOW": 25, "MEDIUM": 50, "HIGH": 75}
    assert config.exclude_layers == ["Tests"] and config.include_external_efferent is False


# --------------------------------------------------------------------------- Streamlit


def _app(store: SQLiteStore, repository_id: int):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_render_mcp_auditor, args=(str(store.db_path),), default_timeout=30)
    at.session_state["active_repository_id"] = repository_id
    return at.run()


def test_hotspots_tab_runs_analysis_on_demand(store: SQLiteStore, stored: int) -> None:
    at = _app(store, stored)
    assert not at.exception
    assert "Hotspots" in [tab.label for tab in at.tabs]
    assert any("No hotspot analysis stored" in i.value for i in at.info)
    assert store.count("hotspots") == 0  # rendering alone writes nothing

    next(b for b in at.button if b.label == "Run hotspot analysis").click()
    at.run()
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Repository Risk Score"] == "39.4/100"
    assert metrics["Risk Level"] == "MEDIUM"
    assert metrics["Top Hotspot"] == "core.service"
    assert metrics["Modules Analysed"] == "13"
    assert any("Start here:" in i.value and "1. core.service" in i.value for i in at.info)
    subheaders = [h.value for h in at.subheader]
    for heading in ("Top refactoring targets", "Top dependency hubs", "Highest risk modules",
                    "Most stable modules", "Most unstable modules", "Report"):
        assert heading in subheaders
    # Repository Health (1) + Hotspots: score, risk distribution, coupling, instability (4).
    assert len(at.get("plotly_chart")) == 5
    at.run()
    assert any(b.label == "Re-run hotspot analysis" for b in at.button)


def test_hotspots_tab_writes_report(store: SQLiteStore, stored: int, tmp_path: Path, monkeypatch) -> None:
    RepositoryService(store).run_hotspot_analysis(stored)
    monkeypatch.setattr(get_settings().paths, "outputs", str(tmp_path / "outputs"))
    at = _app(store, stored)
    assert not at.exception
    next(b for b in at.button if b.label == "Generate hotspot report").click()
    at.run()
    assert not at.exception
    assert any("hotspot_report.md" in s.value for s in at.success)
    assert (tmp_path / "outputs" / "reports" / "hotspot_report.md").exists()
