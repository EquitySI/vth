"""A REST caller that disconnects before its order is handed to the venue does not send it (CAP-05).

Every test runs a real ``uvicorn`` server on ``127.0.0.1`` over a temporary home and a fake venue,
and the disconnect is a real one: the client writes the whole request and closes its socket. The
waits are on events (an audit row, the server dropping the connection, a venue gate), each with a
deadline that only fails a test; no test sleeps to make a race come out one way.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import threading
import time
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import anyio.to_thread
import httpx
import pytest
import uvicorn
from starlette.requests import Request

from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig, Instrument, OrderAck, OrderRequest
from vector_trading.connectors.service import ConnectorService
from vector_trading.server.app import create_app
from vector_trading.server.caller import watch_caller
from vector_trading.server.routes import connectors as connector_routes
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.settings import load_settings

T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-1234"}
TARGET = "fake:main"
ORDERS = "/api/v1/connectors/accounts/fake/main/orders"
LIMIT = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.01",
    "limit_price": "30000",
}
DEADLINE = 15.0
START_WAIT = 60.0  # the start of the server took over 15 s on a very busy machine
#: How long a run without the guard waits for a refusal that never comes before it lets the order
#: go. The refusal comes within one 50 ms poll of the lock, but the call must first reach the lock,
#: and on a busy machine a gateway command takes seconds to get there.
REFUSAL_WAIT = 25.0  # under the service's own 30 s lock wait, which refuses with another code


class GatedVenue(FakeConnector):
    """The fake venue over one on-disk book; each venue step can be held at a gate.

    ``gates`` maps a step (``instrument`` or ``submit``) to a ``threading.Event`` the call waits
    for; ``entered`` is set when a call reaches that gate. ``submit`` logs ``submit <id>`` before
    its gate, as a request handed to the network, and books the order after it.
    """

    book: ClassVar[Path]
    gates: ClassVar[dict[str, threading.Event]]
    entered: ClassVar[dict[str, threading.Event]]

    def __init__(
        self,
        config: ConnectorConfig,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        super().__init__(config, http, clock, root=self.book)

    def _log(self, line: str) -> None:
        with (self.book / "venue.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    async def _gate(self, step: str) -> None:
        gate = self.gates.get(step)
        if gate is not None:
            self.entered[step].set()
            await anyio.to_thread.run_sync(gate.wait)

    async def instrument(self, symbol: str) -> Instrument:
        await self._gate("instrument")
        return await super().instrument(symbol)

    async def submit(self, order: OrderRequest) -> OrderAck:
        self._log(f"submit {order.client_order_id}")
        await self._gate("submit")
        return await super().submit(order)

    async def cancel(self, client_order_id: str) -> None:
        self._log(f"cancel {client_order_id}")
        await super().cancel(client_order_id)


def venue_class(book: Path, *steps: str) -> type[GatedVenue]:
    book.mkdir(parents=True, exist_ok=True)
    gates = {step: threading.Event() for step in steps}
    entered = {step: threading.Event() for step in steps}
    return type("Gated", (GatedVenue,), {"book": book, "gates": gates, "entered": entered})


def venue_log(book: Path) -> list[str]:
    path = book / "venue.log"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def wait_until(check: Callable[[], bool], timeout: float = DEADLINE) -> bool:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.01)
    return True


def rows(home: Path, order_id: str) -> list[dict[str, Any]]:
    path = home / "connectors" / "fake-main.orders.jsonl"
    if not path.exists():
        return []
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [row for row in lines if row["client_order_id"] == order_id]


def journal(home: Path) -> list[str]:
    path = home / "connectors" / "fake-main.sends.jsonl"
    if not path.exists():
        return []
    return [json.loads(line)["client_order_id"] for line in path.read_text().splitlines()]


def lock_free(home: Path) -> bool:
    lock = FileLock(home / "connectors" / "locks" / "fake-main.lock")
    if not lock.try_acquire():
        return False
    lock.release()
    return True


@contextlib.contextmanager
def held_lock(home: Path) -> Iterator[FileLock]:
    lock = FileLock(home / "connectors" / "locks" / "fake-main.lock")
    assert lock.try_acquire()
    try:
        yield lock
    finally:
        lock.release()


class Server:
    def __init__(self, server: uvicorn.Server, port: int) -> None:
        self.server = server
        self.port = port

    def idle(self) -> bool:
        """True once the server has no open connection: it saw every client go."""
        return not self.server.server_state.connections


@contextlib.contextmanager
def serve(app: Any) -> Iterator[Server]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    config = uvicorn.Config(app, log_config=None, access_log=False, lifespan="on")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        wait_until(lambda: server.started or not thread.is_alive(), START_WAIT)
        assert server.started, "the server did not start"
        yield Server(server, port)
    finally:
        server.should_exit = True
        thread.join(timeout=DEADLINE)
        sock.close()


def send(port: int, method: str, path: str, body: dict[str, Any] | None) -> socket.socket:
    """Open a connection and write one whole request; the caller closes it unread."""
    raw = b"" if body is None else json.dumps(body).encode()
    head = (
        f"{method} {path} HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(raw)}\r\n\r\n"
    ).encode()
    client = socket.create_connection(("127.0.0.1", port), timeout=DEADLINE)
    client.sendall(head + raw)
    return client


def send_and_close(port: int, method: str, path: str, body: dict[str, Any] | None) -> None:
    send(port, method, path, body).close()


def url(server: Server, path: str) -> str:
    return f"http://localhost:{server.port}{path}"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "home"
    monkeypatch.setenv("VT_HOME", str(root))
    for name in ("VT_ALPHAS_DIR", "VT_CONNECTORS", "VT_CANCEL_FILE"):
        monkeypatch.delenv(name, raising=False)
    return root


def app_over(home: Path, venue: type[GatedVenue]) -> Any:
    async def ready() -> None:
        async with ConnectorService(
            home,
            clock=lambda: T0,
            connectors={"fake": venue},
            order_proof=lambda connector_id, cls: None,
        ) as svc:
            svc.add_account(TARGET, environment="sandbox", fields=CREDS, caps_currency="USDT")
            svc.enable_live(TARGET, max_order_value="1000000", caps_currency="USDT")
            await svc.auth(TARGET)

    asyncio.run(ready())
    app = create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "no_ui")
    app.state.connectors = ConnectorService(
        home,
        clock=lambda: T0,
        connectors={"fake": venue},
        order_proof=lambda connector_id, cls: None,
        lock_wait=60.0,
    )
    return app


def order_body(order_id: str) -> dict[str, Any]:
    return {"order": {**LIMIT, "client_order_id": order_id}, "dry_run": False}


def watch_known(monkeypatch: pytest.MonkeyPatch) -> list[Callable[[], bool]]:
    """The caller watch of each order route call from now on, as the route itself reads it."""
    known: list[Callable[[], bool]] = []

    @contextlib.asynccontextmanager
    async def watched(request: Request) -> AsyncIterator[Callable[[], bool]]:
        async with watch_caller(request) as gone:
            known.append(gone)
            yield gone

    monkeypatch.setattr(connector_routes, "watch_caller", watched)
    return known


def assert_refused_unsent(home: Path, book: Path, order_id: str) -> None:
    assert f"submit {order_id}" not in venue_log(book)
    [row] = rows(home, order_id)
    assert row["sent"] is False
    assert row["error"]["code"] == "CANCELLED"
    assert order_id not in journal(home)
    assert wait_until(lambda: lock_free(home))  # the row is written while the lock is held


def test_rest_submit_waiting_for_the_file_lock_is_not_sent(home: Path, tmp_path: Path) -> None:
    book = tmp_path / "book"
    app = app_over(home, venue_class(book))
    with serve(app) as server, held_lock(home) as lock:
        send_and_close(server.port, "POST", ORDERS, order_body("c1"))
        refused = wait_until(lambda: bool(rows(home, "c1")), REFUSAL_WAIT)
        lock.release()
        assert wait_until(lambda: bool(rows(home, "c1")))
        assert refused, f"no refusal while the lock was held; venue: {venue_log(book)}"
        assert_refused_unsent(home, book, "c1")
        # The id is not used up: a caller that stays connected sends it once.
        answer = httpx.post(url(server, ORDERS), json=order_body("c1"), timeout=DEADLINE)
        assert answer.status_code == 200, answer.text
        assert answer.json()["ack"]["duplicate"] is False
        assert venue_log(book) == ["submit c1"]


def test_a_half_closed_client_counts_as_gone(home: Path, tmp_path: Path) -> None:
    """uvicorn ends a connection whose client shut its write side; that client hears nothing."""
    book = tmp_path / "book"
    app = app_over(home, venue_class(book))
    with serve(app) as server, held_lock(home) as lock:
        client = send(server.port, "POST", ORDERS, order_body("h1"))
        client.shutdown(socket.SHUT_WR)
        refused = wait_until(lambda: bool(rows(home, "h1")), REFUSAL_WAIT)
        lock.release()
        assert wait_until(lambda: bool(rows(home, "h1")))
        assert client.recv(4096) == b""
        client.close()
        assert refused
        assert_refused_unsent(home, book, "h1")


def test_rest_submit_waiting_in_the_process_queue_is_not_sent(home: Path, tmp_path: Path) -> None:
    book = tmp_path / "book"
    venue = venue_class(book, "submit")
    app = app_over(home, venue)
    with serve(app) as server:
        first: dict[str, Any] = {}

        def connected() -> None:
            first["answer"] = httpx.post(url(server, ORDERS), json=order_body("a1"), timeout=60)

        caller = threading.Thread(target=connected)
        caller.start()
        assert venue.entered["submit"].wait(DEADLINE)
        send_and_close(server.port, "POST", ORDERS, order_body("c2"))
        refused = wait_until(lambda: bool(rows(home, "c2")), REFUSAL_WAIT)
        venue.gates["submit"].set()
        caller.join(DEADLINE)
        assert wait_until(lambda: bool(rows(home, "c2")))
        assert refused, f"no refusal while the queue was held; venue: {venue_log(book)}"
        assert first["answer"].status_code == 200
        assert_refused_unsent(home, book, "c2")
        assert venue_log(book) == ["submit a1"]


def test_rest_submit_cut_off_during_a_venue_read_is_not_sent(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    known = watch_known(monkeypatch)
    book = tmp_path / "book"
    venue = venue_class(book, "instrument")
    app = app_over(home, venue)
    with serve(app) as server:
        client = send(server.port, "POST", ORDERS, order_body("c3"))
        assert venue.entered["instrument"].wait(DEADLINE)
        client.close()
        assert wait_until(server.idle)
        # The server drops the connection a moment before the route hears of it.
        assert wait_until(lambda: [gone() for gone in known] == [True])
        venue.gates["instrument"].set()
        assert wait_until(lambda: bool(rows(home, "c3")))
        assert_refused_unsent(home, book, "c3")


def test_a_send_handed_to_the_venue_runs_to_its_end(home: Path, tmp_path: Path) -> None:
    book = tmp_path / "book"
    venue = venue_class(book, "submit")
    app = app_over(home, venue)
    with serve(app) as server:
        client = send(server.port, "POST", ORDERS, order_body("c4"))
        assert venue.entered["submit"].wait(DEADLINE)
        client.close()
        assert wait_until(server.idle)
        venue.gates["submit"].set()
        assert wait_until(lambda: bool(rows(home, "c4")))
        [row] = rows(home, "c4")
        assert row["sent"] is True
        assert row["result"]["status"] == "NEW"
        assert journal(home) == ["c4"]
        assert wait_until(lambda: lock_free(home))  # the row is written while the lock is held
        # A retry of the id is answered from the record, never sent again.
        again = httpx.post(url(server, ORDERS), json=order_body("c4"), timeout=DEADLINE)
        assert again.json()["ack"]["duplicate"] is True
        assert venue_log(book) == ["submit c4"]


def test_a_cancel_whose_caller_left_still_cancels(home: Path, tmp_path: Path) -> None:
    """Not cancelling is the risky side, so a cancel never checks its caller."""
    book = tmp_path / "book"
    app = app_over(home, venue_class(book))
    with serve(app) as server:
        sent = httpx.post(url(server, ORDERS), json=order_body("c5"), timeout=DEADLINE)
        assert sent.status_code == 200, sent.text
        with held_lock(home):
            send_and_close(server.port, "DELETE", f"{ORDERS}/c5", None)
            assert wait_until(server.idle)
        assert wait_until(lambda: len(rows(home, "c5")) == 2)
        cancel = rows(home, "c5")[1]
        assert cancel["action"] == "cancel"
        assert cancel["result"]["canceled"] is True
        assert venue_log(book) == ["submit c5", "cancel c5"]


def gateway_submit(order_id: str) -> dict[str, Any]:
    """The web's argv: the order on standard input (a gateway call cannot name a file)."""
    return {
        "argv": ["connectors", "submit", TARGET, "--order", "-", "--live"],
        "stdin": json.dumps({**LIMIT, "client_order_id": order_id}),
    }


@pytest.mark.parametrize("route", ["/api/v1/cli", "/api/v1/cli/stream"])
def test_gateway_submit_waiting_for_the_lock_is_not_sent(home: Path, route: str) -> None:
    async def ready() -> None:
        async with ConnectorService(home, clock=lambda: T0) as svc:
            svc.add_account(TARGET, environment="sandbox", fields=CREDS, caps_currency="USDT")
            svc.enable_live(TARGET, max_order_value="1000000", caps_currency="USDT")
            await svc.auth(TARGET)

    asyncio.run(ready())
    app = create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "no_ui")
    with serve(app) as server, held_lock(home) as lock:
        send_and_close(server.port, "POST", route, gateway_submit("g1"))
        refused = wait_until(lambda: bool(rows(home, "g1")), REFUSAL_WAIT)
        lock.release()
        assert wait_until(lambda: bool(rows(home, "g1")))
        [row] = rows(home, "g1")
        assert refused, f"no refusal while the lock was held: {row}"
        assert row["sent"] is False
        assert row["error"]["code"] == "CANCELLED"
        assert "g1" not in journal(home)
        assert wait_until(lambda: lock_free(home))
