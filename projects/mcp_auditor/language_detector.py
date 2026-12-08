"""Classify files by their lowercase extension."""

LANGUAGES = {
    ".py": "Python", ".js": "JavaScript", ".ts": "TypeScript",
    ".jsx": "React", ".tsx": "React", ".cs": "C#",
    ".json": "JSON", ".yml": "YAML", ".yaml": "YAML",
    ".md": "Markdown", ".html": "HTML", ".css": "CSS", ".sql": "SQL",
}


def detect_language(extension: str) -> str:
    """Return the language for an extension including its leading dot."""
    return LANGUAGES.get(extension.lower(), "Other")
