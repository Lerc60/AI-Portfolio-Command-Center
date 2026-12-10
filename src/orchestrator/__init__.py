"""AI Orchestrator v0.1.1: human-governed routing of tasks to AI agents, with a shared group chat.

AI recommends → human approves → the human runs the generated prompt. Nothing
in this package calls an agent or executes a task.

* ``models``: TaskType, TaskStatus, AgentProfile, RoutingRecommendation, ApprovalTask, DecisionRecord.
* ``registry``: agent profiles parsed from ``docs/project/AGENTS.md``.
* ``classifier``: deterministic keyword classification, agent recommendation, confidence, context files.
* ``governance``: approval queue, active tasks and decisions in ``docs/project/*.md``.
* ``prompt_generator``: prompt packages for Claude, Gemini, ChatGPT, Copilot and local models, with optional
  room context and a verification-gate section (the v0.1.2 MCP Auditor hook).
* ``group_chat`` (v0.1.1): the shared room feed in ``docs/project/GROUP_CHAT.md`` and governed dispatch.
* ``verification`` (v0.1.2): immutable MCP Auditor evidence packets per task, computed freshness, and the
  ``verification_summary`` text for prompts. Reads the auditor's JSON; never imports it.
* ``trace_links`` (v0.1.3): read-only packet links (``VP-T-xxxx-NNN``), live status pills, review trails
  (task -> dispatch -> commit -> packet -> decision) and sharing a packet note to the group chat.

Independent of the MCP Auditor: it imports nothing from ``projects.mcp_auditor``.
"""
__version__ = "0.1.3"
