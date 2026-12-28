"""The rule of FINAL-61 on the real code: a fill is booked once, whatever id it is read under.

``LIV-R24`` (Spec 33 sections 5.3 and 5.7): a venue may know an order by a shorter id than the core
does. A process that knows the order reads its fills under the core's id, one that does not under the
venue's. Whoever reads, in whatever order, the fill journal has each fill once and misses none.

The journal is the real one, with the rules it has for each connector id. The connectors are stand-ins
that shorten an id as their venues do. Only ``_ask``, the call that would reach the venue, answers from
a list of trades: it repeats rows and turns pages round as the case says.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Coroutine
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from python.venue_double import CLASSES as DOUBLES

from logic.every import Drawn, drawn, every
from vector_trading.connectors import fill_journal
from vector_trading.connectors.fill_journal import FillJournal
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    FillsPage,
    OrderRequest,
    OrderType,
    Side,
)

NOW = datetime(2026, 12, 20, 9, tzinfo=UTC)
CLASSES: dict[str, Any] = {
    name: DOUBLES[name] for name in ("binance-demo", "okx-sandbox", "bybit-sandbox")
}
#: What another program calls its orders. The first looks like an id that was shortened.
FOREIGN = ("MFRGGZDFMZTWQ2LKNNWG23TPOBYXE43U", "web-7f31", "")
QTYS = ("0.001", "0.00100000", "12.5", "3", "0.123456789012345678")
PRICES = ("60000.10", "0.00000001", "25040", "1E+3")


class Order(NamedTuple):
    """``core_id`` is ``None`` for an order of another program, which sent it as ``venue_id``."""

    core_id: str | None
    venue_id: str


class Trade(NamedTuple):
    order: int
    qty: str
    price: str
    after: int  # milliseconds after the trade before it


class Read(NamedTuple):
    """One read: how many trades there are by then, by which process, and from where."""

    trades: int
    new_process: bool
    told: bool  # the process knows the orders of this home
    start: int  # the cursor of the read that many reads ago; 0 is the first page of all
    twice: bool = False  # the venue lists its rows twice
    turned: bool = False  # and the other way round


class Case(NamedTuple):
    connector: str
    page: int
    orders: tuple[Order, ...]
    trades: tuple[Trade, ...]
    reads: tuple[Read, ...]


def an_order(connector: str, number: int, length: int) -> Order:
    """An order of this home whose id has ``length`` characters."""
    start = f"{connector}-main-{1796774400 + number}-"
    core_id = start + "BTCUSDT-0123456789"[-(length - len(start)) :]
    assert len(core_id) == length
    return Order(core_id, sent_as(connector, core_id))


def sent_as(connector: str, core_id: str) -> str:
    return str(CLASSES[connector].sent_as(core_id))


def a_case(draw: Drawn) -> Case:
    connector = draw.choice(tuple(CLASSES))
    orders = tuple(
        an_order(connector, number, draw.choice((36, 37, 38)))
        if draw.randint(0, 3)
        else Order(None, draw.choice(FOREIGN))
        for number in range(draw.randint(1, 3))
    )
    trades = tuple(
        Trade(
            draw.randint(0, len(orders) - 1),
            draw.choice(QTYS),
            draw.choice(PRICES),
            draw.choice((0, 0, 1, 1000)),
        )
        for _ in range(draw.randint(1, 4))
    )
    there, reads = 0, []
    for number in range(draw.randint(1, 4)):
        there = min(len(trades), there + draw.randint(0, 3))
        reads.append(
            Read(
                there,
                bool(draw.randint(0, 1)),
                bool(draw.randint(0, 2)),
                draw.randint(0, number),
                not draw.randint(0, 2),
                bool(draw.randint(0, 1)),
            )
        )
    return Case(connector, draw.randint(1, 3), orders, trades, tuple(reads))


class Shop:
    """The trades of one account as its venue lists them, and a connector in front."""

    def __init__(self, case: Case) -> None:
        self.case = case
        self.there = 0
        self.read = case.reads[0]
        at, self.times = NOW - timedelta(hours=1), []
        for trade in case.trades:
            at += timedelta(milliseconds=trade.after)
            self.times.append(at)

    def connector(self) -> Any:
        case = self.case
        made = CLASSES[case.connector](
            ConnectorConfig(
                connector_id=case.connector,
                account="main",
                environment=Environment.SANDBOX,
                options={"fills_page_size": str(case.page)},
            ),
            clock=lambda: NOW,
        )
        made._mark_connected()
        made._mark_authenticated()
        made._ask = self.ask
        return made

    async def ask(self, method: str, path: str, body: Any = None, order: str = "") -> Any:
        assert (method, path) == ("GET", "/fills")
        after, size = int(body["after"]), int(body["size"])
        rows = [self.row(number) for number in range(self.there) if number + 1 > after][:size]
        rows = rows + rows if self.read.twice else rows
        return {"fills": rows[::-1] if self.read.turned else rows}

    def row(self, number: int) -> dict[str, Any]:
        trade = self.case.trades[number]
        return {
            "number": number + 1,
            "order": str(trade.order),
            "client_order_id": self.case.orders[trade.order].venue_id,
            "symbol": "BTCUSDT",
            "side": "BUY",
            "qty": trade.qty,
            "price": trade.price,
            "fee": "0.1",
            "at": self.times[number].isoformat(),
        }

    def fill_id(self, number: int) -> str:
        return f"BTCUSDT:{number + 1}"


def done(call: Coroutine[Any, Any, FillsPage]) -> FillsPage:
    """The page of a read that waits for nothing: ``Shop.ask`` answers at once."""
    try:
        call.send(None)
    except StopIteration as finished:
        return finished.value  # type: ignore[no-any-return]
    raise AssertionError("the read waited")


def given(orders: tuple[Order, ...]) -> dict[str, tuple[str, OrderRequest]]:
    """The orders of this home, as the service hands them to a connector."""
    return {
        order.core_id: (
            str(number),
            OrderRequest(order.core_id, "BTCUSDT", Side.BUY, OrderType.MARKET, Decimal(1)),
        )
        for number, order in enumerate(orders)
        if order.core_id is not None
    }


def named(case: Case, number: int, told: bool) -> str:
    """The id that a read must give the trade ``number``."""
    order = case.orders[case.trades[number].order]
    if order.core_id is not None and told:
        return order.core_id
    return order.venue_id or str(case.trades[number].order)


LONG, SHORT = an_order("binance-demo", 0, 38), an_order("okx-sandbox", 0, 36)
#: Memory in place of a disk: the files of a case are gone at its end.
MEMORY = "/dev/shm" if os.path.isdir("/dev/shm") else None  # noqa: S108 - a random folder in it
TWO = (Trade(0, "0.001", "60000.10", 0), Trade(0, "0.002", "60000.20", 0))


@every(
    drawn(a_case),
    # Read by a process that does not know the order, then by one that does.
    Case("binance-demo", 3, (LONG,), TWO, (Read(2, True, False, 0), Read(2, True, True, 0))),
    Case("okx-sandbox", 3, (SHORT,), TWO, (Read(2, True, False, 0), Read(2, True, True, 0))),
    # And the other way round, one fill on each page.
    Case(
        "binance-demo",
        1,
        (LONG,),
        TWO,
        (Read(1, True, True, 0), Read(2, True, False, 1), Read(2, False, False, 0)),
    ),
)
def test_liv_r24_a_fill_is_booked_once_whatever_id_it_is_read_under(case: Case) -> None:
    with tempfile.TemporaryDirectory(dir=MEMORY) as home, pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda descriptor: None)  # no power cut is part of the rule
        shop = Shop(case)
        journal = FillJournal.for_account(Path(home), case.connector, "main")
        cursors: list[str | None] = []
        known: Any = None
        told = False
        first_name: dict[str, str] = {}

        def read(cursor: str | None, at: int) -> FillsPage:
            page = done(known.fills_since(cursor))
            journal.record_locked(cursor, page, NOW + timedelta(seconds=at))
            numbers = {shop.fill_id(n): n for n in range(shop.there)}
            assert len({fill.fill_id for fill in page.fills}) == len(page.fills)
            for fill in page.fills:
                number = numbers[fill.fill_id]
                trade = case.trades[number]
                assert fill.client_order_id == named(case, number, told)
                assert (fill.qty, fill.price) == (Decimal(trade.qty), Decimal(trade.price))
                first_name.setdefault(fill.fill_id, fill.client_order_id)
            return page

        def booked() -> list[dict[str, Any]]:
            """The journal: one line for each fill ever read, under the id of its first read."""
            rows, unreadable = journal.read()
            assert {row["fill_id"]: row["client_order_id"] for row in rows} == first_name
            assert unreadable == 0
            assert len(journal.path.read_bytes().splitlines()) == len(first_name)
            return rows

        for at, step in enumerate(case.reads):
            shop.there, shop.read = step.trades, step
            if known is None or step.new_process:
                known, told = shop.connector(), False
                fill_journal._TAILS.clear()  # what the earlier process had read of the journal
            if step.told:
                known.remember_orders(given(case.orders))
                told = True
            cursor = cursors[-step.start] if step.start else None
            cursors.append(read(cursor, at).cursor)
            booked()

        # Whatever was read before: from the start to the end, every trade is there and once.
        cursor, at = None, len(case.reads)
        while (page := read(cursor, at)).fills:
            cursor, at = page.cursor, at + 1
        there = {shop.fill_id(n): Decimal(case.trades[n].qty) for n in range(shop.there)}
        assert {row["fill_id"]: Decimal(row["qty"]) for row in booked()} == there
