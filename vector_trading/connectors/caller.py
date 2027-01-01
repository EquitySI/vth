"""A submit whose caller has left is not sent (CAP-05, Spec 33 section 5.6).

A caller that can go away without the service noticing (an HTTP client) hands ``submit`` a
predicate, ``gone``, that turns true once it has left. The service reads it while it waits for the
account lock and right before the send journal line; after that read the order is sent whatever
the caller does. A caller that passes no predicate (the CLI in a terminal, a library) is never
asked. A cancel reads only a predicate of its own, never that of the service: an order left open is
the risky side.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, Final

from vector_trading.connectors.errors import CallerGone

#: True once the caller of a submit has left; read from any thread.
Gone = Callable[[], bool]

#: How often a submit in the in-process queue looks at its caller.
_POLL_SECONDS: Final = 0.05


def caller_left(key: str, client_order_id: str) -> CallerGone:
    """The refusal (``CANCELLED``) of a submit whose caller left before it was sent."""
    return CallerGone(
        f"the caller of order '{client_order_id}' on '{key}' disconnected before the order was "
        "sent. Nothing was sent and the id was not used; send it again to place the order.",
        client_order_id=client_order_id,
    )


def cancel_left(key: str, client_order_id: str) -> CallerGone:
    """The refusal (``CANCELLED``) of a cancel that its caller no longer wanted when it was due."""
    return CallerGone(
        f"the cancel of order '{client_order_id}' on '{key}' was not sent: its caller did not want "
        "it any more.",
        client_order_id=client_order_id,
    )


async def queue(lock: asyncio.Lock, gone: Gone) -> bool:
    """Take ``lock`` in its first-come order; ``False``, holding nothing, once ``gone()``.

    The acquire runs as its own task so it keeps its place in the queue while this coroutine
    looks at the caller every 50 ms. Leaving cancels that task; an acquire that won the lock in
    the same moment releases it at once. A cancellation of this coroutine leaves the same way.
    """
    if gone():
        return False
    acquire = asyncio.ensure_future(lock.acquire())
    try:
        while True:
            done, _ = await asyncio.wait({acquire}, timeout=_POLL_SECONDS)
            if done:
                return True
            if gone():
                break
    except BaseException:
        _abandon(lock, acquire)
        raise
    _abandon(lock, acquire)
    return False


def _abandon(lock: asyncio.Lock, acquire: asyncio.Future[Any]) -> None:
    """Give up a pending acquire; release the lock if the acquire got it after all."""

    def release_if_won(task: asyncio.Future[Any]) -> None:
        if not task.cancelled() and task.exception() is None:
            lock.release()

    acquire.cancel()
    acquire.add_done_callback(release_if_won)


__all__ = ["Gone", "caller_left", "cancel_left", "queue"]
