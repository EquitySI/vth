"""The rules of FINAL-5506 on the real code: the venue code left the core, the accounts stayed.

``REM-R1`` to ``REM-R5`` and ``REM-R7`` open one home twice. First with the class the core once shipped
for a venue, then, as a new process does, with the class of the row's package: two classes, one venue
behind them, and what carries over is only what lies in the home. ``REM-R6`` judges who may serve an id
of the order table. The venue is a stand-in of the test that counts what reaches it; no test opens a
socket. Each expected answer is worked out here from the drawn case.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import pytest
from python.order_double import COMMIT, InstalledPackage
from python.venue_double import ANSWER, CREDENTIALS, Clock, Exchange, is_coded, venue_class

from logic.every import Drawn, drawn, every
from vector_trading.connectors import install_proof, registry
from vector_trading.connectors.credentials import AccountDocument, FileStore, MemoryStore
from vector_trading.connectors.demo_guard import ORDER_ROWS, Right
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment
from vector_trading.connectors.service import ConnectorService
from vector_trading.services import plugin_starter

MORNING = datetime(2026, 12, 28, 0, 30, tzinfo=UTC)
IDS = ("binance-demo", "binance-sandbox", "okx-sandbox", "bybit-sandbox", "dnse-sandbox")
#: The class the core had for an id, and the class of the plugin: never the same object.
CORE: dict[str, Any] = {name: venue_class(name) for name in IDS}
PLUGIN: dict[str, Any] = {name: venue_class(name) for name in IDS}


@pytest.fixture(scope="module", autouse=True)
def _no_disk_wait() -> Iterator[None]:
    """No rule here is about a crash, so a file need not reach the disk."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "fsync", lambda number: None)
        yield


@contextmanager
def folder() -> Iterator[Path]:
    path = Path(tempfile.mkdtemp(prefix="rem-"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def order(name: str, client_order_id: str, qty: str = "") -> dict[str, str]:
    coded = is_coded(name)
    return {
        "client_order_id": client_order_id,
        "symbol": "ACB" if coded else "BTCUSDT",
        "side": "BUY",
        "type": "LIMIT",
        "qty": qty or ("100" if coded else "0.001"),
        "limit_price": "25000" if coded else "60000",
    }


class Shop:
    """One home with one account, and the venue of the account. ``core`` and ``plugin`` are the
    process before the change and the one after it."""

    def __init__(self, home: Path, name: str, **limits: Any) -> None:
        self.home, self.name, self.target = home, name, f"{name}:desk"
        self.clock = Clock(MORNING)
        self.venue = Exchange(self.clock, coded=is_coded(name))
        self.store = MemoryStore()
        self.limits = {"max_order_value": "1000000000", **limits}

    def service(self, cls: Any) -> ConnectorService:
        return ConnectorService(
            self.home,
            store=self.store,
            clock=self.clock,
            monotonic=lambda: 0.0,
            connectors={self.name: cls},
            demo_transport=httpx.MockTransport(self.venue.handler),
            order_proof=lambda connector_id, given: None,
        )

    async def before(self, *steps: Callable[[ConnectorService], Awaitable[Any]]) -> None:
        """What the last version with venue code did in this home."""
        async with self.service(CORE[self.name]) as service:
            service.add_account(self.target)
            await self.sign_in(service)
            service.enable_live(
                self.target, caps_currency="VND" if is_coded(self.name) else "USDT", **self.limits
            )
            for step in steps:
                await step(service)

    def after(self) -> ConnectorService:
        return self.service(PLUGIN[self.name])

    async def sign_in(self, service: ConnectorService) -> None:
        """A person signs in where the venue's session is over."""
        done = await service.auth(self.target, CREDENTIALS)
        if not done["authenticated"]:
            await service.auth(self.target, ANSWER)

    async def send(self, service: ConnectorService, wanted: dict[str, str]) -> Any:
        """The acknowledgement, or the code of the refusal."""
        try:
            return (await service.submit(self.target, wanted, dry_run=False))["ack"]
        except ConnectorError as error:
            return error.code


def on(name: str, run: Callable[[Shop], Awaitable[None]], **limits: Any) -> None:
    with folder() as home:
        asyncio.run(run(Shop(home, name, **limits)))


# ----------------------------------------------------------------------------------------- REM-R1

READS: dict[str, Callable[[ConnectorService, str], Awaitable[Any]]] = {
    "account": lambda s, t: s.account_snapshot(t),
    "open orders": lambda s, t: s.open_orders(t),
    "fills": lambda s, t: s.fills(t),
    "instruments": lambda s, t: s.instruments(t),
    "sign-in": lambda s, t: s.auth(t, CREDENTIALS),
    "cancel": lambda s, t: s.cancel(t, "a-1"),
    "find": lambda s, t: s.find_order(t, "a-1"),
}


@pytest.mark.parametrize("name", IDS)
def test_rem_r1_an_order_goes_out_with_the_plugin_and_not_without(name: str) -> None:
    """The cap is the value of the order: BUY 100 at 25,000 under 2,500,000 VND."""
    limits = {"max_order_value": "2500000" if is_coded(name) else "60"}

    async def run(shop: Shop) -> None:
        await shop.before()
        async with shop.after() as service:
            assert (await shop.send(service, order(name, "a-1")))["duplicate"] is False
        assert len(shop.venue.writes) == 1
        shop.venue.requests.clear()
        plugin = str(ORDER_ROWS[name].package).replace(".", "/", 1)
        async with shop.service(PLUGIN[name]) as service:
            service._classes = {}  # the plugin is gone: nobody serves the id
            calls = {**READS, "submit": lambda s, t: s.submit(t, order(name, "a-2"), dry_run=False)}
            for what, call in calls.items():
                with pytest.raises(ConnectorError) as caught:
                    await call(service, shop.target)
                text = str(plugin_starter.connector_error(caught.value))
                assert text.endswith(f"Run: vth plugins install {plugin}"), (what, text)
        assert shop.venue.requests == []

    on(name, run, **limits)


# ----------------------------------------------------------------------------------------- REM-R2


def test_rem_r2_opening_and_listing_a_home_changes_no_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three accounts with the caps 100, 200 and 300 USDT, in the files a person has."""
    caps = {"binance-demo": "100", "okx-sandbox": "200", "bybit-sandbox": "300"}

    def files(home: Path) -> dict[str, str]:
        return {
            path.relative_to(home).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in home.rglob("*")
            if path.is_file()
        }

    async def before(home: Path) -> None:
        for name, cap in caps.items():
            shop = Shop(home, name, max_order_value=cap)
            shop.store = FileStore(home / "connectors")  # type: ignore[assignment]
            await shop.before(lambda s, shop=shop, name=name: shop.send(s, order(name, "a-1")))

    monkeypatch.setattr(registry, "_entry_points", lambda: [])
    registry.clear()
    with folder() as home:
        asyncio.run(before(home))
        kept = files(home)
        assert len(kept) > len(caps)
        service = ConnectorService(home, clock=Clock(MORNING))
        rows = service.accounts()
        assert {row["connector"]: row["max_order_value"] for row in rows} == caps
        assert files(home) == kept


# ----------------------------------------------------------------------------------------- REM-R3


class Repeat(NamedTuple):
    """``sent``: (the id's length, whether the venue's answer was lost) of each order before."""

    name: str
    sent: tuple[tuple[int, bool], ...]
    pick: int  # which of them comes again
    other: bool  # with another quantity
    minutes: int  # after the last of them


def a_repeat(draw: Drawn) -> Repeat:
    sent = tuple((draw.randint(3, 41), not draw.randint(0, 3)) for _ in range(draw.randint(1, 3)))
    return Repeat(
        draw.choice(IDS),
        sent,
        draw.randint(0, len(sent) - 1),
        not draw.randint(0, 4),
        draw.randint(0, 420),
    )


@every(drawn(a_repeat), Repeat("dnse-sandbox", ((3, False),), 0, False, 5))
def test_rem_r3_an_id_that_was_sent_is_not_sent_again(case: Repeat) -> None:
    ids = [f"a-{number}".ljust(length, "x") for number, (length, _) in enumerate(case.sent, 1)]

    async def run(shop: Shop) -> None:
        async def orders(service: ConnectorService) -> None:
            for name, (_, lost) in zip(ids, case.sent, strict=True):
                if lost:
                    shop.venue.inject("timeout", path="/order")
                await shop.send(service, order(case.name, name))

        await shop.before(orders)
        there = len(shop.venue.writes)
        assert there == len(ids)
        shop.clock.advance(timedelta(minutes=case.minutes))
        other = ("200" if is_coded(case.name) else "0.002") if case.other else ""
        async with shop.after() as service:
            for _ in range(2):
                got = await shop.send(service, order(case.name, ids[case.pick], other))
                if case.other:
                    assert got == "ORDER_DUPLICATE"
                elif case.sent[case.pick][1]:
                    assert got == "ORDER_UNKNOWN"
                else:
                    assert got["duplicate"] is True
                    assert got["client_order_id"] == ids[case.pick]
        assert len(shop.venue.writes) == there

    on(case.name, run)


# ----------------------------------------------------------------------------------------- REM-R4


@pytest.mark.parametrize("resumed", [True, False])
@pytest.mark.parametrize("name", IDS)
def test_rem_r4_a_halted_account_stays_halted(name: str, resumed: bool) -> None:
    async def run(shop: Shop) -> None:
        async def halt(service: ConnectorService) -> None:
            service.halt(shop.target, "a person looks at it")

        await shop.before(halt)
        async with shop.after() as service:
            assert service.get_account(shop.target)["halted"] is True
            if resumed:
                service.resume(shop.target)
            got = await shop.send(service, order(name, "a-1"))
        assert len(shop.venue.writes) == int(resumed)
        assert (got == "CONNECTOR_HALTED") is not resumed

    on(name, run)


# ----------------------------------------------------------------------------------------- REM-R5


class Reading(NamedTuple):
    """An order filled in ``parts``; ``before`` of them are there when the core reads."""

    name: str
    parts: tuple[int, ...]
    before: int
    afresh: bool  # the plugin reads from the start, not from the cursor the core left
    reads: int


def a_reading(draw: Drawn) -> Reading:
    parts = tuple(draw.choice((100, 200, 300, 700)) for _ in range(draw.randint(1, 5)))
    return Reading(
        draw.choice(IDS),
        parts,
        draw.randint(0, len(parts)),
        bool(draw.randint(0, 1)),
        draw.randint(1, 3),
    )


@every(drawn(a_reading), Reading("dnse-sandbox", (100, 200), 2, True, 1))
def test_rem_r5_a_fill_read_before_the_change_is_counted_once(case: Reading) -> None:
    unit = Decimal(1) if is_coded(case.name) else Decimal("0.00001")
    total = sum(case.parts)

    async def run(shop: Shop) -> None:
        left: list[str | None] = [None]

        def fill(parts: tuple[int, ...]) -> None:
            for part in parts:
                shop.venue.fill("1001", str(part * unit))
                shop.clock.advance(timedelta(seconds=1))

        async def read(service: ConnectorService, cursor: str | None) -> str | None:
            for _ in range(case.reads):
                cursor = (await service.fills(shop.target, cursor))["cursor"]
            return cursor

        async def orders(service: ConnectorService) -> None:
            await shop.send(service, order(case.name, "a-1", str(total * unit)))
            fill(case.parts[: case.before])
            left[0] = await read(service, None)

        await shop.before(orders)
        fill(case.parts[case.before :])
        async with shop.after() as service:
            await read(service, None if case.afresh else left[0])
            path = service.fill_journal(shop.target).path
        # Every line of the file counts: a reader of the journal may not hide a second one.
        kept = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        assert [Decimal(fill["qty"]) for fill in kept] == [part * unit for part in case.parts]
        assert len({fill["fill_id"] for fill in kept}) == len(case.parts)

    on(case.name, run)


# ----------------------------------------------------------------------------------------- REM-R6

#: The rows of the table that a package serves, with the environment of each.
ROWS = {name: row for name, row in ORDER_ROWS.items() if row.package is not None}
SERVED_BY = ("its package", "the core", "another package", "a commit not listed")


@pytest.mark.parametrize("by", SERVED_BY)
@pytest.mark.parametrize("name", list(ROWS))
def test_rem_r6_the_package_of_the_row_serves_an_id_or_nobody(
    name: str, by: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = ROWS[name]
    environment = row.environment or Environment.SANDBOX
    package = str(row.package) if by != "another package" else "equitysi.another-venue"
    installed = InstalledPackage(tmp_path / "site", package, name)
    cls: Any = installed.load(monkeypatch)
    if by == "the core":
        cls = venue_class(name)
        cls.__module__ = "vector_trading.connectors.venues.sandbox"
    listed = {} if by == "a commit not listed" else {COMMIT: None}
    problem = install_proof.problem
    monkeypatch.setattr(install_proof, "problem", lambda c, p: problem(c, p, lambda _: listed))
    wire: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        wire.append(request.method)
        return httpx.Response(200, json={})

    now = MORNING
    store = MemoryStore()
    store.save(
        AccountDocument(
            name, "desk", environment, now, now,
            fields={"api_key": "public-key-1234", "api_secret": "secret-placeholder-0000"},
            live_enabled=True, max_order_value=Decimal(100), caps_currency="USDT",
            authenticated_at=now,
        )
    )  # fmt: skip

    async def run() -> Any:
        service = ConnectorService(
            tmp_path / "home",
            store=store,
            clock=lambda: now,
            monotonic=lambda: 0.0,
            connectors={name: cls},
            demo_transport=httpx.MockTransport(answer),
        )
        async with service:
            try:
                await service.submit(f"{name}:desk", order("binance-demo", "a-1"), dry_run=False)
            except ConnectorError as error:
                return error
            return None

    refused = asyncio.run(run())
    if by == "its package":
        assert refused is None
        assert wire.count("POST") == 1
        assert (row.right is Right.DEMO) == (name.startswith(("binance-", "dnse-")))
    else:
        assert refused is not None
        assert refused.code == "CONNECTOR_HALTED"
        assert refused.details["reason"] == "orders_refused"
        assert wire == []


#: Every class that ``Given`` built, with the fields it was handed.
HANDED: list[Any] = []


@pytest.mark.parametrize("installed", [False, True])
@pytest.mark.parametrize("name", list(ORDER_ROWS))
def test_rem_r6_the_setting_for_tests_serves_no_id_of_the_table(
    name: str, installed: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = ORDER_ROWS[name]
    environment = row.environment or Environment.SANDBOX
    base = venue_class(name) if row.package is not None else FakeConnector

    class Given(base):  # type: ignore[misc]
        def __init__(self, config: Any, *args: Any, **kwargs: Any) -> None:
            HANDED.append(config)
            super().__init__(config, *args, **kwargs)

    Given.id = name
    HANDED.clear()
    monkeypatch.setattr(registry, "_REGISTRY", {})
    monkeypatch.setattr(registry, "_FROM_PLUGINS", set())
    entries = []
    if installed and row.package is not None:
        package = InstalledPackage(tmp_path / "site", str(row.package), name)
        package.load(monkeypatch)
        entries.append(package.entry())
    monkeypatch.setattr(registry, "_entry_points", lambda: entries)
    monkeypatch.setitem(globals(), "Given", Given)
    monkeypatch.setenv("VT_CONNECTORS", f"{__name__}:Given")
    wire: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        wire.append(request.method)
        return httpx.Response(200, json={})

    now = MORNING
    store = MemoryStore()
    store.save(
        AccountDocument(
            name, "desk", environment, now, now,
            fields={"api_key": "public-key-1234", "api_secret": "secret-placeholder-0000"},
            live_enabled=True, max_order_value=Decimal(100), caps_currency="USDT",
            authenticated_at=now,
        )
    )  # fmt: skip

    async def run() -> list[Any]:
        target = f"{name}:desk"
        codes: list[Any] = []
        for call in (
            lambda service: service.account_snapshot(target),
            lambda service: service.open_orders(target),
            lambda service: service.cancel(target, "a-1"),
            lambda service: service.submit(target, order("binance-demo", "a-1"), dry_run=False),
        ):
            async with ConnectorService(
                tmp_path / "home",
                store=store,
                clock=lambda: now,
                monotonic=lambda: 0.0,
                demo_transport=httpx.MockTransport(answer),
            ) as service:
                try:
                    await call(service)
                except ConnectorError as error:
                    codes.append((error.code, f"'{name}' is in the order table" in str(error)))
                else:
                    codes.append("answered")
        return codes

    assert asyncio.run(run()) == [("CONNECTOR_CONFIG", True)] * 4
    assert Given not in registry._REGISTRY.values()
    assert HANDED == []
    assert wire == []


# ----------------------------------------------------------------------------------------- REM-R7


class Day(NamedTuple):
    """``sent``: how many minutes before the change each order went out."""

    name: str
    limit: int
    by_value: bool
    sent: tuple[int, ...]
    hour: int  # of the change, UTC


def a_day(draw: Drawn) -> Day:
    limit = draw.randint(1, 5)
    sent = [draw.randint(1, 900) for _ in range(draw.randint(0, limit))]
    return Day(
        draw.choice(IDS),
        limit,
        bool(draw.randint(0, 1)),
        tuple(sorted(sent, reverse=True)),
        draw.randint(0, 23),
    )


@every(
    drawn(a_day),
    Day("binance-demo", 5, False, (40, 30, 20, 10), 12),
    Day("binance-demo", 5, False, (50, 40, 30, 20, 10), 12),
)
def test_rem_r7_the_limits_of_the_day_count_the_orders_sent_before(case: Day) -> None:
    coded = is_coded(case.name)
    change = MORNING.replace(hour=case.hour)
    value = Decimal(2_500_000) if coded else Decimal(60)
    limits: dict[str, Any] = {"max_orders_per_day": case.limit}
    if case.by_value:
        limits = {"max_notional_per_day": str(case.limit * value)}
    times = [change - timedelta(minutes=minutes) for minutes in case.sent]

    async def run(shop: Shop) -> None:
        async def orders(service: ConnectorService) -> None:
            for number, at in enumerate(times):
                shop.clock.now = at
                await shop.sign_in(service)
                assert (await shop.send(service, order(case.name, f"b-{number}")))["duplicate"] is (
                    False
                )

        shop.clock.now = min([change, *times])
        await shop.before(orders)
        shop.clock.now = change
        there = len(shop.venue.writes)
        assert there == len(times)
        left = case.limit - sum(at.date() == change.date() for at in times)
        async with shop.after() as service:
            await shop.sign_in(service)
            got = [
                await shop.send(service, order(case.name, f"a-{number}"))
                for number in range(left + 1)
            ]
        assert got[-1] == "ORDER_CONSTRAINT"
        assert all(isinstance(ack, dict) for ack in got[:-1])
        assert len(shop.venue.writes) - there == left

    on(case.name, run, **limits)
