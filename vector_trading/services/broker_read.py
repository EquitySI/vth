"""Host API 3: the connected account, read only (Spec 41 section 8.7, CCR-41-6).

A plugin that holds ``broker.read`` reads, through the host page and the gateway, the state of an
account the person already connected: the accounts, a snapshot (cash, positions, open orders and
the newest fills) and the touch. Every read goes through the reads of ``ConnectorService``
(``accounts``, ``account_snapshot``, ``open_orders``, ``fills``, ``quote``): core signs in with the
credentials it holds, and nothing here sees one.

What a plugin gets is cut to the fields of section 8.7: the account is an opaque alias, never the
``<connector>:<account>`` key or the venue's own account number, and no field of the account
document other than its connector, name and environment is read. This module only reads: it has
no call that sends, changes or removes an order, and a test reads its source to prove it.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Final

from vector_trading.connectors.errors import AuthRequired, ConnectorError
from vector_trading.connectors.service import ConnectorService

__all__ = ["FILLS_MAX", "BrokerReader", "Unknown", "Unreadable", "alias"]

#: The most fills a snapshot holds: the newest, newest first.
FILLS_MAX: Final = 200
#: The most pages of fills one snapshot reads; the next snapshot goes on from where it stopped.
_PAGES_MAX: Final = 50
_SYMBOL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:-]{0,39}")
_ALIAS = re.compile(r"acct-[0-9a-f]{16}")


class Unknown(LookupError):
    """No connected account has this alias."""


class Unreadable(RuntimeError):
    """The account cannot be read now: it needs a sign-in in vth, or the venue did not answer."""


def alias(key: str) -> str:
    """The opaque id a plugin sees for the account ``<connector>:<account>``: the same every time,
    and nothing a venue or a credential knows."""
    return "acct-" + hashlib.sha256(f"vth.broker.read:{key}".encode()).hexdigest()[:16]


@dataclass
class _Fills:
    """The newest fills of one account and where the venue's list was last read."""

    cursor: str | None = None
    newest: deque[dict[str, Any]] = field(default_factory=lambda: deque(maxlen=FILLS_MAX))
    #: Two snapshots of one account at once read the venue's list one after the other.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def _account_row(view: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    key = f"{view['connector']}:{view['account']}"
    row = {
        "account_id": alias(key),
        "connector": str(view["connector"]),
        "environment": "LIVE" if view["environment"] == "LIVE" else "SANDBOX",
        "name": str(view["account"]),
    }
    return key, row


def _order(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "client_order_id": state["client_order_id"],
        "symbol": state["symbol"],
        "side": state["side"],
        "type": state["type"],
        "qty": state["qty"],
        "filled": state["filled_qty"],
        "price": state["limit_price"],
        "status": state["status"],
        "at": state["updated_at"],
    }


def _fill(row: dict[str, Any]) -> dict[str, Any]:
    keys = ("client_order_id", "symbol", "side", "qty", "price", "fee", "fee_currency", "at")
    return {name: row[name] for name in keys}


def _unreadable(exc: ConnectorError) -> Unreadable:
    if isinstance(exc, AuthRequired):
        return Unreadable("the account needs a sign-in: run 'vth connectors auth' on this machine.")
    return Unreadable(f"the account could not be read now ({exc.code}); the host tries again.")


class BrokerReader:
    """The reads of host API 3 over one ``ConnectorService``. It keeps, per account, the newest
    fills and the venue's cursor, so a snapshot reads only the fills that are new."""

    def __init__(self, service: ConnectorService) -> None:
        self._service = service
        self._fills: dict[str, _Fills] = {}

    def _rows(self) -> list[tuple[str, dict[str, Any]]]:
        try:
            views = self._service.accounts()
        except ConnectorError as exc:
            raise _unreadable(exc) from None
        return [_account_row(view) for view in views]

    def accounts(self) -> list[dict[str, Any]]:
        """``[{account_id, connector, environment, name}]``, sorted by connector and name."""
        return [row for _key, row in self._rows()]

    def resolve(self, account_id: str) -> tuple[str, dict[str, Any]]:
        """The key and the row of the alias ``account_id``; ``Unknown`` when none has it."""
        if _ALIAS.fullmatch(account_id):
            for key, row in self._rows():
                if row["account_id"] == account_id:
                    return key, row
        raise Unknown(account_id)

    async def snapshot(self, account_id: str) -> dict[str, Any]:
        """``{at, cash, positions, open_orders, fills}``; decimals are strings, fills the newest
        ``FILLS_MAX`` with the newest first."""
        key, _row = self.resolve(account_id)
        try:
            account = await self._service.account_snapshot(key)
            orders = await self._service.open_orders(key)
            fills = await self._newest_fills(key)
        except ConnectorError as exc:
            raise _unreadable(exc) from None
        return {
            "at": account["at"],
            "cash": account["cash"],
            "positions": [
                {"symbol": row["symbol"], "qty": row["qty"], "avg_price": row["avg_price"]}
                for row in account["positions"]
            ],
            "open_orders": [_order(state) for state in orders],
            "fills": fills,
        }

    async def _newest_fills(self, key: str) -> list[dict[str, Any]]:
        kept = self._fills.setdefault(key, _Fills())
        async with kept.lock:
            cursor = kept.cursor
            for _page in range(_PAGES_MAX):
                page = await self._service.fills(key, cursor)
                for row in page["fills"]:
                    kept.newest.append(_fill(row))
                if not page["fills"] or page["cursor"] == cursor:
                    break
                cursor = page["cursor"]
                kept.cursor = cursor
            return list(reversed(kept.newest))

    async def quote(self, account_id: str, symbol: str) -> dict[str, Any] | None:
        """``{bid, ask, bid_size, ask_size, at}``, or None when the connector proves no touch."""
        if not _SYMBOL.fullmatch(symbol):
            raise ValueError("symbol is 1 to 40 letters, digits and . _ / : -")
        key, _row = self.resolve(account_id)
        try:
            touch = await self._service.quote(key, symbol)
        except ConnectorError as exc:
            raise _unreadable(exc) from None
        if touch is None:
            return None
        answer = touch.to_dict()
        return {name: answer[name] for name in ("bid", "ask", "bid_size", "ask_size", "at")}
