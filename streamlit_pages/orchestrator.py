"""AI Orchestrator page (v0.1.1): AI recommends → human approves → human runs the prompt.

Two tabs. **Group Chat** (v0.1.1): the shared room in ``docs/project/GROUP_CHAT.md``, @mention
dispatch with ready-to-paste prompt packets, and Forward on agents' @mention handoffs; each human
dispatch is logged to the governance files without a form. A packet for a message that names a task
(``T-0005``) or forwards an agent's reply carries that task's latest verification evidence (v0.1.2).
Packet ids (``VP-T-0005-001``) anywhere in the room, the evidence card and the decision history show a live
status pill and a review trail (v0.1.3, read-only).
**Requests & Governance** (v0.1, plus the v0.1.2 Verification Evidence card):
New Request, Classification Result, Recommended Agent, Confidence,
Suggested Context, Prompt Preview, Approval Queue, Active Tasks and Decision
History. Nothing here calls an agent or executes a task: prompts are copied
by hand, and every status change is a human decision written to
``docs/project/DECISIONS.md``.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from core_kit.settings import PROJECT_ROOT, Settings
from core_kit.sqlite_store import SQLiteStore
from src.orchestrator import __version__
from src.orchestrator.classifier import ALL, MENTIONS, MessageRoute, recommend_agent, route_message, trailing_mention
from src.orchestrator.governance import Governance, GovernanceError
from src.orchestrator.group_chat import (
    HUMAN, SENDERS, Dispatch, GroupChat, GroupChatError, dispatch, forward_target,
)
from src.orchestrator.models import ApprovalTask, ChatMessage, RoutingRecommendation, TaskStatus
from src.orchestrator.prompt_generator import generate_prompt
from src.orchestrator import trace_links as tl
from src.orchestrator import verification as vf
from src.orchestrator.registry import AgentRegistry, RegistryError

RECOMMENDATION = "orchestrator_recommendation"
FLASH = "orchestrator_flash"
SHOW_PROMPT = "orchestrator_show_prompt"
CHAT_PACKET = "orchestrator_chat_packet"
CHAT_HISTORY = 50  # messages shown in the room
AVATARS = {HUMAN: "🧑", "Claude": "🟠", "Gem": "🔷", "Chat": "🟢", "Lot": "🟣"}
AGENT_HANDLES = {agent: handle for handle, agent in MENTIONS.items() if handle != ALL}  # Claude -> @claude, …
ACTION_LABELS = {"approve": "Approve", "reject": "Reject", "activate": "Move To Active",
                 "complete": "Mark Complete", "archive": "Archive"}


def render(store: SQLiteStore, settings: Settings) -> None:
    """Render the orchestrator. ``store`` is unused: governance lives in Markdown files."""
    st.title("🤝 AI Orchestrator")
    st.caption(f"v{__version__} · AI recommends → human approves → you run the prompt. No automatic execution.")
    config = settings.orchestrator
    docs_dir = settings.resolve(config.docs_dir)
    try:
        registry = AgentRegistry.load(docs_dir / "AGENTS.md")
    except RegistryError as exc:
        st.error(f"Could not read the agent profiles. {exc}")
        return
    governance = Governance(docs_dir)
    governance.ensure_files()
    if registry.source == "defaults":
        st.warning("No `## Agent Profiles` section found in AGENTS.md, so the built-in agent profiles are used.")
    flash = st.session_state.pop(FLASH, None)
    if flash:
        st.success(flash)

    chat_tab, governance_tab = st.tabs(["💬 Group Chat", "📋 Requests & Governance"])
    with chat_tab:
        render_group_chat(governance, registry, settings)
    with governance_tab:
        render_new_request(governance, registry, settings)
        st.divider()
        render_queue(governance, registry, settings)
        st.divider()
        render_evidence(governance, settings)
        st.divider()
        render_history(governance, settings)


# --------------------------------------------------------------------------- group chat (v0.1.1)


def render_group_chat(governance: Governance, registry: AgentRegistry, settings: Settings) -> None:
    config = settings.orchestrator
    chat = GroupChat(settings.resolve(config.docs_dir), config.group_chat_file)
    try:
        chat.ensure_file()
        messages = chat.messages()
    except (GroupChatError, OSError) as exc:
        st.error(f"Could not read the group chat. {exc}")
        return
    st.caption("Address the team with @claude, @gem, @chat, @lot or @all, then paste each agent's reply back here "
               "as that agent. Every dispatch to one agent is logged as a task and an APPROVE decision by "
               f"{_approver(settings)}" + ("." if config.log_chat_dispatches else " (logging is off in config.yaml)."))
    if len(messages) > CHAT_HISTORY:
        st.caption(f"Showing the last {CHAT_HISTORY} of {len(messages)} messages.")
    shown = messages[-CHAT_HISTORY:]
    links = _Links(governance, settings, chat) if any(tl.packet_ids_in(m.message) for m in shown) else None
    for message in shown:
        with st.chat_message(message.sender, avatar=AVATARS.get(message.sender, "💬")):
            meta = " · ".join(x for x in (message.timestamp, message.task_id) if x)
            st.markdown(f"**{message.sender}**" + (f" → `{message.target}`" if message.target else "")
                        + f"  \n:gray[{meta}]")
            st.markdown(message.message)
            for packet_id in tl.packet_ids_in(message.message):
                links.drawer(packet_id)

    if messages:
        _next_step(chat, messages[-1], governance, registry, settings)
    _show_packet()

    sender = st.selectbox("Posting as", SENDERS, key="orchestrator_chat_sender",
                          help=f"{HUMAN} is you. Choose an agent to paste that agent's reply into the room.")
    text = st.chat_input("Message the room: @claude, @gem, @chat, @lot or @all", key="orchestrator_chat_input")
    if text:
        try:
            _post(chat, sender, text, governance, registry, settings)
        except (GroupChatError, ValueError, OSError) as exc:
            st.error(str(exc))
            return
        st.rerun()


def _approver(settings: Settings) -> str:
    return settings.orchestrator.default_approver.strip() or HUMAN


def _route(text: str, registry: AgentRegistry, settings: Settings, choose: str = "", how: str = "") -> MessageRoute:
    config = settings.orchestrator
    return route_message(text, registry, PROJECT_ROOT, config.default_agent, config.context_file_limit,
                         choose=choose, how=how)


def _post(chat: GroupChat, sender: str, text: str, governance: Governance, registry: AgentRegistry,
          settings: Settings) -> None:
    """Post a message. Andrew's @mention of one agent is a dispatch; agents' replies join their task."""
    if sender != HUMAN:
        chat.post(sender, text, target=trailing_mention(text), task_id=chat.last_task_for(sender))
        st.session_state[FLASH] = f"{sender}'s reply posted."
        return
    route = _route(text, registry, settings)
    if not route.is_mention or route.handle == ALL:
        chat.post(HUMAN, text, target=route.handle)  # a broadcast, or unaddressed: the Dispatch button decides
        return
    result = _dispatch(governance, route, settings, f"chat {route.handle}")
    chat.post(HUMAN, text, target=route.handle, task_id=result.task.task_id if result.task else "")
    _prepare_packet(chat, result, route, settings, vf.referenced_tasks(text))


def _dispatch(governance: Governance, route: MessageRoute, settings: Settings, source: str) -> Dispatch:
    logging_on = settings.orchestrator.log_chat_dispatches
    result = dispatch(governance if logging_on else None, route, _approver(settings), source)
    if result.task and result.decision:
        override = (f" Override: the classifier suggested {route.keyword.recommended_agent}."
                    if route.is_override else "")
        st.session_state[FLASH] = (f"Dispatched to {result.agent}: {result.task.task_id} · {result.decision.decision_id}."
                                   f"{override} Copy the prompt packet below.")
    elif result.error:
        st.session_state[FLASH] = f"Dispatched to {result.agent}, but it was not logged: {result.error}"
    else:
        st.session_state[FLASH] = f"Dispatched to {result.agent} (governance logging is off)."
    return result


def _prepare_packet(chat: GroupChat, result: Dispatch, route: MessageRoute, settings: Settings,
                    evidence_tasks: list[str] = ()) -> None:
    config = settings.orchestrator
    rec = route.routed
    task = result.task or ApprovalTask(
        task_id="CHAT", request=rec.request, task_type=rec.task_type, recommended_agent=route.keyword.recommended_agent,
        assigned_agent=result.agent, confidence=rec.confidence, reason=rec.reason,
        suggested_context_files=rec.suggested_context_files, status=TaskStatus.APPROVED, created_date="",
    )
    evidence = vf.summary_for_tasks(vf.EvidenceStore(settings.resolve(config.docs_dir)), list(evidence_tasks),
                                    vf.current_sha(PROJECT_ROOT), PROJECT_ROOT) if evidence_tasks else None
    package = generate_prompt(task, settings.resolve(config.docs_dir), agent=result.agent,
                              room_messages=chat.recent(config.room_context_messages),
                              verification_summary=evidence[2] if evidence else None)
    st.session_state[CHAT_PACKET] = {"title": package.title, "prompt": package.prompt,
                                     "instructions": package.instructions, "agent": package.agent,
                                     "task_id": package.task_id,
                                     "evidence": (evidence[0].packet_id, evidence[1]) if evidence else None}


def _next_step(chat: GroupChat, last: ChatMessage, governance: Governance, registry: AgentRegistry,
               settings: Settings) -> None:
    """Forward an agent's trailing @mention handoff, or dispatch an unaddressed message from Andrew."""
    handle = forward_target(last)
    if handle:
        agent = MENTIONS[handle]
        if st.button(f"Forward to {handle}", type="primary", key="orchestrator_chat_forward",
                     help=f"Send {agent} a prompt packet with the latest room context, and log the dispatch."):
            route = _route(last.message, registry, settings, choose=handle, how=f"Forward of {last.sender}'s handoff")
            _run(chat, route, governance, settings, f"forward {handle} from {last.sender}",
                 f"Forwarded {last.sender}'s handoff to {handle}.",
                 [last.task_id, *vf.referenced_tasks(last.message)])
        return
    if last.sender == HUMAN and not last.target and not last.task_id:
        route = _route(last.message, registry, settings)
        suggestion = route.keyword
        names = list(AGENT_HANDLES)
        st.caption(f"No @mention. The keyword classifier suggests **{suggestion.recommended_agent}** "
                   f"({suggestion.task_type.value}, {suggestion.confidence:.0%}).")
        left, right = st.columns([3, 1])
        agent = left.selectbox("Dispatch to", names, key="orchestrator_chat_dispatch_agent",
                               index=names.index(suggestion.recommended_agent)
                               if suggestion.recommended_agent in names else 0)
        if right.button("Dispatch", key="orchestrator_chat_dispatch"):
            handle = AGENT_HANDLES[agent]
            route = _route(last.message, registry, settings, choose=handle, how="the Dispatch button")
            _run(chat, route, governance, settings, f"dispatch button {handle}", f"Dispatched to {handle}.",
                 vf.referenced_tasks(last.message))


def _run(chat: GroupChat, route: MessageRoute, governance: Governance, settings: Settings, source: str,
         note: str, evidence_tasks: list[str]) -> None:
    try:
        result = _dispatch(governance, route, settings, source)
        chat.post(HUMAN, note, target=route.handle, task_id=result.task.task_id if result.task else "")
        _prepare_packet(chat, result, route, settings, evidence_tasks)
    except (GroupChatError, ValueError, OSError) as exc:
        st.error(str(exc))
        return
    st.rerun()


def _show_packet() -> None:
    packet = st.session_state.get(CHAT_PACKET)
    if not packet:
        return
    st.subheader("Prompt packet")
    if packet.get("evidence"):
        _freshness_banner(*packet["evidence"])
    st.caption(f"{packet['title']}. {packet['instructions']} Use the copy icon at the top right to copy it.")
    st.code(packet["prompt"], language="markdown")
    st.download_button("Download packet", data=packet["prompt"], key="orchestrator_chat_download",
                       file_name=f"{packet['task_id']}_{packet['agent']}.md", mime="text/markdown")


# --------------------------------------------------------------------------- new request


def _draft_task(recommendation: RoutingRecommendation, agent: str) -> ApprovalTask:
    return ApprovalTask(
        task_id="DRAFT", request=recommendation.request, task_type=recommendation.task_type,
        recommended_agent=recommendation.recommended_agent, assigned_agent=agent,
        confidence=recommendation.confidence, reason=recommendation.reason,
        suggested_context_files=recommendation.suggested_context_files, created_date="",
    )


def render_new_request(governance: Governance, registry: AgentRegistry, settings: Settings) -> None:
    st.header("New Request")
    with st.form("orchestrator_request"):
        request = st.text_area("Describe the task", height=100,
                               placeholder="e.g. Fix the crash when scanning a repository by name")
        classify = st.form_submit_button("Classify", type="primary")
    if classify:
        try:
            st.session_state[RECOMMENDATION] = recommend_agent(
                request, registry, PROJECT_ROOT, settings.orchestrator.default_agent,
                context_limit=settings.orchestrator.context_file_limit,
            )
        except ValueError as exc:
            st.error(str(exc))
            return

    recommendation: RoutingRecommendation | None = st.session_state.get(RECOMMENDATION)
    if recommendation is None:
        return

    st.subheader("Classification Result")
    st.write(f"**{recommendation.task_type.value}**"
             + (f": matched {', '.join(recommendation.matched_keywords)}" if recommendation.matched_keywords
                else ": no keyword rule matched"))

    agent_column, confidence_column = st.columns([3, 1])
    with agent_column:
        st.subheader("Recommended Agent")
        st.write(f"**{recommendation.recommended_agent}**. {recommendation.reason}")
        if recommendation.alternative_agents:
            st.caption("Also suited: " + ", ".join(recommendation.alternative_agents))
    with confidence_column:
        st.subheader("Confidence")
        st.metric("Confidence", f"{recommendation.confidence:.0%}", label_visibility="collapsed")

    st.subheader("Suggested Context")
    st.markdown("\n".join(f"- `{f}`" for f in recommendation.suggested_context_files) or "No files found.")

    st.subheader("Prompt Preview")
    names = registry.names
    agent = st.selectbox(
        "Agent", names, index=names.index(recommendation.recommended_agent)
        if recommendation.recommended_agent in names else 0,
        help="The recommendation is a suggestion: choose another agent if you prefer.", key="orchestrator_agent",
    )
    package = generate_prompt(_draft_task(recommendation, agent), settings.resolve(settings.orchestrator.docs_dir))
    st.caption(package.instructions + " Use the copy icon at the top right of the prompt to copy it.")
    st.code(package.prompt, language="markdown")

    if st.button("Submit to approval queue", type="primary"):
        try:
            task = governance.submit(recommendation, assigned_agent=agent)
        except (GovernanceError, OSError) as exc:
            st.error(f"Could not add the task to the queue. {exc}")
            return
        st.session_state.pop(RECOMMENDATION, None)
        st.session_state[FLASH] = f"{task.task_id} added to the approval queue (PENDING_APPROVAL)."
        st.rerun()


# --------------------------------------------------------------------------- approval queue


def render_queue(governance: Governance, registry: AgentRegistry, settings: Settings) -> None:
    st.header("Approval Queue")
    try:
        tasks = governance.list_tasks()
    except GovernanceError as exc:
        st.error(f"Could not read the approval queue. {exc}")
        return
    show_archived = st.checkbox("Show archived tasks", key="orchestrator_show_archived")
    visible = [t for t in tasks if show_archived or t.status != TaskStatus.ARCHIVED]
    if not visible:
        st.info("The approval queue is empty. Classify a request and submit it.")
        return
    st.dataframe(pd.DataFrame(
        [(t.task_id, t.status.value, t.task_type.value, t.agent, f"{t.confidence:.0%}", t.request, t.created_date)
         for t in visible],
        columns=["Task ID", "Status", "Type", "Agent", "Confidence", "Request", "Created"]), hide_index=True)

    approver = st.text_input("Approver", value=settings.orchestrator.default_approver, key="orchestrator_approver",
                             help="Your name, recorded with every decision.")
    task_id = st.selectbox("Task", [t.task_id for t in reversed(visible)], key="orchestrator_task",
                           format_func=lambda i: f"{i} · {next(t for t in visible if t.task_id == i).status.value}")
    task = next(t for t in visible if t.task_id == task_id)
    st.markdown(f"**{task.task_id}** ({task.task_type.value}, {task.status.value}): {task.request}")
    st.caption(f"Recommended {task.recommended_agent} at {task.confidence:.0%}. {task.reason}")

    actions = governance.allowed_actions(task)
    agent = task.agent
    if "approve" in actions:
        names = registry.names
        agent = st.selectbox("Assign agent", names, index=names.index(task.agent) if task.agent in names else 0,
                             key=f"orchestrator_assign_{task.task_id}")
    note = st.text_input("Note (optional)", key=f"orchestrator_note_{task.task_id}")
    if not approver.strip() and actions:
        st.caption("Enter an approver name to record decisions.")

    columns = st.columns(len(actions) + 1)
    for column, action in zip(columns[:-1], actions, strict=True):
        if column.button(ACTION_LABELS[action], key=f"orchestrator_{action}_{task.task_id}",
                         disabled=not approver.strip(), type="primary" if action == "approve" else "secondary"):
            try:
                if action == "approve":
                    record = governance.approve(task.task_id, approver, agent=agent, note=note)
                else:
                    record = getattr(governance, action)(task.task_id, approver, note=note)
            except (GovernanceError, OSError) as exc:
                st.error(str(exc))
                return
            st.session_state[FLASH] = f"{record.decision_id}: {task.task_id} → {record.outcome}."
            st.rerun()
    if columns[-1].button("Copy Prompt", key=f"orchestrator_copy_{task.task_id}"):
        st.session_state[SHOW_PROMPT] = task.task_id
    if st.session_state.get(SHOW_PROMPT) == task.task_id:
        package = generate_prompt(task, settings.resolve(settings.orchestrator.docs_dir))
        st.caption(f"{package.title}. {package.instructions} Use the copy icon at the top right to copy it.")
        st.code(package.prompt, language="markdown")
        st.download_button("Download prompt", data=package.prompt, file_name=f"{task.task_id}_{package.agent}.md",
                           mime="text/markdown", key=f"orchestrator_download_{task.task_id}")


# --------------------------------------------------------------------------- history


def render_history(governance: Governance, settings: Settings) -> None:
    st.header("Active Tasks")
    active = governance.list_active()
    if active:
        st.dataframe(pd.DataFrame(active), hide_index=True)
    else:
        st.caption("No task has been moved to active yet.")

    st.header("Decision History")
    decisions = governance.list_decisions()
    if not decisions:
        st.caption("No decisions recorded yet.")
        return
    citing = [d for d in decisions if tl.packet_ids_in(d.outcome)]
    links = _Links(governance, settings) if citing else None
    st.dataframe(pd.DataFrame(
        [(d.decision_id, d.task_id, d.decision, d.approver, d.date, d.outcome,
          " | ".join(links.ref(p).pill() for p in tl.packet_ids_in(d.outcome)) if links else "")
         for d in reversed(decisions)],
        columns=["Decision ID", "Task ID", "Decision", "Approver", "Date", "Outcome", "Evidence (live)"]),
        hide_index=True)
    if citing:
        chosen = st.selectbox("Review trail for", [d.decision_id for d in reversed(citing)],
                              key="orchestrator_trail_decision")
        st.markdown(links.trail(chosen).to_markdown())


# --------------------------------------------------------------------------- verification evidence (v0.1.2)

EVIDENCE_STATUSES = (TaskStatus.APPROVED, TaskStatus.ACTIVE, TaskStatus.COMPLETED)
BADGE = {vf.CURRENT: "green", vf.PASSED: "green", vf.PASSED_WITH_WARNINGS: "orange", vf.STALE: "orange",
         vf.DIRTY_PROVISIONAL: "orange", vf.FAILED_BLOCKERS: "red", vf.UNVERIFIED: "red"}


def _freshness_banner(packet_id: str, state: str) -> None:
    if state != vf.CURRENT:
        st.warning(f"Verification evidence {packet_id} is {state}: {vf.FRESHNESS_NOTE[state]}.")


def render_evidence(governance: Governance, settings: Settings) -> None:
    """Attach MCP Auditor reports to a task as immutable packets, and inspect them with computed freshness."""
    st.header("Verification Evidence")
    tasks = [t for t in governance.list_tasks() if t.status in EVIDENCE_STATUSES]
    if not tasks:
        st.caption("Evidence is attached to approved, active or completed tasks. None yet.")
        return
    by_id = {t.task_id: t for t in tasks}
    task = by_id[st.selectbox("Task", list(reversed(by_id)), key="orchestrator_evidence_task",
                              format_func=lambda i: f"{i} · {by_id[i].status.value}")]
    docs = settings.resolve(settings.orchestrator.docs_dir)
    store, review_sha = vf.EvidenceStore(docs), vf.current_sha(PROJECT_ROOT)
    try:
        ids = store.packet_ids(task.task_id)
        latest = vf.summary_for_tasks(store, [task.task_id], review_sha, PROJECT_ROOT)
    except vf.VerificationError as exc:
        st.error(str(exc))
        return
    if latest:
        packet, state, summary = latest
        st.markdown(f"Freshness :{BADGE[state]}-badge[{state}] · Gate verdict "
                    f":{BADGE[packet.gate_verdict]}-badge[{packet.gate_verdict}]")
        _freshness_banner(packet.packet_id, state)
        st.markdown(summary)
        with st.expander("Prompt with this evidence"):
            prompt = generate_prompt(task, docs, verification_summary=summary).prompt
            st.code(prompt, language="markdown")
        if len(ids) > 1:
            chosen = st.selectbox("History (immutable)", list(reversed(ids)), key="orchestrator_evidence_history")
            old = store.load(chosen)
            st.markdown(vf.format_verification_summary(old, review_sha, store.relative_path(chosen, PROJECT_ROOT)))
        cited = packet.packet_id if len(ids) == 1 else st.session_state.get("orchestrator_evidence_history", ids[-1])
        links = _Links(governance, settings)
        st.caption("Cite in DECISIONS.md notes or the group chat:")
        st.markdown(links.pill(links.ref(cited)))
        st.code(f"{cited} ({store.relative_path(cited, PROJECT_ROOT)})", language="text")
        if st.button("Share to Group Chat", key="orchestrator_evidence_share",
                     help="Posts a packet note in the room. It dispatches nothing and changes no task or packet."):
            message = tl.share_packet(links.chat, links.ref(cited))
            st.session_state[FLASH] = f"Shared {cited} in the group chat ({message.timestamp})."
            st.rerun()
        with st.expander("Review trail"):
            st.markdown(links.trail(cited).to_markdown())
    else:
        st.caption(f"No evidence for {task.task_id} yet.")

    with st.form("orchestrator_evidence_form"):
        st.caption("Run `mcp-auditor audit . --baseline .mcp-auditor-baseline.json --fail-on-new-cycles "
                   "--max-hotspot-delta 5 --max-risk-delta 1 --format json` and attach it right away: the commit "
                   "and working-tree state are captured now unless you override them.")
        text = st.text_area("Report JSON", height=120, key="orchestrator_evidence_json")
        path = st.text_input("…or a JSON file path (relative to the project)", key="orchestrator_evidence_path")
        left, middle, right = st.columns(3)
        scan = left.selectbox("Scan context", ["branch_head", "pr_merge_commit", "unknown"],
                              key="orchestrator_evidence_scan")
        sha = middle.text_input("Audited SHA (override)", key="orchestrator_evidence_sha")
        dirty = right.selectbox("Working tree at audit", list(vf.DIRTY_CHOICES), format_func=vf.DIRTY_CHOICES.get,
                                key="orchestrator_evidence_dirty")
        notes = st.text_input("Reviewer notes (optional)", key="orchestrator_evidence_notes")
        attach = st.form_submit_button("Attach evidence")
    if attach:
        try:
            packet = vf.attach_from_inputs(store, task.task_id, text, PROJECT_ROOT, report_path=path,
                                           sha_override=sha, dirty_choice=dirty, scan_context=scan,
                                           reviewer_notes=notes)
        except (vf.VerificationError, OSError) as exc:
            st.error(str(exc))
            return
        st.session_state[FLASH] = (f"{packet.packet_id} attached to {task.task_id}: "
                                   f"{packet.gate_verdict}, {vf.freshness(packet, review_sha)}.")
        st.rerun()


# --------------------------------------------------------------------------- packet links (v0.1.3)


class _Links:
    """Read-only packet resolution for one page run (one HEAD lookup, one decisions read)."""

    def __init__(self, governance: Governance, settings: Settings, chat: GroupChat | None = None) -> None:
        docs = settings.resolve(settings.orchestrator.docs_dir)
        self.governance, self.store = governance, vf.EvidenceStore(docs)
        self.chat = chat or GroupChat(docs, settings.orchestrator.group_chat_file)
        self.review_sha, self.decisions = vf.current_sha(PROJECT_ROOT), governance.list_decisions()

    def ref(self, packet_id: str) -> tl.PacketRef:
        return tl.resolve_packet(self.store, packet_id, self.review_sha, self.decisions, PROJECT_ROOT)

    def trail(self, start: str) -> tl.ReviewTrail:
        return tl.resolve_review_trail(start, self.governance, self.store, self.review_sha, self.chat, PROJECT_ROOT)

    @staticmethod
    def pill(ref: tl.PacketRef) -> str:
        if not ref.ok:
            return f":red-badge[NOT FOUND] `{ref.packet_id}`"
        return (f":{BADGE[ref.verdict]}-badge[{ref.verdict}] :{BADGE[ref.freshness]}-badge[{ref.freshness}] "
                f"`{ref.packet_id}` · audited `{ref.short_sha}`")

    def drawer(self, packet_id: str) -> None:
        trail = self.trail(packet_id)
        st.markdown(self.pill(trail.packets[0]))
        with st.expander(f"Packet snapshot · {packet_id}"):
            st.markdown(tl.drawer_markdown(trail, self.review_sha))
