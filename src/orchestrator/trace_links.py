"""Packet links and review trails (AI Orchestrator v0.1.3). Read-only.

Three layers stay separate, and this module only *reads* them:

* evidence: immutable packets ``docs/project/evidence/T-xxxx/VP-T-xxxx-NNN.json`` (verification.py);
* workflow and approvals: ``APPROVAL_QUEUE.md``, ``ACTIVE_TASKS.md``, ``DECISIONS.md`` (governance.py);
* conversation: ``GROUP_CHAT.md`` (group_chat.py), which only *mentions* ``T-xxxx`` and ``VP-...`` ids.

Freshness is computed at render time against the commit under review, never written anywhere. The one
write path, :func:`share_packet`, appends a plain note to the group chat: no @mention (so no dispatch and no
governance row), and the packet file and the ledgers are untouched.

:func:`resolve_review_trail` links, for a packet or decision id:
``task -> approved dispatch -> audited commit -> packet -> human decisions``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from src.orchestrator import verification as vf
from src.orchestrator.governance import Governance, GovernanceError
from src.orchestrator.group_chat import HUMAN, GroupChat, GroupChatError
from src.orchestrator.models import ApprovalTask, ChatMessage, DecisionRecord

PACKET_TOKEN = re.compile(r"(?<![\w-])(VP-T-\d{4,}-\d{3,})(?![\w-])")
DECISION_TOKEN = re.compile(r"^D-\d{4,}$")


def packet_ids_in(text: str) -> list[str]:
    """``VP-T-xxxx-NNN`` ids in a text, in order, without repeats. Malformed look-alikes are ignored."""
    return list(dict.fromkeys(PACKET_TOKEN.findall(text or "")))


# =========================================================================== packet references


@dataclass
class PacketRef:
    """A packet id as cited somewhere, resolved now. ``packet`` is None when it cannot be opened."""

    packet_id: str
    packet: vf.VerificationPacket | None = None
    freshness: str = vf.UNVERIFIED
    path: str = ""
    error: str = ""
    decisions: list[DecisionRecord] = field(default_factory=list)  # decisions whose outcome cites it

    @property
    def ok(self) -> bool:
        return self.packet is not None

    @property
    def verdict(self) -> str:
        return self.packet.gate_verdict if self.packet else "MISSING"

    @property
    def short_sha(self) -> str:
        sha = self.packet.provenance.audited_sha if self.packet else None
        return sha[:12] if sha else "unknown"

    def pill(self) -> str:
        """One line: ``VP-T-0006-001 · PASSED · STALE · 07f4fe2767c5``."""
        if not self.ok:
            return f"{self.packet_id} · not found"
        return f"{self.packet_id} · {self.verdict} · {self.freshness} · {self.short_sha}"


def resolve_packet(store: vf.EvidenceStore, packet_id: str, review_sha: str | None,
                   decisions: list[DecisionRecord] = (), project_root=".") -> PacketRef:
    """Open a cited packet and compute its freshness now. Never raises and never writes."""
    ref = PacketRef(packet_id=packet_id, decisions=[d for d in decisions if packet_id in packet_ids_in(d.outcome)])
    try:
        ref.packet = store.load(packet_id)
    except vf.VerificationError as exc:
        ref.error = str(exc)
        return ref
    ref.freshness = vf.freshness(ref.packet, review_sha)
    ref.path = store.relative_path(packet_id, project_root)
    return ref


def share_note(ref: PacketRef) -> str:
    """A packet-handoff note for the group chat. The freshness is stated as of sharing; the feed shows it live."""
    if not ref.ok:
        raise vf.VerificationError(ref.error or f"No packet {ref.packet_id}.")
    p = ref.packet
    counts = f"{len(p.blockers)} blocker(s), {len(p.advisory_warnings)} advisory warning(s)"
    return (f"Verification evidence for {p.task_id}: {ref.packet_id} · {p.gate_verdict} · audited "
            f"{ref.short_sha} · {counts}. Freshness when shared: {ref.freshness}. Evidence: {ref.path}")


def share_packet(chat: GroupChat, ref: PacketRef, sender: str = HUMAN) -> ChatMessage:
    """Append the note to ``GROUP_CHAT.md`` under the packet's task. No target, so it dispatches nothing."""
    return chat.post(sender, share_note(ref), target="", task_id=ref.packet.task_id)


# =========================================================================== review trail


@dataclass
class ReviewTrail:
    """``Task -> approved dispatch -> commit -> packet -> decision`` for one packet or decision id."""

    start: str
    task: ApprovalTask | None = None
    active_since: str = ""
    approval: DecisionRecord | None = None           # the task's APPROVE decision
    dispatch: ChatMessage | None = None               # the human message that dispatched the task, if any
    packets: list[PacketRef] = field(default_factory=list)
    decisions: list[DecisionRecord] = field(default_factory=list)  # every decision on the task, oldest first
    problems: list[str] = field(default_factory=list)

    @property
    def task_id(self) -> str:
        return self.task.task_id if self.task else ""

    def to_markdown(self) -> str:
        lines = [f"**Review trail for {self.start}**", ""]
        t = self.task
        lines.append(f"1. **Task** {t.task_id} ({t.status.value}, {t.task_type.value}): {_one_line(t.request)}"
                     f" · recommended {t.recommended_agent}, assigned {t.agent}"
                     + (f" · active since {self.active_since}" if self.active_since else "")
                     if t else "1. **Task**: not found")
        if self.approval:
            via = (f"; dispatched in the group chat {self.dispatch.timestamp} → {self.dispatch.target or 'room'}"
                   if self.dispatch else "")
            lines.append(f"2. **Approved dispatch** {self.approval.decision_id} by {self.approval.approver} "
                         f"{self.approval.date}: {self.approval.outcome}{via}")
        else:
            lines.append("2. **Approved dispatch**: no APPROVE decision recorded")
        if self.packets:
            for ref in self.packets:
                if ref.ok:
                    prov = ref.packet.provenance
                    lines.append(f"3. **Commit** `{ref.short_sha}` ({prov.scan_context}, tree "
                                 f"{_tree(prov.dirty_tree_at_audit)}) → **Packet** {ref.pill()} · `{ref.path}`")
                else:
                    lines.append(f"3. **Packet** {ref.packet_id}: not found ({ref.error})")
        else:
            lines.append("3. **Commit → Packet**: no verification evidence attached")
        if self.decisions:
            lines.append("4. **Decisions** " + " · ".join(f"{d.decision_id} {d.decision} ({d.date})"
                                                         for d in self.decisions))
            cited = [d for d in self.decisions if packet_ids_in(d.outcome)]
            lines += [f"    - {d.decision_id} cites {', '.join(packet_ids_in(d.outcome))}: {d.outcome}" for d in cited]
        else:
            lines.append("4. **Decisions**: none")
        lines += [f"- ⚠️ {problem}" for problem in self.problems]
        return "\n".join(lines)


def resolve_review_trail(
    start: str,
    governance: Governance,
    store: vf.EvidenceStore,
    review_sha: str | None,
    chat: GroupChat | None = None,
    project_root=".",
) -> ReviewTrail:
    """Link a packet id (``VP-T-0006-001``) or decision id (``D-0019``) to its task, dispatch, packets and decisions.

    Deterministic and read-only: the same files and review SHA always give the same trail. Missing pieces are
    listed in ``problems`` instead of raising.
    """
    trail = ReviewTrail(start=start)
    try:
        all_decisions = governance.list_decisions()
    except GovernanceError as exc:
        trail.problems.append(f"DECISIONS.md unreadable: {exc}")
        all_decisions = []
    if PACKET_TOKEN.fullmatch(start or ""):
        task_id, cited = vf.PACKET_ID.match(start).group(1), [start]
    elif DECISION_TOKEN.match(start or ""):
        decision = next((d for d in all_decisions if d.decision_id == start), None)
        if decision is None:
            trail.problems.append(f"No decision {start} in DECISIONS.md.")
            return trail
        task_id, cited = decision.task_id, packet_ids_in(decision.outcome)
    else:
        trail.problems.append(f"Not a packet or decision id: {start!r}.")
        return trail

    try:
        trail.task = governance.get_task(task_id)
        trail.active_since = next((r["Started Date"] for r in governance.list_active() if r["Task ID"] == task_id), "")
    except GovernanceError as exc:
        trail.problems.append(str(exc))
    trail.decisions = [d for d in all_decisions if d.task_id == task_id]
    trail.approval = next((d for d in trail.decisions if d.decision == "APPROVE"), None)
    if chat is not None:
        try:
            trail.dispatch = next((m for m in chat.messages() if m.task_id == task_id and m.sender == HUMAN
                                   and m.target), None)
        except GroupChatError as exc:
            trail.problems.append(str(exc))
    if not cited:  # a decision that cites no packet: show the task's evidence
        try:
            cited = store.packet_ids(task_id)
        except vf.VerificationError:
            cited = []
    trail.packets = [resolve_packet(store, pid, review_sha, all_decisions, project_root) for pid in cited]
    trail.problems += [f"{ref.packet_id} cannot be opened: {ref.error}" for ref in trail.packets if not ref.ok]
    trail.problems += [f"{ref.packet_id} belongs to {ref.packet.task_id}, not {task_id}" for ref in trail.packets
                       if ref.ok and ref.packet.task_id != task_id]
    return trail


def _one_line(text: str, limit: int = 140) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def _tree(dirty: bool | None) -> str:
    return "unknown" if dirty is None else ("dirty" if dirty else "clean")


def drawer_markdown(trail: ReviewTrail, review_sha: str | None) -> str:
    """The Packet Snapshot drawer: the packet's immutable capture-time facts, then the review trail."""
    first = trail.packets[0] if trail.packets else None
    if first is None or not first.ok:
        return trail.to_markdown()
    decided = ", ".join(d.decision_id for d in first.decisions) or "not cited by any decision yet"
    return (vf.format_verification_summary(first.packet, review_sha, first.path)
            + f"\n\nLinked decisions: {decided}\n\n---\n\n" + trail.to_markdown())
