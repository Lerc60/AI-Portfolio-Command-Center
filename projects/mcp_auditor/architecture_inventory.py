"""Architecture Inventory Engine: modules, layers, entry points and module relationships.

Works from the Repository Scanner's file index (``repository_files``), so the
scanner's exclusions apply. Everything here is deterministic: files are read
as text and Python is parsed with :mod:`ast`; nothing is executed, and no
model is called.

* **Modules**: every indexed file in a supported language. Python modules are
  named by dotted path (``pkg/sub/mod.py`` -> ``pkg.sub.mod``); other files by
  their repository-relative path.
* **Layers**: ordered path, file-name, language and import rules
  (:func:`classify_layer`); the first rule that matches wins.
* **Entry points**: well-known file names (:data:`ENTRY_POINT_FILES`), outside
  the Tests layer.
* **Relationships**: ``imports`` (resolved internal Python / JS / TS imports),
  ``depends_on`` (imports of external third-party packages) and ``references``
  (HTML, CSS and Markdown links to other indexed files).

Each build replaces the repository's previous inventory in one transaction.
"""
from __future__ import annotations

import ast
import posixpath
import re
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator
from urllib.parse import unquote

from core_kit.exporters import REPORT_TEMPLATE, render_template
from core_kit.logger import get_logger
from core_kit.settings import get_settings
from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.architecture_models import (
    AI, BACKEND, CONFIGURATION, DATABASE, DEPENDS_ON, DOCUMENTATION, FRONTEND, IMPORTS,
    INFRASTRUCTURE, LAYERS, REFERENCES, RELATIONSHIP_TYPES, SUPPORTED_LANGUAGES, TESTS, UNKNOWN,
    ArchitectureInventoryResult, ArchitectureModule, ArchitectureSummary, EntryPoint,
    ModuleRelationship, TechnologyLayer,
)
from projects.mcp_auditor.dependency_analyzer import DependencyAnalyzer, ManifestError

log = get_logger(__name__)

REPORT_FILE_NAME = "architecture_inventory.md"
MOST_IMPORTED_LIMIT = 5

# --------------------------------------------------------------------------- entry points
ENTRY_POINT_FILES: dict[str, str] = {  # lowercase file name -> entry type
    "app.py": "python", "main.py": "python", "__main__.py": "python", "run.py": "python",
    "manage.py": "python", "server.py": "python",
    "index.js": "javascript", "main.js": "javascript", "server.js": "javascript", "app.js": "javascript",
    "index.ts": "typescript", "main.ts": "typescript",
    "app.tsx": "react", "app.jsx": "react", "main.tsx": "react", "main.jsx": "react",
}

# --------------------------------------------------------------------------- layer rules
TEST_DIRS = frozenset({"tests", "test", "__tests__", "spec", "specs", "e2e"})
TEST_FILE = re.compile(r"^(test_.+\.py|.+_test\.py|conftest\.py|.+\.(test|spec)\.[jt]sx?)$")
DOC_DIRS = frozenset({"docs", "doc", "documentation"})
DATABASE_DIRS = frozenset({"database", "db", "migrations", "schema", "schemas", "sql"})
DATABASE_TOKENS = frozenset({"sqlite", "db", "database", "migration", "migrations", "schema", "orm"})
INFRA_DIRS = frozenset({
    "scripts", "infra", "infrastructure", "deploy", "deployment", "docker", ".github", "ci",
    "terraform", "k8s", "kubernetes", "helm", ".devcontainer",
})
INFRA_FILES = frozenset({"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"})
FRONTEND_LANGUAGES = frozenset({"React", "HTML", "CSS"})
FRONTEND_DIRS = frozenset({
    "frontend", "ui", "pages", "components", "views", "templates", "static", "public", "web",
    "client", "streamlit_pages", "styles", "assets", "layouts", "hooks",
})
FRONTEND_PACKAGES = frozenset({"streamlit", "gradio", "dash", "nicegui", "flet", "panel"})
AI_DIRS = frozenset({"ai", "ml", "llm", "llms", "agents", "agent", "prompts", "rag", "embeddings"})
AI_TOKENS = frozenset({
    "llm", "ollama", "lmstudio", "agent", "agents", "prompt", "prompts", "embedding", "embeddings",
    "rag", "openai", "anthropic", "comfy", "langchain", "inference",
})
CONFIG_LANGUAGES = frozenset({"JSON", "YAML"})
CONFIG_DIRS = frozenset({"config", "configs", "settings", ".vscode"})
CONFIG_TOKENS = frozenset({"config", "configs", "settings", "conf"})
BACKEND_LANGUAGES = frozenset({"Python", "JavaScript", "TypeScript"})

# --------------------------------------------------------------------------- relationship parsing
CODE_LANGUAGES = frozenset({"Python", "JavaScript", "TypeScript", "React"})
LINK_LANGUAGES = frozenset({"HTML", "CSS", "Markdown"})
PYTHON_STDLIB = frozenset(sys.stdlib_module_names) | {"__future__"}
NODE_BUILTINS = frozenset({
    "assert", "buffer", "child_process", "cluster", "crypto", "dgram", "dns", "events", "fs", "http",
    "http2", "https", "module", "net", "os", "path", "perf_hooks", "process", "querystring",
    "readline", "stream", "string_decoder", "timers", "tls", "tty", "url", "util", "v8", "vm",
    "worker_threads", "zlib",
})
JS_EXTENSIONS: tuple[str, ...] = ("", ".ts", ".tsx", ".js", ".jsx", ".json", ".css")

_JS_IMPORT = re.compile(
    r"""(?:\bimport|\bexport)\s+(?:[^'";]*?\sfrom\s+)?['"]([^'"\n]+)['"]"""  # import/export ... from 'x'; import 'x'
    r"""|\brequire\(\s*['"]([^'"\n]+)['"]\s*\)"""                            # require('x')
    r"""|\bimport\(\s*['"]([^'"\n]+)['"]\s*\)"""                             # import('x')
)
_HTML_LINK = re.compile(r"""\b(?:src|href)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_CSS_LINK = re.compile(r"""@import\s+(?:url\()?\s*["']?([^"')\s;]+)|url\(\s*["']?([^"')\s]+)""", re.IGNORECASE)
_MD_LINK = re.compile(r"""\[[^\]\n]*\]\(\s*<?([^)\s>]+)""")
_URL_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_LINE_SUFFIX = re.compile(r":\d+(?:-\d+)?$")
_CAMEL = re.compile(r"([a-z0-9])([A-Z])")


# =========================================================================== pure rules


def name_tokens(file_name: str) -> set[str]:
    """Lowercase words of a file name without its extension (snake, kebab, dotted and camel case)."""
    stem = file_name.rsplit(".", 1)[0] if "." in file_name.lstrip(".") else file_name
    return {t for t in re.split(r"[^a-z0-9]+", _CAMEL.sub(r"\1_\2", stem).lower()) if t}


def classify_layer(file_path: str, language: str, imported_packages: Iterable[str] = ()) -> str:
    """Assign one layer to a file by ordered deterministic rules; the first match wins.

    Order: Tests, Documentation, Database, Infrastructure, Frontend, AI,
    Configuration, Backend, otherwise Unknown. ``imported_packages`` are the
    external top-level packages a code file imports (a Python file importing a
    UI framework such as Streamlit is Frontend).
    """
    parts = file_path.lower().split("/")
    dirs, file_name = set(parts[:-1]), parts[-1]
    tokens = name_tokens(file_path.rsplit("/", 1)[-1])

    if dirs & TEST_DIRS or TEST_FILE.match(file_name):
        return TESTS
    if language == "Markdown" or dirs & DOC_DIRS:
        return DOCUMENTATION
    if language == "SQL" or dirs & DATABASE_DIRS or tokens & DATABASE_TOKENS:
        return DATABASE
    if dirs & INFRA_DIRS or file_name in INFRA_FILES:
        return INFRASTRUCTURE
    if (
        language in FRONTEND_LANGUAGES
        or (dirs & FRONTEND_DIRS and language not in CONFIG_LANGUAGES)  # web/package.json is configuration
        or FRONTEND_PACKAGES & set(imported_packages)
    ):
        return FRONTEND
    if dirs & AI_DIRS or tokens & AI_TOKENS:
        return AI
    if language in CONFIG_LANGUAGES or dirs & CONFIG_DIRS or tokens & CONFIG_TOKENS:
        return CONFIGURATION
    if language in BACKEND_LANGUAGES:
        return BACKEND
    return UNKNOWN


def detect_entry_type(file_path: str) -> str | None:
    """Entry type ('python', 'javascript', 'typescript', 'react') for a well-known entry file name."""
    return ENTRY_POINT_FILES.get(file_path.rsplit("/", 1)[-1].lower())


def python_module_name(file_path: str) -> str:
    """Dotted module name for a repository-relative ``.py`` path (``a/b/__init__.py`` -> ``a.b``)."""
    parts = file_path[: -len(".py")].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) or file_path


def python_imports(text: str) -> list[tuple[str, int, list[str]]]:
    """``(module, level, imported names)`` for every import statement; raises SyntaxError."""
    found: list[tuple[str, int, list[str]]] = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            found.extend((alias.name, 0, []) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            found.append((node.module or "", node.level, [alias.name for alias in node.names]))
    return found


def js_imports(text: str) -> list[str]:
    """Module specifiers of ES ``import`` / ``export ... from``, ``require()`` and dynamic ``import()``."""
    return [next(group for group in match.groups() if group) for match in _JS_IMPORT.finditer(text)]


def link_targets(text: str, language: str) -> list[str]:
    """Raw link targets in HTML (``src``/``href``), CSS (``@import``/``url()``) or Markdown (``[](...)``)."""
    if language == "HTML":
        return _HTML_LINK.findall(text)
    if language == "CSS":
        return [a or b for a, b in _CSS_LINK.findall(text)]
    if language == "Markdown":
        return _MD_LINK.findall(text)
    return []


def js_package_name(specifier: str) -> str | None:
    """External npm package of a bare specifier, or None for relative paths, aliases, URLs and built-ins."""
    if specifier.startswith((".", "/", "~", "#", "@/")) or _URL_SCHEME.match(specifier):
        return None  # relative, absolute, path alias, or node:/http: URL
    parts = specifier.split("/")
    name = "/".join(parts[:2]) if specifier.startswith("@") else parts[0]
    return None if name in NODE_BUILTINS else name


# =========================================================================== engine


class _ModuleIndex:
    """Lookup tables from paths and dotted names to module names for one repository."""

    def __init__(self, modules: list[ArchitectureModule]) -> None:
        self.by_path = {m.module_path: m.module_name for m in modules}
        self.python: dict[str, str] = {}
        for m in modules:
            if m.language == "Python":
                self.python.setdefault(m.module_name, m.module_name)
        for name in list(self.python):  # src layout: 'src.pkg.mod' is imported as 'pkg.mod'
            if name.startswith("src."):
                self.python.setdefault(name[len("src."):], name)
        self.python_tops = {name.split(".")[0] for name in self.python}

    def resolve_python(
        self, current: ArchitectureModule, module: str, level: int, names: list[str]
    ) -> tuple[list[str], str | None]:
        """(internal targets, external top-level package) for one Python import statement."""
        if level:
            package = current.module_name.split(".")
            if not current.module_path.endswith("__init__.py"):
                package = package[:-1]
            if level - 1 > len(package):
                return [], None
            base = ".".join(package[: len(package) - (level - 1)] + ([module] if module else []))
            targets = [self.python[f"{base}.{n}"] for n in names if f"{base}.{n}" in self.python]
            if not targets and base in self.python:
                targets = [self.python[base]]
            return targets, None

        targets = [self.python[f"{module}.{n}"] for n in names if f"{module}.{n}" in self.python]
        if not targets:
            prefix = module.split(".")
            while prefix and ".".join(prefix) not in self.python:
                prefix.pop()
            if prefix:
                targets = [self.python[".".join(prefix)]]
        if targets:
            return targets, None
        top = module.split(".")[0]
        if not top or top in PYTHON_STDLIB or top in self.python_tops:
            return [], None
        return [], top

    def resolve_path(self, source_path: str, target: str, extensions: tuple[str, ...] = ("",)) -> str | None:
        """Module name of a link or relative import target, trying extensions and ``index`` files."""
        if target.startswith("/"):
            joined = target.lstrip("/")
        else:
            joined = posixpath.join(posixpath.dirname(source_path), target)
        path = posixpath.normpath(joined)
        if path.startswith("..") or path == ".":
            return None
        for candidate in [path + ext for ext in extensions] + [f"{path}/index{ext}" for ext in extensions if ext]:
            if candidate in self.by_path:
                return self.by_path[candidate]
        return None


class ArchitectureInventory:
    """Build, store, query and report the architecture inventory of scanned repositories."""

    def __init__(self, store: SQLiteStore) -> None:
        self.store = store

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Log database failures while preserving the store's rollback behaviour."""
        try:
            with self.store.connect() as conn:
                yield conn
        except sqlite3.Error:
            log.exception("architecture_db.failed")
            raise

    # ------------------------------------------------------------------ build
    def build_inventory(self, repository_id: int) -> ArchitectureInventoryResult:
        """Analyse a scanned repository's indexed files and replace its stored inventory."""
        root = self._repository_root(repository_id)
        files = self._indexed_files(repository_id)
        result = ArchitectureInventoryResult(repository_id=repository_id)

        modules = [
            ArchitectureModule(
                repository_id=repository_id,
                module_name=python_module_name(path) if language == "Python" else path,
                module_path=path,
                language=language,
                layer_name=UNKNOWN,
            )
            for path, language in files
        ]
        modules = _unique_names(modules)
        index = _ModuleIndex(modules)

        relationships: dict[tuple[str, str, str], ModuleRelationship] = {}

        def relate(source: str, target: str, kind: str) -> None:
            if source != target:
                relationships.setdefault(
                    (source, target, kind),
                    ModuleRelationship(repository_id=repository_id, source_module=source,
                                       target_module=target, relationship_type=kind),
                )

        for module in modules:
            external: set[str] = set()
            if module.language in CODE_LANGUAGES or module.language in LINK_LANGUAGES:
                try:
                    text = DependencyAnalyzer._read_manifest(root, module.module_path)
                except ManifestError as exc:
                    result.unreadable_files.append(module.module_path)
                    log.warning("architecture_scan.file_skipped repository_id=%s file=%s reason=%s",
                                repository_id, module.module_path, exc)
                    text = ""
                external = self._relate_module(module, text, index, relate, result)
            module.layer_name = classify_layer(module.module_path, module.language, external)

        result.modules = modules
        result.relationships = sorted(
            relationships.values(), key=lambda r: (r.relationship_type, r.source_module, r.target_module)
        )
        counts: dict[str, int] = {}
        for module in modules:
            counts[module.layer_name] = counts.get(module.layer_name, 0) + 1
        result.layers = [
            TechnologyLayer(repository_id=repository_id, layer_name=layer, module_count=counts[layer])
            for layer in LAYERS if layer in counts
        ]
        result.entry_points = [
            EntryPoint(repository_id=repository_id, file_path=m.module_path, entry_type=entry_type)
            for m in modules
            if m.layer_name != TESTS and (entry_type := detect_entry_type(m.module_path))
        ]

        self.save_inventory(result)
        log.info(
            "architecture_scan.completed repository_id=%s modules=%d relationships=%d layers=%d "
            "entry_points=%d unreadable=%d",
            repository_id, len(result.modules), len(result.relationships), len(result.layers),
            len(result.entry_points), len(result.unreadable_files),
        )
        return result

    @staticmethod
    def _relate_module(module, text, index: _ModuleIndex, relate, result) -> set[str]:
        """Record one module's relationships; return the external packages it imports."""
        external: set[str] = set()
        if not text:
            return external
        if module.language == "Python":
            try:
                statements = python_imports(text)
            except (SyntaxError, ValueError) as exc:
                result.unreadable_files.append(module.module_path)
                log.warning("architecture_scan.python_unparsable file=%s reason=%s", module.module_path, exc)
                return external
            for name, level, names in statements:
                targets, package = index.resolve_python(module, name, level, names)
                for target in targets:
                    relate(module.module_name, target, IMPORTS)
                if package:
                    external.add(package)
        elif module.language in CODE_LANGUAGES:
            for specifier in js_imports(text):
                if specifier.startswith("."):
                    target = index.resolve_path(module.module_path, specifier, JS_EXTENSIONS)
                    if target:
                        relate(module.module_name, target, IMPORTS)
                elif package := js_package_name(specifier):
                    external.add(package)
        else:
            for raw in link_targets(text, module.language):
                target = _clean_link(raw)
                if target and (resolved := index.resolve_path(module.module_path, target)):
                    relate(module.module_name, resolved, REFERENCES)
        for package in external:
            relate(module.module_name, package, DEPENDS_ON)
        return external

    # ------------------------------------------------------------------ storage
    def save_inventory(self, result: ArchitectureInventoryResult) -> None:
        """Replace the repository's modules, relationships, layers and entry points in one transaction."""
        rid = result.repository_id
        records = [*result.modules, *result.relationships, *result.layers, *result.entry_points]
        if any(record.repository_id != rid for record in records):
            raise ValueError(f"Inventory contains records of another repository than {rid}")
        with self._connect() as conn:
            for table in ("architecture_modules", "module_relationships", "technology_layers", "entry_points"):
                conn.execute(f"DELETE FROM {table} WHERE repository_id = ?", (rid,))
            conn.executemany(
                "INSERT INTO architecture_modules (repository_id, module_name, module_path, language, layer_name) "
                "VALUES (?, ?, ?, ?, ?)",
                [(rid, m.module_name, m.module_path, m.language, m.layer_name) for m in result.modules],
            )
            conn.executemany(
                "INSERT INTO module_relationships (repository_id, source_module, target_module, relationship_type) "
                "VALUES (?, ?, ?, ?)",
                [(rid, r.source_module, r.target_module, r.relationship_type) for r in result.relationships],
            )
            conn.executemany(
                "INSERT INTO technology_layers (repository_id, layer_name, module_count) VALUES (?, ?, ?)",
                [(rid, layer.layer_name, layer.module_count) for layer in result.layers],
            )
            conn.executemany(
                "INSERT INTO entry_points (repository_id, file_path, entry_type) VALUES (?, ?, ?)",
                [(rid, e.file_path, e.entry_type) for e in result.entry_points],
            )

    # ------------------------------------------------------------------ queries
    def get_modules(self, repository_id: int) -> list[ArchitectureModule]:
        """Stored modules ordered by path."""
        rows = self._rows(
            "SELECT repository_id, module_name, module_path, language, layer_name FROM architecture_modules "
            "WHERE repository_id = ? ORDER BY module_path",
            (repository_id,),
        )
        return [ArchitectureModule(**row) for row in rows]

    def get_module_relationships(
        self, repository_id: int, relationship_type: str | None = None
    ) -> list[ModuleRelationship]:
        """Stored relationships, optionally of one type, ordered by type, source and target."""
        sql = ("SELECT repository_id, source_module, target_module, relationship_type FROM module_relationships "
               "WHERE repository_id = ?")
        params: tuple = (repository_id,)
        if relationship_type is not None:
            sql += " AND relationship_type = ?"
            params += (relationship_type,)
        rows = self._rows(sql + " ORDER BY relationship_type, source_module, target_module", params)
        return [ModuleRelationship(**row) for row in rows]

    def get_layer_breakdown(self, repository_id: int) -> list[TechnologyLayer]:
        """Stored layers, largest first."""
        rows = self._rows(
            "SELECT repository_id, layer_name, module_count FROM technology_layers WHERE repository_id = ? "
            "ORDER BY module_count DESC, layer_name",
            (repository_id,),
        )
        return [TechnologyLayer(**row) for row in rows]

    def get_entry_points(self, repository_id: int) -> list[EntryPoint]:
        """Stored entry points ordered by path."""
        rows = self._rows(
            "SELECT repository_id, file_path, entry_type FROM entry_points WHERE repository_id = ? "
            "ORDER BY file_path",
            (repository_id,),
        )
        return [EntryPoint(**row) for row in rows]

    def get_architecture_summary(self, repository_id: int) -> ArchitectureSummary:
        """Counts by layer, language and relationship type, plus the most imported modules."""
        layers = self.get_layer_breakdown(repository_id)
        with self._connect() as conn:
            by_language = {
                row["language"]: row["n"] for row in conn.execute(
                    "SELECT language, COUNT(*) AS n FROM architecture_modules WHERE repository_id = ? "
                    "GROUP BY language ORDER BY n DESC, language", (repository_id,))
            }
            by_type = {
                row["relationship_type"]: row["n"] for row in conn.execute(
                    "SELECT relationship_type, COUNT(*) AS n FROM module_relationships WHERE repository_id = ? "
                    "GROUP BY relationship_type", (repository_id,))
            }
            most_imported = [
                (row["target_module"], row["n"]) for row in conn.execute(
                    "SELECT target_module, COUNT(*) AS n FROM module_relationships "
                    "WHERE repository_id = ? AND relationship_type = ? "
                    "GROUP BY target_module ORDER BY n DESC, target_module LIMIT ?",
                    (repository_id, IMPORTS, MOST_IMPORTED_LIMIT))
            ]
            external = conn.execute(
                "SELECT COUNT(DISTINCT target_module) AS n FROM module_relationships "
                "WHERE repository_id = ? AND relationship_type = ?", (repository_id, DEPENDS_ON),
            ).fetchone()["n"]
            entry_points = conn.execute(
                "SELECT COUNT(*) AS n FROM entry_points WHERE repository_id = ?", (repository_id,)
            ).fetchone()["n"]
        return ArchitectureSummary(
            repository_id=repository_id,
            module_count=sum(layer.module_count for layer in layers),
            layer_count=len(layers),
            entry_point_count=entry_points,
            relationship_count=sum(by_type.values()),
            by_layer={layer.layer_name: layer.module_count for layer in layers},
            by_language=by_language,
            by_relationship_type={kind: by_type.get(kind, 0) for kind in RELATIONSHIP_TYPES},
            most_imported=most_imported,
            external_packages=external,
        )

    # ------------------------------------------------------------------ report
    def write_report(self, repository_id: int, output_dir: Path | None = None) -> Path:
        """Write ``architecture_inventory.md`` (deterministic, no AI) and return its path.

        The default location is ``outputs/reports``; the file is overwritten by each run.
        """
        repository = self._repository(repository_id)
        text = render_template(
            REPORT_TEMPLATE,
            title=f"Architecture Inventory: {repository['name']}",
            sections=self.report_sections(repository_id),
            generated=datetime.now().strftime("%Y-%m-%d %H:%M"),
        )
        if output_dir is None:
            settings = get_settings()
            output_dir = settings.resolve(settings.paths.outputs) / "reports"
        output_dir.mkdir(parents=True, exist_ok=True)
        path = output_dir / REPORT_FILE_NAME
        path.write_text(text, encoding="utf-8")
        log.info("architecture_report.written repository_id=%s path=%s", repository_id, path)
        return path

    def report_sections(self, repository_id: int) -> list[dict[str, str]]:
        """Report sections built only from stored inventory rows."""
        repository = self._repository(repository_id)
        summary = self.get_architecture_summary(repository_id)
        entry_points = self.get_entry_points(repository_id)
        modules = self.get_modules(repository_id)
        return [
            {"heading": "Repository Name",
             "body": f"**{_md(repository['name'])}**  \nPath: `{repository['path']}`"},
            {"heading": "Detected Layers",
             "body": _table(["Layer", "Modules"], summary.by_layer.items()) if summary.by_layer
             else "No modules were found."},
            {"heading": "Entry Points",
             "body": _table(["File", "Type"], [(e.file_path, e.entry_type) for e in entry_points])
             if entry_points else "No entry points were detected."},
            {"heading": "Module Inventory",
             "body": _table(["Module", "Path", "Language", "Layer"],
                            [(m.module_name, m.module_path, m.language, m.layer_name) for m in modules])
             if modules else "No modules were found."},
            {"heading": "Relationship Counts",
             "body": _table(["Relationship", "Count"], summary.by_relationship_type.items())
             + (("\n\nMost imported modules:\n\n" + _table(["Module", "Imported by"], summary.most_imported))
                if summary.most_imported else "")},
            {"heading": "Architecture Summary", "body": architecture_summary_text(repository["name"], summary,
                                                                                  entry_points)},
        ]

    # ------------------------------------------------------------------ helpers
    def _rows(self, sql: str, params: tuple) -> list[dict]:
        with self._connect() as conn:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]

    def _repository(self, repository_id: int) -> dict:
        rows = self._rows("SELECT id, name, path FROM repositories WHERE id = ?", (repository_id,))
        if not rows:
            raise ValueError(f"Unknown repository id {repository_id}")
        return rows[0]

    def _repository_root(self, repository_id: int) -> Path:
        return Path(self._repository(repository_id)["path"])

    def _indexed_files(self, repository_id: int) -> list[tuple[str, str]]:
        """(file path, language) of indexed files in a supported language."""
        placeholders = ", ".join("?" for _ in SUPPORTED_LANGUAGES)
        rows = self._rows(
            f"SELECT file_path, language FROM repository_files WHERE repository_id = ? "
            f"AND language IN ({placeholders}) ORDER BY file_path",
            (repository_id, *SUPPORTED_LANGUAGES),
        )
        return [(row["file_path"], row["language"]) for row in rows]


# =========================================================================== text helpers


def architecture_summary_text(name: str, summary: ArchitectureSummary, entry_points: list[EntryPoint]) -> str:
    """Deterministic prose summary of the stored inventory (template sentences, no AI)."""
    if summary.module_count == 0:
        return f"{name} has no modules in the supported languages."
    largest, largest_count = next(iter(summary.by_layer.items()))
    share = round(100 * largest_count / summary.module_count)
    sentences = [
        f"{name} contains {summary.module_count} modules in {summary.layer_count} layers. "
        f"The largest layer is {largest} with {largest_count} modules ({share}%).",
        "By language: " + ", ".join(f"{lang} {n}" for lang, n in summary.by_language.items()) + ".",
    ]
    if entry_points:
        sentences.append(
            f"It has {len(entry_points)} entry point(s): " + ", ".join(e.file_path for e in entry_points) + "."
        )
    else:
        sentences.append("No entry points were detected.")
    counts = summary.by_relationship_type
    sentences.append(
        f"Modules make {counts[IMPORTS]} internal imports, have {counts[DEPENDS_ON]} dependencies on "
        f"{summary.external_packages} distinct external packages, and contain {counts[REFERENCES]} file references."
    )
    if summary.most_imported:
        sentences.append(
            "The most imported modules are "
            + ", ".join(f"{module} ({n})" for module, n in summary.most_imported) + "."
        )
    unknown = summary.by_layer.get(UNKNOWN, 0)
    if unknown:
        sentences.append(f"{unknown} module(s) matched no layer rule and are listed as Unknown.")
    return "\n\n".join(sentences)


def _unique_names(modules: list[ArchitectureModule]) -> list[ArchitectureModule]:
    """Fall back to the file path when two modules would share a name (e.g. ``pkg.py`` and ``pkg/__init__.py``)."""
    seen: dict[str, int] = {}
    for module in modules:
        seen[module.module_name] = seen.get(module.module_name, 0) + 1
    for module in modules:
        if seen[module.module_name] > 1:
            module.module_name = module.module_path
    return modules


def _clean_link(raw: str) -> str | None:
    """Repository-relative-looking path of a link, or None for URLs, anchors and empty links."""
    link = raw.strip()
    if not link or link.startswith(("#", "//")) or _URL_SCHEME.match(link):
        return None
    link = unquote(link.split("#", 1)[0].split("?", 1)[0])
    link = _LINE_SUFFIX.sub("", link)
    return link or None


def _md(value: object) -> str:
    return str(value).replace("|", "\\|")


def _table(headers: list[str], rows: Iterable[Iterable[object]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(_md(cell) for cell in row) + " |" for row in rows]
    return "\n".join(lines)
