"""AI Orchestrator classifier tests: keyword classification, routing, confidence and context files."""
from __future__ import annotations

from pathlib import Path

import pytest

from src.orchestrator.classifier import (
    Classification, classify_request, generate_confidence_score, recommend_agent, suggest_context_files,
)
from src.orchestrator.models import AgentProfile, TaskType
from src.orchestrator.registry import DEFAULT_PROFILES, AgentRegistry

REGISTRY = AgentRegistry(DEFAULT_PROFILES)


@pytest.mark.parametrize(("request_text", "expected"), [
    ("Scanning fails with a traceback when I enter a repository name", TaskType.BUG_FIX),
    ("Implement a trend chart for the risk score", TaskType.IMPLEMENTATION),
    ("Research how CodeScene computes hotspots and compare it with ours", TaskType.RESEARCH),
    ("Write the README for the exporter", TaskType.DOCUMENTATION),
    ("Refactor repository_service to reduce coupling", TaskType.REFACTORING),
    ("Prioritize the backlog for the next sprint", TaskType.ROADMAP),
    ("Design the architecture for portfolio-wide analysis", TaskType.ARCHITECTURE),
    ("Verify the exports and run the tests", TaskType.VALIDATION),
    ("hello there", TaskType.UNKNOWN),
    ("", TaskType.UNKNOWN),
])
def test_classify_request(request_text: str, expected: TaskType) -> None:
    assert classify_request(request_text).task_type == expected


def test_keywords_match_whole_words_only() -> None:
    assert classify_request("update the fixture prefix in the contest").task_type == TaskType.UNKNOWN
    assert classify_request("FIX the Crash").matched_keywords == ["fix", "crash"]
    assert classify_request("reduce_coupling here").matched_keywords == ["reduce coupling"]  # phrases span _ and -


def test_scores_and_tie_break() -> None:
    result = classify_request("fix the bug and add a test")
    assert result.scores == {"Bug Fix": 2, "Validation": 1, "Implementation": 1}
    # One keyword each: the more specific kind of work wins (Bug Fix before Implementation).
    assert classify_request("add a fix").task_type == TaskType.BUG_FIX
    assert classify_request("document the plan").task_type == TaskType.ROADMAP
    assert classify_request("next sprint").scores == {"Roadmap": 2, "Implementation": 1}  # a phrase counts double


def test_hook_is_only_a_fallback() -> None:
    calls = []

    def hook(text: str) -> TaskType:
        calls.append(text)
        return TaskType.RESEARCH

    assert classify_request("fix it", hook).task_type == TaskType.BUG_FIX and calls == []
    hooked = classify_request("hello there", hook)
    assert (hooked.task_type, hooked.source) == (TaskType.RESEARCH, "hook")
    assert classify_request("hello", lambda _: None).task_type == TaskType.UNKNOWN


@pytest.mark.parametrize(("scores", "role", "expected"), [
    ({"Bug Fix": 1}, "primary", 0.60),                       # 0.45 + 0.10 + 0.05
    ({"Bug Fix": 3}, "primary", 0.90),                       # 0.45 + 0.30 + 0.15
    ({"Bug Fix": 5}, "primary", 0.90),                       # both terms cap at 3
    ({"Bug Fix": 2, "Validation": 2}, "primary", 0.65),      # a tie gives no lead bonus
    ({"Bug Fix": 3}, "secondary", 0.81),
    ({"Bug Fix": 3}, "fallback", 0.68),
])
def test_confidence_score(scores: dict, role: str, expected: float) -> None:
    classification = Classification(task_type=TaskType.BUG_FIX, scores=scores)
    assert generate_confidence_score(classification, role) == expected


def test_unknown_and_hook_confidence() -> None:
    assert generate_confidence_score(Classification(task_type=TaskType.UNKNOWN)) == 0.20
    assert generate_confidence_score(Classification(task_type=TaskType.RESEARCH, source="hook")) == 0.60


def test_recommend_agent_by_role() -> None:
    bug = recommend_agent("the scanner crashes", REGISTRY)
    assert (bug.task_type, bug.recommended_agent, bug.confidence) == (TaskType.BUG_FIX, "Copilot", 0.60)
    assert "primary role is Bug Fix" in bug.reason and "'crashes'" in bug.reason
    roadmap = recommend_agent("update the roadmap", REGISTRY)
    assert (roadmap.recommended_agent, roadmap.confidence) == ("Gemini", 0.54)  # secondary role
    assert roadmap.alternative_agents == ["ChatGPT"]
    unknown = recommend_agent("hello there", REGISTRY)
    assert (unknown.task_type, unknown.recommended_agent, unknown.confidence) == (TaskType.UNKNOWN, "Claude", 0.20)
    assert "default agent" in unknown.reason


def test_fallback_when_default_agent_is_not_registered() -> None:
    registry = AgentRegistry([AgentProfile(name="Solo", primary_role=TaskType.RESEARCH)])
    assert recommend_agent("fix the crash", registry, default_agent="Claude").recommended_agent == "Solo"


def test_empty_request_is_rejected() -> None:
    with pytest.raises(ValueError):
        recommend_agent("   ", REGISTRY)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for relative in ("docs/project/STATE.md", "docs/project/HANDOFF.md", "docs/project/CURRENT_SPRINT.md",
                     "docs/project/AGENTS.md", "docs/architecture/ARCHITECTURE_VISION.md", "docs/research/a.md",
                     "docs/research/b.md", "docs/integration/HOTSPOT_ANALYZER_v0.6.0.md",
                     "projects/mcp_auditor/hotspot_analyzer.py", "projects/mcp_auditor/repository_service.py",
                     "projects/mcp_auditor/__init__.py", "streamlit_pages/orchestrator.py"):
        (tmp_path / relative).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / relative).write_text("x", encoding="utf-8")
    return tmp_path


CORE = ["docs/project/STATE.md", "docs/project/HANDOFF.md", "docs/project/CURRENT_SPRINT.md"]


def test_context_files_by_type(project: Path) -> None:
    assert suggest_context_files(TaskType.UNKNOWN, "", project) == CORE
    assert suggest_context_files(TaskType.ARCHITECTURE, "", project) == [
        *CORE, "docs/architecture/ARCHITECTURE_VISION.md", "docs/project/AGENTS.md"]  # missing SPEC is skipped
    assert suggest_context_files(TaskType.RESEARCH, "", project) == [*CORE, "docs/research/a.md", "docs/research/b.md"]


def test_context_files_named_in_the_request(project: Path) -> None:
    hotspot = suggest_context_files(TaskType.RESEARCH, "how do other tools rank hotspots?", project)
    assert hotspot[-2:] == ["docs/integration/HOTSPOT_ANALYZER_v0.6.0.md", "projects/mcp_auditor/hotspot_analyzer.py"]
    named = suggest_context_files(TaskType.REFACTORING, "split repository_service.py", project)
    assert named[-1] == "projects/mcp_auditor/repository_service.py"
    # Generic words ("repository", "service", "init") alone never pull files in.
    generic = suggest_context_files(TaskType.BUG_FIX, "the repository service init is broken", project)
    assert generic == [*CORE, "docs/project/AGENTS.md"]
    assert suggest_context_files(TaskType.RESEARCH, "hotspot", project, limit=2) == CORE[:2]
