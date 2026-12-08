"""Extract URLs from text and format simple citations."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

URL_PATTERN = re.compile(r"https?://[^\s)\]>\"']+")


@dataclass
class Citation:
    """A minimal web citation."""

    url: str
    title: str = ""
    accessed: date | None = None

    def format(self) -> str:
        """Render as a short APA-like reference."""
        accessed = (self.accessed or date.today()).strftime("%B %d, %Y")
        title = self.title or self.url
        return f"{title}. Retrieved {accessed}, from {self.url}"


def extract_citations(text: str) -> list[Citation]:
    """Find unique URLs in ``text`` (in order of appearance)."""
    seen: dict[str, None] = {}
    for match in URL_PATTERN.findall(text):
        seen.setdefault(match.rstrip(".,;"), None)
    return [Citation(url=url) for url in seen]


def bibliography(text: str) -> str:
    """Markdown bibliography of every URL in ``text``."""
    citations = extract_citations(text)
    if not citations:
        return "_No sources cited._"
    return "\n".join(f"{i}. {c.format()}" for i, c in enumerate(citations, 1))
