"""Build exportable reports from an agent run."""
from __future__ import annotations

from pathlib import Path

from core_kit.exporters import export_report
from core_kit.models import AgentRun


def build_sections(run: AgentRun) -> list[dict[str, str]]:
    """One report section per agent step."""
    return [{"heading": r.agent.title(), "body": r.output} for r in run.results]


def export_run(run: AgentRun) -> Path:
    """Export the full run (all steps) as a Markdown report."""
    return export_report(f"Research report: {run.topic}", build_sections(run))
