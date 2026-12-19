"""The live export stream: ``GET /api/v1/export/events`` (Spec 38 section 6).

A holder of an export key reads the events of the key's topics as server-sent events. The body
is an async generator: no thread is held for the life of a stream. The key check runs first, so
nothing is counted, subscribed or started for a refused request.

A stream ends when the server shuts down. The server waits for open responses before it stops,
so each stream looks for the exit request of the uvicorn server that runs it: the handler that
server installs for ``SIGINT`` while it serves. No handler is installed or replaced here.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import signal
import threading
from collections.abc import AsyncIterator, Callable
from typing import Any

import anyio.to_thread
from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from vector_trading.server.export_auth import ExportAuthError, export_auth_for, require_key
from vector_trading.services.export import ExportEvent, Feed
from vector_trading.services.export.feed import OVERFLOW, Subscription
from vector_trading.services.export_keys import TOPICS, ExportKey

router = APIRouter(prefix="/export", tags=["export"])
#: Registered after every other export route and before the web UI fallback (section 5.1).
catch_all = APIRouter()

#: Seconds without a frame before the ``: keep-alive`` comment; tests may patch it.
KEEPALIVE_S = 15.0
#: Seconds between two checks that the key is still active; tests may patch it.
REVOKE_CHECK_S = 2.0
#: Seconds between two looks for a server shutdown; tests may patch it.
EXIT_CHECK_S = 0.5
RETRY_MS = 5000
MAX_KEY_STREAMS = 4
MAX_STREAMS = 32

_HEADERS = {
    "Cache-Control": "no-store",
    "X-Accel-Buffering": "no",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
_MEDIA_TYPE = "text/event-stream; charset=utf-8"
_TOPIC_LIST = ", ".join(TOPICS)
_KEEPALIVE = ": keep-alive\n\n"


class StreamLimits:
    """Open export streams per key and per server, held on ``app.state.export_streams``."""

    def __init__(self, per_key: int = MAX_KEY_STREAMS, total: int = MAX_STREAMS) -> None:
        self.per_key = per_key
        self.total = total
        self._lock = threading.Lock()
        self._open: dict[str, int] = {}

    def open_count(self, key_id: str | None = None) -> int:
        """Open streams of one key, or of the server when ``key_id`` is ``None``."""
        with self._lock:
            if key_id is None:
                return sum(self._open.values())
            return self._open.get(key_id, 0)

    def acquire(self, key_id: str) -> None:
        """Count one stream of ``key_id``, or refuse it with 429 or 503."""
        with self._lock:
            if self._open.get(key_id, 0) >= self.per_key:
                raise ExportAuthError(
                    429,
                    "TOO_MANY_STREAMS",
                    f"this key already has {self.per_key} open streams; close one first",
                    {"limit": str(self.per_key)},
                )
            if sum(self._open.values()) >= self.total:
                raise ExportAuthError(
                    503,
                    "EXPORT_BUSY",
                    f"the server already has {self.total} open export streams; try again later",
                    {"limit": str(self.total)},
                )
            self._open[key_id] = self._open.get(key_id, 0) + 1

    def release(self, key_id: str) -> None:
        """Forget one stream of ``key_id``."""
        with self._lock:
            left = self._open.get(key_id, 0) - 1
            if left > 0:
                self._open[key_id] = left
            else:
                self._open.pop(key_id, None)


class EventStream(StreamingResponse):
    """A streaming response that runs ``cleanup`` once, however the stream ends: the generator
    returns, the client goes away, a send fails or the server cancels the task."""

    def __init__(self, content: AsyncIterator[str], cleanup: Callable[[], None]) -> None:
        super().__init__(content, media_type=_MEDIA_TYPE, headers=_HEADERS)
        self._cleanup = cleanup

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._cleanup()


def _feed(request: Request) -> Feed:
    feed = getattr(request.app.state, "export_feed", None)
    if not isinstance(feed, Feed):
        raise RuntimeError("the export feed is not configured")
    return feed


def _limits(request: Request) -> StreamLimits:
    limits = getattr(request.app.state, "export_streams", None)
    if not isinstance(limits, StreamLimits):
        raise RuntimeError("the export stream limits are not configured")
    return limits


def requested_topics(request: Request, key: ExportKey) -> list[str]:
    """The ``topics`` comma list, trimmed and deduplicated, or the key's topics when it is
    missing or empty; an unknown name is 400 and a name not on the key is 403."""
    raw = ",".join(request.query_params.getlist("topics"))
    names: list[str] = []
    for part in raw.split(","):
        name = part.strip()
        if name and name not in names:
            names.append(name)
    for name in names:
        if name not in TOPICS:
            raise ExportAuthError(
                400,
                "TOPIC_UNKNOWN",
                f"unknown topic '{name}'; topics: {_TOPIC_LIST}",
                {"topic": name},
            )
    for name in names:
        if name not in key.topics:
            raise ExportAuthError(
                403,
                "TOPIC_NOT_ALLOWED",
                f"this key does not allow topic '{name}'",
                {"topic": name},
            )
    return sorted(names or key.topics)


def _control(name: str, data: dict[str, Any]) -> str:
    payload = json.dumps(data, separators=(",", ":"))
    return f"event: {name}\ndata: {payload}\n\n"


def _snapshot_frame(event: ExportEvent) -> str:
    return f"event: {event.topic}\ndata: {event.to_json()}\n\n"


def _event_frame(event: ExportEvent) -> str:
    return f"id: {event.id}\nevent: {event.topic}\ndata: {event.to_json()}\n\n"


def server_exiting() -> bool:
    """Whether the server running this process was asked to stop.

    The serving uvicorn server holds ``SIGINT`` with its own bound ``handle_exit``, which sets the
    server's ``should_exit``; any other handler (a test client, no server) gives ``False``.
    """
    server = getattr(signal.getsignal(signal.SIGINT), "__self__", None)
    return getattr(server, "should_exit", False) is True


async def _frames(
    request: Request, feed: Feed, sub: Subscription, topics: list[str], key_id: str
) -> AsyncIterator[str]:
    """The frames of section 6.3, then events until revocation, overflow, disconnect or the
    server's shutdown."""
    auth = export_auth_for(request.app)
    store = auth.get_key_store()
    loop = asyncio.get_running_loop()

    yield f"retry: {RETRY_MS}\n\n"
    hello = {"boot": feed.boot, "topics": topics, "resumed": sub.resumed}
    yield _control("hello", hello)
    if not sub.resumed:
        for event in await anyio.to_thread.run_sync(feed.snapshot, topics):
            yield _snapshot_frame(event)
    if sub.reset:
        yield _control("reset", {})

    last_frame = loop.time()
    next_check = last_frame + REVOKE_CHECK_S
    while not server_exiting():
        wait = min(next_check, last_frame + KEEPALIVE_S, loop.time() + EXIT_CHECK_S) - loop.time()
        item = None
        with contextlib.suppress(TimeoutError):
            item = await asyncio.wait_for(sub.queue.get(), timeout=max(wait, 0.0))
        if item is OVERFLOW:
            yield _control("overflow", {})
            return
        if isinstance(item, ExportEvent):
            yield _event_frame(item)
            last_frame = loop.time()
        if loop.time() >= next_check:
            active = store is not None and await anyio.to_thread.run_sync(
                store.is_active, key_id, auth.now()
            )
            if not active:
                yield _control("revoked", {})
                return
            next_check = loop.time() + REVOKE_CHECK_S
        if loop.time() - last_frame >= KEEPALIVE_S:
            yield _KEEPALIVE
            last_frame = loop.time()


# Out of the OpenAPI schema: an event stream cannot be called from /docs, and remote mode has no
# schema. The export tests cover the guard's answers on every route under the prefix.
@router.get("/events", include_in_schema=False)
async def events(request: Request, key: ExportKey = Depends(require_key)) -> EventStream:
    """Stream the events of the key's topics (Spec 38 section 6)."""
    topics = requested_topics(request, key)
    feed = _feed(request)
    limits = _limits(request)
    limits.acquire(key.id)
    try:
        feed.ensure_started()
        sub = feed.subscribe(
            topics, request.headers.get("last-event-id"), asyncio.get_running_loop()
        )
    except BaseException:
        limits.release(key.id)
        raise

    def cleanup() -> None:
        feed.unsubscribe(sub)
        limits.release(key.id)

    return EventStream(_frames(request, feed, sub, topics, key.id), cleanup)


_ALL_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


@catch_all.api_route(
    "/export/{rest:path}", methods=_ALL_METHODS, include_in_schema=False, status_code=404
)
async def unrouted(_key: ExportKey = Depends(require_key)) -> None:
    """Every other path under the prefix: the key check, then 404 ``NOT_FOUND``."""
    raise ExportAuthError(404, "NOT_FOUND", "not found")


__all__ = [
    "KEEPALIVE_S",
    "MAX_KEY_STREAMS",
    "MAX_STREAMS",
    "REVOKE_CHECK_S",
    "EventStream",
    "StreamLimits",
    "catch_all",
    "requested_topics",
    "router",
]
