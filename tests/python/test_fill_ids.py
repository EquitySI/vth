"""An order keeps the core's id when its venue got a shorter one (Spec 33 sections 5.3 and 5.7).

A ``vth live run`` id has 38 characters on ``binance-demo:main``. A venue takes 36 or 32: each gets a
shorter id. Every read here is asked in the process that sent the order and in a new one, after each
change of the order. The service is the real one over a stand-in connector of each id and a stand-in
venue; the last tests run ``vth`` itself. No test opens a socket.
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
from venue_double import CLASSES as DOUBLES
from venue_double import CREDENTIALS, Exchange, write_site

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

REPO = Path(__file__).resolve().parents[2]
VENUES = ("binance-demo", "binance-sandbox", "okx-sandbox", "bybit-sandbox")
CLASSES: dict[str, Any] = {name: DOUBLES[name] for name in VENUES}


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
    return str(CLASSES[connector].sent_as(order_id))


class Desk:
    """One account on its venue's stand-in. Each ``service`` is a process of its own: only the home
    and the venue are shared."""

    def __init__(self, home: Path, connector: str, page: int = 100) -> None:
        self.home, self.connector, self.key = home, connector, f"{connector}:main"
        self.page = page
        self.fields = dict(CREDENTIALS)
        self.mock = Exchange()
        self.symbol = "BTCUSDT"
        self.paths: list[str] = []
        #: Changes the rows of the next answers that list fills.
        self.listed: Callable[[list[Any]], list[Any]] = lambda rows: rows
        self.lost = False  # an order that is taken, and the answer lost

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(f"{request.method} {request.url.path}")
        answer: httpx.Response = self.mock.handler(request)
        if self.lost and request.method == "POST":
            raise httpx.ReadTimeout("no answer")
        if request.url.path != "/fills" or answer.status_code != 200:
            return answer
        return httpx.Response(200, json={"fills": self.listed(answer.json()["fills"])})

    def service(self) -> ConnectorService:
        desk, real = self, CLASSES[self.connector]

        class Mocked(real):  # type: ignore[misc, valid-type]
            def __init__(self, config: Any, **kwargs: Any) -> None:
                kwargs["http"] = httpx.AsyncClient(transport=httpx.MockTransport(desk.handle))
                super().__init__(config, **kwargs)
                self._page_size = desk.page

        return ConnectorService(
            self.home,
            clock=self.mock.clock,
            connectors={self.connector: Mocked},
            order_proof=lambda connector_id, cls: None,
        )

    def connector_alone(self) -> Any:
        config = ConnectorConfig(self.connector, "main", Environment.SANDBOX, fields=self.fields)
        http = httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
        return CLASSES[self.connector](config, http=http, clock=self.mock.clock)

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
        return self.mock.row(venue_id)

    def foreign(self, venue_id: str) -> str:
        """An open order that another program sent as ``venue_id``; the venue's number of it."""
        return self.mock.add_order(venue_id, limit_price="50000")

    def fill(self, venue_id: str, qty: str, price: str = "50000") -> None:
        """The venue fills ``qty`` of its order ``venue_id``."""
        self.mock.fill(venue_id, qty, price)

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


@pytest.mark.parametrize("connector", VENUES)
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
    numbers = [desk.foreign(name) for name in ("web7f31", looks_shortened, "")]
    names = ["web7f31", looks_shortened, numbers[2]]
    for name, qty in (("web7f31", "0.001"), (looks_shortened, "0.002"), ("", "0.003")):
        desk.fill(name, qty)
    desk.fill(sent_as(connector, mine), "0.004")
    expected = [*zip(names, ("0.001", "0.002", "0.003"), strict=True), (mine, "0.004")]
    for service in (sender, desk.service(), desk.service()):
        assert sorted(await desk.open_ids(service)) == sorted(expected)
        assert await desk.all_fills(service) == expected
    assert desk.booked() == expected


@pytest.mark.parametrize("shown", ["left out", None, "", " "])
@pytest.mark.parametrize("connector", VENUES)
@sync
async def test_an_old_order_that_lost_its_client_id_keeps_its_fill(
    tmp_path: Path, connector: str, shown: str | None
) -> None:
    """The order is over, so no list of open orders names it. The fill itself has the id: without one, the fill shows the venue's number of the order."""
    desk = Desk(tmp_path, connector)
    await desk.ready()
    number = desk.foreign("old")
    desk.fill("old", "0.005")
    name = "client_order_id"

    def without(row: dict[str, Any]) -> dict[str, Any]:
        rest = {key: value for key, value in row.items() if key != name}
        return rest if shown == "left out" else {**rest, name: shown}

    desk.listed = lambda rows: [without(row) for row in rows]
    for _ in range(2):
        assert await desk.all_fills(desk.service()) == [(number, "0.005")]
    assert desk.booked() == [(number, "0.005")]


@pytest.mark.parametrize("connector", ["binance-demo", "okx-sandbox"])
@pytest.mark.parametrize("turned", [False, True])
@sync
async def test_an_id_that_two_orders_share_is_shown_as_it_is(
    tmp_path: Path, connector: str, turned: bool
) -> None:
    """The second core id is the shortened id of the first. No answer of the venue tells which of
    the two an order is: neither is picked, and its fill is kept."""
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
    for service in (desk.service(), sender, desk.service()):
        assert await desk.open_ids(service) == [(shared, "0.001")]
        assert await desk.all_fills(service) == [(shared, "0.001")]
    assert desk.booked() == [(shared, "0.001")]


# -- fills that are stored already ------------------------------------------------------------------


@pytest.mark.parametrize("connector", VENUES)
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


@pytest.mark.parametrize("connector", VENUES)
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
    assert len({row["at"] for row in desk.mock.fills}) == 1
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


# -- amounts ----------------------------------------------------------------------------------------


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
    for name in ("qty", "price", "fee"):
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
    exact = {"qty": "0.000123456789012345678", "price": "49999.123456789012345678901"}
    desk.listed = lambda rows: [{**row, **exact} for row in rows]
    (fill,) = (await desk.service().fills(desk.key))["fills"]
    (kept,), _ = desk.service().fill_journal(desk.key).read()
    for row in (fill, kept):
        assert (row["client_order_id"], row["qty"], row["price"]) == (mine, *exact.values())


# -- names are only names ---------------------------------------------------------------------------


@pytest.mark.parametrize("connector", VENUES)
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


@pytest.mark.parametrize("connector", VENUES)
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


class Person:
    """Somebody at a terminal: each ``vth`` is a process of its own on one home."""

    def __init__(self, folder: Path) -> None:
        self.home, self.wire, self.book = folder / "home", folder / "wire.txt", folder / "book.json"
        self.paths = write_site(folder / "site", self.book, self.wire, "binance-demo")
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
    its quantity and price, also when an earlier release stored the fill under the venue's id."""
    person = Person(tmp_path)
    keys = json.dumps(CREDENTIALS)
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
    assert order["client_order_id"] == sent_as("binance-demo", mine) != mine

    def shown() -> dict[str, Any]:
        orders = person.vth("connectors", "orders", DEMO)
        assert orders["open_orders"] == []
        fills = person.vth("connectors", "fills", DEMO)["fills"]
        assert [fill["client_order_id"] for fill in fills] == [mine]
        return orders_page(orders["history"], fills)

    (trade,) = json.loads(person.book.read_text())["fills"]
    expected = {mine: (Decimal(order["qty"]), trade["price"])}
    assert shown() == expected
    path = person.fills_file()
    (line,) = path.read_text().splitlines()
    assert json.loads(line)["client_order_id"] == mine

    earlier = line.replace(mine, sent_as("binance-demo", mine)) + "\n"
    path.write_text(earlier)
    path.with_name(path.name.replace(".jsonl", ".state.json")).unlink()
    assert shown() == expected
    assert shown() == expected
    assert path.read_text() == earlier

    hosts = {line.split()[1] for line in person.wire.read_text().splitlines()}
    assert hosts == {"demo-api.binance.com"}
    writes = [line for line in person.wire.read_text().splitlines() if not line.startswith("GET")]
    assert writes == ["POST demo-api.binance.com /order"]
