"""Review agent: Critiques and improves the draft report."""
from __future__ import annotations

from agents.base import BaseAgent


class ReviewerAgent(BaseAgent):
    """Critiques and improves the draft report."""

    name = "reviewer"
    role = "Review"
    prompt_file = "review/reviewer_agent.md"

    def build_prompt(self, task: str, context: str = "") -> str:
        """Frame the task for the review step."""
        return (
            f"Review this draft report on '{task}'. Fix unclear wording and unsupported "
            f"claims, then return the improved full report.\n\nDraft:\n{context}"
        )
