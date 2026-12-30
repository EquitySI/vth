"""The optimize runner and ``vth optimize`` (Spec 12 sections 2 to 4, Spec 13 section 4.4).

One test per item of the "Done when" of issue 353: any metric is an objective, a raising
combination is stored with its error, ineligible steps rank after eligible ones, ``min_trades``
defaults to 10, strings in lists, the experiment YAML file, the "in-sample only" label, top-k
artifacts, the full metric set per step and the pre-check on the first and best combinations.
Reuse of a stored run (Spec 12 section 5.2) is checked against these new inputs too.
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import polars as pl
import pytest
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError, LookaheadBiasError
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import check as check_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

pytestmark = pytest.mark.integration

ALPHA = """
from vector_trading import register_alpha, ta


@register_alpha(name="probe")
def probe(df, window: int = 10, mode: str = "fast"):
    if window == 13:
        raise RuntimeError("boom on window 13")
    if window == 0:
        return df["close"] * 0.0
    ranks = ta.cs_rank(df["close"].pct_change(window))
    return (ranks >= 0.5) * 1.0


def row_count(x):
    return x * 0.0 + float(len(x))


if "ts_row_count" not in ta.CUSTOM:
    ta.register_ta("ts_row_count")(row_count)


@register_alpha(name="peek")
def peek(df, window: int = 1):
    # The weight is the number of rows the operator sees: it changes when later bars exist.
    return ta.ts_row_count(df["close"]) * float(window)
"""

DATASET = "runner_panel"
METRICS = [name for name, _ in _core.metrics_catalog()]


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    registry.clear()
    clear_custom()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "probe.py").write_text(ALPHA)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, DATASET, symbols=4, bars_per_symbol=400)
    yield tmp_path
    registry.clear()


@pytest.fixture
def settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


@pytest.fixture
def store(settings: Settings) -> Iterator[Store]:
    opened = Store(settings.db_path)
    yield opened
    opened.close()


def _request(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"alpha": "probe", "dataset": DATASET, "grid": {"window": [5, 10]}}
    base.update(changes)
    return base


def _optimize(settings: Settings, store: Store, **changes: Any) -> dict[str, Any]:
    return optimize_service.run_optimization(settings, store, _request(**changes))


def _steps(store: Store, run_id: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = store.get_series(run_id, "steps") or []
    return steps


def _config_json(settings: Settings, run_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(settings.db_path)
    try:
        row = conn.execute("SELECT config_json FROM runs WHERE id=?", (run_id,)).fetchone()
    finally:
        conn.close()
    loaded: dict[str, Any] = json.loads(row[0])
    return loaded


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        return runner.invoke(app, [*args, "--home", str(home)])

    return run


OPT = ("optimize", "-a", "probe", "-d", DATASET)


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
    """``vth <args> --home HOME`` typed by a person on a real terminal (``vth`` keeps the same
    result shape: ``exit_code``, ``stdout``, ``stderr``)."""
    vth_path = str(Path(sys.executable).parent / "vth")

    def run(*args: str, **env: str) -> Any:
        environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        done = subprocess.run(
            [sys.executable, "-c", TERMINAL, vth_path, *args, "--home", str(home)],
            capture_output=True,
            text=True,
            env={**environ, **env},
            stdin=subprocess.DEVNULL,
            timeout=600,
        )
        return SimpleNamespace(exit_code=done.returncode, stdout=done.stdout, stderr=done.stderr)

    return run


def _data(out: Any) -> dict[str, Any]:
    assert out.exit_code == 0, out.stdout + out.stderr
    data: dict[str, Any] = json.loads(out.stdout)["data"]
    return data


def _error(out: Any) -> dict[str, Any]:
    error: dict[str, Any] = json.loads(out.stdout)["error"]
    return error


# ---- 1. any Spec 10 section 5 metric is an objective -----------------------------------------


def test_max_drawdown_is_an_objective(settings: Settings, store: Store) -> None:
    out = _optimize(settings, store, objective="max_drawdown")
    assert out["summary"]["objective"] == "max_drawdown"
    for step in _steps(store, out["run_id"]):
        assert step["train"] == step["train_metrics"]["max_drawdown"]
        assert step["test"] == step["test_metrics"]["max_drawdown"]


def test_every_catalog_metric_is_accepted_and_an_unknown_one_is_not(
    settings: Settings, store: Store
) -> None:
    assert set(optimize_service.OBJECTIVES) == set(METRICS)
    with pytest.raises(ConfigError, match="objective 'nope' is unknown"):
        _optimize(settings, store, objective="nope")


def test_cli_accepts_max_drawdown(vth: Callable[..., Any]) -> None:
    data = _data(vth(*OPT, "-g", "window=[5,10]", "--objective", "max_drawdown", "--json"))
    assert data["summary"]["objective"] == "max_drawdown"


# ---- 2. a raising combination is stored with its error, the sweep continues ------------------


def test_a_raising_combination_gives_one_step_with_error_and_the_rest_ranked(
    settings: Settings, store: Store
) -> None:
    out = _optimize(settings, store, grid={"window": [10, 13, 20]}, min_trades=0)
    assert store.get_run(out["run_id"])["state"] == "succeeded"
    steps = {s["params"]["window"]: s for s in _steps(store, out["run_id"])}
    failed = steps[13]
    assert failed["rank"] is None and failed["eligible"] is False
    assert "boom on window 13" in failed["error"]
    assert failed["train"] is None and failed["train_metrics"] is None
    assert sorted(steps[w]["rank"] for w in (10, 20)) == [1, 2]
    assert steps[10]["error"] is None and steps[20]["error"] is None


def test_cli_a_raising_combination_does_not_stop_the_sweep(vth: Callable[..., Any]) -> None:
    out = vth(*OPT, "-g", "window=[10,13,20]", "--min-trades", "0")
    assert out.exit_code == 0, out.stdout + out.stderr
    assert "boom on window 13" in out.stdout


# ---- 3. ineligible steps rank after eligible ones; rank NULL only on error -------------------


def test_rank_steps_puts_ineligible_after_eligible_and_breaks_ties_by_index() -> None:
    def step(index: int, train: float | None, eligible: bool, error: str | None = None) -> Any:
        return {"index": index, "train": train, "eligible": eligible, "error": error}

    steps = [
        step(0, 9.0, False),
        step(1, 1.0, True),
        step(2, None, False),
        step(3, 2.0, True),
        step(4, None, False, "RuntimeError: x"),
        step(5, 2.0, True),
        step(6, 5.0, False),
    ]
    ranked = optimize_service.rank_steps(steps, "sharpe_ratio")
    assert [s["index"] for s in ranked] == [3, 5, 1, 0, 6, 2, 4]
    assert [s["rank"] for s in ranked] == [1, 2, 3, 4, 5, 6, None]
    lowest = optimize_service.rank_steps([dict(s) for s in steps], "annual_volatility")
    assert [s["index"] for s in lowest] == [1, 3, 5, 6, 0, 2, 4]
    assert [s["rank"] for s in lowest] == [1, 2, 3, 4, 5, 6, None]


def test_each_objective_ranks_in_the_direction_of_the_metric_catalog() -> None:
    lower = {"annual_volatility", "max_drawdown_days", "turnover", "fees_paid", "fee_rate"}
    assert set(_core.metrics_lower_is_better()) == lower
    assert lower == optimize_service.LOWER_IS_BETTER
    assert lower < set(METRICS)
    steps = [{"index": i, "train": v, "eligible": True} for i, v in enumerate([0.3, 0.1, 0.2])]
    for name in METRICS:
        ranked = optimize_service.rank_steps([dict(s) for s in steps], name)
        best_first = [1, 2, 0] if name in lower else [0, 2, 1]
        assert [s["index"] for s in ranked] == best_first, name


def _overfit_steps(*pairs: tuple[float, float]) -> list[dict[str, Any]]:
    """Eligible steps in rank order, then one ineligible step the indicators leave out."""
    steps = [{"eligible": True, "train": train, "test": test} for train, test in pairs]
    return [*steps, {"eligible": False, "train": 9.0, "test": 9.0}]


def test_overfit_indicators_of_every_higher_is_better_objective_are_unchanged() -> None:
    steps = _overfit_steps((3.0, 1.6), (2.0, 2.0), (1.0, 0.5))
    expected = {
        "combinations": 4,
        "in_sample_only": False,
        "rank_correlation": pytest.approx(0.5),
        "best_train": 3.0,
        "best_test": 1.6,
        "test_percentile_of_best": pytest.approx(2 / 3),
        "warning": None,
    }
    for name in METRICS:
        if name not in optimize_service.LOWER_IS_BETTER:
            assert optimize_service.overfit_indicators(steps, 4, False, name) == expected, name
    halved = _overfit_steps((3.0, 1.4), (2.0, 2.0), (1.0, 0.5))
    assert optimize_service.overfit_indicators(halved, 4, False, "sharpe_ratio")["warning"]


def test_overfit_indicators_of_every_lower_is_better_objective_read_smaller_as_better() -> None:
    held = _overfit_steps((1.0, 1.9), (2.0, 0.5), (3.0, 2.5))
    for name in optimize_service.LOWER_IS_BETTER:
        out = optimize_service.overfit_indicators(held, 4, False, name)
        assert out["rank_correlation"] == pytest.approx(0.5), name
        assert out["test_percentile_of_best"] == pytest.approx(2 / 3), name
        assert out["warning"] is None, name
    doubled = _overfit_steps((1.0, 2.1), (2.0, 0.5), (3.0, 2.5))
    for name in optimize_service.LOWER_IS_BETTER:
        out = optimize_service.overfit_indicators(doubled, 4, False, name)
        assert out["test_percentile_of_best"] == pytest.approx(2 / 3), name
        assert out["warning"], name
    assert optimize_service.overfit_indicators(doubled, 4, False, "sharpe_ratio")["warning"] is None


@pytest.mark.parametrize("objective", ["total_return", "max_drawdown_days"])
def test_the_stored_overfit_indicators_follow_the_objective_direction(
    settings: Settings, store: Store, objective: str
) -> None:
    out = _optimize(
        settings, store, grid={"window": [5, 10, 20]}, objective=objective, min_trades=0
    )
    steps = sorted(_steps(store, out["run_id"]), key=lambda s: s["rank"])
    pairs = [(s["train"], s["test"]) for s in steps if s["eligible"] and s["test"] is not None]
    best_test = pairs[0][1]
    lower = objective in optimize_service.LOWER_IS_BETTER
    beaten = [t for _, t in pairs if (t >= best_test if lower else t <= best_test)]
    summary = out["summary"]
    stored = store.get_run(out["run_id"])["metrics"]
    assert summary["objective"] == objective and summary["best_test"] == best_test
    assert summary["test_percentile_of_best"] == pytest.approx(len(beaten) / len(pairs))
    assert stored["test_percentile_of_best"] == summary["test_percentile_of_best"]


def test_the_best_step_of_a_volatility_objective_is_the_least_volatile(
    settings: Settings, store: Store
) -> None:
    out = _optimize(
        settings, store, grid={"window": [5, 10, 20]}, objective="annual_volatility", min_trades=1
    )
    steps = sorted(_steps(store, out["run_id"]), key=lambda s: s["rank"])
    trains = [s["train"] for s in steps if s["eligible"]]
    assert len(trains) > 1 and len(set(trains)) > 1, "the grid must give different volatilities"
    assert trains == sorted(trains)


def test_ineligible_steps_have_ranks_after_the_eligible_ones(
    settings: Settings, store: Store
) -> None:
    # window 0 never trades: drawdown 0 is the best objective, but it is ineligible.
    out = _optimize(
        settings, store, grid={"window": [0, 5, 10]}, objective="max_drawdown", min_trades=1
    )
    steps = sorted(_steps(store, out["run_id"]), key=lambda s: s["rank"])
    flat = next(s for s in steps if s["params"]["window"] == 0)
    assert flat["eligible"] is False and flat["train"] == 0.0
    assert all(s["rank"] is not None for s in steps)
    assert steps[-1] is flat
    assert all(s["eligible"] for s in steps[:-1])
    assert all(s["train"] < flat["train"] for s in steps[:-1])
    assert out["best_params"] != {"window": 0}


# ---- 4. min_trades defaults to 10 ------------------------------------------------------------


def test_min_trades_defaults_to_10(
    settings: Settings, store: Store, vth: Callable[..., Any]
) -> None:
    out = _optimize(settings, store, grid={"window": [0, 5]}, objective="total_return")
    assert _config_json(settings, out["run_id"])["min_trades"] == 10
    steps = {s["params"]["window"]: s for s in _steps(store, out["run_id"])}
    assert steps[0]["trades"] == 0 and steps[0]["eligible"] is False
    assert steps[5]["trades"] >= 10 and steps[5]["eligible"] is True
    cli = _data(vth(*OPT, "-g", "window=[0,7]", "--objective", "total_return", "--json"))
    assert _config_json(settings, cli["run_id"])["min_trades"] == 10


# ---- 5. strings in lists ---------------------------------------------------------------------


def test_cli_accepts_strings_in_a_list(vth: Callable[..., Any], settings: Settings) -> None:
    data = _data(vth(*OPT, "-g", "mode=[fast,slow]", "--top", "5", "--json"))
    assert sorted(s["params"]["mode"] for s in data["steps"]) == ["fast", "slow"]
    quoted = _data(vth(*OPT, "-g", 'mode=["fast","slow"]', "--rerun", "--json"))
    assert sorted(s["params"]["mode"] for s in quoted["steps"]) == ["fast", "slow"]


# ---- 6. the experiment YAML file -------------------------------------------------------------


def _experiment(home: Path, body: str) -> str:
    path = home / "sweep.yaml"
    path.write_text(body)
    return str(path)


EXPERIMENT = f"""
alpha: probe
data: {DATASET}
objective: total_return
min_trades: 0
test_frac: 0.4
grid:
  window: [5, 10]
constraint: "window > 1"
top_k_artifacts: 1
backtest:
  slippage_bps: 7
risk:
  max_gross_leverage: 0.5
"""


def test_the_experiment_file_runs_and_flags_override_it(
    local: Callable[..., Any], home: Path, settings: Settings
) -> None:
    path = _experiment(home, EXPERIMENT)
    data = _data(local("optimize", "--config", path, "--json"))
    stored = _config_json(settings, data["run_id"])
    assert stored["alpha"] == "probe" and stored["dataset"] == DATASET
    assert stored["objective"] == "total_return" and stored["min_trades"] == 0
    assert stored["split"]["test_frac"] == 0.4 and stored["constraint"] == "window > 1"
    assert stored["top_k_artifacts"] == 1
    assert stored["config"]["slippage_bps"] == 7.0
    assert stored["risk"]["max_gross_leverage"] == 0.5
    assert [c["window"] for c in stored["combinations"]] == [5, 10]

    over = _data(
        local(
            "optimize",
            "--config",
            path,
            "--objective",
            "cagr",
            "--min-trades",
            "3",
            "-g",
            "window=[7]",
            "--test-frac",
            "0.3",
            "--max-gross-leverage",
            "0.8",
            "--json",
        )
    )
    stored = _config_json(settings, over["run_id"])
    assert stored["objective"] == "cagr" and stored["min_trades"] == 3
    assert stored["split"]["test_frac"] == 0.3
    assert [c["window"] for c in stored["combinations"]] == [7]
    assert stored["risk"]["max_gross_leverage"] == 0.8
    assert stored["config"]["slippage_bps"] == 7.0


def test_the_experiment_file_rejects_an_unknown_key(local: Callable[..., Any], home: Path) -> None:
    path = _experiment(home, EXPERIMENT + "surprise: 1\n")
    out = local("optimize", "--config", path, "--json")
    assert out.exit_code == 1
    error = _error(out)
    assert error["code"] == "CONFIG_ERROR" and "surprise" in error["message"]


def test_the_experiment_file_is_loaded_safely(local: Callable[..., Any], home: Path) -> None:
    path = _experiment(home, "alpha: !!python/object/apply:os.system ['true']\n")
    out = local("optimize", "--config", path, "--json")
    assert out.exit_code == 1 and _error(out)["code"] == "CONFIG_ERROR"
    assert "cannot read the experiment file" in _error(out)["message"]


def test_json_config_keeps_its_meaning(vth: Callable[..., Any], settings: Settings) -> None:
    data = _data(vth(*OPT, "-g", "window=[5]", "--config", '{"slippage_bps": 9}', "--json"))
    assert _config_json(settings, data["run_id"])["config"]["slippage_bps"] == 9.0


# ---- 7. no_split is labelled "in-sample only" in text and JSON -------------------------------


def test_no_split_is_labelled_in_sample_only_in_text_and_json(
    vth: Callable[..., Any],
) -> None:
    args = (*OPT, "-g", "window=[5,10]", "--no-split")
    text = vth(*args)
    assert text.exit_code == 0, text.stdout + text.stderr
    assert "in-sample only" in text.stdout
    data = _data(vth(*args, "--json"))
    assert data["reused"] is True
    assert data["in_sample_only"] is True and data["label"] == "in-sample only"
    assert data["summary"]["label"] == "in-sample only"
    again = vth(*args)
    assert "reused run" in again.stderr and "in-sample only" in again.stdout
    split = _data(vth(*OPT, "-g", "window=[5,10]", "--json"))
    assert split["in_sample_only"] is False and split["label"] is None
    assert "in-sample" not in vth(*OPT, "-g", "window=[5,10]").stdout


# ---- 8. equity and trades of the top top_k_artifacts steps, both periods ---------------------


def test_top_k_artifacts_are_present(settings: Settings, store: Store) -> None:
    out = _optimize(settings, store, grid={"window": [3, 5, 10]}, top_k_artifacts=2)
    ranked = sorted(_steps(store, out["run_id"]), key=lambda s: s["rank"])
    expected = {backtest_service.params_hash(s["params"]) for s in ranked[:2]}
    stored = store.list_artifacts(out["run_id"])
    assert {a["params_hash"] for a in stored} == expected
    for tag in expected:
        kinds = {(a["variant"], a["artifact_type"]) for a in stored if a["params_hash"] == tag}
        assert kinds == {("train", "equity"), ("train", "trades"), ("test", "equity"),
                         ("test", "trades")}  # fmt: skip
        for variant in ("train", "test"):
            blob = store.get_artifact(out["run_id"], tag, variant, "equity")
            assert pl.read_parquet(io.BytesIO(blob)).height > 0
    assert all(a["format"] == "parquet+zstd" for a in stored)


def test_top_k_artifacts_defaults_to_5_and_no_split_stores_main(
    settings: Settings, store: Store, vth: Callable[..., Any]
) -> None:
    grid = {"window": [2, 3, 4, 5, 6, 7]}
    out = _optimize(settings, store, grid=grid, no_split=True)
    stored = store.list_artifacts(out["run_id"])
    assert len({a["params_hash"] for a in stored}) == 5
    assert {a["variant"] for a in stored} == {"main"}
    assert "--top-k-artifacts" in vth("optimize", "--help").stdout


def test_the_summary_names_the_best_params(settings: Settings, store: Store) -> None:
    out = _optimize(settings, store, grid={"window": [3, 5, 10]})
    best = next(s for s in _steps(store, out["run_id"]) if s["rank"] == 1)
    assert out["summary"]["best_params"] == best["params"]
    assert store.get_run(out["run_id"])["metrics"]["best_params"] == best["params"]


def test_trials_are_keyed_by_run_and_index_with_curves_on_the_kept_steps(
    settings: Settings, store: Store, vth: Callable[..., Any]
) -> None:
    grid = {"window": [2, 3, 4, 5, 6, 7, 8]}
    out = _optimize(settings, store, grid=grid)
    run_id = out["run_id"]
    shown = _data(vth("runs", "steps", run_id, "--page-size", "50", "--json"))["steps"]
    assert sorted(t["id"] for t in shown) == sorted(f"{run_id}#{i}" for i in range(7))
    curved = [t for t in shown if t["curve_run"] is not None]
    assert len(curved) == 5 and all(t["curve_run"] == run_id for t in curved)
    ranked = sorted(t["rank"] for t in curved)
    assert ranked == [1, 2, 3, 4, 5]
    show = _data(vth("runs", "show", run_id, "--page-size", "50", "--json"))
    assert {t["id"]: t["curve_run"] for t in show["steps"]["items"]} == {
        t["id"]: t["curve_run"] for t in shown
    }


# ---- 9. the full metric set of both periods --------------------------------------------------


def test_each_step_keeps_the_full_metric_set(settings: Settings, store: Store) -> None:
    out = _optimize(settings, store)
    for step in _steps(store, out["run_id"]):
        assert list(step["train_metrics"]) == METRICS
        assert list(step["test_metrics"]) == METRICS


# ---- 10. the pre-check runs on the first and on the best-ranked combination ------------------


@pytest.fixture
def checks(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The parameters of every real prefix-test call."""
    seen: list[dict[str, Any]] = []
    real = check_service.run_check

    def counted(settings: Settings, request: dict[str, Any]) -> Any:
        seen.append(dict(request.get("params") or {}))
        return real(settings, request)

    monkeypatch.setattr(check_service, "run_check", counted)
    return seen


def test_the_pre_check_runs_exactly_twice(
    settings: Settings, store: Store, checks: list[dict[str, Any]]
) -> None:
    # objective trades: window 0 never trades, so the first combination is not the best.
    out = _optimize(
        settings, store, grid={"window": [0, 3, 5, 10]}, objective="trades", min_trades=0
    )
    best = next(s for s in _steps(store, out["run_id"]) if s["rank"] == 1)
    assert best["params"] != {"window": 0}
    assert checks == [{"window": 0}, best["params"]]
    run = store.get_run(out["run_id"])
    assert [c["params"] for c in run["diagnostics"]["prechecks"]] == checks


def test_the_pre_check_runs_once_when_the_first_is_the_best(
    settings: Settings, store: Store, checks: list[dict[str, Any]]
) -> None:
    out = _optimize(settings, store, grid={"window": [5, 0]}, objective="trades", min_trades=0)
    best = next(s for s in _steps(store, out["run_id"]) if s["rank"] == 1)
    assert best["params"] == {"window": 5}
    assert checks == [{"window": 5}]


def test_the_pre_check_is_skipped_with_check_off(
    settings: Settings, store: Store, checks: list[dict[str, Any]]
) -> None:
    _optimize(settings, store, config={"check": False})
    assert checks == []


def test_a_failed_pre_check_fails_the_run_before_the_sweep(
    settings: Settings, store: Store, checks: list[dict[str, Any]]
) -> None:
    with pytest.raises(LookaheadBiasError, match="Look-ahead pre-check: FAIL"):
        _optimize(settings, store, alpha="peek", grid={"window": [1, 2]})
    assert checks == [{"window": 1}]
    total, runs = store.list_runs()
    assert total == 1 and runs[0]["state"] == "failed"
    assert "LookaheadBiasError" in runs[0]["error"]


def test_cli_a_failed_pre_check_exits_3(vth: Callable[..., Any]) -> None:
    out = vth("optimize", "-a", "peek", "-d", DATASET, "-g", "window=[1,2]", "--json")
    assert out.exit_code == 3, out.stdout + out.stderr


# ---- reuse and --rerun with the new inputs ---------------------------------------------------


def test_a_run_stored_by_the_old_runner_is_not_reused(settings: Settings, store: Store) -> None:
    first = _optimize(settings, store)
    fields = _config_json(settings, first["run_id"])
    old = {k: v for k, v in fields.items() if k not in ("runner", "top_k_artifacts")}
    old_hash, old_json = backtest_service.config_key(old)
    store.create_run("a" * 16, "optimization", _request(), config_hash=old_hash,
                     config_json=old_json)  # fmt: skip
    steps = [{"index": 0, "params": {"window": 5}, "train": 1.0, "test": 1.0, "trades": 20,
              "eligible": True, "rank": 1,
              "train_metrics": {"total_return": 0.1, "sharpe_ratio": 1.0, "max_drawdown": -0.1,
                                "trades": 20}}]  # fmt: skip
    store.finish_run("a" * 16, "succeeded", 1, metrics={"objective": "sharpe_ratio"},
                     series={"steps": steps})  # fmt: skip
    assert fields["runner"] != old.get("runner")
    again = optimize_service.run_optimization(settings, store, _request(), reuse=True)
    assert again["run_id"] in (first["run_id"],) and again["run_id"] != "a" * 16
    fresh = optimize_service.run_optimization(
        settings, store, _request(grid={"window": [6]}), reuse=True
    )
    assert "reused" not in fresh


NEW_INPUTS: dict[str, dict[str, Any]] = {
    "min_trades": {"min_trades": 3},
    "top_k_artifacts": {"top_k_artifacts": 1},
    "objective": {"objective": "max_drawdown"},
    "constraint": {"constraint": "window > 5"},
    "split": {"no_split": True},
}


@pytest.mark.parametrize("name", list(NEW_INPUTS))
def test_a_request_that_changes_what_is_stored_is_not_reused(
    name: str, settings: Settings, store: Store
) -> None:
    first = optimize_service.run_optimization(settings, store, _request(), reuse=True)
    second = optimize_service.run_optimization(
        settings, store, _request(**NEW_INPUTS[name]), reuse=True
    )
    assert "reused" not in second and second["run_id"] != first["run_id"]


def test_a_changed_experiment_file_value_is_not_reused(
    local: Callable[..., Any], home: Path
) -> None:
    path = _experiment(home, EXPERIMENT)
    first = _data(local("optimize", "--config", path, "--json"))
    same = _data(local("optimize", "--config", path, "--json"))
    assert same["reused"] is True and same["run_id"] == first["run_id"]
    _experiment(home, EXPERIMENT.replace("top_k_artifacts: 1", "top_k_artifacts: 2"))
    changed = _data(local("optimize", "--config", path, "--json"))
    assert "reused" not in changed and changed["run_id"] != first["run_id"]
    overridden = _data(local("optimize", "--config", path, "--top-k-artifacts", "1", "--json"))
    assert overridden["reused"] is True and overridden["run_id"] == first["run_id"]


def test_cli_reuse_notice_and_rerun_still_work(vth: Callable[..., Any]) -> None:
    args = (*OPT, "-g", "window=[5,10]")
    first = _data(vth(*args, "--json"))
    again = vth(*args)
    assert again.exit_code == 0 and f"reused run {first['run_id']}" in again.stderr
    reused = _data(vth(*args, "--json"))
    assert reused["reused"] is True and reused["steps"] == first["steps"]
    assert reused["alpha"] == "probe" and reused["summary"] == first["summary"]
    rerun = _data(vth(*args, "--rerun", "--json"))
    assert rerun["run_id"] != first["run_id"] and "reused" not in rerun


# ---- the experiment file: dates and value types ----------------------------------------------

BASE = f"""
alpha: probe
data: {DATASET}
min_trades: 0
grid:
  window: [5, 10]
"""


@pytest.mark.parametrize(
    ("line", "flags"),
    [
        ("test_start: 2024-01-12", ("--test-start", "2024-01-12")),
        ("test_start: 2024-01-12T05:00:00Z", ("--test-start", "2024-01-12T05:00:00Z")),
        ("test_start: 2024-01-12 05:00:00+00:00", ("--test-start", "2024-01-12 05:00:00+00:00")),
        ("start: 2024-01-02", ("--from", "2024-01-02")),
        ("end: 2024-01-16", ("--to", "2024-01-16")),
    ],
)
def test_an_unquoted_date_is_the_text_of_its_flag(
    line: str, flags: tuple[str, str], local: Callable[..., Any], home: Path, settings: Settings
) -> None:
    key, _, text = line.partition(": ")
    unquoted = _data(local("optimize", "--config", _experiment(home, BASE + line), "--json"))
    stored = _config_json(settings, unquoted["run_id"])
    if key == "test_start":
        assert stored["split"]["test_start"] == text
    elif key == "end":
        assert stored["to"] == "2024-01-17T00:00:00Z"  # the whole day, as an instant
    else:
        assert stored["config"]["start"] is not None
    quoted_file = _experiment(home, BASE + f'{key}: "{text}"')
    quoted = _data(local("optimize", "--config", quoted_file, "--json"))
    assert quoted["reused"] is True and quoted["run_id"] == unquoted["run_id"]
    by_flag = _data(local("optimize", "--config", _experiment(home, BASE), *flags, "--json"))
    assert by_flag["reused"] is True and by_flag["run_id"] == unquoted["run_id"]


def test_no_split_must_be_a_yaml_boolean(local: Callable[..., Any], home: Path) -> None:
    for text in ('"false"', "no_thanks", "0"):
        out = local("optimize", "--config", _experiment(home, BASE + f"no_split: {text}"), "--json")
        assert out.exit_code == 1, out.stdout
        error = _error(out)
        assert error["code"] == "CONFIG_ERROR" and "'no_split'" in error["message"]
    split = _data(
        local("optimize", "--config", _experiment(home, BASE + "no_split: false"), "--json")
    )
    assert split["in_sample_only"] is False
    whole = _data(
        local("optimize", "--config", _experiment(home, BASE + "no_split: true"), "--json")
    )
    assert whole["in_sample_only"] is True and whole["label"] == "in-sample only"


BAD_VALUES = [
    ("test_frac", "abc"),
    ("test_frac", "true"),
    ("max_combos", "abc"),
    ("max_combos", "2.5"),
    ("min_trades", "1.5"),
    ("min_trades", "true"),
    ("top_k_artifacts", '"3"'),
    ("test_start", "5"),
    ("test_start", "!!timestamp 2024-01-12"),
    ("start", "[2024-01-02]"),
    ("end", "true"),
    ("symbols", "5"),
    ("symbols", "{a: 1}"),
    ("symbols", "[BTCUSDT, 5]"),
    ("alpha", "5"),
    ("source", "[a]"),
    ("data", "{x: 1}"),
    ("profile", "7"),
    ("objective", "[sharpe_ratio]"),
    ("constraint", "5"),
    ("grid", "[1, 2]"),
    ("grid", "{window: {a: 1}}"),
    ("backtest", "[1]"),
    ("backtest", "{start: !!binary aGVsbG8=}"),
    ("risk", "5"),
]


@pytest.mark.parametrize(("key", "value"), BAD_VALUES)
def test_a_wrong_value_type_in_the_file_is_a_config_error_naming_the_key(
    key: str, value: str, local: Callable[..., Any], home: Path
) -> None:
    kept = [line for line in BASE.splitlines() if not line.startswith(f"{key}:")]
    if key == "grid":
        kept = [line for line in kept if not line.startswith("  window")]
    path = _experiment(home, "\n".join(kept) + f"\n{key}: {value}\n")
    out = local("optimize", "--config", path, "--json")
    assert out.exit_code == 1, out.stdout + out.stderr
    error = _error(out)
    assert error["code"] == "CONFIG_ERROR", error
    assert "--config" in error["message"] and f"'{key}'" in error["message"]


# ---- trials while the run runs (issue 902) ----------------------------------------------------


def _shared(settings: Settings, store: Store) -> Any:
    from vector_trading.cli import runner

    return runner.Shared(settings, store)


def _runs_steps(settings: Settings, store: Store, *argv: str) -> dict[str, Any]:
    """``vth runs steps`` through the gateway, which shares the store of the running sweep."""
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    out = runner.run_in_process(
        root_command(), ["runs", "steps", *argv], shared=_shared(settings, store)
    )
    assert out["ok"], out
    data: dict[str, Any] = out["data"]
    return data


def _table(settings: Settings, run_id: str) -> list[dict[str, Any]]:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM run_steps WHERE run_id=? ORDER BY idx", (run_id,)
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def test_each_trial_is_in_run_steps_as_it_ends(settings: Settings, store: Store) -> None:
    seen: list[list[tuple[int, Any, Any]]] = []
    states: list[str] = []

    def progress(stage: str, percent: float, label: str) -> None:
        if stage == "search":
            seen.append([(s["index"], s["rank"], s["error"]) for s in store.trials("o_live0001")])
            states.append(store.get_run("o_live0001")["state"])

    grid = {"window": [5, 13, 10, 20]}
    optimize_service.run_optimization(
        settings, store, _request(grid=grid), progress=progress, run_id="o_live0001"
    )
    boom = "AlphaError: alpha 'probe' raised RuntimeError: boom on window 13"
    assert seen == [
        [],
        [(0, None, None)],
        [(0, None, None), (1, None, boom)],
        [(0, None, None), (1, None, boom), (2, None, None)],
    ]
    assert states == ["running"] * 4
    ranked = {s["index"]: s["rank"] for s in _steps(store, "o_live0001")}
    assert {s["index"]: s["rank"] for s in store.trials("o_live0001")} == ranked


def test_a_trial_read_while_running_holds_the_step_of_the_series(
    settings: Settings, store: Store
) -> None:
    live: list[dict[str, Any]] = []

    def progress(stage: str, percent: float, label: str) -> None:
        if stage == "search" and label.startswith("3/"):
            live.extend(store.trials("o_live0002"))

    optimize_service.run_optimization(
        settings, store, _request(grid={"window": [5, 10, 20]}, objective="cagr"),
        progress=progress, run_id="o_live0002",
    )  # fmt: skip
    series = {s["index"]: s for s in _steps(store, "o_live0002")}
    assert [t["index"] for t in live] == [0, 1]
    for trial in live:
        step = series[trial["index"]]
        assert trial["params"] == step["params"]
        assert trial["train"] == step["train"] == step["train_metrics"]["cagr"]
        assert trial["test"] == step["test"]
        assert trial["train_metrics"] == step["train_metrics"]
        assert trial["test_metrics"] == step["test_metrics"]
        assert (trial["trades"], trial["eligible"]) == (step["trades"], step["eligible"])
        assert trial["rank"] is None


def test_runs_steps_on_a_running_run_gives_running_done_and_total(
    settings: Settings, store: Store
) -> None:
    answers: list[dict[str, Any]] = []

    def progress(stage: str, percent: float, label: str) -> None:
        if stage == "search" and label.startswith("3/"):
            answers.append(_runs_steps(settings, store, "o_live0003"))

    optimize_service.run_optimization(
        settings, store, _request(grid={"window": [5, 10, 20, 30]}), progress=progress,
        run_id="o_live0003",
    )  # fmt: skip
    (running,) = answers
    assert (running["running"], running["done"], running["total"]) == (True, 2, 4)
    assert [(s["index"], s["rank"]) for s in running["steps"]] == [(0, None), (1, None)]
    assert [s["id"] for s in running["steps"]] == ["o_live0003#0", "o_live0003#1"]
    ended = _runs_steps(settings, store, "o_live0003")
    assert (ended["running"], ended["done"], ended["total"]) == (False, 4, 4)
    assert sorted(s["rank"] for s in ended["steps"]) == [1, 2, 3, 4]


def test_runs_steps_of_a_run_before_its_first_trial_counts_the_grid(
    settings: Settings, store: Store
) -> None:
    answers: list[dict[str, Any]] = []

    def progress(stage: str, percent: float, label: str) -> None:
        if stage == "search" and label.startswith("1/"):
            answers.append(_runs_steps(settings, store, "o_live0004"))

    optimize_service.run_optimization(
        settings, store, _request(grid={"window": [5, 10, 20]}, constraint="window > 5"),
        progress=progress, run_id="o_live0004",
    )  # fmt: skip
    assert [(a["running"], a["done"], a["total"], a["steps"]) for a in answers] == [
        (True, 0, 2, [])
    ]


def test_writing_the_same_step_twice_keeps_one_row(settings: Settings, store: Store) -> None:
    store.create_run("o_twice001", "optimization", {"alpha": "probe"})
    step = {
        "index": 3, "params": {"window": 5}, "error": "RuntimeError: x", "train": None,
        "test": None, "train_metrics": None, "test_metrics": None, "trades": None,
        "eligible": False,
    }  # fmt: skip
    tag = backtest_service.params_hash(step["params"])
    row = optimize_service.step_row(step, tag, backtest_service.canonical_json(step["params"]), 1)
    store.add_step("o_twice001", row)
    store.add_step("o_twice001", {**row, "seconds": 2.0})
    store.add_step("o_twice001", {**row, "idx": 4})  # the same parameter set at another index
    assert [(r["idx"], r["seconds"]) for r in _table(settings, "o_twice001")] == [(3, 1.0)]


def test_a_step_of_a_run_that_is_not_running_is_not_written(
    settings: Settings, store: Store
) -> None:
    out = _optimize(settings, store)
    before = _table(settings, out["run_id"])
    step = dict(_steps(store, out["run_id"])[0], index=9, params={"window": 99})
    tag = backtest_service.params_hash(step["params"])
    store.add_step(
        out["run_id"],
        optimize_service.step_row(step, tag, backtest_service.canonical_json(step["params"]), 1),
    )
    assert _table(settings, out["run_id"]) == before


# ---- the callable constraint and OptimizeConfig (Spec 12 section 2.2, Spec 03 section 7) -----


def test_a_callable_constraint_keeps_the_combinations_it_answers_true_for(
    settings: Settings, store: Store
) -> None:
    seen: list[dict[str, Any]] = []

    def keep(params: dict[str, Any]) -> bool:
        seen.append(params)
        return bool(params["window"] != 10)

    out = optimize_service.run_optimization(
        settings,
        store,
        _request(grid={"window": [5, 10, 20]}, constraint="window > 4"),
        allow=keep,
    )
    assert sorted(s["params"]["window"] for s in _steps(store, out["run_id"])) == [5, 20]
    assert seen == [
        {"window": 5, "mode": "fast"},
        {"window": 10, "mode": "fast"},
        {"window": 20, "mode": "fast"},
    ]
    assert _config_json(settings, out["run_id"])["combinations"] == [
        {"window": 5},
        {"window": 20},
    ]
    assert store.get_run(out["run_id"])["request"]["constraint"] == "window > 4"


def test_a_callable_constraint_runs_after_the_text_one(settings: Settings) -> None:
    from vector_trading.services.backtest import resolve_alpha

    spec = resolve_alpha(settings, {"alpha": "probe"})
    seen: list[int] = []

    def keep(params: dict[str, Any]) -> bool:
        seen.append(params["window"])
        return True

    combos = optimize_service.expand_grid(spec, {"window": [5, 10, 20]}, "window >= 10", allow=keep)
    assert combos == [{"window": 10}, {"window": 20}]
    assert seen == [10, 20]
    with pytest.raises(ConfigError, match="removes every combination"):
        optimize_service.expand_grid(spec, {"window": [5, 10]}, allow=lambda params: False)


def test_optimize_config_round_trips_through_its_dict() -> None:
    from vector_trading.services.optimize_config import OptimizeConfig

    config = OptimizeConfig(
        grid={"window": (5, 10), "mode": "[fast,slow]"},
        constraint="window > 5",
        objective="cagr",
        walk_forward={"mode": "rolling", "window_bars": 120, "step_bars": 40},
    )
    data = config.to_dict()
    assert list(data) == [
        "grid",
        "constraint",
        "objective",
        "min_trades",
        "test_frac",
        "test_start",
        "no_split",
        "max_combos",
        "top_k_artifacts",
        "walk_forward",
    ]
    assert data["grid"] == {"window": [5, 10], "mode": "[fast,slow]"}
    assert (data["min_trades"], data["test_frac"], data["max_combos"]) == (10, 0.3, 5000)
    assert json.loads(json.dumps(data)) == data
    again = OptimizeConfig.from_dict(json.loads(json.dumps(data)))
    assert again == config
    assert hash(again) == hash(config)


def test_optimize_config_is_frozen() -> None:
    import dataclasses

    from vector_trading.services.optimize_config import OptimizeConfig

    grid = {"window": [5, 10]}
    config = OptimizeConfig(grid=grid)
    grid["window"].append(20)
    assert config.to_dict()["grid"] == {"window": [5, 10]}
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.objective = "cagr"  # type: ignore[misc]
    with pytest.raises(TypeError):
        config.grid["window"] = (1,)  # type: ignore[index]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"grid": {}, "colour": "red"}, "no key colour"),
        ({"objective": "cagr"}, "needs grid"),
        ({"grid": [1, 2]}, "grid must map"),
        ({"grid": {}, "constraint": 3}, "expression in text"),
        ({"grid": {}, "walk_forward": "rolling"}, "walk_forward must be a mapping"),
    ],
)
def test_optimize_config_refuses_what_it_cannot_hold(data: dict[str, Any], message: str) -> None:
    from vector_trading.services.optimize_config import OptimizeConfig

    with pytest.raises(ConfigError, match=message):
        OptimizeConfig.from_dict(data)
