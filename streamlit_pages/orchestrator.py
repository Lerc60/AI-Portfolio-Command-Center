"""AI Orchestrator page (v0.1): AI recommends → human approves → human runs the prompt.

Sections: New Request, Classification Result, Recommended Agent, Confidence,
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
from src.orchestrator.classifier import recommend_agent
from src.orchestrator.governance import Governance, GovernanceError
from src.orchestrator.models import ApprovalTask, RoutingRecommendation, TaskStatus
from src.orchestrator.prompt_generator import generate_prompt
from src.orchestrator.registry import AgentRegistry, RegistryError

RECOMMENDATION = "orchestrator_recommendation"
FLASH = "orchestrator_flash"
SHOW_PROMPT = "orchestrator_show_prompt"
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

    render_new_request(governance, registry, settings)
    st.divider()
    render_queue(governance, registry, settings)
    st.divider()
    render_history(governance)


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


def render_history(governance: Governance) -> None:
    st.header("Active Tasks")
    active = governance.list_active()
    if active:
        st.dataframe(pd.DataFrame(active), hide_index=True)
    else:
        st.caption("No task has been moved to active yet.")

    st.header("Decision History")
    decisions = governance.list_decisions()
    if decisions:
        st.dataframe(pd.DataFrame(
            [(d.decision_id, d.task_id, d.decision, d.approver, d.date, d.outcome) for d in reversed(decisions)],
            columns=["Decision ID", "Task ID", "Decision", "Approver", "Date", "Outcome"]), hide_index=True)
    else:
        st.caption("No decisions recorded yet.")
