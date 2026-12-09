"""AI Orchestrator v0.1 (Phase 1 MVP): human-governed routing of tasks to AI agents.

AI recommends → human approves → the human runs the generated prompt. Nothing
in this package calls an agent or executes a task.

* ``models``: TaskType, TaskStatus, AgentProfile, RoutingRecommendation, ApprovalTask, DecisionRecord.
* ``registry``: agent profiles parsed from ``docs/project/AGENTS.md``.
* ``classifier``: deterministic keyword classification, agent recommendation, confidence, context files.
* ``governance``: approval queue, active tasks and decisions in ``docs/project/*.md``.
* ``prompt_generator``: prompt packages for Claude, Gemini, ChatGPT, Copilot and local models.

Independent of the MCP Auditor: it imports nothing from ``projects.mcp_auditor``.
"""
__version__ = "0.1.0"
