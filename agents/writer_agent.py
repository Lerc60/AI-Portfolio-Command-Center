"""Writing agent: Writes a polished report from the analysis."""
from __future__ import annotations

from agents.base import BaseAgent


class WriterAgent(BaseAgent):
    """Writes a polished report from the analysis."""

    name = "writer"
    role = "Writing"
    prompt_file = "reporting/writer_agent.md"

    def build_prompt(self, task: str, context: str = "") -> str:
        """Frame the task for the writing step."""
        return (
            f"Write a clear, well-structured Markdown report on '{task}' with an executive "
            f"summary, findings and recommendations.\n\nAnalysis:\n{context}"
        )
