"""Pipeline orchestrator.

Runs Research -> Analyst -> Writer -> Reviewer -> QA in sequence, passing
each step's output to the next, and records the run and final report in
SQLite.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Callable

from agents.analyst_agent import AnalystAgent
from agents.base import BaseAgent
from agents.qa_agent import QAAgent
from agents.research_agent import ResearchAgent
from agents.reviewer_agent import ReviewerAgent
from agents.writer_agent import WriterAgent
from core_kit.llm_client import LLMClient
from core_kit.logger import get_logger
from core_kit.models import AgentResult, AgentRun
from core_kit.sqlite_store import SQLiteStore

StepCallback = Callable[[int, AgentResult], None]


class Orchestrator:
    """Sequential multi-agent pipeline."""

    pipeline_name = "research_factory"

    def __init__(self, llm: LLMClient | None = None, store: SQLiteStore | None = None) -> None:
        self.llm = llm or LLMClient()
        self.store = store or SQLiteStore()
        self.log = get_logger("agents.orchestrator")
        self.pipeline: list[BaseAgent] = [
            ResearchAgent(self.llm),
            AnalystAgent(self.llm),
            WriterAgent(self.llm),
            ReviewerAgent(self.llm),
            QAAgent(self.llm),
        ]

    def run(self, topic: str, on_step: StepCallback | None = None) -> AgentRun:
        """Run every agent on ``topic`` and persist the outcome."""
        run = AgentRun(pipeline=self.pipeline_name, topic=topic)
        run.id = self.store.insert(
            "agent_runs",
            {"pipeline": run.pipeline, "topic": topic, "model": getattr(self.llm, "model", "")},
        )
        self.store.log_audit("pipeline.start", f"{run.pipeline}: {topic}")
        context = ""
        try:
            for index, agent in enumerate(self.pipeline):
                result = agent.run(topic, context)
                run.results.append(result)
                context = result.output
                if on_step:
                    on_step(index, result)
            run.status = "completed"
        except Exception:
            run.status = "failed"
            self.log.exception("Pipeline failed for topic %r", topic)
            raise
        finally:
            run.finished_at = datetime.now()
            self.store.update(
                "agent_runs",
                run.id,
                {
                    "status": run.status,
                    "finished_at": run.finished_at.isoformat(timespec="seconds"),
                    "output_json": json.dumps([r.model_dump() for r in run.results]),
                },
            )
            self.store.log_audit("pipeline.finish", f"run {run.id}: {run.status}")

        self.store.insert(
            "reports",
            {"title": f"Research report: {topic}", "body": run.final_output, "run_id": run.id},
        )
        return run
