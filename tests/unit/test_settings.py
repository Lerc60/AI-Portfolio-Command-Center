"""Tests for configuration loading."""
from core_kit.settings import PROJECT_ROOT, _apply_env_overrides, get_settings


def test_settings_load_defaults():
    settings = get_settings()
    assert settings.app.name
    assert settings.llm.provider in ("ollama", "lmstudio")
    assert settings.llm.ollama.base_url.startswith("http")
    assert settings.comfyui.base_url.startswith("http")


def test_resolve_relative_path():
    settings = get_settings()
    assert settings.resolve("database/app.db") == PROJECT_ROOT / "database" / "app.db"


def test_nested_env_overrides(monkeypatch):
    monkeypatch.setenv("LMSTUDIO_MODEL", "microsoft/phi-4")
    monkeypatch.setenv("COMFYUI_URL", "http://127.0.0.1:9999")
    data = _apply_env_overrides({"llm": {"provider": "ollama"}})
    assert data["llm"]["lmstudio"]["default_model"] == "microsoft/phi-4"
    assert data["comfyui"]["base_url"] == "http://127.0.0.1:9999"
    assert data["llm"]["provider"] == "ollama"
