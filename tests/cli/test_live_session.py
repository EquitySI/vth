"""The live session runner (Spec 33 section 14.8): ``live start``, ``live status``, ``live stop``.

A :class:`World` is one home with a demo account, a followed dataset, an alpha and its paper
evidence, in front of a mock venue. The orders that reach the venue are counted at the transport,
below the demo guard, so "nothing was sent" is a fact about the wire. No test opens a socket.

The property tests read their number of cases from ``LOGIC_CASES`` and name the rule they check.
"""

from __future__ import annotations

import asyncio
import atexit
import functools
import json
import multiprocessing
import os
import shutil
import signal
import sqlite3
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl

import httpx
import polars as pl
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from typer.testing import CliRunner

from vector_trading import _core
from vector_trading.cli.commands.live import _session_text
from vector_trading.cli.main import app as cli_app
from vector_trading.connectors import demo_guard, registry
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.errors import (
    AuthRequired,
    ConnectorConfigError,
    ConnectorError,
    ConstraintViolation,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment, OrderRequest, OrderType, Side
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues.binance import wire as binance_wire
from vector_trading.connectors.venues.binance.testing import BinanceMock
from vector_trading.connectors.venues.binance.testing import ContractCase as BinanceCase
from vector_trading.connectors.venues.binance.wire import venue_client_order_id
from vector_trading.connectors.venues.dnse import wire as dnse_wire
from vector_trading.connectors.venues.dnse.testing import ContractCase as DnseCase
from vector_trading.connectors.venues.dnse.testing import DnseMock
from vector_trading.errors import ConfigError
from vector_trading.services import data as data_service
from vector_trading.services import live, live_process, live_session, live_session_base, paper
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.settings import load_settings
from vector_trading.services.strategies import db as strategy_db
from vector_trading.services.strategies import evidence

CASES = int(os.environ.get("LOGIC_CASES", "10"))
rule = settings(
    max_examples=CASES,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)

KEY = "binance-demo:main"
HOUR = timedelta(hours=1)
T0 = datetime(2026, 1, 1, tzinfo=UTC)
#: The values of ``VT_DEMO_ONLY`` that a person could hope turn the runner's check off.
MODES = (None, "", "0", "1", "false", "no", "off")
ALPHA = '''"""A constant weight."""
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="steady", description="A constant weight", lookback=1)
def steady(df: DataFrame, weight: float = 0.1) -> Series:
    return (df["close"] > 0) * weight
'''


class Died(BaseException):
    """The process is gone at this point: nothing after it runs."""


class World:
    """One home, one demo account and the venue behind it."""

    def __init__(self, root: Path) -> None:
        if not root.exists() or not any(root.iterdir()):
            shutil.copytree(template(), root, dirs_exist_ok=True)
        self.home = root
        self.settings = load_settings({"VT_HOME": str(root)})
        self.store = FileStore(root / "connectors", env={})
        self.mock = BinanceMock()
        self.mock.account_body = {
            **self.mock.account_body,
            "balances": [{"asset": "USDT", "free": "100000.0", "locked": "0.0"}],
        }
        self.key = KEY
        self.ahead = timedelta(0)
        self.bars: list[datetime] = [T0 - HOUR * n for n in range(3, 0, -1)]
        self.now = T0 - timedelta(minutes=30)
        #: Called with each request before the venue answers it.
        self.on_request: Callable[[httpx.Request], None] = lambda request: None
        self.reached: list[str] = []
        self.cancel = _core.CancelToken()
        self.gone = False
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.thread: threading.Thread | None = None
        self.outcome: Any = None

    def clock(self) -> datetime:
        return self.now + self.ahead

    # -- the venue --

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.reached.append(f"{request.method} {request.url.path}")
        self.on_request(request)
        self.mock.server_ms = int(self.clock().timestamp() * 1000)
        return self.mock.handler(request)

    def service(self, abandoned: Callable[[], bool], **kwargs: Any) -> ConnectorService:
        return ConnectorService(
            self.home,
            store=self.store,
            clock=self.clock,
            abandoned=abandoned,
            actor="live",
            demo_only=True,
            demo_transport=live_session.SendGate(abandoned, httpx.MockTransport(self.handler)),
            **kwargs,
        )

    def sends(self) -> list[str]:
        """The client order id of every order that reached the venue, in order."""
        return [
            dict(parse_qsl(item.query))["newClientOrderId"]
            for item in self.mock.requests
            if (item.method, item.path) == ("POST", "/api/v3/order")
        ]

    def epochs(self) -> list[int]:
        """The bar of every order that reached the venue: each must be in the send journal."""
        kept = self.service(lambda: True).send_journal(self.key).read()
        names = {venue_client_order_id(name): name for name in kept}
        prefix = self.key.replace(":", "-") + "-"
        return [int(names[sent].removeprefix(prefix).split("-")[0]) for sent in self.sends()]

    # -- the data --

    def _write_bars(self) -> None:
        rows = [(bar, "BTCUSDT", 6e4, 6e4, 6e4, 6e4, 10.0) for bar in self.bars]
        names = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
        frame = pl.DataFrame(rows, schema=names, orient="row")
        frame = frame.with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
        data_service.write_parquet_atomic(frame, self.settings.data_dir / "feed.parquet")

    def bar(self, count: int = 1) -> datetime:
        """``count`` more bars close; the clock is two minutes after the last one."""
        self.bars += [self.bars[-1] + HOUR * (n + 1) for n in range(count)]
        self.now = self.bars[-1] + timedelta(minutes=2)
        self._write_bars()
        return self.bars[-1]

    def paper(self, bars: int, **row: Any) -> None:
        """The paper state holds one session of ``bars`` decided bars."""
        values = {
            "id": "p_00000001",
            "started_at": "2025-12-01T00:00:00Z",
            "alpha": "steady",
            "params": '{"weight": 0.2}',
            "profile": "binance_spot",
            "feed": "dataset:feed:follow",
            "risk": "{}",
            **row,
        }
        with closing(sqlite3.connect(paper.default_db(self.settings))) as conn, conn:
            conn.execute("DELETE FROM sessions")
            conn.execute("DELETE FROM equity")
            conn.execute(
                f"INSERT INTO sessions ({', '.join(values)}) "  # noqa: S608 - fixed names
                f"VALUES ({', '.join('?' * len(values))})",
                tuple(values.values()),
            )
            conn.executemany(
                "INSERT INTO equity (datetime, decided) VALUES (?, 1)",
                [(f"bar {n:04}",) for n in range(bars)],
            )

    # -- the session --

    def options(self, **changes: Any) -> live_session.Options:
        base = live_session.Options(
            target=self.key,
            max_order_value=1_000_000.0,
            alpha="steady",
            dataset="feed",
            poll=0.01,
        )
        return replace(base, **changes)

    def run(self, **changes: Any) -> dict[str, Any]:
        """``live start`` in this thread."""
        return live_session.start(
            self.settings,
            self.options(**changes),
            self.service,
            cancel=self.cancel,
            emit=lambda name, payload: self.events.append((name, payload)),
            gone=lambda: self.gone,
            clock=self.clock,
        )

    def start(self, **changes: Any) -> None:
        """``live start`` in another thread; returns once it is waiting for a bar."""

        def work() -> None:
            try:
                self.outcome = self.run(**changes)
            except BaseException as exc:
                self.outcome = exc

        seen = len(self.events)
        self.outcome = None
        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        self.until(lambda: len(self.events) > seen or self.outcome is not None)

    def until(self, ready: Callable[[], bool], seconds: float = 30.0) -> None:
        end = time.monotonic() + seconds
        while not ready():
            assert time.monotonic() < end, f"nothing came: {self.events[-3:]} {self.outcome!r}"
            time.sleep(0.002)

    def looked(self) -> None:
        """Wait until the runner has dealt with every bar that is there now: a bar is taken when
        two reads agree, and the fourth read comes after it."""
        before = CountingFeed.reads
        self.until(lambda: CountingFeed.reads >= before + 5 or self.outcome is not None)

    def settle(self, bar: datetime) -> None:
        """Wait until ``bar`` is decided or left, or the session is over."""
        name = bar.strftime("%Y-%m-%dT%H:%M:%SZ")

        def ready() -> bool:
            last = self.events[-1][1]["bar"] if self.events else None
            done = last is not None and last["at"] == name and last["state"] != "deciding"
            return done or self.outcome is not None

        self.until(ready)

    def end(self) -> dict[str, Any]:
        """Wait for the session to be over and return its status."""
        assert self.thread is not None
        self.thread.join(30)
        assert not self.thread.is_alive()
        if isinstance(self.outcome, BaseException):
            raise self.outcome
        return dict(self.outcome)

    def status(self) -> dict[str, Any]:
        return live_session.status(self.settings, self.key, clock=self.clock)

    def stop(self) -> dict[str, Any]:
        return live_session.stop(self.settings, self.key, clock=self.clock)

    def document(self) -> AccountDocument:
        connector, _, account = self.key.partition(":")
        found = self.store.load(connector, account)
        assert found is not None
        return found

    @property
    def files(self) -> live_session_base.Files:
        return live_session_base.Files(self.home, live_session.AccountRef.parse(self.key))


@functools.lru_cache
def template() -> Path:
    """A home that is made once: the alpha, the signed-in account, three bars, paper bars."""
    root = Path(tempfile.mkdtemp())
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    (root / "alphas").mkdir()
    (root / "alphas" / "steady.py").write_text(ALPHA)
    load_settings({"VT_HOME": str(root)}).ensure()
    world = World(root)
    world._write_bars()

    async def account() -> None:
        async with world.service(lambda: False) as service:
            service.add_account(
                KEY,
                fields=BinanceCase().credentials(),
                max_order_value="1000000",
                caps_currency="USDT",
            )
            await service.auth(KEY)

    asyncio.run(account())
    with paper.connect(paper.default_db(world.settings)):
        pass
    world.paper(100)
    return root


@contextmanager
def a_world() -> Iterator[World]:
    """A world of one drawn case, gone at its end, with every patch undone."""
    root = Path(tempfile.mkdtemp())
    world = World(root)
    try:
        yield world
    finally:
        world.gone = True
        if world.thread is not None:
            world.thread.join(30)
        shutil.rmtree(root, ignore_errors=True)


class CountingFeed(paper.DatasetFeed):
    """The runner's own feed; it counts how often the dataset was read."""

    reads = 0

    def _batches(self) -> list[paper.Batch]:
        CountingFeed.reads += 1
        return super()._batches()


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(live_session, "DatasetFeed", CountingFeed)
    for name in list(os.environ):
        if name.startswith(("VT_CONNECTORS", "VT_DEMO")) or name in ("VT_CANCEL_FILE", "VT_HOME"):
            monkeypatch.delenv(name)
    # No test cuts the power, and a busy disk makes every state write slow.
    monkeypatch.setattr(os, "fsync", lambda descriptor: None)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    made = World(tmp_path / "home")
    yield made
    made.gone = True
    if made.thread is not None:
        made.thread.join(30)


# -- a session -------------------------------------------------------------------------------------


def test_a_session_replays_bars_sends_once_for_each_and_stops(world: World) -> None:
    world.start()
    for count in range(1, 4):
        world.settle(world.bar())
        assert len(world.sends()) == count
    shown = world.status()
    assert (shown["state"], shown["needs_restart"]) == ("running", False)
    done = world.stop()
    assert (done["state"], done["stop"]["code"]) == ("stopped", "LIVE_SESSION_STOPPED")
    assert world.end() == {**done, "at": world.outcome["at"]}
    assert done["counts"] == {"decided": 3, "skipped": 0, "failed": 0, "orders": 3, "errors": 0}
    assert done["bar"] == {"at": "2026-01-01T02:00:00Z", "state": "done", "reason": None}
    assert world.epochs() == [int(bar.timestamp()) for bar in world.bars[-3:]]
    assert set(world.mock.hosts) == {"demo-api.binance.com"}


def test_the_session_uses_the_settings_of_its_paper_session(world: World) -> None:
    """The paper session ran ``weight = 0.2``; the alpha's own default is 0.1."""
    world.start()
    world.settle(world.bar())
    world.stop()
    (order,) = [item for item in world.mock.requests if item.method == "POST"]
    quantity = Decimal(dict(parse_qsl(order.query))["quantity"])
    assert Decimal("0.32") < quantity * 60000 / 100000 / Decimal("0.6") < Decimal("0.34")


def test_every_order_is_audited_with_the_live_actor(world: World) -> None:
    world.start()
    world.settle(world.bar())
    world.stop()
    rows = world.service(lambda: True).audit(KEY).read()
    assert [(row["action"], row["actor"], row["sent"]) for row in rows] == [
        ("submit", "live", True)
    ]


def test_bars_that_exist_at_the_start_are_never_decided(world: World) -> None:
    world.bar()
    world.start()
    world.looked()
    world.stop()
    assert world.sends() == [] and world.end()["bar"] is None


def test_only_the_newest_of_many_late_bars_is_decided(world: World) -> None:
    """The PC slept: five bars came at once, and four of them are the past."""
    world.start()
    world.settle(world.bar(5))
    world.stop()
    assert world.epochs() == [int(world.bars[-1].timestamp())]
    assert world.end()["counts"]["skipped"] == 4


def test_a_bar_older_than_two_intervals_is_left(world: World) -> None:
    world.start()
    world.ahead = HOUR * 3
    world.settle(world.bar())
    world.stop()
    assert world.sends() == [] and world.end()["counts"]["skipped"] == 1


def test_a_bar_that_live_run_already_sent_is_left(world: World) -> None:
    world.start()
    world.on_request = lambda request: None
    bar = world.bars[-1] + HOUR
    world.service(lambda: False).send_journal(KEY).reserve(
        live.client_order_id(live_session.AccountRef.parse(KEY), bar, "BTCUSDT", 1),
        world.clock(),
        Decimal("1"),
        OrderRequest("x", "BTCUSDT", Side.BUY, OrderType.MARKET, Decimal("1")).to_dict(),
    )
    world.settle(world.bar())
    world.stop()
    assert world.sends() == []
    assert world.end()["bar"]["reason"] == "an order of it was already sent"


# -- LIV-R1: one bar at most once ------------------------------------------------------------------

STEPS = st.lists(
    st.sampled_from(("bar", "late bars", "restart", "die before", "die after", "die in the claim")),
    min_size=1,
    max_size=5,
)


@rule
@given(steps=STEPS)
def test_liv_r1_one_bar_is_decided_and_sent_at_most_once(steps: list[str]) -> None:
    """LIV-R1 over any order of bars, restarts and deaths of the process.

    ``die before`` ends the process at the first request of a bar, ``die after`` while the venue
    holds the order and its answer is lost, ``die in the claim`` between the claim and the
    decision. A death leaves the state file as it was; the next session starts from it.
    """
    with a_world() as world, pytest.MonkeyPatch.context() as patch:
        decided: Counter[datetime] = Counter()
        real_run, real_finish = live.run_live, live_session._Runner._finish
        dying = {"at": ""}

        async def spy(*args: Any, **kwargs: Any) -> dict[str, Any]:
            decided[kwargs["bar"]] += 1
            if dying["at"] == "die in the claim":
                raise Died
            return await real_run(*args, **kwargs)

        def finish(self: Any, ended: Any) -> None:
            if not dying["at"]:  # a dead process writes nothing more
                real_finish(self, ended)

        def raised(self: Any, bar: datetime, exc: BaseException) -> None:
            raise exc

        def on_request(request: httpx.Request) -> None:
            if dying["at"] == "die before":
                raise Died
            if dying["at"] == "die after" and request.method == "POST":
                world.mock.server_ms = int(world.clock().timestamp() * 1000)
                world.mock.handler(request)
                raise Died

        patch.setattr(live, "run_live", spy)
        patch.setattr(live_session._Runner, "_finish", finish)
        patch.setattr(live_session._Runner, "_raised", raised)
        world.on_request = on_request
        world.start()
        for step in steps:
            if step.startswith("die"):
                dying["at"] = step
                world.bar()
                world.until(lambda: world.outcome is not None)
                assert isinstance(world.outcome, Died)
                assert world.status()["needs_restart"] is True
                dying["at"] = ""
                world.start()
                world.looked()
            elif step == "restart":
                world.stop()
                world.end()
                world.start()
                world.looked()
            else:
                world.settle(world.bar(3 if step == "late bars" else 1))
        world.stop()
        world.end()
        assert all(count == 1 for count in decided.values()), decided
        assert all(count == 1 for count in Counter(world.sends()).values()), world.sends()
        assert all(count == 1 for count in Counter(world.epochs()).values())


# -- LIV-R2: nothing after a stop ------------------------------------------------------------------


@rule
@given(
    at=st.integers(min_value=1, max_value=14),
    how=st.sampled_from(("stop", "cancel", "gone", "halt")),
)
def test_liv_r2_nothing_is_sent_after_a_stop(at: int, how: str) -> None:
    """LIV-R2: the stop comes at any request of the bars; no later request is an order."""
    with a_world() as world:
        seen = {"requests": 0, "stopped at": 0}

        def on_request(request: httpx.Request) -> None:
            seen["requests"] += 1
            if seen["requests"] == at:
                seen["stopped at"] = len(world.reached)
                if how == "stop":
                    world.files.stop.write_bytes(b"stop\n")
                elif how == "cancel":
                    world.cancel.cancel()
                elif how == "gone":
                    world.gone = True
                else:
                    world.service(lambda: True).halt(KEY, "stop now")

        world.on_request = on_request
        world.start()
        for _ in range(3):
            if world.outcome is None:
                world.settle(world.bar())
        world.until(lambda: world.outcome is not None)
        ended = world.end()
        after = world.reached[seen["stopped at"] :]
        assert seen["stopped at"] and "POST /api/v3/order" not in after, after
        assert ended["state"] == "stopped" and ended["bar"]["state"] != "deciding"
        code = "LIVE_SESSION_HALTED" if how == "halt" else "LIVE_SESSION_STOPPED"
        assert ended["stop"]["code"] == code


def test_a_stop_during_a_send_keeps_the_answer_of_that_order(world: World) -> None:
    world.on_request = lambda request: (
        world.files.stop.write_bytes(b"stop\n") if request.method == "POST" else None
    )
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    ended = world.end()
    assert ended["stop"]["code"] == "LIVE_SESSION_STOPPED"
    assert (ended["bar"]["state"], ended["counts"]["orders"]) == ("done", 1)
    (row,) = world.service(lambda: True).audit(KEY).read()
    assert row["result"]["status"] == "FILLED"
    world.bar()
    time.sleep(0.1)
    assert len(world.sends()) == 1


# -- LIV-R3: nothing when the demo check refuses ---------------------------------------------------


def a_live_account(world: World, patch: pytest.MonkeyPatch) -> None:
    world.store.save(replace(world.document(), environment=Environment.LIVE, live_enabled=True))


def an_unknown_connector(world: World, patch: pytest.MonkeyPatch) -> None:
    def nobody(connector: str, environment: Any, available: Any = None) -> Any:
        raise ConnectorConfigError(f"connector '{connector}' is not registered.", field="connector")

    patch.setattr(registry, "resolve_account", nobody)


def a_changed_endpoint(world: World, patch: pytest.MonkeyPatch) -> None:
    from vector_trading.connectors.venues.binance.demo import BinanceDemo

    urls = {Environment.SANDBOX: "https://api.binance.com"}
    patch.setattr(BinanceDemo, "base_urls", urls)


def a_connector_that_resolves_elsewhere(world: World, patch: pytest.MonkeyPatch) -> None:
    """The class still names the demo host; the open connector would use another one."""
    from vector_trading.connectors.venues.binance.demo import BinanceDemo

    patch.setattr(
        BinanceDemo, "resolve_base_url", lambda self, environment: "https://api.binance.com"
    )


def an_unreadable_account(world: World, patch: pytest.MonkeyPatch) -> None:
    connector, _, account = world.key.partition(":")
    world.store.path(connector, account).write_bytes(b"not a document")


def a_removed_account(world: World, patch: pytest.MonkeyPatch) -> None:
    world.store.delete(*world.key.split(":"))


CHANGES = (
    a_live_account,
    an_unknown_connector,
    a_changed_endpoint,
    an_unreadable_account,
    a_removed_account,
)
REFUSED = ("LIVE_SESSION_DEMO_ONLY", "LIVE_SESSION_STATE")


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("change", CHANGES, ids=lambda f: f.__name__)
def test_a_start_is_refused_and_reaches_nothing(
    world: World, monkeypatch: pytest.MonkeyPatch, change: Any, mode: str | None
) -> None:
    if mode is not None:
        monkeypatch.setenv("VT_DEMO_ONLY", mode)
    change(world, monkeypatch)
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    assert caught.value.code in REFUSED
    if change in (a_live_account, an_unknown_connector, a_changed_endpoint):
        assert caught.value.code == "LIVE_SESSION_DEMO_ONLY"
        assert caught.value.details["reason"] == "demo_only"
    assert world.reached == [] and not world.files.state.exists() and not world.files.lock.exists()


@rule
@given(
    at=st.integers(min_value=1, max_value=8),
    change=st.sampled_from((*CHANGES, a_connector_that_resolves_elsewhere)),
    mode=st.sampled_from(MODES),
)
def test_liv_r3_nothing_is_sent_once_the_demo_check_refuses(
    at: int, change: Any, mode: str | None
) -> None:
    """LIV-R3: the account stops being a demo account at any request of the first two bars."""
    with a_world() as world, pytest.MonkeyPatch.context() as patch:
        if mode is not None:
            patch.setenv("VT_DEMO_ONLY", mode)
        seen = {"requests": 0, "changed at": 0}

        def on_request(request: httpx.Request) -> None:
            seen["requests"] += 1
            if seen["requests"] == at:
                seen["changed at"] = len(world.reached)
                change(world, patch)

        world.on_request = on_request
        world.start()
        for _ in range(4):
            if world.outcome is None:
                world.settle(world.bar())
        world.until(lambda: world.outcome is not None)
        after = world.reached[seen["changed at"] :]
        assert seen["changed at"] and "POST /api/v3/order" not in after, after
        assert world.end()["stop"]["code"] in REFUSED
        assert set(world.mock.hosts) == {"demo-api.binance.com"}


@pytest.mark.parametrize("change", CHANGES, ids=lambda f: f.__name__)
def test_an_account_that_changes_between_two_bars_ends_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, change: Any
) -> None:
    world.start()
    world.settle(world.bar())
    change(world, monkeypatch)
    world.until(lambda: world.outcome is not None)
    world.bar()
    assert world.end()["stop"]["code"] in REFUSED and len(world.sends()) == 1


@pytest.mark.parametrize("connector", ["fake", "binance-sandbox", "dnse-sandbox", "okx-sandbox"])
def test_the_demo_check_allows_the_listed_demo_connectors_only(
    connector: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    document = AccountDocument(
        connector=connector,
        account="main",
        environment=Environment.SANDBOX,
        created_at=T0,
        updated_at=T0,
    )
    if connector in demo_guard.DEMO_ENDPOINTS:
        live_session.require_demo_account(document)
        document = replace(document, environment=Environment.LIVE)
    with pytest.raises(live_session.SessionRefused) as caught:
        live_session.require_demo_account(document)
    assert caught.value.code == "LIVE_SESSION_DEMO_ONLY"


def test_the_demo_check_refuses_no_account_and_a_foreign_class(
    monkeypatch: pytest.MonkeyPatch, world: World
) -> None:
    with pytest.raises(live_session.SessionRefused):
        live_session.require_demo_account(None)

    class Mine(FakeConnector):
        id = "binance-demo"

    monkeypatch.setattr(registry, "resolve_account", lambda *a, **k: Mine)
    with pytest.raises(live_session.SessionRefused):
        live_session.require_demo_account(world.document())


def test_a_service_that_is_not_in_demo_only_mode_is_refused(world: World) -> None:
    def plain(abandoned: Callable[[], bool]) -> ConnectorService:
        return ConnectorService(world.home, store=world.store, clock=world.clock)

    with pytest.raises(live_session.SessionRefused) as caught:
        live_session.start(world.settings, world.options(), plain, cancel=world.cancel)
    assert caught.value.code == "LIVE_SESSION_DEMO_ONLY"


# -- LIV-R4: one runner for an account -------------------------------------------------------------


def _child(home: str, ready: Any, answers: Any) -> None:
    """One process of the race: start a session and tell how it went."""
    world = World(Path(home))
    ready.wait(60)
    world.start()
    if isinstance(world.outcome, live_session.SessionRefused):
        answers.put(world.outcome.code)
        return
    answers.put("running")
    world.until(lambda: world.outcome is not None, seconds=60)


def test_two_processes_cannot_both_run_a_session(world: World) -> None:
    context = multiprocessing.get_context("spawn")
    ready, answers = context.Event(), context.Queue()
    children = [
        context.Process(target=_child, args=(str(world.home), ready, answers)) for _ in range(3)
    ]
    for child in children:
        child.start()
    try:
        ready.set()
        found = sorted(answers.get(timeout=90) for _ in children)
        assert found == ["LIVE_SESSION_RUNNING", "LIVE_SESSION_RUNNING", "running"]
        assert world.status()["state"] == "running"
        with pytest.raises(live_session.SessionRefused) as caught:
            world.run()
        assert caught.value.code == "LIVE_SESSION_RUNNING"
        assert world.stop()["state"] == "stopped"
    finally:
        for child in children:
            child.join(30)
            if child.is_alive():
                child.kill()


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL")
def test_a_killed_process_leaves_a_session_that_needs_a_restart(world: World) -> None:
    """vth or the PC restarted: the status says stopped, and nothing starts by itself."""
    context = multiprocessing.get_context("spawn")
    ready, answers = context.Event(), context.Queue()
    child = context.Process(target=_child, args=(str(world.home), ready, answers))
    child.start()
    ready.set()
    assert answers.get(timeout=90) == "running"
    os.kill(child.pid or 0, signal.SIGKILL)
    child.join(30)
    shown = world.status()
    assert (shown["state"], shown["needs_restart"]) == ("stopped", True)
    assert shown["stop"]["code"] == "LIVE_SESSION_INTERRUPTED"
    assert world.stop() == shown
    world.start()
    assert (world.status()["state"], world.status()["needs_restart"]) == ("running", False)


def test_a_death_in_the_middle_of_a_bar_names_the_bar(world: World) -> None:
    state = {
        **live_session_base.EMPTY,
        "v": 1,
        "state": "running",
        "session": "l_00000001",
        "bar": {"at": "2026-01-01T00:00:00Z", "state": "deciding", "reason": None},
    }
    world.files.write(state)
    shown = world.status()
    assert shown["needs_restart"] and "2026-01-01T00:00:00Z" in shown["stop"]["message"]
    # The bar shows up again in the dataset after the restart: it stays undecided.
    world.start()
    world.bar()
    world.looked()
    world.stop()
    assert world.sends() == []


# -- LIV-R5: stop on what cannot be classified -----------------------------------------------------


def _answer(status: int, body: Any) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(status, content=body)


UNKNOWN: dict[str, Callable[[httpx.Request], httpx.Response]] = {
    "an empty answer": _answer(200, b""),
    "not JSON": _answer(200, b"<html>"),
    "a list": _answer(200, b"[]"),
    "no status": _answer(200, b'{"orderId": 1}'),
    "a word nobody knows": _answer(200, b'{"orderId": 1, "status": "WAT", "symbol": "BTCUSDT"}'),
    "a server error": _answer(500, b"{}"),
    "a gateway error": _answer(503, b""),
    "an odd status": _answer(302, b""),
}


@rule
@given(name=st.sampled_from(sorted(UNKNOWN)), bars=st.integers(min_value=0, max_value=2))
def test_liv_r5_an_answer_nobody_can_read_ends_the_session(name: str, bars: int) -> None:
    """LIV-R5: the venue answers an order with neither a success nor a known error."""
    with a_world() as world:
        world.start()
        for _ in range(bars):
            world.settle(world.bar())
        real = world.handler

        def handler(request: httpx.Request) -> httpx.Response:
            answer = real(request)
            return UNKNOWN[name](request) if request.method == "POST" else answer

        world.handler = handler  # type: ignore[method-assign]
        world.bar()
        world.until(lambda: world.outcome is not None)
        ended = world.end()
        world.bar()
        assert len(world.sends()) == bars + 1
        assert ended["state"] == "stopped" and ended["stop"]["code"] == "LIVE_SESSION_ERROR"
        assert ended["bar"]["state"] == "unsettled"


@pytest.mark.parametrize(
    "error", [RuntimeError("secret-word"), KeyError("x"), OSError(5, "io"), Died("x")]
)
def test_an_unexpected_exception_ends_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(live, "run_live", broken)
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    ended = world.end()
    assert (ended["stop"]["code"], ended["stop"]["cause"]) == (
        "LIVE_SESSION_ERROR",
        type(error).__name__,
    )
    assert "secret-word" not in json.dumps(ended) and world.sends() == []


@pytest.mark.parametrize(
    "report",
    [None, {}, [], {"orders": [], "errors": []}, {"orders": 1, "errors": 2}, "ok"],
    ids=str,
)
def test_a_report_that_cannot_be_read_ends_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, report: Any
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        return report

    monkeypatch.setattr(live, "run_live", broken)
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["cause"] == "REPORT"


@pytest.mark.parametrize("blocks", [False, True], ids=["waits", "blocks its thread"])
def test_a_call_that_hangs_is_left_and_sends_nothing_later(world: World, blocks: bool) -> None:
    """The venue hangs before the order; when it answers at last, the order is not sent."""
    free = threading.Event()

    def on_request(request: httpx.Request) -> None:
        if request.url.path.endswith("bookTicker"):
            free.wait(20)

    if not blocks:
        real = world.handler

        async def slow(request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("bookTicker"):
                await asyncio.sleep(20)
            return real(request)

        world.handler = slow  # type: ignore[method-assign, assignment]
    else:
        world.on_request = on_request
    world.start(bar_timeout=0.5)
    world.bar()
    world.until(lambda: world.outcome is not None)
    ended = world.end()
    assert (ended["stop"]["code"], ended["bar"]["state"]) == ("LIVE_SESSION_TIMEOUT", "unsettled")
    free.set()
    time.sleep(0.5)
    assert world.sends() == []


def test_a_bar_that_fails_before_an_order_goes_on_but_not_forever(world: World) -> None:
    """No answer to a read: the next bar goes on; the third failure in a row ends the session."""

    def down(request: httpx.Request) -> None:
        if request.url.path.endswith("/account"):
            world.mock.inject("unavailable")

    world.start()
    world.on_request = down
    world.settle(world.bar())
    assert world.status()["bar"] == {
        "at": "2026-01-01T00:00:00Z",
        "state": "failed",
        "reason": "VENUE_UNAVAILABLE",
        "message": "Binance is unavailable (HTTP 503 (-1008))",
    }
    world.on_request = lambda request: None
    world.settle(world.bar())
    assert len(world.sends()) == 1
    world.on_request = down
    for _ in range(3):
        world.settle(world.bar())
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["code"] == "LIVE_SESSION_FAILING" and len(world.sends()) == 1


def test_a_rejected_order_is_not_sent_again_and_the_next_bar_goes_on(world: World) -> None:
    world.start()
    world.mock.inject("rejected")
    world.settle(world.bar())
    assert world.status()["bar"]["reason"] == "ORDER_REJECTED" and len(world.sends()) == 1
    world.settle(world.bar())
    assert len(world.sends()) == 2
    assert world.stop()["counts"]["decided"] == 1


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (UnknownOrderState("?", client_order_id="x"), "LIVE_SESSION_ERROR"),
        (VenueUnavailable("?"), "LIVE_SESSION_ERROR"),
        (AuthRequired(), "LIVE_SESSION_SIGN_IN"),
        (ConfigError("the bar is not there"), "LIVE_SESSION_ERROR"),
    ],
    ids=lambda item: type(item).__name__ if isinstance(item, Exception) else item,
)
def test_an_error_after_an_order_of_the_bar_ends_the_session(
    world: World, monkeypatch: pytest.MonkeyPatch, error: Exception, code: str
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        ref = live_session.AccountRef.parse(KEY)
        world.service(lambda: False).send_journal(KEY).reserve(
            live.client_order_id(ref, kwargs["bar"], "BTCUSDT", 1),
            world.clock(),
            Decimal("1"),
            OrderRequest("x", "BTCUSDT", Side.BUY, OrderType.MARKET, Decimal("1")).to_dict(),
        )
        raise error

    monkeypatch.setattr(live, "run_live", broken)
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    ended = world.end()
    assert (ended["stop"]["code"], ended["bar"]["state"]) == (code, "unsettled")


# -- the reason a session gives --------------------------------------------------------------------

SPOKEN = ("an order ended", "connectors orders", "after an order")


def the_end(world: World) -> dict[str, Any]:
    """One bar comes and ends the session; what its ``stop`` says."""
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    return dict(world.end()["stop"])


@pytest.mark.parametrize(
    ("error", "said", "kept"),
    [
        (
            ConnectorConfigError(f"account '{KEY}' has no list of these.", field="instruments"),
            "The account has no list of these.",
            True,
        ),
        # Without a field the text is the venue's answer, and it may name an account there.
        (ConnectorConfigError("the venue says: account 0001 is closed"), "account 0001", False),
        (ConfigError("the bar is not there"), "the bar is not there", True),
        (RuntimeError("account 0001"), "account 0001", False),
        (UnknownOrderState("account 0001", client_order_id="x"), "account 0001", False),
    ],
    ids=["a check of vth", "a text of the venue", "a config error", "a bug", "an odd code"],
)
def test_a_bar_that_fails_before_an_order_says_so_and_why(
    world: World, monkeypatch: pytest.MonkeyPatch, error: Exception, said: str, kept: bool
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(live, "run_live", broken)
    stop = the_end(world)
    assert stop["code"] == "LIVE_SESSION_ERROR" and world.sends() == []
    assert stop["message"].startswith("no order was sent: the bar failed with ")
    assert getattr(error, "code", type(error).__name__) in stop["message"]
    assert (said in stop["message"]) is kept and KEY not in stop["message"]
    assert not [words for words in SPOKEN if words in stop["message"]]


def test_a_refusal_before_the_send_is_not_an_order_that_ended(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The report of the bar holds the error of a check: no order reached the venue."""

    def check(self: Any, ref: Any, *args: Any, **kwargs: Any) -> None:
        raise ConnectorConfigError(f"account '{ref.key}' has no price.", field="valuation")

    monkeypatch.setattr(ConnectorService, "_check_caps", check)
    stop = the_end(world)
    assert world.sends() == [] and stop["cause"] == "CONNECTOR_CONFIG"
    assert stop["message"] == (
        "no order was sent: the bar failed with CONNECTOR_CONFIG. The account has no price."
    )


def test_a_bar_that_fails_after_an_order_speaks_of_it(world: World) -> None:
    real = world.handler
    world.handler = lambda request: (  # type: ignore[method-assign]
        (real(request), httpx.Response(500, content=b"account 0001"))[1]
        if request.method == "POST"
        else real(request)
    )
    stop = the_end(world)
    assert len(world.sends()) == 1 and stop["cause"] == "ORDER_UNKNOWN"
    assert stop["message"].startswith("an order ended with ORDER_UNKNOWN")
    assert f"'vth connectors orders {KEY}'" in stop["message"]
    assert "no order was sent" not in stop["message"] and "0001" not in stop["message"]


def test_a_journal_that_cannot_be_read_leaves_it_open_whether_an_order_was_sent(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*args: Any, **kwargs: Any) -> Any:
        journal = world.service(lambda: True).send_journal(KEY).path
        journal.write_bytes(b"not a line\n")
        return None  # a report that cannot be read either

    monkeypatch.setattr(live, "run_live", broken)
    said = the_end(world)["message"]
    assert "It is not known whether an order was sent." in said and "no order was" not in said


@pytest.mark.parametrize("sent", [False, True])
def test_a_bar_over_its_time_speaks_of_an_order_only_after_one(world: World, sent: bool) -> None:
    free = threading.Event()

    def on_request(request: httpx.Request) -> None:
        if request.method == "POST" if sent else request.url.path.endswith("bookTicker"):
            free.wait(20)

    world.on_request = on_request
    world.start(bar_timeout=1.0)
    world.bar()
    world.until(lambda: world.outcome is not None)
    free.set()
    stop = world.end()["stop"]
    assert stop["code"] == "LIVE_SESSION_TIMEOUT"
    assert ("No order of it was sent." in stop["message"]) is not sent
    assert ("connectors orders" in stop["message"]) is sent


def test_three_failed_bars_without_an_order_say_that_none_was_sent(world: World) -> None:
    def down(request: httpx.Request) -> None:
        if request.url.path.endswith("/account"):
            world.mock.inject("unavailable")

    world.start()
    world.on_request = down
    for _ in range(3):
        world.settle(world.bar())
    world.until(lambda: world.outcome is not None)
    stop = world.end()["stop"]
    assert (stop["code"], world.sends()) == ("LIVE_SESSION_FAILING", [])
    assert stop["message"].endswith("No order of the last one was sent.")


def dnse_error(status: int, context: dnse_wire.Context) -> ConnectorError:
    """What the connector makes of a DNSE answer whose code and message name an account."""
    said = {"code": "A0001", "venue_message": "account 0001"}
    return dnse_wire.map_error(
        status=status, context=context, account="dnse-sandbox:main", retry=1.0, **said
    )


CLOCK_WORDS = (
    "Binance's clock could not be measured: none of three time requests came back within 1500 ms"
)


@pytest.mark.parametrize("bars", [1, 3])
def test_a_bar_whose_clock_could_not_be_measured_says_so(world: World, bars: int) -> None:
    """Each answer of Binance's clock takes 2 s, so none of the three measures counts."""

    def slow(request: httpx.Request) -> None:
        if request.url.path == "/api/v3/time":
            world.ahead += timedelta(seconds=2)

    world.start()
    world.on_request = slow
    for _ in range(bars):
        world.settle(world.bar())
    bar = world.status()["bar"]
    assert (bar["state"], bar["reason"]) == ("failed", "VENUE_UNAVAILABLE")
    assert bar["message"] == CLOCK_WORDS
    if bars == 1:
        shown = " ".join(_session_text(world.status()).split())
        assert f"failed, VENUE_UNAVAILABLE: {CLOCK_WORDS}" in shown
        world.stop()
        return
    world.until(lambda: world.outcome is not None)
    stop = world.end()["stop"]
    assert (stop["code"], stop["cause"]) == ("LIVE_SESSION_FAILING", "VENUE_UNAVAILABLE")
    assert stop["message"] == (
        f"3 bars in a row failed with VENUE_UNAVAILABLE. The last one: {CLOCK_WORDS}. "
        "No order of the last one was sent."
    )


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (VenueUnavailable("could not reach Binance (ConnectError). Check the network and retry."),
         "could not reach Binance (ConnectError)"),
        (binance_wire.map_error(500, -1001, "account 0001", None, binance_wire.Context.READ),
         "Binance is unavailable (HTTP 500 (-1001))"),
        (VenueUnavailable("DNSE timed out for account 'dnse-sandbox:main'; the outcome is unknown."),
         "DNSE timed out"),
        (dnse_error(500, dnse_wire.Context.SIGNED_READ), "DNSE is unavailable"),
        (dnse_error(429, dnse_wire.Context.SIGNED_READ), "DNSE rate limit reached"),
        (dnse_error(400, dnse_wire.Context.SUBMIT), "DNSE rejected the order"),
        (VenueUnavailable("the venue call failed (KeyError). Retry later."),
         "the venue call failed (KeyError)"),
        (VenueUnavailable("DNSE's holdings of account 'x' cannot be read: '0001' is no number."),
         None),
        (VenueUnavailable("the venue says: account 0001 is closed"), None),
        (binance_wire.map_error(400, -2010, "account 0001", None, binance_wire.Context.SUBMIT),
         "Binance rejected the order (-2010)"),
        (ConstraintViolation("order binance-demo-main-1 is worth 9, above the cap",
                             problems=[{"field": "max_order_value", "message": "account 0001"},
                                       {"field": "account 0001", "message": "x"}]),
         "the order does not pass: max_order_value"),
        (ConstraintViolation("account 0001"), None),
    ],
    ids=lambda value: None if value is None or isinstance(value, str) else type(value).__name__,
)  # fmt: skip
def test_a_failed_bar_says_why_in_words_of_vth_only(
    world: World, monkeypatch: pytest.MonkeyPatch, error: ConnectorError, said: str | None
) -> None:
    """In a report, as the service gives it. A text that vth does not know as its own is left out."""

    async def report(*args: Any, bar: datetime, **kwargs: Any) -> Any:
        first = {**error.to_dict(), "client_order_id": "none"}
        return {"bar": live_session._iso(bar), "account": KEY, "dry_run": False, "orders": [],
                "errors": [first]}  # fmt: skip

    monkeypatch.setattr(live, "run_live", report)
    world.start()
    world.settle(world.bar())
    bar = world.stop()["bar"]
    assert (bar["state"], bar["reason"], bar.get("message")) == ("failed", error.code, said)
    assert "0001" not in str(bar) and "main" not in str(bar)


# -- the clock -------------------------------------------------------------------------------------


def test_a_clock_that_goes_back_ends_the_session(world: World) -> None:
    world.start()
    world.settle(world.bar())
    world.ahead = -HOUR
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["code"] == "LIVE_SESSION_CLOCK" and len(world.sends()) == 1


def test_a_bar_later_than_the_clock_ends_the_session(world: World) -> None:
    world.start()
    world.bars.append(world.bars[-1] + HOUR * 9)
    world._write_bars()
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["code"] == "LIVE_SESSION_CLOCK" and world.sends() == []


def test_a_clock_that_jumps_ahead_in_a_bar_sends_nothing(world: World) -> None:
    """The PC slept in the middle of a decision: the bar is too old at the send."""

    def on_request(request: httpx.Request) -> None:
        if request.url.path.endswith("bookTicker"):
            world.ahead = HOUR * 5

    world.on_request = on_request
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["code"] in ("LIVE_SESSION_CLOCK", "LIVE_SESSION_ERROR")
    assert world.sends() == []


# -- the sign-in of DNSE ---------------------------------------------------------------------------


@pytest.fixture
def dnse(world: World) -> tuple[World, DnseMock]:
    """The same world on ``dnse-sandbox``: signed in with a code, for eight hours."""
    mock = DnseMock()
    world.key = "dnse-sandbox:main"
    mock.clock._now = world.clock()

    def handler(request: httpx.Request) -> httpx.Response:
        world.reached.append(f"{request.method} {request.url.path}")
        world.on_request(request)
        mock.clock._now = world.clock()
        return mock.handler(request)

    world.handler = handler  # type: ignore[method-assign]
    service = world.service(lambda: False)
    service.add_account(
        world.key,
        fields=DnseCase().credentials(),
        max_order_value="200000000000",
        caps_currency="VND",
    )

    async def sign_in() -> None:
        async with service:
            await service.auth(world.key)
            await service.auth(world.key, DnseCase().answers()["otp"])

    asyncio.run(sign_in())
    world.reached.clear()
    return world, mock


def test_a_sign_in_that_ends_between_two_bars_ends_the_session(
    dnse: tuple[World, DnseMock],
) -> None:
    world, mock = dnse
    expires = world.document().session_expires_at()
    assert expires is not None
    world.start()
    assert world.status()["state"] == "running"
    world.now = expires
    world.until(lambda: world.outcome is not None)
    ended = world.end()
    assert ended["stop"]["code"] == "LIVE_SESSION_SIGN_IN"
    assert "vth connectors auth dnse-sandbox:main" in ended["stop"]["message"]
    assert mock.writes == 0 and not [r for r in world.reached if r.startswith("POST")]
    # A start without the sign-in is refused the same way.
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    assert caught.value.code == "LIVE_SESSION_SIGN_IN"


def test_a_sign_in_that_ends_in_the_middle_of_a_bar_sends_nothing(
    dnse: tuple[World, DnseMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The real service gets a DNSE order; the token ends at the last read before the send."""
    world, mock = dnse
    expires = world.document().session_expires_at()
    assert expires is not None
    order = {
        "client_order_id": "x-1",
        "symbol": "HPG",
        "side": "BUY",
        "type": "LIMIT",
        "qty": "100",
        "limit_price": "1000000",
        "tif": "DAY",
    }
    ends = {"now": False}

    async def one_order(settings: Any, *, service: Any, target: str, bar: Any, **rest: Any) -> Any:
        # The time runs out after every check of the service and before the runner's last look.
        real = service._recheck_at_send

        def recheck(*args: Any) -> None:
            real(*args)
            if ends["now"]:
                world.ahead = expires - world.now

        monkeypatch.setattr(service, "_recheck_at_send", recheck)
        await service.submit(target, order, dry_run=False)
        raise AssertionError("the order was sent")

    monkeypatch.setattr(live, "run_live", one_order)
    ends["now"] = True
    world.start()
    world.bar()
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["code"] in ("LIVE_SESSION_SIGN_IN", "LIVE_SESSION_CLOCK")
    assert mock.writes == 0


# -- the start -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "row",
    [
        {"feed": "dataset:feed"},
        {"feed": "dataset:other:follow"},
        {"alpha": "other"},
        {"strategy": "core"},
    ],
    ids=str,
)
def test_paper_evidence_of_something_else_does_not_count(tmp_path: Path, row: Any) -> None:
    world = World(tmp_path / "home")
    world.paper(500, **row)
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    assert caught.value.code == "LIVE_SESSION_NO_EVIDENCE" and world.reached == []


@pytest.mark.parametrize("bars", [0, 99])
def test_a_start_needs_a_hundred_decided_paper_bars(tmp_path: Path, bars: int) -> None:
    world = World(tmp_path / "home")
    world.paper(bars)
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    assert caught.value.code == "LIVE_SESSION_NO_EVIDENCE"
    assert f"{bars} of 100" in str(caught.value) and not world.files.state.exists()


def _paper_problem(world: World, problem: str) -> sqlite3.Connection | None:
    """The paper database cannot be read; the connection that holds it, if one does."""
    path = paper.default_db(world.settings)
    if problem == "damaged":
        path.write_bytes(b"this is no database, and it is longer than the header of one " * 40)
        return None
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    return holder


@pytest.fixture
def short_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """A locked database is given up after 50 ms, not after 5 s."""
    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real(*a, **{**k, "timeout": 0.05}))


@pytest.mark.usefixtures("short_waits")
@pytest.mark.parametrize(
    ("problem", "words"),
    [("locked", "is locked by another program"), ("damaged", "is damaged or unreadable")],
)
def test_a_paper_database_that_cannot_be_read_is_not_zero_bars(
    world: World, problem: str, words: str
) -> None:
    holder = _paper_problem(world, problem)
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    if holder is not None:
        holder.close()
    said = str(caught.value)
    assert caught.value.code == "LIVE_SESSION_NO_EVIDENCE"
    assert "could not be read" in said and words in said
    assert "Nothing was started. Try again." in said
    assert "0 of 100" not in said and "decided bars" not in said and str(world.home) not in said
    assert world.reached == [] and not world.files.state.exists()


@pytest.mark.usefixtures("short_waits")
@pytest.mark.parametrize("bars", [100, 99])
def test_a_locked_paper_database_beside_a_good_one(world: World, bars: int) -> None:
    """Enough bars in the other one start the session as before; too few of them do not."""
    path = paper.default_db(world.settings)
    world.paper(bars)
    shutil.copy(path, path.with_name(f"{path.stem}.1.old"))
    holder = _paper_problem(world, "locked")
    assert holder is not None
    with closing(holder):
        if bars == 100:
            world.start()
            assert world.status()["state"] == "running"
            assert "100 decided bars" in world.status()["evidence"]
            return
        with pytest.raises(live_session.SessionRefused, match="could not be read"):
            world.run()


def test_a_paper_database_of_an_older_vth_still_counts_as_no_evidence(world: World) -> None:
    path = paper.default_db(world.settings)
    path.unlink()
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE other (x)")
    with pytest.raises(live_session.SessionRefused, match="0 of 100 decided bars"):
        world.run()


@pytest.mark.usefixtures("short_waits")
def test_a_version_whose_paper_database_is_locked_is_not_short_of_bars(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    active = {"strategy": "core", "version": 1, "effective_from": "2025-01-01T00:00:00Z"}
    monkeypatch.setattr(
        strategy_db, "assigned", lambda conn, key, at: {"active": active, "rows": [active]}
    )
    monkeypatch.setattr(evidence, "paper_stage", lambda *a: (False, "Paper stage: 0 of 100."))
    options = world.options(alpha=None, dataset=None)
    holder = _paper_problem(world, "locked")
    assert holder is not None
    with closing(holder), pytest.raises(live_session.SessionRefused) as caught:
        live_session.make_plan(world.settings, KEY, options, world.clock())
    assert "the paper stage of core@1 could not be read" in str(caught.value)
    assert "0 of 100" not in str(caught.value)


@pytest.mark.parametrize("passed", [True, False])
def test_an_account_with_a_version_uses_the_paper_gate_of_the_assignment(
    world: World, monkeypatch: pytest.MonkeyPatch, passed: bool
) -> None:
    active = {"strategy": "core", "version": 1, "effective_from": "2025-01-01T00:00:00Z"}
    monkeypatch.setattr(
        strategy_db, "assigned", lambda conn, key, at: {"active": active, "rows": [active]}
    )
    monkeypatch.setattr(strategy_db, "version", lambda *a: {"pins": {"data": {"dataset": "feed"}}})
    monkeypatch.setattr(evidence, "paper_stage", lambda *a: (passed, "Paper stage: words."))
    now = world.clock()
    with pytest.raises(ConfigError, match="pins its data"):
        live_session.make_plan(world.settings, KEY, world.options(), now)
    options = world.options(alpha=None, dataset=None)
    if passed:
        plan = live_session.make_plan(world.settings, KEY, options, now)
        assert (plan.strategy, plan.dataset, plan.alpha) == ("core@1", "feed", "")
    else:
        with pytest.raises(live_session.SessionRefused) as caught:
            live_session.make_plan(world.settings, KEY, options, now)
        assert caught.value.code == "LIVE_SESSION_NO_EVIDENCE"


@pytest.mark.parametrize(
    "changes",
    [
        {"max_order_value": None},
        {"max_order_value": 0.0},
        {"max_order_value": float("nan")},
        {"max_order_value": float("inf")},
        {"max_orders_per_bar": 0},
        {"poll": 0.0},
        {"poll": float("nan")},
        {"alpha": None, "dataset": None},
        {"dataset": None},
    ],
    ids=str,
)
def test_a_start_with_a_bad_option_is_refused(world: World, changes: Any) -> None:
    with pytest.raises(ConfigError):
        world.run(**changes)
    assert world.reached == [] and not world.files.state.exists()


def test_a_start_on_a_halted_account_is_refused(world: World) -> None:
    world.service(lambda: True).halt(KEY, "not now")
    with pytest.raises(live_session.SessionRefused) as caught:
        world.run()
    assert caught.value.code == "LIVE_SESSION_HALTED"


@pytest.mark.parametrize(
    "text", [b"", b"{", b"[]", b"null", b'{"v": 1}', b'{"v": 2, "state": "running"}']
)
def test_a_state_that_cannot_be_read_refuses(world: World, text: bytes) -> None:
    world.files.state.write_bytes(text)
    for call in (world.run, world.status):
        with pytest.raises(live_session.SessionRefused) as caught:
            call()
        assert caught.value.code == "LIVE_SESSION_STATE"
    assert world.reached == [] and world.files.state.read_bytes() == text


def test_a_state_that_cannot_be_written_ends_the_session_before_the_bar(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.start()

    def full(path: Path, data: bytes) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(live_session_base, "atomic_write", full)
    world.bar()
    world.until(lambda: world.outcome is not None)
    assert world.sends() == []
    assert world.status()["needs_restart"] is True


def test_a_stop_request_that_cannot_be_read_counts_as_a_stop(world: World) -> None:
    def denied(path: Any) -> Any:
        raise PermissionError(13, "denied")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "lstat", denied)
        assert world.files.stop_asked() is True
    assert world.files.stop_asked() is False


def test_status_and_stop_without_a_session(world: World) -> None:
    assert world.status()["state"] == "none"
    assert world.stop()["state"] == "none" and not world.files.stop.exists()


def test_a_stop_of_an_earlier_session_does_not_stop_the_next(world: World) -> None:
    world.start()
    world.stop()
    world.end()
    world.start()
    world.settle(world.bar())
    assert len(world.sends()) == 1 and world.status()["state"] == "running"


def test_a_stop_during_the_start_is_kept(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """``live stop`` comes while the start still reads the evidence."""
    real = live_session.make_plan

    def slow(*args: Any) -> Any:
        assert world.status()["state"] == "starting"
        live_session.stop(world.settings, KEY, wait=0, clock=world.clock)
        return real(*args)

    monkeypatch.setattr(live_session, "make_plan", slow)
    world.start()
    world.until(lambda: world.outcome is not None)
    assert world.end()["stop"]["code"] == "LIVE_SESSION_STOPPED"


# -- the commands ----------------------------------------------------------------------------------


def the_command_line(world: World, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Any]:
    """``vth`` on the home of ``world``, with nothing injected but the socket and the clock."""
    from vector_trading.connectors import service as service_module

    monkeypatch.setenv("VT_HOME", str(world.home))
    monkeypatch.setattr(
        httpx, "AsyncHTTPTransport", lambda *a, **k: httpx.MockTransport(world.handler)
    )
    for name in (service_module, live, live_session, live_session_base):
        monkeypatch.setattr(name, "utc_now", world.clock)
    for module in (live_session, live_process):
        for fn in (module.start, module.stop):
            monkeypatch.setitem(fn.__kwdefaults__, "clock", world.clock)
    for fn in (live_session.status, live_process.foreground):
        monkeypatch.setitem(fn.__kwdefaults__, "clock", world.clock)
    monkeypatch.setitem(ConnectorService.__init__.__kwdefaults__, "clock", world.clock)

    return lambda *args: CliRunner().invoke(cli_app, [*args, "--home", str(world.home)])


def test_live_start_on_dnse_names_the_missing_market_data(
    dnse: tuple[World, DnseMock], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sandbox has no list of instruments, so the first bar ends the session."""
    world, mock = dnse
    real = world.handler
    # The sandbox's own answer; the mock lists the instruments of production.
    world.handler = lambda request: (  # type: ignore[method-assign]
        httpx.Response(404, content=b"")
        if request.url.path == "/market/instruments"
        else real(request)
    )
    pbt = the_command_line(world, monkeypatch)
    found: list[Any] = []
    args = ("live", "start", world.key, "-a", "steady", "-d", "feed", "--max-order-value",
            "1000000", "--poll", "0.01", "--foreground", "--json")  # fmt: skip
    runner = threading.Thread(target=lambda: found.append(pbt(*args)), daemon=True)
    runner.start()
    world.until(lambda: world.files.state.exists() or bool(found))
    world.bar()
    runner.join(60)
    (out,) = found
    data = json.loads(out.stdout)["data"]
    assert (out.exit_code, data["stop"]["cause"]) == (1, "CONNECTOR_CONFIG")
    assert "no order was sent" in data["stop"]["message"]
    assert "the sandbox has no market data" in data["stop"]["message"]
    assert "an order ended" not in data["stop"]["message"]
    assert data["counts"]["orders"] == 0 and mock.writes == 0


def test_the_help_of_live_start_says_which_dataset_is_needed() -> None:
    out = CliRunner().invoke(cli_app, ["live", "start", "--help"], env={"COLUMNS": "200"})
    assert "Needed with --alpha: the dataset its paper session followed." in out.stdout
    assert "own data recipe" not in out.stdout


def test_the_commands_on_a_demo_account(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """``live start --foreground --ndjson``, ``live status`` and the stop of a session."""
    pbt = the_command_line(world, monkeypatch)
    found: list[Any] = []
    args = ("live", "start", KEY, "-a", "steady", "-d", "feed", "--max-order-value", "1000000",
            "--poll", "0.01", "--foreground", "--ndjson")  # fmt: skip
    runner = threading.Thread(target=lambda: found.append(pbt(*args)), daemon=True)
    runner.start()
    world.until(lambda: world.files.state.exists())
    world.bar()
    world.until(lambda: len(world.sends()) == 1 or bool(found))
    world.until(lambda: world.status()["bar"]["state"] == "done" or bool(found))
    stopped = live_session.stop(world.settings, KEY)
    runner.join(30)
    (out,) = found
    assert out.exit_code == 0, out.output
    lines = [json.loads(line) for line in out.stdout.splitlines()]
    names = [line["event"] for line in lines]
    assert names == ["start", "session", "bar", "bar", "stopped", "result"]
    assert lines[-1]["data"]["stop"] == stopped["stop"]
    shown = pbt("live", "status", KEY, "--json")
    assert json.loads(shown.stdout)["schema"] == "vt.live.session.v1"
    assert json.loads(shown.stdout)["data"]["state"] == "stopped"
    words = pbt("live", "status", KEY)
    assert "stopped" in words.stdout and "LIVE_SESSION_STOPPED" in words.stdout
    kept = out.stdout + words.stdout + world.files.state.read_text()
    for secret in BinanceCase().credentials().values():
        assert secret not in kept


def test_live_status_prints_the_keys_of_a_session_that_runs_around_the_clock(
    pbt: Callable[..., Any], home: Path
) -> None:
    """Without a session, with the state of the release before, and with a wait on disk."""
    empty = {"wanted": False, "wait": None, "back": {"count": 0, "last_at": None}}

    def shown() -> dict[str, Any]:
        out = pbt("live", "status", KEY, "--json")
        assert out.code == 0 and pbt("live", "status", KEY).code == 0
        data = out.json()["data"]
        assert set(data) == {
            *live_session_base.EMPTY, "account", "state", "needs_restart", "wanted", "at"
        }  # fmt: skip
        return dict(data)

    data = shown()
    assert data["state"] == "none" and {key: data[key] for key in empty} == empty
    files = live_session_base.Files(home, live_session.AccountRef.parse(KEY))
    state = {**live_session_base.EMPTY, "v": 1, "state": "stopped", "session": "l_00000001"}
    before = {key: value for key, value in state.items() if key not in empty}
    files.write(before)
    data = shown()
    assert data["state"] == "stopped" and {key: data[key] for key in empty} == empty
    wait = {"reason": "VENUE", "since": "2026-01-01T00:00:00Z", "next_try": None, "message": "m"}
    files.write({**state, "state": "running", "wait": wait, "back": {"count": 2, "last_at": None}})
    lock = FileLock(files.lock)
    assert lock.try_acquire()
    data = shown()
    lock.release()
    assert (data["state"], data["wait"], data["back"]["count"]) == ("waiting", wait, 2)
    data = shown()
    assert (data["state"], data["wait"], data["needs_restart"]) == ("stopped", None, True)


def test_the_commands_refuse_an_account_that_is_not_a_demo_one(pbt: Callable[..., Any]) -> None:
    creds = json.dumps({"api_key": "key-0123456789", "api_secret": "placeholder-0123456789"})
    assert (
        pbt("connectors", "add", "fake", "--account", "main", "--env", "sandbox",
            "--fields-file", "-", "--json", input=creds).code
        == 0
    )  # fmt: skip
    out = pbt("live", "start", "fake:main", "--max-order-value", "1", "--json")
    assert out.code == 1 and out.json()["error"]["code"] == "LIVE_SESSION_DEMO_ONLY"


def test_every_bot_may_use_the_three_commands_and_no_phone_may() -> None:
    from vector_trading.services.bots import scopes as bots
    from vector_trading.services.remote import scopes as remote
    from vector_trading.services.remote.errors import CommandForbidden
    from vector_trading.services.remote.scopes_nodes import OPERATOR_COMMANDS

    start = ["live", "start", KEY, "--alpha", "a", "--dataset", "d", "--max-order-value", "10",
             "--max-orders-per-bar", "5", "--poll", "5", "--json"]  # fmt: skip
    bot = {"id": "analyst", "platform_access": "read"}
    for argv in (start, ["live", "status", KEY], ["live", "stop", KEY]):
        path = " ".join(argv[:2])
        for origin in ("local", "schedule"):
            assert bots.check_father(argv, origin) == path
            assert bots.check_bot(argv, bot, origin=origin) == path
        assert bots.check_head(argv, bot, "research", ()) == path
        assert path in remote.REFUSED and path not in OPERATOR_COMMANDS
        with pytest.raises(CommandForbidden):
            remote.parse(argv, remote.MOBILE)
    for check in (bots.check_father, lambda argv: bots.check_bot(argv, bot)):
        with pytest.raises(Exception, match="live run"):
            check(["live", "run", "--connector", KEY, "--live"])


@pytest.mark.parametrize("bot", ["father", "analyst"])
def test_no_bot_may_be_the_session_itself(
    world: World, monkeypatch: pytest.MonkeyPatch, bot: str
) -> None:
    pbt = the_command_line(world, monkeypatch)
    monkeypatch.setenv("VT_BOT_ID", bot)
    done = pbt("live", "start", KEY, "-a", "steady", "-d", "feed", "--max-order-value", "10",
               "--foreground", "--json")  # fmt: skip
    assert done.exit_code == 1
    error = json.loads(done.output)["error"]
    assert error["code"] == "BOT_FORBIDDEN" and error["details"]["option"] == "--foreground"
    assert not world.files.state.exists() and world.reached == []


def test_a_reader_that_looks_at_the_lock_does_not_refuse_a_start(world: World) -> None:
    lock = FileLock(world.files.lock)
    assert lock.try_acquire()
    threading.Timer(0.3, lock.release).start()
    world.start()
    assert world.status()["state"] == "running"
