-- MCP Auditor Sprint 5: Technical Debt & Coupling Hotspot Scorer (v0.6.0).
-- Afferent/efferent coupling, instability and hotspot scores per module, plus one
-- repository risk score. Each analysis run replaces a repository's rows.
-- Keep in sync with the same block at the end of database/schema.sql.

CREATE TABLE IF NOT EXISTS hotspots (
    id                INTEGER PRIMARY KEY,
    repository_id     INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    module_name       TEXT    NOT NULL,
    hotspot_score     REAL    NOT NULL CHECK (hotspot_score BETWEEN 0 AND 100),
    risk_level        TEXT    NOT NULL CHECK (risk_level IN ('LOW', 'MEDIUM', 'HIGH', 'CRITICAL')),
    afferent_coupling INTEGER NOT NULL CHECK (afferent_coupling >= 0),
    efferent_coupling INTEGER NOT NULL CHECK (efferent_coupling >= 0),
    instability       REAL    NOT NULL CHECK (instability BETWEEN 0 AND 1),
    created_at        TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS coupling_metrics (
    id                     INTEGER PRIMARY KEY,
    repository_id          INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    module_name            TEXT    NOT NULL,
    incoming_relationships INTEGER NOT NULL CHECK (incoming_relationships >= 0),
    outgoing_relationships INTEGER NOT NULL CHECK (outgoing_relationships >= 0),
    importance_score       REAL    NOT NULL CHECK (importance_score >= 0),
    created_at             TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS repository_risk (
    id                 INTEGER PRIMARY KEY,
    repository_id      INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    overall_risk_score REAL    NOT NULL CHECK (overall_risk_score BETWEEN 0 AND 100),
    top_hotspot        TEXT    NOT NULL DEFAULT '',
    created_at         TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_hotspots_repository ON hotspots (repository_id, hotspot_score);
CREATE INDEX IF NOT EXISTS idx_coupling_metrics_repository ON coupling_metrics (repository_id);
CREATE INDEX IF NOT EXISTS idx_repository_risk_repository ON repository_risk (repository_id);
