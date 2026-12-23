"""The JSON lines between the check and the package's process (Spec 43 section 5.3).

Both sides use these functions, so a value crosses unchanged: a ``Decimal`` as its text, a datetime
in ISO form with its microseconds. ``read_*`` build the core's own models, so an answer the models
refuse is a ``ValueError`` or a ``TypeError`` here, never a wrong value further on.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from vector_trading.connectors.models import (
    Constraints,
    OrderStatus,
    OrderType,
    Quote,
    TimeInForce,
)
from vector_trading.services.execution.models import (
    Child,
    ChildState,
    Decision,
    Finish,
    History,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Send,
    Slice,
    Snapshot,
    Wait,
    Window,
)

__all__ = [
    "dumps",
    "read_constraints",
    "read_decision",
    "read_history",
    "read_parent",
    "read_plan",
    "read_snapshot",
    "read_state",
    "write_constraints",
    "write_decision",
    "write_history",
    "write_parent",
    "write_plan",
    "write_snapshot",
    "write_state",
]

Document = dict[str, Any]
_MONEY = ("tick_size", "step_size", "min_qty", "max_qty", "min_notional")
_TOUCH = ("bid", "ask", "bid_size", "ask_size")


def dumps(value: Any) -> str:
    """One canonical line: the same value is the same text."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _number(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if type(value) is not Decimal:
        raise TypeError(f"expected a Decimal, got {type(value).__name__}.")
    return str(value)


def _money(value: Any) -> Decimal:
    if not isinstance(value, str):
        raise TypeError(f"expected a decimal text, got {type(value).__name__}.")
    try:
        return Decimal(value)
    except InvalidOperation:
        raise ValueError(f"{value[:40]!r} is not a decimal.") from None


def _maybe(value: Any) -> Decimal | None:
    return None if value is None else _money(value)


def _time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise TypeError(f"expected a time text, got {type(value).__name__}.")
    return datetime.fromisoformat(value)


# ---------------------------------------------------------------- what the check asks


def write_parent(parent: ParentOrder) -> Document:
    """A parent with its times to the microsecond."""
    window = parent.window
    return {
        "parent_id": parent.parent_id,
        "account": parent.account,
        "symbol": parent.symbol,
        "side": parent.side.value,
        "qty": _number(parent.qty),
        "limit_price": _number(parent.limit_price),
        "start": window.start.isoformat(),
        "end": window.end.isoformat(),
        "interval": None if window.interval is None else int(window.interval.total_seconds()),
        "algo": parent.algo,
        "options": dict(parent.options),
    }


def read_parent(document: Mapping[str, Any]) -> ParentOrder:
    """The parent ``write_parent`` wrote."""
    seconds = document["interval"]
    return ParentOrder(
        parent_id=document["parent_id"],
        account=document["account"],
        symbol=document["symbol"],
        side=document["side"],
        qty=_money(document["qty"]),
        limit_price=_maybe(document["limit_price"]),
        window=Window(
            _time(document["start"]),
            _time(document["end"]),
            None if seconds is None else timedelta(seconds=seconds),
        ),
        algo=document["algo"],
        options=document["options"],
    )


def write_constraints(constraints: Constraints) -> Document:
    """The constraints, each number as its text."""
    return {"symbol": constraints.symbol} | {
        name: _number(getattr(constraints, name)) for name in _MONEY
    }


def read_constraints(document: Mapping[str, Any]) -> Constraints:
    """The constraints ``write_constraints`` wrote."""
    return Constraints(document["symbol"], *(_money(document[name]) for name in _MONEY))


def write_history(history: History) -> list[list[str | None]]:
    """The bars, oldest first."""
    return [[at.isoformat(), _number(close), _number(volume)] for at, close, volume in history]


def read_history(rows: Sequence[Sequence[Any]]) -> History:
    """The bars ``write_history`` wrote."""
    return tuple((_time(at), _money(close), _money(volume)) for at, close, volume in rows)


def write_snapshot(snapshot: Snapshot) -> Document:
    """One snapshot with its constraints, touch and bars."""
    quote = snapshot.quote
    return {
        "at": snapshot.at.isoformat(),
        "constraints": write_constraints(snapshot.constraints),
        "quote": None
        if quote is None
        else {"symbol": quote.symbol, "at": quote.at.isoformat()}
        | {name: _number(getattr(quote, name)) for name in _TOUCH},
        "history": write_history(snapshot.history),
        "reference_price": _number(snapshot.reference_price),
    }


def read_snapshot(document: Mapping[str, Any]) -> Snapshot:
    """The snapshot ``write_snapshot`` wrote."""
    quote = document["quote"]
    return Snapshot(
        at=_time(document["at"]),
        constraints=read_constraints(document["constraints"]),
        quote=None
        if quote is None
        else Quote(
            symbol=quote["symbol"],
            at=_time(quote["at"]),
            **{name: _money(quote[name]) for name in _TOUCH},
        ),
        history=read_history(document["history"]),
        reference_price=_maybe(document["reference_price"]),
    )


def write_state(state: ParentState) -> Document:
    """One state; the parent is written once more inside it."""
    return {
        "parent": write_parent(state.parent),
        "attempt": state.attempt,
        "children": [
            [
                item.index,
                item.client_order_id,
                _number(item.qty),
                _number(item.price),
                item.status.value,
                _number(item.filled_qty),
            ]
            for item in state.children
        ],
        "filled_qty": _number(state.filled_qty),
        "remaining_qty": _number(state.remaining_qty),
        "next_index": state.next_index,
    }


def read_state(document: Mapping[str, Any]) -> ParentState:
    """The state ``write_state`` wrote."""
    return ParentState(
        parent=read_parent(document["parent"]),
        attempt=document["attempt"],
        children=tuple(
            ChildState(index, name, _money(qty), _maybe(price), OrderStatus(status), _money(filled))
            for index, name, qty, price, status, filled in document["children"]
        ),
        filled_qty=_money(document["filled_qty"]),
        remaining_qty=_money(document["remaining_qty"]),
        next_index=document["next_index"],
    )


# ---------------------------------------------------------------- what the package answers


def write_plan(slices: object) -> list[list[Any]]:
    """A plan, a tuple of plain ``Slice`` as the runtime demands; else a ``TypeError``."""
    if type(slices) is not tuple:
        raise TypeError(f"a {type(slices).__name__}, not a tuple of Slice")
    rows = []
    for item in slices:
        if type(item) is not Slice:
            raise TypeError(f"a tuple with a {type(item).__name__}, not a tuple of Slice")
        rows.append(
            [
                item.index,
                item.due_at.isoformat(),
                _number(item.qty),
                item.price_rule.value,
                _number(item.price),
                _number(item.weight),
            ]
        )
    return rows


def read_plan(rows: Any) -> tuple[Slice, ...]:
    """The plan, rebuilt as the core's ``Slice``."""
    if not isinstance(rows, list):
        raise TypeError("the plan is not a list.")
    slices = []
    for row in rows:
        if not isinstance(row, list) or len(row) != 6:
            raise ValueError("a slice is not a row of six values.")
        index, due, qty, rule, price, weight = row
        slices.append(
            Slice(index, _time(due), _money(qty), PriceRule(rule), _maybe(price), _maybe(weight))
        )
    return tuple(slices)


def write_decision(decision: object) -> Document:
    """One of the four decisions; any other value as the name of its type."""
    if type(decision) is Send:
        child = decision.child
        if type(child) is Child:
            return {
                "send": [
                    child.index,
                    _number(child.qty),
                    _number(child.price),
                    child.order_type.value,
                    child.tif.value,
                ]
            }
        return {"other": f"Send of a {type(child).__name__}"}
    if type(decision) is Wait:
        return {"wait": decision.until.isoformat()}
    if type(decision) is Finish:
        return {"finish": decision.reason}
    if type(decision) is Refuse:
        return {"refuse": [decision.code, decision.message]}
    return {"other": type(decision).__name__}


def read_decision(document: Mapping[str, Any]) -> Decision | None:
    """The decision, rebuilt as the core's own type; ``None`` when it was none of the four."""
    if len(document) != 1:
        raise ValueError("a decision has one key.")
    ((kind, value),) = document.items()
    if kind == "send":
        index, qty, price, order_type, tif = value
        child = Child(index, _money(qty), _maybe(price), OrderType(order_type), TimeInForce(tif))
        return Send(child)
    if kind == "wait":
        return Wait(_time(value))
    if kind == "finish":
        return Finish(value)
    if kind == "refuse":
        return Refuse(*value)
    if kind == "other":
        return None
    raise ValueError("a decision is send, wait, finish, refuse or other.")
