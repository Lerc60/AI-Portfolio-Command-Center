"""Typed records for the Architecture Inventory Engine (MCP Auditor Sprint 3).

Each model maps to one row of an inventory table, except the scan result and
summary, which are computed aggregates.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

# Layers in classification priority order (first matching rule wins), plus Unknown.
FRONTEND = "Frontend"
BACKEND = "Backend"
DATABASE = "Database"
INFRASTRUCTURE = "Infrastructure"
AI = "AI"
TESTS = "Tests"
CONFIGURATION = "Configuration"
DOCUMENTATION = "Documentation"
UNKNOWN = "Unknown"
LAYERS: tuple[str, ...] = (
    FRONTEND, BACKEND, DATABASE, INFRASTRUCTURE, AI, TESTS, CONFIGURATION, DOCUMENTATION, UNKNOWN,
)

# Relationship types.
IMPORTS = "imports"        # internal module -> internal module (code import)
DEPENDS_ON = "depends_on"  # internal module -> external third-party package
REFERENCES = "references"  # internal file -> internal file (HTML/CSS/Markdown link)
RELATIONSHIP_TYPES: tuple[str, ...] = (IMPORTS, DEPENDS_ON, REFERENCES)

# Languages (from the Repository Scanner's language detector) that become modules.
SUPPORTED_LANGUAGES: tuple[str, ...] = (
    "Python", "JavaScript", "TypeScript", "React", "JSON", "YAML", "Markdown", "HTML", "CSS", "SQL",
)


class ArchitectureModule(BaseModel):
    """One source file of a repository, with the layer it was classified into."""

    repository_id: int
    module_name: str   # dotted name for Python, repository-relative path otherwise
    module_path: str   # repository-relative file path
    language: str
    layer_name: str


class ModuleRelationship(BaseModel):
    """A directed relationship between two modules, or a module and an external package."""

    repository_id: int
    source_module: str
    target_module: str
    relationship_type: str  # imports | depends_on | references


class TechnologyLayer(BaseModel):
    """Number of modules classified into one layer."""

    repository_id: int
    layer_name: str
    module_count: int


class EntryPoint(BaseModel):
    """A file recognised as an application entry point by its name."""

    repository_id: int
    file_path: str
    entry_type: str  # python | javascript | typescript | react


class ArchitectureInventoryResult(BaseModel):
    """Everything one inventory build found for a repository."""

    repository_id: int
    modules: list[ArchitectureModule] = Field(default_factory=list)
    relationships: list[ModuleRelationship] = Field(default_factory=list)
    layers: list[TechnologyLayer] = Field(default_factory=list)
    entry_points: list[EntryPoint] = Field(default_factory=list)
    unreadable_files: list[str] = Field(default_factory=list)


class ArchitectureSummary(BaseModel):
    """Aggregates over a repository's stored inventory."""

    repository_id: int
    module_count: int
    layer_count: int
    entry_point_count: int
    relationship_count: int
    by_layer: dict[str, int]              # layer -> modules, largest first
    by_language: dict[str, int]           # language -> modules, largest first
    by_relationship_type: dict[str, int]  # every type in RELATIONSHIP_TYPES, zero included
    most_imported: list[tuple[str, int]]  # top internal import targets
    external_packages: int                # distinct depends_on targets


# --------------------------------------------------------------------------- architecture intelligence
# Findings computed from the stored inventory (architecture_modules + module_relationships).


class ModuleConnectivity(BaseModel):
    """Internal import edges of one module."""

    module_name: str
    layer_name: str
    imported_by: int  # distinct internal modules importing it (fan-in)
    imports: int      # distinct internal modules it imports (fan-out)
    total: int        # imported_by + imports


class LayerViolation(BaseModel):
    """An internal import that goes against the layer dependency rules."""

    source_module: str
    source_layer: str
    target_module: str
    target_layer: str
    rule: str


class CircularDependency(BaseModel):
    """A set of modules that import one another directly or indirectly."""

    modules: list[str]  # sorted
    size: int


class OrphanedModule(BaseModel):
    """A code module with no internal import in either direction and no incoming reference."""

    module_name: str
    module_path: str
    language: str
    layer_name: str


class HealthCheck(BaseModel):
    """Pass/warn status of one health finding."""

    name: str
    count: int
    status: str  # 'pass' | 'warn'
    detail: str


class RepositoryHealth(BaseModel):
    """Architecture intelligence findings for one repository."""

    repository_id: int
    module_count: int
    import_count: int
    top_connected: list[ModuleConnectivity] = Field(default_factory=list)
    most_imported: list[ModuleConnectivity] = Field(default_factory=list)
    layer_violations: list[LayerViolation] = Field(default_factory=list)
    circular_dependencies: list[CircularDependency] = Field(default_factory=list)
    orphaned_modules: list[OrphanedModule] = Field(default_factory=list)
    checks: list[HealthCheck] = Field(default_factory=list)