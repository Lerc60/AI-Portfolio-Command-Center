"""AI Orchestrator governance tests: approval workflow, Markdown storage, decisions and the page."""
from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from core_kit.settings import PROJECT_ROOT, get_settings
from src.orchestrator.classifier import recommend_agent
from src.orchestrator.governance import (
    ACTIVE_COLUMNS, QUEUE_COLUMNS, QUEUE_FILE, Governance, GovernanceError, parse_table, render_table,
)
from src.orchestrator.models import TaskStatus, TaskType
from src.orchestrator.registry import DEFAULT_PROFILES, AgentRegistry

REGISTRY = AgentRegistry(DEFAULT_PROFILES)


class Clock:
    """A clock that advances one minute per call."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 8, 19, 0)

    def __call__(self) -> datetime:
        self.now += timedelta(minutes=1)
        return self.now


@pytest.fixture
def gov(tmp_path: Path) -> Governance:
    governance = Governance(tmp_path / "project", clock=Clock())
    governance.ensure_files()
    return governance


def _submit(gov: Governance, text: str = "the scanner crashes on names", agent: str = ""):
    return gov.submit(recommend_agent(text, REGISTRY, PROJECT_ROOT), assigned_agent=agent)


# --------------------------------------------------------------------------- Markdown storage


def test_table_round_trip_escapes_pipes_newlines_and_backslashes() -> None:
    columns = ["A", "B"]
    text = render_table("# Title\n\nIntro.", columns, [["x | y", "line 1\nline 2"], ["C:\\path\\", "\\|"]])
    preamble, rows = parse_table(text, columns)
    assert preamble == "# Title\n\nIntro.\n"
    assert rows == [{"A": "x | y", "B": "line 1\nline 2"}, {"A": "C:\\path\\", "B": "\\|"}]


def test_parse_errors() -> None:
    with pytest.raises(GovernanceError, match="No table"):
        parse_table("# nothing here\n", ["A"])
    with pytest.raises(GovernanceError, match="cells"):
        parse_table("| A | B |\n|---|---|\n| only one |\n", ["A", "B"])


def test_ensure_files_creates_empty_tables_once(gov: Governance) -> None:
    names = sorted(p.name for p in gov.docs_dir.iterdir())
    assert names == ["ACTIVE_TASKS.md", "APPROVAL_QUEUE.md", "DECISIONS.md"]
    assert "| Task ID | Assigned Agent | Status | Started Date |" in (gov.docs_dir / "ACTIVE_TASKS.md").read_text()
    assert "| Decision ID | Task ID | Decision | Approver | Date | Outcome |" in (
        gov.docs_dir / "DECISIONS.md").read_text()
    (gov.docs_dir / "DECISIONS.md").write_text("# Mine\n\n| Decision ID | Task ID | Decision | Approver | Date | "
                                              "Outcome |\n|---|---|---|---|---|---|\n", encoding="utf-8")
    gov.ensure_files()
    assert (gov.docs_dir / "DECISIONS.md").read_text().startswith("# Mine")  # existing files are left alone
    assert gov.list_tasks() == [] and gov.list_active() == [] and gov.list_decisions() == []


def test_project_governance_files_exist_and_parse() -> None:
    project = Governance(PROJECT_ROOT / "docs" / "project")
    for name in ("APPROVAL_QUEUE.md", "ACTIVE_TASKS.md", "DECISIONS.md"):
        assert (project.docs_dir / name).exists()
    project.list_tasks(), project.list_active(), project.list_decisions()  # all parse


# --------------------------------------------------------------------------- workflow


def test_submit_queues_pending_tasks(gov: Governance) -> None:
    first = _submit(gov)
    second = _submit(gov, "write the README | with a pipe\nand a newline", agent="Claude")
    assert (first.task_id, second.task_id) == ("T-0001", "T-0002")
    assert first.status is TaskStatus.PENDING_APPROVAL and first.task_type is TaskType.BUG_FIX
    assert (first.recommended_agent, first.assigned_agent) == ("Copilot", "Copilot")
    assert (second.recommended_agent, second.assigned_agent) == ("ChatGPT", "Claude")  # human override at submit
    assert first.created_date == "2026-12-08 19:01"
    reloaded = Governance(gov.docs_dir).list_tasks()
    assert [t.model_dump() for t in reloaded] == [first.model_dump(), second.model_dump()]
    assert gov.list_decisions() == []  # submitting is not a decision


def test_queue_file_has_the_brief_fields(gov: Governance) -> None:
    _submit(gov)
    text = (gov.docs_dir / "APPROVAL_QUEUE.md").read_text(encoding="utf-8")
    for field in ("Task ID", "Request", "Recommended Agent", "Confidence", "Reason", "Suggested Context Files",
                  "Status", "Created Date"):
        assert f" {field} |" in text
    assert "| T-0001 | the scanner crashes on names | Bug Fix | Copilot | Copilot | 0.60 |" in text
    assert "| PENDING_APPROVAL | 2026-12-08 19:01 |" in text


def test_full_lifecycle_records_every_decision(gov: Governance) -> None:
    task = _submit(gov)
    approve = gov.approve(task.task_id, "andre", agent="Claude", note="Claude knows this code")
    assert (approve.decision_id, approve.decision, approve.approver) == ("D-0001", "APPROVE", "andre")
    assert approve.outcome == "Approved for Claude: Claude knows this code"
    assert gov.get_task(task.task_id).status is TaskStatus.APPROVED
    assert gov.get_task(task.task_id).agent == "Claude"
    assert gov.list_active() == []                       # approval alone does not start work

    gov.activate(task.task_id, "andre")
    assert gov.list_active() == [{"Task ID": "T-0001", "Assigned Agent": "Claude", "Status": "ACTIVE",
                                  "Started Date": "2026-12-08 19:03"}]
    assert gov.get_task(task.task_id).started_date == "2026-12-08 19:03"
    gov.complete(task.task_id, "andre", note="fixed in 1a2b3c")
    assert gov.list_active()[0]["Status"] == "COMPLETED"
    gov.archive(task.task_id, "andre")
    assert gov.list_active()[0]["Status"] == "ARCHIVED"
    assert gov.get_task(task.task_id).status is TaskStatus.ARCHIVED
    assert [(d.decision_id, d.decision, d.outcome) for d in gov.list_decisions(task.task_id)] == [
        ("D-0001", "APPROVE", "Approved for Claude: Claude knows this code"),
        ("D-0002", "ACTIVATE", "Moved to ACTIVE with Claude"),
        ("D-0003", "COMPLETE", "Completed: fixed in 1a2b3c"),
        ("D-0004", "ARCHIVE", "Archived"),
    ]


def test_reject_then_archive(gov: Governance) -> None:
    task = _submit(gov)
    record = gov.reject(task.task_id, "andre", note="not now")
    assert (record.decision, record.outcome) == ("REJECT", "Rejected: not now")
    assert gov.allowed_actions(gov.get_task(task.task_id)) == ["archive"]
    gov.archive(task.task_id, "andre")
    assert gov.list_active() == []                       # a rejected task never becomes active


@pytest.mark.parametrize(("steps", "action"), [
    ([], "activate"), ([], "complete"), ([], "archive"),
    (["approve"], "approve"), (["approve"], "reject"), (["approve"], "complete"),
    (["reject"], "approve"), (["reject"], "activate"),
    (["approve", "activate"], "approve"), (["approve", "activate", "complete", "archive"], "reject"),
])
def test_invalid_transitions_are_refused(gov: Governance, steps: list[str], action: str) -> None:
    task = _submit(gov)
    for step in steps:
        getattr(gov, step)(task.task_id, "andre")
    before = (gov.docs_dir / "DECISIONS.md").read_text()
    with pytest.raises(GovernanceError, match="can only"):
        getattr(gov, action)(task.task_id, "andre")
    assert (gov.docs_dir / "DECISIONS.md").read_text() == before  # nothing recorded


def test_decisions_need_an_approver_and_a_known_task(gov: Governance) -> None:
    task = _submit(gov)
    with pytest.raises(GovernanceError, match="approver"):
        gov.approve(task.task_id, "   ")
    with pytest.raises(GovernanceError, match="Unknown task"):
        gov.approve("T-9999", "andre")
    assert gov.get_task(task.task_id).status is TaskStatus.PENDING_APPROVAL


def test_hand_edited_preamble_survives_writes(gov: Governance) -> None:
    path = gov.docs_dir / "APPROVAL_QUEUE.md"
    path.write_text(path.read_text().replace("# Approval Queue", "# Approval Queue\n\nMy note."), encoding="utf-8")
    _submit(gov)
    assert "My note." in path.read_text()
    assert not list(gov.docs_dir.glob("*.tmp"))          # atomic writes leave no temporary files


def test_ids_continue_after_hand_deleted_rows(gov: Governance) -> None:
    for _ in range(3):
        _submit(gov)
    path = gov.docs_dir / QUEUE_FILE
    preamble, rows = parse_table(path.read_text(encoding="utf-8"), QUEUE_COLUMNS)
    path.write_text(render_table(preamble, QUEUE_COLUMNS, [[r[c] for c in QUEUE_COLUMNS] for r in rows[1:2]]),
                    encoding="utf-8")                    # a human deletes T-0001 and T-0003 by hand
    assert _submit(gov).task_id == "T-0003"              # highest remaining id + 1


def test_ledgers_are_lf_even_where_text_writes_translate_newlines(tmp_path: Path, monkeypatch) -> None:
    """Regression: on Windows, Path.write_text without newline= writes "\\r\\n"; the ledgers must stay LF."""
    original = Path.write_text

    def windows_write_text(self, data, encoding=None, errors=None, newline=None):
        return original(self, data, encoding=encoding, errors=errors, newline="\r\n" if newline is None else newline)

    monkeypatch.setattr(Path, "write_text", windows_write_text)
    governance = Governance(tmp_path / "project", clock=Clock())
    governance.ensure_files()
    task = _submit(governance, "Implement a trend chart")
    governance.approve(task.task_id, "andre", note="line 1\r\nline 2 | x")
    governance.activate(task.task_id, "andre")
    for name in (QUEUE_FILE, "ACTIVE_TASKS.md", "DECISIONS.md"):
        assert b"\r" not in (governance.docs_dir / name).read_bytes(), name
    assert governance.list_decisions()[0].outcome == "Approved for Claude: line 1\nline 2 | x"


def test_active_columns_match_the_brief() -> None:
    assert ACTIVE_COLUMNS == ["Task ID", "Assigned Agent", "Status", "Started Date"]


def test_orchestrator_imports_nothing_from_mcp_auditor() -> None:
    import re

    for path in [*(PROJECT_ROOT / "src" / "orchestrator").glob("*.py"), PROJECT_ROOT / "streamlit_pages" / "orchestrator.py"]:
        imports = re.findall(r"^\s*(?:from|import)\s+([\w.]+)", path.read_text(encoding="utf-8"), re.MULTILINE)
        assert not [m for m in imports if m.startswith("projects")], path.name


# --------------------------------------------------------------------------- Streamlit


def _render_orchestrator() -> None:
    from core_kit.settings import get_settings
    from core_kit.sqlite_store import SQLiteStore
    from streamlit_pages import orchestrator

    orchestrator.render(SQLiteStore(), get_settings())


@pytest.fixture
def page_docs(tmp_path: Path, monkeypatch) -> Path:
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


def test_page_classifies_and_queues_a_request(page_docs: Path) -> None:
    at = _app()
    assert not at.exception
    assert any("approval queue is empty" in i.value for i in at.info)
    at.text_area[0].input("The scanner crashes when I enter a repository name")
    next(b for b in at.button if b.label == "Classify").click()
    at.run()
    assert not at.exception
    subheaders = [h.value for h in at.subheader]
    for heading in ("Classification Result", "Recommended Agent", "Confidence", "Suggested Context",
                    "Prompt Preview"):
        assert heading in subheaders
    # Bug Fix is listed by no agent in AGENTS.md, so it falls back to Claude at 0.60 x 0.75.
    assert next(m for m in at.metric if m.label == "Confidence").value == "45%"
    assert next(s for s in at.selectbox if s.key == "orchestrator_agent").value == "Claude"
    assert '<task id="DRAFT" type="Bug Fix">' in at.code[0].value        # Claude-style prompt preview
    assert "this prompt is a preview" in at.code[0].value

    next(b for b in at.button if b.label == "Submit to approval queue").click()
    at.run()
    assert not at.exception
    assert any("T-0001 added to the approval queue" in s.value for s in at.success)
    tasks = Governance(page_docs).list_tasks()
    assert [(t.task_id, t.status, t.agent) for t in tasks] == [("T-0001", TaskStatus.PENDING_APPROVAL, "Claude")]


def test_page_approval_workflow(page_docs: Path) -> None:
    governance = Governance(page_docs)
    governance.submit(recommend_agent("Implement a trend chart", REGISTRY, PROJECT_ROOT))
    at = _app()
    assert not at.exception
    approve = next(b for b in at.button if b.label == "Approve")
    assert approve.disabled                                     # no approver yet
    next(t for t in at.text_input if t.key == "orchestrator_approver").input("andre")
    at.run()
    next(b for b in at.button if b.label == "Approve").click()
    at.run()
    assert not at.exception
    assert any("D-0001: T-0001 → Approved for Claude." in s.value for s in at.success)
    next(b for b in at.button if b.label == "Move To Active").click()
    at.run()
    assert governance.get_task("T-0001").status is TaskStatus.ACTIVE
    assert "Active Tasks" in [h.value for h in at.header]
    next(b for b in at.button if b.label == "Copy Prompt").click()
    at.run()
    assert any("<task id=\"T-0001\" type=\"Implementation\">" in c.value for c in at.code)
    assert [d.label for d in at.get("download_button")] == ["Download prompt"]
    next(b for b in at.button if b.label == "Mark Complete").click()
    at.run()
    assert not at.exception
    assert [d.decision for d in governance.list_decisions()] == ["APPROVE", "ACTIVATE", "COMPLETE"]
    assert all(d.approver == "andre" for d in governance.list_decisions())


def test_page_reject(page_docs: Path) -> None:
    Governance(page_docs).submit(recommend_agent("Research hotspot tools", REGISTRY, PROJECT_ROOT))
    at = _app()
    next(t for t in at.text_input if t.key == "orchestrator_approver").input("andre")
    at.run()
    next(t for t in at.text_input if t.key == "orchestrator_note_T-0001").input("out of scope")
    at.run()
    next(b for b in at.button if b.label == "Reject").click()
    at.run()
    assert not at.exception
    record = Governance(page_docs).list_decisions()[0]
    assert (record.decision, record.outcome) == ("REJECT", "Rejected: out of scope")
