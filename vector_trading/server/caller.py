"""Whether the HTTP caller of a request is still connected (CAP-05, Spec 33 section 5.6).

A route that may send an order wraps its work in :func:`watch_caller` and passes the predicate it
yields to the connector service, which refuses an order whose caller left before the point of no
return. The watch reads the ASGI ``receive`` channel: once the body is read, the server's next
message is ``http.disconnect``, which it sends when the connection closes. The predicate is
thread-safe, so a command running in a worker thread can read it.

What it cannot see: a client that stops reading but keeps its socket open, a peer that vanished
without a FIN or RST (until the operating system gives up on the connection), and a client behind a
proxy that holds its own connection to this server open after the client left.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import AsyncIterator, Callable

from starlette.requests import Request


@contextlib.asynccontextmanager
async def watch_caller(
    request: Request, gone: threading.Event | None = None
) -> AsyncIterator[Callable[[], bool]]:
    """Yield a predicate that turns true, and stays true, once the caller has disconnected.

    ``gone`` is the event to set, for a caller that made it earlier (a stream starts its command
    before its body runs); by default a new one.
    """
    gone = gone if gone is not None else threading.Event()

    async def watch() -> None:
        while True:
            message = await request.receive()
            if message["type"] == "http.disconnect":
                gone.set()
                return

    task = asyncio.ensure_future(watch())
    try:
        yield gone.is_set
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


__all__ = ["watch_caller"]
