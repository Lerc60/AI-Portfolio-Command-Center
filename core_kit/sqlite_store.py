"""SQLite persistence layer.

A thin wrapper over the standard ``sqlite3`` module that returns rows as
dicts or pandas DataFrames. ``sqlite-utils`` is installed as well for ad-hoc
scripting, but the app itself only relies on the standard library here.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Sequence

import pandas as pd

from core_kit.settings import get_settings


class SQLiteStore:
    """Small data-access helper around one SQLite database file."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        settings = get_settings()
        self.settings = settings
        self.db_path = Path(db_path) if db_path else settings.resolve(settings.database.path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection that commits on success and rolls back on error."""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ------------------------------------------------------------- schema
    def initialize(self, schema_path: str | Path | None = None) -> None:
        """Run schema.sql (idempotent: it only uses IF NOT EXISTS / OR IGNORE)."""
        path = Path(schema_path) if schema_path else self.settings.resolve(
            self.settings.database.schema_path
        )
        with self.connect() as conn:
            conn.executescript(path.read_text(encoding="utf-8"))

    def is_initialized(self) -> bool:
        """True when the core tables exist."""
        rows = self.query(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='projects'"
        )
        return bool(rows)

    # ------------------------------------------------------------- queries
    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Execute a write statement and return ``lastrowid``."""
        with self.connect() as conn:
            cur = conn.execute(sql, params)
            return cur.lastrowid or 0

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        """Run a SELECT and return a list of dicts."""
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(sql, params).fetchall()]

    def query_df(self, sql: str, params: Sequence[Any] = ()) -> pd.DataFrame:
        """Run a SELECT and return a DataFrame."""
        with self.connect() as conn:
            return pd.read_sql_query(sql, conn, params=tuple(params))

    def insert(self, table: str, row: dict[str, Any]) -> int:
        """Insert one row (dict of column -> value) and return its id."""
        _check_identifier(table)
        for col in row:
            _check_identifier(col)
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        return self.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", list(row.values()))

    def update(self, table: str, row_id: int, values: dict[str, Any]) -> None:
        """Update columns of the row with primary key ``row_id``."""
        _check_identifier(table)
        for col in values:
            _check_identifier(col)
        assignments = ", ".join(f"{col} = ?" for col in values)
        self.execute(f"UPDATE {table} SET {assignments} WHERE id = ?", [*values.values(), row_id])

    def count(self, table: str) -> int:
        """Number of rows in ``table``."""
        _check_identifier(table)
        return self.query(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]

    def log_audit(self, action: str, detail: str = "", actor: str = "system") -> None:
        """Append an entry to the audit_log table."""
        self.insert("audit_log", {"actor": actor, "action": action, "detail": detail})

    # ------------------------------------------------------------- backup
    def backup(self, dest_dir: str | Path | None = None) -> Path:
        """Write a consistent, timestamped copy of the database and return its path."""
        target_dir = Path(dest_dir) if dest_dir else self.settings.resolve(
            self.settings.database.backup_dir
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"app_{datetime.now():%Y%m%d_%H%M%S}.db"
        src = sqlite3.connect(self.db_path)
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return target


def _check_identifier(name: str) -> None:
    if not name.replace("_", "a").isalnum():
        raise ValueError(f"Unsafe SQL identifier: {name!r}")
