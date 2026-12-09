"""The data cache of a process (Spec 27 section 12): the same data with and without it, staleness,
the budget, the settings, the three commands and the status files of other processes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading.cli import runner
from vector_trading.cli.main import app, root_command
from vector_trading.errors import ConfigError
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import data_cache, data_settings
from vector_trading.services import optimize as optimize_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

pytestmark = pytest.mark.integration

ALPHA = """
from vector_trading import register_alpha, ta


@register_alpha(name="cache_probe")
def cache_probe(df, window: int = 10):
    # writes a column into the df it is given: it must never reach a later run
    if "x" in df.columns:
        raise RuntimeError("saw the column another run wrote")
    df["x"] = ta.ts_ema(df["close"], span=window)
    return (df["close"] > df["x"]) * 1.0
"""


@pytest.fixture(autouse=True)
def fresh_cache(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Each test starts as a new process does: no cache, and no limit from the environment."""
    for limit in data_settings.LIMITS:
        monkeypatch.delenv(limit.variable, raising=False)
    data_cache.clear()
    monkeypatch.setattr(data_cache, "_cache", None)
    yield
    data_cache.clear()


@pytest.fixture
def settings(tmp_path: Path) -> Iterator[Settings]:
    registry.clear()
    clear_custom()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "cache_probe.py").write_text(ALPHA)
    registry.discover_alphas(tmp_path / "alphas")
    found = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(found, "main", symbols=4, bars_per_symbol=1200)
    yield found
    registry.clear()


@pytest.fixture
def store(settings: Settings) -> Iterator[Store]:
    opened = Store(settings.db_path)
    yield opened
    opened.close()


def _vth(settings: Settings, *args: str) -> Any:
    return CliRunner().invoke(app, [*args, "--home", str(settings.home)])


def _data(settings: Settings, *args: str) -> Any:
    result = _vth(settings, *args, "--json")
    assert result.exit_code == 0, result.stdout + result.stderr
    return json.loads(result.stdout)["data"]


def _counts() -> dict[str, Any]:
    return data_cache.own_process(0)


def _run(settings: Settings, store: Store, dataset: str = "main") -> dict[str, Any]:
    """Everything a backtest computes from its data."""
    request = {"alpha": "cache_probe", "dataset": dataset}
    out = backtest_service.run_backtest(settings, store, request)
    return {
        "metrics": out["metrics"],
        "equity": store.get_series(out["run_id"], "equity"),
        "trades": store.get_series(out["run_id"], "trades"),
    }


# -- what a run reads ----------------------------------------------------------------------------


def test_a_backtest_is_the_same_with_the_cache_off_cold_warm_and_after_an_eviction(
    settings: Settings, store: Store
) -> None:
    data_service.generate_sample(settings, "other", symbols=5, bars_per_symbol=1200, seed=3)
    data_settings.save({"cache_budget_mb": 0}, settings.data_dir)
    off = _run(settings, store)
    assert _counts()["entries"] == [] and _counts()["misses"] == 0
    assert off["trades"], "the alpha has to trade for the comparison to mean something"

    data_settings.save({"cache_budget_mb": 1}, settings.data_dir)  # holds one of the two
    cold = _run(settings, store)
    assert (_counts()["misses"], _counts()["hits"]) == (1, 0)
    warm = _run(settings, store)
    assert _counts()["misses"] == 1 and _counts()["hits"] >= 1

    _run(settings, store, "other")
    assert _counts()["evictions"] == 1
    assert [e["dataset"] for e in _counts()["entries"]] == ["other"]
    again = _run(settings, store)
    assert _counts()["misses"] == 3

    assert cold == off and warm == off and again == off


@pytest.mark.parametrize(
    "cut",
    [
        {"start": "2024-01-10T00:00:00Z", "end": "2024-01-20T00:00:00Z"},
        {"symbols": ["ETHUSDT", "BTCUSDT"]},
        {"symbols": ["BTCUSDT"], "end": "2024-01-05T00:00:00Z"},
    ],
)
def test_a_cut_from_an_entry_equals_the_cut_read_from_the_file(
    settings: Settings, cut: dict[str, Any]
) -> None:
    def read() -> tuple[Any, ...]:
        panel = data_service.load_panel(settings, "main", **cut)
        times = _core._datetime_ns(panel)
        return panel.interval, panel.symbols, times, panel["close"].to_list()

    data_settings.save({"cache_budget_mb": 0}, settings.data_dir)
    direct = read()
    data_settings.save({"cache_budget_mb": 500}, settings.data_dir)
    assert read() == direct  # the load that fills the entry
    data_service.load_panel(settings, "main")  # the whole file, which covers every cut
    misses = _counts()["misses"]
    assert read() == direct
    assert _counts()["misses"] == misses


def _csv(path: Path, close: str) -> None:
    rows = "".join(
        f"2024-01-01T0{hour}:00:00Z,AAA,1.0,3.0,0.5,{close},10\n" for hour in range(1, 6)
    )
    path.write_text("datetime,symbol,open,high,low,close,volume\n" + rows)


def test_a_file_rewritten_in_place_with_its_size_and_time_restored_is_read_again(
    settings: Settings,
) -> None:
    path = settings.data_dir / "raw.csv"
    _csv(path, "2.0")
    assert data_service.load_panel(settings, "raw")["close"].to_list() == [2.0] * 5
    before = path.stat()

    _csv(path, "2.5")  # not through a writer of this process
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = path.stat()
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
    assert data_service.load_panel(settings, "raw")["close"].to_list() == [2.5] * 5
    assert _counts()["misses"] == 2


def test_the_same_bytes_written_again_keep_the_entry(settings: Settings) -> None:
    path = settings.data_dir / "main.parquet"
    data_service.load_panel(settings, "main")
    path.write_bytes(path.read_bytes())
    data_service.load_panel(settings, "main")
    assert (_counts()["misses"], _counts()["hits"]) == (1, 1)


def test_new_bars_between_two_runs_are_read_and_the_run_records_the_new_fingerprint(
    settings: Settings, store: Store
) -> None:
    path = settings.data_dir / "main.parquet"
    first = _run(settings, store)
    frame = pl.read_parquet(path)
    held = frame["datetime"].max()
    # another process's write: no writer of this one forgets the entry
    frame.filter(pl.col("datetime") < held).write_parquet(path)
    second = _run(settings, store)
    assert len(second["equity"]["datetime"]) == len(first["equity"]["datetime"]) - 1
    assert _counts()["entries"][0]["fingerprint"] == data_service.fingerprint_file(path)
    assert data_service.dataset_info(settings, "main")["fingerprint"] == (
        data_service.fingerprint_file(path)
    )


def test_a_writer_of_this_process_drops_only_the_dataset_it_writes(settings: Settings) -> None:
    data_service.generate_sample(settings, "other", symbols=2, bars_per_symbol=100)
    data_service.load_panel(settings, "main")
    data_service.load_panel(settings, "other")
    data_service.generate_sample(settings, "other", symbols=2, bars_per_symbol=200)
    assert data_cache.holds("main") and not data_cache.holds("other")
    data_service.delete_dataset(settings, "main")
    assert not data_cache.holds("main")


def test_threads_that_miss_one_dataset_read_it_once(settings: Settings) -> None:
    gate = threading.Barrier(8, timeout=30)
    sizes: list[int] = []

    def load() -> None:
        gate.wait()
        sizes.append(len(data_service.load_panel(settings, "main")))

    threads = [threading.Thread(target=load) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sizes == [4800] * 8
    assert (_counts()["misses"], _counts()["hits"]) == (1, 7)


def test_an_optimization_of_twenty_trials_loads_its_dataset_once(
    settings: Settings, store: Store
) -> None:
    request = {"alpha": "cache_probe", "dataset": "main", "grid": {"window": list(range(5, 25))}}
    out = optimize_service.run_optimization(settings, store, request, jobs=4)
    assert len(store.get_series(out["run_id"], "steps")) == 20
    assert _counts()["misses"] == 1


# -- the budget ----------------------------------------------------------------------------------


def test_a_budget_of_zero_empties_the_cache_and_keeps_nothing(settings: Settings) -> None:
    data_service.load_panel(settings, "main")
    assert data_cache.holds("main")
    written = _data(settings, "data", "cache", "set", "--budget-mb", "0")
    assert written["schema"] == "vt.data.settings.v1" and written["cache_budget_mb"] == 0
    assert data_cache.files() == []
    assert len(data_service.load_panel(settings, "main")) == 4800
    assert data_cache.files() == []
    assert not (settings.data_dir / ".cache" / f"{os.getpid()}.json").exists()


def test_a_dataset_larger_than_the_budget_is_used_not_kept_and_named(settings: Settings) -> None:
    data_service.generate_sample(settings, "big", symbols=5, bars_per_symbol=3000)
    data_service.generate_sample(settings, "small", symbols=2, bars_per_symbol=100)
    data_settings.save({"cache_budget_mb": 1}, settings.data_dir)
    data_service.load_panel(settings, "small")
    result = _vth(settings, "backtest", "-a", "cache_probe", "-d", "big")
    assert result.exit_code == 0, result.stderr
    assert "big needs about 2 MB; the data cache holds 1 MB. Raise the budget" in result.stderr
    status = _counts()
    assert status["too_large"] >= 1 and status["evictions"] == 0
    assert data_cache.holds("small") and not data_cache.holds("big")


def test_the_notice_is_an_event_of_a_command_the_server_runs(settings: Settings) -> None:
    data_service.generate_sample(settings, "big", symbols=5, bars_per_symbol=3000)
    data_settings.save({"cache_budget_mb": 1}, settings.data_dir)
    events: list[dict[str, Any]] = []
    argv = ["backtest", "-a", "cache_probe", "-d", "big", "--home", str(settings.home)]
    shared = runner.Shared(settings=settings)
    envelope = runner.run_in_process(root_command(), argv, shared=shared, emit=events.append)
    assert envelope["ok"], envelope
    assert any(
        e["event"] == "notice" and e["message"].startswith("big needs about 2 MB") for e in events
    )


@pytest.mark.parametrize(
    ("dataset", "symbols", "bars", "interval"),
    [("sample_panel", 5, 1500, "60m"), ("minutes", 8, 6250, "1m")],
)
def test_the_estimate_before_a_load_is_close_to_the_size_of_the_entry(
    settings: Settings, dataset: str, symbols: int, bars: int, interval: str
) -> None:
    data_service.generate_sample(settings, dataset, symbols, bars, interval)
    data_service.load_panel(settings, dataset)
    held = _counts()["entries"][0]["bytes"]
    assert abs(data_cache.estimate_bytes(symbols * bars, 5) - held) <= 0.15 * held
    assert data_cache.estimate_bytes(2_160_000, 5) == 241_920_000


# -- settings ------------------------------------------------------------------------------------


def test_the_environment_wins_over_the_file_and_the_file_over_the_default(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = settings.data_dir
    first = data_settings.load(folder)
    assert (first.cache_budget_mb, first.sql_memory_mb, first.sql_timeout_s) == (500, 256, 10)
    assert set(first.sources.values()) == {"default"}

    data_settings.save({"cache_budget_mb": 2000, "sql_timeout_s": 30}, folder)
    monkeypatch.setenv("VT_SQL_TIMEOUT_S", "5")
    shown = _data(settings, "config", "show")
    assert (shown["cache_budget_mb"], shown["sql_memory_mb"], shown["sql_timeout_s"]) == (
        2000,
        256,
        5,
    )
    assert shown["from"] == {
        "cache_budget_mb": "file",
        "sql_memory_mb": "file",
        "sql_timeout_s": "env",
    }
    assert "2000 (file)" in _vth(settings, "config", "show").stdout


def test_a_changed_file_is_read_again(settings: Settings) -> None:
    path = settings.data_dir / "settings.json"
    data_settings.save({"cache_budget_mb": 7}, settings.data_dir)
    assert data_settings.load(settings.data_dir).cache_budget_mb == 7
    path.write_text(path.read_text().replace('"cache_budget_mb": 7', '"cache_budget_mb": 9'))
    assert data_settings.load(settings.data_dir).cache_budget_mb == 9


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        "[1, 2]",
        '{"schema": "other", "cache_budget_mb": 1}',
        '{"schema": "vt.data.settings.v1", "cache_budget_mb": 70000}',
        '{"schema": "vt.data.settings.v1", "cache_budget_mb": true}',
        "[" * 100_000,
    ],
)
def test_a_damaged_settings_file_is_ignored_with_a_notice(settings: Settings, text: str) -> None:
    (settings.data_dir / "settings.json").write_text(text)
    result = _vth(settings, "data", "cache", "status", "--json")
    assert result.exit_code == 0, result.stderr
    envelope = json.loads(result.stdout)
    assert envelope["data"]["budget_bytes"] == 500_000_000
    assert envelope["data"]["budget_from"] == "default"
    assert any("settings.json is ignored" in w for w in envelope["warnings"])
    assert len(data_service.load_panel(settings, "main")) == 4800


@pytest.mark.parametrize(
    ("option", "value", "low", "high"),
    [
        ("--budget-mb", "100000", 0, 65536),
        ("--budget-mb", "-1", 0, 65536),
        ("--sql-memory-mb", "63", 64, 4096),
        ("--sql-timeout-s", "301", 1, 300),
    ],
)
def test_a_value_out_of_range_is_refused_and_writes_nothing(
    settings: Settings, option: str, value: str, low: int, high: int
) -> None:
    result = _vth(settings, "data", "cache", "set", option, value, "--json")
    assert result.exit_code == 1
    error = json.loads(result.stdout)["error"]
    assert error["code"] == "CONFIG_ERROR"
    assert error["message"] == f"{option} must be from {low} to {high}, got {value}."
    assert error["details"] == {"option": option, "min": low, "max": high}
    assert not (settings.data_dir / "settings.json").exists()


def test_a_bad_variable_is_named(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VT_DATA_CACHE_MB", "much")
    with pytest.raises(ConfigError, match="VT_DATA_CACHE_MB must be a whole number"):
        data_settings.load(settings.data_dir)


def test_set_needs_a_value_and_warns_about_more_than_half_the_memory(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _vth(settings, "data", "cache", "set", "--json").exit_code == 1
    monkeypatch.setattr(data_cache, "machine_bytes", lambda: 1_000_000_000)
    result = _vth(settings, "data", "cache", "set", "--budget-mb", "600", "--json")
    envelope = json.loads(result.stdout)
    assert envelope["data"]["cache_budget_mb"] == 600
    assert any("more than half" in w for w in envelope["warnings"])


# -- status and clear ----------------------------------------------------------------------------


def test_status_and_clear_in_the_process_that_answers(settings: Settings) -> None:
    empty = _data(settings, "data", "cache", "status")
    assert empty["total_bytes"] == 0 and empty["budget_from"] == "default"
    assert [(p["pid"], p["answering"], p["entries"]) for p in empty["processes"]] == [
        (os.getpid(), True, [])
    ]
    data_service.load_panel(settings, "main")
    full = _data(settings, "data", "cache", "status")
    (entry,) = full["processes"][0]["entries"]
    assert (entry["dataset"], entry["symbols"], entry["rows"]) == ("main", 4, 4800)
    assert entry["first"] == "2024-01-01T01:00:00Z" and entry["fingerprint"].startswith("vt1:")
    assert full["total_bytes"] == entry["bytes"] == full["processes"][0]["used_bytes"]
    assert "main" in _vth(settings, "data", "cache", "status").stdout
    cleared = _data(settings, "data", "cache", "clear")
    assert cleared["total_bytes"] == 0 and data_cache.files() == []


_HOLDER = """
import sys
from vector_trading.services import data, data_cache
from vector_trading.services.settings import load_settings

data.load_panel(load_settings({"VT_HOME": sys.argv[1]}), "main")
data_cache.flush()
print("held", flush=True)
sys.stdin.readline()
"""


def test_another_live_process_is_listed_and_a_dead_ones_file_removed(settings: Settings) -> None:
    other = subprocess.Popen(
        [sys.executable, "-c", _HOLDER, str(settings.home)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert other.stdout is not None and other.stdout.readline() == "held\n"
        path = settings.data_dir / ".cache" / f"{other.pid}.json"
        status = _data(settings, "data", "cache", "status")
        mine, theirs = status["processes"]
        assert mine["pid"] == os.getpid() and mine["answering"]
        assert (theirs["pid"], theirs["answering"], theirs["kind"]) == (other.pid, False, "cli")
        assert [e["dataset"] for e in theirs["entries"]] == ["main"]
        assert status["total_bytes"] == theirs["used_bytes"] > 0
        assert "start" not in theirs
    finally:
        other.kill()  # no chance to remove its file
        other.wait(30)
    assert path.exists()
    assert len(_data(settings, "data", "cache", "status")["processes"]) == 1
    assert not path.exists()


def test_a_process_removes_its_status_file_when_it_ends(settings: Settings) -> None:
    done = subprocess.run(
        [sys.executable, "-c", _HOLDER, str(settings.home)],
        input="\n",
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert list((settings.data_dir / ".cache").iterdir()) == []


def test_the_first_load_of_a_home_writes_its_status_file_at_once(
    settings: Settings, tmp_path: Path
) -> None:
    second = load_settings({"VT_HOME": str(tmp_path / "second")}).ensure()
    for home in (settings, second):  # the second load follows within the same second
        data_service.generate_sample(home, "main", 2, 100, "60m")
        data_service.load_panel(home, "main")
        assert (home.data_dir / ".cache" / f"{os.getpid()}.json").exists()


def _fake(pid: int, **changes: Any) -> dict[str, Any]:
    status = {**data_cache.own_process(500), "pid": pid, "answering": False}
    status["start"] = data_cache.process_start(pid)
    return {**status, **changes}


def test_a_reused_pid_and_damaged_files_are_not_listed(settings: Settings) -> None:
    folder = settings.data_dir / ".cache"
    folder.mkdir()
    live = os.getppid()
    path = folder / f"{live}.json"
    others = [folder / "notes.json", folder / "99999999999999.json"]
    for stray in others:
        stray.write_text("{}")

    path.write_text(json.dumps(_fake(live)))
    assert [p["pid"] for p in data_cache.other_processes(settings.data_dir)] == [live]
    # the pid runs, but is not the process that wrote the file
    path.write_text(json.dumps(_fake(live, start="1")))
    assert data_cache.other_processes(settings.data_dir) == []
    assert not path.exists()

    for damaged in ("{", "[1]", json.dumps(_fake(live, kind="x")), json.dumps(_fake(1))):
        path.write_text(damaged)
        assert data_cache.other_processes(settings.data_dir) == []
    path.write_text(json.dumps(_fake(live, entries=[{"dataset": 1}])))
    assert data_cache.other_processes(settings.data_dir) == []
    assert all(stray.exists() for stray in others)


@pytest.mark.parametrize(
    ("argv", "kind"),
    [
        (["serve", "--port", "1"], "server"),
        (["ui"], "server"),
        (["worker", "--stdio"], "worker"),
        (["paper", "start", "--alpha", "a"], "paper"),
        (["backtest", "-a", "a"], "cli"),
    ],
)
def test_the_kind_of_a_process(monkeypatch: pytest.MonkeyPatch, argv: list[str], kind: str) -> None:
    monkeypatch.setattr(sys, "argv", ["vth", *argv])
    monkeypatch.delitem(sys.modules, "vector_trading.server.app", raising=False)
    assert data_cache.own_process(0)["kind"] == kind
