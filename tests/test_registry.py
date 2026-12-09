"""AI Orchestrator registry tests: agent profiles parsed from AGENTS.md."""
from __future__ import annotations

from pathlib import Path

import pytest

from core_kit.settings import PROJECT_ROOT
from src.orchestrator.models import TaskType
from src.orchestrator.registry import DEFAULT_PROFILES, AgentRegistry, RegistryError, parse_agent_profiles

PROFILES = """# Working on the project

## Ground rules
### Not an agent
- **Primary Role:** Research

## Agent Profiles

Intro text is ignored.

### Claude
- **Primary Role:** Implementation
- **Secondary Role:** Architecture
- **Strengths:** a; b ;c
- **Invocation Mode:** Manual: paste it
- **Context Sources:** docs/project/STATE.md, `docs/project/HANDOFF.md`

### Local Models
- primary role: bug fix
- Secondary Role: none
- Available Context Sources: docs/

## Later section
### Ignored
- **Primary Role:** Research
"""


def test_project_agents_file_declares_the_four_agents() -> None:
    registry = AgentRegistry.load(PROJECT_ROOT / "docs" / "project" / "AGENTS.md")
    assert registry.source.endswith("AGENTS.md")
    assert registry.names == ["Claude", "Gemini", "ChatGPT", "Copilot"]  # Local Models deactivated
    roles = {p.name: (p.primary_role, p.secondary_role) for p in registry.profiles}
    assert roles == {
        "Claude": (TaskType.IMPLEMENTATION, TaskType.ARCHITECTURE),
        "Gemini": (TaskType.RESEARCH, TaskType.ROADMAP),
        "ChatGPT": (TaskType.DOCUMENTATION, None),
        "Copilot": (TaskType.VALIDATION, TaskType.ARCHITECTURE),
    }
    # Bug Fix and Refactoring are listed by no agent, so they fall back to the default agent (Claude).
    for task_type in (TaskType.BUG_FIX, TaskType.REFACTORING):
        assert registry.for_role(task_type) == ([], [])


def test_parse_profiles_fields_and_section_bounds() -> None:
    claude, local = parse_agent_profiles(PROFILES)
    assert (claude.name, claude.primary_role, claude.secondary_role) == (
        "Claude", TaskType.IMPLEMENTATION, TaskType.ARCHITECTURE)
    assert claude.strengths == ["a", "b", "c"]
    assert claude.invocation_mode == "Manual: paste it"
    assert claude.context_sources == ["docs/project/STATE.md", "docs/project/HANDOFF.md"]
    # Field names are case-insensitive and bold is optional; "none" clears the secondary role.
    assert (local.name, local.primary_role, local.secondary_role) == ("Local Models", TaskType.BUG_FIX, None)
    assert local.context_sources == ["docs/"]
    assert local.invocation_mode.startswith("Manual")


def test_no_section_means_no_profiles() -> None:
    assert parse_agent_profiles("# Agents\n\n## Ground rules\n- be nice\n") == []


@pytest.mark.parametrize(("text", "message"), [
    ("## Agent Profiles\n### X\n- **Primary Role:** Cooking\n", "unknown Primary Role"),
    ("## Agent Profiles\n### X\n- **Secondary Role:** Research\n", "has no Primary Role"),
    ("## Agent Profiles\n### X\n- **Primary Role:** Research\n### x\n- **Primary Role:** Roadmap\n", "twice"),
])
def test_invalid_profiles(text: str, message: str) -> None:
    with pytest.raises(RegistryError, match=message):
        parse_agent_profiles(text)


def test_load_falls_back_to_defaults(tmp_path: Path) -> None:
    assert AgentRegistry.load(tmp_path / "missing.md").source == "defaults"
    (tmp_path / "AGENTS.md").write_text("# Conventions only\n", encoding="utf-8")
    registry = AgentRegistry.load(tmp_path / "AGENTS.md")
    assert registry.source == "defaults" and len(registry.profiles) == 5


def test_lookup_and_roles() -> None:
    registry = AgentRegistry(DEFAULT_PROFILES)
    assert registry.get("chatgpt").name == "ChatGPT"
    with pytest.raises(KeyError):
        registry.get("Grok")
    primary, secondary = registry.for_role(TaskType.ROADMAP)
    assert primary == [] and [p.name for p in secondary] == ["Gemini", "ChatGPT"]
    primary, _ = registry.for_role(TaskType.BUG_FIX)
    assert [p.name for p in primary] == ["Copilot"]
    with pytest.raises(RegistryError):
        AgentRegistry([])
