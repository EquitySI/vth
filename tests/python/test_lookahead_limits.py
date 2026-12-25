"""The resource limits of the look-ahead check's children (Spec 06 section 3.7).

A process with a CPU time or data limit (an evaluation step) runs one child at a time and each
child gets only what is left, so the process and its children stay within the limits; the thread
limits pass to the child; ``VT_MAX_JOBS`` caps the children at once.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.errors import AlphaError
from vector_trading.host import child_limits, lookahead_child, registry
from vector_trading.services import check as check_service
from vector_trading.services import check_process
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings

LINUX = sys.platform.startswith("linux")
MIB = 1 << 20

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
    return settings


def _parent(script: str, *args: str) -> dict[str, Any]:
    """Run ``script`` as a separate process (its limits never touch the test process)."""
    done = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script), *args],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    result: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    return result


# ---- threads and children at once -----------------------------------------------------------


def test_a_child_keeps_the_thread_limits() -> None:
    env = {"PATH": "/bin", "POLARS_MAX_THREADS": "2", "RAYON_NUM_THREADS": "2", "VT_MAX_JOBS": "1"}

    out = check_process.child_env(env)

    assert out == {"PATH": "/bin", "POLARS_MAX_THREADS": "2", "RAYON_NUM_THREADS": "2"}


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", 1), ("2", 2), ("x", 1), ("2.5", 1), ("", 1), ("0", 1), ("-3", 1), ("99", 4)],
)
def test_vt_max_jobs_caps_the_children_and_a_bad_value_counts_as_one(
    value: str, expected: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(child_limits, "limits_left", dict)
    monkeypatch.setattr(os, "cpu_count", lambda: 8)

    assert child_limits.max_children({"VT_MAX_JOBS": value}) == expected


def test_a_process_under_a_limit_runs_one_child_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    monkeypatch.setattr(child_limits, "limits_left", lambda: {"cpu": 600})

    assert child_limits.max_children({"VT_MAX_JOBS": "4"}) == 1


def _in_flight(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> int:
    """The most evaluations that ran at once during a check of ``correct``."""
    lock = threading.Lock()
    now, most = [0], [0]
    real = check_process.evaluate_in_child

    def spy(*args: Any, **kwargs: Any) -> Any:
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
        try:
            return real(*args, **kwargs)
        finally:
            with lock:
                now[0] -= 1

    monkeypatch.setattr(check_process, "evaluate_in_child", spy)
    monkeypatch.setattr(check_process, "PARALLEL", 4)
    request = {"alpha": None, "source": CORRECT, "dataset": "sample_panel"}
    report = check_service.run_check(settings, {**request, "check": {"lookback": False}})
    assert report.prefix_status == "PASS", report.message
    return most[0]


def test_the_check_runs_one_child_at_a_time_with_vt_max_jobs_1(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_MAX_JOBS", "1")

    assert _in_flight(settings, monkeypatch) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX resource limits")
def test_the_check_runs_one_child_at_a_time_under_a_limit(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_MAX_JOBS", "4")
    monkeypatch.setattr(child_limits, "limits_left", lambda: {"cpu": 600})

    assert _in_flight(settings, monkeypatch) == 1


@pytest.mark.skipif((os.cpu_count() or 1) < 2, reason="needs two CPUs")
def test_without_a_limit_the_check_still_runs_children_side_by_side(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_MAX_JOBS", "4")
    monkeypatch.setattr(child_limits, "limits_left", dict)

    assert _in_flight(settings, monkeypatch) > 1


# ---- what a child gets ----------------------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX resource limits")
def test_a_process_without_limits_gives_its_children_none() -> None:
    import resource

    if resource.getrlimit(resource.RLIMIT_CPU)[0] != resource.RLIM_INFINITY:
        pytest.skip("this test process has a CPU time limit")
    if resource.getrlimit(resource.RLIMIT_DATA)[0] != resource.RLIM_INFINITY:
        pytest.skip("this test process has a data limit")
    before = [resource.getrlimit(r) for r in (resource.RLIMIT_CPU, resource.RLIMIT_DATA)]

    assert child_limits.limits_left() == {}
    child_limits.apply({})

    assert [resource.getrlimit(r) for r in (resource.RLIMIT_CPU, resource.RLIMIT_DATA)] == before


@pytest.mark.parametrize("limits", [{"cpu": 1}, {"cpu": 0}, {"cpu": -5}, {"data": 0}])
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX resource limits")
def test_a_limit_with_nothing_left_is_refused_before_it_is_set(limits: dict[str, int]) -> None:
    import resource

    before = [resource.getrlimit(r) for r in (resource.RLIMIT_CPU, resource.RLIMIT_DATA)]

    with pytest.raises(OSError, match=r"no .* is left"):
        child_limits.apply(limits)

    assert [resource.getrlimit(r) for r in (resource.RLIMIT_CPU, resource.RLIMIT_DATA)] == before


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX resource limits")
def test_a_child_that_cannot_set_its_limits_runs_no_alpha() -> None:
    out = lookahead_child.evaluate_request({"limits": {"data": 0}}, b"")

    assert out["error"]["type"] == "OSError"
    assert "no data is left" in out["error"]["message"]


@pytest.mark.parametrize(
    ("left", "what"), [({"cpu": 1}, "CPU time"), ({"cpu": -4}, "CPU time"), ({"data": 0}, "memory")]
)
def test_a_check_with_nothing_left_fails_and_starts_no_child(
    left: dict[str, int], what: str, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[Any] = []
    monkeypatch.setattr(child_limits, "limits_left", lambda: dict(left))
    monkeypatch.setattr(check_process, "_start", started.append)
    request = {"alpha": None, "source": CORRECT, "dataset": "sample_panel"}

    with pytest.raises(AlphaError, match=f"ran out of the {what}"):
        check_service.run_check(settings, {**request, "check": {"lookback": False}})

    assert started == []


# ---- the totals stay within the parent's limits ---------------------------------------------

CPU_PARENT = """
    import json, resource, sys
    from vector_trading.errors import VectorTradingError
    from vector_trading.services import check as check_service
    from vector_trading.services.settings import load_settings

    own = resource.getrusage(resource.RUSAGE_SELF)
    soft = int(own.ru_utime + own.ru_stime) + int(sys.argv[3])
    resource.setrlimit(resource.RLIMIT_CPU, (soft, soft + 1))
    settings = load_settings({"VT_HOME": sys.argv[1]})
    source = open(sys.argv[2]).read()
    request = {"alpha": None, "source": source, "dataset": "sample_panel"}
    try:
        report = check_service.run_check(settings, {**request, "check": {"lookback": False}})
        outcome = ["report", report.prefix_status]
    except VectorTradingError as exc:
        outcome = [type(exc).__name__, str(exc)]
    own = resource.getrusage(resource.RUSAGE_SELF)
    done = resource.getrusage(resource.RUSAGE_CHILDREN)
    total = own.ru_utime + own.ru_stime + done.ru_utime + done.ru_stime
    print(json.dumps({"soft": soft, "outcome": outcome, "total": total}))
"""

BURN = (
    "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
    "@register_alpha(name='burn')\n"
    "def burn(df: DataFrame) -> Series:\n"
    "    total = 0\n"
    "    for i in range(8_000_000):\n"
    "        total += i\n"
    "    return (df['close'] > ta.ts_sma(df['close'], 5)) * 1.0\n"
)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX resource limits")
def test_a_check_under_a_cpu_limit_stays_within_it_with_its_children(
    settings: Settings, tmp_path: Path
) -> None:
    source = tmp_path / "burn.py"
    source.write_text(BURN)

    out = _parent(CPU_PARENT, str(settings.home), str(source), "6")

    assert out["outcome"][0] == "AlphaError", out
    assert out["total"] <= out["soft"], out


MEMORY_PARENT = """
    import json, resource, sys
    from vector_trading.host import child_limits, registry
    from vector_trading.services import check_process
    from vector_trading.services import data as data_service
    from vector_trading.services import parity
    from vector_trading.services.settings import load_settings

    settings = load_settings({"VT_HOME": sys.argv[1]})
    panel = data_service.load_panel(settings, "sample_panel", None, None, None)
    limit = child_limits._data_in_use(0) + 512 * 2 ** 20
    resource.setrlimit(resource.RLIMIT_DATA, (limit, limit))
    own = resource.getrusage(resource.RUSAGE_SELF)
    cpu = int(own.ru_utime + own.ru_stime) + 300
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    real, in_use = child_limits.limits_left, child_limits._data_in_use
    seen, read = [], []

    # The figure ``limits_left`` itself read: a second look can find more, as another thread of
    # this process may take memory in between.
    def look(whole):
        read.append(in_use(whole))
        return read[-1]

    def spy():
        left = real()
        seen.append({"left": left, "parent_data": read[-1]})
        return left

    child_limits._data_in_use = look
    child_limits.limits_left = spy
    registry._unsafe_granted = True
    source = open(sys.argv[2]).read().replace("PARENT_LIMIT", str(limit))
    specs = registry.load_source(source, "limits.py", unsafe_imports=True)
    out = {s.name: sorted(set(parity.fresh_weights(s, panel, {})[0])) for s in specs}
    print(json.dumps({"limit": limit, "cpu": cpu, "seen": seen, "weights": out}))
"""

MEMORY_ALPHAS = (
    "import resource\n"
    "from vector_trading import register_alpha\n\n"
    "def _used():\n"
    "    for line in open('/proc/self/status'):\n"
    "        if line.startswith('VmData:'):\n"
    "            return int(line.split()[1]) * 1024\n\n"
    "def _raised(which):\n"
    "    soft, hard = resource.getrlimit(which)\n"
    "    try:\n"
    "        resource.setrlimit(which, (hard + 1, hard + 1))\n"
    "    except (ValueError, OSError):\n"
    "        return 0.0\n"
    "    return 1.0\n\n"
    "@register_alpha(name='fits')\n"
    "def fits(df):\n"
    "    try:\n"
    "        block = bytearray(PARENT_LIMIT - _used() - 64 * 2 ** 20)\n"
    "    except MemoryError:\n"
    "        return df['close'] * 0.0\n"
    "    return df['close'] * 0.0 + float(len(block) > 0)\n\n"
    "@register_alpha(name='data_soft')\n"
    "def data_soft(df):\n"
    "    return df['close'] * 0.0 + float(resource.getrlimit(resource.RLIMIT_DATA)[0])\n\n"
    "@register_alpha(name='data_hard')\n"
    "def data_hard(df):\n"
    "    return df['close'] * 0.0 + float(resource.getrlimit(resource.RLIMIT_DATA)[1])\n\n"
    "@register_alpha(name='cpu_hard')\n"
    "def cpu_hard(df):\n"
    "    return df['close'] * 0.0 + float(resource.getrlimit(resource.RLIMIT_CPU)[1])\n\n"
    "@register_alpha(name='raises_a_limit')\n"
    "def raises_a_limit(df):\n"
    "    data = _raised(resource.RLIMIT_DATA)\n"
    "    cpu = _raised(resource.RLIMIT_CPU)\n"
    "    return df['close'] * 0.0 + data + 10.0 * cpu\n"
)


@pytest.mark.skipif(not LINUX, reason="reads VmData from /proc (Linux, as the step's data limit)")
def test_a_child_gets_only_the_memory_and_cpu_its_parent_has_left(
    settings: Settings, tmp_path: Path
) -> None:
    source = tmp_path / "limits.py"
    source.write_text(MEMORY_ALPHAS)

    out = _parent(MEMORY_PARENT, str(settings.home), str(source))

    limit, weights = out["limit"], out["weights"]
    assert weights["fits"] == [0.0], "the child could use memory its parent holds"
    assert weights["raises_a_limit"] == [0.0], "the child could raise a limit again"
    assert len(out["seen"]) == len(weights)
    for seen in out["seen"]:
        assert seen["left"]["data"] == limit - seen["parent_data"]
        assert seen["left"]["data"] + seen["parent_data"] <= limit
        assert 2 <= seen["left"]["cpu"] < out["cpu"]
    # One child runs for each alpha, in this order. The parent holds a little more from one to the
    # next, so a child is compared with what its own parent had left at its start.
    left = {name: seen["left"] for name, seen in zip(weights, out["seen"], strict=True)}
    assert weights["data_soft"] == [left["data_soft"]["data"]]
    assert weights["data_hard"] == [left["data_hard"]["data"]]
    assert weights["cpu_hard"] == [left["cpu_hard"]["cpu"]]
    assert all(0 < one["data"] < limit and one["cpu"] < out["cpu"] for one in left.values())


# ---- the parent holds only the frames of the running children -------------------------------


class _Counted:
    """A panel whose ``slice_time`` calls are counted."""

    def __init__(self, panel: Any, cuts: list[int]) -> None:
        self._panel = panel
        self._cuts = cuts

    def slice_time(self, *args: Any, **kwargs: Any) -> Any:
        self._cuts[0] += 1
        return self._panel.slice_time(*args, **kwargs)

    def __getitem__(self, key: Any) -> Any:
        return self._panel[key]

    def __len__(self) -> int:
        return len(self._panel)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._panel, name)


@pytest.mark.parametrize("jobs", [1, 2])
def test_a_frame_is_cut_only_when_a_child_is_about_to_take_it(
    jobs: int, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    cuts, calls, ahead = [0], [0], [0]
    lock = threading.Lock()
    real_init = check_service._Alpha.__init__
    real_eval = check_process.evaluate_in_child

    def init(self: Any, spec: Any, panel: Any, *args: Any, **kwargs: Any) -> None:
        real_init(self, spec, panel, *args, **kwargs)
        self.panel = _Counted(self.panel, cuts)

    def spy(*args: Any, **kwargs: Any) -> Any:
        with lock:
            calls[0] += 1
            ahead[0] = max(ahead[0], cuts[0] - calls[0])
        return real_eval(*args, **kwargs)

    monkeypatch.setattr(check_service._Alpha, "__init__", init)
    monkeypatch.setattr(check_process, "evaluate_in_child", spy)
    monkeypatch.setattr(check_process, "PARALLEL", 4)
    monkeypatch.setattr(os, "cpu_count", lambda: 8)
    monkeypatch.setattr(child_limits, "limits_left", dict)
    monkeypatch.setenv("VT_MAX_JOBS", str(jobs))
    request = {"alpha": None, "source": CORRECT, "dataset": "sample_panel"}

    report = check_service.run_check(settings, {**request, "check": {"lookback": False}})

    assert report.prefix_status == "PASS", report.message
    assert cuts[0] > 10
    assert ahead[0] <= jobs - 1
