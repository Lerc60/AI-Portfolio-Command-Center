"""Report Exporter tests (Sprint 6, v0.7.0): Markdown, JSON and Mermaid exports of stored findings."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core_kit.settings import get_settings
from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.architecture_inventory import ArchitectureInventory
from projects.mcp_auditor.architecture_models import ArchitectureModule, ModuleRelationship
from projects.mcp_auditor.hotspot_analyzer import (
    build_analysis, calculate_coupling_metrics, generate_repository_risk, identify_hotspots,
)
from projects.mcp_auditor.report_exporter import (
    FORMATS, SCHEMA_VERSION, ReportExporter, hotspot_diagram, layer_diagram, render_json, render_markdown,
)
from projects.mcp_auditor.repository_service import RepositoryService
from tests.test_architecture_intelligence import MODULES, RID, _inventory, _render_mcp_auditor

TABLES = ("repositories", "repository_files", "dependencies", "architecture_modules", "module_relationships",
          "module_scores", "architecture_insights", "hotspots", "coupling_metrics", "repository_risk")


def _analysis():
    inv = _inventory()
    hotspots = identify_hotspots(RID, inv.modules, inv.relationships)
    return build_analysis(RID, calculate_coupling_metrics(RID, inv.modules, inv.relationships), hotspots,
                          generate_repository_risk(RID, hotspots))


# --------------------------------------------------------------------------- Mermaid


def test_layer_diagram() -> None:
    inv = _inventory()
    lines = layer_diagram(inv.modules, inv.relationships).splitlines()
    assert lines[0] == "flowchart LR"
    # Layers in classification order, with module counts and dependencies inside the layer.
    assert lines[1] == '    L0["Frontend<br/>4 modules · 1 internal dep"]'      # app -> ui.page
    assert lines[2] == '    L1["Backend<br/>5 modules · 2 internal deps"]'      # service <-> helpers
    assert '    L2["Database<br/>1 module"]' in lines
    edges = [line.strip() for line in lines if "-->" in line]
    assert edges == [
        "L0 -->|1| L1", "L1 -->|1| L2", "L1 -->|1| L4", "L1 -->|1| L5", "L2 -->|1| L1", "L2 -->|1| L6",
        "L3 -->|1| L4", "L4 -->|1| L0", "L6 -->|1| L3", "L7 -->|1| L0",
    ]  # 12 imports + 1 reference, minus 3 inside a layer; external depends_on never drawn


def test_layer_diagram_counts_each_module_pair_once() -> None:
    modules = [ArchitectureModule(repository_id=RID, module_name=n, module_path=f"{n}.py", language="Python",
                                  layer_name=layer) for n, layer in (("a", "Frontend"), ("b", "Backend"))]
    rels = [ModuleRelationship(repository_id=RID, source_module="a", target_module="b", relationship_type=kind)
            for kind in ("imports", "references")]
    assert "L0 -->|1| L1" in layer_diagram(modules, rels)
    assert layer_diagram([], []) == 'flowchart LR\n    empty["No modules in the inventory"]'


def test_hotspot_diagram() -> None:
    inv = _inventory()
    text = hotspot_diagram(_analysis(), inv.relationships, limit=2)
    lines = text.splitlines()
    assert lines[0] == "flowchart LR"
    assert sum(line.strip().startswith("classDef") for line in lines) == 5
    assert '    n0["core.service<br/>rank 1 · 100 CRITICAL"]:::critical' in lines
    assert '    n1["core.db<br/>rank 2 · 69.8 HIGH"]:::high' in lines
    assert '    n5["tests.test_x"]:::other' in lines          # a dependency without a hotspot score
    assert [line.strip() for line in lines if "-->" in line] == [
        "n0 --> n1", "n0 --> n2", "n0 --> n3", "n0 --> n5", "n1 --> n0", "n1 --> n4",
    ]  # only the targets' outgoing dependencies
    node_labels = [line for line in lines if line.strip().startswith("n") and "[" in line]
    assert not any("#" in line for line in node_labels)  # no stray Mermaid entity syntax in labels


def test_hotspot_diagram_placeholders_and_escaping() -> None:
    assert "No hotspot analysis stored" in hotspot_diagram(None, [])
    empty = build_analysis(RID, [], [], generate_repository_risk(RID, []))
    assert "No module has a hotspot score above 0" in hotspot_diagram(empty, [])
    analysis = _analysis()
    analysis.refactoring_targets[0].module_name = 'odd"name'
    assert 'odd#quot;name' in hotspot_diagram(analysis, [])


# --------------------------------------------------------------------------- stored data


@pytest.fixture
def stored(store: SQLiteStore, tmp_path: Path) -> int:
    (tmp_path / "repo").mkdir()
    with store.connect() as conn:
        conn.execute("INSERT INTO repositories (path, name) VALUES (?, ?)", (str(tmp_path / "repo"), "My Repo"))
        repository_id = conn.execute("SELECT id FROM repositories").fetchone()["id"]
    ArchitectureInventory(store).save_inventory(_inventory(repository_id))
    return repository_id


@pytest.fixture
def analysed(store: SQLiteStore, stored: int) -> int:
    service = RepositoryService(store)
    service.generate_architecture_intelligence(stored)
    service.run_hotspot_analysis(stored)
    return stored


def test_export_writes_every_format(store: SQLiteStore, analysed: int, tmp_path: Path) -> None:
    before = {t: store.count(t) for t in TABLES}
    result = RepositoryService(store).export_repository(analysed, output_dir=tmp_path / "out")
    assert {t: store.count(t) for t in TABLES} == before          # read-only
    assert result.directory == tmp_path / "out" / f"{analysed}-my-repo"
    assert {fmt: [p.name for p in paths] for fmt, paths in result.files.items()} == {
        "markdown": ["audit.md"], "json": ["audit.json"], "mermaid": ["layers.mmd", "hotspots.mmd"],
    }
    assert all(p.exists() for paths in result.files.values() for p in paths)


def test_json_export_content(store: SQLiteStore, analysed: int, tmp_path: Path) -> None:
    path = RepositoryService(store).export_json(analysed, tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert list(data) == ["schema_version", "generator", "generated_at", "repository", "files", "dependencies",
                          "architecture", "repository_health", "architecture_intelligence", "hotspots", "diagrams"]
    assert data["schema_version"] == SCHEMA_VERSION
    assert data["generator"].endswith(get_settings().app.version)
    assert data["repository"]["name"] == "My Repo"
    assert len(data["architecture"]["modules"]) == len(MODULES)
    assert len(data["architecture"]["relationships"]) == 15
    assert "repository_id" not in data["architecture"]["modules"][0]
    assert data["repository_health"]["import_count"] == 12
    assert data["hotspots"]["repository_risk"]["overall_risk_score"] == 39.4
    assert data["hotspots"]["refactoring_targets"][0]["module_name"] == "core.service"
    assert data["architecture_intelligence"]["insights"][0]["insight_type"] == "repository_health"
    assert data["diagrams"]["layers"].startswith("flowchart LR")


def test_json_export_before_analyses_run(store: SQLiteStore, stored: int, tmp_path: Path) -> None:
    data = json.loads(RepositoryService(store).export_json(stored, tmp_path).read_text(encoding="utf-8"))
    assert data["architecture_intelligence"] is None and data["hotspots"] is None
    assert "No hotspot analysis stored" in data["diagrams"]["hotspots"]
    assert data["files"]["total_files"] == 0 and data["dependencies"]["items"] == []


def test_markdown_export_content(store: SQLiteStore, analysed: int, tmp_path: Path) -> None:
    text = RepositoryService(store).export_markdown(analysed, tmp_path).read_text(encoding="utf-8")
    assert text.startswith("# MCP Auditor Audit: My Repo")
    for heading in ("## Summary", "## Dependencies", "## Architecture", "## Repository Health",
                    "## Architecture Intelligence", "## Hotspots"):
        assert heading in text
    assert text.count("```mermaid") == 2
    assert "Architecture Health Score: **55/100 (grade F)**" in text
    assert "Repository Risk Score: **39.4 / 100 (MEDIUM)**, top hotspot **core.service**" in text
    assert "| 1 | core.service | 100 | CRITICAL | 3 | 4 | 0.57 |" in text
    assert "1. **core.service**: 3 module(s) depend on it" in text
    assert "core.db (Database) | core.service (Backend)" in text      # a layer violation


def test_markdown_export_before_analyses_run(store: SQLiteStore, stored: int, tmp_path: Path) -> None:
    text = RepositoryService(store).export_markdown(stored, tmp_path).read_text(encoding="utf-8")
    assert "Architecture Health Score: not generated" in text
    assert "Repository Risk Score: not generated" in text
    assert "use Run hotspot analysis in the Hotspots tab" in text
    assert "- Modules: 17 in 8 layers; 15 relationships; 2 entry point(s)" in text  # counted from modules
    assert "| Backend | 5 |" in text
    assert "No declared dependencies" in text


def test_mermaid_files_match_diagrams(store: SQLiteStore, analysed: int, tmp_path: Path) -> None:
    layers, hotspots = RepositoryService(store).export_mermaid(analysed, tmp_path)
    data = ReportExporter(store).collect(analysed)
    assert layers.read_text(encoding="utf-8") == data["diagrams"]["layers"] + "\n"
    assert hotspots.read_text(encoding="utf-8") == data["diagrams"]["hotspots"] + "\n"
    assert hotspots.read_text(encoding="utf-8").count("rank ") == 10   # hotspot_graph_limit


def test_exports_are_deterministic_apart_from_timestamp(store: SQLiteStore, analysed: int) -> None:
    exporter = ReportExporter(store)
    first, second = exporter.collect(analysed), exporter.collect(analysed)
    first["generated_at"] = second["generated_at"] = "T"
    assert render_json(first) == render_json(second)
    assert render_markdown(first) == render_markdown(second)
    assert "_hotspot_analysis" not in json.loads(render_json(first))


def test_selected_formats_only(store: SQLiteStore, analysed: int, tmp_path: Path) -> None:
    result = RepositoryService(store).export_repository(analysed, ["json", "json"], tmp_path)
    assert list(result.files) == ["json"]
    assert sorted(p.name for p in result.directory.iterdir()) == ["audit.json"]


@pytest.mark.parametrize("formats", [[], ["pdf"], ["markdown", "csv"]])
def test_invalid_formats(store: SQLiteStore, stored: int, tmp_path: Path, formats) -> None:
    with pytest.raises(ValueError):
        RepositoryService(store).export_repository(stored, formats, tmp_path)


def test_unknown_repository(store: SQLiteStore, tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        RepositoryService(store).export_repository(999, FORMATS, tmp_path)


def test_same_named_repositories_get_separate_folders(store: SQLiteStore, stored: int, tmp_path: Path) -> None:
    with store.connect() as conn:
        conn.execute("INSERT INTO repositories (path, name) VALUES ('/elsewhere/repo', 'My Repo')")
        other = conn.execute("SELECT id FROM repositories WHERE path = '/elsewhere/repo'").fetchone()["id"]
    exporter = ReportExporter(store)
    assert exporter.export_directory(stored, tmp_path) != exporter.export_directory(other, tmp_path)


def test_scan_then_export(store: SQLiteStore, tmp_path: Path) -> None:
    root = tmp_path / "scanned"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "core.py").write_text("x = 1\n")
    (root / "pkg" / "service.py").write_text("from pkg import core\n")
    (root / "requirements.txt").write_text("requests>=2\n")
    service = RepositoryService(store)
    repository_id = service.scan_repository(root).repository_id
    data = json.loads(service.export_json(repository_id, tmp_path / "out").read_text(encoding="utf-8"))
    assert data["files"]["total_files"] == 4
    assert [d["package_name"] for d in data["dependencies"]["items"]] == ["requests"]
    assert data["hotspots"]["repository_risk"]["top_hotspot"] == "pkg.service"


def test_export_settings_load_from_config() -> None:
    settings = get_settings()
    assert settings.app.version == "0.7.0"
    assert (settings.exports.subdirectory, settings.exports.hotspot_graph_limit) == ("exports", 10)


# --------------------------------------------------------------------------- Streamlit


def _app(store: SQLiteStore, repository_id: int):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_render_mcp_auditor, args=(str(store.db_path),), default_timeout=30)
    at.session_state["active_repository_id"] = repository_id
    return at.run()


def test_exports_tab_exports_all_formats(store: SQLiteStore, analysed: int, tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(get_settings().paths, "outputs", str(tmp_path / "outputs"))
    at = _app(store, analysed)
    assert not at.exception
    assert "Exports" in [tab.label for tab in at.tabs]
    assert not any("Not generated yet" in w.value for w in at.warning)
    next(b for b in at.button if b.label == "Export").click()
    at.run()
    assert not at.exception
    assert any("Exported to" in s.value for s in at.success)
    folder = tmp_path / "outputs" / "exports" / f"{analysed}-my-repo"
    assert sorted(p.name for p in folder.iterdir()) == ["audit.json", "audit.md", "hotspots.mmd", "layers.mmd"]
    downloads = [d.label for d in at.get("download_button")]
    assert downloads == ["Download audit.md", "Download audit.json", "Download layers.mmd", "Download hotspots.mmd"]
    assert [c.language for c in at.code] == ["mermaid", "mermaid"]


def test_exports_tab_selected_format_and_missing_analyses(store: SQLiteStore, stored: int, tmp_path: Path,
                                                          monkeypatch) -> None:
    monkeypatch.setattr(get_settings().paths, "outputs", str(tmp_path / "outputs"))
    at = _app(store, stored)
    assert not at.exception
    assert any("Not generated yet" in w.value and "Hotspots" in w.value for w in at.warning)
    next(m for m in at.multiselect if m.key == "export_formats").set_value(["json"]).run()
    next(b for b in at.button if b.label == "Export").click()
    at.run()
    assert not at.exception
    assert [d.label for d in at.get("download_button")] == ["Download audit.json"]
    assert sorted(p.name for p in (tmp_path / "outputs" / "exports" / f"{stored}-my-repo").iterdir()) == [
        "audit.json"]
