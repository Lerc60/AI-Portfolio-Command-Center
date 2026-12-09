-- MCP Auditor Sprint 4: Architecture Intelligence (v0.5.0).
-- Deterministic findings computed from the architecture inventory: one score per
-- module and the insights that need attention. Each run replaces a repository's rows.
-- Keep in sync with the same block at the end of database/schema.sql.

CREATE TABLE IF NOT EXISTS architecture_insights (
    id            INTEGER PRIMARY KEY,
    repository_id INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    insight_type  TEXT    NOT NULL,
    title         TEXT    NOT NULL,
    description   TEXT    NOT NULL DEFAULT '',
    score         REAL    NOT NULL DEFAULT 0,
    severity      TEXT    NOT NULL DEFAULT 'INFO' CHECK (severity IN ('INFO', 'LOW', 'MEDIUM', 'HIGH')),
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS module_scores (
    id                     INTEGER PRIMARY KEY,
    repository_id          INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    module_name            TEXT    NOT NULL,
    importance_score       REAL    NOT NULL CHECK (importance_score >= 0),
    inbound_relationships  INTEGER NOT NULL CHECK (inbound_relationships >= 0),
    outbound_relationships INTEGER NOT NULL CHECK (outbound_relationships >= 0),
    created_at             TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_architecture_insights_repository ON architecture_insights (repository_id, insight_type);
CREATE INDEX IF NOT EXISTS idx_module_scores_repository ON module_scores (repository_id, importance_score);
