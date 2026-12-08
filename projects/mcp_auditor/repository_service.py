"""Persist repository snapshots and query their indexed metadata.

A scan indexes file metadata (Repository Scanner) and then extracts declared
dependencies from the indexed manifests (Dependency Analyzer).
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from pydantic import BaseModel, Field

from core_kit.logger import get_logger
from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.dependency_analyzer import DependencyAnalyzer
from projects.mcp_auditor.repository_scanner import RepositoryFile, discover_files

log = get_logger(__name__)


class ScanResult(BaseModel):
    """Identity of the indexed repository, filesystem errors and dependency extraction outcome."""

    repository_id: int
    skipped_entries: int
    dependency_count: int = 0
    manifests_parsed: int = 0
    failed_manifests: list[str] = Field(default_factory=list)


class RepositoryRecord(BaseModel):
    """A repository that has been scanned at least once."""

    id: int
    name: str
    path: str
    last_scanned: str | None = None


class RepositoryStats(BaseModel):
    """Aggregate metadata for the current snapshot."""

    total_files: int
    total_languages: int
    size_bytes: int


class LanguageCount(BaseModel):
    """Number of indexed files in one language category."""

    language: str
    total_files: int


class RepositoryService:
    """Use the application's configured SQLite store for repository indexing."""

    def __init__(self, store: SQLiteStore) -> None:
        self.store = store

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Log connection and query failures while preserving store rollback."""
        try:
            with self.store.connect() as conn:
                yield conn
        except sqlite3.Error:
            log.exception("Repository database operation failed")
            raise

    def scan_repository(self, repository_path: str | Path) -> ScanResult:
        """Index a folder, replace its file snapshot, then extract its dependencies.

        The file snapshot and scan history row are committed in one transaction
        before dependency extraction, which replaces the dependency snapshot in
        its own transaction.
        """
        scan = discover_files(repository_path)
        root = os.path.normcase(str(scan.root))
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO repositories (path, name) VALUES (?, ?) "
                "ON CONFLICT(path) DO UPDATE SET name = excluded.name",
                (root, scan.root.name or scan.root.anchor),
            )
            repository_id = conn.execute(
                "SELECT id FROM repositories WHERE path = ?", (root,)
            ).fetchone()["id"]
            conn.execute("DELETE FROM repository_files WHERE repository_id = ?", (repository_id,))
            conn.executemany(
                """
                INSERT INTO repository_files (
                    repository_id, file_path, file_name, extension, language, size_bytes, last_modified
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    (repository_id, f.file_path, f.file_name, f.extension,
                     f.language, f.size_bytes, f.last_modified.isoformat())
                    for f in scan.files
                ),
            )
            conn.execute(
                "INSERT INTO scan_history (repository_id, total_files, total_languages) VALUES (?, ?, ?)",
                (repository_id, len(scan.files), len({f.language for f in scan.files})),
            )
        dependencies = DependencyAnalyzer(self.store).scan_dependencies(repository_id)
        return ScanResult(
            repository_id=repository_id,
            skipped_entries=scan.skipped_entries,
            dependency_count=len(dependencies.dependencies),
            manifests_parsed=dependencies.manifests_parsed,
            failed_manifests=dependencies.failed_manifests,
        )

    def list_repositories(self) -> list[RepositoryRecord]:
        """Scanned repositories, most recently scanned first."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT r.id, r.name, r.path, MAX(h.scan_timestamp) AS last_scanned
                FROM repositories r LEFT JOIN scan_history h ON h.repository_id = r.id
                GROUP BY r.id ORDER BY last_scanned DESC, r.name
                """
            ).fetchall()
        return [RepositoryRecord(**dict(row)) for row in rows]

    def get_repository_stats(self, repository_id: int) -> RepositoryStats:
        """Return file count, category count and indexed size in bytes."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS total_files, COUNT(DISTINCT language) AS total_languages,
                       COALESCE(SUM(size_bytes), 0) AS size_bytes
                FROM repository_files WHERE repository_id = ?
                """,
                (repository_id,),
            ).fetchone()
        return RepositoryStats(**dict(row))

    def get_language_breakdown(self, repository_id: int) -> list[LanguageCount]:
        """Count files in each language category."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT language, COUNT(*) AS total_files
                FROM repository_files WHERE repository_id = ?
                GROUP BY language ORDER BY total_files DESC, language
                """,
                (repository_id,),
            ).fetchall()
        return [LanguageCount(**dict(row)) for row in rows]

    def get_repository_files(self, repository_id: int) -> list[RepositoryFile]:
        """Return indexed file metadata ordered by repository-relative path."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT file_path, file_name, extension, language, size_bytes, last_modified
                FROM repository_files WHERE repository_id = ? ORDER BY file_path
                """,
                (repository_id,),
            ).fetchall()
        return [RepositoryFile(**dict(row)) for row in rows]
