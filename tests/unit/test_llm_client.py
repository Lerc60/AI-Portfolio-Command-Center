"""Tests for the Ollama / LM Studio client (HTTP calls are faked)."""
import requests

from core_kit import llm_client
from core_kit.llm_client import LLMClient
from tests.helpers import FakeResponse


def test_lmstudio_uses_openai_chat_api(monkeypatch):
    captured = {}

    def fake_post(url, json, timeout):
        captured.update(url=url, json=json)
        return FakeResponse({"choices": [{"message": {"content": "<think>hmm</think>Hello"}}]})

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    client = LLMClient(provider="lmstudio", base_url="http://x/v1", model="phi-4")
    response = client.generate("hi", system="sys")
    assert captured["url"] == "http://x/v1/chat/completions"
    assert captured["json"]["messages"] == [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hi"},
    ]
    assert response.text == "Hello"  # reasoning block stripped
    assert not response.offline


def test_lmstudio_defaults_to_first_chat_model(monkeypatch):
    models = {"data": [{"id": "text-embedding-nomic"}, {"id": "microsoft/phi-4"}]}
    monkeypatch.setattr(llm_client.requests, "get", lambda url, timeout: FakeResponse(models))
    client = LLMClient(provider="lmstudio", base_url="http://x/v1", model="")
    assert client.model == "microsoft/phi-4"
    assert client.chat_models() == ["microsoft/phi-4"]


def test_ollama_generate(monkeypatch):
    captured = {}

    def fake_post(url, json, timeout):
        captured.update(url=url, json=json)
        return FakeResponse({"response": "ok"})

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    response = LLMClient(provider="ollama", base_url="http://o", model="llama3.1:8b").generate("hi")
    assert captured["url"] == "http://o/api/generate"
    assert response.text == "ok"


def test_offline_fallback(monkeypatch):
    def boom(*args, **kwargs):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(llm_client.requests, "post", boom)
    response = LLMClient(provider="lmstudio", model="m", offline_fallback=True).generate("hello")
    assert response.offline
    assert "LM Studio" in response.text
