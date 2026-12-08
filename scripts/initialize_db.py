"""Create (or re-apply) the database schema from database/schema.sql.

    python scripts/initialize_db.py [--reset]

``--reset`` deletes the existing database first (a backup is taken).
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core_kit.sqlite_store import SQLiteStore


def main() -> None:
    """Initialise the database."""
    store = SQLiteStore()
    if "--reset" in sys.argv and store.db_path.exists():
        print(f"Backup written to {store.backup()}")
        store.db_path.unlink()
    store.initialize()
    print(f"Schema applied to {store.db_path} ({store.count('projects')} projects seeded)")


if __name__ == "__main__":
    main()
