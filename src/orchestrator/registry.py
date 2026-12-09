"""Agent registry: the agents the orchestrator can recommend, parsed from ``docs/project/AGENTS.md``.

``AGENTS.md`` holds a ``## Agent Profiles`` section with one ``### <Name>``
block per agent and one bullet per field::

    ### Claude
    - **Primary Role:** Implementation
    - **Secondary Role:** Architecture
    - **Strengths:** multi-file implementation; careful reasoning
    - **Invocation Mode:** Manual: paste the prompt into Claude
    - **Context Sources:** docs/project/STATE.md, docs/project/HANDOFF.md

Roles are task types (see :class:`TaskType`). Strengths are separated by
``;``, context sources by ``,``. Field names are case-insensitive, and the
bold markers are optional. When the file or the section is missing, the
built-in :data:`DEFAULT_PROFILES` are used. The rest of ``AGENTS.md`` is
ignored.
"""
from __future__ import annotations

import re
from pathlib import Path

from src.orchestrator.models import AgentProfile, TaskType

SECTION = "agent profiles"
FIELD_LINE = re.compile(r"^\s*[-*]\s*(?:\*\*)?(?P<field>[A-Za-z ]+?)(?:\*\*)?\s*:\s*(?:\*\*)?\s*(?P<value>.*)$")
FIELDS = {
    "primary role": "primary_role", "secondary role": "secondary_role", "strengths": "strengths",
    "invocation mode": "invocation_mode", "context sources": "context_sources",
    "available context sources": "context_sources",
}
CORE_CONTEXT = ["docs/project/STATE.md", "docs/project/HANDOFF.md", "docs/project/CURRENT_SPRINT.md"]

DEFAULT_PROFILES: tuple[AgentProfile, ...] = (
    AgentProfile(name="Claude", primary_role=TaskType.IMPLEMENTATION, secondary_role=TaskType.ARCHITECTURE,
                 strengths=["multi-file implementation", "architecture reasoning", "long-context code review"],
                 invocation_mode="Manual: paste the prompt into Claude (app or Claude Code)",
                 context_sources=[*CORE_CONTEXT, "docs/project/AGENTS.md", "repository files"]),
    AgentProfile(name="Gemini", primary_role=TaskType.RESEARCH, secondary_role=TaskType.ROADMAP,
                 strengths=["broad research", "comparing options", "very long context"],
                 invocation_mode="Manual: paste the prompt into Gemini",
                 context_sources=[*CORE_CONTEXT, "docs/research/"]),
    AgentProfile(name="ChatGPT", primary_role=TaskType.DOCUMENTATION, secondary_role=TaskType.ROADMAP,
                 strengths=["clear writing", "summaries", "planning documents"],
                 invocation_mode="Manual: paste the prompt into ChatGPT",
                 context_sources=[*CORE_CONTEXT, "docs/"]),
    AgentProfile(name="Copilot", primary_role=TaskType.BUG_FIX, secondary_role=TaskType.REFACTORING,
                 strengths=["in-editor fixes", "small refactors", "working in open files"],
                 invocation_mode="Manual: paste the prompt into Copilot Chat in VS Code",
                 context_sources=["open editor files", "docs/project/AGENTS.md"]),
    AgentProfile(name="Local Models", primary_role=TaskType.VALIDATION, secondary_role=TaskType.REFACTORING,
                 strengths=["private, offline review", "checklists and quick checks", "no data leaves the machine"],
                 invocation_mode="Manual: paste the prompt into LM Studio or Ollama (no execution in v0.1)",
                 context_sources=CORE_CONTEXT),
)


class RegistryError(ValueError):
    """``AGENTS.md`` has an agent profile that cannot be read."""


def _task_type(text: str, agent: str, field: str) -> TaskType:
    wanted = text.strip().strip(".").casefold()
    for task_type in TaskType:
        if task_type.value.casefold() == wanted or task_type.name.casefold() == wanted.replace(" ", "_"):
            return task_type
    raise RegistryError(f"AGENTS.md: {agent} has an unknown {field} {text!r}; "
                        f"use one of {', '.join(t.value for t in TaskType)}")


def _section(text: str) -> str | None:
    """The text of the ``## Agent Profiles`` section, without its heading, or None."""
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines)
                  if line.startswith("## ") and line[3:].strip().casefold() == SECTION), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return "\n".join(lines[start + 1:end])


def parse_agent_profiles(text: str) -> list[AgentProfile]:
    """Agent profiles from the text of ``AGENTS.md``; empty when there is no ``## Agent Profiles`` section."""
    section = _section(text)
    if section is None:
        return []
    profiles: list[AgentProfile] = []
    blocks = re.split(r"^### +", section, flags=re.MULTILINE)[1:]
    for block in blocks:
        name, _, body = block.partition("\n")
        name = name.strip()
        values: dict[str, str] = {}
        for line in body.splitlines():
            match = FIELD_LINE.match(line)
            if match and match["field"].strip().casefold() in FIELDS:
                values[FIELDS[match["field"].strip().casefold()]] = match["value"].strip().rstrip("*").strip()
        if "primary_role" not in values:
            raise RegistryError(f"AGENTS.md: agent {name!r} has no Primary Role")
        secondary = values.get("secondary_role", "")
        profiles.append(AgentProfile(
            name=name,
            primary_role=_task_type(values["primary_role"], name, "Primary Role"),
            secondary_role=_task_type(secondary, name, "Secondary Role")
            if secondary and secondary.casefold() not in ("none", "-") else None,
            strengths=[s.strip() for s in values.get("strengths", "").split(";") if s.strip()],
            invocation_mode=values.get("invocation_mode") or AgentProfile.model_fields["invocation_mode"].default,
            context_sources=[s.strip().strip("`") for s in values.get("context_sources", "").split(",") if s.strip()],
        ))
    names = [p.name.casefold() for p in profiles]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise RegistryError(f"AGENTS.md: agents declared twice: {', '.join(duplicates)}")
    return profiles


class AgentRegistry:
    """The agents the orchestrator may recommend, in declaration order."""

    def __init__(self, profiles: list[AgentProfile] | tuple[AgentProfile, ...], source: str = "defaults") -> None:
        if not profiles:
            raise RegistryError("The agent registry needs at least one agent")
        self.profiles = list(profiles)
        self.source = source  # the AGENTS.md path, or "defaults"

    @classmethod
    def load(cls, agents_file: str | Path) -> AgentRegistry:
        """Parse ``AGENTS.md``; fall back to :data:`DEFAULT_PROFILES` when it has no agent profiles."""
        path = Path(agents_file)
        profiles = parse_agent_profiles(path.read_text(encoding="utf-8")) if path.exists() else []
        return cls(profiles, str(path)) if profiles else cls(DEFAULT_PROFILES)

    @property
    def names(self) -> list[str]:
        return [p.name for p in self.profiles]

    def get(self, name: str) -> AgentProfile:
        """The profile with this name (case-insensitive)."""
        for profile in self.profiles:
            if profile.name.casefold() == name.strip().casefold():
                return profile
        raise KeyError(f"Unknown agent {name!r}; known agents: {', '.join(self.names)}")

    def for_role(self, task_type: TaskType) -> tuple[list[AgentProfile], list[AgentProfile]]:
        """(agents with this primary role, agents with this secondary role), in declaration order."""
        return ([p for p in self.profiles if p.primary_role == task_type],
                [p for p in self.profiles if p.secondary_role == task_type])
