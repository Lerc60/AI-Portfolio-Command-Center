"""Discover repository file metadata without reading file contents.

:func:`resolve_repository_path` turns what a user typed (an absolute path, a
relative path or a bare repository name) into an existing folder;
:func:`discover_files` then walks that folder.
"""
from __future__ import annotations

import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel

from core_kit.logger import get_logger
from projects.mcp_auditor.language_detector import detect_language

log = get_logger(__name__)
EXCLUDED_DIRS = frozenset({
    ".git", ".venv", "venv", "node_modules", "dist", "build",
    "__pycache__", ".idea", ".vscode", "outputs", "logs",
})


class RepositoryPathError(ValueError):
    """The input is not a usable repository path or name (empty, malformed, or ambiguous)."""


class RepositoryNotFoundError(FileNotFoundError):
    """No folder exists for the given repository path or name."""


def _clean(user_input: str | Path) -> str:
    """Strip whitespace and the quotes Windows "Copy as path" adds."""
    text = str(user_input).strip()
    while len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return text


def is_repository_name(text: str) -> bool:
    """True for a bare folder name such as ``flask``: no separator, drive, ``~``, ``.`` or ``..``."""
    return (
        bool(text)
        and "/" not in text and "\\" not in text
        and text not in (".", "..")
        and not text.startswith("~")
        and not Path(text).drive
    )


def resolve_repository_path(
    user_input: str | Path,
    search_roots: Iterable[str | Path] = (),
    known_repositories: Iterable[str | Path] = (),
) -> Path:
    """Return the existing folder a user means, as an absolute resolved path.

    * Absolute and relative paths (anything with a separator, ``.``, ``..``,
      ``~`` or a drive) resolve as before: relative to the working folder.
    * A bare name is looked up, in this order, as a folder in the working
      folder, as the folder name of an already scanned repository
      (``known_repositories``, case-insensitive), and as a sub-folder of each of
      ``search_roots``. The same folder reached several ways is one match;
      two different folders are ambiguous.

    Raises :class:`RepositoryPathError` (empty, malformed or ambiguous input),
    :class:`RepositoryNotFoundError` (nothing found) or :class:`NotADirectoryError`.
    """
    text = _clean(user_input)
    if not text:
        raise RepositoryPathError("Enter a repository folder path or name.")
    if "\x00" in text:
        raise RepositoryPathError(f"{text!r} is not a valid folder path.")

    if not is_repository_name(text):
        path = Path(text).expanduser()
        try:
            resolved = path.resolve(strict=True)
        except FileNotFoundError:
            raise RepositoryNotFoundError(f"Folder not found: {path}") from None
        except (OSError, ValueError, RuntimeError):
            raise RepositoryPathError(f"{text!r} is not a valid folder path.") from None
        if not resolved.is_dir():
            raise NotADirectoryError(f"Path is not a folder: {resolved}")
        return resolved

    wanted = text.casefold()
    candidates = [Path.cwd() / text]
    candidates += [Path(known) for known in known_repositories if Path(known).name.casefold() == wanted]
    roots = [Path(root) for root in search_roots]
    candidates += [root / text for root in roots]

    found: dict[str, Path] = {}
    invalid = False
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError:
            continue
        except (OSError, ValueError, RuntimeError):
            invalid = True
            continue
        if resolved.is_dir():
            found.setdefault(os.path.normcase(str(resolved)), resolved)

    if len(found) == 1:
        return next(iter(found.values()))
    if len(found) > 1:
        raise RepositoryPathError(
            f"'{text}' matches several folders: " + "; ".join(str(p) for p in found.values())
            + ". Enter the full path."
        )
    if invalid:
        raise RepositoryPathError(f"'{text}' is not a valid folder name.")
    looked_in = [str(Path.cwd()), *(str(root) for root in roots)]
    raise RepositoryNotFoundError(
        f"No folder named '{text}' was found in: " + "; ".join(dict.fromkeys(looked_in))
        + ". Enter the full path, or add its parent folder to repository_scanner.search_roots in config.yaml."
    )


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
