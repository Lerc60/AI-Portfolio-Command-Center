"""AI Orchestrator model tests (v0.1)."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.orchestrator import __version__
from src.orchestrator.models import (
    AgentProfile, ApprovalTask, DecisionRecord, PromptPackage, RoutingRecommendation, TaskStatus, TaskType,
)


def test_task_types_match_the_brief() -> None:
    assert [t.value for t in TaskType] == ["Implementation", "Architecture", "Research", "Documentation",
                                           "Validation", "Roadmap", "Bug Fix", "Refactoring", "Unknown"]


def test_task_statuses_match_the_brief() -> None:
    assert [s.value for s in TaskStatus] == ["PENDING_APPROVAL", "APPROVED", "REJECTED", "ACTIVE", "COMPLETED",
                                             "ARCHIVED"]


def test_agent_profile() -> None:
    profile = AgentProfile(name="  Claude ", primary_role="Implementation", secondary_role=TaskType.ARCHITECTURE)
    assert profile.name == "Claude" and profile.primary_role is TaskType.IMPLEMENTATION
    assert profile.strengths == [] and profile.invocation_mode.startswith("Manual")
    with pytest.raises(ValidationError):
        AgentProfile(name=" ", primary_role=TaskType.RESEARCH)
    with pytest.raises(ValidationError):
        AgentProfile(name="X", primary_role="Cooking")


@pytest.mark.parametrize("confidence", [-0.1, 1.01])
def test_confidence_is_bounded(confidence: float) -> None:
    with pytest.raises(ValidationError):
        RoutingRecommendation(request="r", task_type=TaskType.UNKNOWN, recommended_agent="Claude",
                              confidence=confidence, reason="")


def test_approval_task_defaults_and_agent() -> None:
    task = ApprovalTask(task_id="T-0001", request="r", recommended_agent="Claude", confidence=0.5,
                        created_date="2026-12-08 19:00")
    assert task.status is TaskStatus.PENDING_APPROVAL and task.task_type is TaskType.UNKNOWN
    assert task.agent == "Claude"                              # the recommendation until a human assigns one
    assert task.model_copy(update={"assigned_agent": "Gemini"}).agent == "Gemini"


def test_decision_and_prompt_package() -> None:
    record = DecisionRecord(decision_id="D-0001", task_id="T-0001", decision="APPROVE", approver="andre",
                            date="2026-12-08 19:00", outcome="Approved for Claude")
    assert record.model_dump()["decision"] == "APPROVE"
    package = PromptPackage(task_id="T-0001", agent="Claude", task_type=TaskType.BUG_FIX, title="t", prompt="p")
    assert package.context_files == [] and package.attach_files == []


def test_version() -> None:
    assert __version__.startswith("0.1.")  # the exact pin lives in the newest release's tests
