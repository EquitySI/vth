"""An order keeps the core's id when its venue got a shorter one (Spec 33 sections 5.3 and 5.7).

A ``vth live run`` id has 38 characters on ``binance-demo:main``. Binance takes 36, OKX 32 letters and
digits, Bybit 36: each gets a shorter id. Every read here is asked in the process that sent the order
and in a new one, after each change of the order. The connectors and the service are the real ones
over the repository's venue mocks; the last tests run ``vth`` itself. No test opens a socket.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import subprocess
import sys
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest

from vector_trading.connectors.errors import (
    ConnectorConfigError,
    ConnectorError,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues.binance import testing as binance
from vector_trading.connectors.venues.binance.demo import BinanceDemo
from vector_trading.connectors.venues.binance.sandbox import BinanceSandbox
from vector_trading.connectors.venues.binance.wire import venue_client_order_id as binance_id
from vector_trading.connectors.venues.bybit import testing as bybit
from vector_trading.connectors.venues.bybit.links import order_link_id
from vector_trading.connectors.venues.bybit.sandbox import BybitSandbox
from vector_trading.connectors.venues.okx import testing as okx
from vector_trading.connectors.venues.okx.sandbox import OkxSandbox
from vector_trading.connectors.venues.okx.wire import venue_client_order_id as okx_id

REPO = Path(__file__).resolve().parents[2]
CLASSES: dict[str, Any] = {
    "binance-demo": BinanceDemo,
    "binance-sandbox": BinanceSandbox,
    "okx-sandbox": OkxSandbox,
    "bybit-sandbox": BybitSandbox,
}
VENUES = tuple(CLASSES)
#: The venues whose id of an order does not hold the core's.
SHORTENS = ("binance-demo", "binance-sandbox", "okx-sandbox")
FILL_PATHS = ("/api/v3/myTrades", "/api/v5/trade/fills-history", "/v5/execution/list")


def sync(func: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        asyncio.run(func(*args, **kwargs))  # type: ignore[arg-type]

    return wrapper


def core_id(connector: str, length: int = 38, number: int = 0) -> str:
    """An id of ``length`` characters as ``vth live run`` makes them."""
    start = f"{connector}-main-{1796774400 + 3600 * number}-"
    made = start + "0BTCUSDT-1"[-(length - len(start)) :]
    assert len(made) == length
    return made


def sent_as(connector: str, order_id: str) -> str:
    """The id that the venue gets for ``order_id``."""
    if connector.startswith("binance"):
        return binance_id(order_id)
    if connector.startswith("okx"):
        return okx_id(order_id)
    link = order_link_id(connector, order_id)
    assert link is not None
    return link


class Desk:
    """One account on its venue's stand-in. Each ``service`` is a process of its own: only the home
    and the venue are shared."""

    def __init__(self, home: Path, connector: str, page: int = 100) -> None:
        self.home, self.connector, self.key = home, connector, f"{connector}:main"
        self.kind = connector.split("-")[0]
        self.page = page
        keys = {"api_key", "api_secret"}
        made: Any = {"binance": binance, "okx": okx, "bybit": bybit}[self.kind]
        self.fields = {name: getattr(made, name.upper()) for name in keys}
        if self.kind == "okx":
            self.fields["passphrase"] = okx.PASSPHRASE
        self.mock: Any = {
            "binance": binance.BinanceMock,
            "okx": okx.OkxMock,
            "bybit": bybit.BybitMock,
        }[self.kind]()
        if self.kind == "binance":
            held = [{"asset": coin, "free": "9", "locked": "0"} for coin in ("BTC", "USDT")]
            self.mock.account_body = {**self.mock.account_body, "balances": held}
        self.symbol = "BTC-USDT" if self.kind == "okx" else "BTCUSDT"
        self.paths: list[str] = []
        #: Changes the rows of the next answers that list fills.
        self.listed: Callable[[list[Any]], list[Any]] = lambda rows: rows
        self.lost = False  # an order that is taken, and the answer lost

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(f"{request.method} {request.url.path}")
        answer: httpx.Response = self.mock.handler(request)
        if self.lost and request.method == "POST":
            raise httpx.ReadTimeout("no answer")
        if request.url.path not in FILL_PATHS or answer.status_code != 200:
            return answer
        body = answer.json()
        if self.kind == "binance":
            body = self.listed(body)
        elif self.kind == "okx":
            body["data"] = self.listed(body["data"])
        else:
            body["result"]["list"] = self.listed(body["result"]["list"])
        return httpx.Response(200, json=body)

    def service(self) -> ConnectorService:
        desk, real = self, CLASSES[self.connector]

        class Mocked(real):  # type: ignore[misc, valid-type]
            def __init__(self, config: Any, **kwargs: Any) -> None:
                kwargs["http"] = httpx.AsyncClient(transport=httpx.MockTransport(desk.handle))
                super().__init__(config, **kwargs)
                self._page_size = desk.page

        return ConnectorService(
            self.home,
            clock=self.mock.client_clock,
            connectors={self.connector: Mocked},
            order_proof=lambda connector_id, cls: None,
        )

    def connector_alone(self) -> Any:
        config = ConnectorConfig(self.connector, "main", Environment.SANDBOX, fields=self.fields)
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
        return CLASSES[self.connector](config, http=http, clock=self.mock.client_clock)

    async def ready(self) -> ConnectorService:
        """The process that sends the orders, signed in and enabled."""
        service = self.service()
        service.add_account(self.key, fields=self.fields)
        await service.auth(self.key)
        service.enable_live(self.key, max_order_value="100000", caps_currency="USDT")
        return service

    def order(self, order_id: str, qty: str = "0.005") -> dict[str, str]:
        return {
            "client_order_id": order_id,
            "symbol": self.symbol,
            "side": "BUY",
            "type": "LIMIT",
            "qty": qty,
            "limit_price": "50000",
        }

    async def submit(self, service: ConnectorService, order_id: str) -> None:
        await service.submit(self.key, self.order(order_id), dry_run=False)

    # -- the venue's side --

    def row(self, venue_id: str) -> dict[str, Any]:
        """The venue's own order ``venue_id``."""
        name = {"binance": "clientOrderId", "okx": "clOrdId", "bybit": "orderLinkId"}[self.kind]
        found: list[dict[str, Any]] = [
            row for row in self.mock._orders.values() if row[name] == venue_id
        ]
        (row,) = found
        return row

    def foreign(self, venue_id: str) -> str:
        """An open order that another program sent as ``venue_id``; the venue's number of it."""
        if self.kind == "okx":
            return str(self.mock.add_order(clOrdId=venue_id, sz="0.005"))
        if self.kind == "bybit":
            return str(self.mock.add_order(orderLinkId=venue_id, qty="0.005"))
        return str(
            self.mock.add_order(
                symbol="BTCUSDT",
                clientOrderId=venue_id,
                side="BUY",
                type="LIMIT",
                timeInForce="GTC",
                price="50000",
                origQty="0.005",
                executedQty="0",
                cummulativeQuoteQty="0",
                status="NEW",
                time=self.mock.server_ms,
                updateTime=self.mock.server_ms,
            )
        )

    def fill(self, venue_id: str, qty: str, price: str = "50000") -> None:
        """The venue fills ``qty`` of its order ``venue_id``."""
        row, at = self.row(venue_id), Decimal(price)
        size = {"binance": "origQty", "okx": "sz", "bybit": "qty"}[self.kind]
        so_far = {"binance": "executedQty", "okx": "accFillSz", "bybit": "cumExecQty"}[self.kind]
        part = {**row, size: qty}
        done = Decimal(str(row[so_far])) + Decimal(qty)
        whole = done == Decimal(row[size])
        row[so_far] = str(done)
        if self.kind == "binance":
            self.mock._trade(part, at)
            row["cummulativeQuoteQty"] = str(done * at)
            row["status"] = "FILLED" if whole else "PARTIALLY_FILLED"
        elif self.kind == "okx":
            self.mock._add_fill(part, at)
            row["avgPx"], row["state"] = price, "filled" if whole else "partially_filled"
        else:
            self.mock._execute(part, at)
            row["avgPrice"] = price
            row["orderStatus"] = "Filled" if whole else "PartiallyFilled"

    # -- what this home shows --

    async def open_ids(self, service: ConnectorService) -> list[tuple[str, str]]:
        rows = await service.open_orders(self.key)
        return [
            (row["client_order_id"], f"{Decimal(row['filled_qty']).normalize():f}") for row in rows
        ]

    async def all_fills(self, service: ConnectorService) -> list[tuple[str, str]]:
        """Every fill from the oldest, page by page: the order's id and the quantity."""
        found: list[tuple[str, str]] = []
        cursor = None
        while (page := await service.fills(self.key, cursor))["fills"]:
            found += [(fill["client_order_id"], fill["qty"]) for fill in page["fills"]]
            cursor = page["cursor"]
        return found

    def booked(self) -> list[tuple[str, str]]:
        """The lines of the fill journal, as they are on disk."""
        path = self.home / "connectors" / f"{self.stem()}.fills.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
        assert len({row["fill_id"] for row in rows}) == len(rows), "a fill is booked twice"
        return [(row["client_order_id"], row["qty"]) for row in rows]

    def stem(self) -> str:
        path = ConnectorService(self.home).fill_journal(self.key).path
        return path.name.removesuffix(".fills.jsonl")


def orders_page(audit: list[dict[str, Any]], fills: list[dict[str, Any]]) -> dict[str, Any]:
    """What the Orders page shows of each sent order that is not open: it joins the audit rows with
    the fills of ``connectors fills`` by the client order id."""
    shown = {}
    for row in audit:
        if row["action"] == "submit" and row["sent"] and row.get("request"):
            mine = [fill for fill in fills if fill["client_order_id"] == row["client_order_id"]]
            prices = {fill["price"] for fill in mine}
            shown[row["client_order_id"]] = (
                sum((Decimal(fill["qty"]) for fill in mine), Decimal(0)),
                prices.pop() if len(prices) == 1 else None,
            )
    return shown


# -- the id, after every change of the order --------------------------------------------------------


@pytest.mark.parametrize("length", [36, 37, 38])
@pytest.mark.parametrize("connector", VENUES)
@sync
async def test_an_order_keeps_its_id_in_every_process(
    tmp_path: Path, connector: str, length: int
) -> None:
    """After the send, each partial fill and the last one: the sender, a process that has read
    before and a new one give the same answers, and give them again."""
    desk = Desk(tmp_path, connector, page=1)
    sender = await desk.ready()
    mine, venue_id = core_id(connector, length), sent_as(connector, core_id(connector, length))
    await desk.submit(sender, mine)
    assert desk.row(venue_id)
    other = desk.service()

    async def everywhere(filled: str, fills: list[str]) -> None:
        still_open = [] if filled == "0.005" else [mine]
        named = [(mine, qty) for qty in fills]
        for service in (sender, other, desk.service(), other):
            rows = await service.open_orders(desk.key)
            assert [row["client_order_id"] for row in rows] == still_open
            assert [Decimal(row["filled_qty"]) for row in rows] == [Decimal(filled)] * len(rows)
            assert await desk.all_fills(service) == named
            if desk.kind == "binance":
                state = await service.find_order(desk.key, mine)
                assert state is not None and state["client_order_id"] == mine
                assert Decimal(state["filled_qty"]) == Decimal(filled)
            assert desk.booked() == named

    await everywhere("0", [])
    desk.fill(venue_id, "0.001")
    await everywhere("0.001", ["0.001"])
    desk.fill(venue_id, "0.001")  # an equal amount is another fill, not the same one
    await everywhere("0.002", ["0.001", "0.001"])
    desk.fill(venue_id, "0.003")
    await everywhere("0.005", ["0.001", "0.001", "0.003"])


def test_the_id_that_is_sent_stays_as_it_was() -> None:
    """Binance gets an id of 36 characters as it is, and the longer ones as before."""
    ids = [core_id("binance-demo", length) for length in (36, 37, 38)]
    assert [binance_id(order_id) for order_id in ids] == [
        ids[0],
        "R4Y6QJ7XKVUZV5WE733AW7RMENPHDWDI",
        "S7AP7WVYR4HKV7DCZGIUWGAT5RPRBOZ3",
    ]


@pytest.mark.parametrize("connector", VENUES)
@sync
async def test_a_connector_without_the_service_knows_its_own_orders(
    tmp_path: Path, connector: str
) -> None:
    desk = Desk(tmp_path, connector)
    mine = core_id(connector)
    made = desk.connector_alone()
    await made.connect()
    await made.auth(desk.fields)
    asked: dict[str, Any] = {**desk.order(mine), "side": Side.BUY, "type": OrderType.LIMIT}
    asked |= {name: Decimal(desk.order(mine)[name]) for name in ("qty", "limit_price")}
    await made.submit(OrderRequest(**asked))
    desk.fill(sent_as(connector, mine), "0.001")
    assert [state.client_order_id for state in await made.open_orders()] == [mine]
    assert [fill.client_order_id for fill in (await made.fills_since(None)).fills] == [mine]


@pytest.mark.parametrize("connector", VENUES)
@sync
async def test_a_new_process_cancels_the_rest_of_an_order(tmp_path: Path, connector: str) -> None:
    desk = Desk(tmp_path, connector)
    mine = core_id(connector)
    await desk.submit(await desk.ready(), mine)
    desk.fill(sent_as(connector, mine), "0.002")
    await desk.service().cancel(desk.key, mine)
    for service in (desk.service(), desk.service()):
        assert await desk.open_ids(service) == []
        assert await desk.all_fills(service) == [(mine, "0.002")]
    assert desk.booked() == [(mine, "0.002")]


@pytest.mark.parametrize("connector", VENUES)
@sync
async def test_the_cursor_of_an_earlier_read_goes_on(tmp_path: Path, connector: str) -> None:
    """Also a cursor from before the change, when a new process did not know its orders."""
    desk = Desk(tmp_path, connector)
    mine = core_id(connector)
    await desk.submit(await desk.ready(), mine)
    desk.fill(sent_as(connector, mine), "0.001")
    with pytest.MonkeyPatch.context() as before:
        before.setattr(ConnectorService, "_remember_orders", lambda *given: None)
        cursor = (await desk.service().fills(desk.key))["cursor"]
    for _ in range(2):  # nothing after it
        page = await desk.service().fills(desk.key, cursor)
        assert (page["fills"], page["cursor"]) == ([], cursor)
    desk.fill(sent_as(connector, mine), "0.002")
    for _ in range(2):  # the same question again
        page = await desk.service().fills(desk.key, cursor)
        assert [(fill["client_order_id"], fill["qty"]) for fill in page["fills"]] == [
            (mine, "0.002")
        ]
    assert [qty for _, qty in desk.booked()] == ["0.001", "0.002"]


@pytest.mark.parametrize("connector", SHORTENS)
@sync
async def test_an_order_without_an_answer_has_its_name(tmp_path: Path, connector: str) -> None:
    """Only the send journal has it: the answer was lost, or the sender is still waiting for it."""
    desk = Desk(tmp_path, connector)
    sender, mine = await desk.ready(), core_id(connector)
    desk.lost = True
    with pytest.raises(UnknownOrderState):
        await desk.submit(sender, mine)
    desk.lost = False
    desk.fill(sent_as(connector, mine), "0.001")
    (desk.home / "connectors" / f"{desk.stem()}.orders.jsonl").unlink()  # no audit row yet
    new = desk.service()
    assert await desk.open_ids(new) == [(mine, "0.001")]
    assert await desk.all_fills(new) == [(mine, "0.001")]


# -- ids this home does not know --------------------------------------------------------------------


@pytest.mark.parametrize("connector", VENUES)
@sync
async def test_the_order_of_another_program_stays_as_the_venue_names_it(
    tmp_path: Path, connector: str
) -> None:
    """No fill is dropped, whatever the id: one of a web page, one that looks shortened, none."""
    desk = Desk(tmp_path, connector)
    sender, mine = await desk.ready(), core_id(connector)
    await desk.submit(sender, mine)
    looks_shortened = sent_as("binance-demo", "x" * 40)
    # OKX and Binance show an empty id for an order that was sent without one.
    numbers = [desk.foreign(name) for name in ("web7f31", looks_shortened, "")]
    names = ["web7f31", looks_shortened, numbers[2]]
    for name, qty in (("web7f31", "0.001"), (looks_shortened, "0.002"), ("", "0.003")):
        desk.fill(name, qty)
    desk.fill(sent_as(connector, mine), "0.004")
    expected = [*zip(names, ("0.001", "0.002", "0.003"), strict=True), (mine, "0.004")]
    for service in (sender, desk.service(), desk.service()):
        if desk.kind != "bybit":
            assert sorted(await desk.open_ids(service)) == sorted(expected)
        assert await desk.all_fills(service) == expected
    assert desk.booked() == expected


@pytest.mark.parametrize("shown", ["left out", None, "", " "])
@pytest.mark.parametrize("connector", SHORTENS)
@sync
async def test_an_old_order_that_lost_its_client_id_keeps_its_fill(
    tmp_path: Path, connector: str, shown: str | None
) -> None:
    """The order is over, so no list of open orders names it. Binance is asked for the order, OKX
    has the id in the fill itself: without one, the fill shows the venue's number of the order."""
    desk = Desk(tmp_path, connector)
    await desk.ready()
    number = desk.foreign("old")
    desk.fill("old", "0.005")
    name = "clientOrderId" if desk.kind == "binance" else "clOrdId"
    find = getattr(desk.mock, "_find", None)

    def without(row: dict[str, Any]) -> dict[str, Any]:
        rest = {key: value for key, value in row.items() if key != name}
        return rest if shown == "left out" else {**rest, name: shown}

    if find is None:
        desk.listed = lambda rows: [without(row) for row in rows]
    else:
        desk.mock._find = lambda params: without(find(params))
    for _ in range(2):
        desk.paths.clear()
        assert await desk.all_fills(desk.service()) == [(number, "0.005")]
        assert ("GET /api/v3/order" in desk.paths) == (desk.kind == "binance")
    assert desk.booked() == [(number, "0.005")]


@pytest.mark.parametrize("connector", ["binance-demo", "okx-sandbox"])
@pytest.mark.parametrize("turned", [False, True])
@sync
async def test_an_id_that_two_orders_share_is_shown_as_it_is(
    tmp_path: Path, connector: str, turned: bool, caplog: pytest.LogCaptureFixture
) -> None:
    """The second core id is the shortened id of the first. No answer of the venue tells which of
    the two an order is: neither is picked, its fill is kept, and the log says so."""
    desk = Desk(tmp_path, connector)
    long = core_id(connector)
    shared = sent_as(connector, long)
    sender = await desk.ready()
    await desk.submit(sender, long)
    journal = tmp_path / "connectors" / f"{desk.stem()}.sends.jsonl"
    line = json.loads(journal.read_text())
    other = {**line, "client_order_id": shared}
    other["request"] = {**line["request"], "client_order_id": shared}
    lines = [other, line] if turned else [line, other]
    journal.write_text("".join(json.dumps(row) + "\n" for row in lines))
    desk.fill(shared, "0.001")
    with caplog.at_level(logging.WARNING):
        for service in (desk.service(), sender, desk.service()):
            assert await desk.open_ids(service) == [(shared, "0.001")]
            assert await desk.all_fills(service) == [(shared, "0.001")]
    assert "two orders share one id at the venue" in caplog.text
    assert desk.booked() == [(shared, "0.001")]


# -- fills that are stored already ------------------------------------------------------------------


@pytest.mark.parametrize("connector", SHORTENS)
@sync
async def test_a_fill_stored_under_the_venues_id_is_not_booked_again(
    tmp_path: Path, connector: str
) -> None:
    """The files as an earlier release left them. The Orders page shows quantity and price, and the
    fill journal keeps its line, byte for byte."""
    desk = Desk(tmp_path, connector)
    mine = core_id(connector)
    short = sent_as(connector, mine)
    await desk.submit(await desk.ready(), mine)
    desk.fill(short, "0.002", "49999.5")
    desk.fill(short, "0.003", "49999.5")
    with pytest.MonkeyPatch.context() as before:
        before.setattr(ConnectorService, "_remember_orders", lambda *given: None)
        assert await desk.all_fills(desk.service()) == [(short, "0.002"), (short, "0.003")]
    stored = tmp_path / "connectors" / f"{desk.stem()}.fills.jsonl"
    earlier = stored.read_bytes()

    for service in (desk.service(), desk.service()):
        page = await service.fills(desk.key)
        shown = orders_page(service.audit(desk.key).read(), page["fills"])
        assert shown == {mine: (Decimal("0.005"), "49999.5")}
        assert stored.read_bytes() == earlier
    rows, unreadable = desk.service().fill_journal(desk.key).read()
    assert ([row["client_order_id"] for row in rows], unreadable) == ([short, short], 0)


@pytest.mark.parametrize("connector", SHORTENS)
@sync
async def test_the_files_of_an_older_home_are_read(tmp_path: Path, connector: str) -> None:
    """A home from before the send journal: an audit row without ``actor`` and one stored fill."""
    desk = Desk(tmp_path, connector)
    sender, mine = await desk.ready(), core_id(connector)
    short = sent_as(connector, mine)
    await desk.submit(sender, mine)
    desk.fill(short, "0.005", "49999.5")
    (fill,) = (await sender.fills(desk.key))["fills"]
    root, stem = tmp_path / "connectors", desk.stem()
    (row,) = [json.loads(line) for line in (root / f"{stem}.orders.jsonl").read_text().splitlines()]
    del row["actor"]
    (root / f"{stem}.orders.jsonl").write_text(json.dumps(row) + "\n")
    (root / f"{stem}.sends.jsonl").unlink()
    (root / f"{stem}.fills.state.json").unlink()
    line = {"v": 1, **fill, "client_order_id": short, "read_at": "2026-07-01T00:00:00.000Z"}
    text = json.dumps(line, separators=(",", ":")) + "\n"
    (root / f"{stem}.fills.jsonl").write_text(text)

    new = desk.service()
    page = await new.fills(desk.key)
    assert orders_page(new.audit(desk.key).read(), page["fills"]) == {
        mine: (Decimal("0.005"), "49999.5")
    }
    assert (root / f"{stem}.fills.jsonl").read_text() == text


# -- pages ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("page", [1, 2, 3])
@pytest.mark.parametrize("connector", VENUES)
@sync
async def test_pages_with_repeated_and_turned_rows_give_each_fill_once(
    tmp_path: Path, connector: str, page: int
) -> None:
    """Five fills at one moment, so pages end between fills of one time."""
    desk = Desk(tmp_path, connector, page=page)
    ids = [core_id(connector, 38, number) for number in range(2)]
    sender = await desk.ready()
    for order_id in ids:
        await desk.submit(sender, order_id)
    expected = []
    for number in range(5):
        expected.append((ids[number % 2], f"0.00{number % 2 + 1}"))
        desk.fill(sent_as(connector, expected[-1][0]), expected[-1][1])
    rows = venue_rows(desk)
    for row in rows:
        for name in {"time", "ts", "fillTime", "execTime"} & set(row):
            row[name] = rows[0][name]
    for listed in (
        lambda rows: rows,
        lambda rows: rows + rows,
        lambda rows: rows[::-1],
        lambda rows: rows[1:] + rows[:1] + rows,
    ):
        desk.listed = listed
        for service in (sender, desk.service()):
            assert await desk.all_fills(service) == expected
        assert desk.booked() == expected


def venue_rows(desk: Desk) -> list[dict[str, Any]]:
    """The fills as the venue keeps them."""
    rows: list[dict[str, Any]] = (
        desk.mock._trades["BTCUSDT"] if desk.kind == "binance" else desk.mock._fills
    )
    return rows


@sync
async def test_binance_does_not_give_a_trade_before_the_cursor_again(tmp_path: Path) -> None:
    desk = Desk(tmp_path, "binance-demo")
    mine = core_id("binance-demo")
    await desk.submit(await desk.ready(), mine)
    desk.fill(sent_as("binance-demo", mine), "0.001")
    first = await desk.service().fills(desk.key)
    desk.fill(sent_as("binance-demo", mine), "0.002")
    everything = list(venue_rows(desk))
    desk.listed = lambda rows: everything
    page = await desk.service().fills(desk.key, first["cursor"])
    assert [fill["qty"] for fill in page["fills"]] == ["0.002"]


@pytest.mark.parametrize("turned", [False, True])
@pytest.mark.parametrize("size", [1, 2, 3, 4])
@sync
async def test_binance_gives_the_trades_of_two_symbols_by_time(
    tmp_path: Path, size: int, turned: bool
) -> None:
    """Each symbol counts its trades by itself: the numbers of one say nothing about the time of the
    other. The order is time, then symbol, then number, on both sides of each cut."""
    desk = Desk(tmp_path, "binance-demo", page=size)
    held = [{"asset": coin, "free": "9", "locked": "0"} for coin in ("BTC", "ETH", "USDT")]
    desk.mock.account_body = {**desk.mock.account_body, "balances": held}
    await desk.ready()
    trades = [  # the order they are given in: symbol, number, milliseconds
        ("BTCUSDT", 900, 1),
        ("ETHUSDT", 5, 2),
        ("BTCUSDT", 901, 3),
        ("BTCUSDT", 902, 3),
        ("ETHUSDT", 6, 3),
        ("ETHUSDT", 7, 4),
    ]
    for symbol, number, at in trades:
        order = {"symbol": symbol, "orderId": number, "origQty": "0.001", "side": "BUY"}
        desk.mock._next_trade = number
        desk.mock._trade(order, Decimal("50000"))
        desk.mock._trades[symbol][-1]["time"] = desk.mock.server_ms + at
    if turned:
        desk.listed = lambda rows: rows[::-1]
    expected = [f"{symbol}:{number}" for symbol, number, _ in trades]
    cursor, found = None, []
    for start in range(0, len(expected), size):
        page = await desk.service().fills(desk.key, cursor)
        assert [fill["fill_id"] for fill in page["fills"]] == expected[start : start + size]
        found += [fill["fill_id"] for fill in page["fills"]]
        cursor = page["cursor"]
    assert found == expected
    assert (await desk.service().fills(desk.key, cursor))["fills"] == []
    rows, unreadable = desk.service().fill_journal(desk.key).read()
    assert sorted(row["fill_id"] for row in rows) == sorted(expected) and unreadable == 0
    assert len(desk.booked()) == len(expected)


# -- amounts ----------------------------------------------------------------------------------------

AMOUNTS = {
    "binance": ("qty", "price", "commission"),
    "okx": ("fillSz", "fillPx", "fee"),
    "bybit": ("execQty", "execPrice", "execFee"),
}


def with_amount(name: str, amount: str, rows: list[Any]) -> list[Any]:
    return [{**row, name: amount} for row in rows]


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "sNaN"])
@pytest.mark.parametrize("connector", ["binance-demo", "okx-sandbox", "bybit-sandbox"])
@sync
async def test_an_amount_that_is_no_number_is_never_booked(
    tmp_path: Path, connector: str, bad: str
) -> None:
    """The read stops with an error, and the fill comes once the venue gives its amount."""
    desk = Desk(tmp_path, connector)
    mine = core_id(connector)
    await desk.submit(await desk.ready(), mine)
    desk.fill(sent_as(connector, mine), "0.001")
    for name in AMOUNTS[desk.kind]:
        desk.listed = functools.partial(with_amount, name, bad)
        with pytest.raises(VenueUnavailable):
            await desk.service().fills(desk.key)
        assert desk.booked() == []
    desk.listed = lambda rows: rows
    assert await desk.all_fills(desk.service()) == [(mine, "0.001")]


@pytest.mark.parametrize("connector", VENUES)
@sync
async def test_amounts_are_kept_to_the_last_digit(tmp_path: Path, connector: str) -> None:
    desk = Desk(tmp_path, connector)
    mine = core_id(connector)
    await desk.submit(await desk.ready(), mine)
    desk.fill(sent_as(connector, mine), "0.001")
    qty, price, _ = AMOUNTS[desk.kind]
    exact = {qty: "0.000123456789012345678", price: "49999.123456789012345678901"}
    desk.listed = lambda rows: [{**row, **exact} for row in rows]
    (fill,) = (await desk.service().fills(desk.key))["fills"]
    (kept,), _ = desk.service().fill_journal(desk.key).read()
    for row in (fill, kept):
        assert (row["client_order_id"], row["qty"], row["price"]) == (mine, *exact.values())


# -- names are only names ---------------------------------------------------------------------------


@pytest.mark.parametrize("connector", SHORTENS)
@pytest.mark.parametrize("damaged", ["sends", "orders", "both"])
@sync
async def test_a_damaged_file_stops_no_read_and_no_cancel(
    tmp_path: Path, connector: str, damaged: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Either file still gives the name; without both the venue's id is shown and the log says why."""
    desk = Desk(tmp_path, connector)
    mine = core_id(connector)
    await desk.submit(await desk.ready(), mine)
    short = sent_as(connector, mine)
    desk.fill(short, "0.001")
    root, stem = tmp_path / "connectors", desk.stem()
    if damaged != "orders":
        (root / f"{stem}.sends.jsonl").write_bytes(b"\xff{not a line\n")
    if damaged != "sends":
        (root / f"{stem}.orders.jsonl").write_bytes(b"\xff{not a line\n")
    shown = short if damaged == "both" else mine
    new = desk.service()
    with caplog.at_level(logging.WARNING):
        assert await desk.open_ids(new) == [(shown, "0.001")]
        assert await desk.all_fills(new) == [(shown, "0.001")]
    if damaged != "orders":
        assert "the sent orders could not all be read" in caplog.text
        assert str(tmp_path) not in caplog.text
    await new.cancel(desk.key, mine)
    assert await desk.open_ids(desk.service()) == []


@sync
async def test_a_line_whose_order_is_not_known_gives_no_name(tmp_path: Path) -> None:
    """A line written back by hand holds the id alone; one with another id inside is not believed."""
    desk = Desk(tmp_path, "binance-demo")
    ids = [core_id("binance-demo", 38, number) for number in range(3)]
    sender = await desk.ready()
    for order_id in ids:
        await desk.submit(sender, order_id)
        desk.fill(sent_as("binance-demo", order_id), "0.001")
    root, stem = tmp_path / "connectors", desk.stem()
    (root / f"{stem}.orders.jsonl").unlink()
    path = root / f"{stem}.sends.jsonl"
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    lines[0]["request"] = None
    lines[1]["request"]["client_order_id"] = "another"
    path.write_text("".join(json.dumps(line) + "\n" for line in lines))
    names = [name for name, _ in await desk.all_fills(desk.service())]
    assert names == [sent_as("binance-demo", ids[0]), sent_as("binance-demo", ids[1]), ids[2]]


@pytest.mark.parametrize("connector", SHORTENS)
@sync
async def test_the_names_cost_no_request(tmp_path: Path, connector: str) -> None:
    """A new process asks the venue the same questions with the names as without them."""
    desk = Desk(tmp_path, connector)
    mine = core_id(connector)
    await desk.submit(await desk.ready(), mine)
    desk.fill(sent_as(connector, mine), "0.001")

    async def asked() -> list[str]:
        desk.paths.clear()
        service = desk.service()
        await service.open_orders(desk.key)
        await service.fills(desk.key)
        await desk.service().fills(desk.key)
        return list(desk.paths)

    with pytest.MonkeyPatch.context() as before:
        before.setattr(ConnectorService, "_remember_orders", lambda *given: None)
        without = await asked()
    assert await asked() == without


@pytest.mark.parametrize("connector", SHORTENS)
def test_a_connector_learns_names_and_nothing_else(connector: str) -> None:
    """A symbol of an old order is not asked for: that would be a new request."""
    made = CLASSES[connector](ConnectorConfig(connector, "main", Environment.SANDBOX))
    mine = core_id(connector)
    order = OrderRequest(mine, "BTCUSDT", Side.BUY, OrderType.MARKET, Decimal(1))
    made.remember_orders({mine: ("", order)})
    made.remember_orders({mine: ("7", order)})  # told again before each read
    assert made._core_id(sent_as(connector, mine)) == mine
    assert made._symbols_seen == set()


# -- the messages -----------------------------------------------------------------------------------


@sync
async def test_each_message_that_asks_for_a_cap_names_its_currency(tmp_path: Path) -> None:
    desk = Desk(tmp_path, "okx-sandbox")
    service = desk.service()
    service.add_account(desk.key, fields=desk.fields)
    await service.auth(desk.key)
    mine = core_id("okx-sandbox")
    wanted = f"vth connectors enable {desk.key} --max-order-value N --caps-currency C'"
    with pytest.raises(ConnectorConfigError, match="not enabled") as not_enabled:
        await desk.submit(service, mine)
    assert wanted in str(not_enabled.value)

    service.enable_live(desk.key, max_order_value="100000", caps_currency="USDT")
    document = service.store.load("okx-sandbox", "main")
    assert document is not None
    service._save(document, max_order_value=None)
    with pytest.raises(ConnectorConfigError, match="needs a cap") as no_cap:
        await desk.submit(service, mine)
    assert wanted in str(no_cap.value)

    service.enable_live(desk.key, max_order_value="100000", caps_currency="USDT")
    recheck = service._recheck_at_send

    def disabled_meanwhile(*args: Any, **kwargs: Any) -> Any:
        enabled = service.store.load("okx-sandbox", "main")
        assert enabled is not None
        service.store.save(replace(enabled, live_enabled=False))  # by another process
        return recheck(*args, **kwargs)

    service._recheck_at_send = disabled_meanwhile  # type: ignore[method-assign]
    with pytest.raises(ConnectorError, match="was disabled before order") as disabled:
        await desk.submit(service, mine)
    assert wanted in str(disabled.value)
    assert not [path for path in desk.paths if path.startswith("POST")]


# -- vth itself -------------------------------------------------------------------------------------

DEMO = "binance-demo:main"
ALPHA = '''"""A constant weight."""
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="steady", description="A constant weight", lookback=1)
def steady(df: DataFrame, weight: float = 0.1) -> Series:
    return (df["close"] > 0) * weight
'''
#: Python loads this module at the start of every ``vth`` process of the test: below ``httpx`` the
#: venue's mock answers in place of the network, and its orders and trades are in one shared file.
STAND_IN_VENUE = """
import json
import os
import time

import httpx


async def answer(self, request):
    from vector_trading.connectors.venues.binance.testing import BinanceMock

    mock = BinanceMock()
    if os.path.exists(@BOOK@):
        with open(@BOOK@, encoding="utf-8") as book:
            kept = json.load(book)
        mock._orders = {int(number): row for number, row in kept["orders"].items()}
        mock._trades = kept["trades"]
        mock._next_order, mock._next_trade = kept["next"]
    coins = ["USDT"] + (["BTC"] if mock._trades else [])
    held = [{"asset": coin, "free": "100000.0", "locked": "0.0"} for coin in coins]
    mock.account_body = {**mock.account_body, "balances": held}
    mock.server_ms = int(time.time() * 1000)
    answered = mock.handler(request)
    with open(@BOOK@, "w", encoding="utf-8") as book:
        following = [mock._next_order, mock._next_trade]
        json.dump({"orders": mock._orders, "trades": mock._trades, "next": following}, book)
    with open(@WIRE@, "a", encoding="utf-8") as wire:
        wire.write(f"{request.method} {request.url.host} {request.url.path}\\n")
    return answered


httpx.AsyncHTTPTransport.handle_async_request = answer
"""


class Person:
    """Somebody at a terminal: each ``vth`` is a process of its own on one home."""

    def __init__(self, folder: Path) -> None:
        self.home, self.wire, self.book = folder / "home", folder / "wire.txt", folder / "book.json"
        site = folder / "site"
        site.mkdir()
        text = STAND_IN_VENUE.replace("@BOOK@", repr(str(self.book)))
        (site / "sitecustomize.py").write_text(text.replace("@WIRE@", repr(str(self.wire))))
        self.paths = os.pathsep.join([str(site), str(REPO)])
        for name in ("data", "alphas"):
            (self.home / name).mkdir(parents=True)
        (self.home / "alphas" / "steady.py").write_text(ALPHA)
        last = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        bars = [(last - timedelta(hours=n), "BTCUSDT", *[6e4] * 4, 10.0) for n in (3, 2, 1, 0)]
        names = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
        frame = pl.DataFrame(bars, schema=names, orient="row")
        frame = frame.with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
        frame.write_parquet(self.home / "data" / "feed.parquet")

    def vth(self, *words: str, given: str | None = None) -> Any:
        env = {key: value for key, value in os.environ.items() if not key.startswith("VT_")}
        env.update(VT_HOME=str(self.home), PYTHONPATH=self.paths)
        done = subprocess.run(
            [sys.executable, "-m", "vector_trading.cli.main", *words, "--json"],
            cwd=REPO, env=env, input=given, capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert done.stdout, done.stderr
        answer = json.loads(done.stdout.splitlines()[-1])
        assert answer["ok"] is True, done.stdout + done.stderr
        return answer["data"]

    def fills_file(self) -> Path:
        (path,) = (self.home / "connectors").glob("*.fills.jsonl")
        return path


def test_a_live_run_order_is_the_same_order_in_the_next_vth(tmp_path: Path) -> None:
    """``vth live run --live`` fills an order; other ``vth`` processes show it under its own id with
    its quantity and price, also when an earlier release stored the fill under Binance's id."""
    person = Person(tmp_path)
    keys = json.dumps({"api_key": binance.API_KEY, "api_secret": binance.API_SECRET})
    person.vth(
        "connectors", "add", "binance-demo", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", given=keys,
    )  # fmt: skip
    person.vth("connectors", "auth", DEMO)
    person.vth(
        "connectors", "enable", DEMO, "--max-order-value", "100000", "--caps-currency", "USDT"
    )  # fmt: skip
    ran = person.vth(
        "live", "run", "--connector", DEMO, "--alpha", "steady", "--dataset", "feed",
        "--max-order-value", "100000", "--live",
    )  # fmt: skip
    (sent,) = ran["orders"]
    mine = sent["client_order_id"]
    assert (sent["status"], len(mine)) == ("FILLED", 38), ran
    (order,) = json.loads(person.book.read_text())["orders"].values()
    assert order["clientOrderId"] == binance_id(mine) != mine

    def shown() -> dict[str, Any]:
        orders = person.vth("connectors", "orders", DEMO)
        assert orders["open_orders"] == []
        fills = person.vth("connectors", "fills", DEMO)["fills"]
        assert [fill["client_order_id"] for fill in fills] == [mine]
        return orders_page(orders["history"], fills)

    (trade,) = json.loads(person.book.read_text())["trades"]["BTCUSDT"]
    expected = {mine: (Decimal(order["origQty"]), trade["price"])}
    assert shown() == expected
    path = person.fills_file()
    (line,) = path.read_text().splitlines()
    assert json.loads(line)["client_order_id"] == mine

    earlier = line.replace(mine, binance_id(mine)) + "\n"
    path.write_text(earlier)
    path.with_name(path.name.replace(".jsonl", ".state.json")).unlink()
    assert shown() == expected
    assert shown() == expected
    assert path.read_text() == earlier

    hosts = {line.split()[1] for line in person.wire.read_text().splitlines()}
    assert hosts == {"demo-api.binance.com"}
    writes = [line for line in person.wire.read_text().splitlines() if not line.startswith("GET")]
    assert writes == ["POST demo-api.binance.com /api/v3/order"]
