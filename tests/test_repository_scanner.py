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


# --------------------------------------------------------------------------- repository path resolution
# A repository can be entered as an absolute path, a relative path, or a bare folder name. A bare name is
# looked up in the working folder, among already scanned repositories, and in the configured search roots.

from projects.mcp_auditor.repository_scanner import (  # noqa: E402
    RepositoryNotFoundError, RepositoryPathError, resolve_repository_path,
)


@pytest.fixture
def projects_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A 'Projects' folder holding two repositories; the working folder is the app inside it."""
    projects = tmp_path / "Projects"
    for name in ("AI-Portfolio-Command-Center", "flask"):
        (projects / name).mkdir(parents=True)
        (projects / name / "main.py").write_text("pass\n")
    monkeypatch.chdir(projects / "AI-Portfolio-Command-Center")
    return projects


def test_resolve_repository_name_in_search_root(projects_dir: Path) -> None:
    expected = (projects_dir / "AI-Portfolio-Command-Center").resolve()
    assert resolve_repository_path("AI-Portfolio-Command-Center", search_roots=[projects_dir]) == expected
    assert resolve_repository_path("  'flask'  ", search_roots=[projects_dir]) == (projects_dir / "flask").resolve()


def test_resolve_repository_name_of_scanned_repository(projects_dir: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere" / "tool"
    elsewhere.mkdir(parents=True)
    assert resolve_repository_path("TOOL", known_repositories=[elsewhere]) == elsewhere.resolve()  # any case


def test_resolve_absolute_path(projects_dir: Path) -> None:
    repo = projects_dir / "flask"
    assert resolve_repository_path(str(repo.resolve())) == repo.resolve()
    assert resolve_repository_path(f'"{repo.resolve()}"') == repo.resolve()  # quotes from "Copy as path"


def test_resolve_relative_path_keeps_working_folder_behaviour(projects_dir: Path) -> None:
    assert resolve_repository_path("../flask", search_roots=[]) == (projects_dir / "flask").resolve()
    assert resolve_repository_path(".") == (projects_dir / "AI-Portfolio-Command-Center").resolve()


def test_resolve_missing_repository(projects_dir: Path) -> None:
    with pytest.raises(RepositoryNotFoundError, match="No folder named 'no-such-repo'"):
        resolve_repository_path("no-such-repo", search_roots=[projects_dir])
    with pytest.raises(RepositoryNotFoundError, match="Folder not found"):
        resolve_repository_path(str(projects_dir / "no-such-repo"))
    assert issubclass(RepositoryNotFoundError, FileNotFoundError)  # existing callers catching OSError still work


@pytest.mark.parametrize("text", ["", "   ", '""', "bad\x00name", "C:\\Projects\x00C:\\Projects"])
def test_resolve_invalid_path(text: str) -> None:
    with pytest.raises(RepositoryPathError):
        resolve_repository_path(text)
    assert issubclass(RepositoryPathError, ValueError)


def test_resolve_path_the_system_rejects(projects_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Windows raises WinError 123 for e.g. a path pasted twice ('C:\\...ProjectsC:\\...Projects').
    def bad_syntax(self, strict=False):
        raise OSError(22, "The filename, directory name, or volume label syntax is incorrect")

    monkeypatch.setattr(Path, "resolve", bad_syntax)
    with pytest.raises(RepositoryPathError, match="not a valid folder path"):
        resolve_repository_path("C:/Projects/C:/Projects")
    with pytest.raises(RepositoryPathError, match="not a valid folder name"):
        resolve_repository_path("flask", search_roots=[projects_dir])


def test_resolve_file_instead_of_folder(projects_dir: Path) -> None:
    with pytest.raises(NotADirectoryError):
        resolve_repository_path(str(projects_dir / "flask" / "main.py"))


def test_resolve_ambiguous_name(projects_dir: Path, tmp_path: Path) -> None:
    other = tmp_path / "Other"
    (other / "flask").mkdir(parents=True)
    with pytest.raises(RepositoryPathError, match="matches several folders"):
        resolve_repository_path("flask", search_roots=[projects_dir, other])
    # The same folder reached two ways is one match.
    assert resolve_repository_path("flask", search_roots=[projects_dir, projects_dir / "flask" / ".."]) == (
        projects_dir / "flask").resolve()


def test_scan_by_repository_name(projects_dir: Path, store: SQLiteStore) -> None:
    service = RepositoryService(store, search_roots=[projects_dir])
    by_name = service.scan_repository("AI-Portfolio-Command-Center")
    by_path = service.scan_repository(str(projects_dir / "AI-Portfolio-Command-Center"))
    assert by_name.repository_id == by_path.repository_id  # one repositories row, normalised path
    assert store.count("repositories") == 1
    assert [f.file_path for f in service.get_repository_files(by_name.repository_id)] == ["main.py"]


def test_scan_by_name_of_previously_scanned_repository(projects_dir: Path, tmp_path: Path, store: SQLiteStore) -> None:
    elsewhere = tmp_path / "elsewhere" / "tool"
    elsewhere.mkdir(parents=True)
    service = RepositoryService(store, search_roots=[])
    first = service.scan_repository(elsewhere)
    assert service.scan_repository("tool").repository_id == first.repository_id


def test_scan_missing_repository_writes_nothing(projects_dir: Path, store: SQLiteStore) -> None:
    service = RepositoryService(store, search_roots=[projects_dir])
    with pytest.raises(RepositoryNotFoundError):
        service.scan_repository("no-such-repo")
    assert store.count("repositories") == 0


def test_default_search_roots_include_the_apps_parent_folder(store: SQLiteStore) -> None:
    from core_kit.settings import PROJECT_ROOT

    assert PROJECT_ROOT.parent in RepositoryService(store).search_roots


# --------------------------------------------------------------------------- Streamlit


def _render_mcp_auditor(db_path: str) -> None:
    from core_kit.settings import get_settings
    from core_kit.sqlite_store import SQLiteStore
    from streamlit_pages import mcp_auditor

    mcp_auditor.render(SQLiteStore(db_path), get_settings())


def _scan_from_page(store: SQLiteStore, text: str):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_render_mcp_auditor, args=(str(store.db_path),), default_timeout=30)
    at.run()
    next(t for t in at.text_input if t.label == "Repository folder path").input(text)
    next(b for b in at.button if b.label == "Scan Repository").click()
    return at.run()


def test_page_scans_by_repository_name(store: SQLiteStore, tmp_path: Path) -> None:
    repo = tmp_path / "elsewhere" / "named-repo"
    repo.mkdir(parents=True)
    (repo / "main.py").write_text("pass\n")
    first = RepositoryService(store).scan_repository(repo)  # known by name from now on
    at = _scan_from_page(store, "named-repo")
    assert not at.exception
    assert any("Scan complete" in s.value for s in at.success)
    assert at.session_state["active_repository_id"] == first.repository_id
    assert store.count("repositories") == 1


def test_page_reports_missing_repository_name(store: SQLiteStore) -> None:
    at = _scan_from_page(store, "no-such-repo-7f3a")
    assert not at.exception
    errors = [e.value for e in at.error]
    assert any("No folder named 'no-such-repo-7f3a'" in e for e in errors)
    assert not any("database" in e for e in errors)
    assert store.count("repositories") == 0
