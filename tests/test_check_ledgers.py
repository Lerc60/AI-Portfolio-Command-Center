"""scripts/check_ledgers.py: read-only governance validation, one deterministic fixture per finding type."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from src.orchestrator.classifier import route_message
from src.orchestrator.governance import Governance
from src.orchestrator.group_chat import HUMAN, GroupChat, dispatch
from src.orchestrator.registry import DEFAULT_PROFILES, AgentRegistry
from src.orchestrator.verification import EvidenceStore

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_ledgers", ROOT / "scripts" / "check_ledgers.py")
cl = importlib.util.module_from_spec(_spec)
sys.modules["check_ledgers"] = cl  # dataclasses look the module up while it loads
_spec.loader.exec_module(cl)
REGISTRY = AgentRegistry(DEFAULT_PROFILES)


class Clock:
    def __init__(self) -> None:
        from datetime import datetime
        self.now = datetime(2026, 12, 9, 1, 0)

    def __call__(self):
        from datetime import timedelta
        self.now += timedelta(minutes=1)
        return self.now


def _report() -> dict:
    gate = {"enabled": True, "passed": True, "advisory": False}
    return {"tool": "mcp-auditor", "status": "pass", "warnings": [], "drift": {"baseline_path": "b.json"},
            "gates": [{**gate, "name": "New circular dependencies"},
                      {**gate, "name": "Max hotspot delta (existing modules)"}]}


@pytest.fixture
def docs(tmp_path: Path) -> Path:
    """T-0001 dispatched (D-0001), evidence attached, activated citing it (D-0002), completed (D-0003);
    a chat reply citing the packet; T-0002 pending. All files LF."""
    folder = tmp_path / "project"
    gov, chat = Governance(folder, clock=Clock()), GroupChat(folder, clock=Clock())
    gov.ensure_files()
    route = route_message("@claude Implement the drift gate", REGISTRY, ROOT)
    task = dispatch(gov, route, HUMAN, "chat @claude").task
    chat.post(HUMAN, "@claude Implement the drift gate", target="@claude", task_id=task.task_id)
    EvidenceStore(folder).attach("T-0001", _report(), audited_sha="a" * 40, dirty_tree_at_audit=False)
    gov.activate("T-0001", HUMAN, note="Verification evidence VP-T-0001-001")
    gov.complete("T-0001", HUMAN)
    chat.post("Claude", "Done, see VP-T-0001-001. @lot", task_id="T-0001")
    gov.submit(route_message("Write the README", REGISTRY, ROOT).routed)
    for path in folder.glob("*.md"):  # LF baseline, whatever the OS wrote
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    return folder


def _run(docs: Path, capsys, *flags: str) -> tuple[int, dict]:
    code = cl.main(["--docs", str(docs), "--format", "json", *flags])
    out = json.loads(capsys.readouterr().out)
    return code, {c["name"]: c for c in out["checks"]} | {"result": out["result"]}


def _line(docs: Path, name: str, needle: str) -> int:
    return next(n for n, line in enumerate((docs / name).read_text(encoding="utf-8").splitlines(), 1) if needle in line)


def _edit(docs: Path, name: str, old: str, new: str) -> None:
    path = docs / name
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")


def _failures(checks: dict, name: str) -> list[dict]:
    return checks[name]["failures"]


def _hashes(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


# --------------------------------------------------------------------------- clean


def test_clean_ledgers_pass_and_nothing_is_written(docs: Path, capsys) -> None:
    before = _hashes(docs)
    code, checks = _run(docs, capsys)
    assert code == cl.EXIT_PASS and checks.pop("result") == "PASS"
    assert {c["status"] for c in checks.values()} == {"PASS"}, checks
    assert checks["duplicate_decision_ids"]["info"] == "3 ids" and checks["packet_references"]["info"] == "2 citations"
    assert len(checks) == 11
    assert _hashes(docs) == before


def test_text_report_ends_with_the_result(docs: Path, capsys) -> None:
    assert cl.main(["--docs", str(docs)]) == cl.EXIT_PASS
    assert capsys.readouterr().out.rstrip().endswith("RESULT: PASS")


# --------------------------------------------------------------------------- 1-2 ids


def test_duplicate_decision_id_names_both_lines(docs: Path, capsys) -> None:
    first = _line(docs, "DECISIONS.md", "| D-0002 |")
    _edit(docs, "DECISIONS.md", "| D-0003 |", "| D-0002 |")
    code, checks = _run(docs, capsys)
    (f,) = _failures(checks, "duplicate_decision_ids")
    assert code == cl.EXIT_FAIL and checks["result"] == "FAIL"
    assert (f["file"], f["line"], f["ids"]) == ("DECISIONS.md", first + 1, ["D-0002"])
    assert f["message"] == f"duplicate id (first at line {first})"


def test_decision_id_gap(docs: Path, capsys) -> None:
    _edit(docs, "DECISIONS.md", "| D-0003 |", "| D-0007 |")
    _, checks = _run(docs, capsys)
    (f,) = _failures(checks, "duplicate_decision_ids")
    assert f["ids"] == ["D-0007"] and f["message"] == "out of sequence: expected D-0003"
    assert f["line"] == _line(docs, "DECISIONS.md", "| D-0007 |")


def test_duplicate_task_id(docs: Path, capsys) -> None:
    _edit(docs, "APPROVAL_QUEUE.md", "| T-0002 |", "| T-0001 |")
    _, checks = _run(docs, capsys)
    assert [f["ids"] for f in _failures(checks, "duplicate_task_ids")] == [["T-0001"]]
    assert "duplicate id" in _failures(checks, "duplicate_task_ids")[0]["message"]


# --------------------------------------------------------------------------- 3 transitions, 8 reconciliation


def test_invalid_transition(docs: Path, capsys) -> None:
    _edit(docs, "DECISIONS.md", "| ACTIVATE |", "| ARCHIVE |")
    _, checks = _run(docs, capsys)
    f = _failures(checks, "transitions")[0]
    assert (f["line"], f["ids"]) == (_line(docs, "DECISIONS.md", "| D-0002 |"), ["D-0002", "T-0001"])
    assert f["message"] == "ARCHIVE is not allowed from APPROVED"


def test_queue_status_drift(docs: Path, capsys) -> None:
    _edit(docs, "APPROVAL_QUEUE.md", "| PENDING_APPROVAL |", "| APPROVED |")
    _, checks = _run(docs, capsys)
    (f,) = _failures(checks, "reconciliation")
    assert (f["file"], f["line"], f["ids"]) == ("APPROVAL_QUEUE.md", _line(docs, "APPROVAL_QUEUE.md", "| T-0002 |"),
                                                ["T-0002"])
    assert f["message"] == "status APPROVED, but DECISIONS.md gives PENDING_APPROVAL"


# --------------------------------------------------------------------------- 4 packet references, 7 packet files


def test_cited_packet_missing(docs: Path, capsys) -> None:
    GroupChat(docs, clock=Clock()).post("Lot", "Re-checked VP-T-0001-002", task_id="T-0001")
    _, checks = _run(docs, capsys)
    (f,) = _failures(checks, "packet_references")
    assert f["file"] == "GROUP_CHAT.md" and f["ids"][1] == "VP-T-0001-002"
    assert f["line"] == _line(docs, "GROUP_CHAT.md", "VP-T-0001-002") and f["message"] == "cited packet file is missing"


def test_cited_packet_in_a_decision_that_does_not_open(docs: Path, capsys) -> None:
    EvidenceStore(docs).path_for("VP-T-0001-001").write_text("{broken", encoding="utf-8")
    _, checks = _run(docs, capsys)
    decision = [f for f in _failures(checks, "packet_references") if f["file"] == "DECISIONS.md"]
    assert decision[0]["ids"] == ["D-0002", "VP-T-0001-001"] and "does not open" in decision[0]["message"]
    assert [f["ids"] for f in _failures(checks, "packet_files")] == [["VP-T-0001-001"]]


def test_stray_or_renamed_packet_file(docs: Path, capsys) -> None:
    store = EvidenceStore(docs)
    store.path_for("VP-T-0001-002").write_text(store.path_for("VP-T-0001-001").read_text(encoding="utf-8"),
                                               encoding="utf-8")
    (store.root / "T-0001" / "notes.json").write_text("{}", encoding="utf-8")
    _, checks = _run(docs, capsys)
    found = {f["ids"][0]: f["message"] for f in _failures(checks, "packet_files")}
    assert "holds VP-T-0001-001" in found["VP-T-0001-002"] and "not a packet file name" in found["notes"]


# --------------------------------------------------------------------------- 5 queue references, 6 active tasks


def test_references_to_unknown_tasks(docs: Path, capsys) -> None:
    _edit(docs, "DECISIONS.md", "| D-0003 | T-0001 |", "| D-0003 | T-0009 |")
    GroupChat(docs, clock=Clock()).post("Lot", "Looking at it", task_id="T-0042")
    _, checks = _run(docs, capsys)
    found = {(f["file"], tuple(f["ids"])) for f in _failures(checks, "queue_references")}
    assert ("DECISIONS.md", ("D-0003", "T-0009")) in found
    assert any(file == "GROUP_CHAT.md" and ids[1] == "T-0042" for file, ids in found)


def test_active_tasks_drift(docs: Path, capsys) -> None:
    _edit(docs, "ACTIVE_TASKS.md", "| T-0001 | Claude | COMPLETED |", "| T-0001 | Claude | ACTIVE |")
    _, checks = _run(docs, capsys)
    (f,) = _failures(checks, "active_tasks")
    assert (f["file"], f["ids"]) == ("ACTIVE_TASKS.md", ["T-0001"])
    assert f["message"] == "status ACTIVE, but APPROVAL_QUEUE.md says COMPLETED"


def test_activated_task_missing_from_active_tasks(docs: Path, capsys) -> None:
    text = (docs / "ACTIVE_TASKS.md").read_text(encoding="utf-8")
    (docs / "ACTIVE_TASKS.md").write_text("\n".join(l for l in text.splitlines() if "| T-0001 |" not in l) + "\n",
                                          encoding="utf-8", newline="\n")
    _, checks = _run(docs, capsys)
    (f,) = _failures(checks, "active_tasks")
    assert (f["file"], f["line"], f["ids"]) == ("DECISIONS.md", _line(docs, "DECISIONS.md", "| D-0002 |"), ["T-0001"])


# --------------------------------------------------------------------------- 9 table integrity


def test_malformed_row_skips_dependent_checks(docs: Path, capsys) -> None:
    _edit(docs, "DECISIONS.md", "| D-0003 | T-0001 | COMPLETE |", "| D-0003 | T-0001 | COMPLETE | extra |")
    code, checks = _run(docs, capsys)
    (f,) = _failures(checks, "table_integrity")
    assert code == cl.EXIT_FAIL and (f["file"], f["ids"]) == ("DECISIONS.md", ["D-0003"])
    assert f["message"] == "row has 7 cells, expected 6" and f["line"] == _line(docs, "DECISIONS.md", "| extra |")
    assert checks["transitions"]["status"] == "SKIPPED" and "DECISIONS.md" in checks["transitions"]["skipped"]


def test_rows_the_parser_would_silently_drop(docs: Path, capsys) -> None:
    path = docs / "DECISIONS.md"
    path.write_text(path.read_text(encoding="utf-8") + "\n| D-0004 | T-0002 | APPROVE | Andrew | x | y |\n",
                    encoding="utf-8", newline="\n")
    _, checks = _run(docs, capsys)
    (f,) = _failures(checks, "table_integrity")
    assert f["ids"] == ["D-0004"] and "row outside the table" in f["message"]
    assert f["line"] == _line(docs, "DECISIONS.md", "| D-0004 |")


@pytest.mark.parametrize("name, damage, message", [
    ("GROUP_CHAT.md", lambda t: t + "\nNotes typed below the table\n", "text after the table"),
    ("APPROVAL_QUEUE.md", lambda t: t.replace("| Task ID |", "| Task |", 1), "no table with the header"),
    ("ACTIVE_TASKS.md", lambda t: t.replace("|---|---|---|---|", "|---|---|", 1), "separator row"),
])
def test_table_structure(docs: Path, capsys, name, damage, message) -> None:
    path = docs / name
    path.write_text(damage(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    _, checks = _run(docs, capsys)
    assert any(f["file"] == name and message in f["message"] for f in _failures(checks, "table_integrity"))


def test_missing_ledger_file(docs: Path, capsys) -> None:
    (docs / "ACTIVE_TASKS.md").unlink()
    code, checks = _run(docs, capsys)
    assert code == cl.EXIT_FAIL and any(f["file"] == "ACTIVE_TASKS.md" and f["message"] == "file is missing"
                                        for f in _failures(checks, "table_integrity"))


# --------------------------------------------------------------------------- 10 line endings, 11 conflict copies


def test_crlf_fails_with_its_first_line(docs: Path, capsys) -> None:
    path = docs / "DECISIONS.md"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    chat = docs / "GROUP_CHAT.md"
    lines = chat.read_bytes().split(b"\n")
    lines[4] += b"\r"
    chat.write_bytes(b"\n".join(lines))
    code, checks = _run(docs, capsys)
    found = {f["file"]: f for f in _failures(checks, "line_endings")}
    assert code == cl.EXIT_FAIL and found["DECISIONS.md"]["line"] == 1
    assert found["DECISIONS.md"]["message"].startswith("CRLF line endings")
    assert found["GROUP_CHAT.md"]["line"] == 5 and found["GROUP_CHAT.md"]["message"].startswith("mixed")


def test_allow_crlf_turns_line_endings_into_warnings(docs: Path, capsys) -> None:
    path = docs / "DECISIONS.md"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    code, checks = _run(docs, capsys, "--allow-crlf")
    assert code == cl.EXIT_PASS and checks["line_endings"]["status"] == "WARN"


@pytest.mark.parametrize("name", ["DECISIONS-ANDRE-PC.md", "APPROVAL_QUEUE (1).md", "GROUP_CHAT.md.tmp"])
def test_sync_conflict_copies(docs: Path, capsys, name: str) -> None:
    (docs / name).write_text("copy", encoding="utf-8")
    code, checks = _run(docs, capsys)
    assert code == cl.EXIT_FAIL and [f["file"] for f in _failures(checks, "conflict_copies")] == [name]


def test_undecodable_ledger_is_exit_2(docs: Path, capsys) -> None:
    (docs / "DECISIONS.md").write_bytes(b"\xff\xfe broken")
    assert cl.main(["--docs", str(docs)]) == cl.EXIT_UNREADABLE
    assert "cannot read a ledger" in capsys.readouterr().err
