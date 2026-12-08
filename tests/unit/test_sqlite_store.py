"""Tests for the SQLite store."""
import pytest


def test_schema_seeds_projects(store):
    assert store.is_initialized()
    assert store.count("projects") == 8


def test_insert_update_query(store):
    row_id = store.insert("documents", {"title": "a", "content": "hello"})
    store.update("documents", row_id, {"title": "b"})
    assert store.query("SELECT title FROM documents WHERE id = ?", (row_id,))[0]["title"] == "b"


def test_rejects_unsafe_identifier(store):
    with pytest.raises(ValueError):
        store.insert("documents; DROP TABLE x", {"title": "a"})


def test_backup(store, tmp_path):
    path = store.backup(tmp_path / "bk")
    assert path.exists()
