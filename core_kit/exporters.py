"""Export helpers for reports and data.

Writes Markdown, JSON and CSV files into ``outputs/`` and renders Jinja2
report templates. PDF export is reserved for ``outputs/pdfs`` (add a
renderer such as WeasyPrint or ReportLab when needed).
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from jinja2 import Environment

from core_kit.settings import get_settings

REPORT_TEMPLATE = """# {{ title }}

_Generated {{ generated }} by AI Portfolio Command Center_

{% for section in sections -%}
## {{ section.heading }}

{{ section.body }}

{% endfor %}"""

_env = Environment(autoescape=False, trim_blocks=True)


def slugify(text: str, max_len: int = 60) -> str:
    """Filesystem-safe slug."""
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return (slug or "untitled")[:max_len]


def _output_dir(subdir: str) -> Path:
    settings = get_settings()
    path = settings.resolve(settings.paths.outputs) / subdir
    path.mkdir(parents=True, exist_ok=True)
    return path


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def render_template(template: str, **context: Any) -> str:
    """Render a Jinja2 template string."""
    return _env.from_string(template).render(**context)


def export_markdown(title: str, body: str, subdir: str = "markdown") -> Path:
    """Write ``body`` as a Markdown file and return its path."""
    path = _output_dir(subdir) / f"{_stamp()}_{slugify(title)}.md"
    path.write_text(f"# {title}\n\n{body}\n", encoding="utf-8")
    return path


def export_report(title: str, sections: list[dict[str, str]]) -> Path:
    """Render a multi-section report (``[{"heading", "body"}]``) to outputs/reports."""
    text = render_template(
        REPORT_TEMPLATE,
        title=title,
        sections=sections,
        generated=datetime.now().strftime("%Y-%m-%d %H:%M"),
    )
    path = _output_dir("reports") / f"{_stamp()}_{slugify(title)}.md"
    path.write_text(text, encoding="utf-8")
    return path


def export_json(data: Any, name: str) -> Path:
    """Write ``data`` as pretty JSON to outputs/exports."""
    path = _output_dir("exports") / f"{_stamp()}_{slugify(name)}.json"
    path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    return path


def export_csv(df: pd.DataFrame, name: str) -> Path:
    """Write a DataFrame as CSV to outputs/exports."""
    path = _output_dir("exports") / f"{_stamp()}_{slugify(name)}.csv"
    df.to_csv(path, index=False)
    return path
