"""Storage of the act store (Spec 38 section 7.4): the file path and mode, the connection, the
schema and every statement. Values are always bound; only fixed clauses are joined."""

from __future__ import annotations

import contextlib
import os
import sqlite3
from pathlib import Path
from typing import Any

from vector_trading.services.export_keys import export_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS grants (
    id TEXT PRIMARY KEY,
    key_id TEXT NOT NULL,
    account TEXT NOT NULL,
    mode TEXT NOT NULL,
    allow_cancel INTEGER NOT NULL,
    max_order_value TEXT NOT NULL,
    max_orders_per_day INTEGER NOT NULL,
    max_notional_per_day TEXT NOT NULL,
    max_pending INTEGER NOT NULL,
    symbols TEXT NOT NULL,
    quote TEXT NOT NULL,
    tifs TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS proposals (
    id TEXT PRIMARY KEY,
    key_id TEXT NOT NULL,
    grant_id TEXT NOT NULL REFERENCES grants(id),
    account TEXT NOT NULL,
    action TEXT NOT NULL,
    request_id TEXT NOT NULL,
    body TEXT NOT NULL,
    digest TEXT NOT NULL,
    order_value TEXT,
    state TEXT NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decided_at TEXT,
    decided_by TEXT,
    outcome TEXT,
    UNIQUE (key_id, request_id)
);
CREATE TABLE IF NOT EXISTS calls (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    key_id TEXT,
    tool TEXT NOT NULL,
    proposal_id TEXT,
    result TEXT NOT NULL,
    peer TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS proposals_grant ON proposals (grant_id, state);
CREATE INDEX IF NOT EXISTS calls_key_at ON calls (key_id, at);
"""


#: The first read of a transaction takes its shared lock: every later read is of the same moment.
TAKE_SNAPSHOT = "SELECT COUNT(*) FROM sqlite_master"


GRANT_COLUMNS = """
    id,
    key_id,
    account,
    mode,
    allow_cancel,
    max_order_value,
    max_orders_per_day,
    max_notional_per_day,
    max_pending,
    symbols,
    quote,
    tifs,
    created_at,
    expires_at,
    revoked_at
"""


INSERT_GRANT = f"""
INSERT INTO grants ({GRANT_COLUMNS})
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
"""  # noqa: S608 - fixed column names


SELECT_GRANT = f"""
SELECT
{GRANT_COLUMNS}
FROM grants
WHERE id = ?
"""  # noqa: S608 - fixed column names


SELECT_GRANTS = f"""
SELECT
{GRANT_COLUMNS}
FROM grants
ORDER BY created_at DESC, rowid DESC
"""  # noqa: S608 - fixed column names


SELECT_PAIR_OPEN = f"""
SELECT
{GRANT_COLUMNS}
FROM grants
WHERE key_id = ?
    AND account = ?
    AND revoked_at IS NULL
"""  # noqa: S608 - fixed column names


REVOKE_GRANT = """
UPDATE grants
SET
    revoked_at = ?
WHERE id = ?
    AND revoked_at IS NULL
"""


#: A proposal's state and outcome as reported: the SQL functions ``act_rules.use_stale_rule``
#: gives the connection apply the stale rule at the transaction's clock.
REPORTED_STATE = "act_state(p.state, p.decided_at, g.mode)"
REPORTED_OUTCOME = "act_outcome(p.state, p.decided_at, g.mode, p.outcome)"


PROPOSAL_COLUMNS = f"""
    p.id,
    p.key_id,
    p.grant_id,
    p.account,
    p.action,
    p.request_id,
    p.body,
    p.digest,
    p.order_value,
    {REPORTED_STATE} AS state,
    p.created_at,
    p.expires_at,
    p.decided_at,
    p.decided_by,
    {REPORTED_OUTCOME} AS outcome,
    g.mode,
    g.quote
"""


SELECT_PROPOSAL = f"""
SELECT
{PROPOSAL_COLUMNS}
FROM proposals AS p
JOIN grants AS g ON g.id = p.grant_id
WHERE p.id = ?
"""  # noqa: S608 - fixed column names


SELECT_BY_REQUEST = f"""
SELECT
{PROPOSAL_COLUMNS}
FROM proposals AS p
JOIN grants AS g ON g.id = p.grant_id
WHERE p.key_id = ?
    AND p.request_id = ?
"""  # noqa: S608 - fixed column names


SELECT_PROPOSALS_OF_GRANTS = f"""
SELECT
{PROPOSAL_COLUMNS}
FROM proposals AS p
JOIN grants AS g ON g.id = p.grant_id
WHERE p.grant_id IN (SELECT value FROM json_each(?))
ORDER BY p.created_at, p.rowid
"""  # noqa: S608 - fixed column names


SELECT_SENT_CANCELS = """
SELECT
    body
FROM proposals
WHERE action = 'cancel'
    AND state = 'SENT'
"""


INSERT_PROPOSAL = """
INSERT INTO proposals (
    id,
    key_id,
    grant_id,
    account,
    action,
    request_id,
    body,
    digest,
    order_value,
    state,
    created_at,
    expires_at
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)
"""


MOVE = """
UPDATE proposals
SET
    state = ?,
    decided_at = COALESCE(?, decided_at),
    decided_by = COALESCE(?, decided_by),
    outcome = COALESCE(?, outcome)
WHERE id = ?
    AND state = ?
"""


EXPIRE_PENDING = """
UPDATE proposals
SET
    state = 'EXPIRED'
WHERE state = 'PENDING'
    AND expires_at <= ?
"""


SELECT_STALE = f"""
SELECT
    p.id,
    {REPORTED_STATE} AS state,
    {REPORTED_OUTCOME} AS outcome
FROM proposals AS p
JOIN grants AS g ON g.id = p.grant_id
WHERE p.state = 'CONFIRMED'
    AND {REPORTED_STATE} <> p.state
"""  # noqa: S608 - fixed expressions


VOID_PENDING_OF_GRANT = """
UPDATE proposals
SET
    state = 'VOIDED',
    decided_at = ?,
    decided_by = ?
WHERE grant_id = ?
    AND state = 'PENDING'
RETURNING id
"""


COUNT_PENDING = """
SELECT
    COUNT(*)
FROM proposals
WHERE grant_id = ?
    AND state = 'PENDING'
    AND expires_at > ?
"""


TODAYS_ORDERS = f"""
SELECT
    p.order_value
FROM proposals AS p
JOIN grants AS g ON g.id = p.grant_id
WHERE p.grant_id = ?
    AND p.action = 'order'
    AND {REPORTED_STATE} IN ('CONFIRMED', 'SENT', 'UNKNOWN')
    AND p.decided_at >= ?
    AND p.decided_at < ?
"""  # noqa: S608 - fixed expressions


COUNT_RECENT_CALLS = """
SELECT
    COUNT(*)
FROM calls
WHERE key_id = ?
    AND at >= ?
"""


INSERT_CALL = """
INSERT INTO calls (
    at,
    key_id,
    tool,
    proposal_id,
    result,
    peer,
    detail
)
VALUES (?, ?, ?, ?, ?, ?, ?)
"""


SELECT_PROPOSAL_CALLS = (
    "SELECT seq, at, key_id, tool, proposal_id, result, peer, detail FROM calls "
    "WHERE proposal_id = ? ORDER BY seq"
)


def _where(filters: list[tuple[str, Any]]) -> tuple[str, list[Any]]:
    """A ``WHERE`` clause of fixed column tests for the filters that are set; values are bound."""
    used = [(clause, value) for clause, value in filters if value is not None]
    if not used:
        return "", []
    return "WHERE " + " AND ".join(clause for clause, _ in used), [value for _, value in used]


def proposals_query(key_id: str | None, state: str | None, limit: int) -> tuple[str, list[Any]]:
    """Proposals of a key and a reported state (each optional), newest first."""
    where, params = _where([("p.key_id = ?", key_id), (f"{REPORTED_STATE} = ?", state)])
    sql = (
        f"SELECT {PROPOSAL_COLUMNS} FROM proposals AS p "  # noqa: S608 - fixed clauses, bound values
        f"JOIN grants AS g ON g.id = p.grant_id {where} "
        "ORDER BY p.created_at DESC, p.rowid DESC LIMIT ?"
    )
    return sql, [*params, int(limit)]


def calls_query(key_id: str | None, since_at: str | None, limit: int) -> tuple[str, list[Any]]:
    """Call rows of a key since a time (each optional), newest first."""
    where, params = _where([("key_id = ?", key_id), ("at >= ?", since_at)])
    sql = (
        "SELECT seq, at, key_id, tool, proposal_id, result, peer, detail FROM calls "  # noqa: S608 - fixed clauses, bound values
        f"{where} ORDER BY seq DESC LIMIT ?"
    )
    return sql, [*params, int(limit)]


def create_file(path: Path) -> None:
    """Create the directory (0700) and the file (0600) before SQLite opens it."""
    if not path.parent.is_dir():
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
    os.close(os.open(path, flags, 0o600))
    if os.name == "posix":
        path.chmod(0o600)


def connect(path: Path) -> contextlib.closing[sqlite3.Connection]:
    """A connection to an existing store file, in autocommit mode with rows by name."""
    uri = path.as_uri() + "?mode=rw"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON;")
    return contextlib.closing(conn)


def act_db_path(home: Path) -> Path:
    """``<home>/export/act.sqlite3``; the directory is created with mode 0700."""
    return export_dir(home) / "act.sqlite3"
