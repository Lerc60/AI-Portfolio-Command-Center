"""Tests for project plugin discovery."""
from projects import discover_projects


def test_discovers_all_projects():
    slugs = {p.slug for p in discover_projects()}
    assert {"research_factory", "mcp_auditor", "image_studio", "power_automate"} <= slugs
