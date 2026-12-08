-- Version 5: the tables of Spec 40 section 9.2. It only adds tables, indexes and triggers.
CREATE TABLE alpha_sources (
    source_hash TEXT PRIMARY KEY,          -- 16 hex, as runs.source_hash
    sha256      TEXT NOT NULL,             -- the whole digest; another source with the same 16 hex is refused
    name        TEXT NOT NULL,             -- the first alpha the source registers
    source      TEXT NOT NULL,
    first_saved TEXT NOT NULL,             -- ISO-8601 UTC
    origin      TEXT NOT NULL              -- 'save' | 'new' | 'run' | 'mtime'
);
CREATE INDEX alpha_sources_name ON alpha_sources(name, first_saved);

CREATE TABLE strategies (
    name    TEXT PRIMARY KEY,
    created TEXT NOT NULL
);

CREATE TABLE strategy_versions (
    strategy   TEXT NOT NULL REFERENCES strategies(name),
    version    INTEGER NOT NULL,           -- 1, 2, ... per strategy
    created    TEXT NOT NULL,
    created_by TEXT NOT NULL,              -- the client and the operating-system user: 'web:trader'
    note       TEXT NOT NULL DEFAULT '',
    fit_run    TEXT NOT NULL,
    refit_of   INTEGER,
    pins_json  TEXT NOT NULL,              -- the pins of 8.1, with the profile's content
    PRIMARY KEY (strategy, version)
);
CREATE TRIGGER strategy_versions_no_update BEFORE UPDATE ON strategy_versions
BEGIN SELECT RAISE(ABORT, 'a strategy version never changes'); END;
CREATE TRIGGER strategy_versions_no_delete BEFORE DELETE ON strategy_versions
BEGIN SELECT RAISE(ABORT, 'a strategy version is never deleted'); END;

CREATE TABLE strategy_looks (             -- each look at a holdout (5.3)
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,
    fit_run   TEXT NOT NULL,
    look_run  TEXT NOT NULL,
    dataset   TEXT NOT NULL,
    first_day TEXT NOT NULL,
    last_day  TEXT NOT NULL,
    by        TEXT NOT NULL,
    at        TEXT NOT NULL
);

CREATE TABLE account_assignments (        -- inserts only: the history of each account (10.2)
    seq            INTEGER PRIMARY KEY AUTOINCREMENT,
    account        TEXT NOT NULL,          -- '<connector>:<account>'
    action         TEXT NOT NULL,          -- 'assign' | 'rollback' | 'unassign'
    strategy       TEXT,                   -- NULL for 'unassign'
    version        INTEGER,
    effective_from TEXT NOT NULL,          -- the first decision bar it governs (bar end, UTC)
    preview_id     TEXT NOT NULL,
    gates_json     TEXT NOT NULL,          -- every gate with its evidence at the confirm
    by             TEXT NOT NULL,
    at             TEXT NOT NULL,
    FOREIGN KEY (strategy, version) REFERENCES strategy_versions(strategy, version)
);
CREATE INDEX account_assignments_account ON account_assignments(account, seq);

CREATE TABLE strategy_decisions (         -- each decision of a version on an account
    account      TEXT NOT NULL,
    bar          TEXT NOT NULL,            -- the decision bar's end, UTC
    dry_run      INTEGER NOT NULL,
    strategy     TEXT NOT NULL,
    version      INTEGER NOT NULL,
    targets_json TEXT NOT NULL,            -- the net target weight of each instrument
    members_json TEXT NOT NULL,            -- each member's weighted target of each instrument
    matched      INTEGER,                  -- 1 or 0 against the version's backtest of this bar; NULL until checked
    orders       INTEGER NOT NULL,
    errors       INTEGER NOT NULL,
    at           TEXT NOT NULL,
    PRIMARY KEY (account, bar, dry_run)
);
