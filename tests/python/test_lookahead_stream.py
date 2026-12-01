"""The whole run and the prefixes of the look-ahead check in one stream of evaluations.

The prefix children start while the whole run's child runs; each evaluation is still its own
fresh process. The results, the errors and the limits stay those of evaluating the whole run
first and the prefixes after it.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading.errors import AlphaError, AlphaOutputError, CancelledError
from vector_trading.host import child_limits, registry
from vector_trading.services import check as check_service
from vector_trading.services import check_process
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings

ROWS = 2 * 300

# The whole run (600 rows) is slow and fails; every prefix fails at once, differently.
SLOW_WHOLE_FAILS = (
    "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
    "@register_alpha(name='mixed')\n"
    "def mixed(df: DataFrame) -> Series:\n"
    f"    if len(df) < {ROWS}:\n"
    "        raise RuntimeError('a prefix failed')\n"
    "    total = 0\n"
    "    for i in range(30_000_000):\n"
    "        total += i\n"
    "    raise ValueError('the whole run failed')\n"
)
# The whole run is slow and returns text weights; every prefix fails at once.
SLOW_WHOLE_INVALID = SLOW_WHOLE_FAILS.replace(
    "    raise ValueError('the whole run failed')\n", "    return df['symbol']\n"
)
# The whole run passes; every prefix fails.
PREFIX_FAILS = (
    "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
    "@register_alpha(name='mixed')\n"
    "def mixed(df: DataFrame) -> Series:\n"
    f"    if len(df) < {ROWS}:\n"
    "        raise RuntimeError('a prefix failed')\n"
    "    return df['close'] * 0.0\n"
)
CORRECT = (
    "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
    "@register_alpha(name='correct')\n"
    "def correct(df: DataFrame) -> Series:\n"
    "    return (df['close'] > ta.ts_sma(df['close'], 5)) * 1.0\n"
)


@pytest.fixture(autouse=True)
def _clean() -> Any:
    yield
    registry.clear()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    (tmp_path / "alphas").mkdir()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, symbols=2, bars_per_symbol=300)
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    for key in ("VT_DATA_DIR", "VT_ALPHAS_DIR", "VT_PROFILES_DIR", "VT_DB_PATH", "VT_MAX_JOBS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(check_process, "PARALLEL", 4)
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    monkeypatch.setattr(child_limits, "limits_left", dict)
    return settings


def _request(source: str, name: str = "mixed", **check: Any) -> dict[str, Any]:
    return {
        "alpha": name,
        "source": source,
        "dataset": "sample_panel",
        "check": {"lookback": False, **check},
    }


class _Children:
    """Every child the check starts, with the time it started and ended."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.started: list[Any] = []
        self.lock = threading.Lock()
        real = check_process._start

        def start(command: list[str]) -> Any:
            child = real(command)
            with self.lock:
                self.started.append(child)
            return child

        monkeypatch.setattr(check_process, "_start", start)

    def assert_none_left(self) -> None:
        for child in self.started:
            assert child.poll() is not None, f"child {child.pid} still runs"
            with pytest.raises(ProcessLookupError):
                os.killpg(child.pid, 0)


def test_a_slow_whole_run_failure_is_raised_before_a_fast_prefix_failure(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    children = _Children(monkeypatch)

    with pytest.raises(AlphaError) as raised:
        check_service.run_check(settings, _request(SLOW_WHOLE_FAILS))

    assert type(raised.value) is AlphaError
    assert str(raised.value) == "alpha 'mixed' raised ValueError: the whole run failed"
    assert 2 <= len(children.started) <= 4  # prefix children ran beside the whole run
    children.assert_none_left()


def test_a_slow_invalid_whole_run_is_raised_before_a_fast_prefix_failure(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    children = _Children(monkeypatch)

    with pytest.raises(AlphaOutputError) as raised:
        check_service.run_check(settings, _request(SLOW_WHOLE_INVALID))

    assert "a prefix failed" not in str(raised.value)
    assert "String" in str(raised.value) or "str" in str(raised.value)
    assert 2 <= len(children.started) <= 4
    children.assert_none_left()


def test_a_whole_run_the_parent_refuses_is_raised_before_a_prefix_failure(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    children = _Children(monkeypatch)
    real = check_process.parse_result
    refused = "the look-ahead check's evaluation process returned no valid result."

    def parse(raw: bytes, rows: int) -> Any:
        if rows == ROWS:
            time.sleep(1.0)
            raise AlphaError(refused)
        return real(raw, rows)

    monkeypatch.setattr(check_process, "parse_result", parse)

    with pytest.raises(AlphaError) as raised:
        check_service.run_check(settings, _request(PREFIX_FAILS))

    assert type(raised.value) is AlphaError
    assert str(raised.value) == refused
    children.assert_none_left()


def test_a_prefix_failure_after_a_good_whole_run_is_raised(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    children = _Children(monkeypatch)

    with pytest.raises(AlphaError) as raised:
        check_service.run_check(settings, _request(PREFIX_FAILS))

    assert str(raised.value) == "alpha 'mixed' raised RuntimeError: a prefix failed"
    children.assert_none_left()


def test_the_report_keeps_the_whole_runs_seconds_and_weights(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole: list[tuple[str, list[Any], float]] = []
    others: list[tuple[str, list[Any], float]] = []
    real = check_process.evaluate_in_child

    def spy(request: Any, panel: Any, given: Any, cancel: Any = None, timeout: Any = None) -> Any:
        dtype, weights, seconds = real(request, panel, given, cancel, timeout)
        (whole if len(panel) == ROWS else others).append((dtype, weights, seconds))
        return dtype, weights, seconds

    monkeypatch.setattr(check_process, "evaluate_in_child", spy)
    keep: dict[str, Any] = {}
    with check_service.run_hooks(None, keep):
        report = check_service.run_check(settings, _request(CORRECT, "correct"))

    assert report.prefix_status == "PASS", report.message
    ((dtype, weights, seconds),) = whole
    assert others
    assert report.alpha_eval_seconds == seconds
    assert keep["weights"] == weights
    assert keep["dtype"] == dtype


def test_under_a_limit_the_whole_run_then_each_prefix_runs_alone_with_its_own_limits(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[tuple[str, int]] = []
    lock = threading.Lock()
    now, most = [0], [0]
    real_eval = check_process.evaluate_in_child

    def limits() -> dict[str, int]:
        events.append(("limits", 0))
        return {"cpu": 600}

    def spy(request: Any, panel: Any, given: Any, cancel: Any = None, timeout: Any = None) -> Any:
        ns = max(n for n in _core._datetime_ns(panel) if n is not None)
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        events.append(("eval", ns))
        try:
            return real_eval(request, panel, given, cancel, timeout)
        finally:
            with lock:
                now[0] -= 1

    monkeypatch.setattr(child_limits, "limits_left", limits)
    monkeypatch.setattr(check_process, "evaluate_in_child", spy)
    children = _Children(monkeypatch)
    real_start = check_process._start

    def start(command: list[str]) -> Any:
        events.append(("start", 0))
        return real_start(command)

    monkeypatch.setattr(check_process, "_start", start)

    report = check_service.run_check(settings, _request(CORRECT, "correct", samples=5))

    assert report.prefix_status == "PASS", report.message
    assert most[0] == 1
    evals = [ns for kind, ns in events if kind == "eval"]
    panel = data_service.load_panel(settings, "sample_panel", None, None, None)
    times = sorted(set(_core._datetime_ns(panel)))
    tested = check_service.sample_indices(len(times), 5)
    assert evals == [times[-1]] + [times[i] for i in tested]
    # each child is started right after its evaluation read what is left (as on main)
    steps = [kind for kind, _ in events]
    starts = [i for i, kind in enumerate(steps) if kind == "start"]
    assert len(starts) == len(evals)
    assert all(steps[i - 1] == "limits" and steps[i - 2] == "eval" for i in starts)
    children.assert_none_left()


def test_a_panel_with_no_tested_bar_starts_only_the_whole_run(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    close = [100.0, 101.0]
    panel = _core._panel_from_columns(
        {
            "datetime": [1_704_070_800_000_000_000] * 2,
            "symbol": ["A", "B"],
            "open": close, "high": close, "low": close, "close": close, "volume": close,
        },
        interval="1h",
    )  # fmt: skip
    children = _Children(monkeypatch)

    with check_service.loaded_window(panel, "one-bar"):
        report = check_service.run_check(settings, _request(CORRECT, "correct"))

    assert report.prefix_status == "SKIP"
    assert report.prefix_bars_tested == 0
    assert len(children.started) == 1
    children.assert_none_left()


def test_cancelling_the_stream_stops_every_child(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    children = _Children(monkeypatch)

    class Token:
        @property
        def cancelled(self) -> bool:
            return len(children.started) >= 3

    with pytest.raises(CancelledError):
        check_service.run_check(settings, _request(SLOW_WHOLE_FAILS), cancel=Token())

    assert len(children.started) >= 3
    children.assert_none_left()
