"""Tests for the citation engine."""
from modules.citation_engine.citations import extract_citations


def test_extracts_unique_urls():
    text = "See https://example.com/a. Also https://example.com/a and (https://foo.org/x)."
    urls = [c.url for c in extract_citations(text)]
    assert urls == ["https://example.com/a", "https://foo.org/x"]
