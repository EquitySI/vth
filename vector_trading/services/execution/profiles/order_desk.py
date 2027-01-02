"""The writes of one run at the venue, each with its journal row before it (Spec 44 section 13).

An order goes out through ``ConnectorService.submit`` and is taken back through ``cancel`` of the
same service, each at most once: an order has an id of its own, and after a cancel that may have
reached the venue no other one goes out for that order. Whether something may have reached the
venue says what the service wrote down before it sent (the send journal, the order audit) and never
the error. What cannot be read there counts as sent (``EXP-R10``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any, Final

from vector_trading.connectors.caller_limits import CallerLimits
from vector_trading.connectors.errors import ConnectorError, OrderRejected
from vector_trading.connectors.models import (
    OrderRequest,
    OrderStatus,
    OrderType,
    Quote,
    TimeInForce,
)
from vector_trading.connectors.send_journal import NOT_PLACED, answered, stored_ack
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.execution.profile_journal import RunJournal, Started
from vector_trading.services.execution.profiles.own_orders import OwnOrder, OwnOrders, status_of
from vector_trading.services.execution.rules import value_price
from vector_trading.services.execution.step_check import Place
from vector_trading.services.execution.venue_forms import VenueForms

__all__ = ["OrderDesk", "rejected"]

_FINAL_ACKS: Final = frozenset({OrderStatus.CANCELED, OrderStatus.EXPIRED})
Gone = Callable[[], bool]


class OrderDesk:
    """Sends the orders of one run, takes them back, and tells what became of them."""

    def __init__(
        self,
        service: ConnectorService,
        clock: Callable[[], datetime],
        journal: RunJournal,
        started: Started,
        notify: Callable[[Mapping[str, Any]], None],
    ) -> None:
        self.account = started.asked.account
        self.own = OwnOrders(service, self.account, clock)
        self._service, self._clock, self._journal = service, clock, journal
        self._started, self._notify = started, notify
        self._forms = VenueForms(*service.order_forms(self.account))
        #: An order that takes what it can and never rests needs a result that can be looked up.
        self._finds = service.finds_orders(self.account)
        self._told: dict[str, tuple[Decimal, bool]] = {}

    def resume(self) -> None:
        """Take over the orders of the earlier attempts. Each may still be at the venue until its
        result is read, but one without a line in the send journal was never sent, and one that was
        refused for sure is not there."""
        at = self._clock()
        sent = self._service.send_journal(self.account).read()
        rows = self._service.audit(self.account).read()
        results = answered(rows)
        for one in self._journal.orders():
            self.own.orders.append(one)
            if one.state == "settled":
                self._told[one.client_order_id] = (one.filled, True)
            elif one.filled >= one.qty:
                one.settle()  # it was answered as filled, and no row has settled it yet
            elif one.client_order_id not in sent:
                self._not_sent(one, at, None, "the process ended before the order was sent")
            elif ack := stored_ack(rows, one.client_order_id):
                one.known = True
                # The process can have died before the row that keeps the answer.
                if status_of(ack.get("status")) is OrderStatus.FILLED:
                    one.answered_filled(at)
                    one.settle()
                else:
                    one.lose(at)
            elif one.client_order_id in results:
                one.ended_as = OrderStatus.REJECTED.value
                one.settle()
            else:
                one.lose(at)
        self.tell(at)

    # ------------------------------------------------------------------ an order

    async def place(
        self, step: Place, quote: Quote | None, limits: CallerLimits, gone: Gone, *, last: bool
    ) -> tuple[OwnOrder, ConnectorError | None]:
        """Hand one order over. The error is why it did not go out, or why nobody knows; then
        ``settled`` tells the one from the other."""
        asked, index, at = self._started.asked, len(self.own.orders), self._clock()
        cross_as = TimeInForce.IOC if self._finds else TimeInForce.GTC
        tif = self._forms.tif(cross_as if step.cross else TimeInForce.GTC) or TimeInForce.DAY
        one = OwnOrder(
            index=index,
            client_order_id=f"{self._started.parent_id}-{index:04d}",
            qty=step.qty,
            price=step.price,
            value_price=value_price(asked.side, asked.symbol, step.price, quote),
            cross=step.cross,
            last=last,
            sent_at=at,
            since=at,
        )
        request = OrderRequest(
            client_order_id=one.client_order_id,
            symbol=asked.symbol,
            side=asked.side,
            type=OrderType.LIMIT,
            qty=step.qty,
            limit_price=step.price,
            tif=tif,
            note=f"exec:{self._started.parent_id}",
        )
        self._notify(self._journal.order(one, tif.value))
        self.own.orders.append(one)
        try:
            result = await self._service.submit(
                self.account, request, dry_run=False, abandoned=gone, limits=limits
            )
        except ConnectorError as error:
            at = self._clock()
            if not self._may_be_sent(one):
                self._not_sent(one, at, error.code, str(error))
            elif error.code in NOT_PLACED:
                one.refused = str(error)
                one.settle()
                self.tell(at)
            return one, error
        return one, self._answered(one, result)

    def _answered(self, one: OwnOrder, result: Mapping[str, Any]) -> ConnectorError | None:
        """The answer of the venue. A rejection is a result, and so is an answer that says filled,
        for the whole quantity. Else what was filled is read."""
        at, status = self._clock(), status_of(result["ack"].get("status"))
        price = result["risk"].get("price")
        if price is not None:
            one.value_price = Decimal(str(price))
        one.known = status is not OrderStatus.UNKNOWN
        if status is OrderStatus.REJECTED:
            one.refused = "; ".join(result["ack"].get("warnings") or ("it gave no reason",))
            one.settle()
        elif status is OrderStatus.FILLED:
            one.answered_filled(at)
            one.settle()
        elif status in _FINAL_ACKS:
            one.over = True
            one.lose(at)
        elif one.known:
            one.state, one.since = "open", None
        self.write(
            "profile_sent",
            at,
            client_order_id=one.client_order_id,
            order_status=status.value,
            value_price=None if one.value_price is None else str(one.value_price),
        )
        self.tell(at)
        return None if one.refused is None else rejected(one, one.refused)

    def _may_be_sent(self, one: OwnOrder) -> bool:
        try:
            return one.client_order_id in self._service.send_journal(self.account).read()
        except (ConnectorError, OSError):
            return True

    def _not_sent(self, one: OwnOrder, at: datetime, code: str | None, why: str) -> None:
        """It never left this computer, so it is not the last order either."""
        one.last = one.handed = False
        one.settle()
        self._told[one.client_order_id] = (one.filled, True)
        self.write(
            "profile_not_sent", at, client_order_id=one.client_order_id, code=code, message=why
        )

    # ------------------------------------------------------------------ a cancel

    async def take_back(self, one: OwnOrder, gone: Gone) -> ConnectorError | None:
        """Cancel one open order, unless a cancel of it may be at the venue already. What it
        filled is not known before the next read, whatever the answer says."""
        if one.cancelled or one.state != "open":
            return None
        self.write("profile_take_back", self._clock(), client_order_id=one.client_order_id)
        try:
            await self._service.cancel(self.account, one.client_order_id, abandoned=gone)
        except ConnectorError as error:
            if self._cancel_may_be_sent(one):
                one.cancelled = True
                one.lose(self._clock())
            return error
        at = self._clock()
        one.cancelled = one.over = True
        one.lose(at)
        self.write("profile_taken_back", at, client_order_id=one.client_order_id)
        return None

    def _cancel_may_be_sent(self, one: OwnOrder) -> bool:
        """What the order audit says about the last cancel of this order."""
        try:
            rows = self._service.audit(self.account).read()
        except (ConnectorError, OSError):
            return True
        for row in reversed(rows):
            if row.get("action") == "cancel" and row.get("client_order_id") == one.client_order_id:
                return row.get("sent") is not False
        return True

    # ------------------------------------------------------------------ what is told

    def tell(self, at: datetime) -> None:
        """A row for each order whose fills or final state are new."""
        for one in self.own.orders:
            now = (one.filled, one.state == "settled")
            if now == self._told.get(one.client_order_id, (Decimal(0), False)):
                continue
            self._told[one.client_order_id] = now
            self.write(
                "profile_settled" if now[1] else "profile_filled",
                at,
                client_order_id=one.client_order_id,
                qty=str(one.qty),
                filled_qty=str(one.filled),
                order_status=one.status,
            )

    def write(self, row: str, at: datetime, **fields: Any) -> None:
        """One journal row; it is on the disk when this returns."""
        self._notify(self._journal.write(row, at, **fields))


def rejected(one: OwnOrder, why: str) -> OrderRejected:
    """What a run stops with when the venue refused an order."""
    return OrderRejected(f"the venue rejected order '{one.client_order_id}': {why}")
