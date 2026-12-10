"""Read-only integrity check of the AI Orchestrator ledgers (pre-commit, and the D-0030 review).

    python scripts/check_ledgers.py [--docs docs/project] [--format text|json] [--allow-crlf]

Prints ``RESULT: PASS`` or ``RESULT: FAIL``; every finding names the file, the line number and the ids.
Exit codes: 0 pass, 1 fail, 2 a ledger file could not be opened. Nothing is ever written.

Checks:

1. ``duplicate_decision_ids``  D-xxxx unique, and numbered D-0001.. without gaps.
2. ``duplicate_task_ids``      T-xxxx unique, and numbered T-0001.. without gaps.
3. ``transitions``             Replaying DECISIONS.md through the governance rules gives only valid status changes.
4. ``packet_references``       ``VP-...`` ids cited in DECISIONS.md and GROUP_CHAT.md open, and match their file names.
5. ``queue_references``        Task ids in DECISIONS.md, ACTIVE_TASKS.md and GROUP_CHAT.md exist in APPROVAL_QUEUE.md.
6. ``active_tasks``            ACTIVE_TASKS.md lists exactly the activated tasks, with the queue's status.
7. ``packet_files``            Every packet file under evidence/ opens and matches its name (no strays or edits).
8. ``reconciliation``          Each task's status in APPROVAL_QUEUE.md equals its replayed status.
9. ``table_integrity``         Each ledger has its exact header, a separator, well-formed rows, and nothing
                               the parser would silently drop (rows after a blank line, text after the table).
10. ``line_endings``           LF only. ``--allow-crlf`` reports CRLF as a warning (before .gitattributes lands).
11. ``conflict_copies``        No sync conflict copies (DECISIONS-PC.md, DECISIONS (1).md) or leftover .md.tmp files.

Checks 1-8 need readable tables: a ledger that fails table integrity marks them SKIPPED instead of guessing.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.orchestrator.governance import (  # noqa: E402
    ACTIVE_COLUMNS, ACTIVE_FILE, DECISION_COLUMNS, DECISIONS_FILE, QUEUE_COLUMNS, QUEUE_FILE, TRANSITIONS, _cells,
)
from src.orchestrator.group_chat import CHAT_COLUMNS, CHAT_FILE  # noqa: E402
from src.orchestrator.models import TaskStatus  # noqa: E402
from src.orchestrator.verification import PACKET_ID, EvidenceStore, VerificationError  # noqa: E402

EXIT_PASS, EXIT_FAIL, EXIT_UNREADABLE = 0, 1, 2
LEDGERS: dict[str, list[str]] = {QUEUE_FILE: QUEUE_COLUMNS, ACTIVE_FILE: ACTIVE_COLUMNS,
                                 DECISIONS_FILE: DECISION_COLUMNS, CHAT_FILE: CHAT_COLUMNS}
ACTIONS = {"APPROVE": "approve", "REJECT": "reject", "ACTIVATE": "activate", "COMPLETE": "complete",
           "ARCHIVE": "archive"}
PACKET_TOKEN = re.compile(r"(?<![\w-])(VP-T-\d{4,}-\d{3,})(?![\w-])")


@dataclass
class Finding:
    file: str
    line: int          # 1-based; 0 = the whole file
    ids: list[str]
    message: str

    def __str__(self) -> str:
        where = f"{self.file}:{self.line}" if self.line else self.file
        return f"{where} [{', '.join(self.ids)}] {self.message}" if self.ids else f"{where} {self.message}"


@dataclass
class Check:
    name: str
    failures: list[Finding] = field(default_factory=list)
    warnings: list[Finding] = field(default_factory=list)
    skipped: str = ""
    info: str = ""

    @property
    def status(self) -> str:
        if self.skipped:
            return "SKIPPED"
        return "FAIL" if self.failures else ("WARN" if self.warnings else "PASS")


@dataclass
class Row:
    line: int
    cells: dict[str, str]


@dataclass
class Table:
    file: str
    rows: list[Row] = field(default_factory=list)
    ok: bool = True


class Unreadable(Exception):
    """A ledger file exists but cannot be opened or decoded: exit code 2."""


# =========================================================================== reading


def read_table(docs: Path, name: str, check: Check) -> Table:
    """Parse one ledger line by line, recording table-integrity failures with their line numbers."""
    table, columns, path = Table(name), LEDGERS[name], docs / name
    if not path.exists():
        check.failures.append(Finding(name, 0, [], "file is missing"))
        table.ok = False
        return table
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise Unreadable(f"{path}: {exc}") from None
    header = next((i for i, line in enumerate(lines) if line.strip().startswith("|") and _cells(line) == columns), None)
    if header is None:
        check.failures.append(Finding(name, 0, [], f"no table with the header | {' | '.join(columns)} |"))
        table.ok = False
        return table
    separator = lines[header + 1] if header + 1 < len(lines) else ""
    if not re.fullmatch(r"\s*\|(\s*:?-{3,}:?\s*\|){%d}\s*" % len(columns), separator):
        check.failures.append(Finding(name, header + 2, [], f"separator row missing or not {len(columns)} columns"))
        table.ok = False
    end = header + 2
    while end < len(lines) and lines[end].strip().startswith("|"):
        number, cells = end + 1, _cells(lines[end])
        if len(cells) != len(columns):
            check.failures.append(Finding(name, number, cells[:1], f"row has {len(cells)} cells, expected "
                                                                    f"{len(columns)}"))
            table.ok = False
        else:
            table.rows.append(Row(number, dict(zip(columns, cells, strict=True))))
        end += 1
    for index in range(end, len(lines)):
        text = lines[index].strip()
        if text.startswith("|"):
            check.failures.append(Finding(name, index + 1, _cells(lines[index])[:1],
                                          "row outside the table (after a blank or text line): the parser ignores it"))
            table.ok = False
        elif text:
            check.failures.append(Finding(name, index + 1, [], "text after the table: a rewrite or append would "
                                                               "drop or corrupt it"))
            table.ok = False
    return table


# =========================================================================== checks


def run_checks(docs: Path, allow_crlf: bool = False) -> list[Check]:
    integrity = Check("table_integrity")
    tables = {name: read_table(docs, name, integrity) for name in LEDGERS}
    integrity.info = ", ".join(f"{n} {len(t.rows)} rows" for n, t in tables.items())
    queue, active, decisions, chat = (tables[QUEUE_FILE], tables[ACTIVE_FILE], tables[DECISIONS_FILE],
                                      tables[CHAT_FILE])
    store = EvidenceStore(docs)
    checks = [
        _ids("duplicate_decision_ids", decisions, "Decision ID", "D"),
        _ids("duplicate_task_ids", queue, "Task ID", "T"),
        *_replay(queue, decisions, active),
        _packet_references(store, decisions, chat),
        _queue_references(queue, decisions, active, chat),
        _packet_files(store),
        integrity,
        _line_endings(docs, allow_crlf),
        _conflict_copies(docs),
    ]
    order = ["duplicate_decision_ids", "duplicate_task_ids", "transitions", "packet_references", "queue_references",
             "active_tasks", "packet_files", "reconciliation", "table_integrity", "line_endings", "conflict_copies"]
    return sorted(checks, key=lambda c: order.index(c.name))


def _needs(check: Check, *tables: Table) -> bool:
    broken = [t.file for t in tables if not t.ok]
    if broken:
        check.skipped = f"needs a readable {', '.join(broken)} (see table_integrity)"
    return not broken


def _ids(name: str, table: Table, column: str, prefix: str) -> Check:
    """Duplicates, plus any id that is not the previous id + 1 (a gap or a reorder), each reported once."""
    check = Check(name)
    if not _needs(check, table):
        return check
    seen: dict[str, int] = {}
    previous = 0
    for row in table.rows:
        value = row.cells[column]
        match = re.fullmatch(rf"{prefix}-(\d{{4,}})", value)
        if value in seen:
            check.failures.append(Finding(table.file, row.line, [value], f"duplicate id (first at line {seen[value]})"))
            continue
        seen[value] = row.line
        if not match:
            check.failures.append(Finding(table.file, row.line, [value], f"not a {prefix}-NNNN id"))
            continue
        number = int(match.group(1))
        if number != previous + 1:
            check.failures.append(Finding(table.file, row.line, [value],
                                          f"out of sequence: expected {prefix}-{previous + 1:04d}"))
        previous = max(previous, number)
    check.info = f"{len(table.rows)} ids"
    return check


def _replay(queue: Table, decisions: Table, active: Table) -> list[Check]:
    transitions, active_check, reconciliation = Check("transitions"), Check("active_tasks"), Check("reconciliation")
    if not _needs(transitions, queue, decisions):
        _needs(active_check, queue, decisions, active)
        _needs(reconciliation, queue, decisions)
        return [transitions, active_check, reconciliation]
    tasks = {r.cells["Task ID"]: r for r in queue.rows}
    state: dict[str, TaskStatus] = {}
    activated: dict[str, int] = {}
    for row in decisions.rows:
        d_id, task, decision = row.cells["Decision ID"], row.cells["Task ID"], row.cells["Decision"]
        if task not in tasks:
            continue  # reported by queue_references
        current = state.get(task, TaskStatus.PENDING_APPROVAL)
        action = ACTIONS.get(decision)
        if action is None or action not in TRANSITIONS[current]:
            transitions.failures.append(Finding(DECISIONS_FILE, row.line, [d_id, task],
                                                f"{decision} is not allowed from {current.value}"))
            continue
        state[task] = TRANSITIONS[current][action][0]
        if action == "activate":
            activated[task] = row.line
    transitions.info = f"{len(decisions.rows)} decisions replayed"
    for task, row in tasks.items():
        expected = state.get(task, TaskStatus.PENDING_APPROVAL)
        if row.cells["Status"] != expected.value:
            reconciliation.failures.append(Finding(QUEUE_FILE, row.line, [task], f"status {row.cells['Status']}, "
                                                   f"but DECISIONS.md gives {expected.value}"))
    reconciliation.info = f"{len(tasks)} tasks"
    if _needs(active_check, active):
        rows = {r.cells["Task ID"]: r for r in active.rows}
        for task, row in rows.items():
            if task in tasks and task not in activated:
                active_check.failures.append(Finding(ACTIVE_FILE, row.line, [task], "listed but never activated"))
            elif task in tasks and row.cells["Status"] != tasks[task].cells["Status"]:
                active_check.failures.append(Finding(ACTIVE_FILE, row.line, [task], f"status {row.cells['Status']}, "
                                                     f"but APPROVAL_QUEUE.md says {tasks[task].cells['Status']}"))
        for task, line in activated.items():
            if task not in rows:
                active_check.failures.append(Finding(DECISIONS_FILE, line, [task],
                                                     "activated here but missing from ACTIVE_TASKS.md"))
        active_check.info = f"{len(rows)} rows"
    return [transitions, active_check, reconciliation]


def _packet_references(store: EvidenceStore, decisions: Table, chat: Table) -> Check:
    check = Check("packet_references")
    if not _needs(check, decisions, chat):
        return check
    cited = [(DECISIONS_FILE, r.line, r.cells["Decision ID"], p) for r in decisions.rows
             for p in PACKET_TOKEN.findall(r.cells["Outcome"])]
    cited += [(CHAT_FILE, r.line, r.cells["Timestamp"], p) for r in chat.rows for p in PACKET_TOKEN.findall(r.cells["Message"])]
    for file, line, owner, packet_id in cited:
        if not store.path_for(packet_id).exists():
            check.failures.append(Finding(file, line, [owner, packet_id], "cited packet file is missing"))
            continue
        try:
            store.load(packet_id)
        except VerificationError as exc:
            check.failures.append(Finding(file, line, [owner, packet_id], f"cited packet does not open: {exc}"))
    check.info = f"{len(cited)} citations"
    return check


def _queue_references(queue: Table, decisions: Table, active: Table, chat: Table) -> Check:
    check = Check("queue_references")
    if not _needs(check, queue, decisions, active, chat):
        return check
    tasks = {r.cells["Task ID"] for r in queue.rows}
    for table, column, owner in ((decisions, "Task ID", "Decision ID"), (active, "Task ID", "Task ID"),
                                 (chat, "Task ID", "Timestamp")):
        for row in table.rows:
            task = row.cells[column]
            if task and task not in tasks:
                ids = [row.cells[owner], task] if owner != column else [task]
                check.failures.append(Finding(table.file, row.line, ids, "task is not in APPROVAL_QUEUE.md"))
    return check


def _packet_files(store: EvidenceStore) -> Check:
    check = Check("packet_files")
    paths = sorted(store.root.glob("T-*/*.json")) if store.root.is_dir() else []
    for path in paths:
        name = path.relative_to(store.docs_dir).as_posix()
        match = PACKET_ID.match(path.stem)
        if not match or match.group(1) != path.parent.name:
            check.failures.append(Finding(name, 0, [path.stem], "not a packet file name for this task folder"))
            continue
        try:
            store.load(path.stem)
        except VerificationError as exc:
            check.failures.append(Finding(name, 0, [path.stem], str(exc)))
    check.info = f"{len(paths)} files"
    return check


def _line_endings(docs: Path, allow_crlf: bool) -> Check:
    check = Check("line_endings")
    styles = []
    for name in LEDGERS:
        path = docs / name
        if not path.exists():
            continue
        data = path.read_bytes()
        crlf_lines = [n for n, line in enumerate(data.split(b"\n"), 1) if line.endswith(b"\r")]
        style = "LF" if not crlf_lines else ("CRLF" if len(crlf_lines) == data.count(b"\n") else "mixed")
        styles.append(f"{name} {style}")
        if crlf_lines:
            finding = Finding(name, crlf_lines[0], [], f"{style} line endings ({len(crlf_lines)} CRLF lines, first "
                                                       f"at line {crlf_lines[0]})")
            (check.warnings if allow_crlf else check.failures).append(finding)
    check.info = ", ".join(styles)
    return check


def _conflict_copies(docs: Path) -> Check:
    check = Check("conflict_copies")
    stems = [Path(n).stem for n in LEDGERS]
    for path in sorted(docs.iterdir()) if docs.is_dir() else []:
        if path.name.endswith(".md.tmp"):
            check.failures.append(Finding(path.name, 0, [], "leftover temporary file (an interrupted write?)"))
        elif path.suffix == ".md" and path.name not in LEDGERS and any(
                re.fullmatch(rf"{re.escape(s)}([\s_-].+| ?\(\d+\))", path.stem) for s in stems):
            check.failures.append(Finding(path.name, 0, [], "possible sync conflict copy of a ledger"))
    return check


# =========================================================================== entry point


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only integrity check of the orchestrator ledgers.")
    parser.add_argument("--docs", type=Path, default=ROOT / "docs" / "project", help="Ledger folder.")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--allow-crlf", action="store_true", help="Report CRLF ledgers as warnings, not failures.")
    args = parser.parse_args(argv)
    try:
        checks = run_checks(args.docs, args.allow_crlf)
    except Unreadable as exc:
        print(f"check_ledgers: cannot read a ledger: {exc}", file=sys.stderr)
        return EXIT_UNREADABLE
    failed = any(c.failures for c in checks)
    result = "FAIL" if failed else "PASS"
    if args.format == "json":
        print(json.dumps({"result": result, "checks": [
            {"name": c.name, "status": c.status, "info": c.info, "skipped": c.skipped,
             "failures": [asdict(f) for f in c.failures], "warnings": [asdict(f) for f in c.warnings]}
            for c in checks]}, indent=2, ensure_ascii=False))
    else:
        for c in checks:
            print(f"{c.status:7}  {c.name:22} {c.skipped or c.info}")
            print("".join(f"           ✗ {f}\n" for f in c.failures), end="")
            print("".join(f"           ! {f}\n" for f in c.warnings), end="")
        print(f"RESULT: {result}")
    return EXIT_FAIL if failed else EXIT_PASS


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
