-- Version 6: what agents did or ask, beside the alerts (Spec 30 section 14.14). It only adds a table.
CREATE TABLE agent_events (
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,  -- the id is 'ev_' || seq, never reused
    kind      TEXT NOT NULL,                      -- 'confirm', 'failed', 'finished' or 'share'
    object    TEXT NOT NULL,                      -- a chat's id, '<agent>/<schedule>' or '<agent>'
    agent_id  TEXT,                               -- NULL for a chat without an agent
    session   TEXT,                               -- the chat, when there is one
    title     TEXT NOT NULL,                      -- a fixed sentence
    details   TEXT NOT NULL,                      -- a JSON object
    count     INTEGER NOT NULL DEFAULT 1,
    time      TEXT NOT NULL,                      -- UTC 'YYYY-MM-DDTHH:MM:SSZ'
    read_at   TEXT                                -- NULL while unread
);
CREATE INDEX idx_agent_events_unread ON agent_events(read_at, seq);
CREATE INDEX idx_agent_events_object ON agent_events(kind, object, read_at);
