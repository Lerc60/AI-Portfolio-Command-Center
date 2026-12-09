"""Architecture Inventory Engine tests: layers, entry points, relationships, storage, summary, report and page."""
from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.architecture_inventory import (
    ArchitectureInventory, classify_layer, detect_entry_type, js_imports, js_package_name,
    python_module_name,
)
from projects.mcp_auditor.architecture_models import ArchitectureInventoryResult, ArchitectureModule
from projects.mcp_auditor.repository_service import RepositoryService

FILES: dict[str, str] = {
    "app.py": "import os\nimport streamlit as st\nimport requests\nfrom core import service\n",
    "core/__init__.py": "",
    "core/service.py": "from .db import connect\nfrom . import llm_client\nimport yaml\n\ndef run():\n    pass\n",
    "core/db.py": "import sqlite3\n\ndef connect():\n    return sqlite3.connect(':memory:')\n",
    "core/llm_client.py": "import requests\n",
    "core/settings.py": "DEBUG = False\n",
    "core/broken.py": "def (:\n",
    "database/schema.sql": "CREATE TABLE t (id INTEGER);\n",
    "scripts/deploy.py": "from core.service import run\n",
    "docs/guide.md": "See [the service](../core/service.py), [site](https://example.com) and [top](#top).\n",
    "README.md": "Start with the [guide](docs/guide.md:3).\n",
    "config.yaml": "app: demo\n",
    "web/package.json": '{"dependencies": {"react": "^18.2.0"}}',
    "web/index.html": '<html><script type="module" src="./src/main.tsx"></script></html>\n',
    "web/src/main.tsx": (
        "import React from 'react'\nimport App from './App'\nimport './styles.css'\n"
        "import fs from 'fs'\nimport x from '@scope/pkg/sub'\n"
    ),
    "web/src/App.tsx": "import { helper } from './lib/helper'\nexport default function App() { return null }\n",
    "web/src/lib/helper.ts": "export const helper = 1\n",
    "web/src/styles.css": '@import "./base.css";\n',
    "web/src/base.css": "body { margin: 0; }\n",
    "tests/test_service.py": "from core.service import run\n",
    "tests/app.py": "print('fixture app, not an entry point')\n",
    "notes.txt": "not a supported language\n",
    "node_modules/left-pad/index.js": "module.exports = 1\n",
}

EXPECTED_LAYERS = {
    "Frontend": 7, "Backend": 3, "Configuration": 3, "Database": 2, "Documentation": 2,
    "Tests": 2, "AI": 1, "Infrastructure": 1,
}
EXPECTED_IMPORTS = {
    ("app", "core.service"),
    ("core.service", "core.db"),
    ("core.service", "core.llm_client"),
    ("scripts.deploy", "core.service"),
    ("tests.test_service", "core.service"),
    ("web/src/main.tsx", "web/src/App.tsx"),
    ("web/src/main.tsx", "web/src/styles.css"),
    ("web/src/App.tsx", "web/src/lib/helper.ts"),
}
EXPECTED_DEPENDS_ON = {
    ("app", "streamlit"), ("app", "requests"), ("core.service", "yaml"),
    ("core.llm_client", "requests"), ("web/src/main.tsx", "react"), ("web/src/main.tsx", "@scope/pkg"),
}
EXPECTED_REFERENCES = {
    ("web/src/styles.css", "web/src/base.css"),
    ("web/index.html", "web/src/main.tsx"),
    ("docs/guide.md", "core.service"),
    ("README.md", "docs/guide.md"),
}


@pytest.fixture
def arch_repo(tmp_path: Path) -> Path:
    root = tmp_path / "arch_repo"
    for relative, text in FILES.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def scanned(store: SQLiteStore, arch_repo: Path) -> int:
    return RepositoryService(store).scan_repository(arch_repo).repository_id


def _pairs(store: SQLiteStore, repository_id: int, kind: str) -> set[tuple[str, str]]:
    return {
        (r.source_module, r.target_module)
        for r in RepositoryService(store).get_module_relationships(repository_id, kind)
    }


# --------------------------------------------------------------------------- layer classification


@pytest.mark.parametrize(
    ("path", "language", "packages", "layer"),
    [
        ("tests/test_x.py", "Python", (), "Tests"),
        ("src/widget.test.tsx", "React", (), "Tests"),
        ("pkg/conftest.py", "Python", (), "Tests"),
        ("docs/setup.yaml", "YAML", (), "Documentation"),
        ("README.md", "Markdown", (), "Documentation"),
        ("database/seed.py", "Python", (), "Database"),
        ("core_kit/sqlite_store.py", "Python", (), "Database"),
        ("queries/report.sql", "SQL", (), "Database"),
        (".github/workflows/ci.yml", "YAML", (), "Infrastructure"),
        ("scripts/backup.py", "Python", (), "Infrastructure"),
        ("docker-compose.yml", "YAML", (), "Infrastructure"),
        ("app.py", "Python", ("streamlit", "pandas"), "Frontend"),
        ("streamlit_pages/home.py", "Python", (), "Frontend"),
        ("src/components/Button.js", "JavaScript", (), "Frontend"),
        ("site/index.html", "HTML", (), "Frontend"),
        ("web/package.json", "JSON", (), "Configuration"),
        ("core_kit/llm_client.py", "Python", (), "AI"),
        ("agents/planner.py", "Python", (), "AI"),
        ("src/ollamaClient.ts", "TypeScript", (), "AI"),
        ("prompts/system.yaml", "YAML", (), "AI"),
        ("config.yaml", "YAML", (), "Configuration"),
        ("core_kit/settings.py", "Python", (), "Configuration"),
        ("vite.config.ts", "TypeScript", (), "Configuration"),
        ("api/routes.py", "Python", ("fastapi",), "Backend"),
        ("server/index.js", "JavaScript", (), "Backend"),
        ("bin/tool.rs", "Other", (), "Unknown"),
    ],
)
def test_layer_classification(path: str, language: str, packages: tuple[str, ...], layer: str) -> None:
    assert classify_layer(path, language, packages) == layer


def test_layers_after_scan(store: SQLiteStore, scanned: int) -> None:
    service = RepositoryService(store)
    assert {l.layer_name: l.module_count for l in service.get_layer_breakdown(scanned)} == EXPECTED_LAYERS
    layers = {m.module_path: m.layer_name for m in service.get_architecture_modules(scanned)}
    assert layers["app.py"] == "Frontend"          # imports streamlit
    assert layers["core/db.py"] == "Database"
    assert layers["core/llm_client.py"] == "AI"
    assert layers["web/package.json"] == "Configuration"
    assert "notes.txt" not in layers                     # unsupported language
    assert not any(p.startswith("node_modules") for p in layers)  # scanner exclusion


# --------------------------------------------------------------------------- entry points


@pytest.mark.parametrize(
    ("path", "entry_type"),
    [
        ("app.py", "python"), ("pkg/__main__.py", "python"), ("manage.py", "python"),
        ("server.py", "python"), ("run.py", "python"), ("main.py", "python"),
        ("src/index.js", "javascript"), ("server.js", "javascript"), ("app.js", "javascript"),
        ("main.js", "javascript"), ("src/index.ts", "typescript"), ("main.ts", "typescript"),
        ("src/App.tsx", "react"), ("src/App.jsx", "react"), ("src/main.tsx", "react"),
        ("src/main.jsx", "react"), ("src/utils.py", None), ("index.html", None),
    ],
)
def test_entry_point_detection(path: str, entry_type: str | None) -> None:
    assert detect_entry_type(path) == entry_type


def test_entry_points_after_scan(store: SQLiteStore, scanned: int) -> None:
    entry_points = RepositoryService(store).get_entry_points(scanned)
    assert [(e.file_path, e.entry_type) for e in entry_points] == [
        ("app.py", "python"), ("web/src/App.tsx", "react"), ("web/src/main.tsx", "react"),
    ]  # tests/app.py is in the Tests layer and is not an entry point


# --------------------------------------------------------------------------- relationships


def test_relationship_helpers() -> None:
    assert python_module_name("pkg/sub/__init__.py") == "pkg.sub"
    assert python_module_name("pkg/mod.py") == "pkg.mod"
    assert js_imports(
        "import a from './a'\nimport {\n  b,\n} from \"../b\"\nexport * from './c'\n"
        "const d = require('d')\nconst e = await import('./e')\nexport const f = 'not-an-import'\n"
    ) == ["./a", "../b", "./c", "d", "./e"]
    assert js_package_name("@scope/pkg/sub") == "@scope/pkg"
    assert js_package_name("lodash/fp") == "lodash"
    assert js_package_name("node:fs") is None
    assert js_package_name("path") is None
    assert js_package_name("@/components/x") is None


def test_relationships_after_scan(store: SQLiteStore, scanned: int) -> None:
    assert _pairs(store, scanned, "imports") == EXPECTED_IMPORTS
    assert _pairs(store, scanned, "depends_on") == EXPECTED_DEPENDS_ON
    assert _pairs(store, scanned, "references") == EXPECTED_REFERENCES


def test_src_layout_and_relative_parent_imports(store: SQLiteStore, tmp_path: Path) -> None:
    root = tmp_path / "srclayout"
    (root / "src" / "pkg" / "sub").mkdir(parents=True)
    (root / "src" / "pkg" / "__init__.py").write_text("")
    (root / "src" / "pkg" / "base.py").write_text("")
    (root / "src" / "pkg" / "sub" / "__init__.py").write_text("from ..base import thing\n")
    (root / "src" / "pkg" / "sub" / "leaf.py").write_text("import pkg.base\nfrom .. import base\n")
    repository_id = RepositoryService(store).scan_repository(root).repository_id
    assert _pairs(store, repository_id, "imports") == {
        ("src.pkg.sub", "src.pkg.base"), ("src.pkg.sub.leaf", "src.pkg.base"),
    }


# --------------------------------------------------------------------------- database


def test_scan_stores_inventory(store: SQLiteStore, arch_repo: Path) -> None:
    result = RepositoryService(store).scan_repository(arch_repo)

    assert result.module_count == 21
    assert result.entry_point_count == 3
    assert result.relationship_count == len(EXPECTED_IMPORTS | EXPECTED_DEPENDS_ON | EXPECTED_REFERENCES)
    assert store.count("architecture_modules") == 21
    assert store.count("technology_layers") == len(EXPECTED_LAYERS)
    assert store.count("entry_points") == 3
    assert store.count("module_relationships") == result.relationship_count
    row = store.query(
        "SELECT module_name, language, layer_name, created_at FROM architecture_modules WHERE module_path = ?",
        ("core/service.py",),
    )[0]
    assert (row["module_name"], row["language"], row["layer_name"]) == ("core.service", "Python", "Backend")
    assert row["created_at"]


def test_rescan_replaces_inventory_and_reports_unreadable(store: SQLiteStore, arch_repo: Path) -> None:
    service = RepositoryService(store)
    first = service.build_architecture_inventory(service.scan_repository(arch_repo).repository_id)
    assert first.unreadable_files == ["core/broken.py"]  # syntax error: kept as a module, no relationships

    (arch_repo / "web" / "src" / "App.tsx").unlink()
    second = service.scan_repository(arch_repo)
    assert second.repository_id == first.repository_id
    assert store.count("architecture_modules") == 20
    assert store.count("entry_points") == 2
    assert ("web/src/App.tsx", "web/src/lib/helper.ts") not in _pairs(store, second.repository_id, "imports")


def test_save_inventory_rejects_other_repository(store: SQLiteStore) -> None:
    result = ArchitectureInventoryResult(
        repository_id=1,
        modules=[ArchitectureModule(repository_id=2, module_name="m", module_path="m.py",
                                    language="Python", layer_name="Backend")],
    )
    with pytest.raises(ValueError):
        ArchitectureInventory(store).save_inventory(result)


def test_unknown_repository(store: SQLiteStore) -> None:
    with pytest.raises(ValueError):
        RepositoryService(store).build_architecture_inventory(999)


# --------------------------------------------------------------------------- summary and report


def test_architecture_summary(store: SQLiteStore, scanned: int) -> None:
    summary = RepositoryService(store).get_architecture_summary(scanned)
    assert summary.module_count == 21
    assert summary.layer_count == 8
    assert summary.entry_point_count == 3
    assert summary.relationship_count == 18
    assert summary.by_relationship_type == {"imports": 8, "depends_on": 6, "references": 4}
    assert summary.by_layer == dict(sorted(EXPECTED_LAYERS.items(), key=lambda kv: (-kv[1], kv[0])))
    assert summary.most_imported[0] == ("core.service", 3)
    assert summary.external_packages == 5  # requests counted once


def test_empty_repository_summary(store: SQLiteStore, tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    repository_id = RepositoryService(store).scan_repository(tmp_path / "empty").repository_id
    summary = RepositoryService(store).get_architecture_summary(repository_id)
    assert (summary.module_count, summary.layer_count, summary.relationship_count) == (0, 0, 0)
    assert summary.by_relationship_type == {"imports": 0, "depends_on": 0, "references": 0}


def test_report_generation(store: SQLiteStore, scanned: int, tmp_path: Path) -> None:
    service = RepositoryService(store)
    path = service.write_architecture_report(scanned, tmp_path / "reports")
    assert path == tmp_path / "reports" / "architecture_inventory.md"
    text = path.read_text(encoding="utf-8")

    assert text.startswith("# Architecture Inventory: arch_repo")
    for heading in ("Repository Name", "Detected Layers", "Entry Points", "Module Inventory",
                    "Relationship Counts", "Architecture Summary"):
        assert f"## {heading}" in text
    assert "| Frontend | 7 |" in text
    assert "| web/src/main.tsx | react |" in text
    assert "| core.service | core/service.py | Python | Backend |" in text
    assert "| imports | 8 |" in text
    assert "arch_repo contains 21 modules in 8 layers. The largest layer is Frontend with 7 modules (33%)." in text
    assert "The most imported modules are core.service (3)" in text

    # Deterministic: a second run differs only in the generation timestamp line.
    strip = lambda s: [line for line in s.splitlines() if not line.startswith("_Generated")]
    assert strip(service.write_architecture_report(scanned, tmp_path / "reports").read_text("utf-8")) == strip(text)


# --------------------------------------------------------------------------- Streamlit


def _render_mcp_auditor(db_path: str, outputs_dir: str) -> None:
    """AppTest script: render the real MCP Auditor page with a temporary database and outputs folder."""
    from core_kit.settings import get_settings
    from core_kit.sqlite_store import SQLiteStore
    from streamlit_pages import mcp_auditor

    settings = get_settings().model_copy(deep=True)
    settings.paths.outputs = outputs_dir
    mcp_auditor.render(SQLiteStore(db_path), settings)


def test_architecture_tab_renders_and_writes_report(store: SQLiteStore, scanned: int, tmp_path: Path) -> None:
    outputs = tmp_path / "outputs"
    at = AppTest.from_function(_render_mcp_auditor, args=(str(store.db_path), str(outputs)), default_timeout=30)
    at.session_state["active_repository_id"] = scanned
    at.run()

    assert not at.exception
    assert [tab.label for tab in at.tabs] == [
        "Repository Scanner", "Dependencies", "Architecture", "Repository Health",
        "Architecture Intelligence", "Hotspots", "Exports", "MCP Servers",
    ]
    metrics = {metric.label: metric.value for metric in at.metric}
    assert metrics["Module Count"] == "21"
    assert metrics["Layers"] == "8"
    assert metrics["Entry Point Count"] == "3"
    assert metrics["Relationship Count"] == "18"
    assert len(at.get("plotly_chart")) >= 3  # language, ecosystem and layer distribution charts
    assert [s.label for s in at.selectbox if s.key and s.key.startswith("architecture_")] == [
        "Layer", "Relationship type",
    ]

    next(b for b in at.button if b.label == "Generate architecture report").click()
    at.run()
    assert not at.exception
    assert (outputs / "reports" / "architecture_inventory.md").is_file()
    assert any("architecture_inventory.md" in s.value for s in at.success)


def test_architecture_tab_without_inventory(store: SQLiteStore, tmp_path: Path) -> None:
    at = AppTest.from_function(_render_mcp_auditor, args=(str(store.db_path), str(tmp_path)), default_timeout=30)
    at.run()
    assert not at.exception
    assert any("see its architecture" in i.value for i in at.info)
