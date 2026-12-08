"""Central logging configuration.

Writes to three files in ``logs/``:

* ``application.log`` - everything at the configured level
* ``agents.log``      - messages from loggers under ``aipcc.agents``
* ``errors.log``      - ERROR and above from anywhere

Use ``get_logger(__name__)`` in any module.
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from core_kit.settings import get_settings

ROOT_LOGGER = "aipcc"
_configured = False


def _file_handler(path, level, settings) -> RotatingFileHandler:
    handler = RotatingFileHandler(
        path,
        maxBytes=settings.logging.max_bytes,
        backupCount=settings.logging.backup_count,
        encoding="utf-8",
        delay=True,
    )
    handler.setLevel(level)
    return handler


def _configure() -> None:
    global _configured
    if _configured:
        return
    settings = get_settings()
    log_dir = settings.resolve(settings.logging.directory)
    log_dir.mkdir(parents=True, exist_ok=True)
    level = getattr(logging, settings.logging.level.upper(), logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")

    root = logging.getLogger(ROOT_LOGGER)
    root.setLevel(level)
    root.propagate = False
    handlers = [
        _file_handler(log_dir / "application.log", level, settings),
        _file_handler(log_dir / "errors.log", logging.ERROR, settings),
        logging.StreamHandler(),
    ]
    for handler in handlers:
        handler.setFormatter(fmt)
        root.addHandler(handler)

    agents_handler = _file_handler(log_dir / "agents.log", level, settings)
    agents_handler.setFormatter(fmt)
    logging.getLogger(f"{ROOT_LOGGER}.agents").addHandler(agents_handler)
    _configured = True


def get_logger(name: str) -> logging.Logger:
    """Return a logger namespaced under ``aipcc``."""
    _configure()
    if not name.startswith(ROOT_LOGGER):
        name = f"{ROOT_LOGGER}.{name}"
    return logging.getLogger(name)
