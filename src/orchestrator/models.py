"""Typed records of the AI Orchestrator (v0.1, Phase 1 MVP).

Flow: request → ``TaskType`` (classifier) → ``RoutingRecommendation`` →
``ApprovalTask`` (governance, starts ``PENDING_APPROVAL``) → ``PromptPackage``
(prompt generator) → ``DecisionRecord`` for every human decision.
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, field_validator


class TaskType(str, Enum):
    """What kind of work a request asks for."""

    IMPLEMENTATION = "Implementation"
    ARCHITECTURE = "Architecture"
    RESEARCH = "Research"
    DOCUMENTATION = "Documentation"
    VALIDATION = "Validation"
    ROADMAP = "Roadmap"
    BUG_FIX = "Bug Fix"
    REFACTORING = "Refactoring"
    UNKNOWN = "Unknown"


class TaskStatus(str, Enum):
    """Governance states of a task. Only a human moves a task between them."""

    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    ARCHIVED = "ARCHIVED"


class AgentProfile(BaseModel):
    """One AI agent, as declared in ``docs/project/AGENTS.md`` → ``## Agent Profiles``."""

    name: str
    primary_role: TaskType
    secondary_role: TaskType | None = None
    strengths: list[str] = Field(default_factory=list)
    invocation_mode: str = "Manual: copy the prompt into the agent"
    context_sources: list[str] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _name_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Agent name must not be blank")
        return value.strip()


class RoutingRecommendation(BaseModel):
    """The classifier's suggestion for one request. A human still approves or overrides it."""

    request: str
    task_type: TaskType
    recommended_agent: str
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str
    matched_keywords: list[str] = Field(default_factory=list)
    suggested_context_files: list[str] = Field(default_factory=list)
    alternative_agents: list[str] = Field(default_factory=list)


class ApprovalTask(BaseModel):
    """A request waiting for, or past, human approval: one row of ``APPROVAL_QUEUE.md``."""

    task_id: str                    # T-0001
    request: str
    task_type: TaskType = TaskType.UNKNOWN
    recommended_agent: str
    assigned_agent: str = ""        # the agent the human chose; defaults to the recommendation
    confidence: float = Field(ge=0.0, le=1.0)
    reason: str = ""
    suggested_context_files: list[str] = Field(default_factory=list)
    status: TaskStatus = TaskStatus.PENDING_APPROVAL
    created_date: str
    started_date: str = ""          # set when the task moves to ACTIVE

    @property
    def agent(self) -> str:
        """The agent that will do the work: the human's choice, else the recommendation."""
        return self.assigned_agent or self.recommended_agent


class DecisionRecord(BaseModel):
    """One human decision: one row of ``DECISIONS.md``."""

    decision_id: str                # D-0001
    task_id: str
    decision: str                   # APPROVE | REJECT | ACTIVATE | COMPLETE | ARCHIVE
    approver: str
    date: str
    outcome: str


class ChatMessage(BaseModel):
    """One message of the shared room feed: one row of ``GROUP_CHAT.md`` (v0.1.1)."""

    timestamp: str
    sender: str                     # Andrew (the human), Claude, Gem, Chat or Lot
    target: str = ""                # @claude, @gem, @chat, @lot, @all, or empty when nobody is addressed
    task_id: str = ""               # the governance task the message belongs to, when there is one
    message: str


class PromptPackage(BaseModel):
    """A complete, ready-to-paste prompt for one agent and task."""

    task_id: str
    agent: str
    task_type: TaskType
    title: str
    prompt: str
    context_files: list[str] = Field(default_factory=list)  # project docs embedded in the prompt
    attach_files: list[str] = Field(default_factory=list)   # other suggested files to attach or open
    instructions: str = ""                                    # how to use the package by hand
