"""A venue's event stream in memory, on a clock the test moves (Spec 33 section 14.12).

``Desk`` is one signed-in account of the fake connector with its watch, on a ``Venue`` whose sockets
are lists and queues: no socket is opened. Time passes only in ``Clock.advance``. ``StandIn`` is a
real WebSocket server on this machine, for the tests of a whole command.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from websockets.sync.server import ServerConnection, serve

from vector_trading.connectors import stream
from vector_trading.connectors.credentials import MemoryStore
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.service import AccountRef, ConnectorService

T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-5678", "api_secret": "secret-placeholder-0000"}
KEY = "fake:main"


def _no_request(request: httpx.Request) -> httpx.Response:
    raise AssertionError("the fake venue is in memory: no request leaves")


async def settle() -> None:
    """Let every task run until each waits for the clock or the venue, the journal's thread too."""
    loop: Any = asyncio.get_running_loop()
    while True:
        await asyncio.sleep(0)
        if loop._ready:  # a task of this turn of the loop still has to run
            continue
        if not any(
            getattr(task.get_coro(), "__name__", "") == "to_thread" for task in asyncio.all_tasks()
        ):
            return
        time.sleep(0.00005)  # let the thread run; a timer of the loop takes a millisecond


class Clock:
    """The service's clock, its monotonic clock and the sleep of the watch."""

    def __init__(self) -> None:
        self.seconds = 0.0
        self.waits: list[tuple[float, asyncio.Future[None]]] = []

    def __call__(self) -> float:
        return self.seconds

    def now(self) -> datetime:
        return T0 + timedelta(seconds=self.seconds)

    def later(self, seconds: float, future: asyncio.Future[None]) -> None:
        """Set ``future`` after ``seconds``, whether somebody waits for it or not."""
        wait = (self.seconds + seconds, future)
        self.waits.append(wait)
        future.add_done_callback(lambda _: self.waits.remove(wait))

    async def sleep(self, seconds: float) -> None:
        wait = (self.seconds + seconds, asyncio.get_running_loop().create_future())
        self.waits.append(wait)
        try:
            await wait[1]
        finally:
            self.waits.remove(wait)

    async def advance(self, seconds: float) -> None:
        """Move on, waking each sleeper at its own time."""
        end = self.seconds + seconds
        await settle()
        while due := [wait for wait in self.waits if wait[0] <= end]:
            at, future = min(due, key=lambda wait: wait[0])
            self.seconds = max(self.seconds, at)
            if not future.done():
                future.set_result(None)
            await settle()
        self.seconds = end
        await settle()


class VenueSocket:
    """One connection: what the core sent, and what the venue says next."""

    def __init__(self, venue: Venue) -> None:
        self.venue = venue
        self.sent: list[dict[str, Any]] = []
        self.closed = False
        #: When the core sent a ping frame, and what was in it.
        self.pings: list[tuple[float, bytes]] = []
        self._said: asyncio.Queue[str | bytes | Exception] = asyncio.Queue()

    async def send(self, message: str) -> None:
        if self.closed:
            raise ConnectionError("closed")
        said = json.loads(message)
        self.sent.append(said)
        if said["op"] == "auth" and self.venue.answer is not None:
            self.say(type=self.venue.answer)

    async def recv(self) -> str | bytes:
        said = await self._said.get()
        if isinstance(said, Exception):
            raise said
        return said

    async def ping(self, data: bytes) -> Awaitable[Any]:
        """A ping frame; the venue's pong comes after the next of ``Venue.pongs``."""
        self.pings.append((self.venue.clock.seconds, data))
        after = self.venue.pongs.pop(0) if self.venue.pongs else self.venue.pong
        pong = asyncio.get_running_loop().create_future()
        if after is not None:
            self.venue.clock.later(after, pong)
        return pong

    async def close(self) -> None:
        self.closed = True

    def say(self, **message: Any) -> None:
        self.raw(json.dumps(message))

    def raw(self, message: str | bytes) -> None:
        self._said.put_nowait(message)

    def drop(self) -> None:
        self._said.put_nowait(ConnectionError("the venue closed the connection"))


class Venue:
    """The far end: ``answer`` is its word to a sign-in (``None``: silence); ``down``: no connection.

    ``pong`` is the seconds until it answers a ping frame (``None``: never); ``pongs`` holds those of
    the next pings, one each."""

    def __init__(self) -> None:
        self.answer: str | None = "welcome"
        self.down = False
        self.pong: float | None = 0.05
        self.pongs: list[float | None] = []
        self.dials: list[tuple[float, str]] = []
        self.sockets: list[VenueSocket] = []
        self.clock = Clock()

    async def open(self, url: str) -> VenueSocket:
        self.dials.append((self.clock.seconds, url))
        if self.down:
            raise OSError("no route")
        self.sockets.append(VenueSocket(self))
        return self.sockets[-1]

    @property
    def nonces(self) -> list[str]:
        return [said["nonce"] for one in self.sockets for said in one.sent if said["op"] == "auth"]


class Desk:
    """``async with Desk(home) as desk``: one account, signed in and watched."""

    def __init__(
        self,
        home: Path,
        *,
        cls: type[Any] = FakeConnector,
        sign_in: bool = True,
        symbols: tuple[str, ...] = (),
        **service: Any,
    ) -> None:
        self.venue = Venue()
        self.clock = self.venue.clock
        self.key = f"{cls.id}:main"
        self.symbols, self._sign_in = symbols, sign_in
        self.updates: list[stream.WatchUpdate] = []
        self.on_change: stream.OnChange = self.updates.append
        self.reads: list[str] = []
        #: Set to a new ``Event`` to hold the next read of the open orders until it is set.
        self.gate: asyncio.Event | None = None
        self.service = ConnectorService(
            home,
            store=MemoryStore(),
            clock=self.clock.now,
            monotonic=self.clock,
            connectors={cls.id: cls},
            demo_transport=httpx.MockTransport(_no_request),
            **service,
        )
        self.task: asyncio.Task[None] | None = None

    async def __aenter__(self) -> Desk:
        self.service.add_account(
            self.key,
            environment="sandbox",
            fields=CREDS,
            max_order_value="100000000",
            caps_currency="USDT",
        )
        if self._sign_in:
            await self.service.auth(self.key)
            self._count(self.connector)
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.service.aclose()
        if self.task is not None:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    @property
    def connector(self) -> Any:
        return self.service._open[self.key]

    @property
    def socket(self) -> VenueSocket:
        return self.venue.sockets[-1]

    @property
    def states(self) -> list[str]:
        """The states the caller was told, a repeat left out."""
        found: list[str] = []
        for update in self.updates:
            if not found or found[-1] != update.state.value:
                found.append(update.state.value)
        return found

    @property
    def pauses(self) -> list[float]:
        return [update.retry_in for update in self.updates if update.retry_in is not None]

    def _count(self, connector: Any) -> None:
        """Note every read that reaches the venue."""

        def counted(name: str, call: Callable[..., Awaitable[Any]]) -> Callable[..., Any]:
            async def read(*args: Any) -> Any:
                self.reads.append(name)
                if name == "orders" and self.gate is not None:
                    await self.gate.wait()
                return await call(*args)

            return read

        connector.open_orders = counted("orders", connector.open_orders)
        connector.fills_since = counted("fills", connector.fills_since)
        connector.account = counted("account", connector.account)

    def watch(self) -> asyncio.Task[None]:
        """Start the watch on the test's venue and clock."""
        self.task = asyncio.ensure_future(
            stream.watch(
                self.service,
                AccountRef.parse(self.key),
                self.on_change,
                self.symbols,
                open_socket=self.venue.open,
                sleep=self.clock.sleep,
            )
        )
        return self.task

    async def live(self) -> None:
        """Watch until the first reads are done, then forget them."""
        self.watch()
        await self.clock.advance(2)
        self.reads.clear()

    async def order(self, client_order_id: str, qty: str = "300") -> None:
        """An open limit order of the account."""
        order = {
            "client_order_id": client_order_id,
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "LIMIT",
            "qty": qty,
            "limit_price": "1",
            "tif": "GTC",
        }
        await self.service.submit(self.key, order, dry_run=False)

    def fill(self, client_order_id: str) -> None:
        """The venue fills the whole order; the connector is not told."""
        self.connector.transport.fill_one([client_order_id])

    def journal(self) -> list[tuple[str, str, str]]:
        """``(fill id, order id, quantity)`` of every row of the fill journal."""
        rows, unreadable = self.service.fill_journal(self.key).read()
        assert unreadable == 0
        return [(row["fill_id"], row["client_order_id"], row["qty"]) for row in rows]

    async def poll(self) -> list[dict[str, Any]]:
        """What a caller without a stream does: the open orders, then the fills to the end."""
        await self.service.open_orders(self.key)
        found: list[dict[str, Any]] = []
        cursor = None
        while True:
            page = await self.service.fills(self.key, cursor)
            if not page["fills"]:
                return found
            found += page["fills"]
            cursor = page["cursor"]


class StandIn:
    """The fake venue's WebSocket on 127.0.0.1, in a thread of its own, for a command that runs in
    another thread or another process. ``with StandIn() as venue``: ``venue.url`` is its address."""

    def __init__(self) -> None:
        self.opened: list[ServerConnection] = []
        #: The monotonic time at which each connection ended.
        self.closed: list[float] = []

    def _talk(self, connection: ServerConnection) -> None:
        self.opened.append(connection)
        try:
            for message in connection:
                if json.loads(message)["op"] == "auth":
                    connection.send(json.dumps({"type": "welcome"}))
        finally:
            self.closed.append(time.monotonic())

    def say(self, **message: Any) -> None:
        """The venue's next word on the newest connection."""
        self.opened[-1].send(json.dumps(message))

    def reach(self, monkeypatch: pytest.MonkeyPatch) -> list[str]:
        """Dial this server for every address; the list holds the addresses that were asked for."""
        asked: list[str] = []
        dial = stream.dial

        async def here(url: str) -> stream.Socket:
            asked.append(url)
            return await dial(self.url)

        monkeypatch.setattr(stream, "dial", here)
        return asked

    def __enter__(self) -> StandIn:
        self._server = serve(self._talk, "127.0.0.1", 0)
        self.url = f"ws://127.0.0.1:{self._server.socket.getsockname()[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.shutdown()
        for connection in self.opened:
            connection.close()
        self._thread.join(10)
