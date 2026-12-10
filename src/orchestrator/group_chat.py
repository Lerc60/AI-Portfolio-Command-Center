"""Shared room feed and governed dispatch (AI Orchestrator v0.1.1).

The room is ``docs/project/GROUP_CHAT.md``: one Markdown table, append-only, with the columns
``Timestamp | Sender | Target | Task ID | Message``. Cells use the governance escaping (``|`` as
``\\|``, newlines as ``<br>``), so pasted tables, CLI output and multi-line replies stay on one row.

Senders are the human (Andrew) and four agents with short room names; targets are room handles:

    Andrew · Claude (@claude) · Gem = Gemini (@gem) · Chat = ChatGPT (@chat) · Lot = Copilot (@lot) · @all

A **dispatch** is a human sending work to one agent: an @mention in Andrew's message, the Dispatch
button under an unaddressed message, or Forward on an agent's trailing @mention handoff. Each dispatch
is recorded through :class:`~src.orchestrator.governance.Governance` without any form: one queued task
plus one APPROVE decision, by the human. The queue row keeps the keyword classifier's recommendation
as *Recommended Agent* and the human's choice as *Assigned Agent*, so disagreements are visible as
overrides. Agents' own handoffs are never logged until a human forwards them. ``@all`` is a broadcast:
it is posted, not dispatched.

Nothing here calls an agent: prompts are still pasted by hand.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from src.orchestrator.classifier import ALL, MENTIONS, MessageRoute, trailing_mention
from src.orchestrator.governance import Governance, GovernanceError, _cells, _escape, parse_table
from src.orchestrator.models import ApprovalTask, ChatMessage, DecisionRecord

CHAT_FILE = "GROUP_CHAT.md"
CHAT_COLUMNS = ["Timestamp", "Sender", "Target", "Task ID", "Message"]
CHAT_PREAMBLE = ("# Group Chat\n\n_Shared room feed of the AI Orchestrator (`src/orchestrator/group_chat.py`). "
                 "Append-only: one row per message, newest last. Keep the table format if you edit by hand._\n")

HUMAN = "Andrew"
SENDERS: tuple[str, ...] = (HUMAN, "Claude", "Gem", "Chat", "Lot")
TARGETS: tuple[str, ...] = tuple(MENTIONS)                   # @claude, @gem, @chat, @lot, @all
SENDER_HANDLE = {"Claude": "@claude", "Gem": "@gem", "Chat": "@chat", "Lot": "@lot"}
HANDLE_SENDER = {handle: sender for sender, handle in SENDER_HANDLE.items()}
REQUEST_LIMIT = 280  # characters of a message kept as the queued task's request (the room keeps it whole)


class GroupChatError(ValueError):
    """An invalid message, or an unreadable ``GROUP_CHAT.md``."""


def normalize(text: str) -> str:
    """One newline style (``\\r\\n`` and lone ``\\r`` become ``\\n``), no trailing whitespace, no NUL characters."""
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "").strip()


class GroupChat:
    """Read and append ``GROUP_CHAT.md``."""

    def __init__(self, docs_dir: str | Path, file_name: str = CHAT_FILE,
                 clock: Callable[[], datetime] = datetime.now) -> None:
        self.path = Path(docs_dir) / file_name
        self.clock = clock

    def ensure_file(self) -> None:
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".md.tmp")
            temporary.write_text(f"{CHAT_PREAMBLE}\n| {' | '.join(CHAT_COLUMNS)} |\n|{'---|' * len(CHAT_COLUMNS)}\n",
                                 encoding="utf-8", newline="\n")  # LF on every OS, like the appended rows
            os.replace(temporary, self.path)

    def messages(self) -> list[ChatMessage]:
        """Every message, oldest first."""
        if not self.path.exists():
            return []
        try:
            _, rows = parse_table(self.path.read_text(encoding="utf-8"), CHAT_COLUMNS)
        except GovernanceError as exc:
            raise GroupChatError(f"{self.path}: {exc}") from None
        return [ChatMessage(timestamp=r["Timestamp"], sender=r["Sender"], target=r["Target"], task_id=r["Task ID"],
                            message=r["Message"]) for r in rows]

    def recent(self, limit: int) -> list[ChatMessage]:
        """The last ``limit`` messages, oldest first."""
        return self.messages()[-limit:] if limit > 0 else []

    def post(self, sender: str, text: str, target: str = "", task_id: str = "") -> ChatMessage:
        """Append one message. The row is written in a single append, so earlier rows are never rewritten."""
        if sender not in SENDERS:
            raise GroupChatError(f"Unknown sender {sender!r}; expected one of {', '.join(SENDERS)}.")
        if target and target not in TARGETS:
            raise GroupChatError(f"Unknown target {target!r}; expected one of {', '.join(TARGETS)}.")
        body = normalize(text)
        if not body:
            raise GroupChatError("A message needs some text.")
        self.ensure_file()
        text = self._checked_text()
        message = ChatMessage(timestamp=self.clock().strftime("%Y-%m-%d %H:%M"), sender=sender, target=target,
                              task_id=task_id, message=body)
        row = "| " + " | ".join(_escape(v) for v in (message.timestamp, sender, target, task_id, body)) + " |\n"
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(row if text.endswith("\n") else "\n" + row)
        return message

    def _checked_text(self) -> str:
        """The file's text, when appending a row to it is safe: it ends with a well-formed message table."""
        text = self.path.read_text(encoding="utf-8")
        try:
            _, rows = parse_table(text, CHAT_COLUMNS)  # raises if the header is missing or a row is malformed
        except GovernanceError as exc:
            raise GroupChatError(f"{self.path}: {exc}") from None
        lines = text.splitlines()
        header = next(i for i, line in enumerate(lines) if line.strip().startswith("|") and _cells(line) == CHAT_COLUMNS)
        if any(line.strip() for line in lines[header + 2 + len(rows):]):
            raise GroupChatError(f"{self.path} has text after the message table; move it above the table first.")
        return text

    def last_task_for(self, sender: str) -> str:
        """The task of the latest dispatch addressed to this agent sender (so its reply joins that task)."""
        handle = SENDER_HANDLE.get(sender)
        for message in reversed(self.messages()):
            if message.target == handle and message.sender == HUMAN and message.task_id:
                return message.task_id
        return ""


# =========================================================================== dispatch


@dataclass
class Dispatch:
    """One human dispatch and what it recorded."""

    agent: str
    handle: str
    task: ApprovalTask | None = None       # None when governance logging is off or failed
    decision: DecisionRecord | None = None
    error: str = ""                        # why it was not logged, if it was not


def override_note(route: MessageRoute, source: str) -> str:
    """The decision note: where the dispatch came from, and the override with its trigger when the human disagreed.

    e.g. ``chat @lot; override: Claude → Copilot; trigger: 'implement'``.
    """
    keyword = route.keyword
    if route.routed.recommended_agent == keyword.recommended_agent:
        return f"{source}; matches the classifier"
    trigger = ", ".join(f"'{k}'" for k in keyword.matched_keywords) or "none (no keyword matched)"
    return f"{source}; override: {keyword.recommended_agent} → {route.routed.recommended_agent}; trigger: {trigger}"


def dispatch(governance: Governance | None, route: MessageRoute, approver: str, source: str) -> Dispatch:
    """Record one human dispatch: submit (keyword recommendation vs the human's agent) and approve.

    ``governance`` None means logging is off. Never raises for a governance problem: the room message
    must still be posted, so the error is returned instead.
    """
    agent, handle = route.routed.recommended_agent, route.handle
    if handle == ALL or agent == MENTIONS[ALL]:
        raise GroupChatError("@all is a broadcast, not a dispatch to one agent.")
    result = Dispatch(agent=agent, handle=handle or _handle_for(agent))
    if governance is None:
        return result
    request = route.routed.request
    if len(request) > REQUEST_LIMIT:
        request = request[:REQUEST_LIMIT].rstrip() + " … (full message in GROUP_CHAT.md)"
    recommendation = route.keyword.model_copy(update={"request": request, "reason": route.routed.reason
                                                      if route.is_mention else route.keyword.reason})
    try:
        task = governance.submit(recommendation, assigned_agent=agent)
        result.task = task
        result.decision = governance.approve(task.task_id, approver, agent=agent, note=override_note(route, source))
    except (GovernanceError, OSError) as exc:
        result.error = str(exc)
    return result


def _handle_for(agent: str) -> str:
    return next((h for h, a in MENTIONS.items() if a == agent), "")


def forward_target(message: ChatMessage) -> str:
    """The agent handle an agent's message hands off to (its trailing @mention), if a human can forward it."""
    if message.sender == HUMAN:
        return ""
    handle = trailing_mention(message.message)
    if not handle or handle == ALL or handle == SENDER_HANDLE.get(message.sender):
        return ""
    return handle
