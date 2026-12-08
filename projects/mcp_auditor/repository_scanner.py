"""Discover repository file metadata without reading file contents."""
from __future__ import annotations

import os
import stat
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel

from core_kit.logger import get_logger
from projects.mcp_auditor.language_detector import detect_language

log = get_logger(__name__)
EXCLUDED_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "dist", "build",
    "__pycache__", ".idea", ".vscode", "outputs", "logs",
})


class RepositoryFile(BaseModel):
    """Metadata for a regular file relative to the repository root."""

    file_path: str
    file_name: str
    extension: str
    language: str
    size_bytes: int
    last_modified: datetime


class RepositoryScan(BaseModel):
    """Files successfully indexed and the number of filesystem errors."""

    root: Path
    files: list[RepositoryFile]
    skipped_entries: int


def discover_files(repository_path: str | Path) -> RepositoryScan:
    """Walk a local folder, skipping excluded directories and directory links."""
    try:
        if isinstance(repository_path, str) and not repository_path.strip():
            raise ValueError("Enter a repository folder path.")
        root = Path(repository_path).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise NotADirectoryError(f"Path is not a folder: {root}")
    except (OSError, ValueError, RuntimeError):
        log.exception("Invalid or inaccessible repository path: %r", repository_path)
        raise

    files: list[RepositoryFile] = []
    skipped_entries = 0
    pending = [root]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False) and entry.name.casefold() in EXCLUDED_DIRS:
                            continue
                        info = entry.stat(follow_symlinks=False)
                        path = Path(entry.path)
                        if stat.S_ISDIR(info.st_mode):
                            # Windows junctions can also leave the root or create loops.
                            if not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                                pending.append(path)
                        elif stat.S_ISREG(info.st_mode):
                            extension = path.suffix.lower()
                            relative_path = path.relative_to(root).as_posix()
                            relative_path.encode("utf-8")  # SQLite requires valid UTF-8.
                            files.append(RepositoryFile(
                                file_path=relative_path,
                                file_name=entry.name,
                                extension=extension,
                                language=detect_language(extension),
                                size_bytes=info.st_size,
                                last_modified=datetime.fromtimestamp(info.st_mtime, timezone.utc),
                            ))
                    except (OSError, ValueError, OverflowError):
                        skipped_entries += 1
                        log.exception("Could not index repository entry: %s", entry.path)
        except OSError:
            log.exception("Could not list repository directory: %s", directory)
            if directory == root:
                raise
            skipped_entries += 1

    return RepositoryScan(root=root, files=files, skipped_entries=skipped_entries)
