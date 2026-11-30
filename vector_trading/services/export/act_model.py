"""Types of the act store (Spec 38 section 7.4): the refusal, the frozen rows it returns, the
time and decimal text and the row mappers. No SQL, no clock and no printing."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

from vector_trading.connectors import valuation
from vector_trading.errors import VectorTradingError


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


_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utc_second(now: datetime) -> datetime:
    if now.tzinfo is None:
        raise ValueError("the clock must return a timezone-aware UTC datetime")
    return now.astimezone(UTC).replace(microsecond=0)


def format_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(_TIME_FORMAT)


def parse_time(text: str) -> datetime:
    return datetime.strptime(text, _TIME_FORMAT).replace(tzinfo=UTC)


def decimal_text(value: Decimal) -> str:
    """A decimal in plain notation without trailing zeros, never rounded."""
    return format(value.normalize(valuation.EXACT), "f")


def grant_of(row: sqlite3.Row, state: str) -> Grant:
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


def proposal_of(row: sqlite3.Row) -> Proposal:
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


class Tx:
    """The state of one write transaction: the connection and its single reading of the clock."""

    def __init__(self, conn: sqlite3.Connection, now: datetime) -> None:
        self.conn = conn
        self.now = now
        self.at = format_time(now)


def call_of(row: sqlite3.Row) -> CallRow:
    """A ``calls`` row as a :class:`CallRow`."""
    return CallRow(
        seq=int(row["seq"]),
        at=str(row["at"]),
        key_id=row["key_id"],
        tool=str(row["tool"]),
        proposal_id=row["proposal_id"],
        result=str(row["result"]),
        peer=str(row["peer"]),
        detail=json.loads(row["detail"]),
    )


@dataclass(frozen=True)
class GrantValues:
    """The checked limits of a new grant, as the store writes them."""

    max_order_value: Decimal
    max_notional_per_day: Decimal
    symbols: dict[str, dict[str, str]]
    quote: str
    tifs: tuple[str, ...]
