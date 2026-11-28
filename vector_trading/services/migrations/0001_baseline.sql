-- Version 1, the baseline: the tables the store made before versioned migrations
-- (Spec 12 section 5.3). IF NOT EXISTS lets the store adopt a version 1 file that has
-- no run_series table yet (Spec 12 section 5.5).

CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    alpha TEXT,
    source_hash TEXT,
    dataset TEXT,
    dataset_fingerprint TEXT,
    profile TEXT,
    state TEXT NOT NULL,
    created TEXT NOT NULL,
    duration_ms INTEGER,
    request_json TEXT NOT NULL,
    metrics_json TEXT,
    diagnostics_json TEXT,
    events_json TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS runs_alpha ON runs(alpha);
CREATE INDEX IF NOT EXISTS runs_created ON runs(created DESC);
CREATE TABLE IF NOT EXISTS run_series (
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    payload BLOB NOT NULL,
    PRIMARY KEY (run_id, name)
);
