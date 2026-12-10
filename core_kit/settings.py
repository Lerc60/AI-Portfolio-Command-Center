"""Application settings.

Settings are loaded from ``config.yaml`` and then overridden by environment
variables (optionally read from a ``.env`` file). The result is a validated
pydantic model, cached for the life of the process.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class AppConfig(BaseModel):
    """General application metadata."""

    name: str = "AI Portfolio Command Center"
    version: str = "0.9.0"
    environment: str = "development"


class ProviderConfig(BaseModel):
    """Connection details for one local model server."""

    base_url: str
    default_model: str = ""


class LLMConfig(BaseModel):
    """Local text-model settings. ``provider`` picks which server agents use."""

    provider: Literal["ollama", "lmstudio"] = "ollama"
    temperature: float = 0.2
    timeout_seconds: int = 180
    offline_fallback: bool = True
    ollama: ProviderConfig = Field(
        default_factory=lambda: ProviderConfig(
            base_url="http://localhost:11434", default_model="llama3.1:8b"
        )
    )
    lmstudio: ProviderConfig = Field(
        default_factory=lambda: ProviderConfig(base_url="http://localhost:1234/v1")
    )

    @property
    def active(self) -> ProviderConfig:
        """Settings of the currently selected provider."""
        return getattr(self, self.provider)

    @property
    def base_url(self) -> str:
        """Base URL of the active provider."""
        return self.active.base_url

    @property
    def default_model(self) -> str:
        """Default model of the active provider ('' = first model the server offers)."""
        return self.active.default_model


class ComfyUIConfig(BaseModel):
    """Local ComfyUI server used by the Image Studio."""

    enabled: bool = True
    base_url: str = "http://127.0.0.1:8188"
    default_checkpoint: str = ""
    timeout_seconds: int = 300
    width: int = 1024
    height: int = 1024
    steps: int = 25
    cfg: float = 7.0
    sampler: str = "euler"
    scheduler: str = "normal"
    negative_prompt: str = "blurry, low quality, watermark, text"


class DatabaseConfig(BaseModel):
    """SQLite database locations."""

    path: str = "database/app.db"
    schema_path: str = "database/schema.sql"
    migrations_dir: str = "database/migrations"
    backup_dir: str = "database/backups"


class LoggingConfig(BaseModel):
    """Log file settings."""

    level: str = "INFO"
    directory: str = "logs"
    max_bytes: int = 5_000_000
    backup_count: int = 3


class PathsConfig(BaseModel):
    """Well-known project folders."""

    outputs: str = "outputs"
    prompts: str = "prompts"


class MCPConfig(BaseModel):
    """Model Context Protocol settings."""

    enabled: bool = True
    audit_timeout_seconds: float = 3
    servers: list[dict[str, Any]] = Field(default_factory=list)


class RepositoryScannerConfig(BaseModel):
    """MCP Auditor Repository Scanner settings."""

    # Extra folders where a bare repository name (e.g. "flask") is looked up.
    # The folder holding this application is always searched after these.
    search_roots: list[str] = Field(default_factory=list)


class HubRiskConfig(BaseModel):
    """Dependency-hub detection: z-score of a module's inbound relationships.

    A module is a hub when it has at least ``min_inbound`` inbound relationships
    and its inbound count is at least ``low_z`` standard deviations above the
    repository mean. The z-score then sets the risk level.
    """

    min_inbound: int = 3
    low_z: float = 1.0
    medium_z: float = 2.0
    high_z: float = 3.0


class HealthWeightsConfig(BaseModel):
    """Points the Architecture Health Score (out of 100) deducts, and each factor's cap."""

    hub_high: float = 5
    hub_medium: float = 3
    hub_low: float = 1
    hub_cap: float = 20
    orphan_per_percent: float = 1      # per percent of code modules that are orphaned
    orphan_cap: float = 20
    per_cycle: float = 10
    cycle_cap: float = 25
    per_layer_violation: float = 3
    layer_violation_cap: float = 20


class ArchitectureIntelligenceConfig(BaseModel):
    """Deterministic thresholds of the MCP Auditor's Architecture Intelligence engine."""

    top_limit: int = 10
    hubs: HubRiskConfig = Field(default_factory=HubRiskConfig)
    health_weights: HealthWeightsConfig = Field(default_factory=HealthWeightsConfig)
    # Lowest score for each grade, best first; anything below the last is F.
    grade_thresholds: dict[str, float] = Field(
        default_factory=lambda: {"A": 90, "B": 80, "C": 70, "D": 60}
    )


class HotspotWeightsConfig(BaseModel):
    """Weights of the raw hotspot score (Sprint 5 brief)."""

    importance: float = 0.40
    instability: float = 30
    efferent: float = 0.20
    afferent: float = 0.10


class HotspotConfig(BaseModel):
    """Deterministic thresholds of the MCP Auditor Hotspot Analyzer.

    raw = importance*w.importance + instability*w.instability*damping + Ce*w.efferent + Ca*w.afferent
    where damping = Ca / (Ca + 1) when ``weight_instability_by_dependents`` is on (default),
    else 1 (the brief's literal formula). Scores are normalised to the repository's top raw score.
    """

    top_limit: int = 10
    weights: HotspotWeightsConfig = Field(default_factory=HotspotWeightsConfig)
    weight_instability_by_dependents: bool = True
    include_external_efferent: bool = False   # count depends_on packages in Ce
    exclude_layers: list[str] = Field(default_factory=lambda: ["Tests"])
    code_only: bool = True                    # only Python / JavaScript / TypeScript / React modules
    # Highest score of each risk level; anything above the last is CRITICAL.
    risk_thresholds: dict[str, float] = Field(
        default_factory=lambda: {"LOW": 25, "MEDIUM": 50, "HIGH": 75}
    )


class ExportsConfig(BaseModel):
    """MCP Auditor Report Exporter (Markdown, JSON, Mermaid)."""

    subdirectory: str = "exports"   # under paths.outputs; one <id>-<repository-slug> folder per repository
    hotspot_graph_limit: int = 10   # refactoring targets drawn in hotspots.mmd


class OrchestratorConfig(BaseModel):
    """AI Orchestrator v0.1: human-governed routing of tasks to AI agents (no execution)."""

    docs_dir: str = "docs/project"        # AGENTS.md, STATE.md, … and the three governance files
    default_agent: str = "Claude"         # used when no agent lists the task type as a role
    default_approver: str = ""            # pre-filled approver name on the Orchestrator page
    context_file_limit: int = 8           # suggested context files per request
    prompt_char_limit: int = 12_000       # characters of each embedded project doc
    # v0.1.1 group chat
    group_chat_file: str = "GROUP_CHAT.md"   # in docs_dir: the shared room feed
    room_context_messages: int = Field(default=6, ge=1, le=20)  # recent messages injected into prompt packets
    log_chat_dispatches: bool = True      # record each human dispatch in APPROVAL_QUEUE.md / DECISIONS.md


class Settings(BaseModel):
    """Root settings object."""

    app: AppConfig = Field(default_factory=AppConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    comfyui: ComfyUIConfig = Field(default_factory=ComfyUIConfig)
    database: DatabaseConfig = Field(default_factory=DatabaseConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    paths: PathsConfig = Field(default_factory=PathsConfig)
    mcp: MCPConfig = Field(default_factory=MCPConfig)
    repository_scanner: RepositoryScannerConfig = Field(default_factory=RepositoryScannerConfig)
    architecture_intelligence: ArchitectureIntelligenceConfig = Field(
        default_factory=ArchitectureIntelligenceConfig
    )
    hotspots: HotspotConfig = Field(default_factory=HotspotConfig)
    exports: ExportsConfig = Field(default_factory=ExportsConfig)
    orchestrator: OrchestratorConfig = Field(default_factory=OrchestratorConfig)
    features: dict[str, bool] = Field(default_factory=dict)

    def resolve(self, relative: str | Path) -> Path:
        """Return an absolute path; relative paths resolve from the project root."""
        path = Path(relative)
        return path if path.is_absolute() else PROJECT_ROOT / path


# environment variable -> path of keys inside the config
ENV_OVERRIDES: dict[str, tuple[str, ...]] = {
    "APP_ENV": ("app", "environment"),
    "LOG_LEVEL": ("logging", "level"),
    "APP_DB_PATH": ("database", "path"),
    "LLM_PROVIDER": ("llm", "provider"),
    "OLLAMA_BASE_URL": ("llm", "ollama", "base_url"),
    "OLLAMA_MODEL": ("llm", "ollama", "default_model"),
    "LMSTUDIO_BASE_URL": ("llm", "lmstudio", "base_url"),
    "LMSTUDIO_MODEL": ("llm", "lmstudio", "default_model"),
    "COMFYUI_URL": ("comfyui", "base_url"),
    "COMFYUI_CHECKPOINT": ("comfyui", "default_checkpoint"),
}


def _apply_env_overrides(data: dict[str, Any]) -> dict[str, Any]:
    for env_name, keys in ENV_OVERRIDES.items():
        value = os.getenv(env_name)
        if not value:
            continue
        node = data
        for key in keys[:-1]:
            if not isinstance(node.get(key), dict):
                node[key] = {}
            node = node[key]
        node[keys[-1]] = value
    return data


@lru_cache(maxsize=4)
def get_settings(config_path: str | None = None) -> Settings:
    """Load, validate and cache the application settings."""
    load_dotenv(PROJECT_ROOT / ".env")
    path = Path(config_path) if config_path else PROJECT_ROOT / "config.yaml"
    data: dict[str, Any] = {}
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Settings.model_validate(_apply_env_overrides(data))
