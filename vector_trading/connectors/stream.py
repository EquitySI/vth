"""The event stream of an account: the plugin owns the words, the core owns the connection.

A connector whose ``supports_stream`` is true also has the four methods of :class:`StreamsEvents`:
where the venue's WebSocket is, the first messages, the subscription, and what an answer means. It
opens nothing. :func:`watch` checks the host, opens the socket, holds the limits below, and connects
again after a drop (Spec 33 section 14.12).

**An event only starts a read.** :class:`OrdersChanged` starts one normal read of the open orders
and the fills, through the service calls a poll uses and into the same fill journal;
:class:`AccountChanged` one normal read of the account. No event has a field for a fill or a filled
quantity, so none can book one. A quote and a trading rule go to the caller to show, and never
value an order. The events of one second are one read, and an event during a read is one more.

A sign-in uses the service's normal steps and never asks for a code. Once refused, the stream stops,
says so, and waits for a person to sign in; polling is not touched. The account lock is never held
here. An unreadable message is counted and skipped; no text of one reaches a log or an error.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import logging
import threading
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from importlib import metadata
from typing import TYPE_CHECKING, Any, Final, Protocol, TypeVar, runtime_checkable

from vector_trading.connectors import demo_guard, install_proof
from vector_trading.connectors.errors import (
    AuthFailed,
    AuthRequired,
    ConnectorConfigError,
    ConnectorError,
    RateLimited,
    VenueUnavailable,
)
from vector_trading.connectors.models import (
    Environment,
    OrdersChanged,
    Quote,
    QuoteChanged,
    RulesChanged,
    StreamAnswer,
    StreamEvent,
    StreamFault,
    TradingRules,
)

if TYPE_CHECKING:
    from vector_trading.connectors.base import Connector
    from vector_trading.connectors.service import AccountRef, ConnectorService

__all__ = [
    "MAX_MESSAGE_BYTES",
    "OnChange",
    "Socket",
    "StreamAnswer",
    "StreamFault",
    "StreamsEvents",
    "WatchState",
    "WatchUpdate",
    "close_all",
    "dial",
    "require_stream_url",
    "watch",
    "watch_event",
]

logger = logging.getLogger(__name__)
#: Writes nothing: ``websockets`` logs the text of each message at DEBUG.
_SILENT: Final = logging.Logger(f"{__name__}.socket")
_SILENT.disabled = True

T = TypeVar("T")

#: The largest message the core reads; a larger one ends the connection.
MAX_MESSAGE_BYTES: Final = 1_000_000
#: Seconds without a message after which the core sends a ping frame.
SILENCE_SECONDS: Final = 300.0
#: Seconds the venue has to answer it; without a pong the connection is lost.
PONG_SECONDS: Final = 20.0
#: The longest wait for the venue's part of a close; then the connection is dropped.
CLOSE_SECONDS: Final = 3.0
#: Seconds the venue has to accept the sign-in of a new connection.
SIGN_IN_SECONDS: Final = 30.0
#: A connection is replaced after 7 h 50 min: before a venue's own limit of 8 hours.
LIFETIME_SECONDS: Final = 7 * 3600.0 + 50 * 60.0
#: The pauses before a new connection: 1, 2, 4 ... 60, and 1 again after a good minute.
FIRST_PAUSE_SECONDS: Final = 1.0
LONGEST_PAUSE_SECONDS: Final = 60.0
GOOD_SECONDS: Final = 60.0
#: The events of this many seconds are one read.
GATHER_SECONDS: Final = 1.0
#: How often a stopped stream looks, on this machine only, whether the person signed in.
SIGNED_IN_POLL_SECONDS: Final = 5.0
#: How often the watch looks, on this machine only, whether the account is still stored.
STORED_POLL_SECONDS: Final = 30.0
#: The pages of fills one read takes; what is left is read by the next one.
_PAGES_MAX: Final = 100


# ------------------------------------------------------------------------- what a connector says


@runtime_checkable
class StreamsEvents(Protocol):
    """The words of a venue's stream; asked only when ``Capabilities.supports_stream`` is true.

    They do no I/O. ``contract_revision`` stays 2: a connector without them works as before."""

    def stream_url(self) -> str:
        """The ``wss`` address, on a host of ``Connector.stream_hosts``."""

    def stream_hello(self, now: datetime) -> list[str]:
        """The first messages of one connection: the sign-in, made anew for each connection, with
        a nonce that is used once."""

    def stream_subscribe(self, symbols: Sequence[str]) -> list[str]:
        """The messages that ask for the events, sent once the sign-in was accepted."""

    def stream_read(self, message: str | bytes) -> StreamAnswer:
        """What a message means. An exception says that it cannot be read."""


# --------------------------------------------------------------------------- what the caller gets


class WatchState(StrEnum):
    """Where the stream of an account stands."""

    CONNECTING = "connecting"
    LIVE = "live"
    #: The connection was lost; the next one opens after ``WatchUpdate.retry_in`` seconds.
    WAITING = "waiting"
    #: The sign-in was refused or has ended: nothing is tried until the person signs in.
    SIGNED_OUT = "signed_out"


@dataclass(frozen=True)
class WatchUpdate:
    """One change handed to the caller; only the fields that changed are set.

    ``orders`` and ``fills`` are the documents of ``open_orders`` and ``fills`` (the fills since
    the last update), ``account`` that of ``account_snapshot``. ``skipped`` counts the messages of
    this watch that could not be read.
    """

    state: WatchState
    retry_in: float | None = None
    orders: list[dict[str, Any]] | None = None
    fills: list[dict[str, Any]] | None = None
    account: dict[str, Any] | None = None
    quote: Quote | None = None
    rules: TradingRules | None = None
    skipped: int = 0


OnChange = Callable[[WatchUpdate], "Awaitable[None] | None"]


def watch_event(update: WatchUpdate) -> tuple[str, dict[str, Any]] | None:
    """The event of ``vth connectors watch`` for an update: its name and its fields.

    ``state`` for a new state and ``changed`` for the parts that were read; ``None`` for anything
    else. An event names a part and holds no figure, symbol, order id or account number: the client
    reads the account again.
    """
    if update.quote is not None or update.rules is not None:
        return None
    if update.orders is None and update.fills is None and update.account is None:
        retry = {} if update.retry_in is None else {"retry_in": update.retry_in}
        return "state", {"state": update.state.value, **retry}
    # Fills without the orders are a read that failed half-way: it is made again.
    read = {"orders": update.orders, "account": update.account}
    parts = [part for part, document in read.items() if document is not None]
    return ("changed", {"parts": parts}) if parts else None


# ------------------------------------------------------------------------------------ the socket


class Socket(Protocol):
    """What the core uses of a WebSocket; it answers a ping frame by itself."""

    async def send(self, message: str) -> None: ...

    async def recv(self) -> str | bytes: ...

    async def ping(self, data: bytes) -> Awaitable[Any]:
        """Send a ping frame; the answer is done when its pong came, or the connection ended."""

    async def close(self) -> None: ...


def require_stream_url(
    connector_id: str,
    environment: Environment,
    cls: type[Connector],
    url: object,
    *,
    demo_only: bool = False,
) -> None:
    """Refuse a stream address before a socket opens; asked before every connection.

    An id of ``DEMO_STREAM_ENDPOINTS``, and every id in demo-only mode, reaches the fixed host of
    that table alone (``demo_guard.require_demo_stream_url``). Every other id reaches ``wss``, port
    443, no user information, on a host its class names in ``stream_hosts`` for the environment
    and, when a package ships the class, the manifest of that package names too.
    """
    row_id, _ = demo_guard.order_row(connector_id, environment, cls)
    if demo_only or row_id in demo_guard.DEMO_STREAM_ENDPOINTS:
        demo_guard.require_demo_stream_url(row_id, url)
        return
    hosts = sorted({str(host).lower() for host in cls.stream_hosts.get(environment, ())})
    why = f"its class names no {environment.value} stream host"
    for host in hosts:
        problem = demo_guard._url_problem("", url, "wss", {"": host})
        if problem is None:
            named = _manifest_hosts(cls)
            if named is None or host in named:
                return
            problem = f"the manifest its package ships does not name '{host}' in hosts"
        why = problem
    raise ConnectorConfigError(
        f"connector '{connector_id}' may not open its stream: {why}. No socket was opened.",
        field="stream_url",
    )


def _manifest_hosts(cls: type[Connector]) -> tuple[str, ...] | None:
    """The ``hosts`` in the manifest of the package that ships ``cls``; ``None``: no package did."""
    from vector_trading.extensions.manifest import parse_package_manifest
    from vector_trading.services.sources import shipped_pyproject

    origin = install_proof.origin_of(cls)
    if origin is None:
        return None
    try:
        text = shipped_pyproject(metadata.distribution(origin.package))
        manifest = None if text is None else parse_package_manifest(text)
    except Exception as exc:  # whatever is wrong, the manifest names nothing
        logger.warning("the manifest of %s: %s", origin.package, type(exc).__name__)
        return ()
    return () if manifest is None or manifest.kind != "connector" else manifest.hosts


async def dial(url: str) -> Socket:
    """Open the WebSocket: no redirect is followed and no proxy of the environment is used.

    ``websockets`` pings every 20 seconds and closes a connection that does not answer within 20.
    """
    from websockets.asyncio import client

    class Direct(client.connect):
        def process_redirect(self, exc: Exception) -> Exception | str:
            return exc

    return await Direct(
        url,
        proxy=None,
        compression=None,
        max_size=MAX_MESSAGE_BYTES,
        close_timeout=CLOSE_SECONDS,
        logger=_SILENT,
    )


# -------------------------------------------------------------------------------------- the watch


class _LostError(Exception):
    """The connection ended; ``why`` is a word of the core, never of the venue."""


class _SignedOutError(Exception):
    """The account is not signed in at the venue."""


#: The accounts this process watches: one connection per account and process.
_WATCHED: dict[tuple[str, str], _Watch] = {}
_WATCHED_LOCK = threading.Lock()


@dataclass
class _Watch:
    service: ConnectorService
    ref: AccountRef
    on_change: OnChange
    symbols: tuple[str, ...]
    open: Callable[[str], Awaitable[Socket]]
    sleep: Callable[[float], Awaitable[None]]
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    finished: asyncio.Event = field(default_factory=asyncio.Event)
    state: WatchState = WatchState.CONNECTING
    skipped: int = 0
    _tasks: tuple[asyncio.Task[None], ...] = ()
    _wanted: asyncio.Event = field(default_factory=asyncio.Event)
    _orders: bool = False
    _account: bool = False
    _cursor: str | None = None
    #: Set by a read that the venue refused for want of a session.
    _out: asyncio.Event = field(default_factory=asyncio.Event)
    _good_since: float | None = None
    _seen: datetime | None = None

    async def run(self) -> None:
        """Until ``closed`` is set, or an error that no new connection can cure."""
        closed = asyncio.create_task(self.closed.wait())
        parts = (self._connect(), self._read(), self._while_stored())
        self._tasks = tuple(asyncio.create_task(part) for part in parts)
        try:
            await asyncio.wait({closed, *self._tasks}, return_when=asyncio.FIRST_COMPLETED)
            for task in self._tasks:
                if task.done():
                    task.result()
        finally:
            closed.cancel()
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(closed, *self._tasks, return_exceptions=True)
            self.finished.set()

    async def stop(self) -> None:
        """Close the watch and wait for its end, except from inside its own ``on_change``."""
        self.closed.set()
        if asyncio.current_task() not in self._tasks:
            await self.finished.wait()

    # ---------------------------------------------------------------- the caller

    async def _tell(self, **changed: Any) -> None:
        """Hand one update over; an error of the caller's function is logged by its class."""
        try:
            answer = self.on_change(WatchUpdate(self.state, skipped=self.skipped, **changed))
            if inspect.isawaitable(answer):
                await answer
        except Exception as exc:
            logger.warning("%s: on_change failed with %s", self.ref.key, type(exc).__name__)

    async def _become(self, state: WatchState, retry_in: float | None = None) -> None:
        self.state = state
        await self._tell(retry_in=retry_in)

    async def _while_stored(self) -> None:
        """Raise once the account is removed: a quiet connection asks for nothing for hours."""
        while True:
            await self.sleep(STORED_POLL_SECONDS)
            self.service._document(self.ref)

    # ------------------------------------------------------------ the connection

    async def _connect(self) -> None:
        pause = FIRST_PAUSE_SECONDS
        while True:
            self._good_since, at_least = None, 0.0
            await self._become(WatchState.CONNECTING)
            try:
                await self._session()
                continue  # its time was up: the next one opens at once
            except (AuthRequired, AuthFailed, _SignedOutError):
                await self._wait_for_sign_in()
                pause = FIRST_PAUSE_SECONDS
                continue
            except (RateLimited, VenueUnavailable) as exc:
                at_least = _retry_after(exc)
                why = type(exc).__name__
            except _LostError as exc:
                why = str(exc)
            if self._good():
                pause = FIRST_PAUSE_SECONDS
            wait = max(pause, at_least)
            logger.info("%s: the stream ended (%s); next in %.0f s", self.ref.key, why, wait)
            await self._become(WatchState.WAITING, wait)
            await self.sleep(wait)
            pause = min(pause * 2, LONGEST_PAUSE_SECONDS)

    def _good(self) -> bool:
        """Whether the last connection was signed in for a good minute."""
        since = self._good_since
        return since is not None and self.service._monotonic() - since >= GOOD_SECONDS

    async def _session(self) -> None:
        """One connection, from the sign-in to its end; it returns when its time is up."""
        service = self.service
        self._out.clear()
        self._seen = service._document(self.ref).authenticated_at
        connector, document = await service._authenticated(self.ref)
        self._seen = document.authenticated_at
        words = _words(connector)
        url = _asked("stream_url", words.stream_url)
        require_stream_url(
            document.connector,
            document.environment,
            type(connector),
            url,
            demo_only=service.demo_only,
        )
        hello = _texts("stream_hello", _asked("stream_hello", words.stream_hello, service._clock()))
        socket = await _wire(self.open(url))
        try:
            await self._talk(words, socket, hello)
        finally:
            with contextlib.suppress(Exception):
                await socket.close()

    async def _talk(self, words: StreamsEvents, socket: Socket, hello: list[str]) -> None:
        clock = self.service._monotonic
        opened = heard = clock()
        pong: asyncio.Future[Any] | None = None
        pong_by = 0.0
        for text in hello:
            await _wire(socket.send(text))
        while True:
            if pong is not None and pong.done():
                await _wire(pong)
                pong, heard = None, clock()
            ends = opened + (SIGN_IN_SECONDS if self._good_since is None else LIFETIME_SECONDS)
            quiet_until = heard + SILENCE_SECONDS if pong is None else pong_by
            left = min(quiet_until, ends) - clock()
            message = await self._receive(socket, left, pong) if left > 0 else None
            if message is None:
                if pong is not None and pong.done():
                    continue
                if self._good_since is not None and clock() >= ends:
                    return
                if self._good_since is None or pong is not None:
                    raise _LostError("no message in time" if pong is None else "no pong in time")
                pong = asyncio.ensure_future(await _wire(socket.ping(b"")))
                pong_by = clock() + PONG_SECONDS
                continue
            heard = clock()
            answer = self._meaning(words, message)
            if answer is None:
                continue
            if answer.fault is StreamFault.SIGN_IN_REFUSED:
                raise _SignedOutError
            for text in answer.reply:
                await _wire(socket.send(text))
            if answer.signed_in and self._good_since is None:
                asked = _asked("stream_subscribe", words.stream_subscribe, self.symbols)
                for text in _texts("stream_subscribe", asked):
                    await _wire(socket.send(text))
                self._good_since = heard
                await self._become(WatchState.LIVE)
                self._want(orders=True, account=True)  # what changed while nobody listened
            if self._good_since is not None:
                await self._take(answer.events)

    async def _receive(
        self, socket: Socket, seconds: float, pong: asyncio.Future[Any] | None
    ) -> str | bytes | None:
        """The next message, or ``None`` when none came in time or before the ``pong``."""
        message = asyncio.ensure_future(socket.recv())
        timer = asyncio.ensure_future(self.sleep(seconds))
        out = asyncio.ensure_future(self._out.wait())
        waits: tuple[asyncio.Future[Any], ...] = (message, timer, out)
        try:
            until = waits if pong is None else (*waits, pong)
            await asyncio.wait(until, return_when=asyncio.FIRST_COMPLETED)
            if out.done():
                raise _SignedOutError
            if not message.done():
                return None
            text = await _wire(message)
        finally:
            for wait in waits:
                wait.cancel()
            await asyncio.gather(*waits, return_exceptions=True)
        if _size(text) > MAX_MESSAGE_BYTES:
            raise _LostError("a message over the limit")
        return text

    def _meaning(self, words: StreamsEvents, message: str | bytes) -> StreamAnswer | None:
        """What the connector says of a message; ``None``, and counted, when it cannot be read."""
        try:
            answer = words.stream_read(message)
            if isinstance(answer, StreamAnswer) and answer.fault is not StreamFault.VENUE_ERROR:
                return answer
            why = "a venue error" if isinstance(answer, StreamAnswer) else "no StreamAnswer"
        except Exception as exc:  # the text of the error may hold the message
            why = type(exc).__name__
        self.skipped += 1
        if self.skipped.bit_count() == 1:  # 1, 2, 4, 8 ...: a stream of them does not fill the log
            logger.warning("%s: %d messages skipped (%s)", self.ref.key, self.skipped, why)
        return None

    async def _take(self, events: tuple[StreamEvent, ...]) -> None:
        for event in events:
            if isinstance(event, QuoteChanged):
                await self._tell(quote=event.quote)
            elif isinstance(event, RulesChanged):
                await self._tell(rules=event.rules)
            else:
                orders = isinstance(event, OrdersChanged)
                self._want(orders=orders, account=not orders)

    async def _wait_for_sign_in(self) -> None:
        """Until the stored account names a sign-in by a person that this watch has not used."""
        self._orders = self._account = False
        await self._become(WatchState.SIGNED_OUT)
        while True:
            await self.sleep(SIGNED_IN_POLL_SECONDS)
            document = self.service._document(self.ref)
            at, method = document.authenticated_at, document.session.get("method")
            if at is not None and at != self._seen and method != "refresh":
                return

    # ----------------------------------------------------------------- the reads

    def _want(self, *, orders: bool, account: bool) -> None:
        self._orders = self._orders or orders
        self._account = self._account or account
        self._wanted.set()

    async def _read(self) -> None:
        """The one reader: it gathers the events of a second, then reads what they name once."""
        pause = 0.0
        while True:
            await self._wanted.wait()
            await self.sleep(GATHER_SECONDS + pause)
            self._wanted.clear()
            orders, account = self._orders, self._account
            self._orders = self._account = False
            try:
                if orders:
                    await self._read_orders()
                    orders = False
                if account:
                    snapshot = await self.service.account_snapshot(self.ref.key)
                    await self._tell(account=snapshot)
                pause = 0.0
            except (AuthRequired, AuthFailed):
                self._out.set()  # the next connection reads everything again
            except (RateLimited, VenueUnavailable) as exc:
                pause = min(max(pause * 2, FIRST_PAUSE_SECONDS), LONGEST_PAUSE_SECONDS)
                pause = max(pause, _retry_after(exc))
                logger.info("%s: a read failed (%s); again", self.ref.key, type(exc).__name__)
                self._want(orders=orders, account=account)

    async def _read_orders(self) -> None:
        """The open orders, then every page of fills after the last one: what a poll reads."""
        key = self.ref.key
        orders = await self.service.open_orders(key)
        fills: list[dict[str, Any]] = []
        try:
            for _ in range(_PAGES_MAX):
                page = await self.service.fills(key, self._cursor)
                fills += page["fills"]
                if not page["fills"] or page["cursor"] == self._cursor:
                    break
                self._cursor = page["cursor"]
            else:
                self._want(orders=True, account=False)
        except ConnectorError:
            if fills:  # they are read and kept: the next read starts after them
                await self._tell(fills=fills)
            raise
        await self._tell(orders=orders, fills=fills)


def _retry_after(exc: ConnectorError) -> float:
    """The seconds the venue asked for, or 0."""
    return float(getattr(exc, "retry_after", None) or 0.0)


def _words(connector: Connector) -> StreamsEvents:
    """The connector as one that streams, or the refusal."""
    if not isinstance(connector, StreamsEvents):
        raise ConnectorConfigError(
            f"connector '{connector.id}' says supports_stream but lacks a method of "
            "StreamsEvents. Fix the connector.",
            field="supports_stream",
        )
    return connector


def _asked(name: str, method: Callable[..., T], *args: Any) -> T:
    """Call a method of the connector; only the class of an unexpected error is kept."""
    try:
        return method(*args)
    except ConnectorError:
        raise
    except Exception as exc:
        raise ConnectorConfigError(
            f"the connector's {name} failed ({type(exc).__name__}). Fix the connector.", field=name
        ) from None


def _texts(name: str, value: object) -> list[str]:
    if isinstance(value, (list, tuple)) and all(isinstance(text, str) for text in value):
        return list(value)
    raise ConnectorConfigError(
        f"the connector's {name} must return a list of strings. Fix the connector.", field=name
    )


async def _wire(call: Awaitable[T]) -> T:
    """Await the socket; whatever it raises is a lost connection, named by its class."""
    try:
        return await call
    except Exception as exc:
        raise _LostError(type(exc).__name__) from None


def _size(message: str | bytes) -> int:
    return len(message) if isinstance(message, bytes) else len(message.encode("utf-8", "replace"))


async def watch(
    service: ConnectorService,
    ref: AccountRef,
    on_change: OnChange,
    symbols: Sequence[str] = (),
    *,
    open_socket: Callable[[str], Awaitable[Socket]] | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Keep the stream of ``ref`` open until the service closes or the caller cancels.

    It raises when no new connection can help: an account that is gone, a connector without a
    stream, an address that is refused, or an account this process watches already. ``open_socket``
    and ``sleep`` are the test seam.
    """
    document = service._document(ref)
    cls = service._connector_class(document.connector, document.environment)
    if not cls.capabilities.supports_stream:
        raise ConnectorConfigError(
            f"connector '{ref.connector}' has no event stream. Read its orders and fills instead.",
            field="supports_stream",
        )
    one = _Watch(service, ref, on_change, tuple(symbols), open_socket or dial, sleep)
    key = (str(service.root.resolve()), ref.key)
    with _WATCHED_LOCK:
        if key in _WATCHED:
            raise ConnectorConfigError(
                f"account '{ref.key}' is already watched by this process.", field="account"
            )
        _WATCHED[key] = one
    try:
        await one.run()
    finally:
        with _WATCHED_LOCK:
            del _WATCHED[key]


async def close_all(service: ConnectorService) -> None:
    """End every watch of ``service``; ``ConnectorService.aclose`` calls it first."""
    with _WATCHED_LOCK:
        mine = [one for one in _WATCHED.values() if one.service is service]
    for one in mine:
        await one.stop()
