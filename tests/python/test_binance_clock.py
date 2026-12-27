"""The clock of every signed Binance request: how it is measured, and what a ``-1021`` starts.

The rules, from issue #1215 (its behaviours 1 to 4). ``CLK-R1`` protects money and comes first.

| ID | Rule | Allowed | Refused |
|---|---|---|---|
| CLK-R1 | One ``submit`` or ``cancel`` lets at most one order or cancel request leave, whatever is answered | -1021 on the order: 1 POST, ``CONNECTOR_CONFIG`` | the POST again with a new timestamp |
| CLK-R2 | A signed read that gets -1021 is sent once more, after a new good measurement; a second -1021 is ``CONNECTOR_CONFIG`` | 2 reads with a time request between them | 3 reads, or the second with the old offset |
| CLK-R3 | A measurement counts only when its round trip is 0 to 1500 ms, so a timestamp is never 1 s ahead of the server; at most 3 are made, then ``VENUE_UNAVAILABLE`` and nothing signed leaves | 1500 ms: counts | 1501 ms counts; a fourth time request |
| CLK-R4 | A failed new measurement keeps a good offset younger than 30 minutes, unless a -1021 came after it | doctor fails at 29 min: the next read is signed without a time request | the same after a -1021 |

The venue is ``BinanceMock`` in memory, whose clock moves only when a test moves it. Nothing opens a
socket and every key is fake.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qsl

import httpx
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from tests.cli.test_live_session import HOUR, World, _clean, world  # noqa: F401  (fixtures)
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    OrderRequest,
    OrderType,
    Side,
)
from vector_trading.connectors.venues.binance.demo import BinanceDemo
from vector_trading.connectors.venues.binance.testing import BinanceMock

CASES = int(os.environ.get("LOGIC_CASES", "300"))
TIME = ("GET", "/api/v3/time")
ACCOUNT = ("GET", "/api/v3/account")
LOOKUP = ("GET", "/api/v3/order")
ORDER = ("POST", "/api/v3/order")
CANCEL = ("DELETE", "/api/v3/order")
#: Written out, not imported: the longest round trip that counts, and how long an offset is good.
LIMIT_MS = 1500
GOOD_MS = 30 * 60 * 1000
KEY = "fake-key-0002"
SECRET = "fake-secret-0002"  # noqa: S105 - a fake test value


@dataclass(frozen=True)
class Sent:
    """One request that left, as the venue saw it."""

    route: tuple[str, str]
    params: dict[str, str]
    #: The venue's clock when the request arrived, and this machine's when it left and was answered.
    arrived: int
    left: int
    answered: int
    refused: bool  # -1021

    @property
    def signed(self) -> bool:
        return "timestamp" in self.params

    @property
    def ahead(self) -> int:
        """By how many ms the timestamp was ahead of the server on arrival."""
        return int(self.params["timestamp"]) - self.arrived


@dataclass
class Desk:
    """A signed-in ``binance-demo`` connector over the mock, and the log of what left."""

    mock: BinanceMock = field(default_factory=lambda: BinanceMock(api_key=KEY, api_secret=SECRET))
    log: list[Sent] = field(default_factory=list)
    number: int = 0

    def __post_init__(self) -> None:
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(self.handler))
        self.connector = BinanceDemo(
            ConnectorConfig(
                connector_id="binance-demo", account="demo", environment=Environment.SANDBOX
            ),
            http=self.http,
            clock=self.mock.client_clock,
        )

    def local(self) -> int:
        return self.mock.server_ms - self.mock.clock_behind_ms

    def handler(self, request: httpx.Request) -> httpx.Response:
        left = self.local()
        answer = self.mock.handler(request)
        route = (request.method, request.url.path)
        params = dict(parse_qsl(request.url.query.decode()))
        refused = answer.status_code == 400 and json.loads(answer.content)["code"] == -1021
        self.log.append(Sent(route, params, self.mock.answered_ms, left, self.local(), refused))
        return answer

    async def sign_in(self) -> None:
        await self.connector.connect()
        await self.connector.auth({"api_key": KEY, "api_secret": SECRET})
        self.log.clear()

    def later(self, *, minutes: int) -> None:
        self.mock.server_ms += minutes * 60_000

    def order(self) -> OrderRequest:
        self.number += 1
        return OrderRequest(
            client_order_id=f"clock-{self.number}",
            symbol="BTCUSDT",
            side=Side.BUY,
            type=OrderType.LIMIT,
            qty=Decimal("0.001"),
            limit_price=Decimal("20000"),
        )

    def count(self, route: tuple[str, str]) -> int:
        return sum(item.route == route for item in self.log)

    @property
    def routes(self) -> list[tuple[str, str]]:
        return [item.route for item in self.log]


def at_a_desk(test: Callable[..., Awaitable[None]]) -> Callable[..., None]:
    """Run ``test`` with a signed-in desk whose offset is due for a new measurement."""

    def run(**arguments: Any) -> None:
        async def work() -> None:
            desk = Desk()
            async with desk.http:
                await desk.sign_in()
                desk.later(minutes=30)
                await test(desk, **arguments)

        asyncio.run(work())

    run.__name__, run.__doc__ = test.__name__, test.__doc__
    return run


async def refusal(call: Awaitable[Any]) -> ConnectorError:
    with pytest.raises(ConnectorError) as caught:
        await call
    return caught.value


def slow(desk: Desk, *delays: tuple[int, int]) -> None:
    for out_ms, back_ms in delays:
        desk.mock.delay(TIME[1], out_ms=out_ms, back_ms=back_ms)


# -- behaviour 1: which measurement counts ---------------------------------------------------------


@pytest.mark.parametrize(
    ("out_ms", "back_ms"),
    [(6000, 0), (0, 6000), (3000, 3000), (1501, 0), (0, 1501), (751, 750)],
    ids=["out", "back", "both", "out-by-1-ms", "back-by-1-ms", "both-by-1-ms"],
)
def test_a_slow_measurement_is_made_again(out_ms: int, back_ms: int) -> None:
    """A slow first and a good second one: only the second sets the offset."""

    @at_a_desk
    async def run(desk: Desk) -> None:
        slow(desk, (out_ms, back_ms))
        await desk.connector.account()
        assert desk.routes[:3] == [TIME, TIME, ACCOUNT]
        assert desk.log[2].ahead == 0

    run()


@pytest.mark.parametrize(("out_ms", "back_ms"), [(1500, 0), (0, 1500), (750, 750), (0, 0)])
def test_the_slowest_measurement_that_counts_is_accepted_by_the_venue(
    out_ms: int, back_ms: int
) -> None:
    @at_a_desk
    async def run(desk: Desk) -> None:
        slow(desk, (out_ms, back_ms))
        await desk.connector.account()
        assert desk.routes[:2] == [TIME, ACCOUNT]
        assert desk.log[1].ahead == (out_ms - back_ms) // 2

    run()


@pytest.mark.parametrize("call", ["read", "order", "cancel"])
def test_three_slow_measurements_are_venue_unavailable_and_nothing_signed_leaves(call: str) -> None:
    @at_a_desk
    async def run(desk: Desk) -> None:
        open_order = desk.order()
        await desk.connector.submit(open_order)
        desk.later(minutes=30)
        desk.log.clear()
        slow(desk, (6000, 0), (0, 6000), (2000, 2000))
        failed = await refusal(
            {
                "read": desk.connector.account,
                "order": lambda: desk.connector.submit(desk.order()),
                "cancel": lambda: desk.connector.cancel(open_order.client_order_id),
            }[call]()
        )
        assert failed.code == "VENUE_UNAVAILABLE"
        assert "clock could not be measured" in str(failed)
        assert desk.routes == [TIME] * 3
        await desk.connector.account()  # the line is good again
        assert desk.routes[3:5] == [TIME, ACCOUNT]

    run()


@at_a_desk
async def test_a_clock_that_goes_back_during_a_measurement_does_not_count(desk: Desk) -> None:
    """A round trip below zero says nothing about the offset."""
    answer = desk.mock.handler

    def step_back(request: httpx.Request) -> httpx.Response:
        if desk.count(TIME) == 0:
            desk.mock.clock_behind_ms += 4000
        return answer(request)

    desk.mock.handler = step_back  # type: ignore[method-assign]
    await desk.connector.account()
    assert desk.routes[:3] == [TIME, TIME, ACCOUNT]
    assert desk.log[2].ahead == 0


@at_a_desk
async def test_a_time_request_that_fails_is_not_repeated(desk: Desk) -> None:
    """Only a slow answer is measured again: an outage or a rate limit is reported as it is."""
    down = httpx.Response(503, json={"code": -1000, "serverTime": 0})
    desk.mock.handler = lambda request: down  # type: ignore[method-assign]
    failed = await refusal(desk.connector.account())
    assert failed.code == "VENUE_UNAVAILABLE" and "HTTP 503" in str(failed)
    assert desk.routes == [TIME]


# -- behaviour 2: a read after -1021 ---------------------------------------------------------------


@pytest.mark.parametrize("behind_ms", [-3000, 9000], ids=["ahead", "behind"])
def test_a_read_after_a_clock_step_is_measured_and_sent_once_more(behind_ms: int) -> None:
    """This machine's clock was set in the middle of a session: the offset is wrong by seconds."""

    @at_a_desk
    async def run(desk: Desk) -> None:
        await desk.connector.account()
        desk.log.clear()
        desk.mock.clock_behind_ms += behind_ms
        await desk.connector.account()
        assert desk.routes[:3] == [ACCOUNT, TIME, ACCOUNT]
        assert [item.refused for item in desk.log[:3]] == [True, False, False]
        assert desk.log[2].ahead == 0

    run()


@at_a_desk
async def test_a_second_1021_on_a_read_stays_a_configuration_error(desk: Desk) -> None:
    desk.mock.refuse_timestamp(*ACCOUNT, times=2)
    failed = await refusal(desk.connector.account())
    assert failed.code == "CONNECTOR_CONFIG"
    assert failed.details == {"venue_code": "-1021"}
    assert "Sync the system clock (NTP) and retry" in str(failed)
    assert desk.routes == [TIME, ACCOUNT, TIME, ACCOUNT]
    await desk.connector.account()  # the refused offset is not used again
    assert desk.routes[4:6] == [TIME, ACCOUNT]


@at_a_desk
async def test_a_read_whose_clock_cannot_be_measured_again_is_not_sent_again(desk: Desk) -> None:
    desk.mock.refuse_timestamp(*ACCOUNT)
    slow(desk, (0, 0), (6000, 0), (6000, 0), (6000, 0))
    assert (await refusal(desk.connector.account())).code == "VENUE_UNAVAILABLE"
    assert desk.routes == [TIME, ACCOUNT, TIME, TIME, TIME]


def test_the_sign_in_is_a_read_too() -> None:
    async def run() -> None:
        desk = Desk()
        async with desk.http:
            desk.mock.refuse_timestamp(*ACCOUNT)
            await desk.connector.connect()
            await desk.connector.auth({"api_key": KEY, "api_secret": SECRET})
            assert desk.connector.authenticated
            assert desk.routes == [TIME, ACCOUNT, TIME, ACCOUNT]

    asyncio.run(run())


# -- behaviour 3: an order or a cancel leaves once -------------------------------------------------


@at_a_desk
async def test_an_order_refused_with_1021_leaves_exactly_once(desk: Desk) -> None:
    desk.mock.refuse_timestamp(*ORDER, times=5)
    failed = await refusal(desk.connector.submit(desk.order()))
    assert (failed.code, failed.details) == ("CONNECTOR_CONFIG", {"venue_code": "-1021"})
    assert desk.count(ORDER) == 1
    assert desk.routes[-1] == ORDER  # not even a measurement follows it
    desk.log.clear()
    await desk.connector.account()
    assert desk.routes[:2] == [TIME, ACCOUNT]
    assert desk.count(ORDER) == 0


@at_a_desk
async def test_a_cancel_refused_with_1021_leaves_exactly_once(desk: Desk) -> None:
    order = desk.order()
    await desk.connector.submit(order)
    desk.log.clear()
    desk.mock.refuse_timestamp(*CANCEL, times=5)
    failed = await refusal(desk.connector.cancel(order.client_order_id))
    assert (failed.code, failed.details) == ("CONNECTOR_CONFIG", {"venue_code": "-1021"})
    assert desk.routes == [CANCEL]
    await desk.connector.account()
    assert desk.routes[1:3] == [TIME, ACCOUNT]
    assert desk.count(CANCEL) == 1


@at_a_desk
async def test_the_lookup_before_an_order_is_repeated_and_the_order_is_not(desk: Desk) -> None:
    """The read of the id is a read; the one order follows it."""
    desk.mock.refuse_timestamp(*LOOKUP)
    await desk.connector.submit(desk.order())
    signed = [item.route for item in desk.log if item.signed]
    assert signed == [LOOKUP, LOOKUP, ORDER]


@pytest.mark.parametrize("method", ["POST", "DELETE", "PUT"])
def test_a_write_without_a_context_is_not_sent_again_either(method: str) -> None:
    """``_send`` repeats by the method, so a caller that forgets the context repeats nothing."""

    @at_a_desk
    async def run(desk: Desk) -> None:
        desk.mock.refuse_timestamp(method, "/api/v3/order")
        await refusal(desk.connector._send(method, "/api/v3/order", signed=True))
        assert desk.routes == [TIME, (method, "/api/v3/order")]

    run()


# -- behaviour 4: a good offset is kept ------------------------------------------------------------

SLOW = ((6000, 0),) * 3


@at_a_desk
async def test_a_failed_new_measurement_keeps_a_good_offset(desk: Desk) -> None:
    """``doctor`` measures at once; when that fails, the offset of 29 minutes ago is still used."""
    await desk.connector.account()
    desk.later(minutes=29)
    desk.log.clear()
    slow(desk, *SLOW)
    checks = {item.name: item for item in await desk.connector.doctor()}
    assert (checks["clock_skew"].ok, checks["clock_skew"].detail) == (False, "VENUE_UNAVAILABLE")
    assert checks["credentials"].ok and checks["account"].ok
    assert desk.routes[:4] == [TIME, TIME, TIME, ACCOUNT]
    assert desk.count(TIME) == 3
    assert {item.ahead for item in desk.log if item.signed} == {0}


@at_a_desk
async def test_an_offset_of_30_minutes_is_not_kept(desk: Desk) -> None:
    await desk.connector.account()
    desk.later(minutes=30)
    desk.log.clear()
    slow(desk, *SLOW)
    assert (await refusal(desk.connector.account())).code == "VENUE_UNAVAILABLE"
    assert desk.routes == [TIME] * 3


@at_a_desk
async def test_an_offset_that_a_1021_showed_wrong_is_not_kept(desk: Desk) -> None:
    order = desk.order()
    await desk.connector.submit(order)
    desk.mock.refuse_timestamp(*CANCEL)
    await refusal(desk.connector.cancel(order.client_order_id))
    desk.log.clear()
    slow(desk, *SLOW)
    assert (await refusal(desk.connector.cancel(order.client_order_id))).code == "VENUE_UNAVAILABLE"
    assert desk.routes == [TIME] * 3


# -- CLK-R1 to CLK-R4 on drawn histories -----------------------------------------------------------

WAYS = st.sampled_from((0, 1, 40, 749, 750, 751, 1500, 1501, 3000, 5800, 6000, 14000))
STEP = st.fixed_dictionaries(
    {
        "call": st.sampled_from(("account", "submit", "cancel", "stray cancel", "doctor")),
        # Before the call: time passes, and somebody sets this machine's clock.
        "wait": st.sampled_from(
            (0, 0, 60_000, GOOD_MS - 60_000, GOOD_MS - 1, GOOD_MS, 2 * GOOD_MS)
        ),
        "clock": st.sampled_from((0, 0, 0, -4000, 900, 3000, 7000, 3_600_000)),
        "times": st.lists(st.tuples(WAYS, WAYS), max_size=8),
        "signed": st.lists(st.tuples(WAYS, WAYS), max_size=2),
        "refuse": st.lists(st.sampled_from((ACCOUNT, LOOKUP, ORDER, CANCEL)), max_size=4),
    }
)


@dataclass
class Judge:
    """The rules, told from what left alone: it knows nothing of the connector's own state."""

    good_at: int | None = None  # this machine's clock at the last measurement that counts
    exact: bool = False  # this machine's clock was not set since then

    def good(self, now: int) -> bool:
        return self.good_at is not None and now - self.good_at < GOOD_MS

    def step(self, log: list[Sent], failed: ConnectorError | None, *, doctor: bool) -> None:
        slow_in_a_row, measured = 0, 0
        forced = doctor  # ``doctor`` starts with a measurement, needed or not
        last: Sent | None = None  # the last signed request
        for item in log:
            if item.route == TIME:
                assert forced or not self.good(item.left), "CLK-R4: a good offset was not used"
                counts = 0 <= item.answered - item.left <= LIMIT_MS
                slow_in_a_row = 0 if counts else slow_in_a_row + 1
                assert slow_in_a_row <= 3, "CLK-R3: a fourth time request"
                if counts:
                    self.good_at, self.exact, measured = item.answered, True, measured + 1
                if forced and (counts or slow_in_a_row == 3):
                    forced, slow_in_a_row = False, 0  # ``doctor`` goes on after its measurement
            elif item.signed:
                assert self.good(item.left), "CLK-R3: signed without a good measurement"
                if self.exact:
                    assert item.ahead < 1000, "CLK-R3: ahead of the server"
                if last is not None and last.refused:
                    assert last.route[0] == "GET", "CLK-R1: something signed after a refused write"
                    if not doctor:
                        assert item.route == last.route, "CLK-R2: another request came first"
                        assert measured == 1, "CLK-R2: sent again without one good measurement"
                last, measured = item, 0
                if item.refused:
                    self.good_at = None
        writes = [item for item in log if item.route[0] != "GET"]
        assert len(writes) <= 1, "CLK-R1: an order or a cancel left twice"
        if doctor:
            return
        for route in {item.route for item in log if item.refused}:
            sent = sum(item.route == route for item in log)
            assert sent <= (2 if route[0] == "GET" else 1), "CLK-R2: a read left three times"
        if log and log[-1].route == TIME:
            assert slow_in_a_row == 3 and failed is not None, "CLK-R3: gave up too early"
            assert failed.code == "VENUE_UNAVAILABLE"
        elif last is not None and last.refused and log[-1] is last:
            assert failed is not None and failed.details == {"venue_code": "-1021"}
            assert last in writes or sum(item.route == last.route for item in log) == 2, (
                "CLK-R2: a read was not sent again"
            )
        else:
            assert failed is None or failed.code == "ORDER_UNKNOWN", failed


async def _history(steps: list[dict[str, Any]]) -> None:
    desk, judge, ids = Desk(), Judge(), ["never-sent"]
    async with desk.http:
        await desk.connector.connect()
        await desk.connector.auth({"api_key": KEY, "api_secret": SECRET})
        judge.step(desk.log, None, doctor=False)
        await desk.connector.instruments()
        for step in steps:
            desk.log.clear()
            desk.mock.server_ms += step["wait"]
            desk.mock.clock_behind_ms += step["clock"]
            judge.exact = judge.exact and step["clock"] == 0
            desk.mock.forget_faults()
            slow(desk, *step["times"])
            for path in (ACCOUNT[1], ORDER[1]):
                for out_ms, back_ms in step["signed"]:
                    desk.mock.delay(path, out_ms=out_ms, back_ms=back_ms)
            for route in step["refuse"]:
                desk.mock.refuse_timestamp(*route)
            order = desk.order()
            call = {
                "account": desk.connector.account,
                "submit": lambda order=order: desk.connector.submit(order),
                "cancel": lambda: desk.connector.cancel(ids[-1]),
                "stray cancel": lambda: desk.connector.cancel("never-sent"),
                "doctor": desk.connector.doctor,
            }[step["call"]]
            failed = None
            try:
                await call()
                if step["call"] == "submit":
                    ids.append(order.client_order_id)
            except ConnectorError as exc:
                failed = exc
            judge.step(desk.log, failed, doctor=step["call"] == "doctor")


@settings(max_examples=CASES, deadline=None)
@given(steps=st.lists(STEP, min_size=1, max_size=6))
def test_clk_r1_to_r4_on_every_history(steps: list[dict[str, Any]]) -> None:
    asyncio.run(_history(steps))


# -- a live session on the in-memory demo ----------------------------------------------------------


def delay_time(at: World, *delays: tuple[float, float]) -> list[int]:
    """The next time requests of the session's process are slow, by seconds (out, back)."""
    waiting, seen = list(delays), [0]
    answer = at.mock.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != TIME[1]:
            return answer(request)
        seen[0] += 1
        out, back = waiting.pop(0) if waiting else (0, 0)
        at.now += timedelta(seconds=out)
        at.mock.server_ms = int(at.clock().timestamp() * 1000)
        try:
            return answer(request)
        finally:
            at.now += timedelta(seconds=back)

    at.mock.handler = handler  # type: ignore[method-assign]
    return seen


def bar_of(at: World) -> datetime:
    bar = at.bar()
    at.settle(bar)
    return bar


@pytest.mark.parametrize("way", [(6.0, 0.0), (0.0, 6.0), (3.0, 3.0)], ids=["out", "back", "both"])
def test_a_session_decides_the_next_bar_after_one_slow_time_request(
    world: World,  # noqa: F811
    way: tuple[float, float],
) -> None:
    """The case of #1215: the position bought on one bar was left without a session."""
    world.start()
    first = bar_of(world)
    seen = delay_time(world, way)
    second = bar_of(world)
    third = bar_of(world)
    shown = world.status()
    assert shown["state"] == "running", shown["stop"]
    assert shown["counts"] == {"decided": 3, "skipped": 0, "failed": 0, "orders": 3, "errors": 0}
    assert world.epochs() == [int(bar.timestamp()) for bar in (first, second, third)]
    # The account is read before each bar over a connection of its own, and each connection measures
    # the clock: two for the read before the second bar, then one for each of the other three.
    assert seen == [5]
    assert world.stop()["stop"]["code"] == "LIVE_SESSION_STOPPED"


def test_a_session_waits_for_a_clock_that_could_not_be_measured_and_decides_the_bar_once(
    world: World,  # noqa: F811
) -> None:
    """The read before the bar fails, so the bar is not claimed yet. It is decided after the wait,
    as the newest bar and at most two intervals old, and no order leaves while the session waits."""
    sent: list[tuple[Any, datetime, timedelta]] = []

    def on_request(request: httpx.Request) -> None:
        if request.method == "POST":
            newest = world.bars[-1]
            sent.append((world.status()["wait"], newest, world.clock() - newest))

    world.on_request = on_request
    world.start()
    delay_time(world, (6.0, 0.0), (6.0, 0.0), (6.0, 0.0))
    first, second = bar_of(world), bar_of(world)
    shown = world.status()
    assert (shown["state"], shown["counts"]["failed"]) == ("running", 0)
    assert world.told()[:2] == [("waiting", "VENUE"), ("back", "VENUE")]
    assert world.epochs() == [int(first.timestamp()), int(second.timestamp())]
    assert [(wait, bar) for wait, bar, _ in sent] == [(None, first), (None, second)]
    assert all(age <= 2 * HOUR for _, _, age in sent)
    world.stop()


def test_a_session_sends_an_order_refused_with_1021_once_and_ends(
    world: World,  # noqa: F811
) -> None:
    """Behaviour 3 does not change what a session does: the order is not sent again."""
    world.start()
    world.mock.refuse_timestamp(*ORDER, times=5)
    bar = bar_of(world)
    ended = world.end()
    assert (ended["stop"]["code"], ended["stop"]["cause"]) == (
        "LIVE_SESSION_ERROR",
        "CONNECTOR_CONFIG",
    )
    assert world.epochs() == [int(bar.timestamp())]
