"""Dependency Analyzer: declared dependencies from a scanned repository's manifests.

Supported manifests (Sprint 2): ``requirements.txt``, ``pyproject.toml`` and
``package.json``. Manifests are found through the Repository Scanner's file
index (``repository_files``), so its exclusions (``node_modules``, ``.venv`` and
so on) apply here as well. Files are only read as text: nothing is executed,
resolved or installed. Each scan replaces the repository's previous
dependency snapshot in a single transaction.
"""
from __future__ import annotations

import json
import re
import sqlite3
import tomllib
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from pydantic import BaseModel, Field

from core_kit.logger import get_logger
from core_kit.sqlite_store import SQLiteStore

log = get_logger(__name__)

PYTHON = "python"
NODE = "node"
ECOSYSTEM_LABELS: dict[str, str] = {PYTHON: "Python", NODE: "Node"}
CHART_GROUPS: tuple[str, ...] = ("Python", "Node", "Other")
SUPPORTED_MANIFESTS: tuple[str, ...] = ("requirements.txt", "pyproject.toml", "package.json")
NODE_SECTIONS: tuple[str, ...] = (
    "dependencies", "devDependencies", "peerDependencies", "optionalDependencies",
)
MAX_MANIFEST_BYTES = 5 * 1024 * 1024

_COMMENT = re.compile(r"(^|\s)#.*$")          # pip: '#' at line start or after whitespace
_TRAILING_OPTIONS = re.compile(r"\s+-{1,2}[A-Za-z]")  # e.g. 'pkg==1.0 --hash=sha256:...'


class Dependency(BaseModel):
    """One declared dependency of a repository."""

    repository_id: int
    package_name: str
    package_version: str = ""  # specifier as declared; '' when unconstrained
    ecosystem: str             # 'python' | 'node'
    source_file: str           # repository-relative manifest path


class DependencyScanResult(BaseModel):
    """Outcome of analysing every supported manifest in a repository."""

    repository_id: int
    manifests_found: int = 0
    manifests_parsed: int = 0
    failed_manifests: list[str] = Field(default_factory=list)
    dependencies: list[Dependency] = Field(default_factory=list)


class DependencySummary(BaseModel):
    """Aggregates over a repository's stored dependencies."""

    repository_id: int
    total_dependencies: int
    unique_packages: int
    manifest_files: int
    by_ecosystem: dict[str, int]
    by_source_file: dict[str, int]
    chart_breakdown: dict[str, int]  # 'Python' / 'Node' / 'Other'


class ManifestError(ValueError):
    """A manifest file could not be read or parsed."""


class _Collector:
    """Accumulate dependencies for one manifest, keeping the first of any duplicate name."""

    def __init__(self, repository_id: int, ecosystem: str, source_file: str) -> None:
        self.repository_id = repository_id
        self.ecosystem = ecosystem
        self.source_file = source_file
        self._items: dict[str, Dependency] = {}

    def add(self, name: str, version: str = "") -> None:
        if name and name not in self._items:
            self._items[name] = Dependency(
                repository_id=self.repository_id,
                package_name=name,
                package_version=version.strip(),
                ecosystem=self.ecosystem,
                source_file=self.source_file,
            )

    def add_pep508(self, spec: str) -> None:
        parsed = _parse_pep508(spec, self.source_file)
        if parsed:
            self.add(*parsed)

    @property
    def items(self) -> list[Dependency]:
        return list(self._items.values())


class DependencyAnalyzer:
    """Extract, store and summarise declared dependencies for scanned repositories."""

    PARSERS: dict[str, str] = {
        "requirements.txt": "parse_requirements",
        "pyproject.toml": "parse_pyproject",
        "package.json": "parse_package_json",
    }

    def __init__(self, store: SQLiteStore) -> None:
        self.store = store

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Log database failures while preserving the store's rollback behaviour."""
        try:
            with self.store.connect() as conn:
                yield conn
        except sqlite3.Error:
            log.exception("dependency_db.failed")
            raise

    # ------------------------------------------------------------------ scanning
    def scan_dependencies(self, repository_id: int) -> DependencyScanResult:
        """Parse every supported manifest of a scanned repository and store the results."""
        root = self._repository_root(repository_id)
        manifests = self._find_manifests(repository_id)
        result = DependencyScanResult(repository_id=repository_id, manifests_found=len(manifests))
        for source_file, file_name in manifests:
            parser = getattr(self, self.PARSERS[file_name])
            try:
                text = self._read_manifest(root, source_file)
                result.dependencies.extend(parser(text, repository_id, source_file))
                result.manifests_parsed += 1
            except ManifestError as exc:
                result.failed_manifests.append(source_file)
                log.warning(
                    "dependency_scan.manifest_skipped repository_id=%s source_file=%s reason=%s",
                    repository_id, source_file, exc,
                )
        self.save_dependencies(repository_id, result.dependencies)
        log.info(
            "dependency_scan.completed repository_id=%s manifests_found=%d parsed=%d failed=%d dependencies=%d",
            repository_id, result.manifests_found, result.manifests_parsed,
            len(result.failed_manifests), len(result.dependencies),
        )
        return result

    # ------------------------------------------------------------------ parsers
    def parse_requirements(self, text: str, repository_id: int, source_file: str) -> list[Dependency]:
        """Parse a pip requirements file.

        Comments, blank lines and line continuations are handled. Option lines
        (``-r``, ``-c``, ``-e``, ``--index-url`` ...) are skipped; trailing
        per-requirement options such as ``--hash`` are ignored.
        """
        collector = _Collector(repository_id, PYTHON, source_file)
        for line in _logical_lines(text):
            if line.startswith("-"):
                log.debug("dependency_parse.option_skipped source_file=%s line=%r", source_file, line)
                continue
            collector.add_pep508(_TRAILING_OPTIONS.split(line, maxsplit=1)[0])
        return collector.items

    def parse_pyproject(self, text: str, repository_id: int, source_file: str) -> list[Dependency]:
        """Parse PEP 621 ``[project]`` dependencies, PEP 735 dependency groups and Poetry tables.

        ``[build-system] requires`` is not included (build tooling, not project dependencies).
        """
        try:
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise ManifestError(f"invalid TOML: {exc}") from exc

        collector = _Collector(repository_id, PYTHON, source_file)
        project = _as_dict(data.get("project"))
        for spec in _as_str_list(project.get("dependencies")):
            collector.add_pep508(spec)
        for group in _as_dict(project.get("optional-dependencies")).values():
            for spec in _as_str_list(group):
                collector.add_pep508(spec)
        for group in _as_dict(data.get("dependency-groups")).values():
            for spec in _as_str_list(group):  # {include-group = ...} tables are skipped
                collector.add_pep508(spec)

        poetry = _as_dict(_as_dict(data.get("tool")).get("poetry"))
        tables = [poetry.get("dependencies"), poetry.get("dev-dependencies")]
        tables += [_as_dict(group).get("dependencies") for group in _as_dict(poetry.get("group")).values()]
        for table in tables:
            for name, constraint in _as_dict(table).items():
                if name.lower() == "python":  # interpreter constraint, not a package
                    continue
                collector.add(canonicalize_name(name), _poetry_version(constraint))
        return collector.items

    def parse_package_json(self, text: str, repository_id: int, source_file: str) -> list[Dependency]:
        """Parse npm ``dependencies``, ``devDependencies``, ``peerDependencies`` and ``optionalDependencies``."""
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ManifestError(f"invalid JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise ManifestError("top-level JSON value is not an object")

        collector = _Collector(repository_id, NODE, source_file)
        for section in NODE_SECTIONS:
            for name, version in _as_dict(data.get(section)).items():
                collector.add(str(name).strip(), version if isinstance(version, str) else "")
        return collector.items

    # ------------------------------------------------------------------ storage
    def save_dependencies(self, repository_id: int, dependencies: Iterable[Dependency]) -> int:
        """Replace the repository's stored dependencies; return the number written."""
        rows = []
        for dep in dependencies:
            if dep.repository_id != repository_id:
                raise ValueError(
                    f"Dependency {dep.package_name!r} belongs to repository {dep.repository_id}, "
                    f"not {repository_id}"
                )
            rows.append((repository_id, dep.package_name, dep.package_version, dep.ecosystem, dep.source_file))
        with self._connect() as conn:
            conn.execute("DELETE FROM dependencies WHERE repository_id = ?", (repository_id,))
            conn.executemany(
                """
                INSERT INTO dependencies (repository_id, package_name, package_version, ecosystem, source_file)
                VALUES (?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def get_dependencies(self, repository_id: int) -> list[Dependency]:
        """Stored dependencies ordered by ecosystem, package name and source file."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT repository_id, package_name, package_version, ecosystem, source_file
                FROM dependencies WHERE repository_id = ?
                ORDER BY ecosystem, package_name, source_file
                """,
                (repository_id,),
            ).fetchall()
        return [Dependency(**dict(row)) for row in rows]

    def get_dependency_summary(self, repository_id: int) -> DependencySummary:
        """Counts by ecosystem and manifest, plus the Python / Node / Other chart groups."""
        with self._connect() as conn:
            totals = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       COUNT(DISTINCT ecosystem || ':' || package_name) AS unique_packages,
                       COUNT(DISTINCT source_file) AS manifest_files
                FROM dependencies WHERE repository_id = ?
                """,
                (repository_id,),
            ).fetchone()
            by_ecosystem = {
                row["ecosystem"]: row["n"]
                for row in conn.execute(
                    "SELECT ecosystem, COUNT(*) AS n FROM dependencies WHERE repository_id = ? "
                    "GROUP BY ecosystem ORDER BY n DESC, ecosystem",
                    (repository_id,),
                )
            }
            by_source_file = {
                row["source_file"]: row["n"]
                for row in conn.execute(
                    "SELECT source_file, COUNT(*) AS n FROM dependencies WHERE repository_id = ? "
                    "GROUP BY source_file ORDER BY source_file",
                    (repository_id,),
                )
            }
        python = by_ecosystem.get(PYTHON, 0)
        node = by_ecosystem.get(NODE, 0)
        return DependencySummary(
            repository_id=repository_id,
            total_dependencies=totals["total"],
            unique_packages=totals["unique_packages"],
            manifest_files=totals["manifest_files"],
            by_ecosystem=by_ecosystem,
            by_source_file=by_source_file,
            chart_breakdown={"Python": python, "Node": node, "Other": totals["total"] - python - node},
        )

    # ------------------------------------------------------------------ helpers
    def _repository_root(self, repository_id: int) -> Path:
        with self._connect() as conn:
            row = conn.execute("SELECT path FROM repositories WHERE id = ?", (repository_id,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown repository id {repository_id}")
        return Path(row["path"])

    def _find_manifests(self, repository_id: int) -> list[tuple[str, str]]:
        """(repository-relative path, lowercase manifest name) for supported manifests in the scan index."""
        placeholders = ", ".join("?" for _ in SUPPORTED_MANIFESTS)
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT file_path, lower(file_name) AS manifest FROM repository_files
                WHERE repository_id = ? AND lower(file_name) IN ({placeholders})
                ORDER BY file_path
                """,
                (repository_id, *SUPPORTED_MANIFESTS),
            ).fetchall()
        return [(row["file_path"], row["manifest"]) for row in rows]

    @staticmethod
    def _read_manifest(root: Path, source_file: str) -> str:
        """Read a manifest as text, refusing paths outside the repository root."""
        try:
            resolved_root = root.resolve(strict=True)
            path = (resolved_root / source_file).resolve(strict=True)
            if not path.is_relative_to(resolved_root):
                raise ManifestError("path resolves outside the repository")
            if path.stat().st_size > MAX_MANIFEST_BYTES:
                raise ManifestError(f"larger than {MAX_MANIFEST_BYTES:,} bytes")
            raw = path.read_bytes()
        except OSError as exc:
            raise ManifestError(f"cannot read file: {exc}") from exc
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ManifestError("not valid UTF-8") from exc


def _logical_lines(text: str) -> Iterator[str]:
    """Yield requirement lines with comments removed and backslash continuations joined."""
    buffer = ""
    for raw in text.splitlines():
        line = _COMMENT.sub("", raw).rstrip()
        if line.endswith("\\"):
            buffer += line[:-1] + " "
            continue
        line = (buffer + line).strip()
        buffer = ""
        if line:
            yield line
    if buffer.strip():
        yield buffer.strip()


def _parse_pep508(spec: str, source_file: str) -> tuple[str, str] | None:
    """(normalised name, version specifier) for a PEP 508 string, or None if invalid."""
    try:
        requirement = Requirement(spec.strip())
    except InvalidRequirement:
        log.warning("dependency_parse.invalid_requirement source_file=%s spec=%r", source_file, spec)
        return None
    if requirement.url:
        version = f"@ {requirement.url}"
    else:
        version = str(requirement.specifier)
    return canonicalize_name(requirement.name), version


def _poetry_version(constraint: Any) -> str:
    """Version text for a Poetry constraint (string, table, or list of tables)."""
    if isinstance(constraint, str):
        return constraint
    if isinstance(constraint, dict):
        return str(constraint.get("version", ""))
    if isinstance(constraint, list):
        return " || ".join(str(item.get("version", "")) for item in constraint if isinstance(item, dict))
    return ""


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_str_list(value: Any) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []
