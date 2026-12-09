"""AI Orchestrator prompt generator tests: complete prompt packages per agent."""
from __future__ import annotations

from pathlib import Path

import pytest

from src.orchestrator.models import ApprovalTask, TaskStatus, TaskType
from src.orchestrator.prompt_generator import (
    DELIVERABLES, generate_chatgpt_prompt, generate_claude_prompt, generate_copilot_prompt, generate_gemini_prompt,
    generate_local_prompt, generate_prompt,
)


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    (tmp_path / "STATE.md").write_text("STATE: version v0.7.0", encoding="utf-8")
    (tmp_path / "HANDOFF.md").write_text("HANDOFF: read AGENTS.md first", encoding="utf-8")
    (tmp_path / "CURRENT_SPRINT.md").write_text("SPRINT: Orchestrator v0.1", encoding="utf-8")
    return tmp_path


def _task(status: TaskStatus = TaskStatus.APPROVED, agent: str = "Claude",
          task_type: TaskType = TaskType.BUG_FIX) -> ApprovalTask:
    return ApprovalTask(
        task_id="T-0007", request="Scanning by name fails", task_type=task_type, recommended_agent="Claude",
        assigned_agent=agent, confidence=0.6, reason="matched 'fails'", status=status,
        suggested_context_files=["docs/project/STATE.md", "docs/project/HANDOFF.md",
                                 "projects/mcp_auditor/repository_scanner.py"],
        created_date="2026-12-08 19:00",
    )


def test_claude_prompt_package(docs: Path) -> None:
    package = generate_claude_prompt(_task(), docs)
    prompt = package.prompt
    for tag in ("<project_state>", "<handoff>", "<current_sprint>", '<task id="T-0007" type="Bug Fix">',
                "<governance>", "<files_to_read>", "<rules>", "<deliverable>"):
        assert tag in prompt
    assert "STATE: version v0.7.0" in prompt and "HANDOFF: read AGENTS.md first" in prompt
    assert "SPRINT: Orchestrator v0.1" in prompt and "Scanning by name fails" in prompt
    assert DELIVERABLES[TaskType.BUG_FIX] in prompt
    assert "Approved by a human (status APPROVED)" in prompt
    assert package.title == "T-0007 · Bug Fix · Claude"
    assert package.context_files == ["docs/project/STATE.md", "docs/project/HANDOFF.md",
                                     "docs/project/CURRENT_SPRINT.md"]
    assert package.attach_files == ["projects/mcp_auditor/repository_scanner.py"]  # core docs are embedded instead
    assert "- projects/mcp_auditor/repository_scanner.py" in prompt


@pytest.mark.parametrize(("generator", "agent", "extra"), [
    (generate_gemini_prompt, "Gemini", "Cite a source"),
    (generate_chatgpt_prompt, "ChatGPT", None),
])
def test_markdown_prompts(docs: Path, generator, agent: str, extra: str | None) -> None:
    package = generator(_task(agent=agent), docs)
    for heading in ("## Role", "## Governance", "## Task", "## Expected output", "## Rules", "## Files to read",
                    "## Context: STATE.md", "## Context: HANDOFF.md", "## Context: CURRENT_SPRINT.md"):
        assert heading in package.prompt
    assert package.prompt.startswith(f"# Task T-0007 (Bug Fix) for {agent}")
    assert package.agent == agent
    assert (extra in package.prompt) if extra else ("Cite a source" not in package.prompt)


def test_copilot_prompt_references_files_instead_of_embedding(docs: Path) -> None:
    package = generate_copilot_prompt(_task(agent="Copilot"), docs)
    assert package.prompt.startswith("#file:docs/project/STATE.md #file:docs/project/HANDOFF.md "
                                     "#file:docs/project/CURRENT_SPRINT.md #file:projects/mcp_auditor/repository_scanner.py")
    assert "STATE: version" not in package.prompt and package.context_files == []
    assert "Task T-0007 (Bug Fix): Scanning by name fails" in package.prompt


def test_local_prompt_trims_documents(docs: Path) -> None:
    (docs / "STATE.md").write_text("x" * 5000, encoding="utf-8")
    package = generate_local_prompt(_task(agent="Local Models"), docs)
    assert "[… trimmed to 3,000 characters]" in package.prompt
    assert "HANDOFF" not in package.prompt and package.agent == "Local Models"
    assert "never runs local models" in package.instructions


def test_unapproved_tasks_get_a_preview_warning(docs: Path) -> None:
    for status in (TaskStatus.PENDING_APPROVAL, TaskStatus.REJECTED):
        prompt = generate_claude_prompt(_task(status), docs).prompt
        assert f"Status {status.value}: this prompt is a preview" in prompt
    assert "Approved by a human (status ACTIVE)" in generate_claude_prompt(_task(TaskStatus.ACTIVE), docs).prompt


def test_every_task_type_has_a_deliverable(docs: Path) -> None:
    for task_type in TaskType:
        assert DELIVERABLES[task_type] in generate_chatgpt_prompt(_task(task_type=task_type), docs).prompt


def test_missing_documents_and_char_limit(tmp_path: Path, docs: Path) -> None:
    assert "(STATE.md not found)" in generate_claude_prompt(_task(), tmp_path / "nowhere").prompt
    (docs / "HANDOFF.md").write_text("y" * 50, encoding="utf-8")
    assert "[… trimmed to 10 characters]" in generate_claude_prompt(_task(), docs, char_limit=10).prompt


def test_generate_prompt_dispatches_by_agent(docs: Path) -> None:
    assert generate_prompt(_task(agent="copilot"), docs).agent == "Copilot"
    assert generate_prompt(_task(agent="Claude"), docs, agent="Gemini").agent == "Gemini"
    assert generate_prompt(_task(agent="Local Models"), docs).agent == "Local Models"
    other = generate_prompt(_task(agent="Mistral"), docs)
    assert other.agent == "Mistral" and other.prompt.startswith("# Task T-0007 (Bug Fix) for Mistral")
    assert "You are Mistral" in other.prompt


def test_prompts_end_with_one_newline(docs: Path) -> None:
    for agent in ("Claude", "Gemini", "ChatGPT", "Copilot", "Local Models"):
        prompt = generate_prompt(_task(agent=agent), docs).prompt
        assert prompt.endswith("\n") and not prompt.endswith("\n\n")
