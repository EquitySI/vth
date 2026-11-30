"""Act grants, proposals and the acting-call log of the live export (Spec 38 section 7.4).

``ActStore`` keeps three tables in ``<home>/export/act.sqlite3`` (mode 0600): ``grants`` (a
key's permission to propose on one account), ``proposals`` (each a buy limit order or a cancel,
waiting for a person) and ``calls`` (every acting call, refusals included).

Rules this module holds:

* acting is off until a terminal command calls :meth:`ActStore.grant`; a LIVE account is refused
  while ``LIVE_ACT_ALLOWED`` is ``False``;
* an order is always a buy limit: ``side``, ``type`` and ``reduce_only`` are set here, never taken
  from the caller, and there is no ``reference_price``, so every limit checks
  ``qty x limit_price``, the most the order can pay;
* money is ``Decimal`` in ``valuation.EXACT``; a value that would round is refused;
* every write runs in ``BEGIN IMMEDIATE`` (one writer across processes), so the limits and the
  single use of :meth:`ActStore.begin` hold between processes; no venue or connector call is
  made here, so none runs inside a transaction;
* no :class:`Proposal`, :class:`CallRow` or refusal carries the key, the body, the digest, the
  nonce or the code; only :meth:`ActStore.body` and :meth:`ActStore.code` return them, for the
  terminal confirm.

The clock is injected; no web types and no printing.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final, Protocol

from vector_trading.connectors import valuation
from vector_trading.connectors.models import TimeInForce
from vector_trading.errors import VectorTradingError
from vector_trading.services.export_keys import export_dir

__all__ = [
    "ACTING_TOOLS",
    "CALLS_PER_MINUTE",
    "GRANT_DEFAULT_HOURS",
    "GRANT_MAX_HOURS",
    "LIVE_ACT_ALLOWED",
    "MAX_PENDING_DEFAULT",
    "MAX_PENDING_LIMIT",
    "MAX_SYMBOLS",
    "PROPOSAL_TTL",
    "STALE_CONFIRMED",
    "STATES",
    "ActRefused",
    "ActStore",
    "CallRow",
    "Grant",
    "GrantSymbol",
    "KeyCheck",
    "Proposal",
    "RevokeResult",
    "Usage",
    "act_db_path",
    "decimal_text",
]

PROPOSAL_TTL: Final = timedelta(minutes=5)
GRANT_DEFAULT_HOURS: Final = 24
GRANT_MAX_HOURS: Final = 720
CALLS_PER_MINUTE: Final = 20
MAX_PENDING_DEFAULT: Final = 3
MAX_PENDING_LIMIT: Final = 20
MAX_SYMBOLS: Final = 10
STALE_CONFIRMED: Final = timedelta(seconds=120)
#: OD-B: no acting on LIVE accounts. A later card with a money-path review flips it.
LIVE_ACT_ALLOWED: Final = False

STATES: Final = (
    "PENDING",
    "WITHDRAWN",
    "DENIED",
    "EXPIRED",
    "VOIDED",
    "CONFIRMED",
    "CHECKED",
    "SENT",
    "FAILED",
    "UNKNOWN",
)
#: The MCP tools whose calls count against ``CALLS_PER_MINUTE``.
ACTING_TOOLS: Final = frozenset(
    {"propose_order", "propose_cancel", "withdraw_proposal", "list_proposals"}
)
MODES: Final = ("dry-run", "send")
FINISH_STATES: Final = frozenset({"CHECKED", "SENT", "FAILED", "UNKNOWN"})
#: The outcome a stale ``CONFIRMED`` gets; ``finish`` leaves ``UNKNOWN`` only when it carries it.
STALE_CODE: Final = "STALE_CONFIRMED"
OUTCOME_KEYS: Final = frozenset(
    {"code", "message", "would_submit", "problems", "status", "duplicate", "venue_order_id"}
)
CALL_DETAIL_KEYS: Final = frozenset(
    {"action", "account", "grant_id", "limit", "field", "state", "max", "used", "asked", "mode"}
)
ORDER_FIELDS: Final = frozenset({"symbol", "qty", "limit_price", "tif"})
CANCEL_FIELDS: Final = frozenset({"target"})
#: The order kinds a revoke lists as possibly resting at the venue.
RESTING_TIFS: Final = frozenset({"GTC", "DAY"})

SYMBOL_RE: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,39}$")
DECIMAL_RE: Final = re.compile(r"^(0|[1-9][0-9]{0,17})(\.[0-9]{1,18})?$")
REQUEST_ID_RE: Final = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
PROPOSAL_ID_RE: Final = re.compile(r"^p[0-9a-f]{12}$")
ACCOUNT_RE: Final = re.compile(r"^[a-z0-9][a-z0-9_-]*:[A-Za-z0-9][A-Za-z0-9._-]*$")
CURRENCY_RE: Final = re.compile(r"^[A-Za-z0-9]{1,20}$")
PEER_RE: Final = re.compile(r"^[A-Za-z0-9.:_\[\]-]{1,64}$")

_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_ONE_QUOTE = "list symbols of one quote currency; the value limits are in it"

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

_GRANT_COLUMNS = """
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

_INSERT_GRANT = f"""
INSERT INTO grants ({_GRANT_COLUMNS})
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
"""  # noqa: S608 - fixed column names

_SELECT_GRANT = f"""
SELECT
{_GRANT_COLUMNS}
FROM grants
WHERE id = ?
"""  # noqa: S608 - fixed column names

_SELECT_GRANTS = f"""
SELECT
{_GRANT_COLUMNS}
FROM grants
ORDER BY created_at DESC, rowid DESC
"""  # noqa: S608 - fixed column names

_SELECT_PAIR_OPEN = f"""
SELECT
{_GRANT_COLUMNS}
FROM grants
WHERE key_id = ?
    AND account = ?
    AND revoked_at IS NULL
"""  # noqa: S608 - fixed column names

_REVOKE_GRANT = """
UPDATE grants
SET
    revoked_at = ?
WHERE id = ?
    AND revoked_at IS NULL
"""

_PROPOSAL_COLUMNS = """
    p.id,
    p.key_id,
    p.grant_id,
    p.account,
    p.action,
    p.request_id,
    p.body,
    p.digest,
    p.order_value,
    p.state,
    p.created_at,
    p.expires_at,
    p.decided_at,
    p.decided_by,
    p.outcome,
    g.mode,
    g.quote
"""

_SELECT_PROPOSAL = f"""
SELECT
{_PROPOSAL_COLUMNS}
FROM proposals AS p
JOIN grants AS g ON g.id = p.grant_id
WHERE p.id = ?
"""  # noqa: S608 - fixed column names

_SELECT_BY_REQUEST = f"""
SELECT
{_PROPOSAL_COLUMNS}
FROM proposals AS p
JOIN grants AS g ON g.id = p.grant_id
WHERE p.key_id = ?
    AND p.request_id = ?
"""  # noqa: S608 - fixed column names

_SELECT_PROPOSALS_OF_GRANTS = f"""
SELECT
{_PROPOSAL_COLUMNS}
FROM proposals AS p
JOIN grants AS g ON g.id = p.grant_id
WHERE p.grant_id IN (SELECT value FROM json_each(?))
ORDER BY p.created_at, p.rowid
"""  # noqa: S608 - fixed column names

_INSERT_PROPOSAL = """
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

_MOVE = """
UPDATE proposals
SET
    state = ?,
    decided_at = COALESCE(?, decided_at),
    decided_by = COALESCE(?, decided_by),
    outcome = COALESCE(?, outcome)
WHERE id = ?
    AND state = ?
"""

_EXPIRE_PENDING = """
UPDATE proposals
SET
    state = 'EXPIRED'
WHERE state = 'PENDING'
    AND expires_at <= ?
"""

_RECOVER_STALE = """
UPDATE proposals
SET
    state = CASE
        WHEN (SELECT g.mode FROM grants AS g WHERE g.id = proposals.grant_id) = 'dry-run'
            THEN 'FAILED'
        ELSE 'UNKNOWN'
    END,
    outcome = ?
WHERE state = 'CONFIRMED'
    AND decided_at < ?
"""

_VOID_PENDING_OF_GRANT = """
UPDATE proposals
SET
    state = 'VOIDED',
    decided_at = ?,
    decided_by = ?
WHERE grant_id = ?
    AND state = 'PENDING'
RETURNING id
"""

_COUNT_PENDING = """
SELECT
    COUNT(*)
FROM proposals
WHERE grant_id = ?
    AND state = 'PENDING'
    AND expires_at > ?
"""

_TODAYS_ORDERS = """
SELECT
    order_value
FROM proposals
WHERE grant_id = ?
    AND action = 'order'
    AND state IN ('CONFIRMED', 'SENT', 'UNKNOWN')
    AND decided_at >= ?
    AND decided_at < ?
"""

_COUNT_RECENT_CALLS = """
SELECT
    COUNT(*)
FROM calls
WHERE key_id = ?
    AND at > ?
    AND tool IN (SELECT value FROM json_each(?))
"""

_INSERT_CALL = """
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


class KeyCheck(Protocol):
    """The part of ``KeyStore`` the store needs: whether a key is active at ``now``."""

    def is_active(self, key_id: str, now: datetime) -> bool: ...


class ActRefused(VectorTradingError):  # type: ignore[misc]  # _core.errors is a stub ModuleType
    """A refused act operation: ``code`` is one of Spec 38 section 7.4.10; ``details`` has
    fixed keys and never holds the key, the body, the digest, the nonce or the code."""

    def __init__(self, code: str, message: str, details: Mapping[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details: dict[str, Any] = dict(details or {})
        self.exit_code = 2 if code == "ACT_NEEDS_TERMINAL" else 5


@dataclass(frozen=True)
class GrantSymbol:
    """One symbol a grant lists: its base and quote from the instrument list, and the most one
    order may buy."""

    base: str
    quote: str
    max_qty: Decimal


@dataclass(frozen=True)
class Grant:
    """One grant as stored, with its ``state`` at the read: ``active``, ``expired``,
    ``revoked`` or ``key inactive``."""

    id: str
    key_id: str
    account: str
    mode: str
    allow_cancel: bool
    max_order_value: Decimal
    max_orders_per_day: int
    max_notional_per_day: Decimal
    max_pending: int
    symbols: Mapping[str, GrantSymbol]
    quote: str
    tifs: tuple[str, ...]
    created_at: str
    expires_at: str
    revoked_at: str | None
    state: str

    def to_dict(self) -> dict[str, Any]:
        """The JSON view; every decimal is a string."""
        return {
            "id": self.id,
            "key_id": self.key_id,
            "account": self.account,
            "mode": self.mode,
            "allow_cancel": self.allow_cancel,
            "max_order_value": decimal_text(self.max_order_value),
            "max_orders_per_day": self.max_orders_per_day,
            "max_notional_per_day": decimal_text(self.max_notional_per_day),
            "max_pending": self.max_pending,
            "symbols": {
                name: {
                    "base": item.base,
                    "quote": item.quote,
                    "max_qty": decimal_text(item.max_qty),
                }
                for name, item in sorted(self.symbols.items())
            },
            "quote": self.quote,
            "tifs": list(self.tifs),
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "revoked_at": self.revoked_at,
            "state": self.state,
        }


@dataclass(frozen=True)
class Proposal:
    """One proposal without its body, digest, nonce or code; the order fields are the stored,
    normalized ones (``side`` is always ``BUY`` and ``type`` always ``LIMIT``)."""

    id: str
    key_id: str
    grant_id: str
    account: str
    action: str
    request_id: str
    mode: str
    quote: str
    symbol: str | None
    side: str | None
    type: str | None
    qty: str | None
    limit_price: str | None
    tif: str | None
    reduce_only: bool | None
    target: str | None
    client_order_id: str
    order_value: str | None
    state: str
    created_at: str
    expires_at: str
    decided_at: str | None
    decided_by: str | None
    outcome: Mapping[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        """The JSON view of the proposal."""
        return {
            "id": self.id,
            "key_id": self.key_id,
            "grant_id": self.grant_id,
            "account": self.account,
            "action": self.action,
            "request_id": self.request_id,
            "mode": self.mode,
            "quote": self.quote,
            "symbol": self.symbol,
            "side": self.side,
            "type": self.type,
            "qty": self.qty,
            "limit_price": self.limit_price,
            "tif": self.tif,
            "reduce_only": self.reduce_only,
            "target": self.target,
            "client_order_id": self.client_order_id,
            "order_value": self.order_value,
            "state": self.state,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "decided_at": self.decided_at,
            "decided_by": self.decided_by,
            "outcome": None if self.outcome is None else dict(self.outcome),
        }


@dataclass(frozen=True)
class Usage:
    """Today's (UTC) use of a grant: confirmed, sent and unknown orders, their notional in the
    grant's quote, and the unexpired pending proposals."""

    orders: int
    notional: Decimal
    pending: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "orders": self.orders,
            "notional": decimal_text(self.notional),
            "pending": self.pending,
        }


@dataclass(frozen=True)
class CallRow:
    """One row of the acting-call log; ``detail`` has fixed keys only."""

    seq: int
    at: str
    key_id: str | None
    tool: str
    proposal_id: str | None
    result: str
    peer: str
    detail: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "at": self.at,
            "key_id": self.key_id,
            "tool": self.tool,
            "proposal_id": self.proposal_id,
            "result": self.result,
            "peer": self.peer,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True)
class RevokeResult:
    """What a revoke did: the grants it revoked and the pending proposals it voided, and what it
    could not stop: ``CONFIRMED`` proposals (``in_flight``) and ``SENT`` GTC or DAY orders with
    no ``SENT`` cancel (``maybe_open``)."""

    revoked: tuple[str, ...]
    voided: tuple[str, ...]
    in_flight: tuple[Proposal, ...]
    maybe_open: tuple[Proposal, ...]


def act_db_path(home: Path) -> Path:
    """``<home>/export/act.sqlite3``; the directory is created with mode 0700."""
    return export_dir(home) / "act.sqlite3"


# ---------------------------------------------------------------------------------- helpers


def _utc(now: datetime) -> datetime:
    if now.tzinfo is None:
        raise ValueError("the clock must return a timezone-aware UTC datetime")
    return now.astimezone(UTC).replace(microsecond=0)


def _format_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(_TIME_FORMAT)


def _parse_time(text: str) -> datetime:
    return datetime.strptime(text, _TIME_FORMAT).replace(tzinfo=UTC)


def decimal_text(value: Decimal) -> str:
    """A decimal in plain notation without trailing zeros, never rounded."""
    return format(value.normalize(valuation.EXACT), "f")


def _canonical(body: Mapping[str, Any]) -> str:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _digest(body: str) -> str:
    return hashlib.sha256(body.encode("ascii")).hexdigest()


def _code_of(digest: str) -> str:
    return digest[:4].upper() + "-" + digest[4:8].upper()


def _invalid(message: str, **details: Any) -> ActRefused:
    return ActRefused("ACT_INVALID", message, details)


def _decimal_field(name: str, value: Any) -> Decimal:
    """A positive decimal written as the field rule allows; a float is never accepted."""
    if not isinstance(value, str) or not DECIMAL_RE.fullmatch(value):
        raise _invalid(
            f"{name} must be a decimal string such as '0.5', with at most 18 decimals",
            field=name,
        )
    number = Decimal(value)
    if number <= 0:
        raise _invalid(f"{name} must be greater than 0", field=name)
    return number


def _limit_decimal(name: str, value: Decimal | str) -> Decimal:
    """A grant limit or a ``max_qty``: a positive finite decimal, held exactly."""
    if isinstance(value, str):
        return _decimal_field(name, value)
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise _invalid(f"{name} must be a positive decimal", field=name)
    try:
        return Decimal(decimal_text(value))
    except (ArithmeticError, InvalidOperation):
        raise _invalid(f"{name} must be a positive decimal", field=name) from None


def _cap(caps: Mapping[str, Any], name: str) -> Decimal | None:
    raw = caps.get(name)
    if raw is None:
        return None
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        raise _invalid(f"the account's {name} is not a number", field=name) from None
    if not value.is_finite():
        raise _invalid(f"the account's {name} is not a number", field=name)
    return value


def _detail(details: Mapping[str, Any]) -> dict[str, Any]:
    """The fixed-key part of refusal details that a ``calls`` row keeps."""
    kept: dict[str, Any] = {}
    for key in sorted(CALL_DETAIL_KEYS):
        value = details.get(key)
        if isinstance(value, str | int | bool) and not isinstance(value, float):
            kept[key] = value
    return kept


def _peer(peer: str) -> str:
    return peer if PEER_RE.fullmatch(peer) else "invalid"


def _grant_of(row: sqlite3.Row, state: str) -> Grant:
    symbols = {
        name: GrantSymbol(
            base=str(item["base"]), quote=str(item["quote"]), max_qty=Decimal(item["max_qty"])
        )
        for name, item in json.loads(row["symbols"]).items()
    }
    return Grant(
        id=str(row["id"]),
        key_id=str(row["key_id"]),
        account=str(row["account"]),
        mode=str(row["mode"]),
        allow_cancel=bool(row["allow_cancel"]),
        max_order_value=Decimal(row["max_order_value"]),
        max_orders_per_day=int(row["max_orders_per_day"]),
        max_notional_per_day=Decimal(row["max_notional_per_day"]),
        max_pending=int(row["max_pending"]),
        symbols=symbols,
        quote=str(row["quote"]),
        tifs=tuple(json.loads(row["tifs"])),
        created_at=str(row["created_at"]),
        expires_at=str(row["expires_at"]),
        revoked_at=row["revoked_at"],
        state=state,
    )


def _proposal_of(row: sqlite3.Row) -> Proposal:
    body = json.loads(row["body"])
    order = body.get("action") == "order"
    outcome = row["outcome"]
    return Proposal(
        id=str(row["id"]),
        key_id=str(row["key_id"]),
        grant_id=str(row["grant_id"]),
        account=str(row["account"]),
        action=str(row["action"]),
        request_id=str(row["request_id"]),
        mode=str(row["mode"]),
        quote=str(row["quote"]),
        symbol=body.get("symbol") if order else None,
        side=body.get("side") if order else None,
        type=body.get("type") if order else None,
        qty=body.get("qty") if order else None,
        limit_price=body.get("limit_price") if order else None,
        tif=body.get("tif") if order else None,
        reduce_only=body.get("reduce_only") if order else None,
        target=None if order else body.get("target"),
        client_order_id=str(body["client_order_id"]),
        order_value=row["order_value"],
        state=str(row["state"]),
        created_at=str(row["created_at"]),
        expires_at=str(row["expires_at"]),
        decided_at=row["decided_at"],
        decided_by=row["decided_by"],
        outcome=None if outcome is None else json.loads(outcome),
    )


def _client_part(body: Mapping[str, Any]) -> dict[str, Any]:
    """The part of a body that a ``request_id`` replay must match."""
    return {k: v for k, v in body.items() if k not in ("nonce", "client_order_id")}


class _Tx:
    """The state of one write transaction: the connection and its single reading of the clock."""

    def __init__(self, conn: sqlite3.Connection, now: datetime) -> None:
        self.conn = conn
        self.now = now
        self.at = _format_time(now)


# ------------------------------------------------------------------------------------ store


class ActStore:
    """Grants, proposals and calls in one SQLite file (Spec 38 section 7.4).

    Each call opens its own connection (``timeout=5``); each write is one ``BEGIN IMMEDIATE``
    transaction that first expires ``PENDING`` proposals past ``expires_at`` and recovers
    ``CONFIRMED`` ones older than ``STALE_CONFIRMED``. A refusal of ``propose``, ``withdraw``,
    ``deny`` or ``begin`` commits its ``calls`` row (and a state the refusal sets, such as
    ``VOIDED``) and raises :class:`ActRefused`; any other error rolls the transaction back.
    """

    def __init__(self, path: Path, keys: KeyCheck, clock: Callable[[], datetime]) -> None:
        self.path = Path(path).resolve()
        self._keys = keys
        self._clock = clock
        self._ready = False

    # ---------------------------------------------------------------- connections

    def _connect(self) -> contextlib.closing[sqlite3.Connection]:
        uri = self.path.as_uri() + "?mode=rw"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON;")
        return contextlib.closing(conn)

    def _prepare(self) -> None:
        """Create the directory (0700) and the file (0600) before SQLite opens it, then the
        schema; once per store. Another process may have created the file but not yet the
        tables, so the schema runs even when the file exists. SQLite gives its journal the
        mode of the database file."""
        if self._ready:
            return
        if not self.path.parent.is_dir():
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
        os.close(os.open(self.path, flags, 0o600))
        if os.name == "posix":
            self.path.chmod(0o600)
        with self._connect() as conn:
            conn.executescript(SCHEMA)
        self._ready = True

    @contextlib.contextmanager
    def _write(self) -> Iterator[_Tx]:
        """One ``BEGIN IMMEDIATE`` transaction: the clock is read once the write lock is held,
        the sweep runs first, an ``ActRefused`` commits, anything else rolls back."""
        self._prepare()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            try:
                tx = _Tx(conn, _utc(self._clock()))
                self._sweep(tx)
                yield tx
            except ActRefused:
                conn.execute("COMMIT;")
                raise
            except BaseException:
                conn.execute("ROLLBACK;")
                raise
            conn.execute("COMMIT;")

    @contextlib.contextmanager
    def _read(self) -> Iterator[_Tx | None]:
        """A read transaction, or ``None`` when the file does not exist (nothing is created)."""
        if not self.path.is_file():
            yield None
            return
        self._prepare()
        with self._connect() as conn:
            conn.execute("BEGIN;")
            try:
                yield _Tx(conn, _utc(self._clock()))
            finally:
                conn.execute("ROLLBACK;")

    def _sweep(self, tx: _Tx) -> None:
        tx.conn.execute(_EXPIRE_PENDING, (tx.at,))
        stale = _format_time(tx.now - STALE_CONFIRMED)
        outcome = json.dumps(
            {
                "code": STALE_CODE,
                "message": "the confirm did not finish within 120 s; reconcile at the venue",
            },
            sort_keys=True,
        )
        tx.conn.execute(_RECOVER_STALE, (outcome, stale))

    # ---------------------------------------------------------------- shared checks

    def _grant_state(self, row: sqlite3.Row, now: datetime) -> str:
        if row["revoked_at"] is not None:
            return "revoked"
        if now >= _parse_time(row["expires_at"]):
            return "expired"
        if not self._keys.is_active(str(row["key_id"]), now):
            return "key inactive"
        return "active"

    def _active_grant(self, tx: _Tx, key_id: str, account: str) -> sqlite3.Row:
        for row in tx.conn.execute(_SELECT_PAIR_OPEN, (key_id, account)).fetchall():
            if self._grant_state(row, tx.now) == "active":
                return row  # type: ignore[no-any-return]
        raise ActRefused(
            "ACT_NOT_GRANTED",
            f"this key has no active act grant for account '{account}'",
            {"account": account},
        )

    def _proposal_row(self, tx: _Tx, proposal_id: str) -> sqlite3.Row:
        row = _find_proposal(tx, proposal_id)
        if row is None:
            raise ActRefused("ACT_NOT_FOUND", "no such proposal")
        return row

    def _day_usage(self, tx: _Tx, grant_id: str) -> tuple[int, Decimal]:
        start = tx.now.replace(hour=0, minute=0, second=0)
        end = start + timedelta(days=1)
        rows = tx.conn.execute(
            _TODAYS_ORDERS, (grant_id, _format_time(start), _format_time(end))
        ).fetchall()
        try:
            notional = valuation.exact_sum(Decimal(row["order_value"]) for row in rows)
        except valuation.InexactValue:
            raise _invalid("today's notional cannot be summed exactly") from None
        return len(rows), notional

    def _pending(self, tx: _Tx, grant_id: str) -> int:
        return int(tx.conn.execute(_COUNT_PENDING, (grant_id, tx.at)).fetchone()[0])

    def _check_limits(
        self, tx: _Tx, grant: sqlite3.Row, body: Mapping[str, Any], *, count_pending: bool
    ) -> Decimal | None:
        """The order value, after every grant limit holds; ``ACT_LIMIT`` names the first that
        does not. A cancel counts only against ``max_pending``."""
        grant_id = str(grant["id"])
        value: Decimal | None = None
        if body["action"] == "order":
            symbols = json.loads(grant["symbols"])
            qty = Decimal(body["qty"])
            max_qty = Decimal(symbols[body["symbol"]]["max_qty"])
            if qty > max_qty:
                raise _limit("max_qty", decimal_text(max_qty), "0", body["qty"])
            try:
                value = valuation.order_value(qty, Decimal(body["limit_price"]))
            except valuation.InexactValue:
                raise _invalid("qty x limit_price cannot be held exactly", field="qty") from None
            if value > Decimal(grant["max_order_value"]):
                raise _limit("max_order_value", grant["max_order_value"], "0", decimal_text(value))
        if count_pending:
            pending = self._pending(tx, grant_id)
            if pending + 1 > int(grant["max_pending"]):
                raise _limit("max_pending", grant["max_pending"], pending, 1)
        if value is None:
            return None
        orders, notional = self._day_usage(tx, grant_id)
        if orders + 1 > int(grant["max_orders_per_day"]):
            raise _limit("max_orders_per_day", grant["max_orders_per_day"], orders, 1)
        try:
            total = valuation.exact_sum([notional, value])
        except valuation.InexactValue:
            raise _invalid("today's notional cannot be summed exactly") from None
        if total > Decimal(grant["max_notional_per_day"]):
            raise _limit(
                "max_notional_per_day",
                grant["max_notional_per_day"],
                decimal_text(notional),
                decimal_text(value),
            )
        return value

    def _call(
        self,
        tx: _Tx,
        key_id: str | None,
        tool: str,
        result: str,
        peer: str,
        proposal_id: str | None = None,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        tx.conn.execute(
            _INSERT_CALL,
            (
                tx.at,
                key_id,
                tool,
                proposal_id,
                result,
                _peer(peer),
                json.dumps(_detail(detail or {}), sort_keys=True),
            ),
        )

    @contextlib.contextmanager
    def _recorded(
        self,
        tx: _Tx,
        key_id: str | None,
        tool: str,
        peer: str,
        proposal_id: str | None = None,
    ) -> Iterator[None]:
        """Write one ``calls`` row for an ``ActRefused`` raised in the block, then re-raise."""
        try:
            yield
        except ActRefused as refused:
            self._call(tx, key_id, tool, refused.code, peer, proposal_id, refused.details)
            raise

    # ---------------------------------------------------------------- grants

    def grant(
        self,
        key: str,
        account: str,
        *,
        caps: Mapping[str, Any],
        symbols: Mapping[str, GrantSymbol],
        tifs: Sequence[str],
        mode: str = "dry-run",
        max_order_value: Decimal | str,
        max_orders_per_day: int,
        max_notional_per_day: Decimal | str,
        max_pending: int = MAX_PENDING_DEFAULT,
        allow_cancel: bool = False,
        expires_hours: int = GRANT_DEFAULT_HOURS,
    ) -> Grant:
        """Let the key ``key`` (its id) propose on ``account``; only a terminal command calls it.

        ``caps`` is the account view of ``ConnectorService.get_account``; ``symbols`` come from
        the account's instrument list; ``tifs`` from the connector's capabilities.
        """
        if not ACCOUNT_RE.fullmatch(account):
            raise _invalid("the account must be '<connector>:<account>'", field="account")
        if caps.get("key") != account:
            raise _invalid("the account view is not of this account", field="account")
        environment = caps.get("environment")
        if environment == "LIVE":
            if not LIVE_ACT_ALLOWED:
                raise ActRefused(
                    "ACT_LIVE_REFUSED",
                    "acting on a LIVE account is not allowed in this version",
                    {"account": account},
                )
        elif environment != "SANDBOX":
            raise _invalid("the account's environment is not SANDBOX", field="environment")
        account_value = _cap(caps, "max_order_value")
        if account_value is None:
            raise _invalid(
                "the account has no max_order_value; set one with 'vth connectors add' first",
                field="max_order_value",
            )
        if mode not in MODES:
            raise _invalid("mode must be dry-run or send", field="mode")
        _int_in("expires_hours", expires_hours, 1, GRANT_MAX_HOURS)
        _int_in("max_pending", max_pending, 1, MAX_PENDING_LIMIT)
        _int_in("max_orders_per_day", max_orders_per_day, 1, 10**9)
        order_value = _limit_decimal("max_order_value", max_order_value)
        notional = _limit_decimal("max_notional_per_day", max_notional_per_day)
        _not_above(order_value, account_value, "max_order_value")
        per_day = caps.get("max_orders_per_day")
        if per_day is not None and max_orders_per_day > int(per_day):
            raise _above("max_orders_per_day", max_orders_per_day, per_day)
        account_notional = _cap(caps, "max_notional_per_day")
        if account_notional is not None:
            _not_above(notional, account_notional, "max_notional_per_day")
        checked_symbols, quote = _check_symbols(symbols)
        checked_tifs = _check_tifs(tifs)

        with self._write() as tx:
            if not self._keys.is_active(key, tx.now):
                raise _invalid("the export key is not active", field="key")
            for row in tx.conn.execute(_SELECT_PAIR_OPEN, (key, account)).fetchall():
                if tx.now >= _parse_time(row["expires_at"]):
                    tx.conn.execute(_REVOKE_GRANT, (tx.at, row["id"]))
                    continue
                raise ActRefused(
                    "ACT_STATE",
                    f"the key already has an active grant for '{account}' ({row['id']}); "
                    "revoke it first",
                    {"state": "active", "grant_id": str(row["id"])},
                )
            grant_id = "g_" + secrets.token_hex(5)
            expires_at = _format_time(tx.now + timedelta(hours=expires_hours))
            tx.conn.execute(
                _INSERT_GRANT,
                (
                    grant_id,
                    key,
                    account,
                    mode,
                    int(bool(allow_cancel)),
                    decimal_text(order_value),
                    max_orders_per_day,
                    decimal_text(notional),
                    max_pending,
                    json.dumps(checked_symbols, sort_keys=True),
                    quote,
                    json.dumps(list(checked_tifs)),
                    tx.at,
                    expires_at,
                ),
            )
            self._call(
                tx, key, "export act grant", "ok", "terminal", None,
                {"grant_id": grant_id, "account": account, "mode": mode},
            )  # fmt: skip
            row = tx.conn.execute(_SELECT_GRANT, (grant_id,)).fetchone()
            return _grant_of(row, "active")

    def grants(self, *, key_id: str | None = None, include_inactive: bool = False) -> list[Grant]:
        """Grants, newest first: the active ones, or every one with ``include_inactive``."""
        with self._read() as tx:
            if tx is None:
                return []
            found: list[Grant] = []
            for row in tx.conn.execute(_SELECT_GRANTS).fetchall():
                if key_id is not None and row["key_id"] != key_id:
                    continue
                state = self._grant_state(row, tx.now)
                if state == "active" or include_inactive:
                    found.append(_grant_of(row, state))
            return found

    def usage(self, grant_id: str) -> Usage:
        """Today's (UTC) orders, notional and pending proposals of the grant."""
        with self._read() as tx:
            if tx is None:
                return Usage(0, Decimal("0"), 0)
            orders, notional = self._day_usage(tx, grant_id)
            return Usage(orders, notional, self._pending(tx, grant_id))

    def revoke(
        self,
        *,
        grant_id: str | None = None,
        key_id: str | None = None,
        all: bool = False,
        actor: str,
    ) -> RevokeResult:
        """Revoke one grant, every grant of a key, or every grant; void their ``PENDING``
        proposals in the same transaction; list what is already beyond reach."""
        chosen = sum([grant_id is not None, key_id is not None, bool(all)])
        if chosen != 1:
            raise _invalid("give a grant id, a key or all, exactly one", field="target")
        with self._write() as tx:
            rows = tx.conn.execute(_SELECT_GRANTS).fetchall()
            if grant_id is not None:
                rows = [row for row in rows if row["id"] == grant_id]
                if not rows:
                    raise ActRefused("ACT_NOT_FOUND", f"no grant '{grant_id}'")
            elif key_id is not None:
                rows = [row for row in rows if row["key_id"] == key_id]
            revoked: list[str] = []
            voided: list[str] = []
            for row in sorted(rows, key=lambda item: str(item["id"])):
                gid = str(row["id"])
                if tx.conn.execute(_REVOKE_GRANT, (tx.at, gid)).rowcount:
                    revoked.append(gid)
                    self._call(
                        tx, str(row["key_id"]), "export act revoke", "ok", actor, None,
                        {"grant_id": gid, "account": str(row["account"])},
                    )  # fmt: skip
                ids = [
                    r["id"] for r in tx.conn.execute(_VOID_PENDING_OF_GRANT, (tx.at, actor, gid))
                ]
                voided.extend(sorted(str(i) for i in ids))
            grant_ids = json.dumps(sorted(str(row["id"]) for row in rows))
            proposals = [
                _proposal_of(r)
                for r in tx.conn.execute(_SELECT_PROPOSALS_OF_GRANTS, (grant_ids,)).fetchall()
            ]
        in_flight = tuple(p for p in proposals if p.state == "CONFIRMED")
        cancelled = {p.target for p in proposals if p.action == "cancel" and p.state == "SENT"}
        maybe_open = tuple(
            p
            for p in proposals
            if p.action == "order"
            and p.state == "SENT"
            and p.tif in RESTING_TIFS
            and p.id not in cancelled
        )
        return RevokeResult(tuple(revoked), tuple(voided), in_flight, maybe_open)

    # ---------------------------------------------------------------- proposals

    def propose(
        self,
        key_id: str,
        account: str | None,
        action: str,
        request_id: str,
        fields: Mapping[str, Any],
        peer: str,
    ) -> Proposal:
        """Store a ``PENDING`` proposal after the checks of Spec 38 section 7.4.2, in order.

        ``fields`` of an order are exactly ``symbol``, ``qty``, ``limit_price`` and ``tif``; of a
        cancel exactly ``target`` (an order proposal id), whose account is used when ``account``
        is ``None``.
        """
        tool = "propose_cancel" if action == "cancel" else "propose_order"
        with self._write() as tx, self._recorded(tx, key_id, tool, peer):
            if action not in ("order", "cancel"):
                raise _invalid("action must be order or cancel", field="action")
            if action == "cancel" and account is None:
                account = self._target_account(tx, key_id, fields)
            if not isinstance(account, str) or not ACCOUNT_RE.fullmatch(account):
                raise _invalid("account must be '<connector>:<account>'", field="account")
            grant = self._active_grant(tx, key_id, account)
            recent = _format_time(tx.now - timedelta(seconds=60))
            tools = json.dumps(sorted(ACTING_TOOLS))
            count = tx.conn.execute(_COUNT_RECENT_CALLS, (key_id, recent, tools)).fetchone()[0]
            if int(count) >= CALLS_PER_MINUTE:
                raise ActRefused(
                    "ACT_RATE_LIMITED",
                    f"more than {CALLS_PER_MINUTE} acting calls in 60 s; wait and retry",
                    {"limit": "calls_per_minute", "max": CALLS_PER_MINUTE, "used": int(count)},
                )
            if not isinstance(request_id, str) or not REQUEST_ID_RE.fullmatch(request_id):
                raise _invalid(
                    "request_id must be 8 to 64 letters, digits, '_' or '-'", field="request_id"
                )
            stored = tx.conn.execute(_SELECT_BY_REQUEST, (key_id, request_id)).fetchone()
            if stored is not None:
                return self._replay(tx, stored, account, action, fields, tool, peer)
            body = _body(action, account, fields, grant)
            if action == "cancel":
                self._check_cancel(tx, grant, key_id, account, body)
            value = self._check_limits(tx, grant, body, count_pending=True)
            proposal_id = "p" + secrets.token_hex(6)
            body["client_order_id"] = f"mcp-{proposal_id}"
            body["nonce"] = secrets.token_hex(16)
            text = _canonical(body)
            tx.conn.execute(
                _INSERT_PROPOSAL,
                (
                    proposal_id,
                    key_id,
                    str(grant["id"]),
                    account,
                    action,
                    request_id,
                    text,
                    _digest(text),
                    None if value is None else decimal_text(value),
                    tx.at,
                    _format_time(tx.now + PROPOSAL_TTL),
                ),
            )
            self._call(tx, key_id, tool, "ok", peer, proposal_id, {"action": action})
            return _proposal_of(self._proposal_row(tx, proposal_id))

    def _target_account(self, tx: _Tx, key_id: str, fields: Mapping[str, Any]) -> str:
        target = fields.get("target")
        if not isinstance(target, str) or not PROPOSAL_ID_RE.fullmatch(target):
            raise _invalid("target must be a proposal id", field="target")
        row = tx.conn.execute(_SELECT_PROPOSAL, (target,)).fetchone()
        if row is None or row["key_id"] != key_id:
            raise ActRefused("ACT_NOT_FOUND", f"no order proposal '{target}' of this key")
        return str(row["account"])

    def _check_cancel(
        self, tx: _Tx, grant: sqlite3.Row, key_id: str, account: str, body: Mapping[str, Any]
    ) -> None:
        if not grant["allow_cancel"]:
            raise ActRefused(
                "ACT_NOT_GRANTED",
                "this grant does not allow cancels; grant again with --allow-cancel",
                {"account": account},
            )
        row = tx.conn.execute(_SELECT_PROPOSAL, (body["target"],)).fetchone()
        if (
            row is None
            or row["key_id"] != key_id
            or row["account"] != account
            or row["action"] != "order"
            or row["state"] != "SENT"
        ):
            raise ActRefused(
                "ACT_NOT_FOUND",
                f"'{body['target']}' is not a sent order proposal of this key and account",
            )

    def _replay(
        self,
        tx: _Tx,
        stored: sqlite3.Row,
        account: str,
        action: str,
        fields: Mapping[str, Any],
        tool: str,
        peer: str,
    ) -> Proposal:
        """The stored proposal for an equal body; ``ACT_REQUEST_ID_REUSED`` for another."""
        same = False
        if stored["account"] == account and stored["action"] == action:
            try:
                candidate = _body(action, account, fields, None)
            except ActRefused:
                candidate = None
            if candidate is not None:
                same = _client_part(candidate) == _client_part(json.loads(stored["body"]))
        if not same:
            raise ActRefused(
                "ACT_REQUEST_ID_REUSED",
                "this request_id was used with another body; use a new request_id",
            )
        self._call(
            tx, str(stored["key_id"]), tool, "ok", peer, str(stored["id"]), {"action": action}
        )
        return _proposal_of(stored)

    def withdraw(self, key_id: str, proposal_id: str, peer: str) -> Proposal:
        """The key's own ``PENDING`` proposal becomes ``WITHDRAWN``."""
        tool = "withdraw_proposal"
        with self._write() as tx, self._recorded(tx, key_id, tool, peer, proposal_id):
            row = _find_proposal(tx, proposal_id)
            if row is None or row["key_id"] != key_id:
                raise ActRefused("ACT_NOT_FOUND", "no such proposal of this key")
            self._move(tx, row, "WITHDRAWN", decided_by="client")
            self._call(tx, key_id, tool, "ok", peer, proposal_id, {"state": "WITHDRAWN"})
            return _proposal_of(self._proposal_row(tx, proposal_id))

    def deny(self, proposal_id: str, actor: str) -> Proposal:
        """A person denies a ``PENDING`` proposal: ``DENIED``."""
        tool = "export actions deny"
        with self._write() as tx:
            row = _find_proposal(tx, proposal_id)
            key_id = None if row is None else str(row["key_id"])
            with self._recorded(tx, key_id, tool, actor, proposal_id):
                if row is None:
                    raise ActRefused("ACT_NOT_FOUND", "no such proposal")
                self._move(tx, row, "DENIED", decided_by=actor)
                self._call(tx, key_id, tool, "ok", actor, proposal_id, {"state": "DENIED"})
                return _proposal_of(self._proposal_row(tx, proposal_id))

    def _move(self, tx: _Tx, row: sqlite3.Row, state: str, *, decided_by: str) -> None:
        if row["state"] != "PENDING":
            raise ActRefused(
                "ACT_STATE", f"the proposal is {row['state']}, not PENDING", {"state": row["state"]}
            )
        tx.conn.execute(_MOVE, (state, tx.at, decided_by, None, row["id"], "PENDING"))

    def get(self, proposal_id: str) -> Proposal | None:
        """One proposal, or ``None``."""
        with self._read() as tx:
            if tx is None:
                return None
            row = _find_proposal(tx, proposal_id)
            return None if row is None else _proposal_of(row)

    def proposals(
        self, *, key_id: str | None = None, state: str | None = None, limit: int = 50
    ) -> list[Proposal]:
        """Proposals, newest first."""
        if state is not None and state not in STATES:
            raise _invalid(f"state must be one of {', '.join(STATES)}", field="state")
        clauses: list[str] = []
        params: list[Any] = []
        if key_id is not None:
            clauses.append("p.key_id = ?")
            params.append(key_id)
        if state is not None:
            clauses.append("p.state = ?")
            params.append(state)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = (
            f"SELECT {_PROPOSAL_COLUMNS} FROM proposals AS p "  # noqa: S608 - values are bound
            f"JOIN grants AS g ON g.id = p.grant_id {where} "
            "ORDER BY p.created_at DESC, p.rowid DESC LIMIT ?"
        )
        params.append(int(limit))
        with self._read() as tx:
            if tx is None:
                return []
            return [_proposal_of(row) for row in tx.conn.execute(sql, params).fetchall()]

    def body(self, proposal_id: str) -> str:
        """The canonical body, nonce included; for the terminal confirm only (EVT-14)."""
        with self._read() as tx:
            if tx is None:
                raise ActRefused("ACT_NOT_FOUND", "no such proposal")
            return str(self._proposal_row(tx, proposal_id)["body"])

    def code(self, proposal_id: str) -> str:
        """The confirmation code ``XXXX-XXXX``; for the terminal confirm screen only (EVT-14)."""
        with self._read() as tx:
            if tx is None:
                raise ActRefused("ACT_NOT_FOUND", "no such proposal")
            return _code_of(str(self._proposal_row(tx, proposal_id)["digest"]))

    # ---------------------------------------------------------------- confirm

    def begin(self, proposal_id: str, code: str, actor: str) -> Proposal:
        """The single use of a proposal: ``PENDING`` becomes ``CONFIRMED`` when the typed code
        matches and the key, the grant and the limits still hold, in one transaction."""
        tool = "export actions confirm"
        with self._write() as tx:
            row = _find_proposal(tx, proposal_id)
            key_id = None if row is None else str(row["key_id"])
            with self._recorded(tx, key_id, tool, actor, proposal_id):
                if row is None:
                    raise ActRefused("ACT_NOT_FOUND", "no such proposal")
                if row["state"] != "PENDING":
                    raise ActRefused(
                        "ACT_STATE",
                        f"the proposal is {row['state']}, not PENDING",
                        {"state": row["state"]},
                    )
                typed = code.replace("-", "").upper().encode("utf-8", "replace")
                expected = str(row["digest"])[:8].upper().encode("ascii")
                if not hmac.compare_digest(typed, expected):
                    raise ActRefused("ACT_CODE_MISMATCH", "the code does not match the proposal")
                grant = tx.conn.execute(_SELECT_GRANT, (row["grant_id"],)).fetchone()
                if self._grant_state(grant, tx.now) != "active":
                    tx.conn.execute(_MOVE, ("VOIDED", tx.at, actor, None, proposal_id, "PENDING"))
                    raise ActRefused(
                        "ACT_NOT_GRANTED",
                        "the key or its act grant is no longer active; the proposal is void",
                        {"state": "VOIDED"},
                    )
                body = json.loads(row["body"])
                self._check_limits(tx, grant, body, count_pending=False)
                tx.conn.execute(_MOVE, ("CONFIRMED", tx.at, actor, None, proposal_id, "PENDING"))
                self._call(tx, key_id, tool, "ok", actor, proposal_id, {"state": "CONFIRMED"})
                return _proposal_of(self._proposal_row(tx, proposal_id))

    def finish(self, proposal_id: str, state: str, outcome: Mapping[str, Any]) -> Proposal:
        """Record a running confirm's outcome: ``CONFIRMED`` (or ``UNKNOWN`` set by the stale
        recovery) becomes ``CHECKED``, ``SENT``, ``FAILED`` or ``UNKNOWN``."""
        if state not in FINISH_STATES:
            raise _invalid("state must be CHECKED, SENT, FAILED or UNKNOWN", field="state")
        extra = set(outcome) - OUTCOME_KEYS
        if extra:
            raise _invalid("the outcome has keys it may not hold", field="outcome")
        with self._write() as tx:
            row = self._proposal_row(tx, proposal_id)
            current = str(row["state"])
            recovered = current == "UNKNOWN" and (
                json.loads(row["outcome"] or "{}").get("code") == STALE_CODE
            )
            if current != "CONFIRMED" and not recovered:
                raise ActRefused(
                    "ACT_STATE", f"the proposal is {current}, not CONFIRMED", {"state": current}
                )
            if state == "CHECKED" and row["mode"] != "dry-run":
                raise ActRefused(
                    "ACT_STATE", "only a dry-run grant ends CHECKED", {"state": current}
                )
            if state == "SENT" and row["mode"] != "send":
                raise ActRefused("ACT_STATE", "a dry-run grant never sends", {"state": current})
            text = json.dumps(dict(outcome), sort_keys=True)
            tx.conn.execute(_MOVE, (state, None, None, text, proposal_id, current))
            self._call(
                tx, str(row["key_id"]), "export actions confirm", "ok", "terminal", proposal_id,
                {"state": state},
            )  # fmt: skip
            return _proposal_of(self._proposal_row(tx, proposal_id))

    # ---------------------------------------------------------------- calls

    def record_call(
        self,
        key_id: str | None,
        tool: str,
        result: str,
        peer: str,
        proposal_id: str | None = None,
        detail: Mapping[str, Any] | None = None,
    ) -> None:
        """Write one ``calls`` row, such as a refusal made before the store (EVT-15)."""
        extra = set(detail or {}) - CALL_DETAIL_KEYS
        if extra:
            raise ValueError(f"call detail keys not allowed: {sorted(extra)}")
        with self._write() as tx:
            self._call(tx, key_id, tool, result, peer, proposal_id, detail)

    def calls(
        self, *, key_id: str | None = None, since: datetime | None = None, limit: int = 100
    ) -> list[CallRow]:
        """Rows of the call log, newest first."""
        clauses: list[str] = []
        params: list[Any] = []
        if key_id is not None:
            clauses.append("key_id = ?")
            params.append(key_id)
        if since is not None:
            clauses.append("at >= ?")
            params.append(_format_time(_utc(since)))
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = (
            "SELECT seq, at, key_id, tool, proposal_id, result, peer, detail FROM calls "  # noqa: S608 - values are bound
            f"{where} ORDER BY seq DESC LIMIT ?"
        )
        params.append(int(limit))
        with self._read() as tx:
            if tx is None:
                return []
            return [
                CallRow(
                    seq=int(row["seq"]),
                    at=str(row["at"]),
                    key_id=row["key_id"],
                    tool=str(row["tool"]),
                    proposal_id=row["proposal_id"],
                    result=str(row["result"]),
                    peer=str(row["peer"]),
                    detail=json.loads(row["detail"]),
                )
                for row in tx.conn.execute(sql, params).fetchall()
            ]

    def proposal_calls(self, proposal_id: str) -> list[CallRow]:
        """The ``calls`` rows of one proposal, oldest first."""
        with self._read() as tx:
            if tx is None:
                return []
            rows = tx.conn.execute(
                "SELECT seq, at, key_id, tool, proposal_id, result, peer, detail FROM calls "
                "WHERE proposal_id = ? ORDER BY seq",
                (proposal_id,),
            ).fetchall()
            return [
                CallRow(
                    seq=int(row["seq"]),
                    at=str(row["at"]),
                    key_id=row["key_id"],
                    tool=str(row["tool"]),
                    proposal_id=row["proposal_id"],
                    result=str(row["result"]),
                    peer=str(row["peer"]),
                    detail=json.loads(row["detail"]),
                )
                for row in rows
            ]


# ------------------------------------------------------------------------- module helpers


def _find_proposal(tx: _Tx, proposal_id: str) -> sqlite3.Row | None:
    """The proposal row; ``None`` for an unknown or malformed id (never echoed)."""
    if not isinstance(proposal_id, str) or not PROPOSAL_ID_RE.fullmatch(proposal_id):
        return None
    row: sqlite3.Row | None = tx.conn.execute(_SELECT_PROPOSAL, (proposal_id,)).fetchone()
    return row


def _limit(name: str, maximum: Any, used: Any, asked: Any) -> ActRefused:
    return ActRefused(
        "ACT_LIMIT",
        f"the grant's {name} would be exceeded",
        {"limit": name, "max": str(maximum), "used": str(used), "asked": str(asked)},
    )


def _above(name: str, asked: Any, cap: Any) -> ActRefused:
    return ActRefused(
        "ACT_ABOVE_ACCOUNT_CAP",
        f"{name} {asked} is above the account's {name} {cap}",
        {"limit": name, "max": str(cap), "asked": str(asked)},
    )


def _int_in(name: str, value: Any, low: int, high: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise _invalid(f"{name} must be an integer from {low} to {high}", field=name)


def _not_above(value: Decimal, cap: Decimal, name: str) -> None:
    if value > cap:
        raise _above(name, decimal_text(value), decimal_text(cap))


def _check_symbols(
    symbols: Mapping[str, GrantSymbol],
) -> tuple[dict[str, dict[str, str]], str]:
    if not 1 <= len(symbols) <= MAX_SYMBOLS:
        raise _invalid(f"list 1 to {MAX_SYMBOLS} symbols", field="symbol")
    checked: dict[str, dict[str, str]] = {}
    quotes: set[str] = set()
    for name, item in symbols.items():
        if not isinstance(name, str) or not SYMBOL_RE.fullmatch(name):
            raise _invalid("a symbol is not valid", field="symbol")
        if not isinstance(item, GrantSymbol):
            raise _invalid("a symbol needs its base, quote and max_qty", field="symbol")
        if not CURRENCY_RE.fullmatch(item.base) or not CURRENCY_RE.fullmatch(item.quote):
            raise _invalid("a symbol's base or quote is not valid", field="symbol")
        max_qty = _limit_decimal("max_qty", item.max_qty)
        checked[name] = {"base": item.base, "quote": item.quote, "max_qty": decimal_text(max_qty)}
        quotes.add(item.quote)
    if len(quotes) != 1:
        raise _invalid(_ONE_QUOTE, field="symbol")
    return checked, quotes.pop()


def _check_tifs(tifs: Sequence[str]) -> tuple[str, ...]:
    allowed = {item.value for item in TimeInForce}
    if not tifs:
        raise _invalid("the connector declares no time in force", field="tifs")
    checked: list[str] = []
    for tif in tifs:
        value = str(tif)
        if value not in allowed:
            raise _invalid("a time in force is not valid", field="tifs")
        if value not in checked:
            checked.append(value)
    return tuple(checked)


def _body(
    action: str, account: str, fields: Mapping[str, Any], grant: sqlite3.Row | None
) -> dict[str, Any]:
    """The canonical body without ``client_order_id`` and ``nonce``, after the field rules.

    With ``grant`` ``None`` (a replay) only the shape is checked, so an equal request rebuilds
    an equal body.
    """
    if not isinstance(fields, Mapping):
        raise _invalid("fields must be an object", field="fields")
    if action == "cancel":
        if set(fields) != CANCEL_FIELDS:
            raise _invalid("a cancel takes exactly: target", field="fields")
        target = fields["target"]
        if not isinstance(target, str) or not PROPOSAL_ID_RE.fullmatch(target):
            raise _invalid("target must be a proposal id", field="target")
        return {"v": 1, "action": "cancel", "account": account, "target": target}
    keys = set(fields)
    if keys != ORDER_FIELDS:
        unknown = sorted(keys - ORDER_FIELDS)
        name = unknown[0] if unknown else sorted(ORDER_FIELDS - keys)[0]
        raise _invalid(
            "an order takes exactly symbol, qty, limit_price and tif; it is always a buy limit",
            field=name if SYMBOL_RE.fullmatch(name) else "fields",
        )
    symbol = fields["symbol"]
    if not isinstance(symbol, str) or not SYMBOL_RE.fullmatch(symbol):
        raise _invalid("symbol is not valid", field="symbol")
    qty = _decimal_field("qty", fields["qty"])
    limit_price = _decimal_field("limit_price", fields["limit_price"])
    tif = fields["tif"]
    if not isinstance(tif, str):
        raise _invalid("tif must be a string", field="tif")
    if grant is not None:
        symbols = json.loads(grant["symbols"])
        if symbol not in symbols:
            raise ActRefused(
                "ACT_SYMBOL_NOT_GRANTED",
                f"the grant does not list '{symbol}'",
                {"allowed": {name: item["max_qty"] for name, item in sorted(symbols.items())}},
            )
        tifs = json.loads(grant["tifs"])
        if tif not in tifs:
            raise _invalid(
                "tif must be one the grant holds; there is no default",
                field="tif",
                allowed=list(tifs),
            )
    return {
        "v": 1,
        "action": "order",
        "account": account,
        "symbol": symbol,
        "side": "BUY",
        "type": "LIMIT",
        "qty": decimal_text(qty),
        "limit_price": decimal_text(limit_price),
        "tif": tif,
        "reduce_only": False,
    }
