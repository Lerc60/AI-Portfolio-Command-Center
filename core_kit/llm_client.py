"""Local LLM client for Ollama and LM Studio.

Two providers are supported, selected by ``llm.provider`` in config.yaml
(or the sidebar switch in the app):

* ``ollama``   - Ollama's native REST API (``/api/generate``, ``/api/chat``, ``/api/tags``)
* ``lmstudio`` - LM Studio's OpenAI-compatible server (``/v1/chat/completions``, ``/v1/models``)

When the server is unreachable and ``llm.offline_fallback`` is enabled, calls
return clearly-marked placeholder text so pipelines and the UI keep working.
Reasoning blocks (``<think>...</think>``) emitted by some models are stripped.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Callable

import requests

from core_kit.logger import get_logger
from core_kit.settings import get_settings

log = get_logger("llm")

PROVIDER_LABELS: dict[str, str] = {"ollama": "Ollama", "lmstudio": "LM Studio"}
START_HINTS: dict[str, str] = {
    "ollama": "Start Ollama (`ollama serve`) and pull a model, e.g. `ollama pull llama3.1:8b`.",
    "lmstudio": "In LM Studio open the Developer tab and start the server, or run `lms server start`.",
}
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class LLMError(RuntimeError):
    """Raised when the LLM call fails and offline fallback is disabled."""


@dataclass
class LLMResponse:
    """Result of one LLM call."""

    text: str
    model: str
    offline: bool = False
    duration_ms: int = 0


class LLMClient:
    """Minimal synchronous client for a local Ollama or LM Studio server."""

    def __init__(
        self,
        provider: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        timeout: int | None = None,
        offline_fallback: bool | None = None,
    ) -> None:
        cfg = get_settings().llm
        self.provider = provider or cfg.provider
        if self.provider not in PROVIDER_LABELS:
            raise ValueError(f"Unknown LLM provider {self.provider!r}")
        provider_cfg = getattr(cfg, self.provider)
        self.base_url = (base_url or provider_cfg.base_url).rstrip("/")
        self._model = model or provider_cfg.default_model
        self.temperature = cfg.temperature if temperature is None else temperature
        self.timeout = timeout or cfg.timeout_seconds
        self.offline_fallback = cfg.offline_fallback if offline_fallback is None else offline_fallback

    @property
    def label(self) -> str:
        """Human-readable provider name."""
        return PROVIDER_LABELS[self.provider]

    @property
    def model(self) -> str:
        """Configured model; for LM Studio with none set, the first chat model it offers."""
        if not self._model and self.provider == "lmstudio":
            chat_models = self.chat_models()
            if chat_models:
                self._model = chat_models[0]
        return self._model or "unknown"

    # ------------------------------------------------------------- health
    def _models_url(self) -> str:
        return f"{self.base_url}/api/tags" if self.provider == "ollama" else f"{self.base_url}/models"

    def is_available(self) -> bool:
        """True if the server answers."""
        try:
            return requests.get(self._models_url(), timeout=1.5).ok
        except requests.RequestException:
            return False

    def list_models(self) -> list[str]:
        """Names of models the server offers (empty if unreachable)."""
        try:
            resp = requests.get(self._models_url(), timeout=3)
            resp.raise_for_status()
            data = resp.json()
        except (requests.RequestException, ValueError):
            return []
        if self.provider == "ollama":
            return [m["name"] for m in data.get("models", [])]
        return [m["id"] for m in data.get("data", [])]

    def chat_models(self) -> list[str]:
        """Models usable for chat (embedding models filtered out)."""
        return [m for m in self.list_models() if "embed" not in m.lower()]

    # ------------------------------------------------------------- calls
    def generate(self, prompt: str, system: str | None = None, model: str | None = None) -> LLMResponse:
        """Single-turn completion."""
        if self.provider == "ollama":
            payload: dict[str, Any] = {
                "model": model or self.model,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": self.temperature},
            }
            if system:
                payload["system"] = system
            return self._post("/api/generate", payload, lambda d: d.get("response", ""), prompt)
        messages = [{"role": "system", "content": system}] if system else []
        messages.append({"role": "user", "content": prompt})
        return self.chat(messages, model=model)

    def chat(self, messages: list[dict[str, str]], model: str | None = None) -> LLMResponse:
        """Multi-turn chat; ``messages`` are ``{"role": ..., "content": ...}`` dicts."""
        last = messages[-1]["content"] if messages else ""
        if self.provider == "ollama":
            payload = {
                "model": model or self.model,
                "messages": messages,
                "stream": False,
                "options": {"temperature": self.temperature},
            }
            return self._post(
                "/api/chat", payload, lambda d: d.get("message", {}).get("content", ""), last
            )
        payload = {
            "model": model or self.model,
            "messages": messages,
            "temperature": self.temperature,
            "stream": False,
        }
        return self._post(
            "/chat/completions",
            payload,
            lambda d: (d.get("choices") or [{}])[0].get("message", {}).get("content", ""),
            last,
        )

    def _post(
        self, path: str, payload: dict[str, Any], extract: Callable[[dict], str], prompt: str
    ) -> LLMResponse:
        start = time.perf_counter()
        try:
            resp = requests.post(f"{self.base_url}{path}", json=payload, timeout=self.timeout)
            resp.raise_for_status()
            text = _THINK.sub("", extract(resp.json()) or "").strip()
            return LLMResponse(text, payload["model"], False, _ms(start))
        except requests.RequestException as exc:
            if not self.offline_fallback:
                raise LLMError(f"{self.label}: {exc}") from exc
            log.warning("%s unavailable (%s); returning offline placeholder", self.label, exc)
            return LLMResponse(self._offline_text(prompt), payload["model"], True, _ms(start))

    def _offline_text(self, prompt: str) -> str:
        snippet = " ".join(prompt.split())[:300]
        return (
            f"**[offline mode]** {self.label} is not reachable at {self.base_url}, so this is "
            f"placeholder output. {START_HINTS[self.provider]}\n\n> Prompt received: {snippet}"
        )


def _ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
