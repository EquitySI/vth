-- Version 4: the in-app alerts (Spec 30 section 14.6). It only adds a table.
CREATE TABLE alerts (
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,  -- the id is 'al_' || seq, never reused
    kind      TEXT NOT NULL,
    severity  TEXT NOT NULL,
    object    TEXT NOT NULL,                      -- the object of 14.5: 'binance:main', 'p_406287ca', 'mom_demo'
    ref       TEXT NOT NULL,
    link      TEXT NOT NULL,
    subject   TEXT NOT NULL,
    message   TEXT NOT NULL,
    details   TEXT NOT NULL,                      -- a JSON object
    count     INTEGER NOT NULL DEFAULT 1,
    time      TEXT NOT NULL,                      -- UTC 'YYYY-MM-DDTHH:MM:SSZ'
    read_at   TEXT                                -- NULL while unread
);
CREATE INDEX idx_alerts_unread ON alerts(read_at, seq);
CREATE INDEX idx_alerts_object ON alerts(kind, object, read_at);
