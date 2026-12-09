"""Dependency Analyzer tests: parsers, database inserts, summary and Streamlit integration."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.dependency_analyzer import Dependency, DependencyAnalyzer, ManifestError
from projects.mcp_auditor.repository_service import RepositoryService

REQUIREMENTS = """\
# Runtime requirements
streamlit>=1.36
PyYAML==6.0.1  # inline comment
requests[socks]>=2.31 ; python_version >= "3.9"
pandas \\
    >=2.0
-r other-requirements.txt
-e git+https://github.com/example/pkg.git#egg=pkg
--index-url https://pypi.org/simple
numpy==1.26.4 --hash=sha256:abc123
mypkg @ https://example.com/mypkg-1.0.tar.gz
pytest
streamlit==1.0
not a valid requirement !!!
"""

PYPROJECT = """\
[build-system]
requires = ["setuptools>=68"]

[project]
name = "demo"
dependencies = ["fastapi>=0.110", "Pydantic_Core==2.0"]

[project.optional-dependencies]
dev = ["pytest>=8", "fastapi"]

[dependency-groups]
lint = ["ruff==0.5.0", {include-group = "dev"}]

[tool.poetry.dependencies]
python = "^3.11"
httpx = "^0.27"
rich = { version = "^13.0", optional = true }
mylib = { path = "../mylib" }

[tool.poetry.group.test.dependencies]
coverage = "*"
"""

PACKAGE_JSON = {
    "name": "web",
    "scripts": {"dev": "vite"},
    "dependencies": {"react": "^18.2.0", "@scope/ui": "1.0.0"},
    "devDependencies": {"vite": "^5.0.0", "react": "^17.0.0"},
    "peerDependencies": {"typescript": ">=5"},
    "optionalDependencies": {"fsevents": "^2.3.2"},
}


def _versions(deps: list[Dependency]) -> dict[str, str]:
    return {d.package_name: d.package_version for d in deps}


@pytest.fixture
def analyzer(store: SQLiteStore) -> DependencyAnalyzer:
    return DependencyAnalyzer(store)


@pytest.fixture
def sample_repo(tmp_path: Path) -> Path:
    """A repository with one manifest of each supported type, an excluded one and a broken one."""
    root = tmp_path / "sample_repo"
    (root / "service").mkdir(parents=True)
    (root / "web").mkdir()
    (root / "tools").mkdir()
    (root / "node_modules" / "left-pad").mkdir(parents=True)
    (root / "requirements.txt").write_text("streamlit>=1.36\nrequests==2.32.0\n", encoding="utf-8")
    (root / "service" / "pyproject.toml").write_text(
        '[project]\nname = "svc"\ndependencies = ["requests>=2.31", "fastapi"]\n', encoding="utf-8"
    )
    (root / "web" / "package.json").write_text(json.dumps(PACKAGE_JSON), encoding="utf-8")
    (root / "node_modules" / "left-pad" / "package.json").write_text('{"dependencies": {"x": "1"}}')
    (root / "tools" / "package.json").write_text("{ not json", encoding="utf-8")
    (root / "main.py").write_text("print('hi')\n", encoding="utf-8")
    return root


# --------------------------------------------------------------------------- parsers


def test_requirements_parser(analyzer: DependencyAnalyzer) -> None:
    deps = analyzer.parse_requirements(REQUIREMENTS, 1, "requirements.txt")
    assert _versions(deps) == {
        "streamlit": ">=1.36",          # first occurrence wins
        "pyyaml": "==6.0.1",            # PEP 503 normalised name
        "requests": ">=2.31",           # extras and markers dropped
        "pandas": ">=2.0",              # backslash continuation joined
        "numpy": "==1.26.4",            # trailing --hash option ignored
        "mypkg": "@ https://example.com/mypkg-1.0.tar.gz",
        "pytest": "",                   # unconstrained
    }
    assert {d.ecosystem for d in deps} == {"python"}
    assert {d.source_file for d in deps} == {"requirements.txt"}


def test_pyproject_parser(analyzer: DependencyAnalyzer) -> None:
    deps = analyzer.parse_pyproject(PYPROJECT, 1, "pyproject.toml")
    assert _versions(deps) == {
        "fastapi": ">=0.110",
        "pydantic-core": "==2.0",
        "pytest": ">=8",
        "ruff": "==0.5.0",
        "httpx": "^0.27",
        "rich": "^13.0",
        "mylib": "",
        "coverage": "*",
    }  # build-system requires and the 'python' constraint are excluded


def test_pyproject_invalid_toml(analyzer: DependencyAnalyzer) -> None:
    with pytest.raises(ManifestError):
        analyzer.parse_pyproject("[project\nname =", 1, "pyproject.toml")


def test_package_json_parser(analyzer: DependencyAnalyzer) -> None:
    deps = analyzer.parse_package_json(json.dumps(PACKAGE_JSON), 1, "web/package.json")
    assert _versions(deps) == {
        "react": "^18.2.0",  # dependencies listed before devDependencies win
        "@scope/ui": "1.0.0",
        "vite": "^5.0.0",
        "typescript": ">=5",
        "fsevents": "^2.3.2",
    }
    assert {d.ecosystem for d in deps} == {"node"}


@pytest.mark.parametrize("text", ["{ not json", "[1, 2, 3]"])
def test_package_json_invalid(analyzer: DependencyAnalyzer, text: str) -> None:
    with pytest.raises(ManifestError):
        analyzer.parse_package_json(text, 1, "package.json")


# --------------------------------------------------------------------------- database


def test_scan_inserts_dependencies(store: SQLiteStore, sample_repo: Path) -> None:
    result = RepositoryService(store).scan_repository(sample_repo)

    assert result.dependency_count == 9
    assert result.manifests_parsed == 3
    assert result.failed_manifests == ["tools/package.json"]
    rows = store.query(
        "SELECT package_name, package_version, ecosystem, source_file FROM dependencies "
        "WHERE repository_id = ? ORDER BY source_file, package_name",
        (result.repository_id,),
    )
    assert len(rows) == 9
    assert {row["source_file"] for row in rows} == {
        "requirements.txt", "service/pyproject.toml", "web/package.json",
    }  # node_modules is excluded by the scanner
    assert {"package_name": "requests", "package_version": "==2.32.0",
            "ecosystem": "python", "source_file": "requirements.txt"} in rows
    assert store.query("SELECT created_at FROM dependencies LIMIT 1")[0]["created_at"]


def test_rescan_replaces_dependencies(store: SQLiteStore, sample_repo: Path) -> None:
    service = RepositoryService(store)
    first = service.scan_repository(sample_repo)
    (sample_repo / "web" / "package.json").unlink()
    second = service.scan_repository(sample_repo)

    assert second.repository_id == first.repository_id
    assert store.count("dependencies") == 4  # 2 from requirements.txt + 2 from pyproject.toml


def test_save_dependencies_rejects_other_repository(analyzer: DependencyAnalyzer) -> None:
    dep = Dependency(repository_id=2, package_name="x", ecosystem="python", source_file="requirements.txt")
    with pytest.raises(ValueError):
        analyzer.save_dependencies(1, [dep])


def test_unknown_repository(analyzer: DependencyAnalyzer) -> None:
    with pytest.raises(ValueError):
        analyzer.scan_dependencies(999)


# --------------------------------------------------------------------------- summary


def test_dependency_summary(store: SQLiteStore, sample_repo: Path) -> None:
    result = RepositoryService(store).scan_repository(sample_repo)
    analyzer = DependencyAnalyzer(store)
    summary = analyzer.get_dependency_summary(result.repository_id)

    assert summary.total_dependencies == 9
    assert summary.unique_packages == 8  # 'requests' appears in two Python manifests
    assert summary.manifest_files == 3
    assert summary.by_ecosystem == {"node": 5, "python": 4}
    assert summary.by_source_file == {
        "requirements.txt": 2, "service/pyproject.toml": 2, "web/package.json": 5,
    }
    assert summary.chart_breakdown == {"Python": 4, "Node": 5, "Other": 0}


def test_summary_other_group_and_empty(analyzer: DependencyAnalyzer, store: SQLiteStore, tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    repository_id = RepositoryService(store).scan_repository(tmp_path / "empty").repository_id
    empty = analyzer.get_dependency_summary(repository_id)
    assert empty.total_dependencies == 0
    assert empty.chart_breakdown == {"Python": 0, "Node": 0, "Other": 0}

    analyzer.save_dependencies(repository_id, [
        Dependency(repository_id=repository_id, package_name="serde", package_version="1",
                   ecosystem="rust", source_file="Cargo.toml"),
    ])
    assert analyzer.get_dependency_summary(repository_id).chart_breakdown["Other"] == 1


# --------------------------------------------------------------------------- Streamlit


def _render_mcp_auditor(db_path: str) -> None:
    """AppTest script: render the real MCP Auditor page against a temporary database."""
    from core_kit.settings import get_settings
    from core_kit.sqlite_store import SQLiteStore
    from streamlit_pages import mcp_auditor

    mcp_auditor.render(SQLiteStore(db_path), get_settings())


def test_dependencies_tab_shows_stored_results(store: SQLiteStore, sample_repo: Path) -> None:
    repository_id = RepositoryService(store).scan_repository(sample_repo).repository_id
    at = AppTest.from_function(_render_mcp_auditor, args=(str(store.db_path),), default_timeout=30)
    at.session_state["active_repository_id"] = repository_id
    at.run()

    assert not at.exception
    assert [tab.label for tab in at.tabs] == [
        "Repository Scanner", "Dependencies", "Architecture", "Repository Health",
        "Architecture Intelligence", "Hotspots", "Exports", "MCP Servers",
    ]
    metrics = {metric.label: metric.value for metric in at.metric}
    assert metrics["Dependency Count"] == "9"
    assert metrics["Manifest Files"] == "3"
    assert len(at.get("plotly_chart")) >= 2  # language chart + ecosystem chart


def test_scan_from_page_extracts_dependencies(store: SQLiteStore, sample_repo: Path) -> None:
    at = AppTest.from_function(_render_mcp_auditor, args=(str(store.db_path),), default_timeout=30)
    at.run()
    assert not at.exception
    next(t for t in at.text_input if t.label == "Repository folder path").input(str(sample_repo))
    next(b for b in at.button if b.label == "Scan Repository").click()
    at.run()

    assert not at.exception
    assert any("9 dependencies extracted" in s.value for s in at.success)
    assert any("tools/package.json" in w.value for w in at.warning)
    assert store.count("dependencies") == 9
