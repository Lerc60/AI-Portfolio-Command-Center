"""AI Orchestrator v0.1.3 packet links and review trails.

Packet-id extraction, read-only resolution with freshness computed at render time (Commit A -> B),
the Decision -> Task -> Dispatch -> Packet -> Verdict trail, and sharing a packet to the group chat
without touching packets or ledgers. Fixtures and the page harness come from the v0.1.2 tests.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from src.orchestrator import __version__
from src.orchestrator import trace_links as tl
from src.orchestrator import verification as vf
from src.orchestrator.classifier import find_mentions, route_message
from src.orchestrator.governance import Governance
from src.orchestrator.group_chat import HUMAN, GroupChat, dispatch
from src.orchestrator.models import TaskStatus
from src.orchestrator.registry import DEFAULT_PROFILES, AgentRegistry
from tests.test_verification_bridge import SHA_A, SHA_B, Clock, _app, git, page_docs, report, repo  # noqa: F401

REGISTRY = AgentRegistry(DEFAULT_PROFILES)
PROJECT_ROOT = Path(__file__).resolve().parents[1]  # not core_kit.settings: keeps a top-10 hotspot's Ca flat


def _hashes(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    Governance(folder).ensure_files()
    return folder


def _dispatched_task(docs: Path, text: str = "@claude Build the verification bridge") -> str:
    """A task dispatched in the chat (T-0001 + APPROVE D-0001), as v0.1.1 does it."""
    gov, chat = Governance(docs, clock=Clock()), GroupChat(docs, clock=Clock())
    route = route_message(text, REGISTRY, PROJECT_ROOT)
    result = dispatch(gov, route, HUMAN, f"chat {route.handle}")
    chat.post(HUMAN, text, target=route.handle, task_id=result.task.task_id)
    return result.task.task_id


# =========================================================================== token extraction


def test_packet_ids_are_extracted_in_order_without_repeats() -> None:
    text = ("See VP-T-0006-001 and (VP-T-0006-002), `VP-T-0012-010`; again VP-T-0006-001.\n"
            "Not ids: VP-T-12-001 VP-T-0006-01 xVP-T-0006-003 VP-T-0006-004x VP-T-0006-005-2 vp-t-0006-006")
    assert tl.packet_ids_in(text) == ["VP-T-0006-001", "VP-T-0006-002", "VP-T-0012-010"]
    assert tl.packet_ids_in("") == [] and tl.packet_ids_in(None) == []


def test_missing_or_broken_packets_resolve_without_raising(docs: Path) -> None:
    store = vf.EvidenceStore(docs, clock=Clock())
    missing = tl.resolve_packet(store, "VP-T-0006-001", SHA_A)
    assert not missing.ok and missing.verdict == "MISSING" and missing.pill() == "VP-T-0006-001 · not found"
    assert "No packet VP-T-0006-001" in missing.error
    assert not tl.resolve_packet(store, "VP-T-6-1", SHA_A).ok
    store.attach("T-0006", report(), audited_sha=SHA_A, dirty_tree_at_audit=False)
    store.path_for("VP-T-0006-001").write_text("{broken", encoding="utf-8")
    broken = tl.resolve_packet(store, "VP-T-0006-001", SHA_A)
    assert not broken.ok and "not a valid verification packet" in broken.error


# =========================================================================== freshness at render time


def test_chat_reference_turns_stale_from_commit_a_to_b_without_touching_the_packet(repo: Path) -> None:
    docs = repo / "docs" / "project"
    store, chat = vf.EvidenceStore(docs, clock=Clock()), GroupChat(docs, clock=Clock())
    packet = store.attach_local("T-0006", report(), repo)
    chat.post("Lot", f"Validated. Evidence {packet.packet_id} is attached. @claude", task_id="T-0006")
    sha_a = vf.current_sha(repo)
    before = store.path_for(packet.packet_id).read_bytes()

    def chat_ref() -> tl.PacketRef:
        (packet_id,) = tl.packet_ids_in(chat.messages()[-1].message)
        return tl.resolve_packet(store, packet_id, vf.current_sha(repo), project_root=repo)

    at_a = chat_ref()
    assert (at_a.freshness, at_a.verdict, at_a.short_sha) == (vf.CURRENT, vf.PASSED, sha_a[:12])
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "commit B")
    at_b = chat_ref()
    assert at_b.freshness == vf.STALE and at_b.packet.provenance.audited_sha == sha_a   # snapshot unchanged
    assert at_b.pill() == f"{packet.packet_id} · PASSED · STALE · {sha_a[:12]}"
    assert store.path_for(packet.packet_id).read_bytes() == before                      # never rewritten
    assert "STALE" not in before.decode("utf-8") and "CURRENT" not in before.decode("utf-8")


# =========================================================================== review trail


def test_decision_to_task_prompt_packet_verdict_trail(docs: Path) -> None:
    task_id = _dispatched_task(docs)
    gov, store = Governance(docs, clock=Clock()), vf.EvidenceStore(docs, clock=Clock())
    packet = store.attach("T-0001", report(warning=True), audited_sha=SHA_A, dirty_tree_at_audit=False)
    record = gov.activate(task_id, HUMAN, note=f"Verification evidence {packet.packet_id}: CURRENT + PASSED")
    chat = GroupChat(docs)

    trail = tl.resolve_review_trail(record.decision_id, gov, store, SHA_A, chat)
    assert trail.problems == []
    assert (trail.task_id, trail.task.status, trail.active_since != "") == ("T-0001", TaskStatus.ACTIVE, True)
    assert trail.approval.decision_id == "D-0001" and trail.approval.decision == "APPROVE"
    assert trail.dispatch.target == "@claude" and trail.dispatch.task_id == "T-0001"
    (ref,) = trail.packets
    assert (ref.packet_id, ref.verdict, ref.freshness) == ("VP-T-0001-001", vf.PASSED_WITH_WARNINGS, vf.CURRENT)
    assert [d.decision_id for d in ref.decisions] == ["D-0002"]
    assert [d.decision_id for d in trail.decisions] == ["D-0001", "D-0002"]
    text = trail.to_markdown()
    for piece in ("**Review trail for D-0002**", "1. **Task** T-0001 (ACTIVE", "2. **Approved dispatch** D-0001",
                  "dispatched in the group chat", f"3. **Commit** `{SHA_A[:12]}`",
                  "**Packet** VP-T-0001-001 · PASSED_WITH_WARNINGS · CURRENT", "4. **Decisions** D-0001 APPROVE",
                  "D-0002 cites VP-T-0001-001"):
        assert piece in text, piece

    from_packet = tl.resolve_review_trail("VP-T-0001-001", gov, store, SHA_B, chat)
    assert from_packet.task_id == "T-0001" and from_packet.packets[0].freshness == vf.STALE
    assert [d.decision_id for d in from_packet.decisions] == ["D-0001", "D-0002"]
    assert tl.resolve_review_trail("D-0002", gov, store, SHA_A, chat).to_markdown() == text   # deterministic


def test_decision_without_a_cited_packet_shows_the_tasks_evidence(docs: Path) -> None:
    _dispatched_task(docs)
    store = vf.EvidenceStore(docs, clock=Clock())
    store.attach("T-0001", report(), audited_sha=SHA_A, dirty_tree_at_audit=False)
    trail = tl.resolve_review_trail("D-0001", Governance(docs), store, SHA_A)
    assert [r.packet_id for r in trail.packets] == ["VP-T-0001-001"] and trail.dispatch is None   # no chat given


@pytest.mark.parametrize("start, problem", [("D-0099", "No decision D-0099"), ("T-0001", "Not a packet or decision"),
                                            ("VP-T-0001-009", "VP-T-0001-009 cannot be opened")])
def test_trail_problems_are_listed_not_raised(docs: Path, start: str, problem: str) -> None:
    _dispatched_task(docs)
    trail = tl.resolve_review_trail(start, Governance(docs), vf.EvidenceStore(docs), SHA_A)
    assert any(problem in p for p in trail.problems)
    assert trail.to_markdown().startswith(f"**Review trail for {start}**")


def test_a_packet_cited_under_another_task_is_flagged(docs: Path) -> None:
    _dispatched_task(docs)
    store = vf.EvidenceStore(docs, clock=Clock())
    store.attach("T-0009", report(), audited_sha=SHA_A, dirty_tree_at_audit=False)
    gov = Governance(docs)
    gov.activate("T-0001", HUMAN, note="Evidence VP-T-0009-001")
    trail = tl.resolve_review_trail("D-0002", gov, store, SHA_A)
    assert "VP-T-0009-001 belongs to T-0009, not T-0001" in trail.problems


def test_drawer_shows_the_snapshot_then_the_trail(docs: Path) -> None:
    _dispatched_task(docs)
    store = vf.EvidenceStore(docs, clock=Clock())
    store.attach("T-0001", report(blockers=("New circular dependencies",)), audited_sha=SHA_A,
                 dirty_tree_at_audit=False, reviewer_notes="cycle came from the exporter")
    trail = tl.resolve_review_trail("VP-T-0001-001", Governance(docs), store, SHA_B, GroupChat(docs))
    drawer = tl.drawer_markdown(trail, SHA_B)
    assert drawer.index("Freshness: **STALE**") < drawer.index("**Blockers (1)**") < drawer.index("**Review trail")
    assert "Baseline: `.mcp-auditor-baseline.json`" in drawer and "Linked decisions: not cited" in drawer


# =========================================================================== sharing and read-only guarantees


def test_sharing_a_packet_only_appends_one_chat_row(docs: Path) -> None:
    _dispatched_task(docs)
    store, chat = vf.EvidenceStore(docs, clock=Clock()), GroupChat(docs, clock=Clock())
    packet = store.attach("T-0001", report(warning=True), audited_sha=SHA_A, dirty_tree_at_audit=False)
    before = _hashes(docs)
    rows_before = len(chat.messages())
    ref = tl.resolve_packet(store, packet.packet_id, SHA_A, Governance(docs).list_decisions(), docs.parent)
    message = tl.share_packet(chat, ref)
    after = _hashes(docs)
    assert {k for k in before if before[k] != after.get(k)} == {"GROUP_CHAT.md"}   # queue, ledgers, packet unchanged
    assert set(after) == set(before) and len(chat.messages()) == rows_before + 1
    assert (message.sender, message.target, message.task_id) == (HUMAN, "", "T-0001")
    assert find_mentions(message.message) == []                                     # dispatches nothing
    for piece in ("Verification evidence for T-0001", "VP-T-0001-001", "PASSED_WITH_WARNINGS", SHA_A[:12],
                  "0 blocker(s), 1 advisory warning(s)", "Freshness when shared: CURRENT"):
        assert piece in message.message
    assert Governance(docs).get_task("T-0001").status is TaskStatus.APPROVED


def test_sharing_a_missing_packet_posts_nothing(docs: Path) -> None:
    chat = GroupChat(docs)
    with pytest.raises(vf.VerificationError):
        tl.share_packet(chat, tl.resolve_packet(vf.EvidenceStore(docs), "VP-T-0001-001", SHA_A))
    assert not chat.path.exists() or chat.messages() == []


def test_resolution_never_writes(docs: Path) -> None:
    _dispatched_task(docs)
    store = vf.EvidenceStore(docs, clock=Clock())
    store.attach("T-0001", report(), audited_sha=SHA_A, dirty_tree_at_audit=False)
    Governance(docs).activate("T-0001", HUMAN, note="VP-T-0001-001")
    before = _hashes(docs)
    for start in ("VP-T-0001-001", "D-0001", "D-0002", "D-0404", "VP-T-0404-001"):
        tl.drawer_markdown(tl.resolve_review_trail(start, Governance(docs), store, SHA_B, GroupChat(docs)), SHA_B)
    assert _hashes(docs) == before


def test_trace_links_stays_low_coupling() -> None:
    source = (PROJECT_ROOT / "src" / "orchestrator" / "trace_links.py").read_text(encoding="utf-8")
    assert "projects.mcp_auditor" not in source and "streamlit" not in source and "open(" not in source


def test_version_is_0_1_3() -> None:
    assert __version__ == "0.1.3"


# =========================================================================== Streamlit


def _seed(docs: Path) -> None:
    _dispatched_task(docs)
    vf.EvidenceStore(docs).attach("T-0001", report(), audited_sha=SHA_A, dirty_tree_at_audit=False)
    Governance(docs).activate("T-0001", HUMAN, note="Verification evidence VP-T-0001-001")


def test_page_chat_feed_shows_pill_and_snapshot_drawer(page_docs: Path) -> None:
    _seed(page_docs)
    GroupChat(page_docs).post("Lot", "Checked VP-T-0001-001: no blockers. @claude", task_id="T-0001")
    at = _app()
    assert not at.exception
    assert any("`VP-T-0001-001` · audited" in m.value and "badge[PASSED]" in m.value for m in at.markdown)
    assert any(e.label == "Packet snapshot · VP-T-0001-001" for e in at.expander)
    assert any("**Review trail for VP-T-0001-001**" in m.value for m in at.markdown)


def test_page_share_button_and_decision_history(page_docs: Path) -> None:
    _seed(page_docs)
    queue_before = (page_docs / "APPROVAL_QUEUE.md").read_bytes()
    at = _app()
    assert "Evidence (live)" in at.dataframe[-1].value.columns
    assert any("**Review trail for D-0002**" in m.value for m in at.markdown)
    next(b for b in at.button if b.label == "Share to Group Chat").click()
    at.run()
    assert not at.exception and any("Shared VP-T-0001-001 in the group chat" in s.value for s in at.success)
    assert GroupChat(page_docs).messages()[-1].message.startswith("Verification evidence for T-0001")
    assert (page_docs / "APPROVAL_QUEUE.md").read_bytes() == queue_before
    assert json.loads((page_docs / "evidence/T-0001/VP-T-0001-001.json").read_text(encoding="utf-8"))["task_id"] \
        == "T-0001"
