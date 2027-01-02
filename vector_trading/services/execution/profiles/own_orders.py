"""The orders of one run at the venue, and what is known about the result of each (Spec 44
section 13).

What may have reached the venue counts as sent, with its whole rest, until its result is read. A
result is known when the whole order is filled, when its send was answered as filled, when the
connector looks the order up and finds a final state, or, where it cannot look one up, when the
order can trade no more (its cancel was confirmed) and the venue no longer lists it. That an order
without an answer is not listed says nothing: it can still be on its way. Only for an order of an
earlier attempt that the venue had acknowledged it is the result once nothing was sent about it for
``UNKNOWN_AT_MOST``. Nothing here sends, repeats or cancels an order.

Each look reads the open orders first and the fills after them, so an order that has left the list
has all its fills in what was read. This takes it that a fill is in the venue's list of fills
before its order leaves the list of open orders. An order that was answered as filled does not
depend on that: all of it counts. A fill counts once, by its id. What is filled of an order that is
over, and in no fill of the list, counts at the time of the read that settled the order.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any, Final, Protocol

from vector_trading.connectors.errors import ConnectorError, RateLimited, VenueUnavailable
from vector_trading.connectors.models import OrderStatus
from vector_trading.services.execution.rules import Fill, OrderState, WorkOrder
from vector_trading.services.execution.trading_clock import as_decimal

__all__ = ["RETRY", "UNKNOWN_AT_MOST", "OwnOrder", "OwnOrders", "VenueReads"]

#: How long a run reads for a result that is not known. Then the quantity is shown as unknown.
UNKNOWN_AT_MOST: Final = timedelta(seconds=90)
#: A venue that could not be read now, and may be at the next look.
RETRY: Final = (RateLimited, VenueUnavailable)
_MAX_PAGES: Final = 1000
#: An order in one of these states can trade no more.
_FINAL: Final = frozenset(
    {OrderStatus.FILLED, OrderStatus.CANCELED, OrderStatus.REJECTED, OrderStatus.EXPIRED}
)


class VenueReads(Protocol):
    """What the connector service offers to read the own orders."""

    async def open_orders(self, target: str) -> list[dict[str, Any]]: ...

    async def fills(self, target: str, cursor: str | None = None) -> dict[str, Any]: ...

    async def find_order(self, target: str, client_order_id: str) -> dict[str, Any] | None: ...

    def finds_orders(self, target: str, *, unanswered: bool = False) -> bool: ...


def status_of(value: Any) -> OrderStatus:
    """A status word, ``UNKNOWN`` for one that nobody knows."""
    try:
        return OrderStatus(str(value))
    except ValueError:
        return OrderStatus.UNKNOWN


@dataclass
class OwnOrder:
    """One order of the run. ``state`` is the one that the hard rules count by."""

    index: int
    client_order_id: str
    qty: Decimal
    price: Decimal
    value_price: Decimal | None
    cross: bool
    last: bool
    sent_at: datetime
    state: OrderState = "unknown"
    #: The venue has said that it has the order.
    known: bool = False
    #: The order can trade no more: its cancel was confirmed, or its answer was a final state.
    over: bool = False
    #: That much of it was filled by this time, which is when vth learnt it or later, whatever the
    #: list of fills shows: said by the answer of its send, by the read that settled it, or by a
    #: row of an earlier attempt.
    dated: Fill | None = None
    #: A cancel of this attempt may have reached the venue, so no other one goes out.
    cancelled: bool = False
    #: It is from an earlier attempt, and nothing was sent about it since then.
    earlier: datetime | None = None
    #: Since when its result is not known; ``None`` while it is open or settled.
    since: datetime | None = None
    #: All that is known to be filled; the part that ``fills`` does not have has no known time.
    told: Decimal = Decimal(0)
    fills: dict[str, Fill] = field(default_factory=dict)
    #: Why the venue refused it after it was taken, in its own words.
    refused: str | None = None
    #: It left this computer, or may have. Without that it is no order of the venue at all.
    handed: bool = True
    #: The state that an earlier attempt read at its end.
    ended_as: str | None = None

    @property
    def status(self) -> str | None:
        """The state of the order in the words of the venue; ``None`` when it never went out."""
        if not self.handed:
            return None
        if self.ended_as is not None:
            return self.ended_as
        if self.state == "unknown":
            return OrderStatus.UNKNOWN.value
        if self.filled >= self.qty:
            return OrderStatus.FILLED.value
        if self.state == "open":
            word = OrderStatus.PARTIALLY_FILLED if self.filled else OrderStatus.NEW
        else:
            word = OrderStatus.CANCELED if self.refused is None else OrderStatus.REJECTED
        return word.value

    @property
    def filled(self) -> Decimal:
        listed = as_decimal(sum((Fraction(fill.qty) for fill in self.fills.values()), Fraction(0)))
        return max(self.told, listed)

    @property
    def rest(self) -> Decimal:
        """What may still be filled."""
        return as_decimal(self.work().rest)

    def work(self) -> WorkOrder:
        """The order as the hard rules take it."""
        fills = tuple(self.fills.values())
        if self.dated is not None:
            # What the list does not show gets a time too. Without one it would count in every
            # later interval, and the list of an order that is settled may not be read again.
            listed = sum((Fraction(fill.qty) for fill in fills), Fraction(0))
            if (rest := Fraction(self.dated.qty) - listed) > 0:
                fills += (Fill(self.dated.at, as_decimal(rest)),)
        return WorkOrder(
            client_order_id=self.client_order_id,
            sent_at=self.sent_at,
            qty=self.qty,
            price=self.price,
            value_price=self.value_price,
            state=self.state,
            filled=self.told,
            fills=fills,
            cross=self.cross,
        )

    def had_filled(self, qty: Decimal, by: datetime) -> None:
        """``qty`` of it was filled by ``by``. A larger quantity moves all of it to the later time,
        so nothing counts earlier than it was filled."""
        if qty > (0 if self.dated is None else self.dated.qty):
            self.told, self.dated = max(self.told, qty), Fill(by, qty)

    def answered_filled(self, by: datetime) -> None:
        """Its send was answered as filled: all of it was filled, at ``by`` at the latest."""
        self.had_filled(self.qty, by)

    def settle(self, filled: Decimal | None = None) -> None:
        """Its final state is read, and ``filled`` of it was filled."""
        self.told = max(self.told, filled or Decimal(0))
        self.state, self.since = "settled", None

    def lose(self, at: datetime) -> None:
        """Nobody knows its result since ``at``; the first such moment counts."""
        self.state = "unknown"
        self.since = self.since or at


class OwnOrders:
    """The orders of one run, in the order in which they were made."""

    def __init__(self, service: VenueReads, account: str, clock: Callable[[], datetime]) -> None:
        self._service, self._account, self._clock = service, account, clock
        self.orders: list[OwnOrder] = []
        self._cursor: str | None = None

    def __getitem__(self, client_order_id: str) -> OwnOrder:
        return next(one for one in self.orders if one.client_order_id == client_order_id)

    @property
    def outstanding(self) -> list[OwnOrder]:
        """The orders whose result is not final."""
        return [one for one in self.orders if one.state != "settled"]

    @property
    def unknown(self) -> list[OwnOrder]:
        return [one for one in self.orders if one.state == "unknown"]

    @property
    def filled(self) -> Decimal:
        return as_decimal(sum((Fraction(one.filled) for one in self.orders), Fraction(0)))

    @property
    def rest(self) -> Decimal:
        """What the orders without a final result may still fill."""
        return as_decimal(sum((Fraction(one.rest) for one in self.orders), Fraction(0)))

    def too_long(self, at: datetime) -> list[OwnOrder]:
        """The orders whose result was not known for the whole of ``UNKNOWN_AT_MOST``."""
        return [
            one
            for one in self.unknown
            if one.since is not None and at - one.since >= UNKNOWN_AT_MOST
        ]

    async def read(self, at: datetime) -> None:
        """Read what became of the orders without a result; a read that fails is raised and
        changes nothing that was known."""
        rows = {
            str(row.get("client_order_id")): row
            for row in await self._service.open_orders(self._account)
        }
        await self._read_fills()
        finds = self._service.finds_orders(self._account)
        waited = self.outstanding
        for one in waited:
            row = rows.get(one.client_order_id)
            if one.filled >= one.qty:
                one.settle()
            elif row is not None:
                self._listed(one, row, at)
            elif finds:
                await self._look_up(one, at)
            elif one.over or _gone(one, at):
                one.settle()
            else:
                one.lose(at)
        # Without a time what is filled of an order that is over would count in every later
        # interval, and the run could send nothing more while there is time (EXP-R22).
        by = self._clock()
        for one in waited:
            if one.state == "settled":
                one.had_filled(one.told, by)

    def _listed(self, one: OwnOrder, row: Mapping[str, Any], at: datetime) -> None:
        """The venue lists it as open. After a cancel that is no answer: it may be on its way."""
        one.known = True
        one.told = max(one.told, _amount(row.get("filled_qty")))
        if one.cancelled or one.over or status_of(row.get("status")) is OrderStatus.UNKNOWN:
            one.lose(at)
        else:
            one.state, one.since = "open", None

    async def _look_up(self, one: OwnOrder, at: datetime) -> None:
        """Ask the venue for one order. An order that the venue has not acknowledged is asked for
        by a connector that goes by the client id, by another one only once it can no longer be on
        its way: it could show an equal order of somebody else."""
        sure = one.known or self._service.finds_orders(self._account, unanswered=True)
        if not sure and at - one.sent_at < UNKNOWN_AT_MOST:
            one.lose(at)
            return
        try:
            found = await self._service.find_order(self._account, one.client_order_id)
        except ConnectorError:
            one.lose(at)  # no answer is no result; the next look asks again
            return
        status = None if found is None else status_of(found.get("status"))
        if found is None or status is None or status is OrderStatus.UNKNOWN:
            one.lose(at)
            return
        filled = _amount(found.get("filled_qty"))
        if status in _FINAL:
            if status is OrderStatus.REJECTED:
                one.refused = str(found.get("reject_reason") or "the venue gave no reason")
            one.known = True
            one.settle(one.qty if status is OrderStatus.FILLED else filled)
        else:
            self._listed(one, found, at)

    async def _read_fills(self) -> None:
        """Every fill after the last one that was read."""
        cursor = self._cursor
        own = {one.client_order_id: one for one in self.orders}
        for _ in range(_MAX_PAGES):
            page = await self._service.fills(self._account, cursor)
            rows = page.get("fills") or []
            for row in rows:
                one = own.get(str(row.get("client_order_id")))
                if one is not None:
                    at = datetime.fromisoformat(str(row["at"])).astimezone(UTC)
                    fill = Fill(max(at, one.sent_at), _amount(row["qty"]))
                    one.fills.setdefault(str(row.get("fill_id")), fill)
            after = page.get("cursor")
            if not rows or after is None or after == cursor:
                break
            cursor = str(after)
        self._cursor = cursor


def _gone(one: OwnOrder, at: datetime) -> bool:
    """Whether an order that is not listed is over although its cancel has no answer."""
    return one.known and one.earlier is not None and at - one.earlier >= UNKNOWN_AT_MOST


def _amount(value: Any) -> Decimal:
    return Decimal(str(value or 0))
