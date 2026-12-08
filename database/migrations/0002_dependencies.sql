-- 0002_dependencies: MCP Auditor Sprint 2 (Dependency Analyzer), version 0.3.0.
-- Declared dependencies parsed from requirements.txt, pyproject.toml and package.json.
-- Idempotent. Mirrored in database/schema.sql so the app's startup bootstrap creates it too.

CREATE TABLE IF NOT EXISTS dependencies (
    id              INTEGER PRIMARY KEY,
    repository_id   INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    package_name    TEXT    NOT NULL,
    package_version TEXT    NOT NULL DEFAULT '',
    ecosystem       TEXT    NOT NULL,
    source_file     TEXT    NOT NULL,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_dependencies_repository ON dependencies (repository_id, ecosystem);
