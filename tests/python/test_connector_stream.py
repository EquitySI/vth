"""The event stream of an account (FINAL-5502, Spec 33 section 14.12): an event only starts a read.

The first part uses a venue in memory and a clock the test moves; the last part a WebSocket server
on 127.0.0.1 and a scratch home. No socket leaves this machine.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import http
import itertools
import json
import logging
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar

import pytest
from order_double import InstalledPackage, order_double, sync
from stream_double import CREDS, KEY, T0, Desk, settle
from websockets.asyncio import server as ws_server

from vector_trading.connectors import fill_journal, stream
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.errors import AccountHalted, ConnectorConfigError, RateLimited
from vector_trading.connectors.fake import (
    OTP_CODE,
    SANDBOX_STREAM_HOST,
    FakeConnector,
    FakeOtpConnector,
)
from vector_trading.connectors.models import (
    AccountChanged,
    Environment,
    OrdersChanged,
    QuoteChanged,
    RulesChanged,
    StreamAnswer,
    StreamFault,
)
from vector_trading.connectors.service import ConnectorService

SANDBOX = Environment.SANDBOX
FAKE_URL = f"wss://{SANDBOX_STREAM_HOST}/v1/events"


@pytest.fixture(autouse=True)
def _own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("VT_HOME", str(tmp_path / "home"))
    fill_journal._TAILS.clear()
    yield
    fill_journal._TAILS.clear()
    assert stream._WATCHED == {}


# ------------------------------------------------------------------- an event only starts a read


@sync
async def test_three_running_totals_and_one_fill_of_300_book_one_fill_of_300(
    tmp_path: Path,
) -> None:
    async with Desk(tmp_path) as desk:
        await desk.order("big-1", "300")
        await desk.live()
        for total in (100, 200, 300):
            if total == 300:
                desk.fill("big-1")
            desk.socket.say(type="order", id="big-1", filled=str(total))
            await desk.clock.advance(3)
        assert desk.reads.count("orders") == 3
        assert [(order, Decimal(qty)) for _, order, qty in desk.journal()] == [
            ("big-1", Decimal(300))
        ]
        told = [fill for update in desk.updates for fill in update.fills or ()]
        assert [Decimal(fill["qty"]) for fill in told] == [Decimal(300)]


@sync
async def test_an_event_without_a_fill_at_the_venue_books_nothing(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.order("open-1", "300")
        await desk.live()
        desk.socket.say(type="order", id="open-1", filled="300")
        await desk.clock.advance(3)
        assert desk.reads == ["orders", "fills"]
        assert desk.journal() == []
        (order,) = await desk.service.open_orders(KEY)
        assert Decimal(order["filled_qty"]) == 0


@sync
async def test_five_events_in_a_second_are_one_read(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        for _ in range(5):
            desk.socket.say(type="order", id="x", filled="1")
            await desk.clock.advance(0.15)
        await desk.clock.advance(5)
        assert desk.reads == ["orders", "fills"]


@sync
async def test_an_event_during_a_read_is_one_more_read(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        desk.gate = asyncio.Event()
        desk.socket.say(type="order", id="x", filled="1")
        await desk.clock.advance(1)
        assert desk.reads == ["orders"]
        for _ in range(3):
            desk.socket.say(type="order", id="x", filled="2")
        await desk.clock.advance(5)
        assert desk.reads == ["orders"], "one read at a time"
        desk.gate.set()
        await desk.clock.advance(5)
        assert desk.reads == ["orders", "fills"] * 2


@sync
async def test_an_account_event_is_one_read_of_the_account(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        desk.updates.clear()
        desk.socket.say(type="account")
        await desk.clock.advance(3)
        assert desk.reads == ["account"]
        (update,) = desk.updates
        assert update.account is not None
        assert update.account == {
            **await desk.service.account_snapshot(KEY),
            "at": update.account["at"],
        }


@sync
async def test_a_quote_and_the_trading_rules_are_shown_and_value_no_order(tmp_path: Path) -> None:
    async with Desk(tmp_path, symbols=("BTCUSDT",)) as desk:
        await desk.live()
        assert desk.socket.sent[-1]["symbols"] == ["BTCUSDT"]
        desk.updates.clear()
        market = {
            "client_order_id": "dry-1",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "MARKET",
            "qty": "0.01",
        }
        before = await desk.service.submit(KEY, market)
        touch = {"bid": "1", "ask": "2", "bid_size": "1", "ask_size": "1"}
        desk.socket.say(type="quote", symbol="BTCUSDT", **touch)
        desk.socket.say(type="rules", symbol="BTCUSDT", floor="1", ceiling="2", halted=True)
        await desk.clock.advance(3)
        quote, rules = desk.updates
        assert quote.quote is not None and quote.quote.ask == Decimal(2)
        assert rules.rules is not None and rules.rules.to_dict() == {
            "symbol": "BTCUSDT",
            "floor": "1",
            "ceiling": "2",
            "halted": True,
        }
        assert desk.reads == []
        after = await desk.service.submit(KEY, market)
        assert after["risk"]["order_value"] == before["risk"]["order_value"] == "310.0005"


def test_no_event_has_a_field_for_a_fill() -> None:
    fields = {
        name
        for event in (OrdersChanged, AccountChanged, QuoteChanged, RulesChanged)
        for name in event.__dataclass_fields__
    }
    assert fields == {"quote", "rules"}


@sync
async def test_a_read_that_the_venue_slows_down_is_made_again(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.order("late-1")
        await desk.live()
        desk.fill("late-1")
        desk.connector.transport.inject("rate_limited")  # wait 2 seconds
        desk.socket.say(type="order", id="late-1", filled="300")
        await desk.clock.advance(2.5)
        assert desk.reads == ["orders"] and desk.journal() == []
        await desk.clock.advance(2)
        assert [order for _, order, _ in desk.journal()] == ["late-1"]


@sync
async def test_an_order_is_sent_while_the_watch_waits(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        await desk.order("free-1")  # it takes the account lock
        (order,) = await desk.service.open_orders(KEY)
        assert order["client_order_id"] == "free-1"


# ------------------------------------------------------------------------------------- the host

NOT_THE_HOST = [
    f"ws://{SANDBOX_STREAM_HOST}/v1",
    f"https://{SANDBOX_STREAM_HOST}/v1",
    f"wss://{SANDBOX_STREAM_HOST}:8443/v1",
    f"wss://{SANDBOX_STREAM_HOST}.example.com/v1",
    f"wss://name@{SANDBOX_STREAM_HOST}/v1",
    "wss://stream.production.fake.invalid/v1",
    "wss://sandbox.fake.invalid/v1",
    "",
    None,
]


@pytest.mark.parametrize("url", NOT_THE_HOST)
@sync
async def test_another_address_opens_no_socket(url: Any, tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        desk.connector.stream_url = lambda: url
        with pytest.raises(ConnectorConfigError, match="may not open its stream"):
            await desk.watch()
        assert desk.venue.dials == []


@sync
async def test_the_address_is_checked_before_every_connection(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        desk.connector.stream_url = lambda: "wss://elsewhere.example.com/v1"
        desk.socket.drop()
        await desk.clock.advance(5)
        assert [url for _, url in desk.venue.dials] == [FAKE_URL]
        with pytest.raises(ConnectorConfigError, match="elsewhere"):
            await desk.watch()


def test_a_demo_id_reaches_the_fixed_demo_host_alone() -> None:
    plain = order_double("dnse-sandbox", SANDBOX, stream_hosts={})
    named = order_double("dnse-sandbox", SANDBOX, stream_hosts={SANDBOX: ("stream.example.com",)})
    for cls in (plain, named):
        stream.require_stream_url(
            "dnse-sandbox", SANDBOX, cls, "wss://ws-sb-openapi.dnse.com.vn/v1/stream"
        )
        with pytest.raises(AccountHalted):
            stream.require_stream_url("dnse-sandbox", SANDBOX, cls, "wss://stream.example.com/v1")


def test_demo_only_mode_opens_no_stream_off_its_list() -> None:
    stream.require_stream_url("fake", SANDBOX, FakeConnector, FAKE_URL)
    with pytest.raises(AccountHalted):
        stream.require_stream_url("fake", SANDBOX, FakeConnector, FAKE_URL, demo_only=True)


def test_a_class_without_a_stream_host_reaches_none() -> None:
    class Silent(FakeConnector):
        stream_hosts: ClassVar[Any] = {}

    with pytest.raises(ConnectorConfigError, match="names no SANDBOX stream host"):
        stream.require_stream_url("fake", SANDBOX, Silent, FAKE_URL)


MANIFEST = """
[tool.vth]
kind = "connector"
contract_revision = 2
hosts = [{hosts}]
sends = "The orders."
credentials = ["API_KEY"]
"""


@pytest.mark.parametrize(
    ("manifest", "named"),
    [
        (MANIFEST.format(hosts=f'"sandbox.fake.invalid", "{SANDBOX_STREAM_HOST}"'), True),
        (MANIFEST.format(hosts='"sandbox.fake.invalid"'), False),
        ("not a manifest", False),
        (None, False),
    ],
)
def test_the_manifest_of_a_package_names_the_stream_host_too(
    manifest: str | None, named: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = InstalledPackage(
        tmp_path,
        name="acme.stream-" + ("named" if named else "unnamed"),
        connector_id="acme-sandbox",
        base="vector_trading.connectors.fake:FakeConnector",
    )
    if manifest is not None:
        (package.info / "pyproject.toml").write_text(manifest, encoding="utf-8")
        package.record()
    cls = package.load(monkeypatch)
    if named:
        stream.require_stream_url("acme-sandbox", SANDBOX, cls, FAKE_URL)
        return
    with pytest.raises(ConnectorConfigError, match="manifest its package ships does not name"):
        stream.require_stream_url("acme-sandbox", SANDBOX, cls, FAKE_URL)


# ------------------------------------------------------------------------------- the connection


@sync
async def test_every_connection_signs_in_with_a_new_nonce_and_reads_once(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        for _ in range(3):
            desk.socket.drop()
            await desk.clock.advance(20)
        assert len(desk.venue.sockets) == 4
        assert len(set(desk.venue.nonces)) == 4
        assert sorted(desk.reads) == ["account"] * 3 + ["fills"] * 3 + ["orders"] * 3
        assert all(one.closed for one in desk.venue.sockets[:-1])


@sync
async def test_what_happened_without_a_connection_is_read_after_it(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.order("away-1")
        await desk.live()
        desk.socket.drop()
        await settle()
        desk.fill("away-1")
        await desk.clock.advance(5)
        assert [order for _, order, _ in desk.journal()] == ["away-1"]


@sync
async def test_the_pauses_double_to_a_minute(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        desk.venue.down = True
        desk.watch()
        await desk.clock.advance(300)
        assert desk.pauses == [1, 2, 4, 8, 16, 32, 60, 60, 60, 60]
        times = [at for at, _ in desk.venue.dials]
        assert [b - a for a, b in itertools.pairwise(times)] == desk.pauses[:-1]


@pytest.mark.parametrize(("good", "pause"), [(59, 8), (60, 1)])
@sync
async def test_the_pause_starts_again_after_a_good_minute(
    good: int, pause: int, tmp_path: Path
) -> None:
    async with Desk(tmp_path) as desk:
        desk.venue.down = True
        desk.watch()
        await desk.clock.advance(6)  # after 1, 2 and into 4
        desk.venue.down = False
        await desk.clock.advance(1)
        assert desk.states[-1] == "live"
        await desk.clock.advance(good)
        desk.socket.drop()
        await settle()
        assert desk.pauses == [1, 2, 4, pause]


@sync
async def test_a_quiet_hour_is_one_connection(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        await desk.clock.advance(3600)
        assert len(desk.venue.sockets) == 1 and desk.states == ["connecting", "live"]
        assert desk.reads == []
        times = [at for at, _ in desk.socket.pings]
        assert len(times) == 12 and times[0] == 300
        assert {data for _, data in desk.socket.pings} == {b""}


@sync
async def test_a_message_moves_the_ping(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        await desk.clock.advance(288)
        desk.socket.say(type="subscribed")  # at 290 s
        await desk.clock.advance(299)
        assert desk.socket.pings == []
        await desk.clock.advance(2)
        assert [at for at, _ in desk.socket.pings] == [590]


@pytest.mark.parametrize(("pong", "stays"), [(19, True), (21, False), (None, False)])
@sync
async def test_a_pong_within_20_seconds_keeps_the_connection(
    pong: float | None, stays: bool, tmp_path: Path
) -> None:
    async with Desk(tmp_path) as desk:
        desk.venue.pong = pong
        await desk.live()
        await desk.clock.advance(317.5)  # 319.5 s: the ping left at 300 s
        assert desk.states[-1] == "live" and not desk.socket.closed
        first = desk.socket
        await desk.clock.advance(1)
        assert first.closed is not stays
        assert desk.states[-1] == ("live" if stays else "waiting")
        assert desk.pauses == ([] if stays else [1])
        await desk.clock.advance(5)
        assert len(desk.venue.sockets) == (1 if stays else 2) and desk.states[-1] == "live"


@sync
async def test_a_message_during_the_wait_for_a_pong_is_read(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        desk.venue.pongs = [19]
        await desk.live()
        await desk.clock.advance(308)  # 10 s after the ping
        desk.socket.say(type="order", id="x", filled="1")
        await desk.clock.advance(3)
        assert desk.reads == ["orders", "fills"]
        await desk.clock.advance(100)
        assert len(desk.venue.sockets) == 1


@sync
async def test_a_message_is_no_pong(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        desk.venue.pongs = [None]
        await desk.live()
        await desk.clock.advance(308)
        desk.socket.say(type="subscribed")
        await desk.clock.advance(9.5)
        assert desk.states[-1] == "live"
        await desk.clock.advance(1)
        assert desk.states[-1] == "waiting" and desk.socket.closed


@sync
async def test_a_connection_that_ends_during_the_wait_for_a_pong_is_lost(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        desk.venue.pongs = [None]
        await desk.live()
        await desk.clock.advance(308)
        desk.socket.drop()
        await settle()
        assert desk.states[-1] == "waiting"


@sync
async def test_a_quiet_connection_is_replaced_after_7_hours_50_minutes(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        await desk.clock.advance(7 * 3600 + 50 * 60 - 3)
        assert len(desk.venue.sockets) == 1
        await desk.clock.advance(2)
        assert len(desk.venue.sockets) == 2 and desk.pauses == []


@sync
async def test_an_account_that_is_removed_ends_a_quiet_watch(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        desk.service.store.delete("fake", "main")  # as another process does
        await desk.clock.advance(31)
        assert desk.reads == [], "the look asks no venue"
        assert desk.task is not None and desk.task.done()
        with pytest.raises(ConnectorConfigError) as caught:
            await desk.task
        assert caught.value.details["field"] == "account"
        assert desk.socket.closed


@sync
async def test_a_sign_in_without_an_answer_ends_the_connection(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        desk.venue.answer = None
        desk.watch()
        await desk.clock.advance(30.5)
        assert desk.states == ["connecting", "waiting"]
        assert desk.reads == []


@sync
async def test_a_ping_is_answered_at_once(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        desk.socket.say(type="ping", id=7)
        await settle()
        assert desk.socket.sent[-1] == {"op": "pong", "id": 7}


@sync
async def test_a_connection_is_replaced_after_7_hours_50_minutes(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        for _ in range(117):  # 7 h 48 min, with a word of the venue every four minutes
            await desk.clock.advance(240)
            desk.socket.say(type="subscribed")
        await desk.clock.advance(117)
        assert len(desk.venue.sockets) == 1
        await desk.clock.advance(2)
        assert len(desk.venue.sockets) == 2
        assert desk.pauses == [], "its time was up: no pause"


@pytest.mark.parametrize("binary", [False, True])
@sync
async def test_a_message_of_one_byte_over_the_limit_ends_the_connection(
    binary: bool, tmp_path: Path
) -> None:
    def padded(size: int) -> str | bytes:
        text = json.dumps({"type": "order", "id": "x", "filled": "1"})
        text += " " * (size - len(text))
        return text.encode() if binary else text

    async with Desk(tmp_path) as desk:
        await desk.live()
        desk.socket.raw(padded(1_000_000))
        await desk.clock.advance(2)
        assert desk.reads == ["orders", "fills"] and len(desk.venue.sockets) == 1
        desk.reads.clear()
        desk.socket.raw(padded(1_000_001))
        await settle()
        assert desk.states[-1] == "waiting" and desk.reads == []


# ---------------------------------------------------------------------------------- the sign-in


@sync
async def test_a_refused_sign_in_is_tried_once_until_the_person_signs_in(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.order("poll-1")
        desk.venue.answer = "refused"
        desk.watch()
        await desk.clock.advance(3600)
        assert len(desk.venue.dials) == 1
        assert desk.states == ["connecting", "signed_out"]
        desk.fill("poll-1")
        assert [fill["client_order_id"] for fill in await desk.poll()] == ["poll-1"]
        assert len(desk.venue.dials) == 1, "a poll is no sign-in"

        desk.venue.answer = "welcome"
        await desk.service.auth(KEY, CREDS)
        await desk.clock.advance(10)
        assert len(desk.venue.dials) == 2 and desk.states[-1] == "live"


@sync
async def test_the_watch_never_asks_for_a_one_time_code(tmp_path: Path) -> None:
    async with Desk(tmp_path, cls=FakeOtpConnector, sign_in=False) as desk:
        desk.watch()
        await desk.clock.advance(60)
        assert desk.states == ["connecting", "signed_out"] and desk.venue.dials == []
        await desk.service.auth(desk.key)
        await desk.service.auth(desk.key, {"otp": OTP_CODE})
        await desk.clock.advance(10)
        assert desk.states[-1] == "live"


# --------------------------------------------------------------------- messages, and the caller


@sync
async def test_an_unreadable_message_is_counted_and_its_text_goes_nowhere(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    word = "PLAINTEXT-7781"
    async with Desk(tmp_path) as desk:
        with caplog.at_level(logging.DEBUG):
            await desk.live()
            desk.socket.raw(f"{word} is no JSON")
            desk.socket.raw(b"\xff" + word.encode())
            desk.socket.say(type=word)
            desk.socket.say(type="error", text=word)
            desk.socket.say(type="account")
            await desk.clock.advance(3)
        assert desk.updates[-1].skipped == 4 and desk.updates[-1].account is not None
        assert len(desk.venue.sockets) == 1
    assert "messages skipped" in caplog.text
    assert word not in caplog.text and CREDS["api_secret"] not in caplog.text
    assert not any(nonce in caplog.text for nonce in desk.venue.nonces)


@sync
async def test_a_connector_without_a_stream_is_never_asked(tmp_path: Path) -> None:
    asked: list[str] = []

    class Plain(FakeConnector):
        id = "plain"
        capabilities = replace(FakeConnector.capabilities, supports_stream=False)

        def stream_url(self) -> str:
            asked.append("stream_url")
            return FAKE_URL

    async with Desk(tmp_path, cls=Plain) as desk:
        with pytest.raises(ConnectorConfigError, match="has no event stream"):
            await desk.watch()
        assert asked == [] and desk.venue.dials == []
        assert await desk.service.open_orders(desk.key) == []


@sync
async def test_a_flag_without_the_methods_is_refused(tmp_path: Path) -> None:
    class Bare(FakeConnector):
        id = "bare"
        stream_read = None  # type: ignore[assignment]

    async with Desk(tmp_path, cls=Bare) as desk:
        with pytest.raises(ConnectorConfigError, match="lacks a method of StreamsEvents"):
            await desk.watch()
        assert desk.venue.dials == []


@sync
async def test_the_words_of_a_connector_are_checked(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:

        def fails(now: Any) -> list[str]:
            raise RuntimeError("PLAINTEXT-7781")

        desk.connector.stream_hello = fails
        with pytest.raises(ConnectorConfigError) as caught:
            await desk.watch()
        assert "RuntimeError" in str(caught.value) and "7781" not in str(caught.value)
        desk.connector.stream_hello = lambda now: "one text"
        with pytest.raises(ConnectorConfigError, match="a list of strings"):
            await desk.watch()
        assert desk.venue.dials == []
    with pytest.raises(TypeError):
        StreamAnswer(events=("filled",))  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        StreamAnswer(reply=(b"pong",))  # type: ignore[arg-type]
    assert StreamAnswer(fault=StreamFault.VENUE_ERROR).events == ()


@sync
async def test_one_connection_for_an_account_and_a_process(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        first = desk.task
        with pytest.raises(ConnectorConfigError, match="already watched"):
            await desk.watch()
        assert len(desk.venue.sockets) == 1
        assert first is not None
        first.cancel()
        await settle()
        assert desk.socket.closed
        await desk.live()
        assert len(desk.venue.sockets) == 2


@sync
async def test_closing_the_service_ends_the_watch(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        await desk.live()
        await desk.service.aclose()
        assert desk.task is not None
        await desk.task
        assert desk.socket.closed and desk.clock.waits == []


@sync
async def test_the_caller_may_fail_or_close_the_service(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        seen: list[stream.WatchUpdate] = []

        async def on_change(update: stream.WatchUpdate) -> None:
            seen.append(update)
            if update.account is not None:
                await desk.service.aclose()
            raise RuntimeError("the caller's own error")

        desk.on_change = on_change
        task = desk.watch()
        await desk.clock.advance(3)
        await task
        assert seen[-1].account is not None and desk.socket.closed


@sync
async def test_the_event_of_an_update_names_a_part_and_no_figure(tmp_path: Path) -> None:
    told: list[Any] = []
    async with Desk(tmp_path, symbols=("BTCUSDT",)) as desk:
        await desk.order("part-1")
        desk.on_change = lambda update: told.append(stream.watch_event(update))
        desk.watch()
        await desk.clock.advance(2)
        assert told == [
            ("state", {"state": "connecting"}),
            ("state", {"state": "live"}),
            ("changed", {"parts": ["orders"]}),
            ("changed", {"parts": ["account"]}),
        ]
        told.clear()
        touch = {"bid": "1", "ask": "2", "bid_size": "1", "ask_size": "1"}
        desk.socket.say(type="quote", symbol="BTCUSDT", **touch)
        desk.socket.say(type="rules", symbol="BTCUSDT", floor="1", ceiling="2", halted=True)
        await settle()
        assert told == [None, None]
        desk.socket.drop()
        await settle()
        assert told[2:] == [("state", {"state": "waiting", "retry_in": 1})]


@sync
async def test_a_read_that_fails_after_some_fills_is_told_once(tmp_path: Path) -> None:
    async with Desk(tmp_path) as desk:
        for name in ("page-1", "page-2", "page-3"):
            await desk.order(name)
        await desk.live()
        read, calls = desk.connector.fills_since, []

        async def second_fails(*args: Any) -> Any:
            calls.append(args)
            if len(calls) == 2:
                raise RateLimited(retry_after=1)
            return await read(*args)

        desk.connector.fills_since = second_fails
        for name in ("page-1", "page-2", "page-3"):
            desk.fill(name)
        desk.updates.clear()
        desk.socket.say(type="order", id="x", filled="1")
        await desk.clock.advance(10)
        events = [stream.watch_event(update) for update in desk.updates]
        assert events == [None, ("changed", {"parts": ["orders"]})]
        assert len(desk.journal()) == 3


# --------------------------------------------------------- functional: a server on 127.0.0.1


class LocalVenue:
    """A WebSocket server on this machine that speaks the fake's words."""

    def __init__(self) -> None:
        self.signed_in = asyncio.Event()
        self.nonces: list[str] = []
        self.connections: list[ws_server.ServerConnection] = []

    async def serve(self, connection: ws_server.ServerConnection) -> None:
        self.connections.append(connection)
        async for message in connection:
            said = json.loads(message)
            if said["op"] == "auth":
                self.nonces.append(said["nonce"])
                await connection.send(json.dumps({"type": "welcome"}))
            elif said["op"] == "subscribe":
                self.signed_in.set()

    @asynccontextmanager
    async def running(self) -> AsyncIterator[str]:
        async with ws_server.serve(self.serve, "127.0.0.1", 0) as running:
            port = next(iter(running.sockets)).getsockname()[1]
            yield f"ws://127.0.0.1:{port}"


async def _until(done: Any) -> None:
    async with asyncio.timeout(20):
        while not done():
            await asyncio.sleep(0.01)


def _rows(service: ConnectorService) -> list[dict[str, Any]]:
    rows, unreadable = service.fill_journal(KEY).read()
    assert unreadable == 0
    return [{key: row[key] for key in row if key != "read_at"} for row in rows]


async def _day(home: Path, monkeypatch: pytest.MonkeyPatch, *, watched: bool) -> dict[str, Any]:
    """Two orders filled at the venue, the second after the server is gone for good."""
    monkeypatch.setenv("VT_HOME", str(home))
    monkeypatch.setattr(stream, "GATHER_SECONDS", 0.05)
    clock = [T0]
    service = ConnectorService(home, store=MemoryStore(), clock=lambda: clock[0])
    updates: list[stream.WatchUpdate] = []
    local = LocalVenue()
    result: dict[str, Any] = {}

    async def poll() -> None:
        cursor = None
        await service.open_orders(KEY)
        while (page := await service.fills(KEY, cursor))["fills"]:
            cursor = page["cursor"]

    async def order(name: str) -> None:
        request = {
            "client_order_id": name,
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "LIMIT",
            "qty": "300",
            "limit_price": "1",
            "tif": "GTC",
        }
        await service.submit(KEY, request, dry_run=False)
        clock[0] += timedelta(seconds=1)
        service._open[KEY].transport.fill_one([name])  # type: ignore[attr-defined]

    async with service:
        service.add_account(
            KEY,
            environment="sandbox",
            fields=CREDS,
            max_order_value="1000",
            caps_currency="USDT",
        )
        await service.auth(KEY)
        async with local.running() as url:
            if watched:
                dial = stream.dial
                asked: list[str] = []

                async def here(address: str) -> stream.Socket:
                    asked.append(address)
                    return await dial(url)

                monkeypatch.setattr(stream, "dial", here)
                task = asyncio.ensure_future(service.watch(KEY, updates.append, "BTCUSDT"))
                await _until(lambda: any(update.account for update in updates))
                assert asked == [FAKE_URL]
                await order("first")
                await local.connections[0].send(json.dumps({"type": "order", "filled": "300"}))
                await _until(lambda: len(_rows(service)) == 1)
            else:
                await order("first")
                await poll()
        if watched:
            await _until(lambda: updates[-1].state is stream.WatchState.WAITING)
        await order("second")
        await poll()
        result["rows"] = _rows(service)
        result["orders"] = await service.open_orders(KEY)
        result["account"] = await service.account_snapshot(KEY)
    if watched:
        await task
    return result


@sync
async def test_a_day_with_the_stream_ends_as_a_day_of_polling(tmp_path: Path) -> None:
    with pytest.MonkeyPatch.context() as patch:
        watched = await _day(tmp_path / "watched", patch, watched=True)
    with pytest.MonkeyPatch.context() as patch:
        polled = await _day(tmp_path / "polled", patch, watched=False)
    assert [row["client_order_id"] for row in watched["rows"]] == ["first", "second"]
    assert watched == polled


@sync
async def test_a_redirect_is_not_followed_and_a_proxy_is_not_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reached: list[str] = []

    async def target(connection: ws_server.ServerConnection) -> None:
        reached.append("target")

    async with ws_server.serve(target, "127.0.0.1", 0) as other:
        port = next(iter(other.sockets)).getsockname()[1]

        def moved(connection: Any, request: Any) -> Any:
            answer = connection.respond(http.HTTPStatus.FOUND, "")
            answer.headers["Location"] = f"ws://127.0.0.1:{port}"
            return answer

        async with ws_server.serve(target, "127.0.0.1", 0, process_request=moved) as first:
            here = next(iter(first.sockets)).getsockname()[1]
            with pytest.raises(Exception, match="302"):
                await stream.dial(f"ws://127.0.0.1:{here}")
        assert reached == []
        for name in ("http_proxy", "https_proxy", "all_proxy", "ws_proxy", "wss_proxy"):
            monkeypatch.setenv(name, "http://127.0.0.1:9")  # nothing listens there
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("NO_PROXY", raising=False)
        socket = await stream.dial(f"ws://127.0.0.1:{port}")
        await socket.close()
        assert reached == ["target"]


@sync
async def test_the_real_socket_refuses_a_message_over_the_limit() -> None:
    sizes = [stream.MAX_MESSAGE_BYTES, stream.MAX_MESSAGE_BYTES + 1]

    async def talk(connection: ws_server.ServerConnection) -> None:
        for size in sizes:
            await connection.send("x" * size)
        await connection.wait_closed()

    async with ws_server.serve(talk, "127.0.0.1", 0) as running:
        port = next(iter(running.sockets)).getsockname()[1]
        socket = await stream.dial(f"ws://127.0.0.1:{port}")
        assert len(await socket.recv()) == stream.MAX_MESSAGE_BYTES
        with pytest.raises(Exception, match="1009"):
            await socket.recv()
        await socket.close()


@sync
async def test_the_real_socket_sends_an_empty_ping_and_leaves_a_silent_venue_in_time() -> None:
    """The far end answers the ping frame and then no close frame: the close does not wait for it."""
    frames: list[tuple[int, bytes]] = []

    async def silent(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        key = next(
            line.split(b": ", 1)[1]
            for line in head.split(b"\r\n")
            if line.lower().startswith(b"sec-websocket-key")
        )
        accept = base64.b64encode(
            hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()  # noqa: S324
        )
        writer.write(
            b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Accept: " + accept + b"\r\n\r\n"
        )
        with contextlib.suppress(asyncio.IncompleteReadError, ConnectionError):
            while True:
                first, size = await reader.readexactly(2)
                await reader.readexactly(4)  # the mask; every frame here is short
                frames.append((first & 0x0F, await reader.readexactly(size & 0x7F)))
                if frames[-1][0] == 9:
                    writer.write(b"\x8a\x00")  # an empty pong
        writer.close()

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        socket = await stream.dial(f"ws://127.0.0.1:{port}")
        async with asyncio.timeout(10):
            await (await socket.ping(b""))
        assert frames == [(9, b"")]
        begin = time.monotonic()
        await socket.close()
        assert time.monotonic() - begin < 5
    assert [kind for kind, _ in frames] == [9, 8]
