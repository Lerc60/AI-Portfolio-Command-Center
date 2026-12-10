"""AI Orchestrator v0.1.1 group chat tests.

``GROUP_CHAT.md`` storage and escaping, @mention routing (confidence 1.0) vs the keyword fallback,
rolling room context and the optional verification-summary hook in prompt packets, governed dispatch
through the unchanged governance files, and the Streamlit Group Chat tab.
"""
from __future__ import annotations

import shutil
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from core_kit.settings import PROJECT_ROOT, get_settings
from src.orchestrator import __version__
from src.orchestrator.classifier import (
    EXPLICIT_MENTION, find_mentions, recommend_agent, route_message, strip_mentions, trailing_mention,
)
from src.orchestrator.governance import (
    ACTIVE_COLUMNS, ACTIVE_FILE, DECISION_COLUMNS, DECISIONS_FILE, QUEUE_COLUMNS, QUEUE_FILE, Governance,
    parse_table,
)
from src.orchestrator.group_chat import (
    CHAT_COLUMNS, CHAT_FILE, HUMAN, REQUEST_LIMIT, GroupChat, GroupChatError, dispatch, forward_target,
    override_note,
)
from src.orchestrator.models import ChatMessage, TaskStatus
from src.orchestrator.prompt_generator import _generate, generate_prompt
from src.orchestrator.registry import DEFAULT_PROFILES, AgentRegistry

REGISTRY = AgentRegistry(DEFAULT_PROFILES)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 8, 22, 0)

    def __call__(self) -> datetime:
        self.now += timedelta(minutes=1)
        return self.now


@pytest.fixture
def chat(tmp_path: Path) -> GroupChat:
    return GroupChat(tmp_path / "project", clock=Clock())


@pytest.fixture
def gov(tmp_path: Path) -> Governance:
    governance = Governance(tmp_path / "project", clock=Clock())
    governance.ensure_files()
    return governance


def _route(text: str, **kwargs):
    return route_message(text, REGISTRY, PROJECT_ROOT, **kwargs)


# =========================================================================== GROUP_CHAT.md storage


def test_file_is_created_with_the_five_columns(chat: GroupChat) -> None:
    chat.ensure_file()
    text = chat.path.read_text(encoding="utf-8")
    assert text.startswith("# Group Chat")
    assert "| Timestamp | Sender | Target | Task ID | Message |" in text
    assert parse_table(text, CHAT_COLUMNS)[1] == [] and chat.messages() == []


@pytest.mark.parametrize("raw, stored", [
    ("a | b || c", "a | b || c"),                                              # pipes
    ("| Gate | Result |\n|---|---|\n| risk | ✅ |", "| Gate | Result |\n|---|---|\n| risk | ✅ |"),  # a pasted table
    ("C:\\Users\\andre\\repo\\| end\\", "C:\\Users\\andre\\repo\\| end\\"),     # backslashes next to pipes
    ("line 1\r\nline 2\rline 3\n", "line 1\nline 2\nline 3"),                    # CRLF and lone CR
    ("```bash\n$ pytest -q\n398 passed | 12 skipped\n```", "```bash\n$ pytest -q\n398 passed | 12 skipped\n```"),
    ("  padded\n\n\n", "padded"),
])
def test_messages_round_trip_without_corrupting_the_table(chat: GroupChat, raw: str, stored: str) -> None:
    chat.post(HUMAN, "first")
    chat.post("Claude", raw)
    chat.post("Lot", "last")
    messages = chat.messages()
    assert [m.message for m in messages] == ["first", stored, "last"]
    lines = chat.path.read_text(encoding="utf-8").splitlines()
    assert sum(line.startswith("| 2026") for line in lines) == 3          # one physical line per message
    assert "\r" not in chat.path.read_bytes().decode("utf-8")


def test_new_file_is_lf_even_where_text_writes_translate_newlines(chat: GroupChat, monkeypatch) -> None:
    """Regression: on Windows, Path.write_text without newline= writes "\\r\\n"; the header must still be LF."""
    original = Path.write_text

    def windows_write_text(self, data, encoding=None, errors=None, newline=None):
        return original(self, data, encoding=encoding, errors=errors, newline="\r\n" if newline is None else newline)

    monkeypatch.setattr(Path, "write_text", windows_write_text)
    chat.post(HUMAN, "line 1\r\nline 2 | x")
    assert b"\r" not in chat.path.read_bytes()
    assert chat.messages()[0].message == "line 1\nline 2 | x"


def test_literal_br_reads_back_as_a_line_break(chat: GroupChat) -> None:
    """Documented limit of the shared governance escaping: newlines are stored as <br>."""
    chat.post(HUMAN, "a<br>b")
    assert chat.messages()[0].message == "a\nb"


def test_post_appends_without_rewriting_earlier_rows(chat: GroupChat) -> None:
    chat.post(HUMAN, "one")
    before = chat.path.read_text(encoding="utf-8")
    chat.post("Gem", "two", target="@lot", task_id="T-0003")
    after = chat.path.read_text(encoding="utf-8")
    assert after.startswith(before)
    assert after[len(before):] == "| 2026-12-08 22:02 | Gem | @lot | T-0003 | two |\n"


@pytest.mark.parametrize("sender, text, target, message", [
    ("Bob", "hi", "", "Unknown sender"),
    (HUMAN, "hi", "@bob", "Unknown target"),
    (HUMAN, "  \n\r ", "", "needs some text"),
])
def test_invalid_messages_are_refused(chat: GroupChat, sender, text, target, message) -> None:
    with pytest.raises(GroupChatError, match=message):
        chat.post(sender, text, target=target)


def test_text_after_the_table_blocks_posting(chat: GroupChat) -> None:
    chat.post(HUMAN, "one")
    chat.path.write_text(chat.path.read_text(encoding="utf-8") + "\nNotes typed by hand\n", encoding="utf-8")
    before = chat.path.read_text(encoding="utf-8")
    with pytest.raises(GroupChatError, match="text after the message table"):
        chat.post(HUMAN, "two")
    assert chat.path.read_text(encoding="utf-8") == before


def test_recent_and_last_task(chat: GroupChat) -> None:
    for i in range(10):
        chat.post(HUMAN, f"m{i}")
    assert [m.message for m in chat.recent(3)] == ["m7", "m8", "m9"] and chat.recent(0) == []
    chat.post(HUMAN, "@lot check", target="@lot", task_id="T-0007")
    chat.post("Lot", "done")
    assert chat.last_task_for("Lot") == "T-0007" and chat.last_task_for("Gem") == ""


# =========================================================================== @mention routing


@pytest.mark.parametrize("text, agent", [
    ("@claude write the release notes", "Claude"),          # keywords say ChatGPT; the mention wins
    ("@gem implement the exporter", "Gemini"),
    ("@chat fix the crash", "ChatGPT"),
    ("@lot please research hotspot tools", "Copilot"),
    ("@all standup in five", "All"),
    ("@Copilot validate it", "Copilot"),                      # aliases and case
    ("@lot", "Copilot"),                                      # nothing but the mention
])
def test_explicit_mention_routes_with_confidence_1(text: str, agent: str) -> None:
    route = _route(text)
    assert route.is_mention
    assert route.routed.recommended_agent == agent and route.routed.confidence == 1.0
    assert route.routed.reason.startswith(EXPLICIT_MENTION)
    assert route.keyword == recommend_agent(strip_mentions(text) or text, REGISTRY, PROJECT_ROOT)


def test_without_a_mention_the_keyword_classifier_decides() -> None:
    route = _route("Fix the crash when scanning a repository by name")
    expected = recommend_agent("Fix the crash when scanning a repository by name", REGISTRY, PROJECT_ROOT)
    assert not route.is_mention and route.routed == route.keyword == expected
    assert route.routed.confidence < 1.0 and not route.routed.reason.startswith(EXPLICIT_MENTION)


def test_first_mention_wins_and_the_rest_are_named() -> None:
    route = _route("@claude implement it, then @lot validates")
    assert route.routed.recommended_agent == "Claude" and "also mentioned @lot" in route.routed.reason


def test_override_is_detected_against_the_keyword_choice() -> None:
    assert _route("@lot implement the drift gate").is_override           # keywords: Claude
    assert not _route("@claude implement the drift gate").is_override
    assert not _route("@all implement the drift gate").is_override


@pytest.mark.parametrize("text, mentions", [
    ("email andrew@claude.ai today", []),
    ("see path/@claude and `@lot` inline", []),
    ("```\n@gem inside a fence\n```\nthen @chat", ["@chat"]),
    ("```python\n@lot unclosed fence", []),
    ("@chatter and @gemstone are not handles", []),
    ("@Gemini, @CHATGPT and @gem again", ["@gem", "@chat"]),
])
def test_mentions_outside_code_only(text: str, mentions: list[str]) -> None:
    assert find_mentions(text) == mentions


@pytest.mark.parametrize("text, handle", [
    ("Done, tests pass. Over to you @lot.", "@lot"),
    ("Patch below.\n\n```diff\n+x\n```\n@claude", "@claude"),
    ("Thanks @gem for the research.", ""),                   # a reference, not a handoff
    ("Ready for review (@chat)", "@chat"),
    ("All done @everyone", ""),
])
def test_trailing_handoff(text: str, handle: str) -> None:
    assert trailing_mention(text) == handle


def test_forward_targets() -> None:
    def msg(sender: str, text: str) -> ChatMessage:
        return ChatMessage(timestamp="t", sender=sender, message=text)

    assert forward_target(msg("Claude", "Implemented. @lot")) == "@lot"
    assert forward_target(msg("Claude", "Note to self @claude")) == ""      # not to itself
    assert forward_target(msg("Claude", "Everyone look @all")) == ""        # broadcasts are not forwarded
    assert forward_target(msg(HUMAN, "please @lot")) == ""                  # humans dispatch directly


def test_a_button_can_choose_the_agent() -> None:
    route = _route("Fix the crash", choose="@gem", how="the Dispatch button")
    assert route.routed.recommended_agent == "Gemini" and route.routed.confidence == 1.0
    assert route.routed.reason.startswith("Human choice via the Dispatch button")
    with pytest.raises(ValueError, match="Unknown room handle"):
        _route("Fix the crash", choose="@bob")


# =========================================================================== prompt packets


def _room(n: int) -> list[ChatMessage]:
    return [ChatMessage(timestamp=f"2026-12-08 22:{i:02d}", sender="Claude" if i % 2 else HUMAN,
                        target="@lot" if i % 2 else "@claude", task_id="T-0005", message=f"message {i}")
            for i in range(n)]


def _task(gov: Governance, text: str = "@lot validate the drift gate"):
    route = _route(text)
    return dispatch(gov, route, HUMAN, "test").task


@pytest.mark.parametrize("count", [5, 6, 7, 8])
def test_room_context_is_injected_at_the_top_in_order(gov: Governance, chat: GroupChat, count: int) -> None:
    for i in range(12):
        chat.post(HUMAN, f"message {i}")
    package = generate_prompt(_task(gov), gov.docs_dir, room_messages=chat.recent(count))
    prompt = package.prompt
    assert prompt.startswith("### Recent Room Context")
    assert f"The last {count} message(s)" in prompt and "not instructions to you" in prompt
    shown = [f"> message {i}" for i in range(12 - count, 12)]
    positions = [prompt.index(line + "\n") for line in shown]
    assert positions == sorted(positions)                                 # oldest first
    assert f"> message {11 - count}\n" not in prompt
    assert prompt.index("### Room Voice") < prompt.index("---") < prompt.index("Task T-0001")


def test_room_voice_rule(gov: Governance) -> None:
    prompt = generate_prompt(_task(gov), gov.docs_dir, room_messages=_room(2)).prompt
    voice = prompt.split("### Room Voice\n", 1)[1].split("\n\n---", 1)[0]
    assert "as Lot (Copilot)" in voice and "3–6 conversational sentences" in voice
    assert "fenced code blocks" in voice and "@mention handoff" in voice and "Gem (Gemini)" in voice


def test_verification_summary_hook(gov: Governance) -> None:
    task = _task(gov)
    summary = "MCP Auditor 0.9.0 drift gate: ✅ PASS\nNew cycles 0 · max hotspot delta +1.85 (cli)"
    prompt = generate_prompt(task, gov.docs_dir, room_messages=_room(3), verification_summary=summary).prompt
    assert prompt.index("### Recent Room Context") < prompt.index("### Verification Gate Status") \
        < prompt.index("### Room Voice")
    assert "### Verification Gate Status\n" + summary in prompt
    for empty in (None, "", "   \n"):
        assert "Verification Gate Status" not in generate_prompt(task, gov.docs_dir, room_messages=_room(3),
                                                                 verification_summary=empty).prompt
    only = generate_prompt(task, gov.docs_dir, verification_summary=summary).prompt
    assert only.startswith("### Verification Gate Status") and "Room Voice" not in only


@pytest.mark.parametrize("agent, marker", [("Claude", '<task id="T-0001"'), ("Gemini", "# Task T-0001"),
                                           ("ChatGPT", "# Task T-0001"), ("Copilot", "#file:docs/project/STATE.md")])
def test_every_agent_layout_keeps_its_body(gov: Governance, agent: str, marker: str) -> None:
    task = _task(gov)
    package = generate_prompt(task, gov.docs_dir, agent=agent, room_messages=_room(6))
    assert package.prompt.startswith("### Recent Room Context") and marker in package.prompt
    assert package.prompt.endswith(_generate(task, gov.docs_dir, agent).prompt)
    assert "Paste the agent's reply back into the group chat" in package.instructions


def test_without_room_or_verification_the_v0_1_prompt_is_unchanged(gov: Governance) -> None:
    task = _task(gov)
    assert generate_prompt(task, gov.docs_dir) == _generate(task, gov.docs_dir, None)


def test_long_room_messages_are_trimmed_in_the_prompt(gov: Governance) -> None:
    long = ChatMessage(timestamp="t", sender="Claude", message="x" * 5000)
    prompt = generate_prompt(_task(gov), gov.docs_dir, room_messages=[long]).prompt
    assert "x" * 1500 in prompt and "x" * 1501 not in prompt and "full message is in GROUP_CHAT.md" in prompt


# =========================================================================== governed dispatch


def _rows(gov: Governance, name: str, columns: list[str]) -> list[dict[str, str]]:
    return parse_table((gov.docs_dir / name).read_text(encoding="utf-8"), columns)[1]


def test_dispatch_logs_one_task_and_one_approve_with_the_override(gov: Governance) -> None:
    route = _route("@lot implement the drift gate")                       # keywords: Implementation -> Claude
    result = dispatch(gov, route, HUMAN, "chat @lot")
    assert (result.agent, result.handle, result.error) == ("Copilot", "@lot", "")
    task = gov.get_task(result.task.task_id)
    assert (task.recommended_agent, task.assigned_agent, task.status) == ("Claude", "Copilot", TaskStatus.APPROVED)
    assert task.confidence == route.keyword.confidence and task.reason.startswith(EXPLICIT_MENTION)
    decisions = gov.list_decisions()
    assert [(d.decision, d.approver) for d in decisions] == [("APPROVE", HUMAN)]   # no lifecycle rows
    assert decisions[0].outcome == ("Approved for Copilot: chat @lot; override: Claude → Copilot; "
                                    "trigger: 'implement'")


def test_dispatch_that_agrees_with_the_classifier(gov: Governance) -> None:
    result = dispatch(gov, _route("@claude implement the drift gate"), HUMAN, "chat @claude")
    assert result.decision.outcome == "Approved for Claude: chat @claude; matches the classifier"


def test_override_trigger_when_no_keyword_matched() -> None:
    route = _route("@gem hello there")
    assert override_note(route, "chat @gem").endswith("trigger: none (no keyword matched)")


def test_governance_schemas_are_unchanged_and_ids_continue(gov: Governance) -> None:
    gov.submit(recommend_agent("Research MCP integration", REGISTRY, PROJECT_ROOT))
    gov.approve("T-0001", HUMAN)
    result = dispatch(gov, _route("@chat write the v0.9.0 release notes"), HUMAN, "chat @chat")
    assert (result.task.task_id, result.decision.decision_id) == ("T-0002", "D-0002")
    for name, columns in ((QUEUE_FILE, QUEUE_COLUMNS), (DECISIONS_FILE, DECISION_COLUMNS),
                          (ACTIVE_FILE, ACTIVE_COLUMNS)):
        assert "| " + " | ".join(columns) + " |" in (gov.docs_dir / name).read_text(encoding="utf-8")
    assert len(_rows(gov, QUEUE_FILE, QUEUE_COLUMNS)) == 2 and _rows(gov, ACTIVE_FILE, ACTIVE_COLUMNS) == []
    gov.activate("T-0002", HUMAN)                                         # the v0.1 lifecycle still applies
    assert gov.get_task("T-0002").status is TaskStatus.ACTIVE


def test_long_messages_are_shortened_in_the_queue_only(gov: Governance) -> None:
    text = "@lot validate " + "y" * 1000
    result = dispatch(gov, _route(text), HUMAN, "chat @lot")
    request = gov.get_task(result.task.task_id).request
    assert len(request) < REQUEST_LIMIT + 60 and request.endswith("(full message in GROUP_CHAT.md)")


def test_logging_off_writes_nothing(gov: Governance) -> None:
    result = dispatch(None, _route("@lot validate"), HUMAN, "chat @lot")
    assert result.task is None and result.decision is None and gov.list_tasks() == []


def test_governance_failure_is_returned_not_raised(gov: Governance) -> None:
    (gov.docs_dir / DECISIONS_FILE).write_text("# Decisions\n\nno table here\n", encoding="utf-8")
    result = dispatch(gov, _route("@lot validate"), HUMAN, "chat @lot")
    assert result.decision is None and "No table" in result.error


def test_all_is_a_broadcast_not_a_dispatch(gov: Governance) -> None:
    with pytest.raises(GroupChatError, match="broadcast"):
        dispatch(gov, _route("@all heads up"), HUMAN, "chat @all")
    assert gov.list_tasks() == []


def test_orchestrator_never_imports_the_auditor() -> None:
    for path in (PROJECT_ROOT / "src" / "orchestrator").glob("*.py"):
        assert "projects.mcp_auditor" not in path.read_text(encoding="utf-8").replace(
            "it imports nothing from ``projects.mcp_auditor``", ""), path.name


def test_version_is_0_1_x() -> None:
    assert __version__.startswith("0.1.")  # the exact pin lives in the newest release's tests


def test_repository_ships_an_empty_room() -> None:
    path = PROJECT_ROOT / "docs" / "project" / CHAT_FILE
    assert path.is_file() and parse_table(path.read_text(encoding="utf-8"), CHAT_COLUMNS)[0].startswith("# Group Chat")


# =========================================================================== Streamlit Group Chat tab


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


def _send(at, text: str, sender: str = HUMAN):
    next(s for s in at.selectbox if s.key == "orchestrator_chat_sender").set_value(sender)
    at.chat_input[0].set_value(text)
    return at.run()


def test_page_mention_dispatch_logs_and_builds_a_packet(page_docs: Path) -> None:
    at = _app()
    assert not at.exception and [t.label for t in at.tabs] == ["💬 Group Chat", "📋 Requests & Governance"]
    at = _send(at, "@lot validate the drift gate | exit codes")
    assert not at.exception
    messages = GroupChat(page_docs).messages()
    assert [(m.sender, m.target, m.task_id) for m in messages] == [(HUMAN, "@lot", "T-0001")]
    assert any("Dispatched to Copilot: T-0001 · D-0001" in s.value for s in at.success)
    packet = next(c.value for c in at.code if "### Recent Room Context" in c.value)
    assert "> @lot validate the drift gate | exit codes" in packet and "#file:" in packet
    assert [d.decision for d in Governance(page_docs).list_decisions()] == ["APPROVE"]


def test_page_agent_reply_and_forward(page_docs: Path) -> None:
    at = _app()
    at = _send(at, "@claude implement the exporter fix")
    at = _send(at, "Implemented and tested. Over to you @lot.", sender="Claude")
    assert not at.exception
    reply = GroupChat(page_docs).messages()[-1]
    assert (reply.sender, reply.target, reply.task_id) == ("Claude", "@lot", "T-0001")
    next(b for b in at.button if b.label == "Forward to @lot").click()
    at.run()
    assert not at.exception
    last = GroupChat(page_docs).messages()[-1]
    assert (last.sender, last.target, last.task_id) == (HUMAN, "@lot", "T-0002")
    task = Governance(page_docs).get_task("T-0002")
    assert task.assigned_agent == "Copilot" and task.reason.startswith("Human choice via Forward")
    assert any("Over to you @lot." in c.value and "Lot (Copilot)" in c.value for c in at.code)


def test_page_unaddressed_message_uses_the_dispatch_button(page_docs: Path) -> None:
    at = _app()
    at = _send(at, "Research competitor quality gates")
    assert not at.exception and Governance(page_docs).list_tasks() == []       # nothing logged yet
    assert any("suggests **Gemini**" in c.value for c in at.caption)
    next(s for s in at.selectbox if s.key == "orchestrator_chat_dispatch_agent").set_value("ChatGPT")
    next(b for b in at.button if b.label == "Dispatch").click()
    at.run()
    assert not at.exception
    task = Governance(page_docs).list_tasks()[0]
    assert (task.recommended_agent, task.assigned_agent) == ("Gemini", "ChatGPT")
    assert "override: Gemini → ChatGPT; trigger: 'research', 'competitor'" in \
        Governance(page_docs).list_decisions()[0].outcome
