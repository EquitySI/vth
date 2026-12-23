"""The export SSE stream, ``GET /api/v1/export/events`` (Spec 38 section 6).

Streams are driven over raw ASGI, so a test reads frames as they come and chooses when the
client goes away. The feed is the real :class:`Feed` over fake sources; the last tests run a
real server over the real sources of a temporary home.
"""

from __future__ import annotations

import contextlib
import functools
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import anyio
import pytest
import uvicorn
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

from vector_trading.connectors.models import Environment, OrderRequest, OrderType, Side, TimeInForce
from vector_trading.connectors.service import OrderAudit
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.server.export_auth import ExportAuthError
from vector_trading.server.remote import RemoteConfig
from vector_trading.server.routes import export as export_route
from vector_trading.server.routes.export import StreamLimits
from vector_trading.services.export import Feed
from vector_trading.services.export.events import Change, event_from_change
from vector_trading.services.export_keys import KeyStore, export_dir
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom

EVENTS = "/api/v1/export/events"
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=UTC)
AT = "2026-11-29T12:00:00Z"
APP_ORIGIN = "https://app.example"
BOOT = "b0b0b0"
WRONG = "vtk_" + "w" * 43
CANARY = "sk-live-CANARY-0123456789-FAKE"
REBOUND = "rebind.example"
EVIL = "http://evil.example"
CROSS = {"Sec-Fetch-Site": "cross-site"}


class FakeSource:
    """A source whose changes the test queues; the feed thread polls it."""

    def __init__(self, topic: str, snapshot: list[Change] | None = None) -> None:
        self.topic = topic
        self.interval_s = 0.0
        self._snapshot = snapshot or []
        self._pending: list[Change] = []
        self._lock = threading.Lock()

    def push(self, *changes: Change) -> None:
        with self._lock:
            self._pending.extend(changes)

    def poll(self, now: datetime) -> list[Change]:
        with self._lock:
            out, self._pending = self._pending, []
        return out

    def drained(self) -> bool:
        """Whether a poll has taken every queued change."""
        with self._lock:
            return not self._pending

    def recent(self, limit: int, account: str | None) -> list[Change]:
        return []

    def snapshot(self) -> list[Change]:
        return list(self._snapshot)


def _order(cid: str) -> Change:
    return ("order.submit", AT, {"account": "fake:main", "client_order_id": cid, "note": CANARY})


RUN_SNAPSHOT: Change = ("run.state", AT, {"id": "r1", "state": "done", "error": CANARY})


@dataclass
class Setup:
    app: Any
    home: Path
    store: KeyStore
    keys: dict[str, str]
    ids: dict[str, str]
    orders: FakeSource
    runs: FakeSource
    feed: Feed

    @property
    def limits(self) -> StreamLimits:
        limits: StreamLimits = self.app.state.export_streams
        return limits


def _build(home: Path, remote: bool = False, queue_size: int = 1000) -> Setup:
    registry.clear()
    clear_custom()
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    config = RemoteConfig(name="pc", host="127.0.0.1", port=8765) if remote else None
    app = create_app(settings, web_dist=home / "no_ui", remote=config, scheduler=False)
    store = KeyStore(export_dir(home) / "keys.sqlite3")
    keys: dict[str, str] = {}
    ids: dict[str, str] = {}
    for name, topics, origins in (
        ("all", None, [APP_ORIGIN]),
        ("orders", ["orders"], []),
        ("second", None, []),
    ):
        key, plain = store.create(name, topics, origins, None, datetime.now(UTC))
        keys[name] = plain
        ids[name] = key.id
    orders = FakeSource("orders")
    runs = FakeSource("runs", [RUN_SNAPSHOT])
    feed = Feed([orders, runs], boot=BOOT, queue_size=queue_size)
    app.state.export_feed = feed
    return Setup(app, home, store, keys, ids, orders, runs, feed)


@pytest.fixture
def setup(tmp_path: Path) -> Iterator[Setup]:
    built = _build(tmp_path)
    yield built
    built.feed.stop()
    registry.clear()


@pytest.fixture
def fast(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_route, "REVOKE_CHECK_S", 0.05)


# ---------------------------------------------------------------- the raw ASGI client

#: The most a test waits for a frame. A wait ends with the frame, so this only ends a test that
#: fails. The first frame needs the key check, which reads and writes a database file: seconds on
#: a busy disk.
FRAME_WAIT = 60.0


@dataclass
class Stream:
    """One request to the app over raw ASGI; ``text`` grows as the body arrives."""

    app: Any
    url: str
    headers: dict[str, str]
    method: str = "GET"
    raw_path: bytes | None = None
    status: int = 0
    response_headers: dict[str, str] = field(default_factory=dict)
    chunks: list[bytes] = field(default_factory=list)
    done: bool = False
    error: BaseException | None = None
    _gone: anyio.Event | None = None
    _requested: bool = False

    @property
    def text(self) -> str:
        return b"".join(self.chunks).decode("utf-8")

    def json(self) -> dict[str, Any]:
        body: dict[str, Any] = json.loads(self.text)
        return body

    def disconnect(self) -> None:
        assert self._gone is not None
        self._gone.set()

    async def _receive(self) -> dict[str, Any]:
        if not self._requested:
            self._requested = True
            return {"type": "http.request", "body": b"", "more_body": False}
        assert self._gone is not None
        await self._gone.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
            self.response_headers = {
                bytes(k).decode("latin-1").lower(): bytes(v).decode("latin-1")
                for k, v in message.get("headers", [])
            }
        elif message["type"] == "http.response.body":
            self.chunks.append(bytes(message.get("body", b"")))

    async def run(self) -> None:
        self._gone = anyio.Event()
        parts = urlsplit(self.url)
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": self.method,
            "scheme": "http",
            "path": parts.path,
            "raw_path": self.raw_path or parts.path.encode(),
            "root_path": "",
            "query_string": parts.query.encode(),
            "headers": [
                *([] if "Host" in self.headers else [(b"host", b"127.0.0.1:8000")]),
                *((k.lower().encode(), v.encode()) for k, v in self.headers.items()),
            ],
            "client": ("127.0.0.1", 5000),
            "server": ("127.0.0.1", 8000),
        }
        try:
            await self.app(scope, self._receive, self._send)
        except Exception as exc:
            self.error = exc
        finally:
            self.done = True

    async def until(self, predicate: Callable[[Stream], bool], timeout: float = FRAME_WAIT) -> None:
        with anyio.fail_after(timeout):
            while not predicate(self):
                await anyio.sleep(0.01)

    async def until_text(self, needle: str, timeout: float = FRAME_WAIT) -> None:
        await self.until(lambda s: needle in s.text, timeout)

    async def until_done(self, timeout: float = FRAME_WAIT) -> None:
        await self.until(lambda s: s.done, timeout)


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _frames(text: str) -> list[str]:
    return [frame for frame in text.split("\n\n") if frame]


def _hello(boot: str, topics: list[str], resumed: bool) -> str:
    data = json.dumps({"boot": boot, "topics": topics, "resumed": resumed}, separators=(",", ":"))
    return f"event: hello\ndata: {data}"


def _event_json(event_id: str, cid: str) -> str:
    return json.dumps(
        {
            "id": event_id,
            "topic": "orders",
            "kind": "order.submit",
            "at": AT,
            "data": {"account": "fake:main", "client_order_id": cid},
        },
        separators=(",", ":"),
    )


async def _call(app: Any, url: str, headers: dict[str, str], **kw: Any) -> Stream:
    """One request: run an error answer to its end; leave a 200 stream once it has started."""
    stream = Stream(app, url, headers, **kw)
    async with anyio.create_task_group() as tg:
        tg.start_soon(stream.run)
        await stream.until(lambda s: s.done or s.status == 200)
        if not stream.done:
            stream.disconnect()
    return stream


def _run(fn: Callable[[], Any]) -> Any:
    return anyio.run(fn)


# ---------------------------------------------------------------- the frames


def test_hello_snapshot_and_event_frames(setup: Setup) -> None:
    async def scenario() -> Stream:
        stream = Stream(setup.app, EVENTS, _bearer(setup.keys["all"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text('"kind":"run.state"')
            setup.orders.push(_order("c-1"))
            await stream.until_text("id: b0b0b0-1\n")
            stream.disconnect()
        return stream

    stream = _run(scenario)
    assert stream.status == 200
    for name, value in {
        "content-type": "text/event-stream; charset=utf-8",
        "cache-control": "no-store",
        "x-accel-buffering": "no",
        "referrer-policy": "no-referrer",
        "x-content-type-options": "nosniff",
    }.items():
        assert stream.response_headers[name] == value
    snapshot = json.dumps(
        {
            "id": "",
            "topic": "runs",
            "kind": "run.state",
            "at": AT,
            "data": {"id": "r1", "state": "done"},
        },
        separators=(",", ":"),
    )
    topics = ["accounts", "executions", "orders", "paper", "runs"]
    assert _frames(stream.text) == [
        "retry: 5000",
        _hello(BOOT, topics, False),
        f"event: runs\ndata: {snapshot}",
        f"id: b0b0b0-1\nevent: orders\ndata: {_event_json('b0b0b0-1', 'c-1')}",
    ]
    assert CANARY not in stream.text


def test_the_topics_parameter_is_trimmed_and_deduplicated(setup: Setup) -> None:
    async def scenario() -> Stream:
        url = f"{EVENTS}?topics=%20orders%20,orders,,"
        stream = Stream(setup.app, url, _bearer(setup.keys["all"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: hello")
            setup.orders.push(_order("c-1"))
            await stream.until_text("id: b0b0b0-1\n")
            stream.disconnect()
        return stream

    stream = _run(scenario)
    frames = _frames(stream.text)
    assert frames[1] == _hello(BOOT, ["orders"], False)
    assert "event: runs" not in stream.text


def test_an_empty_topics_parameter_means_the_keys_topics(setup: Setup) -> None:
    async def scenario() -> Stream:
        stream = Stream(setup.app, f"{EVENTS}?topics=", _bearer(setup.keys["orders"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: hello")
            stream.disconnect()
        return stream

    assert _frames(_run(scenario).text)[1] == _hello(BOOT, ["orders"], False)


def test_events_of_other_topics_are_not_sent(setup: Setup) -> None:
    async def scenario() -> Stream:
        stream = Stream(setup.app, f"{EVENTS}?topics=runs", _bearer(setup.keys["all"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: hello")
            setup.orders.push(_order("c-1"))
            # The feed publishes what its orders poll took before it polls the runs, so the run
            # pushed after that poll is b0b0b0-2 however the feed thread is scheduled.
            await stream.until(lambda _: setup.orders.drained())
            setup.runs.push(("run.created", AT, {"id": "r2"}))
            await stream.until_text("id: b0b0b0-2\n")
            stream.disconnect()
        return stream

    text = _run(scenario).text
    assert "event: orders" not in text
    assert "b0b0b0-1" not in text


@pytest.mark.parametrize(
    ("query", "status", "kind", "message", "details"),
    [
        (
            "topics=orders,trades",
            400,
            "TOPIC_UNKNOWN",
            "unknown topic 'trades'; topics: orders, accounts, executions, paper, runs",
            {"topic": "trades"},
        ),
        (
            "topics=orders,runs",
            403,
            "TOPIC_NOT_ALLOWED",
            "this key does not allow topic 'runs'",
            {"topic": "runs"},
        ),
    ],
)
def test_topic_errors(
    setup: Setup, query: str, status: int, kind: str, message: str, details: dict[str, str]
) -> None:
    stream = _run(lambda: _call(setup.app, f"{EVENTS}?{query}", _bearer(setup.keys["orders"])))
    assert stream.status == status
    error = stream.json()["error"]
    assert (error["kind"], error["message"], error["details"]) == (kind, message, details)
    assert setup.limits.open_count() == 0
    assert setup.feed._thread is None


# ---------------------------------------------------------------- resume and reset


def test_resume_with_last_event_id_replays_the_later_events(setup: Setup) -> None:
    async def scenario() -> tuple[Stream, Stream]:
        first = Stream(setup.app, f"{EVENTS}?topics=orders", _bearer(setup.keys["all"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(first.run)
            await first.until_text("event: hello")
            setup.orders.push(_order("c-1"), _order("c-2"))
            await first.until_text("id: b0b0b0-2\n")
            first.disconnect()
        headers = {**_bearer(setup.keys["all"]), "Last-Event-ID": "b0b0b0-1"}
        second = Stream(setup.app, f"{EVENTS}?topics=orders", headers)
        async with anyio.create_task_group() as tg:
            tg.start_soon(second.run)
            await second.until_text("id: b0b0b0-2\n")
            setup.orders.push(_order("c-3"))
            await second.until_text("id: b0b0b0-3\n")
            second.disconnect()
        return first, second

    _first, second = _run(scenario)
    assert _frames(second.text) == [
        "retry: 5000",
        _hello(BOOT, ["orders"], True),
        f"id: b0b0b0-2\nevent: orders\ndata: {_event_json('b0b0b0-2', 'c-2')}",
        f"id: b0b0b0-3\nevent: orders\ndata: {_event_json('b0b0b0-3', 'c-3')}",
    ]


@pytest.mark.parametrize("last_id", ["ffffff-1", "garbage", "b0b0b0-99"])
def test_an_unknown_last_event_id_sends_reset(setup: Setup, last_id: str) -> None:
    async def scenario() -> Stream:
        headers = {**_bearer(setup.keys["all"]), "Last-Event-ID": last_id}
        stream = Stream(setup.app, f"{EVENTS}?topics=runs", headers)
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: reset")
            stream.disconnect()
        return stream

    frames = _frames(_run(scenario).text)
    assert frames[1] == _hello(BOOT, ["runs"], False)
    assert frames[2].startswith("event: runs\ndata: ")
    assert frames[3] == "event: reset\ndata: {}"


# ---------------------------------------------------------------- limits


def test_four_streams_per_key_then_429_and_release_on_disconnect(setup: Setup) -> None:
    async def scenario() -> tuple[Stream, Stream, int]:
        key = _bearer(setup.keys["orders"])
        streams = [Stream(setup.app, EVENTS, key) for _ in range(4)]
        async with anyio.create_task_group() as tg:
            for stream in streams:
                tg.start_soon(stream.run)
            for stream in streams:
                await stream.until_text("event: hello")
            refused = await _call(setup.app, EVENTS, key)
            other = await _call(setup.app, EVENTS, _bearer(setup.keys["second"]))
            open_now = setup.limits.open_count(setup.ids["orders"])
            streams[0].disconnect()
            await streams[0].until_done()
            again = Stream(setup.app, EVENTS, key)
            tg.start_soon(again.run)
            await again.until_text("event: hello")
            for stream in [*streams[1:], again]:
                stream.disconnect()
        assert other.status == 200
        return refused, again, open_now

    refused, again, open_now = _run(scenario)
    assert open_now == 4
    assert refused.status == 429
    error = refused.json()["error"]
    assert error["kind"] == "TOO_MANY_STREAMS"
    assert error["message"] == "this key already has 4 open streams; close one first"
    assert error["details"] == {"limit": "4"}
    assert again.status == 200
    assert setup.limits.open_count() == 0
    assert setup.feed._subscribers == []


def test_the_server_limit_gives_503(setup: Setup) -> None:
    setup.app.state.export_streams = StreamLimits(per_key=4, total=1)

    async def scenario() -> Stream:
        first = Stream(setup.app, EVENTS, _bearer(setup.keys["all"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(first.run)
            await first.until_text("event: hello")
            busy = await _call(setup.app, EVENTS, _bearer(setup.keys["second"]))
            first.disconnect()
        return busy

    busy = _run(scenario)
    assert busy.status == 503
    error = busy.json()["error"]
    assert error["kind"] == "EXPORT_BUSY"
    assert error["details"] == {"limit": "1"}


def test_the_limits_count_4_per_key_and_32_per_server() -> None:
    limits = StreamLimits()
    for i in range(32):
        limits.acquire(f"k{i % 8}")
    with pytest.raises(ExportAuthError) as busy:
        limits.acquire("k9")
    assert (busy.value.status, busy.value.kind) == (503, "EXPORT_BUSY")
    assert busy.value.message == ("the server already has 32 open export streams; try again later")
    assert busy.value.details == {"limit": "32"}
    with pytest.raises(ExportAuthError) as many:
        limits.acquire("k0")
    assert (many.value.status, many.value.kind) == (429, "TOO_MANY_STREAMS")
    limits.release("k0")
    limits.acquire("k9")
    for i in range(32):
        limits.release(f"k{i % 8}" if i else "k9")
    assert limits.open_count() == 0


# ---------------------------------------------------------------- the end of a stream


def test_revocation_ends_the_stream_with_revoked(setup: Setup, fast: None) -> None:
    async def scenario() -> tuple[Stream, float]:
        stream = Stream(setup.app, EVENTS, _bearer(setup.keys["all"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: hello")
            t0 = time.monotonic()
            assert setup.store.revoke(setup.ids["all"], datetime.now(UTC)) == 1
            await stream.until_done(2.0)
            took = time.monotonic() - t0
        return stream, took

    stream, took = _run(scenario)
    assert took < 2.0
    assert _frames(stream.text)[-1] == "event: revoked\ndata: {}"
    assert setup.limits.open_count() == 0
    assert setup.feed._subscribers == []
    again = _run(lambda: _call(setup.app, EVENTS, _bearer(setup.keys["all"])))
    assert again.status == 401


def test_an_expired_key_ends_the_stream(setup: Setup, fast: None) -> None:
    created = datetime.now(UTC)
    _key, plain = setup.store.create("short", None, [], created + timedelta(days=1), created)

    async def scenario() -> Stream:
        stream = Stream(setup.app, EVENTS, _bearer(plain))
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: hello")
            setup.app.state.export_auth.now = lambda: created + timedelta(days=2)
            await stream.until_done(2.0)
        return stream

    assert _run(scenario).text.endswith("event: revoked\ndata: {}\n\n")


def test_overflow_ends_the_stream(tmp_path: Path) -> None:
    setup = _build(tmp_path, queue_size=3)

    async def scenario() -> Stream:
        stream = Stream(setup.app, f"{EVENTS}?topics=orders", _bearer(setup.keys["all"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: hello")
            (sub,) = setup.feed._subscribers
            for i in range(1, 7):  # on the loop's thread, before the stream reads one
                event = event_from_change(f"{BOOT}-{i}", "orders", _order(f"c-{i}"))
                assert event is not None
                sub.offer(event)
            await stream.until_done()
        return stream

    try:
        stream = _run(scenario)
    finally:
        setup.feed.stop()
        registry.clear()
    frames = _frames(stream.text)
    assert [f.split("\n")[0] for f in frames[2:]] == [
        "id: b0b0b0-1",
        "id: b0b0b0-2",
        "id: b0b0b0-3",
        "event: overflow",
    ]
    assert frames[-1] == "event: overflow\ndata: {}"
    assert setup.limits.open_count() == 0
    assert setup.feed._subscribers == []


def test_keep_alive_after_a_quiet_interval(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(export_route, "KEEPALIVE_S", 0.05)

    async def scenario() -> Stream:
        stream = Stream(setup.app, f"{EVENTS}?topics=orders", _bearer(setup.keys["all"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text(": keep-alive\n\n")
            stream.disconnect()
        return stream

    assert ": keep-alive" in _frames(_run(scenario).text)


def test_an_error_inside_the_stream_releases_the_counters(
    setup: Setup, fast: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(key_id: str, now: datetime) -> bool:
        raise OSError("disk gone")

    async def scenario() -> Stream:
        stream = Stream(setup.app, EVENTS, _bearer(setup.keys["all"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: hello")
            monkeypatch.setattr(setup.store.__class__, "is_active", lambda *a: broken(*a[1:]))
            await stream.until_done()
        return stream

    stream = _run(scenario)
    assert stream.error is not None
    assert "disk gone" not in stream.text
    assert setup.limits.open_count() == 0
    assert setup.feed._subscribers == []


def test_a_refused_request_starts_and_counts_nothing(setup: Setup) -> None:
    cases = [
        ({}, 401),
        (_bearer(WRONG), 401),
        ({**_bearer(setup.keys["orders"]), "Origin": APP_ORIGIN}, 403),
        ({"Origin": "https://evil.example"}, 403),
    ]
    for headers, status in cases:
        stream = _run(functools.partial(_call, setup.app, EVENTS, headers))
        assert stream.status == status, headers
    assert setup.feed._thread is None
    assert setup.feed._subscribers == []
    assert setup.limits.open_count() == 0
    assert all(not setup.store.uses(k.id) for k in setup.store.list())


# ---------------------------------------------------------------- the key in the URL


def test_a_query_key_opens_the_stream(setup: Setup) -> None:
    async def scenario() -> Stream:
        stream = Stream(setup.app, f"{EVENTS}?key={setup.keys['all']}&topics=orders", {})
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: hello")
            stream.disconnect()
        return stream

    stream = _run(scenario)
    assert stream.status == 200
    assert setup.keys["all"] not in stream.text


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/api/v1/export/other"), ("POST", EVENTS), ("GET", "/api/v1/export/mcp")],
)
def test_a_query_key_is_refused_on_every_other_export_path(
    setup: Setup, method: str, path: str
) -> None:
    url = f"{path}?key={setup.keys['all']}"
    stream = _run(lambda: _call(setup.app, url, {}, method=method))
    assert stream.status == 400
    assert stream.json()["error"]["kind"] == "KEY_IN_URL_REFUSED"


def test_a_listed_origin_streams_with_cors(setup: Setup) -> None:
    async def scenario() -> Stream:
        url = f"{EVENTS}?key={setup.keys['all']}&topics=orders"
        stream = Stream(setup.app, url, {"Origin": APP_ORIGIN})
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: hello")
            stream.disconnect()
        return stream

    stream = _run(scenario)
    assert stream.status == 200
    assert stream.response_headers["access-control-allow-origin"] == APP_ORIGIN
    assert "access-control-allow-credentials" not in stream.response_headers


# ---------------------------------------------------------------- remote mode


def test_remote_mode_serves_the_stream_with_an_export_key(tmp_path: Path) -> None:
    setup = _build(tmp_path, remote=True)

    async def scenario() -> tuple[Stream, Stream]:
        stream = Stream(setup.app, EVENTS, _bearer(setup.keys["all"]))
        async with anyio.create_task_group() as tg:
            tg.start_soon(stream.run)
            await stream.until_text("event: hello")
            setup.orders.push(_order("c-1"))
            await stream.until_text("id: b0b0b0-1\n")
            stream.disconnect()
        missing = await _call(setup.app, EVENTS, {})
        return stream, missing

    try:
        stream, missing = _run(scenario)
    finally:
        setup.feed.stop()
        registry.clear()
    assert stream.status == 200
    assert missing.status == 401
    assert missing.json()["error"]["kind"] == "EXPORT_KEY_REQUIRED"


# ---------------------------------------------------------------- every route under the prefix


def _export_routes(app: Any) -> list[tuple[str, str]]:
    found = []
    for ctx in iter_route_contexts(app.routes):
        path = ctx.path or ""
        if path.startswith("/api/v1/export/"):
            path = path.replace("{rest:path}", "anything/else")
            for method in sorted(ctx.methods or set()):
                found.append((method, path))
    return found


@pytest.mark.parametrize("remote", [False, True])
def test_every_route_under_the_prefix_needs_a_key(tmp_path: Path, remote: bool) -> None:
    setup = _build(tmp_path, remote=remote)
    try:
        routes = _export_routes(setup.app)
        assert ("GET", EVENTS) in routes
        assert {m for m, p in routes if p.endswith("anything/else")} == {
            "GET",
            "HEAD",
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
            "OPTIONS",
        }
        for method, path in routes:
            stream = _run(functools.partial(_call, setup.app, path, {}, method=method))
            assert stream.status == 401, (method, path)
            if method != "HEAD":
                assert stream.json()["error"]["kind"] == "EXPORT_KEY_REQUIRED"
        assert setup.feed._thread is None
    finally:
        setup.feed.stop()
        registry.clear()


def _assert_nothing_started(setup: Setup) -> None:
    assert setup.feed._thread is None
    assert setup.feed._subscribers == []
    assert setup.limits.open_count() == 0
    assert all(not setup.store.uses(k.id) for k in setup.store.list())


def _kind(stream: Stream, method: str, kind: str) -> None:
    if method != "HEAD":
        assert stream.json()["error"]["kind"] == kind, stream.text


@pytest.mark.parametrize("remote", [False, True])
def test_the_guard_answers_on_every_route_under_the_prefix(tmp_path: Path, remote: bool) -> None:
    """The routes come from the app's route list, so a route out of the schema is covered."""
    setup = _build(tmp_path, remote=remote)
    key = _bearer(setup.keys["all"])
    try:
        routes = _export_routes(setup.app)
        assert ("GET", EVENTS) in routes
        assert all(path not in setup.app.openapi()["paths"] for _m, path in routes)
        for method, path in routes:
            # Remote mode has no Host rule (Spec 38 section 8 states the gap).
            for headers in [] if remote else [{"Host": REBOUND}, {**key, "Host": REBOUND}]:
                stream = _run(functools.partial(_call, setup.app, path, headers, method=method))
                assert stream.status == 400, (method, path)
                _kind(stream, method, "HOST_NOT_ALLOWED")
            for headers in ({"Origin": EVIL}, {**key, "Origin": EVIL}):
                stream = _run(functools.partial(_call, setup.app, path, headers, method=method))
                assert stream.status == 403, (method, path, headers)
                _kind(stream, method, "ORIGIN_NOT_ALLOWED")
            if not remote and method in ("GET", "HEAD"):
                for headers in (CROSS, {**key, **CROSS}):
                    stream = _run(functools.partial(_call, setup.app, path, headers, method=method))
                    assert stream.status == 403, (method, path)
                    _kind(stream, method, "CROSS_SITE_REQUEST")
        _assert_nothing_started(setup)
    finally:
        setup.feed.stop()
        registry.clear()


def _with_ui(home: Path) -> Path:
    dist = home / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>the web UI</html>")
    return dist


@pytest.mark.parametrize(
    "path",
    ["/api/v1/export/nope", "/api/v1/export/events/", "/api/v1/export/a/b", "/api/v1/export/"],
)
def test_an_unrouted_export_path_is_401_then_404_never_the_ui(tmp_path: Path, path: str) -> None:
    registry.clear()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, web_dist=_with_ui(tmp_path), scheduler=False)
    _plain = KeyStore(export_dir(tmp_path) / "keys.sqlite3").create(
        "k", None, [], None, datetime.now(UTC)
    )[1]
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        missing = client.get(path, follow_redirects=False)
        assert missing.status_code == 401
        assert missing.json()["error"]["kind"] == "EXPORT_KEY_REQUIRED"
        found = client.get(path, headers=_bearer(_plain), follow_redirects=False)
        assert found.status_code == 404
        assert found.json()["error"]["kind"] == "NOT_FOUND"
        assert found.json()["error"]["message"] == "not found"
        assert "the web UI" not in found.text
        assert client.get("/somewhere").text == "<html>the web UI</html>"
    registry.clear()


def test_a_percent_encoded_prefix_reaches_the_key_check(setup: Setup) -> None:
    stream = _run(
        lambda: _call(setup.app, "/api/v1/export/nope", {}, raw_path=b"/api/v1/%65xport/nope")
    )
    assert stream.status == 401
    assert stream.json()["error"]["kind"] == "EXPORT_KEY_REQUIRED"


@pytest.mark.parametrize("path", ["/api/v1/exportx/events", "/api/v1/Export/events"])
def test_near_misses_are_not_export_paths(setup: Setup, path: str) -> None:
    stream = _run(lambda: _call(setup.app, path, _bearer(setup.keys["all"])))
    assert stream.status == 404
    assert "EXPORT_KEY" not in stream.text


# ---------------------------------------------------------------- the lifespan and a real server


def test_the_lifespan_builds_the_feed_unstarted_and_stops_it(tmp_path: Path) -> None:
    registry.clear()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, web_dist=tmp_path / "no_ui", scheduler=False)
    with TestClient(app):
        feed = app.state.export_feed
        assert isinstance(feed, Feed)
        assert feed._thread is None
        assert len(feed.sources) == 5
    assert feed._stop.is_set()
    assert not (export_dir(tmp_path) / "keys.sqlite3").exists()
    registry.clear()


@contextlib.contextmanager
def _serve(app: Any, grace: int | None = None) -> Iterator[tuple[int, uvicorn.Server]]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    config = uvicorn.Config(app, log_config=None, lifespan="on", timeout_graceful_shutdown=grace)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15.0
        while not server.started:
            assert thread.is_alive(), "the server stopped before it started"
            assert time.monotonic() < deadline, "the server did not start within 15 s"
            time.sleep(0.05)
        yield port, server
    finally:
        server.should_exit = True
        thread.join(timeout=15.0)
        sock.close()


def _read_until(resp: http.client.HTTPResponse, needle: bytes, timeout: float = 10.0) -> bytes:
    seen = b""
    deadline = time.monotonic() + timeout
    while needle not in seen:
        assert time.monotonic() < deadline, seen
        line = resp.readline()
        if not line:
            break
        seen += line
    return seen


def _write_order(home: Path, cid: str) -> None:
    root = home / "connectors"
    root.mkdir(parents=True, exist_ok=True)
    OrderAudit(root / "fake-main.orders.jsonl").write(
        at=datetime.now(UTC),
        action="submit",
        account="fake:main",
        environment=Environment.SANDBOX,
        dry_run=True,
        client_order_id=cid,
        request=OrderRequest(
            client_order_id=cid,
            symbol="BTCUSDT",
            side=Side.BUY,
            type=OrderType.LIMIT,
            qty=Decimal("0.010"),
            limit_price=Decimal("31000.50"),
            tif=TimeInForce.GTC,
            note=f"note {CANARY}",
        ),
        risk={"ok": True, "cap": CANARY, "checks": []},
        sent=False,
        result={"would_submit": True, "warnings": [CANARY]},
        error=None,
        latency_ms=1,
    )


def test_a_real_server_streams_an_order_row_then_revoked(tmp_path: Path, fast: None) -> None:
    registry.clear()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, web_dist=tmp_path / "no_ui", scheduler=False)
    store = KeyStore(export_dir(tmp_path) / "keys.sqlite3")
    key, plain = store.create("curl", ["orders"], [], None, datetime.now(UTC))
    with _serve(app) as (port, _server):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
        try:
            conn.request("GET", f"{EVENTS}?topics=orders", headers=_bearer(plain))
            resp = conn.getresponse()
            assert resp.status == 200
            head = _read_until(resp, b'"resumed"')
            assert b'"topics":["orders"]' in head
            time.sleep(1.5)  # the orders source has taken its first look at the folder
            _write_order(tmp_path, "cli-1")
            body = _read_until(resp, b"cli-1")
            assert b"event: orders" in body
            assert b'"kind":"order.submit"' in body
            assert b'"would_submit":true' in body
            assert CANARY.encode() not in body
            store.revoke(key.id, datetime.now(UTC))
            _read_until(resp, b"event: revoked\ndata: {}\n")
            assert resp.read() == b"\n"
        finally:
            conn.close()
        limits: StreamLimits = app.state.export_streams
        deadline = time.monotonic() + 5.0
        while limits.open_count() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert limits.open_count() == 0
    registry.clear()


def test_server_shutdown_ends_open_streams_and_releases_them(tmp_path: Path) -> None:
    registry.clear()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, web_dist=tmp_path / "no_ui", scheduler=False)
    _key, plain = KeyStore(export_dir(tmp_path) / "keys.sqlite3").create(
        "k", None, [], None, datetime.now(UTC)
    )
    with _serve(app, grace=1) as (port, server):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
        conn.request("GET", EVENTS, headers=_bearer(plain))
        resp = conn.getresponse()
        _read_until(resp, b'"resumed"')
        limits: StreamLimits = app.state.export_streams
        assert limits.open_count() == 1
        feed: Feed = app.state.export_feed
        server.should_exit = True
    conn.close()
    assert limits.open_count() == 0
    assert feed._subscribers == []
    assert feed._stop.is_set()
    registry.clear()


def test_server_exiting_reads_only_a_serving_uvicorn_handler() -> None:
    """Only a bound ``handle_exit`` of a server that was asked to stop counts as exiting."""

    class Server:
        should_exit = False

        def handle_exit(self, sig: int, frame: Any) -> None:
            self.should_exit = True

    server = Server()
    previous = signal.getsignal(signal.SIGINT)
    try:
        assert export_route.server_exiting() is False
        signal.signal(signal.SIGINT, server.handle_exit)
        assert export_route.server_exiting() is False
        server.handle_exit(signal.SIGINT, None)
        assert export_route.server_exiting() is True
        signal.signal(signal.SIGINT, signal.default_int_handler)
        assert export_route.server_exiting() is False
    finally:
        signal.signal(signal.SIGINT, previous)


def test_an_exit_request_ends_the_stream_without_a_grace_timeout(tmp_path: Path) -> None:
    """The server's own exit handler, as ``vth serve`` holds it, ends an open stream: the server
    then shuts down and runs its lifespan end with no grace timeout to cancel the stream."""
    registry.clear()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    app = create_app(settings, web_dist=tmp_path / "no_ui", scheduler=False)
    _key, plain = KeyStore(export_dir(tmp_path) / "keys.sqlite3").create(
        "k", None, [], None, datetime.now(UTC)
    )
    previous = signal.getsignal(signal.SIGINT)
    try:
        with _serve(app) as (port, server):
            signal.signal(signal.SIGINT, server.handle_exit)
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
            conn.request("GET", EVENTS, headers=_bearer(plain))
            resp = conn.getresponse()
            _read_until(resp, b'"resumed"')
            limits: StreamLimits = app.state.export_streams
            feed: Feed = app.state.export_feed
            assert limits.open_count() == 1
            started = time.monotonic()
            server.handle_exit(signal.SIGINT, None)
            rest = resp.read()  # returns once the server ends the response
            assert time.monotonic() - started < 5.0
            assert b"revoked" not in rest
            assert b"overflow" not in rest
            deadline = time.monotonic() + 10.0
            while not feed._stop.is_set():
                assert time.monotonic() < deadline, "the lifespan end did not run"
                time.sleep(0.05)
            assert server.force_exit is False
            conn.close()
    finally:
        signal.signal(signal.SIGINT, previous)
    assert limits.open_count() == 0
    assert feed._subscribers == []
    registry.clear()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def test_vth_serve_stops_on_one_ctrl_c_with_a_stream_open(tmp_path: Path) -> None:
    """A real ``vth serve`` with an open stream stops on one ``SIGINT``: the stream ends and the
    process exits, without a second Ctrl-C."""
    home = tmp_path / "home"
    load_settings({"VT_HOME": str(home)}).ensure()
    _key, plain = KeyStore(export_dir(home) / "keys.sqlite3").create(
        "k", None, [], None, datetime.now(UTC)
    )
    port = _free_port()
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env["VT_HOME"] = str(home)
    command = [sys.executable, "-m", "vector_trading.cli.main", "serve", "--host", "127.0.0.1",
               "--port", str(port), "--no-scheduler"]  # fmt: skip
    proc = subprocess.Popen(
        command,
        env=env,
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    conn: http.client.HTTPConnection | None = None
    try:
        deadline = time.monotonic() + 90.0
        while True:
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10.0)
                conn.request("GET", EVENTS, headers=_bearer(plain))
                resp = conn.getresponse()
                break
            except OSError:
                conn.close()
                assert proc.poll() is None, proc.communicate()[0]
                assert time.monotonic() < deadline, "the server did not start within 90 s"
                time.sleep(0.3)
        assert resp.status == 200
        _read_until(resp, b'"resumed"')
        proc.send_signal(signal.SIGINT)
        started = time.monotonic()
        resp.read()
        assert time.monotonic() - started < 10.0
        proc.wait(timeout=30.0)
    finally:
        if conn is not None:
            conn.close()
        if proc.poll() is None:
            proc.kill()
        output = proc.communicate(timeout=30.0)[0].decode(errors="replace")
    assert "Finished server process" in output, output
    assert plain not in output
