"""A minimal sequential workflow runner.

Steps are callables that take and return a context dict. Useful for simple
automations (and for mirroring Power Automate flows locally).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from core_kit.logger import get_logger

Step = Callable[[dict[str, Any]], dict[str, Any]]
log = get_logger("workflow")


@dataclass
class Workflow:
    """An ordered list of named steps."""

    name: str
    steps: list[tuple[str, Step]] = field(default_factory=list)

    def add(self, name: str, step: Step) -> "Workflow":
        """Append a step; returns self for chaining."""
        self.steps.append((name, step))
        return self

    def run(self, context: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute all steps in order, threading the context through."""
        ctx = dict(context or {})
        for step_name, step in self.steps:
            log.info("[%s] running step %s", self.name, step_name)
            ctx = step(ctx)
        return ctx
