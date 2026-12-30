"""``vth connectors watch`` through ``POST /api/v1/cli/stream`` (FINAL-7202, Spec 33 section 14.12).

A real ``uvicorn`` server on 127.0.0.1 over a temporary home, and a WebSocket server on 127.0.0.1
that speaks the fake venue's words. The caller that leaves is a real one: it closes its socket.
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from python.stream_double import StandIn

from vector_trading.connectors import stream
from vector_trading.connectors.fake import FakeConnector
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig
from vector_trading.services.settings import load_settings

CREDENTIALS = json.dumps({"api_key": "key-0123456789", "api_secret": "S3CR3T-MARKER-7f1d"})
KEY = "fake:main"
WATCH = ["connectors", "watch", KEY]
#: For what is not a rule: a busy computer takes its time.
WAIT = 60.0
ORDER = {
    "client_order_id": "elsewhere-771133",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.017",
    "limit_price": "30000",
}


def until(check: Callable[[], Any]) -> None:
    deadline = time.monotonic() + WAIT
    while not check():
        assert time.monotonic() < deadline, "it did not happen"
        time.sleep(0.01)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    root = tmp_path / "home"
    monkeypatch.setenv("VT_HOME", str(root))
    return root


@pytest.fixture
def venue(monkeypatch: pytest.MonkeyPatch) -> Iterator[StandIn]:
    with StandIn() as venue:
        venue.reach(monkeypatch)
        yield venue
        until(lambda: not stream._WATCHED)


class Gateway:
    def __init__(self, url: str) -> None:
        self.http = httpx.Client(base_url=url, timeout=WAIT)

    def run(self, *argv: str, stdin: str | None = None) -> dict[str, Any]:
        answer = self.http.post("/api/v1/cli", json={"argv": list(argv), "stdin": stdin})
        assert answer.status_code == 200, answer.text
        return answer.json()  # type: ignore[no-any-return]

    def ok(self, *argv: str, stdin: str | None = None) -> dict[str, Any]:
        envelope = self.run(*argv, stdin=stdin)
        assert envelope["ok"] is True, envelope
        return envelope["data"]  # type: ignore[no-any-return]

    @contextlib.contextmanager
    def watch(self) -> Iterator[Iterator[dict[str, Any]]]:
        """The events of one watch; leaving the block closes the caller's socket."""
        with self.http.stream("POST", "/api/v1/cli/stream", json={"argv": WATCH}) as answer:
            assert answer.status_code == 200
            yield (json.loads(line) for line in answer.iter_lines())


@pytest.fixture
def gateway(home: Path) -> Iterator[Gateway]:
    """The server, with ``fake:main`` signed in and enabled."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    app = create_app(load_settings({"VT_HOME": str(home)}).ensure(), web_dist=home / "no_ui")
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False, lifespan="on"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        until(lambda: server.started)
        gateway = Gateway(f"http://127.0.0.1:{sock.getsockname()[1]}")
        add = ("connectors", "add", "fake", "--account", "main", "--env", "sandbox")
        gateway.ok(*add, "--fields-file", "-", stdin=CREDENTIALS)
        gateway.ok("connectors", "auth", KEY)
        caps = ("--max-order-value", "100000", "--caps-currency", "USDT")
        gateway.ok("connectors", "enable", KEY, *caps)
        yield gateway
        gateway.http.close()
    finally:
        server.should_exit = True
        thread.join(WAIT)
        sock.close()


def begins(events: Iterator[dict[str, Any]]) -> str:
    """The id of the call, once the watch is live and has read the account."""
    start = next(events)
    assert (start["event"], start["command"]) == ("start", "connectors watch")
    assert [next(events) for _ in range(4)] == [
        {"event": "state", "state": "connecting"},
        {"event": "state", "state": "live"},
        {"event": "changed", "parts": ["orders"]},
        {"event": "changed", "parts": ["account"]},
    ]
    return str(start["call_id"])


def test_an_order_made_elsewhere_is_told_and_a_caller_that_leaves_closes_the_socket(
    gateway: Gateway, venue: StandIn
) -> None:
    with gateway.watch() as events:
        begins(events)
        gateway.ok("connectors", "submit", KEY, "--order", "-", "--live", stdin=json.dumps(ORDER))
        venue.say(type="order", id="elsewhere-771133", filled="0.017")
        assert next(events) == {"event": "changed", "parts": ["orders"]}
        rows = gateway.ok("connectors", "orders", KEY, "--open")["open_orders"]
        assert [row["client_order_id"] for row in rows] == ["elsewhere-771133"]
        assert venue.closed == []
        begin = time.monotonic()
    until(lambda: venue.closed)
    assert venue.closed[0] - begin < 5
    assert len(venue.opened) == 1


def test_a_cancel_of_the_call_ends_it_as_cancelled(gateway: Gateway, venue: StandIn) -> None:
    with gateway.watch() as events:
        call = begins(events)
        begin = time.monotonic()
        assert gateway.http.post(f"/api/v1/cli/{call}/cancel").json()["cancelled"] is True
        cancelled, error = events
    assert cancelled["event"] == "cancelled"
    assert (error["event"], error["error"]["code"]) == ("error", "CANCELLED")
    until(lambda: venue.closed)  # the venue notes the end in a thread of its own
    assert venue.closed and venue.closed[0] - begin < 5


def test_a_second_watch_of_the_account_is_refused_and_the_first_goes_on(
    gateway: Gateway, venue: StandIn
) -> None:
    with gateway.watch() as first:
        begins(first)
        with gateway.watch() as second:
            *_, error = second
        assert (error["event"], error["error"]["code"]) == ("error", "CONNECTOR_CONFIG")
        assert error["error"]["details"]["field"] == "account"
        venue.say(type="account")
        assert next(first) == {"event": "changed", "parts": ["account"]}
    assert len(venue.opened) == 1


def test_a_connector_without_a_stream_is_refused(
    gateway: Gateway, venue: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = replace(FakeConnector.capabilities, supports_stream=False)
    monkeypatch.setattr(FakeConnector, "capabilities", plain)
    with gateway.watch() as events:
        _, error = events
    assert (error["event"], error["error"]["code"]) == ("error", "CONNECTOR_CONFIG")
    assert error["error"]["details"]["field"] == "supports_stream"
    assert venue.opened == []


def test_a_halted_account_is_watched(gateway: Gateway, venue: StandIn) -> None:
    gateway.ok("connectors", "halt", KEY)
    with gateway.watch() as events:
        begins(events)


def test_a_removed_account_ends_the_watch_with_its_error(
    gateway: Gateway, venue: StandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stream, "STORED_POLL_SECONDS", 0.2)
    with gateway.watch() as events:
        begins(events)
        gateway.ok("connectors", "remove", KEY, "--yes")
        (error,) = events
    assert (error["event"], error["error"]["code"]) == ("error", "CONNECTOR_CONFIG")
    assert error["error"]["details"]["field"] == "account"
    assert len(venue.closed) == 1


def test_an_account_that_is_not_signed_in_is_told_so_and_nothing_is_dialled(
    gateway: Gateway, venue: StandIn
) -> None:
    add = ("connectors", "add", "fake-otp", "--account", "main", "--env", "sandbox")
    gateway.ok(*add, "--fields-file", "-", stdin=CREDENTIALS)
    body = {"argv": ["connectors", "watch", "fake-otp:main"]}
    with gateway.http.stream("POST", "/api/v1/cli/stream", json=body) as answer:
        events = (json.loads(line) for line in answer.iter_lines())
        assert [next(events) for _ in range(3)][1:] == [
            {"event": "state", "state": "connecting"},
            {"event": "state", "state": "signed_out"},
        ]
    assert venue.opened == []


def test_the_mobile_scope_is_refused(home: Path) -> None:
    remote = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
    app = create_app(load_settings({"VT_HOME": str(home)}).ensure(), remote=remote)
    with TestClient(app) as client:
        code = app.state.remote.store.create_code(ttl_seconds=300).code
        phone = {"code": code, "device_name": "A phone", "platform": "ios"}
        token = client.post("/api/v1/remote/pair", json=phone).json()["token"]
        answer = client.post(
            "/api/v1/cli/stream",
            headers={"Authorization": f"Bearer {token}"},
            json={"argv": ["connectors", "watch", "--", KEY]},
        )
    assert answer.status_code == 403
    assert answer.json()["error"]["details"] == {
        "command": "connectors watch",
        "reason": "command",
    }
