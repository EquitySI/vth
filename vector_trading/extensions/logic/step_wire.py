"""The view and the step of contract revision 2 as JSON, between the check and the package's process
(Spec 43 section 5.3). It is the part of ``wire`` that only ``next_step`` needs."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from decimal import Decimal
from typing import Any

from vector_trading.connectors.models import Quote, Side
from vector_trading.extensions.logic.wire import (
    _TOUCH,
    Document,
    _maybe,
    _money,
    _number,
    _time,
    read_constraints,
    write_constraints,
)
from vector_trading.services.execution.models import Finish, Wait
from vector_trading.services.execution.profiles.model import Price
from vector_trading.services.execution.step_check import (
    OpenOrder,
    Place,
    Step,
    StepView,
    TakeBack,
)

__all__ = ["read_step", "read_view", "write_step", "write_view"]

_MICROSECOND = timedelta(microseconds=1)
_PLAIN = ("slice", "slices", "past", "rule", "last", "may_rest")
_AMOUNTS = ("qty", "limit_price", "filled", "open", "unknown", "due", "may_place", "smallest")
_TIMES = ("at", "next_at", "wait_limit")


def _length(value: timedelta | None) -> int | None:
    return None if value is None else value // _MICROSECOND


def write_view(view: StepView) -> Document:
    """One view; a time to the microsecond, an amount as its text."""
    quote, price = view.quote, view.price
    document: Document = {name: getattr(view, name) for name in _PLAIN}
    document |= {name: _number(getattr(view, name)) for name in _AMOUNTS}
    document |= {name: getattr(view, name).isoformat() for name in _TIMES}
    document["elapsed"] = _length(view.elapsed)
    document["side"] = view.side.value
    document["constraints"] = write_constraints(view.constraints)
    document["quote"] = None
    if quote is not None:
        touch = [_number(getattr(quote, name)) for name in _TOUCH]
        document["quote"] = [quote.symbol, quote.at.isoformat(), *touch]
    document["orders"] = [
        [
            order.client_order_id,
            _number(order.qty),
            _number(order.filled),
            _number(order.price),
            order.cross,
            order.sent_at.isoformat(),
            _length(order.age),
        ]
        for order in view.orders
    ]
    document["price"] = [price.first, _length(price.rest_for), price.cross_when_behind]
    document["options"] = dict(view.options)
    return document


def read_view(document: Mapping[str, Any]) -> StepView:
    """The view ``write_view`` wrote."""
    first, rest_for, behind = document["price"]
    amounts: dict[str, Any] = {name: _maybe(document[name]) for name in _AMOUNTS}
    times: dict[str, Any] = {name: _time(document[name]) for name in _TIMES}
    return StepView(
        **{name: document[name] for name in _PLAIN},
        **amounts,
        **times,
        elapsed=document["elapsed"] * _MICROSECOND,
        side=Side(document["side"]),
        constraints=read_constraints(document["constraints"]),
        quote=None if document["quote"] is None else _quote(*document["quote"]),
        orders=tuple(_order(*row) for row in document["orders"]),
        price=Price(first, None if rest_for is None else rest_for * _MICROSECOND, behind),
        options=document["options"],
    )


def _quote(symbol: str, at: str, *touch: str) -> Quote:
    bid, ask, bid_size, ask_size = map(_money, touch)
    return Quote(symbol, bid, ask, bid_size, ask_size, _time(at))


def _order(
    name: str, qty: str, filled: str, price: str, cross: bool, sent_at: str, age: int
) -> OpenOrder:
    amounts: tuple[Decimal, Decimal, Decimal] = (_money(qty), _money(filled), _money(price))
    return OpenOrder(name, *amounts, cross, _time(sent_at), age * _MICROSECOND)


def write_step(step: object) -> Document:
    """One of the four steps; any other value as the name of its type."""
    if type(step) is Place:
        return {"place": [_number(step.qty), _number(step.price), step.cross]}
    if type(step) is TakeBack:
        return {"take_back": step.client_order_id}
    if type(step) is Wait:
        return {"wait": step.until.isoformat()}
    if type(step) is Finish:
        return {"finish": step.reason}
    return {"other": type(step).__name__}


def read_step(document: Mapping[str, Any]) -> Step | None:
    """The step, rebuilt as the core's own type; ``None`` when it was none of the four."""
    if len(document) != 1:
        raise ValueError("a step has one key.")
    ((kind, value),) = document.items()
    if kind == "place":
        qty, price, cross = value
        return Place(_money(qty), _money(price), cross)
    if kind == "take_back":
        return TakeBack(value)
    if kind == "wait":
        return Wait(_time(value))
    if kind == "finish":
        return Finish(value)
    if kind == "other":
        return None
    raise ValueError("a step is place, take_back, wait, finish or other.")
