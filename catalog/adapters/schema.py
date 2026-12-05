"""SQLite schema of the workflow index (write once at build time, read-only after)."""

SCHEMA_VERSION = "3"

SCHEMA_SQL = """
CREATE TABLE workflows (
    id            INTEGER PRIMARY KEY,
    filename      TEXT    NOT NULL UNIQUE,          -- public identifier used in URLs
    relative_path TEXT    NOT NULL UNIQUE,          -- below workflows/, O(1) file lookup
    folder        TEXT    NOT NULL,
    name          TEXT    NOT NULL,
    workflow_id   TEXT    NOT NULL DEFAULT '',
    active        INTEGER NOT NULL DEFAULT 0 CHECK (active IN (0, 1)),
    description   TEXT    NOT NULL DEFAULT '',
    trigger_type  TEXT    NOT NULL,
    complexity    TEXT    NOT NULL CHECK (complexity IN ('low', 'medium', 'high')),
    node_count    INTEGER NOT NULL DEFAULT 0 CHECK (node_count >= 0),
    integrations  TEXT    NOT NULL DEFAULT '[]',    -- JSON array, display + full-text
    tags          TEXT    NOT NULL DEFAULT '[]',    -- JSON array, display + full-text
    created_at    TEXT,
    updated_at    TEXT,
    file_hash     TEXT    NOT NULL,                 -- sha256 of the file, used as ETag
    file_size     INTEGER NOT NULL
);

CREATE INDEX idx_workflows_trigger    ON workflows (trigger_type);
CREATE INDEX idx_workflows_complexity ON workflows (complexity);
CREATE INDEX idx_workflows_active     ON workflows (active);

-- One row per (workflow, integration): exact, indexed category filtering
CREATE TABLE workflow_integrations (
    workflow_id INTEGER NOT NULL REFERENCES workflows (id) ON DELETE CASCADE,
    integration TEXT    NOT NULL,
    PRIMARY KEY (workflow_id, integration)
) WITHOUT ROWID;

CREATE INDEX idx_integrations_name ON workflow_integrations (integration, workflow_id);

-- Full-text index over the searchable columns (external content table)
CREATE VIRTUAL TABLE workflows_fts USING fts5 (
    filename, name, description, integrations, tags,
    content = 'workflows', content_rowid = 'id',
    tokenize = 'unicode61 remove_diacritics 2'
);

-- Build information: schema_version, built_at, workflow_count, content_hash
CREATE TABLE index_metadata (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
) WITHOUT ROWID;
"""
