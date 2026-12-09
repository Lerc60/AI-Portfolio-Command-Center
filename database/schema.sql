-- AI Portfolio Command Center - SQLite schema
-- Idempotent: safe to run on every startup.

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS projects (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slug        TEXT    NOT NULL UNIQUE,
    name        TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    status      TEXT    NOT NULL DEFAULT 'planned'
                CHECK (status IN ('planned', 'active', 'archived')),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    pipeline    TEXT    NOT NULL,
    topic       TEXT,
    model       TEXT,
    status      TEXT    NOT NULL DEFAULT 'running'
                CHECK (status IN ('running', 'completed', 'failed')),
    output_json TEXT,
    started_at  TEXT    NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS reports (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT    NOT NULL,
    body       TEXT    NOT NULL,
    format     TEXT    NOT NULL DEFAULT 'markdown',
    run_id     INTEGER REFERENCES agent_runs(id) ON DELETE SET NULL,
    file_path  TEXT,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS documents (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT    NOT NULL,
    content    TEXT    NOT NULL,
    source     TEXT    NOT NULL DEFAULT 'upload',
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS mcp_servers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT    NOT NULL UNIQUE,
    transport    TEXT    NOT NULL DEFAULT 'stdio'
                 CHECK (transport IN ('stdio', 'http', 'sse')),
    endpoint     TEXT    NOT NULL,
    description  TEXT    NOT NULL DEFAULT '',
    enabled      INTEGER NOT NULL DEFAULT 1,
    last_status  TEXT,
    last_checked TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS media_items (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    title         TEXT    NOT NULL,
    year          INTEGER,
    media_type    TEXT    NOT NULL DEFAULT 'movie',
    metadata_json TEXT    NOT NULL DEFAULT '{}',
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS generated_images (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    prompt          TEXT    NOT NULL,
    negative_prompt TEXT    NOT NULL DEFAULT '',
    checkpoint      TEXT,
    seed            INTEGER,
    width           INTEGER,
    height          INTEGER,
    file_path       TEXT    NOT NULL,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS settings_kv (
    key        TEXT PRIMARY KEY,
    value      TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    actor      TEXT NOT NULL DEFAULT 'system',
    action     TEXT NOT NULL,
    detail     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version    TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_agent_runs_started ON agent_runs (started_at);
CREATE INDEX IF NOT EXISTS idx_reports_run        ON reports (run_id);
CREATE INDEX IF NOT EXISTS idx_audit_created      ON audit_log (created_at);

INSERT OR IGNORE INTO projects (slug, name, description, status) VALUES
    ('research_factory',     'Research Factory',      'Multi-agent research and report pipeline',       'active'),
    ('mcp_auditor',          'MCP Auditor',           'Registry and health checks for MCP servers',     'active'),
    ('rag_knowledge_hub',    'RAG Knowledge Hub',     'Local document store with retrieval and Q&A',    'active'),
    ('plex_metadata_engine', 'Plex Metadata Engine',  'Media library metadata enrichment',              'active'),
    ('image_studio',         'Image Studio',          'Local image generation with ComfyUI',            'active'),
    ('autonomous_testing',   'Autonomous Testing',    'Agent-driven QA and regression testing',         'planned'),
    ('copilot_studio',       'Copilot Studio',        'Copilot Studio agents and topic documentation',  'planned'),
    ('power_automate',       'Power Automate',        'Power Automate flow designs and documentation',  'planned');

-- Repository Scanner v0.1 (MCP Auditor): repository index, file metadata, scan history.
CREATE TABLE IF NOT EXISTS repositories (
    id          INTEGER PRIMARY KEY,
    path        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS repository_files (
    id            INTEGER PRIMARY KEY,
    repository_id INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    file_path     TEXT NOT NULL,
    file_name     TEXT NOT NULL,
    extension     TEXT NOT NULL,
    language      TEXT NOT NULL,
    size_bytes    INTEGER NOT NULL CHECK (size_bytes >= 0),
    last_modified TEXT NOT NULL,
    UNIQUE (repository_id, file_path)
);

CREATE TABLE IF NOT EXISTS scan_history (
    id              INTEGER PRIMARY KEY,
    repository_id   INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    scan_timestamp   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    total_files      INTEGER NOT NULL CHECK (total_files >= 0),
    total_languages  INTEGER NOT NULL CHECK (total_languages >= 0)
);

CREATE INDEX IF NOT EXISTS idx_scan_history_repository ON scan_history (repository_id);

-- MCP Auditor dependencies (migration 0002_dependencies; keep both in sync).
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

-- MCP Auditor architecture inventory (migration 0003_architecture_inventory; keep both in sync).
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

-- MCP Auditor architecture intelligence (migration 0004_architecture_intelligence; keep both in sync).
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

-- MCP Auditor hotspot analysis (migration 0005_hotspot_analysis; keep both in sync).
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
