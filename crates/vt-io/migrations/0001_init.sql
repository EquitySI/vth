-- 0001_init.sql: schema of the snapshot store (alpha.sqlite3).
-- Source of truth: specs/12_OPTIMIZATION_AND_SNAPSHOTS.md section 5.3.
-- Applied by the store on open (numbered files, in order). The runner records each applied
-- version in schema_migrations. Connections use WAL mode and PRAGMA foreign_keys = ON.
-- Rows are immutable; the only destructive operation is delete_run (ON DELETE CASCADE).

CREATE TABLE schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
);

CREATE TABLE runs (
    id                TEXT PRIMARY KEY,
    kind              TEXT NOT NULL CHECK (kind IN ('backtest','optimize','compare')),
    created_at        TEXT NOT NULL,          -- ISO-8601 UTC
    alpha_name        TEXT NOT NULL,
    alpha_source_sha  TEXT NOT NULL,
    profile_id        TEXT NOT NULL,
    data_path         TEXT NOT NULL,
    data_fingerprint  TEXT NOT NULL,
    data_start        TEXT NOT NULL,
    data_end          TEXT NOT NULL,
    symbols           INTEGER NOT NULL,
    bar_interval      TEXT NOT NULL,
    engine_version    TEXT NOT NULL,
    config_hash       TEXT NOT NULL,
    config_json       TEXT NOT NULL,          -- everything that went into config_hash
    objective         TEXT,                   -- NULL for kind = 'backtest'
    combinations      INTEGER NOT NULL DEFAULT 1,
    split_at          TEXT,                   -- first test bar; NULL when not split
    best_params_hash  TEXT,
    overfit_json      TEXT,                   -- spec 12 section 3.1; NULL when not an optimization
    checked           INTEGER NOT NULL,       -- 1 if the prefix pre-check ran and passed
    unsafe_imports    INTEGER NOT NULL DEFAULT 0,
    seconds           REAL NOT NULL,
    note              TEXT
);

CREATE TABLE run_steps (
    run_id            TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    idx               INTEGER NOT NULL,
    params_hash       TEXT NOT NULL,          -- first 16 hex of sha256(canonical params JSON)
    params_json       TEXT NOT NULL,
    error             TEXT,
    eligible          INTEGER NOT NULL DEFAULT 1,
    rank              INTEGER,                -- 1 = best; NULL when error
    seconds           REAL NOT NULL,
    -- ranking period (training period, or the full period when not split)
    sharpe_ratio REAL, sortino_ratio REAL, calmar_ratio REAL, cagr REAL, total_return REAL,
    annual_volatility REAL, max_drawdown REAL, win_rate REAL, profit_factor REAL,
    trades INTEGER, turnover REAL, fee_rate REAL,
    metrics_json      TEXT NOT NULL,          -- full metric dict of the ranking period
    -- test period (NULL when not split)
    test_sharpe_ratio REAL, test_cagr REAL, test_total_return REAL, test_max_drawdown REAL,
    test_trades INTEGER,
    test_metrics_json TEXT,
    PRIMARY KEY (run_id, idx),
    UNIQUE (run_id, params_hash)
);

CREATE TABLE run_artifacts (
    run_id        TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    params_hash   TEXT NOT NULL,
    variant       TEXT NOT NULL,              -- 'main' | 'train' | 'test' | 'raw' | 'managed' | 'benchmark'
    artifact_type TEXT NOT NULL,              -- 'equity' | 'trades' | 'positions' | 'result'
    format        TEXT NOT NULL,              -- 'parquet+zstd' | 'json'
    blob          BLOB NOT NULL,
    PRIMARY KEY (run_id, params_hash, variant, artifact_type)
);

CREATE INDEX idx_runs_alpha_created ON runs(alpha_name, created_at);
CREATE INDEX idx_runs_config_hash   ON runs(config_hash);
CREATE INDEX idx_steps_run_rank     ON run_steps(run_id, rank);
