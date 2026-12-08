"""Core toolkit shared by every module of the Command Center.

Exposes settings, logging, SQLite storage, the Ollama LLM client,
exporters and pydantic data models.
"""
from core_kit.settings import PROJECT_ROOT, Settings, get_settings

__all__ = ["PROJECT_ROOT", "Settings", "get_settings"]
