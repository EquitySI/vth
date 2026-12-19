"""The performance budgets of the specs, as tests marked ``perf`` (Spec 20 section 10).

Each budget runs its operation three times and compares the best time with the budget times
the machine factor ``VT_PERF_FACTOR`` (default 1.0), so a slower machine is calibrated once.
The budgets and where they are written:

| Test | Budget | Spec |
|---|---|---|
| ``vth version`` | 0.2 s | ``specs/25_RUST_CORE_AND_PYTHON_BINDING.md:362``, ``specs/02_ARCHITECTURE.md:249`` |
| one ``vth backtest`` end to end, the sample | 1.0 s | Spec 25 ``:360``, Spec 02 ``:250`` |
| ledger only, 8 x 4,320 | 50 ms | Spec 25 ``:356``, Spec 02 ``:251`` |
| ledger only, 100 x 10,000 | 5 s | Spec 25 ``:357`` |
| one ``Series`` method call from Python | 20 us | Spec 25 ``:358`` |
| a typical alpha (30 operations), the sample | 100 ms | Spec 25 ``:359``, Spec 02 ``:252`` |
| a 50-combination sweep, ``--jobs 4`` | 10 s | Spec 25 ``:361``, Spec 02 ``:253`` |
| a paper step without the alpha, 8 symbols | 5 ms | Spec 25 ``:363`` |
| a paper step with the alpha, 8 symbols x lookback 500 | 50 ms | Spec 02 ``:254``, Spec 15 ``:291`` |
| ``vth runs list --json`` with 1,000 stored runs | 0.5 s | Spec 02 ``:255`` |
| ``vth data inspect`` of a 1 GB file | 2 s | ``specs/14_DATA_LOADING_AND_INGESTION.md:275`` |
| route overhead, ``GET /alphas`` | 5 ms | ``specs/26_PYTHON_API_AND_VITE_UI.md:768`` |
| alpha evaluation, 500 x 1,000, 20 operations | 1 s | Spec 26 ``:769`` |
| the ledger, 500 x 1,000 | 0.5 s | Spec 26 ``:769`` |
| completion p95 | 100 ms | Spec 26 ``:770`` |
| equity endpoint, 1,000,000 bars, ``max_points=2000`` | 200 ms | Spec 26 ``:771`` |

The ``perf`` tests are also marked ``slow``, so the default run and ``make check`` (``-m "not
slow"``) leave them out; ``make perf`` and ``pytest -m perf tests/python/test_perf.py`` run them.
Every test works in a temporary ``HOME`` and ``VT_HOME`` with local synthetic data: no network,
no venue. Each measured time is printed (``-s`` shows it) and named in a failure.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from vector_trading import _core
from vector_trading.host import evaluate, registry, resolve_params
from vector_trading.server.app import create_app
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data, paper
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

REPO = Path(__file__).resolve().parents[2]
ALPHAS = REPO / "alphas"
VTH = Path(sys.executable).parent / "vth"
FACTOR_VAR = "VT_PERF_FACTOR"
RUNS = 3
HOUR_NS = 3_600 * 1_000_000_000
FIRST_BAR_END_NS = 1_704_070_800 * 1_000_000_000  # 2024-01-01T01:00:00Z
GB = 1_000_000_000

# About 30 operations of the DataFrame and ta API (Spec 25 section 14, "a typical alpha").
ALPHA_30 = """
from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="perf_thirty", description="30 operations, for the perf budget")
def perf_thirty(df: DataFrame) -> Series:
    close = df["close"]
    volume = df["volume"]
    ret = close.pct_change(1)                          # 1
    mom = close.pct_change(20)                         # 2
    fast = ta.ts_ema(close, span=12)                   # 3
    slow = ta.ts_ema(close, span=48)                   # 4
    trend = (fast - slow) / slow                       # 5, 6
    rsi = ta.ts_rsi(close, period=14)                  # 7
    vol = ret.rolling(24).std()                        # 8, 9
    vol_mean = vol.rolling(96).mean()                  # 10, 11
    calm = vol < vol_mean                              # 12
    flow = (volume * ret).rolling(24).sum()            # 13, 14, 15
    hl = (df["high"] - df["low"]) / close              # 16, 17
    hl_z = hl.rolling(48).zscore()                     # 18, 19
    score = ta.cs_rank(mom) + ta.cs_rank(trend)        # 20, 21, 22
    score = score + ta.cs_rank(flow) - hl_z.abs()      # 23, 24, 25, 26
    ok = calm & (rsi < 70.0)                           # 27, 28
    raw = score.where(ok, 0.0)                         # 29
    return raw.clip(0.0, 3.0) / 3.0                    # 30, 31
"""

# About 20 operations, for the Spec 26 backtest of 500 symbols x 1,000 bars.
ALPHA_20 = """
from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(name="perf_twenty", description="20 operations, for the perf budget")
def perf_twenty(df: DataFrame) -> Series:
    close = df["close"]
    ret = close.pct_change(1)                          # 1
    mom = close.pct_change(20)                         # 2
    fast = ta.ts_ema(close, span=12)                   # 3
    slow = ta.ts_ema(close, span=48)                   # 4
    trend = (fast - slow) / slow                       # 5, 6
    vol = ret.rolling(24).std()                        # 7, 8
    calm = vol < vol.rolling(96).mean()                # 9, 10, 11
    score = ta.cs_rank(mom) + ta.cs_rank(trend)        # 12, 13, 14
    rsi = ta.ts_rsi(close, period=14)                  # 15
    ok = calm & (rsi < 70.0)                           # 16, 17
    return score.where(ok, 0.0).clip(0.0, 2.0) / 2.0   # 18, 19, 20
"""


# -- the machine factor and the budget check ---------------------------------------------------


def machine_factor(environ: dict[str, str] | os._Environ[str] = os.environ) -> float:
    """``VT_PERF_FACTOR``: unset means 1.0; empty, zero, negative or not a number is an error."""
    raw = environ.get(FACTOR_VAR)
    if raw is None:
        return 1.0
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value <= 0:
        raise ValueError(
            f"{FACTOR_VAR}={raw!r} is not a usable machine factor. Set a positive number "
            f"such as 1.0 (this machine) or 1.5 (a machine 1.5 times slower), or unset it."
        )
    return value


def best_of(run: Callable[[], float | None], runs: int = RUNS) -> float:
    """The best of ``runs`` timings. ``run`` returns its own measured seconds, or ``None`` to be
    timed whole."""
    times = []
    for _ in range(runs):
        started = time.perf_counter()
        measured = run()
        times.append(measured if measured is not None else time.perf_counter() - started)
    return min(times)


def load_note() -> str:
    one, five, _ = os.getloadavg()
    return f"load average {one:.2f} (1 min) {five:.2f} (5 min) on {os.cpu_count()} CPUs"


def check_budget(name: str, seconds: float, budget: float, spec: str, factor: float) -> None:
    """Fail when the best time is over ``budget`` times ``factor``; print the numbers either way."""
    limit = budget * factor
    line = (
        f"PERF {name}: best of {RUNS} {seconds * 1000:.3f} ms, budget {budget * 1000:.3f} ms "
        f"x factor {factor:g} = {limit * 1000:.3f} ms ({spec}); {load_note()}"
    )
    print(line)
    assert seconds <= limit, f"over budget: {line}"


# -- set-up: a temporary home with the sample and local panels ----------------------------------


@dataclass
class Home:
    path: Path
    settings: Settings
    env: dict[str, str]


def clean_env(home: Path) -> dict[str, str]:
    """This process's environment with ``HOME`` and ``VT_HOME`` set to ``home`` and no other
    ``VT_`` setting (the factor aside), for child processes."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_") or k == FACTOR_VAR}
    env["HOME"] = str(home)
    env["VT_HOME"] = str(home)
    return env


def write_panel(settings: Settings, dataset_id: str, symbols: int, bars: int) -> Path:
    """A deterministic hourly panel of ``symbols`` x ``bars`` (sine-wave closes), sorted by
    symbol and time, written as the dataset ``dataset_id``."""
    rows = symbols * bars
    frame = (
        pl.DataFrame({"i": pl.int_range(0, rows, eager=True, dtype=pl.Int64)})
        .with_columns(s=pl.col("i") // bars, b=pl.col("i") % bars)
        .with_columns(
            datetime=(pl.col("b") * HOUR_NS + FIRST_BAR_END_NS)
            .cast(pl.Datetime("ns"))
            .dt.replace_time_zone("UTC"),
            symbol=pl.format("S{}USDT", pl.col("s").cast(pl.String).str.zfill(4)),
            close=100.0
            + 10.0 * (pl.col("s").cast(pl.Float64) + pl.col("b") / 50.0).sin()
            + 0.5 * (pl.col("b") / 3.0).cos(),
        )
        .with_columns(open=pl.col("close").shift(1).over("s").fill_null(pl.col("close")))
        .with_columns(
            high=pl.max_horizontal("open", "close") * 1.001,
            low=pl.min_horizontal("open", "close") * 0.999,
            volume=pl.lit(1.0e6),
        )
        .select(data.REQUIRED)
    )
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    target = settings.data_dir / f"{dataset_id}.parquet"
    data.write_parquet_atomic(frame, target)
    return target


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Home]:
    """A temporary home: the sample (8 x 4,320 hourly bars), sample_momentum and the two
    perf alphas. ``HOME`` and ``VT_HOME`` point at it for the module."""
    path = tmp_path_factory.mktemp("perf_home")
    (path / "alphas").mkdir()
    shutil.copy(ALPHAS / "sample_momentum.py", path / "alphas" / "sample_momentum.py")
    (path / "alphas" / "perf_thirty.py").write_text(ALPHA_30)
    (path / "alphas" / "perf_twenty.py").write_text(ALPHA_20)
    with pytest.MonkeyPatch.context() as mp:
        for name in list(os.environ):
            if name.startswith("VT_") and name != FACTOR_VAR:
                mp.delenv(name)
        mp.setenv("HOME", str(path))
        mp.setenv("VT_HOME", str(path))
        settings = load_settings({"VT_HOME": str(path)}).ensure()
        data.generate_sample(settings, "sample_panel", 8, 4_320, "60m", 7)
        registry.clear()
        yield Home(path, settings, clean_env(path))
        registry.clear()


@pytest.fixture(scope="module")
def factor() -> float:
    try:
        return machine_factor()
    except ValueError as err:
        pytest.fail(str(err))


def vth(home: Home, *args: str) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(
        [str(VTH), *args],
        env=home.env,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=600,
        check=False,
    )
    assert done.returncode == 0, f"vth {' '.join(args)} failed: {done.stderr}{done.stdout}"
    return done


def timed_vth(home: Home, *args: str) -> Callable[[], float]:
    """Times one ``vth`` call. A ``--json`` call must not report a reused stored run: that would
    time a lookup, not the work."""

    def run() -> float:
        started = time.perf_counter()
        done = vth(home, *args)
        seconds = time.perf_counter() - started
        if "--json" in args:
            result = json.loads(done.stdout)["data"]
            assert not (isinstance(result, dict) and result.get("reused")), done.stdout[:300]
        return seconds

    return run


def ledger_seconds(df: Any, weight: float) -> Callable[[], float]:
    """Times ``_core.simulate`` alone on ``df`` with one fixed weight per row (no alpha)."""
    weights = df["close"] * 0.0 + weight
    profile = _core.MarketProfile.from_dict(
        {
            "market_id": "perf",
            "currency": "USDT",
            "timezone": "UTC",
            "trading_sessions": ["00:00-24:00"],
            "trading_days_per_year": 365,
            "allow_short": False,
            "max_leverage": 1.0,
            "lot_size": 0.0001,
            "min_notional": 5.0,
            "taker_fee_bps": 10.0,
        }
    )
    config = _core.BacktestConfig.from_dict({"check": False})

    def run() -> float:
        started = time.perf_counter()
        _core.simulate(df, weights, profile, config=config)
        return time.perf_counter() - started

    return run


# -- the factor itself (default run, no budget) ------------------------------------------------


def test_the_factor_defaults_to_one() -> None:
    assert machine_factor({}) == 1.0
    assert machine_factor({FACTOR_VAR: "1.5"}) == 1.5


@pytest.mark.parametrize("raw", ["", "0", "-1", "abc", "nan", "inf"])
def test_an_unusable_factor_is_refused_with_its_value(raw: str) -> None:
    with pytest.raises(ValueError, match=f"{FACTOR_VAR}={raw!r} is not a usable machine factor"):
        machine_factor({FACTOR_VAR: raw})


def test_a_time_over_budget_times_factor_fails_and_names_the_numbers() -> None:
    check_budget("inside", 0.004, 0.005, "test", 1.0)
    with pytest.raises(AssertionError, match=r"over budget: PERF slow: best of 3 6\.000 ms"):
        check_budget("slow", 0.006, 0.005, "test", 1.0)
    check_budget("calibrated", 0.006, 0.005, "test", 1.5)


def test_best_of_takes_the_fastest_run() -> None:
    times = iter([0.3, 0.1, 0.2])
    assert best_of(lambda: next(times)) == 0.1


# -- Spec 25 section 14 and Spec 02 section 7 --------------------------------------------------


@pytest.mark.perf
@pytest.mark.slow
def test_vth_version_under_0_2_s(home: Home, factor: float) -> None:
    seconds = best_of(timed_vth(home, "version"))
    check_budget("vth version", seconds, 0.2, "Spec 25:362, Spec 02:249", factor)


# -- CLI start-up (BACK-01, BACK-02): best of 3 of the installed script --------------------------


@pytest.mark.perf
@pytest.mark.slow
def test_startup_version_under_85_ms(home: Home, factor: float) -> None:
    seconds = best_of(timed_vth(home, "version"))
    check_budget("vth version start-up", seconds, 0.085, "BACK-01", factor)


#: Command -> its start-up budget in seconds (BACK-02).
STARTUP_BUDGETS = {
    "runs list": 0.130,
    "jobs list": 0.100,
    "alerts list": 0.100,
    "alphas list": 0.160,
    "profiles list": 0.200,
    "data list": 0.300,
    "connectors list": 0.320,
}


@pytest.mark.perf
@pytest.mark.slow
@pytest.mark.parametrize("command", list(STARTUP_BUDGETS), ids=lambda c: c.replace(" ", "_"))
def test_startup_of_a_cheap_command_within_its_budget(
    command: str, home: Home, factor: float
) -> None:
    seconds = best_of(timed_vth(home, *command.split()))
    check_budget(f"vth {command} start-up", seconds, STARTUP_BUDGETS[command], "BACK-02", factor)


@pytest.mark.perf
@pytest.mark.slow
def test_vth_backtest_of_the_sample_end_to_end_under_1_s(home: Home, factor: float) -> None:
    run = timed_vth(
        home, "backtest", "-a", "sample_momentum", "-d", "sample_panel", "--rerun", "--json"
    )
    seconds = best_of(run)
    check_budget("vth backtest, sample 8 x 4,320, end to end", seconds, 1.0, "Spec 25:360", factor)


@pytest.mark.perf
@pytest.mark.slow
def test_ledger_only_8_symbols_x_4320_bars_under_50_ms(home: Home, factor: float) -> None:
    df = data.load_panel(home.settings, "sample_panel")
    assert df.shape[0] == 8 * 4_320
    seconds = best_of(ledger_seconds(df, 1.0 / 8))
    check_budget("ledger only, 8 x 4,320", seconds, 0.050, "Spec 25:356, Spec 02:251", factor)


@pytest.mark.perf
@pytest.mark.slow
def test_ledger_only_100_symbols_x_10000_bars_under_5_s(home: Home, factor: float) -> None:
    write_panel(home.settings, "perf_100x10000", 100, 10_000)
    df = data.load_panel(home.settings, "perf_100x10000")
    assert df.shape[0] == 100 * 10_000
    seconds = best_of(ledger_seconds(df, 1.0 / 100))
    check_budget("ledger only, 100 x 10,000", seconds, 5.0, "Spec 25:357", factor)


@pytest.mark.perf
@pytest.mark.slow
def test_one_series_method_call_from_python_under_20_us(home: Home, factor: float) -> None:
    write_panel(home.settings, "perf_tiny", 1, 20)
    close = data.load_panel(home.settings, "perf_tiny")["close"]
    calls = 5_000

    def run() -> float:
        started = time.perf_counter()
        for _ in range(calls):
            close.abs()
        return (time.perf_counter() - started) / calls

    seconds = best_of(run)
    check_budget("one Series method call (abs, 20 rows)", seconds, 20e-6, "Spec 25:358", factor)


@pytest.mark.perf
@pytest.mark.slow
def test_typical_alpha_of_30_operations_on_the_sample_under_100_ms(
    home: Home, factor: float
) -> None:
    spec = backtest_service.resolve_alpha(home.settings, {"alpha": "perf_thirty"})
    df = data.load_panel(home.settings, "sample_panel")
    params = resolve_params(spec, None)

    def run() -> float:
        started = time.perf_counter()
        weights = evaluate(spec, df, params)
        seconds = time.perf_counter() - started
        assert len(weights) == df.shape[0]
        return seconds

    seconds = best_of(run)
    check_budget(
        "alpha evaluation, 30 operations, sample 8 x 4,320",
        seconds,
        0.100,
        "Spec 25:359, Spec 02:252",
        factor,
    )


@pytest.mark.perf
@pytest.mark.slow
def test_sweep_of_50_combinations_with_4_jobs_under_10_s(home: Home, factor: float) -> None:
    preview = vth(
        home, "optimize", "-a", "sample_momentum", "-d", "sample_panel",
        "-g", "lookback=5..54:1", "--preview", "--json",
    )  # fmt: skip
    assert json.loads(preview.stdout)["data"]["combinations"] == 50, preview.stdout
    run = timed_vth(
        home, "optimize", "-a", "sample_momentum", "-d", "sample_panel",
        "-g", "lookback=5..54:1", "--jobs", "4", "--rerun", "--json",
    )  # fmt: skip
    seconds = best_of(run)
    check_budget(
        "vth optimize, 50 combinations, --jobs 4, sample",
        seconds,
        10.0,
        "Spec 25:361, Spec 02:253",
        factor,
    )


def paper_step_seconds(
    home: Home, dataset_id: str, alpha: str, run_index: list[int]
) -> Callable[[], float]:
    """Times the loop of ``run_paper`` on a replay of ``dataset_id``: the mean time from one
    traded bar to the next (steps 1 to 9 of Spec 15 section 6), in a new state file each run."""

    def run() -> float:
        run_index[0] += 1
        stamps: list[float] = []
        opts = paper.PaperOptions(
            alpha=alpha,
            dataset=dataset_id,
            max_order_value=1e9,
            buffer_bars=500,
            min_bars=500,
            db=home.path / f"paper_{alpha}_{run_index[0]}.sqlite3",
        )
        summary = paper.run_paper(
            home.settings,
            opts,
            paper.DatasetFeed(home.settings, dataset_id),
            _core.CancelToken(),
            lambda kind, payload: stamps.append(time.perf_counter()) if kind == "bar" else None,
        )
        assert summary["bars_processed"] == len(stamps) > 50
        return (stamps[-1] - stamps[0]) / (len(stamps) - 1)

    return run


@pytest.mark.perf
@pytest.mark.slow
def test_paper_step_without_the_alpha_8_symbols_under_5_ms(
    home: Home, factor: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    data.generate_sample(home.settings, "perf_paper", 8, 700, "60m", 7)
    symbols = data.dataset_info(home.settings, "perf_paper")["symbols"]
    fixed = {s: 1.0 / len(symbols) for s in symbols}
    # The alpha is replaced by fixed weights: what is left is the paper loop around it.
    monkeypatch.setattr(paper, "_alpha_weights", lambda *args, **kwargs: dict(fixed))
    seconds = best_of(paper_step_seconds(home, "perf_paper", "sample_momentum", [0]))
    check_budget("paper step without the alpha, 8 symbols", seconds, 0.005, "Spec 25:363", factor)


@pytest.mark.perf
@pytest.mark.slow
def test_paper_step_with_the_alpha_8_symbols_lookback_500_under_50_ms(
    home: Home, factor: float
) -> None:
    data.generate_sample(home.settings, "perf_paper", 8, 700, "60m", 7)
    seconds = best_of(paper_step_seconds(home, "perf_paper", "sample_momentum", [10]))
    check_budget(
        "paper step with sample_momentum, 8 symbols x lookback 500",
        seconds,
        0.050,
        "Spec 02:254, Spec 15:291",
        factor,
    )


@pytest.mark.perf
@pytest.mark.slow
def test_vth_runs_list_json_with_1000_stored_runs_under_0_5_s(
    tmp_path: Path, factor: float
) -> None:
    runs_home = Home(tmp_path, load_settings({"VT_HOME": str(tmp_path)}).ensure(), {})
    runs_home.env = clean_env(tmp_path)
    store = Store(runs_home.settings.db_path)
    try:
        for i in range(1_000):
            run_id = f"{i:016x}"
            store.create_run(
                run_id, "backtest", {"alpha": "sample_momentum"}, alpha="sample_momentum",
                dataset="sample_panel", profile="binance_spot",
            )  # fmt: skip
            store.finish_run(run_id, "succeeded", 100, metrics={"total_return": i / 1000})
    finally:
        store.close()
    seconds = best_of(timed_vth(runs_home, "runs", "list", "--json"))
    check_budget("vth runs list --json, 1,000 runs", seconds, 0.5, "Spec 02:255", factor)


@pytest.fixture
def one_gb_file(tmp_path: Path) -> Iterator[Path]:
    """A panel file of at least 1 GB (10^9 bytes), written here and deleted after the test. It
    is streamed to the file, so the test runs within 2 GB of memory."""
    target = tmp_path / "one_gb.parquet"
    rows = 27_000_000
    (
        pl.LazyFrame({"i": pl.int_range(0, rows, eager=True, dtype=pl.Int64)})
        .with_columns(
            datetime=(pl.col("i") // 200 * HOUR_NS + FIRST_BAR_END_NS)
            .cast(pl.Datetime("ns"))
            .dt.replace_time_zone("UTC"),
            symbol=pl.format("S{}USDT", (pl.col("i") % 200).cast(pl.String)),
            # Hashes are not compressible, so the file reaches its size on disk.
            open=pl.col("i").hash(1).cast(pl.Float64),
            high=pl.col("i").hash(2).cast(pl.Float64),
            low=pl.col("i").hash(3).cast(pl.Float64),
            close=pl.col("i").hash(4).cast(pl.Float64),
            volume=pl.col("i").hash(5).cast(pl.Float64),
        )
        .drop("i")
        .sink_parquet(target)
    )
    try:
        assert target.stat().st_size >= GB, f"only {target.stat().st_size} bytes"
        yield target
    finally:
        target.unlink(missing_ok=True)


# Runs argv[2:] as the command line of a new terminal, as a shell with job control starts it:
# the child leads its session and the foreground process group of a new pseudo-terminal, so
# ``data inspect`` may read the file it names (the caller rule, ``runner._typed_local``). Its
# standard output and error stay this process's pipes. The seconds from the fork to the child's
# exit go to the file argv[1], so the start-up of this wrapper is not timed.
TERMINAL = """\
import os, pty, sys, time
out, err = os.dup(1), os.dup(2)
started = time.perf_counter()
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[2], sys.argv[2:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
status = os.waitpid(pid, 0)[1]
with open(sys.argv[1], "w") as timing:
    timing.write(repr(time.perf_counter() - started))
sys.exit(os.waitstatus_to_exitcode(status))
"""


def timed_terminal_vth(home: Home, *args: str) -> Callable[[], float]:
    """Times one ``vth --json`` call typed by a person on their own terminal."""
    timing = home.path / "terminal_seconds.txt"

    def run() -> float:
        timing.unlink(missing_ok=True)
        done = subprocess.run(
            [sys.executable, "-c", TERMINAL, str(timing), str(VTH), *args],
            env=home.env,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=600,
            check=False,
        )
        assert done.returncode == 0, f"vth {' '.join(args)} failed: {done.stderr}{done.stdout}"
        assert json.loads(done.stdout)["ok"] is True, done.stdout[:300]
        return float(timing.read_text())

    return run


@pytest.mark.perf
@pytest.mark.slow
def test_vth_data_inspect_of_a_1_gb_file_under_2_s(
    home: Home, factor: float, one_gb_file: Path
) -> None:
    size = one_gb_file.stat().st_size
    seconds = best_of(timed_terminal_vth(home, "data", "inspect", str(one_gb_file), "--json"))
    check_budget(
        f"vth data inspect, {size / GB:.2f} GB parquet",
        seconds,
        2.0,
        "specs/14_DATA_LOADING_AND_INGESTION.md:275",
        factor,
    )


# -- Spec 26 section 10 ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def client(home: Home) -> Iterator[TestClient]:
    app = create_app(
        home.settings, web_dist=home.path / "no_ui", scheduler=False, allowed_hosts="testserver"
    )
    with TestClient(app, headers={"X-Requested-By": "perf"}) as c:
        yield c


@pytest.mark.perf
@pytest.mark.slow
def test_route_overhead_get_alphas_under_5_ms(client: TestClient, factor: float) -> None:
    requests = 200
    assert client.get("/api/v1/alphas").status_code == 200

    def run() -> float:
        started = time.perf_counter()
        for _ in range(requests):
            client.get("/api/v1/alphas")
        return (time.perf_counter() - started) / requests

    seconds = best_of(run)
    check_budget("GET /api/v1/alphas, mean of 200", seconds, 0.005, "Spec 26:768", factor)


@pytest.mark.perf
@pytest.mark.slow
def test_alpha_evaluation_500_symbols_x_1000_bars_20_operations_under_1_s(
    home: Home, factor: float
) -> None:
    write_panel(home.settings, "perf_500x1000", 500, 1_000)
    spec = backtest_service.resolve_alpha(home.settings, {"alpha": "perf_twenty"})
    df = data.load_panel(home.settings, "perf_500x1000")
    assert df.shape[0] == 500 * 1_000

    def run() -> float:
        started = time.perf_counter()
        evaluate(spec, df, resolve_params(spec, None))
        return time.perf_counter() - started

    seconds = best_of(run)
    check_budget(
        "alpha evaluation, 20 operations, 500 x 1,000", seconds, 1.0, "Spec 26:769", factor
    )


@pytest.mark.perf
@pytest.mark.slow
def test_ledger_500_symbols_x_1000_bars_under_0_5_s(home: Home, factor: float) -> None:
    write_panel(home.settings, "perf_500x1000", 500, 1_000)
    df = data.load_panel(home.settings, "perf_500x1000")
    seconds = best_of(ledger_seconds(df, 1.0 / 500))
    check_budget("ledger, 500 x 1,000", seconds, 0.5, "Spec 26:769", factor)


COMPLETION_CASES = [
    ("x = ta.ts_e", 1, len("x = ta.ts_e")),
    ("def f(df):\n    c = df['close']\n    c.", 3, len("    c.")),
    ("import math\nmath.", 2, len("math.")),
]


@pytest.mark.perf
@pytest.mark.slow
def test_completion_p95_under_100_ms(client: TestClient, factor: float) -> None:
    for source, line, column in COMPLETION_CASES:  # the first Jedi call loads its caches
        body = {"source": source, "line": line, "column": column}
        assert client.post("/api/v1/completions", json=body).status_code == 200

    def run() -> float:
        times = []
        for _ in range(20):
            for source, line, column in COMPLETION_CASES:
                body = {"source": source, "line": line, "column": column}
                started = time.perf_counter()
                client.post("/api/v1/completions", json=body)
                times.append(time.perf_counter() - started)
        times.sort()
        return times[math.ceil(0.95 * len(times)) - 1]

    seconds = best_of(run)
    check_budget("completion p95 of 60", seconds, 0.100, "Spec 26:770", factor)


@pytest.mark.perf
@pytest.mark.slow
def test_equity_endpoint_1_000_000_bars_max_points_2000_under_200_ms(
    home: Home, client: TestClient, factor: float
) -> None:
    write_panel(home.settings, "perf_1x1000000", 1, 1_000_000)
    store = Store(home.settings.db_path)
    try:
        out = backtest_service.run_backtest(
            home.settings,
            store,
            {"alpha": "perf_twenty", "dataset": "perf_1x1000000"},
        )
    finally:
        store.close()
    url = f"/api/v1/runs/{out['run_id']}/equity"
    first = client.get(url, params={"max_points": 2000})
    assert first.status_code == 200, first.text
    assert len(next(iter(first.json().values()))) <= 2000 + 4

    def run() -> float:
        started = time.perf_counter()
        assert client.get(url, params={"max_points": 2000}).status_code == 200
        return time.perf_counter() - started

    seconds = best_of(run)
    check_budget(
        "equity endpoint, 1,000,000 bars, max_points 2000", seconds, 0.2, "Spec 26:771", factor
    )
