"""CancelToken, ProgressEvent and GIL release (Spec 03, section 5.1; Spec 25, section 10)."""

from __future__ import annotations

import os
import sys
import threading
import time

import pytest
from panels import make_panel

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading._core import errors


def test_cancel_token_basics() -> None:
    token = _core.CancelToken()
    assert token.cancelled is False
    token.check()
    token.cancel()
    assert token.cancelled is True
    with pytest.raises(errors.CancelledError):
        token.check()
    assert "cancelled=True" in repr(token)


def test_wait_returns_at_once_when_cancelled_and_wakes_other_threads() -> None:
    token = _core.CancelToken()
    token.cancel()
    start = time.monotonic()
    assert token.wait(5.0) is True
    assert time.monotonic() - start < 0.5

    fresh = _core.CancelToken()
    assert fresh.wait(0.01) is False
    threading.Timer(0.05, fresh.cancel).start()
    start = time.monotonic()
    assert fresh.wait(10.0) is True
    assert time.monotonic() - start < 5.0


def test_progress_event_clamps_and_rounds_percent() -> None:
    event = _core.ProgressEvent("download", 2400.0, 4320.0, 26.44, label="BTCUSDT")
    assert (event.stage, event.done, event.total, event.percent, event.label) == (
        "download",
        2400.0,
        4320.0,
        26.4,
        "BTCUSDT",
    )
    assert _core.ProgressEvent("x", 1.0, percent=140.0).percent == 100.0
    assert _core.ProgressEvent("x", 1.0, percent=-5.0).percent == 0.0
    assert event == _core.ProgressEvent("download", 2400.0, 4320.0, 26.44, label="BTCUSDT")


def _large_series(symbols: int = 40, bars: int = 3000) -> _core.Series:
    rows = [
        (f"S{s:03d}", b, 100.0 + ((s * 31 + b * 17) % 50))
        for s in range(symbols)
        for b in range(1, bars + 1)
    ]
    return make_panel(rows)["close"]


def test_methods_release_the_gil_so_python_threads_make_progress() -> None:
    # Rolling statistics run on Polars and are fast, so the panel must be large enough for the
    # call to outlast the 50 ms floor below.
    series = _large_series(symbols=60, bars=12000)
    done = threading.Event()
    timings: dict[str, float] = {}

    def heavy() -> None:
        start = time.monotonic()
        for _ in range(10):
            series.rolling(300).quantile(0.5)
        timings["heavy"] = time.monotonic() - start
        done.set()

    worker = threading.Thread(target=heavy)
    worker.start()
    ticks = 0
    while not done.is_set():
        ticks += 1
        time.sleep(0.001)
    worker.join()
    # With the GIL held for the whole call the main thread would tick about once.
    assert timings["heavy"] > 0.05, "the operation was too fast to prove anything"
    assert ticks > 5


@pytest.mark.serial
@pytest.mark.skipif(
    (os.cpu_count() or 1) < 4,
    reason="one Polars call fills a small thread pool, so a second thread's call would queue behind it",
)
def test_two_threads_run_rust_work_concurrently() -> None:
    """A second thread's Rust calls finish while the first thread is still inside one.

    No duration is compared with another, so a busy machine only slows both threads down. The forced
    GIL hand-over is switched off, so the second thread runs only when the long call gives the lock up
    by itself. With the lock held, or with Rust calls serialized behind another lock, fewer than the
    five short calls finish first.
    """
    long_series = _large_series(symbols=60, bars=12000)
    short_series = _large_series(symbols=2, bars=200)
    started = threading.Event()
    finished = threading.Event()

    def long_call() -> None:
        started.set()
        long_series.rolling(3000).rank()
        finished.set()

    interval = sys.getswitchinterval()
    sys.setswitchinterval(60.0)
    try:
        worker = threading.Thread(target=long_call)
        worker.start()
        started.wait()
        overlapped = 0
        while overlapped < 5:
            short_series.rolling(5).median()
            # Offers the lock back, so a first thread that is done can say so before the count.
            time.sleep(0.001)
            if finished.is_set():
                break
            overlapped += 1
        worker.join()
    finally:
        sys.setswitchinterval(interval)
    assert overlapped == 5, f"only {overlapped} short calls finished during the long call"
