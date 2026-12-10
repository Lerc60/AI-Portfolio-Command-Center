"""Verification bridge (AI Orchestrator v0.1.2): immutable, versioned evidence of MCP Auditor runs per task.

A **verification packet** records one MCP Auditor run (``mcp-auditor audit --baseline ... --format json``)
attached to one task, as an immutable JSON file::

    docs/project/evidence/T-0005/VP-T-0005-001.json   (then -002, -003, ... for later runs)

Immutability: a packet file is created with an exclusive create, never opened for writing again, and no
function here updates or deletes one. A decision or chat message that cites ``VP-T-0005-001`` therefore
always resolves to the snapshot the reviewer saw. :func:`load_packet` refuses a file whose content does not
match its name.

Two orthogonal answers, never mixed:

* **Gate verdict** (stored, a capture-time fact): ``PASSED`` | ``PASSED_WITH_WARNINGS`` | ``FAILED_BLOCKERS`` |
  ``UNVERIFIED``. Passed through from the Auditor's own gate results: no threshold is re-computed here.
* **Freshness** (computed on every read, never stored): ``UNVERIFIED`` | ``DIRTY_PROVISIONAL`` | ``STALE`` |
  ``CURRENT``, by comparing the packet's ``audited_sha`` with the commit under review.

This module reads the Auditor's JSON as plain data; it imports nothing from ``projects.mcp_auditor``.
No network, no model calls.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

EVIDENCE_DIR = "evidence"  # under the orchestrator docs_dir (docs/project/evidence)
TASK_ID = re.compile(r"^T-\d{4,}$")
PACKET_ID = re.compile(r"^VP-(T-\d{4,})-(\d{3,})$")
TASK_REFERENCE = re.compile(r"(?<![\w-])(T-\d{4,})(?![\w-])")

# Gate verdicts (stored) and freshness states (computed).
PASSED, PASSED_WITH_WARNINGS, FAILED_BLOCKERS, UNVERIFIED = "PASSED", "PASSED_WITH_WARNINGS", "FAILED_BLOCKERS", "UNVERIFIED"
CURRENT, STALE, DIRTY_PROVISIONAL = "CURRENT", "STALE", "DIRTY_PROVISIONAL"
GateVerdict = Literal["PASSED", "PASSED_WITH_WARNINGS", "FAILED_BLOCKERS", "UNVERIFIED"]
Freshness = Literal["CURRENT", "STALE", "DIRTY_PROVISIONAL", "UNVERIFIED"]
ScanContext = Literal["branch_head", "pr_merge_commit", "unknown"]

# The drift checks a report must have run (enabled) to count as verification. Names as MCP Auditor v0.9.0 reports
# them; the risk delta is advisory, so it is not required.
REQUIRED_GATES = ("New circular dependencies", "Max hotspot delta (existing modules)")
MIN_SHA_PREFIX = 7


class VerificationError(ValueError):
    """An invalid task or packet id, an unparseable report, or a packet file that does not match its name."""


class Provenance(BaseModel):
    """Where and on what the audit ran, as known when the packet was attached."""

    audited_sha: str | None = None
    dirty_tree_at_audit: bool | None = None
    scan_context: ScanContext = "unknown"
    baseline_ref: str | None = None


class VerificationPacket(BaseModel):
    """One attached Auditor run: capture-time facts only (freshness is computed, never stored)."""

    packet_id: str
    task_id: str
    attached_at: str                      # ISO-8601 UTC, e.g. 2026-12-09T05:36:00Z
    provenance: Provenance
    gate_verdict: GateVerdict
    blockers: list[str] = Field(default_factory=list)
    advisory_warnings: list[str] = Field(default_factory=list)
    required_checks_present: bool
    reviewer_notes: str = ""
    raw_report: dict[str, Any]


# =========================================================================== reading the Auditor report


@dataclass(frozen=True)
class ReportFacts:
    gate_verdict: str
    blockers: list[str]
    advisory_warnings: list[str]
    required_checks_present: bool
    baseline_ref: str | None


def parse_report(text: str) -> dict[str, Any]:
    """The Auditor's JSON as a dict. Raises :class:`VerificationError` for anything that is not a JSON object."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise VerificationError(f"The report is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise VerificationError("The report must be a JSON object (mcp-auditor audit --format json).")
    return data


def read_report(report: dict[str, Any]) -> ReportFacts:
    """Blockers, warnings and the verdict, passed through from the report's own gate results.

    A blocker is an enabled, failed, non-advisory gate; an advisory warning is the report's ``warnings``
    (or a failed advisory gate). ``required_checks_present`` is False when the report is not an Auditor
    report, lacks the drift checks in :data:`REQUIRED_GATES`, or contradicts itself (status vs gates).
    """
    gates = report.get("gates")
    gates = [g for g in gates if isinstance(g, dict)] if isinstance(gates, list) else []
    blockers = [_describe(g) for g in gates if g.get("enabled") and g.get("passed") is False and not g.get("advisory")]
    warnings = report.get("warnings")
    if isinstance(warnings, list):
        advisory = [str(w) for w in warnings]
    else:
        advisory = [_describe(g) for g in gates if g.get("enabled") and g.get("passed") is False and g.get("advisory")]
    enabled = {g.get("name") for g in gates if g.get("enabled")}
    status = report.get("status")
    consistent = (status == "fail") == bool(blockers) and status in ("pass", "fail")
    required = (report.get("tool") == "mcp-auditor" and isinstance(report.get("drift"), dict)
                and all(name in enabled for name in REQUIRED_GATES) and consistent)
    if not required:
        verdict = UNVERIFIED
    elif blockers:
        verdict = FAILED_BLOCKERS
    elif advisory:
        verdict = PASSED_WITH_WARNINGS
    else:
        verdict = PASSED
    drift = report.get("drift")
    baseline = drift.get("baseline_path") if isinstance(drift, dict) else None
    return ReportFacts(verdict, blockers, advisory, required, str(baseline) if baseline else None)


def _describe(gate: dict[str, Any]) -> str:
    threshold = gate.get("threshold")
    limit = f" (threshold {threshold:g})" if isinstance(threshold, (int, float)) and not isinstance(threshold, bool) else ""
    return f"{gate.get('name', 'Unnamed gate')}: {gate.get('detail', gate.get('actual', ''))}{limit}"


# =========================================================================== git state


def git_state(repo_root: str | Path, ignore: tuple[str, ...] = ()) -> tuple[str | None, bool | None]:
    """``(HEAD sha, working tree has uncommitted changes)`` now; ``(None, None)`` when git cannot tell.

    ``ignore``: repository-relative folders whose changes do not count (the evidence folder: a packet just
    attached must not make the next audit "dirty"; evidence JSON cannot change an audit's result).
    """
    try:
        sha = _git(repo_root, "rev-parse", "HEAD").strip()
        changed = [line[3:].strip().strip('"') for line in _git(repo_root, "status", "--porcelain",
                                                                       "--untracked-files=all").splitlines()
                   if line.strip()]
    except (OSError, subprocess.SubprocessError):
        return None, None
    prefixes = tuple(p.rstrip("/") + "/" for p in ignore if p)
    dirty = any(not (path + "/").startswith(prefixes) and not path.startswith(prefixes) for path in changed)
    return (sha or None), (dirty if sha else None)


def current_sha(repo_root: str | Path) -> str | None:
    return git_state(repo_root)[0]


def _git(repo_root: str | Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo_root, capture_output=True, text=True, check=True, timeout=15).stdout


# =========================================================================== packets on disk


class EvidenceStore:
    """Immutable packet files under ``<docs_dir>/evidence/<task id>/``."""

    def __init__(self, docs_dir: str | Path, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.docs_dir = Path(docs_dir)
        self.root = self.docs_dir / EVIDENCE_DIR
        self.clock = clock

    def path_for(self, packet_id: str) -> Path:
        match = PACKET_ID.match(packet_id)
        if not match:
            raise VerificationError(f"Not a packet id: {packet_id!r} (expected VP-T-0005-001).")
        return self.root / match.group(1) / f"{packet_id}.json"

    def attach(
        self,
        task_id: str,
        report: dict[str, Any],
        *,
        audited_sha: str | None,
        dirty_tree_at_audit: bool | None,
        scan_context: ScanContext = "unknown",
        baseline_ref: str | None = None,
        reviewer_notes: str = "",
    ) -> VerificationPacket:
        """Write the next packet for ``task_id``. Never overwrites: a name already taken moves to the next number."""
        _check_task(task_id)
        facts = read_report(report)
        folder = self.root / task_id
        folder.mkdir(parents=True, exist_ok=True)
        number = max((int(PACKET_ID.match(p.stem).group(2)) for p in folder.glob("VP-*.json")
                      if PACKET_ID.match(p.stem) and PACKET_ID.match(p.stem).group(1) == task_id), default=0) + 1
        while True:
            packet = VerificationPacket(
                packet_id=f"VP-{task_id}-{number:03d}", task_id=task_id,
                attached_at=self.clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                provenance=Provenance(audited_sha=(audited_sha or "").strip() or None,
                                      dirty_tree_at_audit=dirty_tree_at_audit, scan_context=scan_context,
                                      baseline_ref=baseline_ref or facts.baseline_ref),
                gate_verdict=facts.gate_verdict, blockers=facts.blockers, advisory_warnings=facts.advisory_warnings,
                required_checks_present=facts.required_checks_present, reviewer_notes=reviewer_notes.strip(),
                raw_report=report,
            )
            try:
                with (folder / f"{packet.packet_id}.json").open("x", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps(packet.model_dump(), indent=2, sort_keys=True, ensure_ascii=False) + "\n")
                return packet
            except FileExistsError:  # another session took this number: take the next, never overwrite
                number += 1

    def attach_local(self, task_id: str, report: dict[str, Any], repo_root: str | Path, *,
                     reviewer_notes: str = "", baseline_ref: str | None = None) -> VerificationPacket:
        """Attach a run made on this machine, capturing HEAD and the working-tree state now.

        Attach right after running the audit: the git state is read at attachment, not taken from the report.
        """
        sha, dirty = git_state(repo_root, (self.relative_root(repo_root),))
        return self.attach(task_id, report, audited_sha=sha, dirty_tree_at_audit=dirty, scan_context="branch_head",
                           baseline_ref=baseline_ref, reviewer_notes=reviewer_notes)

    def load(self, packet_id: str) -> VerificationPacket:
        path = self.path_for(packet_id)
        try:
            packet = VerificationPacket.model_validate_json(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise VerificationError(f"No packet {packet_id} at {path}.") from None
        except ValueError as exc:
            raise VerificationError(f"{path} is not a valid verification packet: {exc}") from None
        if packet.packet_id != packet_id or packet.task_id != PACKET_ID.match(packet_id).group(1):
            raise VerificationError(f"{path} holds {packet.packet_id} for {packet.task_id}, not {packet_id}.")
        return packet

    def packet_ids(self, task_id: str) -> list[str]:
        """Packet ids of a task, oldest first."""
        _check_task(task_id)
        folder = self.root / task_id
        ids = [p.stem for p in folder.glob("VP-*.json") if PACKET_ID.match(p.stem)] if folder.is_dir() else []
        return sorted(ids, key=lambda i: int(PACKET_ID.match(i).group(2)))

    def latest(self, task_id: str) -> VerificationPacket | None:
        ids = self.packet_ids(task_id)
        return self.load(ids[-1]) if ids else None

    def relative_root(self, project_root: str | Path) -> str:
        """The evidence folder relative to the project root ("" when it lies outside it)."""
        try:
            return self.root.resolve().relative_to(Path(project_root).resolve()).as_posix()
        except ValueError:
            return ""

    def relative_path(self, packet_id: str, project_root: str | Path) -> str:
        """The packet's path relative to the project root, with forward slashes (for links in Markdown)."""
        path = self.path_for(packet_id)
        try:
            return path.resolve().relative_to(Path(project_root).resolve()).as_posix()
        except ValueError:
            return path.as_posix()


def _check_task(task_id: str) -> None:
    if not TASK_ID.match(task_id or ""):
        raise VerificationError(f"Not a task id: {task_id!r} (expected T-0005).")


# =========================================================================== freshness (computed, never stored)


def same_commit(a: str | None, b: str | None) -> bool:
    """Equal SHAs, or one an unambiguous prefix (at least 7 characters) of the other, case-insensitively."""
    if not a or not b:
        return False
    a, b = a.strip().casefold(), b.strip().casefold()
    shorter, longer = sorted((a, b), key=len)
    return a == b or (len(shorter) >= MIN_SHA_PREFIX and longer.startswith(shorter))


def freshness(packet: VerificationPacket, review_sha: str | None) -> str:
    """UNVERIFIED, then DIRTY_PROVISIONAL, then STALE, else CURRENT (first rule that applies wins).

    Capture-time cleanliness is never inferred from today's working tree: ``None`` stays UNVERIFIED.
    """
    p = packet.provenance
    if not packet.required_checks_present or not p.audited_sha or p.dirty_tree_at_audit is None:
        return UNVERIFIED
    if p.dirty_tree_at_audit:
        return DIRTY_PROVISIONAL
    if not same_commit(p.audited_sha, review_sha):
        return STALE
    return CURRENT


# =========================================================================== summary (the prompt hook)

FRESHNESS_NOTE = {
    CURRENT: "audited the commit under review",
    STALE: "audited a different commit; re-run the audit on the commit under review",
    DIRTY_PROVISIONAL: "audited a working tree with uncommitted changes; it cannot verify a commit",
    UNVERIFIED: "provenance or required checks are missing; treat as no verification",
}


def format_verification_summary(packet: VerificationPacket, review_sha: str | None = None,
                                evidence_path: str = "") -> str:
    """Compact Markdown for ``generate_prompt(..., verification_summary=...)`` and the evidence card."""
    p = packet.provenance
    state = freshness(packet, review_sha)
    path = evidence_path or f"docs/project/{EVIDENCE_DIR}/{packet.task_id}/{packet.packet_id}.json"
    lines = [
        f"**{packet.packet_id}** · `{path}`",
        f"- Freshness: **{state}** ({FRESHNESS_NOTE[state]})",
        f"- Gate verdict: **{packet.gate_verdict}**"
        + ("" if packet.required_checks_present else " (required Auditor checks missing)"),
        f"- Audited commit: `{_short(p.audited_sha)}` · under review: `{_short(review_sha)}` · "
        f"scan: {p.scan_context} · tree at audit: {_tree(p.dirty_tree_at_audit)}",
        f"- Baseline: `{p.baseline_ref or 'unknown'}` · attached {packet.attached_at}",
        "",
        f"**Blockers ({len(packet.blockers)})**",
        *([f"- {b}" for b in packet.blockers] or ["- none"]),
        "",
        f"**Advisory warnings ({len(packet.advisory_warnings)})**",
        *([f"- {w}" for w in packet.advisory_warnings] or ["- none"]),
    ]
    if packet.reviewer_notes:
        lines += ["", f"Reviewer notes: {packet.reviewer_notes}"]
    lines += ["", "_Automated evidence only: acceptance-criteria sign-off stays with the human reviewer._"]
    return "\n".join(lines)


def _short(sha: str | None) -> str:
    return sha[:12] if sha else "unknown"


def _tree(dirty: bool | None) -> str:
    return "unknown" if dirty is None else ("dirty" if dirty else "clean")


def referenced_tasks(text: str) -> list[str]:
    """Task ids written in a message (``T-0005``), in order, without repeats."""
    return list(dict.fromkeys(TASK_REFERENCE.findall(text)))


# =========================================================================== page helpers (kept here so the page stays thin)

DIRTY_CHOICES = {"capture": "Capture from git now", "clean": "Clean", "dirty": "Dirty", "unknown": "Unknown"}


def attach_from_inputs(
    store: EvidenceStore,
    task_id: str,
    report_text: str,
    repo_root: str | Path,
    *,
    report_path: str = "",
    sha_override: str = "",
    dirty_choice: str = "capture",
    scan_context: ScanContext = "branch_head",
    reviewer_notes: str = "",
) -> VerificationPacket:
    """Attach a pasted report, or one read from ``report_path`` (relative to ``repo_root``), with its provenance.

    The SHA and tree state are captured from git now unless overridden; an override of only one of them never
    borrows the other from today's working tree (``dirty_choice="capture"`` with a SHA override records None).
    """
    if report_path.strip():
        path = Path(report_path.strip()).expanduser()
        path = path if path.is_absolute() else Path(repo_root) / path
        try:
            report_text = path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise VerificationError(f"Cannot read {path}: {exc}") from None
    if not report_text.strip():
        raise VerificationError("Paste an mcp-auditor JSON report or give the path to one.")
    report = parse_report(report_text)
    sha = sha_override.strip() or None
    if dirty_choice not in DIRTY_CHOICES:
        raise VerificationError(f"Unknown working-tree choice {dirty_choice!r}.")
    if sha is None:
        sha, captured_dirty = git_state(repo_root, (store.relative_root(repo_root),))
        dirty = captured_dirty if dirty_choice == "capture" else _DIRTY[dirty_choice]
    else:
        dirty = None if dirty_choice == "capture" else _DIRTY[dirty_choice]
    return store.attach(task_id, report, audited_sha=sha, dirty_tree_at_audit=dirty, scan_context=scan_context,
                        reviewer_notes=reviewer_notes)


_DIRTY = {"clean": False, "dirty": True, "unknown": None}


def summary_for_tasks(store: EvidenceStore, task_ids: list[str], review_sha: str | None,
                      project_root: str | Path) -> tuple[VerificationPacket, str, str] | None:
    """``(packet, freshness, summary)`` for the first of ``task_ids`` that has evidence, else None.

    Used to fill a prompt's Verification Gate Status. Reading evidence never changes it.
    """
    for task_id in task_ids:
        if not TASK_ID.match(task_id or ""):
            continue
        packet = store.latest(task_id)
        if packet is not None:
            summary = format_verification_summary(packet, review_sha,
                                                  store.relative_path(packet.packet_id, project_root))
            return packet, freshness(packet, review_sha), summary
    return None
