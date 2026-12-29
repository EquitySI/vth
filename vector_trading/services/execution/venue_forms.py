"""The order types and times in force of the account's venue (Spec 35 section 8).

An algorithm asks for what it needs, and a connector declares what its venue takes. The rules
between the two are here, pure and in one place: which parent runs, which plan is refused and what a
child is sent as. The core has no name of a venue: only the declaration decides.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from vector_trading.connectors.models import OrderType, TimeInForce
from vector_trading.services.execution.errors import ExecutionParam
from vector_trading.services.execution.models import (
    Child,
    ParentOrder,
    PriceRule,
    Refuse,
    Send,
    Slice,
)

__all__ = ["NoForm", "VenueForms", "day_orders_text", "runs_as_limit_text"]

#: The times in force that a day order can stand in for, because the runtime cancels what rests.
_AS_DAY = frozenset({TimeInForce.GTC, TimeInForce.IOC})


@dataclass(frozen=True)
class NoForm(Refuse):
    """The venue has no time in force for this child, so it is not sent."""

    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VenueForms:
    """What the connector of an account declares: ``Capabilities.order_types`` and ``tifs``."""

    order_types: tuple[OrderType, ...]
    tifs: tuple[TimeInForce, ...]

    def parent(self, parent: ParentOrder) -> ParentOrder:
        """The parent that runs: on a venue without ``MARKET`` orders ``market`` with a price is
        ``limit``. The price is the caller's own; none is ever made here."""
        priced = parent.algo == "market" and parent.limit_price is not None
        if priced and OrderType.MARKET not in self.order_types:
            return replace(parent, algo="limit")
        return parent

    def check_plan(self, slices: Sequence[Slice]) -> None:
        """Refuse a plan with a ``MARKET`` slice on a venue without ``MARKET`` orders."""
        if OrderType.MARKET in self.order_types:
            return
        if any(item.price_rule is PriceRule.MARKET for item in slices):
            raise ExecutionParam(
                "this venue takes LIMIT orders only: give --limit-price",
                details={"field": "limit_price", "value": None},
            )

    def tif(self, asked: TimeInForce) -> TimeInForce | None:
        """What a LIMIT child is sent with: the time in force it asks for when the venue has it,
        ``DAY`` for ``GTC`` and ``IOC`` when the venue has that, else ``None``."""
        if asked in self.tifs:
            return asked
        if asked in _AS_DAY and TimeInForce.DAY in self.tifs:
            return TimeInForce.DAY
        return None

    def stands_in(self, child: Child) -> bool:
        """Whether a child of an earlier attempt can be a day order in place of ``GTC`` or ``IOC``:
        its journal row holds what was sent, not what the algorithm asked for."""
        limit_day = child.order_type is OrderType.LIMIT and child.tif is TimeInForce.DAY
        return limit_day and not _AS_DAY.issubset(self.tifs)

    def send(self, child: Child, repeated: Child | None = None) -> Send | NoForm:
        """``child`` as this venue takes it, or the refusal when it does not.

        ``repeated`` is the child as an earlier attempt priced it. It may be at the venue already,
        so it goes out as it is or not at all.
        """
        if child.order_type is not OrderType.LIMIT:
            return Send(child)
        if repeated is not None:
            return Send(child) if repeated.tif in self.tifs else self._none(repeated, again=True)
        tif = self.tif(child.tif)
        if tif is None:
            return self._none(child)
        return Send(child if tif is child.tif else replace(child, tif=tif))

    def _none(self, child: Child, *, again: bool = False) -> NoForm:
        has = ", ".join(item.value for item in self.tifs)
        text = f"slice {child.index} is a {child.tif.value} order and this venue takes {has} only; "
        text += "it was not sent."
        if again:
            text += " An earlier attempt priced it so: use a new --parent-id."
        return NoForm("EXEC_PARAM", text, {"field": "tif", "value": child.tif.value})


def day_orders_text(asked: TimeInForce) -> str:
    """The line for a person when a day order takes the place of ``asked``."""
    return (
        f"This venue has no {asked.value} orders, so day orders are used: what is still open is "
        "cancelled before the next slice and at the end of the window."
    )


def runs_as_limit_text(parent: ParentOrder) -> str:
    """The line for a person when ``market`` with a price runs as ``limit``."""
    return (
        "This venue takes LIMIT orders only, so 'market' with a price runs as 'limit': one LIMIT "
        f"order at {parent.limit_price}."
    )
