"""Human governance of orchestrator tasks, stored in three Markdown files in ``docs/project/``.

* ``APPROVAL_QUEUE.md``: every task and its current status.
* ``ACTIVE_TASKS.md``: tasks a human moved to work (ACTIVE, then COMPLETED / ARCHIVED).
* ``DECISIONS.md``: one row per human decision, append-only.

The Markdown tables are the store: readable, diffable and committed with the
project. Each change rewrites the table and keeps any text above it. Cell text
escapes ``|`` as ``\\|`` and newlines as ``<br>``.

Status flow (every step is a human action and writes a decision)::

    PENDING_APPROVAL --approve--> APPROVED --activate--> ACTIVE --complete--> COMPLETED --archive--> ARCHIVED
                     --reject---> REJECTED ------------------------------------------archive--> ARCHIVED

Nothing here executes a task or calls an agent.
"""
from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Callable

from src.orchestrator.models import ApprovalTask, DecisionRecord, RoutingRecommendation, TaskStatus, TaskType

QUEUE_FILE = "APPROVAL_QUEUE.md"
ACTIVE_FILE = "ACTIVE_TASKS.md"
DECISIONS_FILE = "DECISIONS.md"

QUEUE_COLUMNS = ["Task ID", "Request", "Task Type", "Recommended Agent", "Assigned Agent", "Confidence", "Reason",
                 "Suggested Context Files", "Status", "Created Date"]
ACTIVE_COLUMNS = ["Task ID", "Assigned Agent", "Status", "Started Date"]
DECISION_COLUMNS = ["Decision ID", "Task ID", "Decision", "Approver", "Date", "Outcome"]

PREAMBLES = {
    QUEUE_FILE: "# Approval Queue\n\n_Managed by the AI Orchestrator (`src/orchestrator/governance.py`). Every request "
                "the orchestrator classifies waits here for a human decision. Keep the table format if you edit by "
                "hand._\n",
    ACTIVE_FILE: "# Active Tasks\n\n_Managed by the AI Orchestrator. Approved tasks a human moved to work, and what "
                 "became of them._\n",
    DECISIONS_FILE: "# Decisions\n\n_Managed by the AI Orchestrator. One row per human decision; rows are never "
                    "changed or removed._\n",
}

# status -> {action: (new status, decision name)}
TRANSITIONS: dict[TaskStatus, dict[str, tuple[TaskStatus, str]]] = {
    TaskStatus.PENDING_APPROVAL: {"approve": (TaskStatus.APPROVED, "APPROVE"),
                                  "reject": (TaskStatus.REJECTED, "REJECT")},
    TaskStatus.APPROVED: {"activate": (TaskStatus.ACTIVE, "ACTIVATE")},
    TaskStatus.ACTIVE: {"complete": (TaskStatus.COMPLETED, "COMPLETE")},
    TaskStatus.COMPLETED: {"archive": (TaskStatus.ARCHIVED, "ARCHIVE")},
    TaskStatus.REJECTED: {"archive": (TaskStatus.ARCHIVED, "ARCHIVE")},
    TaskStatus.ARCHIVED: {},
}


class GovernanceError(ValueError):
    """A status change that the governance rules do not allow, or an unreadable governance file."""


# --------------------------------------------------------------------------- Markdown tables


def _escape(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")


def _unescape(cell: str) -> str:
    out, i = [], 0
    while i < len(cell):
        if cell[i] == "\\" and i + 1 < len(cell) and cell[i + 1] in "\\|":
            out.append(cell[i + 1])
            i += 2
        else:
            out.append(cell[i])
            i += 1
    return "".join(out).replace("<br>", "\n")


def _cells(line: str) -> list[str]:
    body = line.strip()
    body = body[1:] if body.startswith("|") else body
    body = body[:-1] if body.endswith("|") and not body.endswith("\\|") else body
    return [_unescape(c.strip()) for c in re.split(r"(?<!\\)\|", body)]


def render_table(preamble: str, columns: list[str], rows: list[list[object]]) -> str:
    lines = [preamble.rstrip() + "\n", "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(_escape(c) for c in row) + " |" for row in rows]
    return "\n".join(lines) + "\n"


def parse_table(text: str, columns: list[str]) -> tuple[str, list[dict[str, str]]]:
    """(text above the table, rows as dicts). The table is found by its exact header row."""
    lines = text.splitlines()
    header = next((i for i, line in enumerate(lines) if line.strip().startswith("|")
                   and _cells(line) == columns), None)
    if header is None:
        raise GovernanceError(f"No table with columns {', '.join(columns)} found")
    rows = []
    for line in lines[header + 2:]:
        if not line.strip().startswith("|"):
            break
        cells = _cells(line)
        if len(cells) != len(columns):
            raise GovernanceError(f"Row has {len(cells)} cells, expected {len(columns)}: {line}")
        rows.append(dict(zip(columns, cells, strict=True)))
    return "\n".join(lines[:header]).rstrip() + "\n", rows


# --------------------------------------------------------------------------- governance


class Governance:
    """Read and change orchestrator tasks; every change is a human decision written to ``DECISIONS.md``."""

    def __init__(self, docs_dir: str | Path, clock: Callable[[], datetime] = datetime.now) -> None:
        self.docs_dir = Path(docs_dir)
        self.clock = clock

    def _now(self) -> str:
        return self.clock().strftime("%Y-%m-%d %H:%M")

    def _path(self, name: str) -> Path:
        return self.docs_dir / name

    def ensure_files(self) -> None:
        """Create any missing governance file with an empty table."""
        self.docs_dir.mkdir(parents=True, exist_ok=True)
        for name, columns in ((QUEUE_FILE, QUEUE_COLUMNS), (ACTIVE_FILE, ACTIVE_COLUMNS),
                              (DECISIONS_FILE, DECISION_COLUMNS)):
            if not self._path(name).exists():
                self._write(name, PREAMBLES[name], columns, [])

    def _read(self, name: str, columns: list[str]) -> tuple[str, list[dict[str, str]]]:
        path = self._path(name)
        if not path.exists():
            return PREAMBLES[name], []
        try:
            return parse_table(path.read_text(encoding="utf-8"), columns)
        except GovernanceError as exc:
            raise GovernanceError(f"{path}: {exc}") from None

    def _write(self, name: str, preamble: str, columns: list[str], rows: list[list[object]]) -> None:
        self.docs_dir.mkdir(parents=True, exist_ok=True)
        path = self._path(name)
        temporary = path.with_suffix(".md.tmp")
        temporary.write_text(render_table(preamble, columns, rows), encoding="utf-8", newline="\n")  # LF on every OS
        os.replace(temporary, path)  # never leave a half-written governance file

    # ------------------------------------------------------------------ queries
    def list_tasks(self, status: TaskStatus | None = None) -> list[ApprovalTask]:
        """Tasks in ``APPROVAL_QUEUE.md``, oldest first, optionally with one status."""
        _, rows = self._read(QUEUE_FILE, QUEUE_COLUMNS)
        tasks = [ApprovalTask(
            task_id=r["Task ID"], request=r["Request"], task_type=TaskType(r["Task Type"]),
            recommended_agent=r["Recommended Agent"], assigned_agent=r["Assigned Agent"],
            confidence=float(r["Confidence"]), reason=r["Reason"],
            suggested_context_files=[f.strip() for f in r["Suggested Context Files"].split(",") if f.strip()],
            status=TaskStatus(r["Status"]), created_date=r["Created Date"],
        ) for r in rows]
        active = {r["Task ID"]: r["Started Date"] for r in self._read(ACTIVE_FILE, ACTIVE_COLUMNS)[1]}
        for task in tasks:
            task.started_date = active.get(task.task_id, "")
        return [t for t in tasks if status is None or t.status == status]

    def get_task(self, task_id: str) -> ApprovalTask:
        for task in self.list_tasks():
            if task.task_id == task_id:
                return task
        raise GovernanceError(f"Unknown task {task_id}")

    def list_active(self) -> list[dict[str, str]]:
        """Rows of ``ACTIVE_TASKS.md``."""
        return self._read(ACTIVE_FILE, ACTIVE_COLUMNS)[1]

    def list_decisions(self, task_id: str | None = None) -> list[DecisionRecord]:
        """Decisions, oldest first, optionally for one task."""
        _, rows = self._read(DECISIONS_FILE, DECISION_COLUMNS)
        decisions = [DecisionRecord(decision_id=r["Decision ID"], task_id=r["Task ID"], decision=r["Decision"],
                                    approver=r["Approver"], date=r["Date"], outcome=r["Outcome"]) for r in rows]
        return [d for d in decisions if task_id is None or d.task_id == task_id]

    def allowed_actions(self, task: ApprovalTask) -> list[str]:
        return list(TRANSITIONS[task.status])

    # ------------------------------------------------------------------ changes
    def submit(self, recommendation: RoutingRecommendation, assigned_agent: str = "") -> ApprovalTask:
        """Put a routed request in the approval queue as PENDING_APPROVAL. Nothing runs."""
        tasks = self.list_tasks()
        task = ApprovalTask(
            task_id=f"T-{_next_number(t.task_id for t in tasks):04d}",
            request=recommendation.request, task_type=recommendation.task_type,
            recommended_agent=recommendation.recommended_agent,
            assigned_agent=assigned_agent.strip() or recommendation.recommended_agent,
            confidence=recommendation.confidence, reason=recommendation.reason,
            suggested_context_files=recommendation.suggested_context_files, created_date=self._now(),
        )
        self._save_tasks([*tasks, task])
        return task

    def approve(self, task_id: str, approver: str, agent: str = "", note: str = "") -> DecisionRecord:
        """Approve a pending task, optionally assigning a different agent than recommended."""
        return self._decide(task_id, "approve", approver, note, agent)

    def reject(self, task_id: str, approver: str, note: str = "") -> DecisionRecord:
        return self._decide(task_id, "reject", approver, note)

    def activate(self, task_id: str, approver: str, note: str = "") -> DecisionRecord:
        """Move an approved task to the active list (the human starts the work by hand)."""
        return self._decide(task_id, "activate", approver, note)

    def complete(self, task_id: str, approver: str, note: str = "") -> DecisionRecord:
        return self._decide(task_id, "complete", approver, note)

    def archive(self, task_id: str, approver: str, note: str = "") -> DecisionRecord:
        return self._decide(task_id, "archive", approver, note)

    def _decide(self, task_id: str, action: str, approver: str, note: str, agent: str = "") -> DecisionRecord:
        approver = approver.strip()
        if not approver:
            raise GovernanceError("Every decision needs an approver name.")
        tasks = self.list_tasks()
        task = next((t for t in tasks if t.task_id == task_id), None)
        if task is None:
            raise GovernanceError(f"Unknown task {task_id}")
        if action not in TRANSITIONS[task.status]:
            allowed = ", ".join(TRANSITIONS[task.status]) or "nothing (archived)"
            raise GovernanceError(f"{task_id} is {task.status.value}; it can only {allowed}, not {action}.")
        new_status, decision = TRANSITIONS[task.status][action]
        if agent.strip():
            task.assigned_agent = agent.strip()
        task.status = new_status
        now = self._now()

        outcome = {
            "approve": f"Approved for {task.agent}",
            "reject": "Rejected",
            "activate": f"Moved to ACTIVE with {task.agent}",
            "complete": "Completed",
            "archive": "Archived",
        }[action] + (f": {note.strip()}" if note.strip() else "")
        # Write the decision first: if a later write fails, the record of the human decision survives.
        preamble, rows = self._read(DECISIONS_FILE, DECISION_COLUMNS)
        record = DecisionRecord(
            decision_id=f"D-{_next_number(r['Decision ID'] for r in rows):04d}", task_id=task_id, decision=decision,
            approver=approver, date=now, outcome=outcome,
        )
        self._write(DECISIONS_FILE, preamble, DECISION_COLUMNS,
                    [[r[c] for c in DECISION_COLUMNS] for r in rows]
                    + [[record.decision_id, record.task_id, record.decision, record.approver, record.date,
                        record.outcome]])
        self._save_tasks(tasks)
        self._update_active(task, now, action)
        return record

    def _save_tasks(self, tasks: list[ApprovalTask]) -> None:
        preamble, _ = self._read(QUEUE_FILE, QUEUE_COLUMNS)
        self._write(QUEUE_FILE, preamble, QUEUE_COLUMNS, [[
            t.task_id, t.request, t.task_type.value, t.recommended_agent, t.assigned_agent, f"{t.confidence:.2f}",
            t.reason, ", ".join(t.suggested_context_files), t.status.value, t.created_date,
        ] for t in tasks])

    def _update_active(self, task: ApprovalTask, now: str, action: str) -> None:
        preamble, rows = self._read(ACTIVE_FILE, ACTIVE_COLUMNS)
        if action == "activate":
            rows = [r for r in rows if r["Task ID"] != task.task_id]
            rows.append({"Task ID": task.task_id, "Assigned Agent": task.agent, "Status": TaskStatus.ACTIVE.value,
                         "Started Date": now})
        elif any(r["Task ID"] == task.task_id for r in rows):
            for r in rows:
                if r["Task ID"] == task.task_id:
                    r["Status"] = task.status.value
        else:
            return
        self._write(ACTIVE_FILE, preamble, ACTIVE_COLUMNS, [[r[c] for c in ACTIVE_COLUMNS] for r in rows])


def _next_number(ids) -> int:
    numbers = [int(m.group(1)) for i in ids if (m := re.search(r"(\d+)$", i))]
    return max(numbers, default=0) + 1
