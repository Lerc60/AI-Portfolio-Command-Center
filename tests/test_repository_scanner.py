"""Repository scanner and SQLite integration tests."""
from pathlib import Path
import sqlite3

import pytest

from core_kit.sqlite_store import SQLiteStore
from projects.mcp_auditor.language_detector import detect_language
from projects.mcp_auditor.repository_scanner import EXCLUDED_DIRS, discover_files
from projects.mcp_auditor.repository_service import RepositoryService


@pytest.mark.parametrize(("extension", "expected"), [
    (".PY", "Python"), (".js", "JavaScript"), (".ts", "TypeScript"),
    (".jsx", "React"), (".tsx", "React"), (".cs", "C#"),
    (".json", "JSON"), (".yml", "YAML"), (".yaml", "YAML"),
    (".md", "Markdown"), (".html", "HTML"), (".css", "CSS"), (".sql", "SQL"),
    (".txt", "Other"), (".bin", "Other"), ("", "Other"),
])
def test_language_detection(extension: str, expected: str) -> None:
    assert detect_language(extension) == expected


def test_recursive_count_and_exclusions(tmp_path: Path) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "main.PY").touch()
    (tmp_path / "notes.txt").touch()
    for name in EXCLUDED_DIRS:
        excluded = source / name.upper()
        excluded.mkdir()
        (excluded / "ignored.py").touch()
    scan = discover_files(tmp_path)
    assert {file.file_path for file in scan.files} == {"notes.txt", "src/main.PY"}
    assert scan.skipped_entries == 0


def test_database_insertion_and_rescan(tmp_path: Path, store: SQLiteStore) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    source = root / "main.py"
    source.write_bytes(b"pass")
    (root / "README.md").write_bytes(b"hello")
    service = RepositoryService(store)
    first = service.scan_repository(root)
    assert store.count("repositories") == 1
    assert store.count("repository_files") == 2
    assert store.count("scan_history") == 1
    assert service.get_repository_stats(first.repository_id).model_dump() == {
        "total_files": 2, "total_languages": 2, "size_bytes": 9,
    }
    assert {row.language: row.total_files for row in service.get_language_breakdown(first.repository_id)} == {
        "Python": 1, "Markdown": 1,
    }

    source.unlink()
    second = service.scan_repository(root / ".")
    assert second.repository_id == first.repository_id
    assert [file.file_path for file in service.get_repository_files(first.repository_id)] == ["README.md"]
    history = store.query("SELECT total_files, total_languages FROM scan_history ORDER BY id")
    assert history == [{"total_files": 2, "total_languages": 2}, {"total_files": 1, "total_languages": 1}]


def test_invalid_paths(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        discover_files(tmp_path / "missing")
    file = tmp_path / "regular.txt"
    file.touch()
    with pytest.raises(NotADirectoryError):
        discover_files(file)
    with pytest.raises(ValueError):
        discover_files(" ")


def test_failed_rescan_preserves_previous_snapshot(tmp_path: Path, store: SQLiteStore) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").touch()
    service = RepositoryService(store)
    result = service.scan_repository(root)
    store.execute("""
        CREATE TRIGGER reject_history BEFORE INSERT ON scan_history
        BEGIN SELECT RAISE(ABORT, 'test failure'); END;
    """)
    (root / "b.py").touch()
    with pytest.raises(sqlite3.IntegrityError):
        service.scan_repository(root)
    assert [file.file_path for file in service.get_repository_files(result.repository_id)] == ["a.py"]
    assert store.count("scan_history") == 1

def test_unreadable_subdirectory_does_not_stop_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from projects.mcp_auditor import repository_scanner

    blocked = tmp_path / "blocked"
    blocked.mkdir()
    (tmp_path / "visible.py").touch()
    scandir = repository_scanner.os.scandir

    def guarded_scandir(path: Path):
        if path == blocked:
            raise PermissionError("test directory is unreadable")
        return scandir(path)

    monkeypatch.setattr(repository_scanner.os, "scandir", guarded_scandir)
    scan = discover_files(tmp_path)
    assert scan.skipped_entries == 1
    assert [file.file_name for file in scan.files] == ["visible.py"]
