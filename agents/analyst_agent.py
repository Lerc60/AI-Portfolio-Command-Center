"""Analysis agent: Turns raw research into insights, trends and risks."""
from __future__ import annotations

from agents.base import BaseAgent


class AnalystAgent(BaseAgent):
    """Turns raw research into insights, trends and risks."""

    name = "analyst"
    role = "Analysis"
    prompt_file = "analysis/analyst_agent.md"

    def build_prompt(self, task: str, context: str = "") -> str:
        """Frame the task for the analysis step."""
        return (
            f"Analyse the research notes for the topic '{task}'. Identify the 3-5 most "
            f"important insights, trends, risks and gaps.\n\nResearch notes:\n{context}"
        )
