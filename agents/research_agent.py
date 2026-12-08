"""Research agent: Gathers facts, sources and open questions about a topic."""
from __future__ import annotations

from agents.base import BaseAgent


class ResearchAgent(BaseAgent):
    """Gathers facts, sources and open questions about a topic."""

    name = "research"
    role = "Research"
    prompt_file = "research/research_agent.md"

    def build_prompt(self, task: str, context: str = "") -> str:
        """Frame the task for the research step."""
        return (
            f"Research the topic below. List key facts, notable sources, competing viewpoints "
            f"and open questions as structured Markdown.\n\nTopic: {task}"
        )
