"""Persist repository snapshots and query their indexed metadata.

A scan indexes file metadata (Repository Scanner), extracts declared
dependencies from the indexed manifests (Dependency Analyzer), then builds the
architecture inventory of the indexed files (Architecture Inventory Engine),
scores the inventory and stores its insights (Architecture Intelligence), and
finally ranks coupling hotspots and the repository risk (Hotspot Analyzer).
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from pydantic import BaseModel, Field

from core_kit.logger import get_logger
from core_kit.settings import PROJECT_ROOT, get_settings
from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.architecture_intelligence import ArchitectureIntelligence
from projects.mcp_auditor.architecture_inventory import ArchitectureInventory
from projects.mcp_auditor.architecture_models import (
    ArchitectureInventoryResult, ArchitectureModule, ArchitectureSummary, EntryPoint,
    ModuleRelationship, RepositoryHealth, TechnologyLayer,
)
from projects.mcp_auditor.intelligence_models import (
    ArchitectureInsight, ArchitectureIntelligenceResult, ModuleScore,
)
from projects.mcp_auditor.dependency_analyzer import DependencyAnalyzer
from projects.mcp_auditor.hotspot_analyzer import HotspotAnalyzer
from projects.mcp_auditor.hotspot_models import HotspotAnalysis
from projects.mcp_auditor.report_exporter import FORMATS, ExportResult, ReportExporter
from projects.mcp_auditor.repository_scanner import RepositoryFile, discover_files, resolve_repository_path

log = get_logger(__name__)


class ScanResult(BaseModel):
    """Identity of the indexed repository, filesystem errors, dependency and architecture outcome."""

    repository_id: int
    skipped_entries: int
    dependency_count: int = 0
    manifests_parsed: int = 0
    failed_manifests: list[str] = Field(default_factory=list)
    module_count: int = 0
    relationship_count: int = 0
    entry_point_count: int = 0
    health_score: float | None = None
    health_grade: str = ""
    insight_count: int = 0
    repository_risk_score: float | None = None
    repository_risk_level: str = ""
    top_hotspot: str = ""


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

    def __init__(self, store: SQLiteStore, search_roots: list[str | Path] | None = None) -> None:
        """``search_roots``: folders a bare repository name is looked up in.

        Default: ``repository_scanner.search_roots`` from config.yaml, then the
        folder holding this application (e.g. ``...\\Projects``).
        """
        self.store = store
        if search_roots is None:
            settings = get_settings()
            search_roots = [settings.resolve(root) for root in settings.repository_scanner.search_roots]
            search_roots.append(PROJECT_ROOT.parent)
        self.search_roots: list[Path] = list(dict.fromkeys(Path(root) for root in search_roots))

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Log connection and query failures while preserving store rollback."""
        try:
            with self.store.connect() as conn:
                yield conn
        except sqlite3.Error:
            log.exception("Repository database operation failed")
            raise

    def resolve_repository_path(self, repository: str | Path) -> Path:
        """Resolve an absolute path, relative path or bare repository name to an existing folder.

        A bare name is also matched against already scanned repositories and
        the parent folders of those repositories, then the search roots.
        """
        try:
            known = [Path(repo.path) for repo in self.list_repositories()]
        except sqlite3.Error:
            known = []  # still resolvable through the working folder and search roots
        roots = [*self.search_roots, *(path.parent for path in known)]
        try:
            return resolve_repository_path(repository, search_roots=dict.fromkeys(roots), known_repositories=known)
        except (OSError, ValueError) as exc:
            log.warning("Could not resolve repository %r: %s", str(repository), exc)
            raise

    def scan_repository(self, repository_path: str | Path) -> ScanResult:
        """Index a folder, replace its file snapshot, then extract dependencies, architecture and intelligence.

        ``repository_path`` may be an absolute path, a relative path or a bare
        repository name (see :meth:`resolve_repository_path`).

        The file snapshot and scan history row are committed in one transaction.
        Dependency extraction, the architecture inventory, the architecture
        intelligence and the hotspot analysis each replace their own snapshot
        in a further transaction.
        """
        scan = discover_files(self.resolve_repository_path(repository_path))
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
        inventory = self.build_architecture_inventory(repository_id)
        intelligence = self.generate_architecture_intelligence(repository_id)
        hotspots = self.run_hotspot_analysis(repository_id)
        return ScanResult(
            repository_id=repository_id,
            skipped_entries=scan.skipped_entries,
            dependency_count=len(dependencies.dependencies),
            manifests_parsed=dependencies.manifests_parsed,
            failed_manifests=dependencies.failed_manifests,
            module_count=len(inventory.modules),
            relationship_count=len(inventory.relationships),
            entry_point_count=len(inventory.entry_points),
            health_score=intelligence.health.score,
            health_grade=intelligence.health.grade,
            insight_count=len(intelligence.insights),
            repository_risk_score=hotspots.repository_risk.overall_risk_score,
            repository_risk_level=hotspots.repository_risk.risk_level,
            top_hotspot=hotspots.repository_risk.top_hotspot,
        )

    # ------------------------------------------------------------------ architecture inventory
    def build_architecture_inventory(self, repository_id: int) -> ArchitectureInventoryResult:
        """Classify the indexed files of a scanned repository and replace its stored inventory."""
        return ArchitectureInventory(self.store).build_inventory(repository_id)

    def get_architecture_summary(self, repository_id: int) -> ArchitectureSummary:
        """Module, layer, entry point and relationship counts of the stored inventory."""
        return ArchitectureInventory(self.store).get_architecture_summary(repository_id)

    def get_architecture_modules(self, repository_id: int) -> list[ArchitectureModule]:
        """Stored modules with their layer, ordered by path."""
        return ArchitectureInventory(self.store).get_modules(repository_id)

    def get_module_relationships(
        self, repository_id: int, relationship_type: str | None = None
    ) -> list[ModuleRelationship]:
        """Stored module relationships, optionally of one type."""
        return ArchitectureInventory(self.store).get_module_relationships(repository_id, relationship_type)

    def get_layer_breakdown(self, repository_id: int) -> list[TechnologyLayer]:
        """Module count of each detected layer, largest first."""
        return ArchitectureInventory(self.store).get_layer_breakdown(repository_id)

    def get_entry_points(self, repository_id: int) -> list[EntryPoint]:
        """Detected entry points ordered by path."""
        return ArchitectureInventory(self.store).get_entry_points(repository_id)

    def write_architecture_report(self, repository_id: int, output_dir: Path | None = None) -> Path:
        """Write ``architecture_inventory.md`` (default: ``outputs/reports``) and return its path."""
        return ArchitectureInventory(self.store).write_report(repository_id, output_dir)

    def get_repository_health(self, repository_id: int, limit: int = 10) -> RepositoryHealth:
        """Connectivity, layer violations, cycles and orphans computed from the stored inventory."""
        return ArchitectureIntelligence(self.store).get_repository_health(repository_id, limit)

    # ------------------------------------------------------------------ architecture intelligence
    def generate_architecture_intelligence(self, repository_id: int) -> ArchitectureIntelligenceResult:
        """Score the stored inventory and replace the repository's module scores and insights."""
        return ArchitectureIntelligence(self.store).generate_intelligence(repository_id)

    def get_module_scores(self, repository_id: int, limit: int | None = None) -> list[ModuleScore]:
        """Stored module importance scores, highest first."""
        return ArchitectureIntelligence(self.store).get_module_scores(repository_id, limit)

    def get_architecture_insights(
        self, repository_id: int, insight_type: str | None = None
    ) -> list[ArchitectureInsight]:
        """Stored architecture insights, optionally of one type."""
        return ArchitectureIntelligence(self.store).get_insights(repository_id, insight_type)

    # ------------------------------------------------------------------ hotspot analysis
    def run_hotspot_analysis(self, repository_id: int) -> HotspotAnalysis:
        """Rank coupling hotspots of the stored inventory and replace the repository's hotspot rows."""
        return HotspotAnalyzer(self.store).run_analysis(repository_id)

    def get_hotspot_analysis(self, repository_id: int) -> HotspotAnalysis | None:
        """The stored hotspot analysis with its rankings, or None when none has run."""
        return HotspotAnalyzer(self.store).load_analysis(repository_id)

    def write_hotspot_report(self, repository_id: int, output_dir: Path | None = None) -> Path:
        """Write ``hotspot_report.md`` (default: ``outputs/reports``) and return its path."""
        return HotspotAnalyzer(self.store).write_report(repository_id, output_dir)

    # ------------------------------------------------------------------ exports
    def export_repository(
        self, repository_id: int, formats: tuple[str, ...] | list[str] = FORMATS, output_dir: Path | None = None
    ) -> ExportResult:
        """Write Markdown, JSON and/or Mermaid exports (default: ``outputs/exports/<id>-<slug>/``)."""
        return ReportExporter(self.store).export(repository_id, formats, output_dir)

    def export_markdown(self, repository_id: int, output_dir: Path | None = None) -> Path:
        """Write ``audit.md`` and return its path."""
        return self.export_repository(repository_id, ["markdown"], output_dir).files["markdown"][0]

    def export_json(self, repository_id: int, output_dir: Path | None = None) -> Path:
        """Write ``audit.json`` and return its path."""
        return self.export_repository(repository_id, ["json"], output_dir).files["json"][0]

    def export_mermaid(self, repository_id: int, output_dir: Path | None = None) -> list[Path]:
        """Write ``layers.mmd`` and ``hotspots.mmd`` and return their paths."""
        return self.export_repository(repository_id, ["mermaid"], output_dir).files["mermaid"]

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
