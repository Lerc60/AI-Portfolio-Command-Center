"""Typed records for the Hotspot Analyzer (MCP Auditor Sprint 5, v0.6.0).

``CouplingMetric``, ``Hotspot`` and ``RepositoryRisk`` map one-to-one to rows
of the ``coupling_metrics``, ``hotspots`` and ``repository_risk`` tables.
``HotspotAnalysis`` bundles one run's results and derived rankings.
"""
from __future__ import annotations

from pydantic import BaseModel, Field

from projects.mcp_auditor.intelligence_models import DependencyHub

# Hotspot risk levels, lowest first.
LOW = "LOW"
MEDIUM = "MEDIUM"
HIGH = "HIGH"
CRITICAL = "CRITICAL"
HOTSPOT_RISK_LEVELS: tuple[str, ...] = (LOW, MEDIUM, HIGH, CRITICAL)

REPORT_FILE_NAME = "hotspot_report.md"


class CouplingMetric(BaseModel):
    """Relationship counts of one repository module: one ``coupling_metrics`` row.

    Counts every stored relationship row (imports, depends_on, references), the
    same as the Architecture Intelligence module scores.
    """

    repository_id: int
    module_name: str
    incoming_relationships: int
    outgoing_relationships: int
    importance_score: float  # incoming + outgoing


class Hotspot(BaseModel):
    """Coupling metrics and hotspot score of one module: one ``hotspots`` row.

    * ``afferent_coupling`` (Ca): distinct repository modules that depend on it.
    * ``efferent_coupling`` (Ce): distinct repository modules it depends on.
    * ``instability``: Ce / (Ca + Ce); 0.0 when the module has no coupling.
    * ``hotspot_score``: raw score normalised to 0-100 (the repository's top module is 100).
    """

    repository_id: int
    module_name: str
    layer_name: str = ""
    hotspot_score: float
    raw_score: float = 0.0
    risk_level: str
    afferent_coupling: int
    efferent_coupling: int
    instability: float
    importance_score: float = 0.0


class RepositoryRisk(BaseModel):
    """Overall risk of a repository: one ``repository_risk`` row (risk level derived)."""

    repository_id: int
    overall_risk_score: float  # mean hotspot score of the top refactoring targets
    risk_level: str
    top_hotspot: str = ""
    created_at: str | None = None


class HotspotAnalysis(BaseModel):
    """Everything one hotspot analysis run computed for a repository."""

    repository_id: int
    coupling_metrics: list[CouplingMetric] = Field(default_factory=list)
    hotspots: list[Hotspot] = Field(default_factory=list)            # every analysed module, highest first
    refactoring_targets: list[Hotspot] = Field(default_factory=list)  # recommended review order
    highest_risk: list[Hotspot] = Field(default_factory=list)         # every CRITICAL and HIGH module
    most_stable: list[Hotspot] = Field(default_factory=list)
    most_unstable: list[Hotspot] = Field(default_factory=list)
    dependency_hubs: list[DependencyHub] = Field(default_factory=list)
    risk_distribution: dict[str, int] = Field(default_factory=dict)  # every level, zero included
    repository_risk: RepositoryRisk
