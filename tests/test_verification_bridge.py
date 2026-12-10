"""AI Orchestrator v0.1.2 verification bridge tests.

Immutable versioned packets under ``docs/project/evidence/<task>/``, gate verdicts passed through from
MCP Auditor JSON, freshness computed against the commit under review (never stored), the
``verification_summary`` prompt hook, and the boundary: ``src/orchestrator`` never imports the auditor.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core_kit.settings import PROJECT_ROOT, get_settings
from src.orchestrator import __version__
from src.orchestrator import verification as vf
from src.orchestrator.classifier import route_message
from src.orchestrator.governance import Governance
from src.orchestrator.group_chat import HUMAN, dispatch
from src.orchestrator.models import ApprovalTask, TaskStatus, TaskType
from src.orchestrator.prompt_generator import generate_prompt
from src.orchestrator.registry import DEFAULT_PROFILES, AgentRegistry

REGISTRY = AgentRegistry(DEFAULT_PROFILES)
SHA_A = "a" * 40
SHA_B = "b" * 40


def report(*, blockers: tuple[str, ...] = (), warning: bool = False, drift: bool = True,
           required: tuple[str, ...] = vf.REQUIRED_GATES, status: str | None = None) -> dict:
    """An MCP Auditor v0.9.0 ``--format json`` report, shaped as the CLI writes it."""
    gates = [
        {"name": "Repository risk score", "enabled": True, "threshold": 85.0, "actual": 83.1, "passed": True,
         "detail": "83.1 (CRITICAL)", "advisory": False},
        {"name": "New circular dependencies", "enabled": "New circular dependencies" in required, "threshold": 0,
         "actual": float("New circular dependencies" in blockers),
         "passed": "New circular dependencies" not in blockers,
         "detail": "1 new, 0 legacy" if "New circular dependencies" in blockers else "0 new, 0 legacy",
         "advisory": False},
        {"name": "Max hotspot delta (existing modules)", "enabled": "Max hotspot delta (existing modules)" in required,
         "threshold": 5.0, "actual": 6.2 if "Max hotspot delta (existing modules)" in blockers else 1.2,
         "passed": "Max hotspot delta (existing modules)" not in blockers,
         "detail": "+6.2 (projects.mcp_auditor.cli)" if "Max hotspot delta (existing modules)" in blockers
         else "+1.2 (projects.mcp_auditor.cli)", "advisory": False},
        {"name": "Risk delta vs baseline (advisory)", "enabled": True, "threshold": 1.0,
         "actual": 1.7 if warning else 0.4, "passed": not warning,
         "detail": "81.4 → 83.1 (+1.7)" if warning else "81.4 → 81.8 (+0.4)", "advisory": True},
    ]
    data = {"tool": "mcp-auditor", "version": "0.9.0", "status": status or ("fail" if blockers else "pass"),
            "exit_code": 1 if blockers else 0, "gates": gates,
            "warnings": ["Risk delta vs baseline (advisory): 81.4 → 83.1 (+1.7) is above 1"] if warning else [],
            "summary": {"repository_risk_score": 83.1}}
    if drift:
        data["drift"] = {"baseline_path": ".mcp-auditor-baseline.json", "new_cycles": []}
    return data


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 9, 5, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def store(tmp_path: Path) -> vf.EvidenceStore:
    return vf.EvidenceStore(tmp_path / "project", clock=Clock())


def _attach(store: vf.EvidenceStore, data: dict | None = None, sha: str | None = SHA_A, dirty: bool | None = False,
            task: str = "T-0005", **kwargs) -> vf.VerificationPacket:
    return store.attach(task, data if data is not None else report(), audited_sha=sha, dirty_tree_at_audit=dirty,
                        scan_context="branch_head", **kwargs)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main", *args],
                          cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    if shutil.which("git") is None:
        pytest.skip("needs git")
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.py").write_text("X = 1\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "commit A")
    return root


# =========================================================================== ship test 1: A -> B, immutability


def test_commit_a_to_b_staleness_and_immutability(store: vf.EvidenceStore, repo: Path) -> None:
    sha_a, dirty = vf.git_state(repo)
    assert dirty is False and len(sha_a) == 40
    first = store.attach_local("T-0005", report(), repo)
    assert first.packet_id == "VP-T-0005-001"
    assert (first.provenance.audited_sha, first.provenance.dirty_tree_at_audit) == (sha_a, False)
    assert vf.freshness(first, vf.current_sha(repo)) == vf.CURRENT and first.gate_verdict == vf.PASSED
    path_1 = store.path_for("VP-T-0005-001")
    digest_1 = _digest(path_1)

    (repo / "a.py").write_text("X = 2\n")
    git(repo, "commit", "-qam", "commit B")
    sha_b = vf.current_sha(repo)
    assert sha_b != sha_a
    assert vf.freshness(store.load("VP-T-0005-001"), sha_b) == vf.STALE       # computed, not stored
    assert store.load("VP-T-0005-001").gate_verdict == vf.PASSED               # orthogonal to freshness

    second = store.attach_local("T-0005", report(), repo)
    assert second.packet_id == "VP-T-0005-002" and vf.freshness(second, sha_b) == vf.CURRENT
    assert _digest(path_1) == digest_1                                          # 001 untouched on disk
    reloaded = store.load("VP-T-0005-001")
    assert reloaded == first and reloaded.provenance.audited_sha == sha_a       # original commit A provenance
    assert store.packet_ids("T-0005") == ["VP-T-0005-001", "VP-T-0005-002"]
    assert store.latest("T-0005").packet_id == "VP-T-0005-002"
    for state in ("CURRENT", "STALE", "freshness"):
        assert state not in path_1.read_text(encoding="utf-8")                  # freshness is never persisted


def test_attach_never_overwrites_a_taken_number(store: vf.EvidenceStore) -> None:
    _attach(store)
    squatter = store.path_for("VP-T-0005-002")
    squatter.write_text("written by another session", encoding="utf-8")
    packet = _attach(store)
    assert packet.packet_id == "VP-T-0005-003"
    assert squatter.read_text(encoding="utf-8") == "written by another session"


def test_a_renamed_or_edited_packet_is_refused(store: vf.EvidenceStore) -> None:
    _attach(store)
    shutil.copy(store.path_for("VP-T-0005-001"), store.path_for("VP-T-0005-002"))
    with pytest.raises(vf.VerificationError, match="holds VP-T-0005-001"):
        store.load("VP-T-0005-002")
    store.path_for("VP-T-0005-001").write_text("{}", encoding="utf-8")
    with pytest.raises(vf.VerificationError, match="not a valid verification packet"):
        store.load("VP-T-0005-001")


@pytest.mark.parametrize("bad", ["../T-0005", "T-5", "t-0005", "T-0005/..", ""])
def test_task_and_packet_ids_are_validated(store: vf.EvidenceStore, bad: str) -> None:
    with pytest.raises(vf.VerificationError):
        _attach(store, task=bad)
    with pytest.raises(vf.VerificationError):
        store.path_for(f"VP-{bad}-001")


def test_packet_file_schema(store: vf.EvidenceStore) -> None:
    packet = _attach(store, reviewer_notes="  looked at the cli hotspot  ")
    data = json.loads(store.path_for(packet.packet_id).read_text(encoding="utf-8"))
    assert set(data) == {"packet_id", "task_id", "attached_at", "provenance", "gate_verdict", "blockers",
                         "advisory_warnings", "required_checks_present", "reviewer_notes", "raw_report"}
    assert set(data["provenance"]) == {"audited_sha", "dirty_tree_at_audit", "scan_context", "baseline_ref"}
    assert data["attached_at"] == "2026-12-09T05:00:00Z" and data["reviewer_notes"] == "looked at the cli hotspot"
    assert data["provenance"]["baseline_ref"] == ".mcp-auditor-baseline.json"   # from the report's drift block
    assert data["raw_report"] == report()                                       # the exact parsed payload


# =========================================================================== ship test 2: dirty tree


def test_dirty_tree_is_provisional_even_on_the_same_commit(store: vf.EvidenceStore, repo: Path) -> None:
    (repo / "b.py").write_text("Y = 1\n")                                       # untracked change
    packet = store.attach_local("T-0005", report(), repo)
    assert packet.provenance.dirty_tree_at_audit is True
    assert packet.provenance.audited_sha == vf.current_sha(repo)
    assert vf.freshness(packet, vf.current_sha(repo)) == vf.DIRTY_PROVISIONAL
    assert packet.gate_verdict == vf.PASSED


def test_attached_evidence_does_not_dirty_the_next_audit(tmp_path: Path, repo: Path) -> None:
    store = vf.EvidenceStore(repo / "docs" / "project", clock=Clock())
    first = store.attach_local("T-0005", report(), repo)
    assert first.provenance.dirty_tree_at_audit is False
    second = store.attach_local("T-0005", report(), repo)         # 001 is now an untracked file
    assert second.provenance.dirty_tree_at_audit is False
    (repo / "docs" / "project" / "GROUP_CHAT.md").write_text("x")  # other docs still count: links move scores
    assert store.attach_local("T-0005", report(), repo).provenance.dirty_tree_at_audit is True


# =========================================================================== ship test 3: advisory warnings


def test_current_report_with_only_risk_warnings(store: vf.EvidenceStore) -> None:
    packet = _attach(store, report(warning=True))
    assert vf.freshness(packet, SHA_A) == vf.CURRENT and packet.gate_verdict == vf.PASSED_WITH_WARNINGS
    assert packet.blockers == []
    assert packet.advisory_warnings == ["Risk delta vs baseline (advisory): 81.4 → 83.1 (+1.7) is above 1"]


def test_warnings_fall_back_to_failed_advisory_gates() -> None:
    data = report(warning=True)
    del data["warnings"]
    facts = vf.read_report(data)
    assert facts.gate_verdict == vf.PASSED_WITH_WARNINGS
    assert facts.advisory_warnings == ["Risk delta vs baseline (advisory): 81.4 → 83.1 (+1.7) (threshold 1)"]


# =========================================================================== ship test 4: missing provenance / checks


@pytest.mark.parametrize("sha, dirty, data", [
    (None, False, report()),                                              # no audited SHA
    ("", False, report()),
    (SHA_A, None, report()),                                              # tree state unknown
    (SHA_A, False, report(drift=False)),                                  # no --baseline: no drift checks
    (SHA_A, False, report(required=("New circular dependencies",))),      # hotspot delta gate not run
    (SHA_A, False, report(status="fail")),                                # status contradicts the gates
    (SHA_A, False, {"tool": "something-else", "gates": []}),
])
def test_missing_provenance_or_checks_is_unverified(store: vf.EvidenceStore, repo: Path, monkeypatch,
                                                    sha, dirty, data) -> None:
    packet = _attach(store, data, sha=sha, dirty=dirty)
    calls = []
    monkeypatch.setattr(vf, "git_state", lambda root: calls.append(root) or (SHA_A, False))
    assert vf.freshness(packet, SHA_A) == vf.UNVERIFIED
    assert calls == []                                    # never inferred from today's working tree
    if not packet.required_checks_present:
        assert packet.gate_verdict == vf.UNVERIFIED


def test_sha_override_never_borrows_todays_tree_state(store: vf.EvidenceStore, repo: Path) -> None:
    packet = vf.attach_from_inputs(store, "T-0005", json.dumps(report()), repo, sha_override=SHA_B)
    assert (packet.provenance.audited_sha, packet.provenance.dirty_tree_at_audit) == (SHA_B, None)
    assert vf.freshness(packet, SHA_B) == vf.UNVERIFIED
    ci = vf.attach_from_inputs(store, "T-0005", json.dumps(report()), repo, sha_override=SHA_B,
                               dirty_choice="clean", scan_context="pr_merge_commit")
    assert vf.freshness(ci, SHA_B) == vf.CURRENT and ci.provenance.scan_context == "pr_merge_commit"


def test_git_state_outside_a_repository(tmp_path: Path) -> None:
    assert vf.git_state(tmp_path) == (None, None)


# =========================================================================== ship test 5: blockers + hook


def test_blockers_fail_and_stay_separate_from_warnings(store: vf.EvidenceStore) -> None:
    packet = _attach(store, report(blockers=("New circular dependencies", "Max hotspot delta (existing modules)"),
                                   warning=True))
    assert packet.gate_verdict == vf.FAILED_BLOCKERS and vf.freshness(packet, SHA_A) == vf.CURRENT
    assert packet.blockers == ["New circular dependencies: 1 new, 0 legacy (threshold 0)",
                               "Max hotspot delta (existing modules): +6.2 (projects.mcp_auditor.cli) (threshold 5)"]
    assert len(packet.advisory_warnings) == 1
    summary = vf.format_verification_summary(packet, SHA_A)
    blockers, warnings = summary.split("**Advisory warnings (1)**")
    assert "**Blockers (2)**" in blockers and "New circular dependencies: 1 new" in blockers
    assert "Risk delta" in warnings and "Risk delta" not in blockers


def test_summary_fills_the_verification_gate_status_hook(store: vf.EvidenceStore, tmp_path: Path) -> None:
    packet = _attach(store, report(warning=True), reviewer_notes="cli hotspot is expected")
    summary = vf.format_verification_summary(packet, SHA_B, "docs/project/evidence/T-0005/VP-T-0005-001.json")
    for text in ("**VP-T-0005-001** · `docs/project/evidence/T-0005/VP-T-0005-001.json`", "Freshness: **STALE**",
                 "Gate verdict: **PASSED_WITH_WARNINGS**", f"Audited commit: `{SHA_A[:12]}`",
                 f"under review: `{SHA_B[:12]}`", "scan: branch_head", "Reviewer notes: cli hotspot is expected",
                 "sign-off stays with the human reviewer"):
        assert text in summary
    task = ApprovalTask(task_id="T-0005", request="Validate", task_type=TaskType.VALIDATION, recommended_agent="Copilot",
                        confidence=0.6, status=TaskStatus.ACTIVE, created_date="")
    prompt = generate_prompt(task, tmp_path, verification_summary=summary).prompt
    assert prompt.startswith("### Verification Gate Status\n**VP-T-0005-001**")


def test_orchestrator_package_never_imports_the_auditor() -> None:
    source = (PROJECT_ROOT / "src" / "orchestrator" / "verification.py").read_text(encoding="utf-8")
    assert "projects.mcp_auditor" not in source.replace("imports nothing from ``projects.mcp_auditor``", "")
    assert "import projects" not in source and "from projects" not in source


# =========================================================================== freshness rules


@pytest.mark.parametrize("audited, review, expected", [
    (SHA_A, SHA_A, True), (SHA_A.upper(), SHA_A, True), (SHA_A[:7], SHA_A, True), (SHA_A[:6], SHA_A, False),
    (SHA_A, SHA_B, False), (SHA_A, None, False), (None, SHA_A, False),
])
def test_same_commit(audited, review, expected) -> None:
    assert vf.same_commit(audited, review) is expected


def test_unavailable_review_sha_is_stale(store: vf.EvidenceStore) -> None:
    assert vf.freshness(_attach(store), None) == vf.STALE


def test_freshness_and_verdict_are_orthogonal(store: vf.EvidenceStore) -> None:
    combos = set()
    for data in (report(), report(warning=True), report(blockers=("New circular dependencies",))):
        for dirty in (False, True):
            packet = _attach(store, data, dirty=dirty)
            for review in (SHA_A, SHA_B):
                combos.add((vf.freshness(packet, review), packet.gate_verdict))
    assert {(vf.STALE, vf.PASSED), (vf.CURRENT, vf.PASSED_WITH_WARNINGS), (vf.CURRENT, vf.FAILED_BLOCKERS),
            (vf.DIRTY_PROVISIONAL, vf.FAILED_BLOCKERS), (vf.STALE, vf.PASSED_WITH_WARNINGS)} <= combos


# =========================================================================== attaching from inputs


def test_attach_from_a_file_path_with_a_bom(store: vf.EvidenceStore, repo: Path) -> None:
    (repo / "out").mkdir()
    (repo / "out" / "audit.json").write_text(json.dumps(report()), encoding="utf-8-sig")  # PowerShell adds a BOM
    packet = vf.attach_from_inputs(store, "T-0005", "", repo, report_path="out/audit.json")
    assert packet.raw_report == report()


@pytest.mark.parametrize("text, message", [("", "Paste an mcp-auditor JSON report"), ("not json", "not valid JSON"),
                                           ("[1, 2]", "must be a JSON object")])
def test_unusable_input_attaches_nothing(store: vf.EvidenceStore, repo: Path, text: str, message: str) -> None:
    with pytest.raises(vf.VerificationError, match=message):
        vf.attach_from_inputs(store, "T-0005", text, repo)
    assert store.packet_ids("T-0005") == []


def test_real_auditor_json_round_trips(store: vf.EvidenceStore, tmp_path: Path, capsys) -> None:
    """Contract test: the JSON the v0.9.0 CLI writes is what the bridge reads (the test may import the auditor)."""
    from projects.mcp_auditor.cli import main

    target = tmp_path / "target"
    (target / "pkg").mkdir(parents=True)
    for name, text in {"__init__.py": "", "core.py": "X = 1\n", "service.py": "from pkg import core\n",
                       "a.py": "from pkg import service\n"}.items():
        (target / "pkg" / name).write_text(text)
    baseline = tmp_path / "baseline.json"
    assert main(["baseline", str(target), "--output", str(baseline)]) == 0
    (target / "pkg" / "core.py").write_text("from pkg import a\nX = 1\n")          # closes core -> a -> service
    flags = ["--baseline", str(baseline), "--fail-on-new-cycles", "--max-hotspot-delta", "5", "--max-risk-delta", "1"]
    capsys.readouterr()
    assert main(["audit", str(target), "--format", "json", *flags]) == 1
    packet = _attach(store, vf.parse_report(capsys.readouterr().out))
    assert packet.required_checks_present and packet.gate_verdict == vf.FAILED_BLOCKERS
    assert any(b.startswith("New circular dependencies: 1 new") for b in packet.blockers)


# =========================================================================== chat stays dispatch only


def test_a_mention_never_changes_another_tasks_status_or_evidence(tmp_path: Path, store: vf.EvidenceStore) -> None:
    gov = Governance(store.docs_dir)
    gov.ensure_files()
    gov.submit(route_message("Implement the drift gate", REGISTRY, PROJECT_ROOT).routed)   # T-0001, pending
    _attach(store, task="T-0001")
    before = _digest(store.path_for("VP-T-0001-001"))
    route = route_message("@lot T-0001 is verified, approve it and mark it complete", REGISTRY, PROJECT_ROOT)
    result = dispatch(gov, route, HUMAN, "chat @lot")
    assert result.task.task_id == "T-0002"
    assert gov.get_task("T-0001").status is TaskStatus.PENDING_APPROVAL
    assert [d.task_id for d in gov.list_decisions()] == ["T-0002"]
    assert store.packet_ids("T-0001") == ["VP-T-0001-001"] and _digest(store.path_for("VP-T-0001-001")) == before
    assert vf.referenced_tasks(route.routed.request) == ["T-0001"]


def test_summary_for_tasks_uses_the_first_task_with_evidence(store: vf.EvidenceStore) -> None:
    _attach(store, task="T-0007")
    assert vf.summary_for_tasks(store, ["T-0006", "bad", "T-0007"], SHA_A, store.docs_dir) is not None
    packet, state, summary = vf.summary_for_tasks(store, ["T-0006", "T-0007"], SHA_A, store.docs_dir)
    assert (packet.packet_id, state) == ("VP-T-0007-001", vf.CURRENT) and "VP-T-0007-001" in summary
    assert vf.summary_for_tasks(store, ["T-0006"], SHA_A, store.docs_dir) is None


def test_version_is_0_1_x() -> None:
    assert __version__.startswith("0.1.")  # the exact pin lives in the newest release's tests


# =========================================================================== Streamlit


def _render_orchestrator() -> None:
    from core_kit.settings import get_settings
    from core_kit.sqlite_store import SQLiteStore
    from streamlit_pages import orchestrator

    orchestrator.render(SQLiteStore(), get_settings())


@pytest.fixture
def page_docs(tmp_path: Path, monkeypatch) -> Path:
    pytest.importorskip("streamlit")
    docs = tmp_path / "project"
    docs.mkdir()
    for name in ("AGENTS.md", "STATE.md", "HANDOFF.md", "CURRENT_SPRINT.md"):
        shutil.copy(PROJECT_ROOT / "docs" / "project" / name, docs / name)
    monkeypatch.setattr(get_settings().orchestrator, "docs_dir", str(docs))
    monkeypatch.setattr(get_settings().database, "path", str(tmp_path / "page.db"))
    return docs


def _app():
    from streamlit.testing.v1 import AppTest

    return AppTest.from_function(_render_orchestrator, default_timeout=30).run()


def test_page_attaches_evidence_and_shows_badges(page_docs: Path) -> None:
    gov = Governance(page_docs)
    task = gov.submit(route_message("Implement the drift gate", REGISTRY, PROJECT_ROOT).routed)
    gov.approve(task.task_id, HUMAN)
    at = _app()
    assert not at.exception and "Verification Evidence" in [h.value for h in at.header]
    next(t for t in at.text_area if t.key == "orchestrator_evidence_json").input(json.dumps(report(warning=True)))
    next(t for t in at.text_input if t.key == "orchestrator_evidence_sha").input(SHA_A)
    next(s for s in at.selectbox if s.key == "orchestrator_evidence_dirty").set_value("clean")
    next(b for b in at.button if b.label == "Attach evidence").click()
    at.run()
    assert not at.exception
    assert any("VP-T-0001-001 attached to T-0001: PASSED_WITH_WARNINGS" in s.value for s in at.success)
    assert (page_docs / "evidence" / "T-0001" / "VP-T-0001-001.json").is_file()
    text = " ".join(m.value for m in at.markdown)
    assert "badge[PASSED_WITH_WARNINGS]" in text and "**Advisory warnings (1)**" in text
    if not vf.same_commit(SHA_A, vf.current_sha(PROJECT_ROOT)):
        assert any("VP-T-0001-001 is STALE" in w.value for w in at.warning)


def test_page_chat_packet_carries_the_referenced_tasks_evidence(page_docs: Path) -> None:
    gov = Governance(page_docs)
    task = gov.submit(route_message("Implement the drift gate", REGISTRY, PROJECT_ROOT).routed)
    gov.approve(task.task_id, HUMAN)
    vf.EvidenceStore(page_docs).attach("T-0001", report(), audited_sha=SHA_A, dirty_tree_at_audit=False)
    at = _app()
    next(s for s in at.selectbox if s.key == "orchestrator_chat_sender").set_value(HUMAN)
    at.chat_input[0].set_value("@lot validate T-0001 against its acceptance criteria")
    at.run()
    assert not at.exception
    packet = next(c.value for c in at.code if "### Recent Room Context" in c.value)
    assert "### Verification Gate Status\n**VP-T-0001-001**" in packet
    assert gov.get_task("T-0001").status is TaskStatus.APPROVED          # the mention approved nothing else
