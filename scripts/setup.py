"""First-time setup.

Creates runtime folders, copies ``.env.example`` to ``.env`` (if missing) and
initialises the SQLite database. Pass ``--install`` to also pip-install
requirements into the current interpreter.

    python scripts/setup.py [--install]
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import shutil
import subprocess

RUNTIME_DIRS = [
    "logs", "database/migrations", "database/backups",
    "outputs/reports", "outputs/pdfs", "outputs/markdown", "outputs/exports", "outputs/screenshots",
]


def main() -> None:
    """Run setup steps."""
    if "--install" in sys.argv:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])

    for rel in RUNTIME_DIRS:
        (ROOT / rel).mkdir(parents=True, exist_ok=True)

    env_file = ROOT / ".env"
    if not env_file.exists():
        shutil.copy(ROOT / ".env.example", env_file)
        print("Created .env from .env.example")

    from core_kit.sqlite_store import SQLiteStore

    store = SQLiteStore()
    store.initialize()
    print(f"Database ready at {store.db_path}")
    print("Setup complete. Launch with:  streamlit run app.py")


if __name__ == "__main__":
    main()
