"""Pydantic data models shared across agents, pages and storage."""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ProjectStatus(str, Enum):
    """Lifecycle state of a portfolio project."""

    PLANNED = "planned"
    ACTIVE = "active"
    ARCHIVED = "archived"


class Project(BaseModel):
    """A portfolio project / plugin."""

    id: int | None = None
    slug: str
    name: str
    description: str = ""
    status: ProjectStatus = ProjectStatus.PLANNED


class AgentResult(BaseModel):
    """Output of a single agent step."""

    agent: str
    output: str
    model: str = ""
    offline: bool = False
    duration_ms: int = 0


class AgentRun(BaseModel):
    """One execution of a multi-agent pipeline."""

    id: int | None = None
    pipeline: str
    topic: str
    status: str = "running"
    results: list[AgentResult] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=datetime.now)
    finished_at: datetime | None = None

    @property
    def final_output(self) -> str:
        """Output of the last successful step that produced content."""
        return self.results[-1].output if self.results else ""


class Report(BaseModel):
    """A generated report."""

    id: int | None = None
    title: str
    body: str
    format: str = "markdown"
    run_id: int | None = None
    file_path: str | None = None


class Document(BaseModel):
    """A document in the RAG knowledge hub."""

    id: int | None = None
    title: str
    content: str
    source: str = "upload"


class MCPServer(BaseModel):
    """A registered Model Context Protocol server."""

    id: int | None = None
    name: str
    transport: str = "stdio"  # stdio | http | sse
    endpoint: str
    description: str = ""
    enabled: bool = True


class MediaItem(BaseModel):
    """A movie or show tracked by the Plex Metadata Engine."""

    id: int | None = None
    title: str
    year: int | None = None
    media_type: str = "movie"
    metadata: dict[str, Any] = Field(default_factory=dict)
