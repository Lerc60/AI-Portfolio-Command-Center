"""Back up the SQLite database (and optionally outputs/) with a timestamp.

    python scripts/backup.py [--outputs]
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import shutil
from datetime import datetime

from core_kit.settings import get_settings
from core_kit.sqlite_store import SQLiteStore


def main() -> None:
    """Run the backup."""
    store = SQLiteStore()
    print(f"Database backup: {store.backup()}")
    if "--outputs" in sys.argv:
        settings = get_settings()
        backup_dir = settings.resolve(settings.database.backup_dir)
        archive = shutil.make_archive(
            str(backup_dir / f"outputs_{datetime.now():%Y%m%d_%H%M%S}"),
            "zip",
            settings.resolve(settings.paths.outputs),
        )
        print(f"Outputs archive: {archive}")


if __name__ == "__main__":
    main()
