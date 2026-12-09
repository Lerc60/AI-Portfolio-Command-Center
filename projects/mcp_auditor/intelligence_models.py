"""Typed records for Architecture Intelligence (MCP Auditor Sprint 4, v0.5.0).

``ModuleScore`` and ``ArchitectureInsight`` map one-to-one to rows of the
``module_scores`` and ``architecture_insights`` tables. The other models are
computed views over a repository's stored inventory.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from projects.mcp_auditor.architecture_models import OrphanedModule

# Risk levels of a dependency hub, lowest first.
LOW = "LOW"
MEDIUM = "MEDIUM"
HIGH = "HIGH"
RISK_LEVELS: tuple[str, ...] = (LOW, MEDIUM, HIGH)

# Severity of an insight: INFO plus the risk levels.
INFO = "INFO"
SEVERITIES: tuple[str, ...] = (INFO, *RISK_LEVELS)

# Insight types written to architecture_insights.insight_type.
REPOSITORY_HEALTH = "repository_health"
TOP_MODULE = "top_module"
MOST_REFERENCED = "most_referenced"
DEPENDENCY_HUB = "dependency_hub"
ORPHANED_MODULE = "orphaned_module"
INSIGHT_TYPES: tuple[str, ...] = (REPOSITORY_HEALTH, TOP_MODULE, MOST_REFERENCED, DEPENDENCY_HUB, ORPHANED_MODULE)


class ModuleScore(BaseModel):
    """Importance of one repository module: one ``module_scores`` row.

    ``importance_score = inbound_relationships + outbound_relationships``,
    counted over every stored relationship row (imports, depends_on, references).
    """

    repository_id: int
    module_name: str
    layer_name: str = ""
    importance_score: float
    inbound_relationships: int
    outbound_relationships: int


class ReferencedModule(BaseModel):
    """A relationship target ranked by how many relationships point at it."""

    module_name: str
    inbound_relationships: int
    is_external: bool   # an external package (a depends_on target), not a repository module
    layer_name: str = ""  # empty for external packages


class DependencyHub(BaseModel):
    """A repository module with an unusually high number of inbound relationships."""

    module_name: str
    layer_name: str
    inbound_relationships: int
    z_score: float      # standard deviations above the mean inbound count of all modules
    risk_level: str     # LOW | MEDIUM | HIGH


class HealthDeduction(BaseModel):
    """Points one factor took off the Architecture Health Score."""

    factor: str
    count: int
    points: float
    detail: str


class ArchitectureHealthScore(BaseModel):
    """Deterministic 0-100 Architecture Health Score with its deductions."""

    repository_id: int
    score: float
    grade: str  # A | B | C | D | F
    deductions: list[HealthDeduction] = Field(default_factory=list)


class ArchitectureInsight(BaseModel):
    """One finding worth attention: one ``architecture_insights`` row."""

    repository_id: int
    insight_type: str
    title: str
    description: str
    score: float
    severity: str = INFO  # INFO | LOW | MEDIUM | HIGH
    created_at: str | None = None


class ArchitectureIntelligenceResult(BaseModel):
    """Everything one intelligence run computed for a repository."""

    repository_id: int
    module_scores: list[ModuleScore] = Field(default_factory=list)
    top_modules: list[ModuleScore] = Field(default_factory=list)
    most_referenced: list[ReferencedModule] = Field(default_factory=list)
    dependency_hubs: list[DependencyHub] = Field(default_factory=list)
    orphaned_modules: list[OrphanedModule] = Field(default_factory=list)
    health: ArchitectureHealthScore
    insights: list[ArchitectureInsight] = Field(default_factory=list)
