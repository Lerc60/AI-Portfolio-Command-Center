"""Quality assurance agent: Runs a final quality checklist over the report."""
from __future__ import annotations

from agents.base import BaseAgent


class QAAgent(BaseAgent):
    """Runs a final quality checklist over the report."""

    name = "qa"
    role = "Quality assurance"
    prompt_file = "review/qa_agent.md"

    def build_prompt(self, task: str, context: str = "") -> str:
        """Frame the task for the quality assurance step."""
        return (
            f"Perform final QA on this report about '{task}'. Return a short checklist "
            f"(accuracy, completeness, citations, tone) with pass/fail and notes, then the "
            f"final report.\n\nReport:\n{context}"
        )
