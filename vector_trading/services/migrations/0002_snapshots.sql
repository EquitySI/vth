-- Version 2 (Spec 12 section 5.3). It only adds: no table, column or row of version 1 is
-- dropped, renamed, rewritten or moved, and every added runs column is NULL for older runs.
-- The store creates schema_migrations itself before it applies 0001.

ALTER TABLE runs ADD COLUMN config_hash TEXT;
ALTER TABLE runs ADD COLUMN config_json TEXT;
ALTER TABLE runs ADD COLUMN engine_version TEXT;
CREATE INDEX idx_runs_config_hash ON runs(config_hash);

CREATE TABLE run_steps (
    run_id            TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    idx               INTEGER NOT NULL,
    params_hash       TEXT NOT NULL,
    params_json       TEXT NOT NULL,
    error             TEXT,
    eligible          INTEGER NOT NULL DEFAULT 1,
    rank              INTEGER,
    seconds           REAL NOT NULL,
    sharpe_ratio REAL, sortino_ratio REAL, calmar_ratio REAL, cagr REAL, total_return REAL,
    annual_volatility REAL, max_drawdown REAL, win_rate REAL, profit_factor REAL,
    trades INTEGER, turnover REAL, fee_rate REAL,
    metrics_json      TEXT NOT NULL,
    test_sharpe_ratio REAL, test_cagr REAL, test_total_return REAL, test_max_drawdown REAL,
    test_trades INTEGER,
    test_metrics_json TEXT,
    PRIMARY KEY (run_id, idx),
    UNIQUE (run_id, params_hash)
);

CREATE TABLE run_artifacts (
    run_id        TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    params_hash   TEXT NOT NULL,
    variant       TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    format        TEXT NOT NULL,
    blob          BLOB NOT NULL,
    PRIMARY KEY (run_id, params_hash, variant, artifact_type)
);

CREATE INDEX idx_steps_run_rank ON run_steps(run_id, rank);
