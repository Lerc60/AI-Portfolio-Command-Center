"""Prompt packages: ready-to-paste prompts built from the project docs and a task.

Every package embeds ``STATE.md``, ``HANDOFF.md`` and ``CURRENT_SPRINT.md``
(``docs/project/``), states the task and its governance status, lists the
suggested files, and sets the rules (stay in scope, no unapproved work). Each
agent gets the layout it handles best:

* Claude: XML-tagged sections.
* Gemini / ChatGPT: Markdown sections (Gemini is also asked to cite sources).
* Copilot: short, with ``#file:`` references instead of embedded documents.
* Local models: compact, with documents trimmed for small context windows.

Prompts are text only: nothing is sent to any agent.
"""
from __future__ import annotations

from pathlib import Path

from src.orchestrator.models import ApprovalTask, PromptPackage, TaskStatus, TaskType

CORE_DOCS = ("STATE.md", "HANDOFF.md", "CURRENT_SPRINT.md")
DEFAULT_CHAR_LIMIT = 12_000
LOCAL_CHAR_LIMIT = 3_000

DELIVERABLES: dict[TaskType, str] = {
    TaskType.IMPLEMENTATION: "The code changes with tests. List every file you create or modify, and how you verified it.",
    TaskType.ARCHITECTURE: "A design proposal: components, responsibilities, data flow, trade-offs and the options "
                           "you rejected. No code changes unless asked.",
    TaskType.RESEARCH: "A sourced summary: findings, how they compare, and what they mean for this project. "
                       "Separate facts from opinions.",
    TaskType.DOCUMENTATION: "The finished document(s) in Markdown, consistent with the existing docs.",
    TaskType.VALIDATION: "A verification report: what you checked, how, the results, and anything that failed or "
                         "could not be checked.",
    TaskType.ROADMAP: "A prioritised plan: items, order, rationale, dependencies and open questions for the owner.",
    TaskType.BUG_FIX: "The root cause, shown with evidence first, then the smallest fix and a regression test.",
    TaskType.REFACTORING: "Behaviour-preserving changes with tests that prove behaviour is unchanged.",
    TaskType.UNKNOWN: "First restate the request and ask any clarifying questions; do not start work until the "
                      "owner answers.",
}
RULES = (
    "Work only on this task. Do not start other work, the next sprint, or anything listed as out of scope.",
    "Follow docs/project/AGENTS.md conventions where it applies.",
    "If the request is ambiguous or contradicts the project docs, ask before deciding.",
    "Do not claim anything is done or passing without showing how you checked it.",
)


def _read(docs_dir: Path, name: str, limit: int) -> str:
    path = docs_dir / name
    if not path.exists():
        return f"({name} not found)"
    text = path.read_text(encoding="utf-8").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + f"\n\n[… trimmed to {limit:,} characters]"


def _status_line(task: ApprovalTask) -> str:
    if task.status in (TaskStatus.APPROVED, TaskStatus.ACTIVE):
        return f"Approved by a human (status {task.status.value}). Proceed within scope."
    return (f"Status {task.status.value}: this prompt is a preview. "
            "Do not act on it unless the owner tells you it has been approved.")


def _attachments(task: ApprovalTask) -> list[str]:
    return [f for f in task.suggested_context_files if Path(f).name not in CORE_DOCS]


def _package(task: ApprovalTask, agent: str, prompt: str, embedded: list[str], how_to: str) -> PromptPackage:
    return PromptPackage(
        task_id=task.task_id, agent=agent, task_type=task.task_type,
        title=f"{task.task_id} · {task.task_type.value} · {agent}", prompt=prompt.strip() + "\n",
        context_files=embedded, attach_files=_attachments(task), instructions=how_to,
    )


def generate_claude_prompt(task: ApprovalTask, docs_dir: str | Path, char_limit: int = DEFAULT_CHAR_LIMIT) -> PromptPackage:
    """XML-tagged prompt with the three project docs embedded."""
    docs = Path(docs_dir)
    files = "\n".join(f"- {f}" for f in _attachments(task)) or "- (none beyond the documents above)"
    prompt = f"""You are working on the AI Portfolio Command Center as {task.agent}.

<project_state>
{_read(docs, "STATE.md", char_limit)}
</project_state>

<handoff>
{_read(docs, "HANDOFF.md", char_limit)}
</handoff>

<current_sprint>
{_read(docs, "CURRENT_SPRINT.md", char_limit)}
</current_sprint>

<task id="{task.task_id}" type="{task.task_type.value}">
{task.request}
</task>

<governance>{_status_line(task)}</governance>

<files_to_read>
{files}
</files_to_read>

<rules>
{chr(10).join(f"- {r}" for r in RULES)}
</rules>

<deliverable>
{DELIVERABLES[task.task_type]}
</deliverable>"""
    return _package(task, "Claude", prompt, [f"docs/project/{d}" for d in CORE_DOCS],
                    "Paste into Claude. Attach or open the files under <files_to_read>.")


def _markdown_prompt(task: ApprovalTask, docs: Path, agent: str, char_limit: int, extra_rule: str = "") -> str:
    files = "\n".join(f"- `{f}`" for f in _attachments(task)) or "- none beyond the documents below"
    rules = [*RULES, extra_rule] if extra_rule else list(RULES)
    return f"""# Task {task.task_id} ({task.task_type.value}) for {agent}

## Role
You are {agent}, working on the AI Portfolio Command Center.

## Governance
{_status_line(task)}

## Task
{task.request}

## Expected output
{DELIVERABLES[task.task_type]}

## Rules
{chr(10).join(f"- {r}" for r in rules)}

## Files to read
{files}

## Context: STATE.md
{_read(docs, "STATE.md", char_limit)}

## Context: HANDOFF.md
{_read(docs, "HANDOFF.md", char_limit)}

## Context: CURRENT_SPRINT.md
{_read(docs, "CURRENT_SPRINT.md", char_limit)}"""


def generate_gemini_prompt(task: ApprovalTask, docs_dir: str | Path, char_limit: int = DEFAULT_CHAR_LIMIT) -> PromptPackage:
    """Markdown prompt, task first, asking for cited sources."""
    prompt = _markdown_prompt(task, Path(docs_dir), "Gemini", char_limit,
                              "Cite a source for every external fact, and say when something is your inference.")
    return _package(task, "Gemini", prompt, [f"docs/project/{d}" for d in CORE_DOCS],
                    "Paste into Gemini. Upload the files under 'Files to read'.")


def generate_chatgpt_prompt(task: ApprovalTask, docs_dir: str | Path, char_limit: int = DEFAULT_CHAR_LIMIT) -> PromptPackage:
    """Markdown prompt with role, task, output and rules up front, context last."""
    prompt = _markdown_prompt(task, Path(docs_dir), "ChatGPT", char_limit)
    return _package(task, "ChatGPT", prompt, [f"docs/project/{d}" for d in CORE_DOCS],
                    "Paste into ChatGPT. Upload the files under 'Files to read'.")


def generate_copilot_prompt(task: ApprovalTask, docs_dir: str | Path, char_limit: int = DEFAULT_CHAR_LIMIT) -> PromptPackage:
    """Short Copilot Chat prompt that references files with ``#file:`` instead of embedding them."""
    references = [f"docs/project/{d}" for d in CORE_DOCS] + _attachments(task)
    prompt = f"""{" ".join(f"#file:{f}" for f in references)}

Task {task.task_id} ({task.task_type.value}): {task.request}

{_status_line(task)}
Expected output: {DELIVERABLES[task.task_type]}
Rules: {" ".join(RULES)}"""
    return _package(task, "Copilot", prompt, [],
                    "Paste into Copilot Chat in VS Code with this repository open; the #file references load the "
                    "documents.")


def generate_local_prompt(task: ApprovalTask, docs_dir: str | Path, char_limit: int = LOCAL_CHAR_LIMIT,
                          agent: str = "Local Models") -> PromptPackage:
    """Compact prompt for LM Studio / Ollama models with small context windows (documents trimmed)."""
    docs = Path(docs_dir)
    prompt = f"""Task {task.task_id} ({task.task_type.value}): {task.request}

{_status_line(task)}
Expected output: {DELIVERABLES[task.task_type]}
Rules: {" ".join(RULES)}

Project state (trimmed):
{_read(docs, "STATE.md", char_limit)}

Current sprint (trimmed):
{_read(docs, "CURRENT_SPRINT.md", char_limit)}"""
    return _package(task, agent, prompt, ["docs/project/STATE.md", "docs/project/CURRENT_SPRINT.md"],
                    "Paste into LM Studio or Ollama. v0.1 never runs local models itself.")


GENERATORS = {
    "claude": generate_claude_prompt,
    "gemini": generate_gemini_prompt,
    "chatgpt": generate_chatgpt_prompt,
    "copilot": generate_copilot_prompt,
    "local models": generate_local_prompt,
}


def generate_prompt(task: ApprovalTask, docs_dir: str | Path, agent: str | None = None) -> PromptPackage:
    """The prompt package for the task's agent (or ``agent``). Unknown agents get the ChatGPT-style Markdown prompt."""
    name = (agent or task.agent).strip()
    generator = GENERATORS.get(name.casefold())
    if generator is None:
        package = generate_chatgpt_prompt(task, docs_dir)
        prompt = package.prompt.replace("for ChatGPT", f"for {name}", 1).replace("You are ChatGPT", f"You are {name}", 1)
        return package.model_copy(update={"agent": name, "prompt": prompt,
                                          "title": f"{task.task_id} · {task.task_type.value} · {name}",
                                          "instructions": f"Paste into {name}."})
    return generator(task, docs_dir)
