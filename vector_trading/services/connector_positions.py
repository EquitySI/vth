"""The positions of every account, by account or summed by symbol (``connectors positions``).

The rows come from each account's snapshot (``connectors account``). Money stays exact: every
figure is a ``Decimal`` written as its string, never a float. Summing by symbol groups by
``(symbol, currency)``: two accounts in different currencies are never added together, so a
symbol held in two currencies is two rows. A sum that needs a figure the venue did not give is
null, never a partial sum. The snapshots carry the figures of
``services/connector_figures.py`` (``with_figures``), which also makes the sums over them.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Any

from vector_trading.services import connector_figures

__all__ = ["BY", "by_account", "by_symbol"]

BY = ("account", "symbol")

Snapshot = tuple[str, Mapping[str, Any]]


def _decimal(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def by_account(snapshots: Iterable[Snapshot]) -> list[dict[str, Any]]:
    """One row per account and symbol, in account order then the venue's order."""
    rows = []
    for key, snapshot in snapshots:
        for position in snapshot.get("positions") or []:
            rows.append({"account": key, "currency": snapshot.get("currency"), **position})
    return rows


def by_symbol(snapshots: Iterable[Snapshot]) -> list[dict[str, Any]]:
    """One row per ``(symbol, currency)``, sorted by them: the summed quantity, market value,
    notional and unrealized profit, the quantity-weighted average price, the newest mark and the
    accounts that hold it."""
    groups: dict[tuple[str, str], list[tuple[str, Mapping[str, Any]]]] = {}
    for key, snapshot in snapshots:
        currency = str(snapshot.get("currency") or "")
        for position in snapshot.get("positions") or []:
            groups.setdefault((str(position["symbol"]), currency), []).append((key, position))
    rows = []
    for (symbol, currency), held in sorted(groups.items()):
        qty = sum((_decimal(p["qty"]) or Decimal(0) for _, p in held), Decimal(0))
        values = [_decimal(p.get("market_value")) for _, p in held]
        value = None if None in values else sum((v for v in values if v is not None), Decimal(0))
        cost = sum(
            ((_decimal(p["qty"]) or Decimal(0)) * (_decimal(p["avg_price"]) or Decimal(0))
             for _, p in held),
            Decimal(0),
        )  # fmt: skip
        figures = connector_figures.written(
            {
                name: connector_figures.total(connector_figures.unrounded(p, name) for _, p in held)
                for name in ("notional", "unrealized_pnl")
            }
        )
        mark, mark_at, no_mark = connector_figures.newest_mark(held)
        if no_mark is not None:
            figures["unknown"] |= {"market_price": no_mark, "mark_at": no_mark}
        rows.append(
            {
                "symbol": symbol,
                "currency": currency or None,
                "qty": _text(qty),
                "avg_price": _text(cost / qty) if qty != 0 else None,
                "market_value": _text(value),
                "market_price": mark,
                "mark_at": mark_at,
                **figures,
                "accounts": sorted({key for key, _ in held}),
            }
        )
    return rows
