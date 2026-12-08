"""Apply pending database migrations and optionally upgrade dependencies.

    python scripts/update.py [--pip]

Migrations are ``database/migrations/*.sql`` files applied in filename order
and recorded in the ``schema_migrations`` table.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import subprocess

from core_kit.settings import get_settings
from core_kit.sqlite_store import SQLiteStore


def apply_migrations(store: SQLiteStore) -> list[str]:
    """Apply every migration not yet recorded; return the versions applied."""
    settings = get_settings()
    migrations_dir = settings.resolve(settings.database.migrations_dir)
    applied = {row["version"] for row in store.query("SELECT version FROM schema_migrations")}
    newly_applied = []
    for path in sorted(migrations_dir.glob("*.sql")):
        version = path.stem
        if version in applied:
            continue
        with store.connect() as conn:
            conn.executescript(path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations (version) VALUES (?)", (version,))
        newly_applied.append(version)
    return newly_applied


def main() -> None:
    """Run the update."""
    if "--pip" in sys.argv:
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "--upgrade", "-r", str(ROOT / "requirements.txt")]
        )
    store = SQLiteStore()
    store.initialize()
    applied = apply_migrations(store)
    print(f"Applied migrations: {', '.join(applied) if applied else 'none pending'}")


if __name__ == "__main__":
    main()
