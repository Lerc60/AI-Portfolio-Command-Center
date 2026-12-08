"""Base class for all agents.

An agent pairs a system prompt (from ``prompts/``) with a prompt builder and
calls the shared ``LLMClient``. Subclasses usually only set class attributes
and override ``build_prompt``.
"""
from __future__ import annotations

import time

from core_kit.llm_client import LLMClient
from core_kit.logger import get_logger
from core_kit.models import AgentResult
from core_kit.settings import get_settings


class BaseAgent:
    """Common agent behaviour."""

    name: str = "base"
    role: str = "General assistant"
    prompt_file: str | None = None  # relative to the prompts/ folder
    default_system_prompt: str = "You are a precise, helpful assistant."

    def __init__(self, llm: LLMClient | None = None) -> None:
        self.llm = llm or LLMClient()
        self.log = get_logger(f"agents.{self.name}")

    def system_prompt(self) -> str:
        """Load the system prompt from prompts/, falling back to the default."""
        if self.prompt_file:
            settings = get_settings()
            path = settings.resolve(settings.paths.prompts) / self.prompt_file
            if path.exists():
                return path.read_text(encoding="utf-8")
        return self.default_system_prompt

    def build_prompt(self, task: str, context: str = "") -> str:
        """Compose the user prompt. Override for agent-specific framing."""
        prompt = f"Task:\n{task}"
        if context:
            prompt += f"\n\nContext from the previous step:\n{context}"
        return prompt

    def run(self, task: str, context: str = "") -> AgentResult:
        """Execute the agent and return its result."""
        start = time.perf_counter()
        self.log.info("%s started: %s", self.name, task[:80])
        response = self.llm.generate(self.build_prompt(task, context), system=self.system_prompt())
        duration = int((time.perf_counter() - start) * 1000)
        self.log.info("%s finished in %d ms (offline=%s)", self.name, duration, response.offline)
        return AgentResult(
            agent=self.name,
            output=response.text,
            model=response.model,
            offline=response.offline,
            duration_ms=duration,
        )
