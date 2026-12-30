"""The reads of several plugins at once: at most ``READS`` at a time, the answers in the order in
which they were asked for. What one read does, its time limit and its tries, stays as it is."""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Final, TypeVar

from vector_trading.errors import CancelledError

__all__ = ["READS", "in_order"]

READS: Final = 6
_T = TypeVar("_T")
_R = TypeVar("_R")


def in_order(
    items: Sequence[_T],
    read: Callable[[_T], _R],
    *,
    done: Callable[[int], Any],
    cancelled: Callable[[], bool],
) -> list[_R]:
    """``read`` of each of ``items``. ``done`` hears, in the thread of the caller, how many have
    ended. Once ``cancelled`` says so no other read starts, and ``CancelledError`` is raised; an
    error of a read is raised as it is, and stops the others that wait too."""
    stop = threading.Event()

    def one(item: _T) -> _R:
        if stop.is_set() or cancelled():
            raise CancelledError("cancelled")
        return read(item)

    with ThreadPoolExecutor(max_workers=READS, thread_name_prefix="vth-plugin-read") as pool:
        asked = [pool.submit(one, item) for item in items]
        try:
            for ended, future in enumerate(as_completed(asked), 1):
                future.result()
                done(ended)
        finally:
            stop.set()
    if cancelled():
        raise CancelledError("cancelled")
    return [future.result() for future in asked]
