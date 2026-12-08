"""Project plugins.

Each sub-package of ``projects/`` is a plugin. A plugin declares a ``PLUGIN``
dict in its ``__init__.py``; ``discover_projects()`` finds them all, so adding
a new tool to the dashboard launcher is just adding a folder:

    projects/my_tool/__init__.py
        PLUGIN = {
            "slug": "my_tool",
            "name": "My Tool",
            "description": "What it does",
            "icon": "🧪",
            "status": "planned",
            "page": None,   # or the streamlit_pages module name
        }
"""
from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass


@dataclass
class ProjectPlugin:
    """Metadata describing one project plugin."""

    slug: str
    name: str
    description: str = ""
    icon: str = "🧩"
    status: str = "planned"
    page: str | None = None
    order: int = 100


def discover_projects() -> list[ProjectPlugin]:
    """Import every sub-package and collect its ``PLUGIN`` metadata."""
    plugins: list[ProjectPlugin] = []
    for info in pkgutil.iter_modules(__path__):
        if not info.ispkg:
            continue
        module = importlib.import_module(f"{__name__}.{info.name}")
        meta = getattr(module, "PLUGIN", None)
        if isinstance(meta, dict):
            plugins.append(ProjectPlugin(**meta))
    return sorted(plugins, key=lambda p: (p.order, p.name))
