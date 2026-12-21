"""The parallel sweep: ``run_optimization(jobs=N)`` and ``vth optimize --jobs N`` (Spec 12
section 4, D-44, Spec 13 section 4.4).

``jobs = N`` runs the combinations on N threads of this process and stores exactly what
``jobs = 1`` stores: the same steps, ranks, summary, pre-checks and artifacts. A probe alpha
that meets a barrier proves that two combinations really run at the same time; equal output
alone would also pass on a sequential loop.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import IO, Any

import pytest
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading.cli.main import app
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.host import evaluate, registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services import store_recover
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
MAIN = "vector_trading.cli.main"
DATASET = "jobs_panel"
SWEEP_THREAD = "vt-sweep"

ALPHA = """
import threading

from vector_trading import register_alpha, ta

GATE = threading.Barrier(2, timeout=20)
CALLS = []
LOCK = threading.Lock()
ACTIVE = [0, 0]  # now, peak


class Stop(BaseException):
    pass


@register_alpha(name="probe")
def probe(df, window: int = 10, mode: str = "fast", meet: int = 0, stop: str = "none"):
    with LOCK:
        CALLS.append(window)
        ACTIVE[0] += 1
        ACTIVE[1] = max(ACTIVE)
    try:
        if meet:
            GATE.wait()
        if stop == "interrupt" and window == 7:
            raise KeyboardInterrupt
        if stop == "exit" and window == 7:
            raise SystemExit(9)
        if stop == "base" and window == 7:
            raise Stop("not an ordinary error")
        if window == 13:
            raise RuntimeError("boom on window 13")
        if window == 0:
            return df["close"] * 0.0
        ranks = ta.cs_rank(df["close"].pct_change(window))
        return (ranks >= 0.5) * 1.0
    finally:
        with LOCK:
            ACTIVE[0] -= 1


@register_alpha(name="writer")
def writer(df, window: int = 10):
    # Writes a column into the df it is given. Each combination must get its own copy.
    if "momentum" in df.columns:
        raise RuntimeError("saw the column another combination wrote")
    df["momentum"] = df["close"].pct_change(window)
    return (ta.cs_rank(df["momentum"]) >= 0.5) * 1.0


@register_alpha(name="ema_writer")
def ema_writer(df, window: int = 10):
    # Writes its indicator once and reads it back: a df that already holds "x" gives the
    # weights of whichever window wrote it.
    if "x" not in df.columns:
        df["x"] = ta.ts_ema(df["close"], span=window)
    return (df["close"] > df["x"]) * 1.0
"""


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    registry.clear()
    clear_custom()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "probe.py").write_text(ALPHA)
    # ALPHA imports threading, outside the Spec 11 allowlist: load it as --unsafe-imports does.
    monkeypatch.setattr(registry, "_unsafe_granted", True)
    registry.discover_alphas(tmp_path / "alphas", unsafe_imports=True)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, DATASET, symbols=4, bars_per_symbol=400)
    yield tmp_path
    registry.clear()


def _settings(home: Path, max_jobs: int = 4) -> Settings:
    env = {"VT_HOME": str(home), "VT_MAX_JOBS": str(max_jobs)}
    return load_settings(env).ensure()


@pytest.fixture
def settings(home: Path) -> Settings:
    return _settings(home)


@pytest.fixture
def store(settings: Settings) -> Iterator[Store]:
    opened = Store(settings.db_path)
    yield opened
    opened.close()


def _request(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"alpha": "probe", "dataset": DATASET, "grid": {"window": [5, 10]}}
    base.update(changes)
    return base


def _alpha() -> dict[str, Any]:
    """The globals of the probe alpha as the registry loaded it (its barrier and call log)."""
    found: dict[str, Any] = registry.get_alpha("probe").fn.__globals__
    return found


def _steps(store: Store, run_id: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = store.get_series(run_id, "steps") or []
    return steps


def _sweep_threads() -> list[str]:
    return [t.name for t in threading.enumerate() if t.name.startswith(SWEEP_THREAD)]


def _row(settings: Settings, run_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        series = conn.execute(
            "SELECT name, payload FROM run_series WHERE run_id=? ORDER BY name", (run_id,)
        ).fetchall()
    finally:
        conn.close()
    out = dict(row)
    out["series"] = {s["name"]: bytes(s["payload"]) for s in series}
    return out


def _stored(settings: Settings, store: Store, run_id: str) -> dict[str, Any]:
    """Everything a run stores that must not depend on ``jobs``: the steps payload bytes, the
    canonical JSON of steps, summary and diagnostics, the hash and every artifact's bytes."""
    row = _row(settings, run_id)
    steps = _steps(store, run_id)
    artifacts = {
        (a["params_hash"], a["variant"], a["artifact_type"]): store.get_artifact(
            run_id, a["params_hash"], a["variant"], a["artifact_type"]
        )
        for a in store.list_artifacts(run_id)
    }
    return {
        "state": row["state"],
        "steps_payload": row["series"]["steps"],
        "steps": json.dumps(steps, sort_keys=True),
        "ranks": [(s["index"], s["rank"]) for s in steps],
        "summary": row["metrics_json"],
        "diagnostics": row["diagnostics_json"],
        "request": row["request_json"],
        "config_hash": row["config_hash"],
        "config_json": row["config_json"],
        "artifacts": artifacts,
    }


# ---- jobs = 4 stores exactly what jobs = 1 stores ---------------------------------------------

CASES: dict[str, dict[str, Any]] = {
    # window 13 raises; window 0 has no trades (ineligible, equal objective values); the
    # duplicated modes give pairs of steps with equal objective values (ties by index).
    "split": {"grid": {"window": [0, 5, 13, 10, 20, 0], "mode": ["fast", "slow"]}},
    "no_split": {
        "grid": {"window": [0, 5, 13, 10, 20], "mode": ["fast", "slow"]},
        "no_split": True,
    },
    "ineligible": {"grid": {"window": [5, 10, 20, 30]}, "min_trades": 10_000},
    "test_start": {"grid": {"window": [5, 13, 20]}, "test_start": "2024-01-12T00:00:00Z"},
    "few_artifacts": {"grid": {"window": [5, 10, 20, 30, 13]}, "top_k_artifacts": 2},
}


@pytest.mark.parametrize("case", list(CASES))
def test_jobs_4_stores_the_same_run_as_jobs_1(settings: Settings, store: Store, case: str) -> None:
    request = _request(**CASES[case])
    one = optimize_service.run_optimization(settings, store, dict(request), jobs=1)
    four = optimize_service.run_optimization(settings, store, dict(request), jobs=4)
    assert one["run_id"] != four["run_id"]
    first, second = (
        _stored(settings, store, one["run_id"]),
        _stored(settings, store, four["run_id"]),
    )
    assert first == second
    assert {k: v for k, v in one.items() if k not in ("run_id", "duration_ms")} == {
        k: v for k, v in four.items() if k not in ("run_id", "duration_ms")
    }
    assert first["state"] == "succeeded"


def test_the_compared_cases_hold_an_error_ties_and_ineligible_steps(
    settings: Settings, store: Store
) -> None:
    out = optimize_service.run_optimization(settings, store, _request(**CASES["split"]), jobs=4)
    steps = _steps(store, out["run_id"])
    errors = [s for s in steps if s["error"]]
    assert errors and all("boom on window 13" in s["error"] for s in errors)
    assert all(s["rank"] is None for s in errors)
    assert any(not s["eligible"] and s["error"] is None for s in steps)
    zero = [s for s in steps if s["params"]["window"] == 0]
    assert len({s["train"] for s in zero}) == 1 and len(zero) == 4
    assert [s["rank"] for s in zero] == sorted(s["rank"] for s in zero)
    assert [s["index"] for s in zero] == sorted(s["index"] for s in zero)
    assert store.list_artifacts(out["run_id"])


def test_jobs_does_not_change_the_hash_and_a_run_is_reused_across_jobs(
    settings: Settings, store: Store
) -> None:
    request = _request(grid={"window": [5, 10, 20]})
    four = optimize_service.run_optimization(settings, store, dict(request), jobs=4)
    again = optimize_service.run_optimization(settings, store, dict(request), jobs=1, reuse=True)
    assert again["reused"] is True and again["run_id"] == four["run_id"]
    one = optimize_service.run_optimization(settings, store, dict(request), jobs=1)
    back = optimize_service.run_optimization(settings, store, dict(request), jobs=3, reuse=True)
    assert back["reused"] is True and back["run_id"] == one["run_id"]
    assert (
        _row(settings, one["run_id"])["config_hash"]
        == _row(settings, four["run_id"])["config_hash"]
    )


# ---- each combination gets its own DataFrame (Spec 04 section 3) ----------------------------


def test_a_column_written_by_one_combination_is_not_seen_by_the_next(
    settings: Settings, store: Store
) -> None:
    # check: false: this alpha raises when it finds its own column, and the look-ahead pre-check
    # (services/check.py, not this runner) evaluates it twice on one shared panel.
    request = _request(grid={"window": [5, 10, 20]}, config={"check": False})
    out = optimize_service.run_optimization(settings, store, {**request, "alpha": "writer"})
    steps = _steps(store, out["run_id"])
    assert [s["error"] for s in steps] == [None, None, None]


def test_an_alpha_that_writes_into_df_stores_the_same_run_at_jobs_4_and_1(
    settings: Settings, store: Store
) -> None:
    grid = {"window": [5, 10, 20, 30, 40, 50, 60, 70]}
    request = {**_request(grid=grid, config={"check": False}), "alpha": "writer"}
    one = optimize_service.run_optimization(settings, store, dict(request), jobs=1)
    four = optimize_service.run_optimization(settings, store, dict(request), jobs=4)
    first, second = (
        _stored(settings, store, one["run_id"]),
        _stored(settings, store, four["run_id"]),
    )
    assert first == second
    steps = _steps(store, four["run_id"])
    assert [s["error"] for s in steps] == [None] * 8


def test_a_sweep_stored_by_the_shared_frame_runner_is_not_reused(
    settings: Settings, store: Store
) -> None:
    """Runner 2 handed one shared DataFrame to every combination, so a stored sweep of an alpha
    that writes into df can hold leaked results; such a run is computed once more."""
    request = _request(grid={"window": [5, 10]})
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(optimize_service, "RUNNER", 2)
        old = optimize_service.run_optimization(settings, store, dict(request))
    again = optimize_service.run_optimization(settings, store, dict(request), reuse=True)
    assert "reused" not in again and again["run_id"] != old["run_id"]
    assert json.loads(_row(settings, again["run_id"])["config_json"])["runner"] > 2


RESULT_KEYS = ("error", "train", "test", "train_metrics", "test_metrics", "trades", "eligible")
EMA_WINDOWS = [5, 20, 50]


def _ema_request(**changes: Any) -> dict[str, Any]:
    request = {**_request(grid={"window": EMA_WINDOWS}), "alpha": "ema_writer", "min_trades": 0}
    request.update(changes)
    return request


def _alone(settings: Settings, store: Store) -> dict[int, dict[str, Any]]:
    """Each window run as a sweep of one combination, from an empty panel cache (as in a fresh
    process) and with no pre-check, so nothing else has evaluated the alpha on its panel."""
    found: dict[int, dict[str, Any]] = {}
    for window in EMA_WINDOWS:
        data_service._PANELS.clear()
        request = _ema_request(grid={"window": [window]}, config={"check": False})
        out = optimize_service.run_optimization(settings, store, request)
        step = _steps(store, out["run_id"])[0]
        found[window] = {k: step[k] for k in RESULT_KEYS}
    data_service._PANELS.clear()
    windows = {json.dumps(v["train_metrics"], sort_keys=True) for v in found.values()}
    assert len(windows) == len(EMA_WINDOWS)  # the windows really give different results
    return found


def _by_window(store: Store, run_id: str) -> dict[int, dict[str, Any]]:
    return {s["params"]["window"]: {k: s[k] for k in RESULT_KEYS} for s in _steps(store, run_id)}


@pytest.mark.parametrize("jobs", [1, 4])
def test_with_the_pre_check_each_step_equals_its_combination_run_alone(
    settings: Settings, store: Store, jobs: int
) -> None:
    """The pre-check evaluates the alpha on the cached panel; the column it writes there must
    not reach the sweep's combinations."""
    alone = _alone(settings, store)
    out = optimize_service.run_optimization(settings, store, _ema_request(), jobs=jobs)
    assert _by_window(store, out["run_id"]) == alone
    assert json.loads(_row(settings, out["run_id"])["diagnostics_json"])["prechecks"]


@pytest.mark.parametrize("jobs", [1, 4])
def test_after_a_backtest_in_the_same_process_each_step_equals_its_combination_run_alone(
    settings: Settings, store: Store, jobs: int
) -> None:
    """A long-lived process (the web gateway) keeps the cached panel a backtest wrote into."""
    alone = _alone(settings, store)
    backtest_service.run_backtest(
        settings,
        store,
        {
            "alpha": "ema_writer",
            "dataset": DATASET,
            "params": {"window": 10},
            "config": {"check": False},
        },
    )
    for check in (False, True):
        request = _ema_request(config={"check": check})
        out = optimize_service.run_optimization(settings, store, request, jobs=jobs)
        assert _by_window(store, out["run_id"]) == alone


def test_the_sweep_panel_is_the_panel_of_load_window(settings: Settings) -> None:
    request = _request(range={"symbols": ["BTCUSDT", "ETHUSDT"], "to": "2024-01-12T00:00:00Z"})
    request["range"]["from"] = "2024-01-03T00:00:00Z"
    cached, config = window_service.load_window(settings, DATASET, request)
    own, own_config = optimize_service.sweep_window(settings, DATASET, request)
    assert own is not cached and own_config == config
    assert own.columns == cached.columns and len(own) == len(cached)
    for name in cached.columns:
        assert own[name].to_list() == cached[name].to_list()
    assert own.symbols == cached.symbols and own.interval == cached.interval


# ---- the combinations really run at the same time ---------------------------------------------


def test_two_combinations_run_at_the_same_time(settings: Settings, store: Store) -> None:
    """Each combination waits at a barrier of 2. One at a time, the first wait times out and
    breaks the barrier, so both steps store an error; on two threads both pass."""
    out = optimize_service.run_optimization(
        settings,
        store,
        _request(grid={"window": [5, 10], "meet": [1]}, config={"check": False}),
        jobs=2,
    )
    steps = _steps(store, out["run_id"])
    assert [s["error"] for s in steps] == [None, None]
    assert _alpha()["ACTIVE"][1] == 2


def test_jobs_above_max_jobs_runs_on_max_jobs_threads(home: Path) -> None:
    """With ``VT_MAX_JOBS=2`` a request for 8 threads still meets the barrier of 2 (so two run
    together) and never has more than two combinations in the alpha at once."""
    settings = _settings(home, max_jobs=2)
    store = Store(settings.db_path)
    try:
        grid = {"window": [5, 10, 20, 30, 40, 50], "meet": [1]}
        out = optimize_service.run_optimization(
            settings, store, _request(grid=grid, config={"check": False}), jobs=8
        )
        steps = _steps(store, out["run_id"])
        assert [s["error"] for s in steps] == [None] * 6
        assert _alpha()["ACTIVE"][1] == 2
    finally:
        store.close()


def test_strategy_files_are_not_imported_again_by_the_threads(
    settings: Settings, store: Store
) -> None:
    registry.discover_alphas(settings.alphas_dir)
    loaded = _alpha()
    optimize_service.run_optimization(
        settings, store, _request(grid={"window": [5, 10, 20, 30]}), jobs=4
    )
    assert _alpha() is loaded
    assert sorted(set(loaded["CALLS"])) == [5, 10, 20, 30]


# ---- jobs values ------------------------------------------------------------------------------


@pytest.mark.parametrize("jobs", [0, -1, 1.5, True, "2"])
def test_a_jobs_value_that_is_not_a_whole_number_of_at_least_1_is_refused(
    settings: Settings, store: Store, jobs: Any
) -> None:
    with pytest.raises(ConfigError, match="jobs must be a whole number >= 1"):
        optimize_service.run_optimization(settings, store, _request(), jobs=jobs)


def test_effective_jobs_is_capped_at_max_jobs(home: Path) -> None:
    assert optimize_service.effective_jobs(_settings(home, max_jobs=3), 8) == 3
    assert optimize_service.effective_jobs(_settings(home, max_jobs=3), 2) == 2
    assert optimize_service.effective_jobs(_settings(home, max_jobs=0), 4) == 1


# ---- progress ---------------------------------------------------------------------------------


def test_progress_is_called_from_the_calling_thread_and_never_goes_back(
    settings: Settings, store: Store
) -> None:
    calls: list[tuple[int, str, float, str]] = []

    def progress(stage: str, percent: float, label: str) -> None:
        calls.append((threading.get_ident(), stage, percent, label))

    grid = {"window": [5, 10, 13, 20, 30, 40]}
    one: list[tuple[str, float, str]] = []
    optimize_service.run_optimization(
        settings, store, _request(grid=grid), jobs=1, progress=lambda *a: one.append(a)
    )
    optimize_service.run_optimization(
        settings, store, _request(grid=grid), jobs=4, progress=progress
    )
    assert {c[0] for c in calls} == {threading.get_ident()}
    search = [c for c in calls if c[1] == "search"]
    assert [c[3].split(" ")[0] for c in search] == [f"{i}/6" for i in range(1, 7)]
    assert [c[2] for c in search] == sorted(c[2] for c in search)
    assert [c[1:] for c in calls] == one


# ---- bounded memory ---------------------------------------------------------------------------


def test_at_most_jobs_combinations_are_queued_or_running(settings: Settings, store: Store) -> None:
    """A combination is handed to a thread only when one of the N slots is free: when the
    alpha starts combination i, at most N combinations have been handed out and not finished."""
    handed: list[int] = []
    finished = [0]
    lock = threading.Lock()
    peak = [0]
    original = evaluate

    def counting(spec: Any, df: Any, params: Any) -> Any:
        with lock:
            peak[0] = max(peak[0], len(handed) - finished[0])
        try:
            return original(spec, df, params)
        finally:
            with lock:
                finished[0] += 1

    def progress(stage: str, percent: float, label: str) -> None:
        if stage == "search":
            with lock:
                handed.append(int(label.split("/")[0]))

    grid = {"window": [5, 10, 20, 30, 40, 50, 60, 70, 80, 90]}
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("vector_trading.services.optimize.evaluate", counting)
        optimize_service.run_optimization(
            settings, store, _request(grid=grid, config={"check": False}), jobs=3,
            progress=progress,
        )  # fmt: skip
    assert len(handed) == 10
    assert 1 <= peak[0] <= 3


# ---- cancel -----------------------------------------------------------------------------------


@pytest.mark.parametrize("jobs", [1, 4])
def test_cancel_stops_the_sweep_stores_no_result_and_leaves_no_thread(
    settings: Settings, store: Store, jobs: int
) -> None:
    token = _core.CancelToken()
    grid = {"window": [5, 10, 20, 30, 40, 50, 60, 70]}

    def progress(stage: str, percent: float, label: str) -> None:
        if stage == "search" and label.startswith("3/"):
            token.cancel()

    with pytest.raises(CancelledError):
        optimize_service.run_optimization(
            settings, store, _request(grid=grid), cancel=token, progress=progress,
            run_id="o_cancel01", jobs=jobs,
        )  # fmt: skip
    assert _sweep_threads() == []
    row = _row(settings, "o_cancel01")
    assert row["state"] == "cancelled" and row["error"] is None
    assert row["series"] == {} and store.list_artifacts("o_cancel01") == []
    # nothing started after the cancel: only the first two combinations (and the pre-check of
    # the first) ever reached the alpha
    assert set(_alpha()["CALLS"]) <= {5, 10}
    again = optimize_service.run_optimization(settings, store, _request(grid=grid), reuse=True)
    assert "reused" not in again


# ---- errors that are not a step's error -------------------------------------------------------


@pytest.mark.parametrize("jobs", [1, 4])
@pytest.mark.parametrize(
    ("stop", "raised"), [("interrupt", KeyboardInterrupt), ("exit", SystemExit), ("base", None)]
)
def test_a_base_exception_in_a_combination_ends_the_run_as_with_jobs_1(
    settings: Settings, store: Store, jobs: int, stop: str, raised: Any
) -> None:
    grid = {"window": [5, 7, 10, 20, 30, 40], "stop": [stop]}
    with pytest.raises(BaseException) as caught:  # noqa: PT011 - the type is checked below
        optimize_service.run_optimization(
            settings, store, _request(grid=grid), run_id=f"o_base{jobs}{stop[:3]}", jobs=jobs
        )
    expected = raised or _alpha()["Stop"]
    assert type(caught.value) is expected
    assert _sweep_threads() == []
    row = _row(settings, f"o_base{jobs}{stop[:3]}")
    assert row["state"] == "failed" and row["series"] == {}
    assert row["error"].startswith(f"{expected.__name__}:")


# ---- the command ------------------------------------------------------------------------------


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str, max_jobs: int = 4) -> Any:
        env = {"VT_MAX_JOBS": str(max_jobs)}
        return runner.invoke(app, [*args, "--home", str(home)], env=env)

    return run


OPT = ("optimize", "-a", "probe", "-d", DATASET, "-g", "window=[5,10,13,20]", "--json")


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it, so
# it is a person's own local call (issue 456). Its standard output and error stay this
# process's pipes.
TERMINAL = """\
import os, pty, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


@pytest.fixture
def local(home: Path) -> Callable[..., Any]:
    """``vth <args> --home HOME`` typed by a person on a real terminal, with ``vth``'s
    ``VT_MAX_JOBS`` and result shape (``exit_code``, ``stdout``, ``stderr``)."""
    vth_path = str(Path(sys.executable).parent / "vth")

    def run(*args: str, **env: str) -> Any:
        environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        done = subprocess.run(
            [sys.executable, "-c", TERMINAL, vth_path, *args, "--home", str(home)],
            capture_output=True,
            text=True,
            env={**environ, "VT_MAX_JOBS": "4", **env},  # as the vth fixture
            stdin=subprocess.DEVNULL,
            timeout=600,
        )
        return SimpleNamespace(exit_code=done.returncode, stdout=done.stdout, stderr=done.stderr)

    return run


def _data(out: Any) -> dict[str, Any]:
    assert out.exit_code == 0, out.stdout + out.stderr
    data: dict[str, Any] = json.loads(out.stdout)["data"]
    return data


@pytest.mark.parametrize("flag", ["--jobs", "-j"])
def test_cli_jobs_gives_the_ranking_of_jobs_1(vth: Callable[..., Any], flag: str) -> None:
    one = _data(vth(*OPT, "--rerun"))
    four = _data(vth(*OPT, flag, "4", "--rerun"))
    keep = ("steps", "failed", "summary", "best_params", "objective", "label")
    assert {k: four[k] for k in keep} == {k: one[k] for k in keep}
    assert any("boom on window 13" in f["error"] for f in four["failed"])


def test_cli_a_run_with_jobs_4_is_reused_by_jobs_1(vth: Callable[..., Any]) -> None:
    four = _data(vth(*OPT, "-j", "4"))
    one = _data(vth(*OPT))
    assert one["run_id"] == four["run_id"] and one["reused"] is True


@pytest.mark.parametrize("value", ["0", "-2"])
def test_cli_jobs_below_1_is_a_config_error(vth: Callable[..., Any], value: str) -> None:
    out = vth(*OPT, "--jobs", value)
    assert out.exit_code == 1
    assert json.loads(out.stdout)["error"]["code"] == "CONFIG_ERROR"
    assert "jobs must be a whole number >= 1" in json.loads(out.stdout)["error"]["message"]


def test_cli_jobs_that_is_not_a_whole_number_is_refused(vth: Callable[..., Any]) -> None:
    out = vth(*OPT, "--jobs", "1.5")
    assert out.exit_code == 2
    assert "Invalid value for '--jobs'" in " ".join((out.stdout + out.stderr).split())


def test_cli_jobs_above_max_jobs_runs_capped_with_a_warning(vth: Callable[..., Any]) -> None:
    out = vth(*OPT, "--jobs", "16", max_jobs=2)
    assert out.exit_code == 0, out.stdout + out.stderr
    envelope = json.loads(out.stdout)
    assert any("--jobs 16" in w and "2" in w for w in envelope.get("warnings", []))


def test_cli_the_experiment_file_accepts_jobs(home: Path, local: Callable[..., Any]) -> None:
    path = home / "sweep.yaml"
    path.write_text("alpha: probe\ndata: jobs_panel\njobs: 3\ngrid:\n  window: '[5,10,20]'\n")
    from_file = _data(local("optimize", "--config", str(path), "--json", "--unsafe-imports"))
    by_flag = _data(
        local(
            "optimize",
            "-a",
            "probe",
            "-d",
            DATASET,
            "-g",
            "window=[5,10,20]",
            "--json",
            "--unsafe-imports",
        )
    )
    # Both runs need --unsafe-imports (the probe alpha imports threading), so neither is reused.
    assert "reused" not in by_flag and by_flag["run_id"] != from_file["run_id"]
    assert by_flag["summary"] == from_file["summary"]
    assert by_flag["best_params"] == from_file["best_params"]


@pytest.mark.parametrize("value", ["1.5", "true", "'2'"])
def test_cli_the_experiment_file_refuses_jobs_that_is_not_whole(
    home: Path, local: Callable[..., Any], value: str
) -> None:
    path = home / "sweep.yaml"
    path.write_text(f"alpha: probe\ndata: jobs_panel\njobs: {value}\ngrid:\n  window: [5]\n")
    out = local("optimize", "--config", str(path), "--json")
    assert out.exit_code == 1
    assert "'jobs'" in json.loads(out.stdout)["error"]["message"]


# ---- a real process: SIGINT and SIGTERM during a --jobs 4 sweep -------------------------------


def _pump(stream: IO[str], lines: queue.Queue[str | None]) -> None:
    for line in stream:
        lines.put(line)
    lines.put(None)


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT])
def test_a_signal_cancels_a_jobs_4_sweep_with_exit_4(
    tmp_path: Path, signum: signal.Signals
) -> None:
    home = tmp_path / "home"
    (home / "alphas").mkdir(parents=True)
    shutil.copy(REPO_ROOT / "alphas" / "sample_momentum.py", home / "alphas")
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env["VT_HOME"] = str(home)
    env["VT_MAX_JOBS"] = "4"
    seed = subprocess.run(
        [sys.executable, "-m", MAIN, "data", "sample", "--bars", "1200", "--json"],
        env=env, cwd=tmp_path, capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert seed.returncode == 0, seed.stderr
    sweep = [
        "optimize", "-a", "sample_momentum", "-d", "sample_panel", "-g", "lookback=2..1000:1",
        "--jobs", "4", "--ndjson",
    ]  # fmt: skip
    lines: queue.Queue[str | None] = queue.Queue()
    with (tmp_path / "stderr.log").open("w") as stderr:
        proc = subprocess.Popen(
            [sys.executable, "-m", MAIN, *sweep],
            env=env, cwd=tmp_path, stdout=subprocess.PIPE, stderr=stderr, text=True,
        )  # fmt: skip
        try:
            assert proc.stdout is not None
            threading.Thread(target=_pump, args=(proc.stdout, lines), daemon=True).start()
            events: list[dict[str, Any]] = []
            while len([e for e in events if e["event"] == "progress"]) < 3:
                line = lines.get(timeout=120)
                assert line is not None, "the sweep ended before its third progress event"
                events.append(json.loads(line))
            sent = time.monotonic()
            proc.send_signal(signum)
            code = proc.wait(timeout=5.0)
            elapsed = time.monotonic() - sent
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    while (line := lines.get(timeout=10)) is not None:
        events.append(json.loads(line))
    assert code == 4, (tmp_path / "stderr.log").read_text()
    assert elapsed <= 2.0
    assert events[-1]["event"] == "error" and events[-1]["error"]["code"] == "CANCELLED"
    conn = sqlite3.connect(home / "data" / "vt.sqlite")
    try:
        rows = conn.execute("SELECT id, state FROM runs WHERE kind='optimization'").fetchall()
        series = conn.execute("SELECT count(*) FROM run_series").fetchone()[0]
    finally:
        conn.close()
    assert [r[1] for r in rows] == ["cancelled"] and series == 0


# ---- trials written while the sweep runs (issue 902) ------------------------------------------


def _table(settings: Settings, run_id: str) -> list[dict[str, Any]]:
    """The ``run_steps`` rows of a run without the seconds each step took."""
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM run_steps WHERE run_id=? ORDER BY idx", (run_id,)
        ).fetchall()
    finally:
        conn.close()
    return [{k: v for k, v in dict(r).items() if k not in ("run_id", "seconds")} for r in rows]


def _end_only(store: Store) -> Any:
    """The store as the sweep saw it before issue 902: no row until the end update."""
    patch = pytest.MonkeyPatch()
    patch.setattr(store, "add_step", lambda run_id, row: None)
    return patch


@pytest.mark.parametrize("case", list(CASES))
def test_the_rows_written_while_running_end_as_the_rows_of_the_end_only_path(
    settings: Settings, store: Store, case: str
) -> None:
    request = _request(**CASES[case])
    live = optimize_service.run_optimization(settings, store, dict(request), jobs=4)
    patch = _end_only(store)
    try:
        old = optimize_service.run_optimization(settings, store, dict(request), jobs=1)
    finally:
        patch.undo()
    rows = _table(settings, live["run_id"])
    assert rows == _table(settings, old["run_id"])
    assert len(rows) == len({r["params_hash"] for r in rows})
    ranks = {s["index"]: s["rank"] for s in _steps(store, live["run_id"])}
    assert all(r["rank"] == ranks[r["idx"]] for r in rows)
    assert _stored(settings, store, live["run_id"]) == _stored(settings, store, old["run_id"])


def test_a_repeated_parameter_set_has_one_row_while_running_and_at_the_end(
    settings: Settings, store: Store
) -> None:
    grid = {"window": [5, 10, 5, 20, 10, 5]}
    counts: list[int] = []

    def progress(stage: str, percent: float, label: str) -> None:
        if stage == "search":
            counts.append(len(store.trials("o_repeat01")))

    optimize_service.run_optimization(
        settings, store, _request(grid=grid), progress=progress, run_id="o_repeat01", jobs=1
    )
    assert counts == [0, 1, 2, 2, 3, 3]
    assert [r["idx"] for r in _table(settings, "o_repeat01")] == [0, 1, 3]


def test_sweeps_on_several_threads_write_one_store_and_a_reader_sees_no_duplicate(
    settings: Settings, store: Store
) -> None:
    """Four sweeps of four threads each write their trials into one store while a reader
    thread reads them; every run ends with the rows of the same sweep run alone."""
    grids = [
        {"window": [5, 10, 13, 20, 30, 40][: 3 + n], "mode": ["fast", "slow"]} for n in (0, 1, 2, 3)
    ]
    ids = [f"o_many000{n}" for n in range(4)]
    stop = threading.Event()
    problems: list[str] = []
    seen: dict[str, int] = dict.fromkeys(ids, 0)

    def read() -> None:
        while not stop.is_set():
            for run_id in ids:
                try:
                    trials = store.trials(run_id)
                except Exception as exc:  # every failure is reported below
                    problems.append(f"{type(exc).__name__}: {exc}")
                    continue
                indexes = [t["index"] for t in trials]
                if len(indexes) != len(set(indexes)):
                    problems.append(f"{run_id} repeats a step: {indexes}")
                seen[run_id] = max(seen[run_id], len(indexes))

    def sweep(grid: dict[str, Any], run_id: str) -> None:
        try:
            optimize_service.run_optimization(
                settings, store, _request(grid=grid), run_id=run_id, jobs=4
            )
        except BaseException as exc:  # every failure is reported below
            problems.append(f"{run_id}: {type(exc).__name__}: {exc}")

    reader = threading.Thread(target=read)
    reader.start()
    writers = [threading.Thread(target=sweep, args=pair) for pair in zip(grids, ids, strict=True)]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join(timeout=300)
    stop.set()
    reader.join(timeout=60)
    assert problems == []
    assert not reader.is_alive() and not any(w.is_alive() for w in writers)
    for grid, run_id in zip(grids, ids, strict=True):
        assert store.get_run(run_id)["state"] == "succeeded"
        patch = _end_only(store)
        try:
            alone = optimize_service.run_optimization(settings, store, _request(grid=grid))
        finally:
            patch.undo()
        assert _table(settings, run_id) == _table(settings, alone["run_id"])
        assert seen[run_id] == len(_table(settings, run_id))


def test_a_store_opened_again_mid_sweep_leaves_the_sweep_and_its_rows(
    settings: Settings, store: Store
) -> None:
    """Opening the store again mid-sweep, and looking for runs whose process died, changes
    nothing: the sweep keeps writing its rows, and its end update writes each step once."""
    grid = {"window": [5, 10, 13, 20, 30, 40]}
    counts: list[tuple[str, int]] = []

    def progress(stage: str, percent: float, label: str) -> None:
        if stage != "search":
            return
        if label.startswith("4/"):
            Store(settings.db_path).close()
            assert store_recover.interrupt_dead_runs(settings.db_path) == []
        run = store.get_run("o_reopen01")
        counts.append((run["state"], len(store.trials("o_reopen01"))))

    optimize_service.run_optimization(
        settings, store, _request(grid=grid), progress=progress, run_id="o_reopen01", jobs=2
    )
    assert [state for state, _ in counts] == ["running"] * len(counts)
    assert [n for _, n in counts] == sorted(n for _, n in counts)
    assert store.get_run("o_reopen01")["state"] == "succeeded"
    rows = _table(settings, "o_reopen01")
    assert [r["idx"] for r in rows] == list(range(6))
    patch = _end_only(store)
    try:
        old = optimize_service.run_optimization(settings, store, _request(grid=grid), jobs=1)
    finally:
        patch.undo()
    assert rows == _table(settings, old["run_id"])


def test_a_run_killed_mid_sweep_leaves_no_row_once_found_dead(home: Path) -> None:
    """A process killed after some trials were written: the next look for runs whose process
    died marks the run failed and keeps none of its rows, so a new run of the grid writes each
    step once."""
    settings = _settings(home, max_jobs=2)
    script = (
        "import os, sys\n"
        "from vector_trading.host import registry\n"
        "from vector_trading.services import optimize\n"
        "from vector_trading.services.settings import load_settings\n"
        "from vector_trading.services.store import Store\n"
        "registry._unsafe_granted = True\n"
        f"registry.discover_alphas(__import__('pathlib').Path({str(home / 'alphas')!r}), "
        "unsafe_imports=True)\n"
        f"settings = load_settings({{'VT_HOME': {str(home)!r}}}).ensure()\n"
        "store = Store(settings.db_path)\n"
        "def progress(stage, percent, label):\n"
        "    if stage == 'search' and label.startswith('4/'):\n"
        "        os.kill(os.getpid(), 9)\n"
        f"optimize.run_optimization(settings, store, {_request(grid={'window': [5, 10, 20, 30, 40]})!r}, "
        "progress=progress, run_id='o_killed01', jobs=1)\n"
    )
    environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    done = subprocess.run(
        [sys.executable, "-c", script], env=environ, capture_output=True, text=True, timeout=600
    )
    assert done.returncode == -signal.SIGKILL, done.stderr
    assert len(_table(settings, "o_killed01")) == 3
    reopened = Store(settings.db_path)
    try:
        assert reopened.get_run("o_killed01")["state"] == "running"
        assert store_recover.interrupt_dead_runs(settings.db_path) == ["o_killed01"]
        run = reopened.get_run("o_killed01")
        assert (run["state"], run["error"]) == ("failed", "interrupted")
        assert _table(settings, "o_killed01") == []
        again = optimize_service.run_optimization(
            settings, reopened, _request(grid={"window": [5, 10, 20, 30, 40]}), jobs=2
        )
    finally:
        reopened.close()
    assert [r["idx"] for r in _table(settings, again["run_id"])] == list(range(5))
