"""Test doubles shared by several test modules."""
from __future__ import annotations

import requests


class FakeResponse:
    """Minimal stand-in for ``requests.Response``."""

    def __init__(self, data=None, status_code: int = 200, content: bytes = b"") -> None:
        self._data = data
        self.status_code = status_code
        self.ok = status_code < 400
        self.content = content
        self.text = str(data)

    def json(self):
        return self._data

    def raise_for_status(self) -> None:
        if not self.ok:
            raise requests.HTTPError(f"HTTP {self.status_code}")
