-- MCP Auditor Sprint 3: Architecture Inventory Engine.
-- Deterministic snapshot of a scanned repository's modules, layers, entry points
-- and module relationships. Each scan replaces a repository's rows.
-- Keep in sync with the same block at the end of database/schema.sql.

CREATE TABLE IF NOT EXISTS architecture_modules (
    id            INTEGER PRIMARY KEY,
    repository_id INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    module_name   TEXT    NOT NULL,
    module_path   TEXT    NOT NULL,
    language      TEXT    NOT NULL,
    layer_name    TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS module_relationships (
    id                INTEGER PRIMARY KEY,
    repository_id     INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    source_module     TEXT    NOT NULL,
    target_module     TEXT    NOT NULL,
    relationship_type TEXT    NOT NULL,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS technology_layers (
    id            INTEGER PRIMARY KEY,
    repository_id INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    layer_name    TEXT    NOT NULL,
    module_count  INTEGER NOT NULL CHECK (module_count >= 0),
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS entry_points (
    id            INTEGER PRIMARY KEY,
    repository_id INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    file_path     TEXT    NOT NULL,
    entry_type    TEXT    NOT NULL,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_architecture_modules_repository ON architecture_modules (repository_id, layer_name);
CREATE INDEX IF NOT EXISTS idx_module_relationships_repository ON module_relationships (repository_id, relationship_type);
CREATE INDEX IF NOT EXISTS idx_technology_layers_repository ON technology_layers (repository_id);
CREATE INDEX IF NOT EXISTS idx_entry_points_repository ON entry_points (repository_id);
