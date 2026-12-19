"""Walk-forward optimization (Spec 12 section 3.2, issue 249).

The fold splitter, the options, the stability scores and the stitched curve are checked as pure
functions. The runner is checked on a generated panel: the folds and their bars, the chained
out-of-sample curve, the store, causality (no bar after a fold's training window, the embargo
included, changes that fold's choice, and no bar after a fold's test period changes its
out-of-sample points), ties, the ``combinations x folds`` cap, too few bars, cancellation, and a
run without walk-forward options keeping its result and stored identity.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import sqlite3
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading.cli.main import app
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.host import evaluate, registry
from vector_trading.server.app import create_app
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as opt
from vector_trading.services import profiles as profile_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

SCHEMA = Path(__file__).parents[2] / "vector_trading/cli/schemas/vt.optimize.v1.json"

ALPHA = """
from vector_trading import register_alpha, ta


def gate(x):
    # Not causal on purpose: every bar sees how many rows the panel it is given has, so a bar
    # added or removed after it moves the threshold of every earlier bar.
    return x * 0.0 + (0.3 + (len(x) % 5) / 10.0)


if "ts_gate" not in ta.CUSTOM:
    ta.register_ta("ts_gate")(gate)


@register_alpha(name="probe")
def probe(df, window: int = 10):
    return (ta.cs_rank(df["close"].pct_change(window)) >= 0.5) * 1.0


@register_alpha(name="flat")
def flat(df, window: int = 10):
    return (ta.cs_rank(df["close"].pct_change(5)) >= 0.5) * 1.0


@register_alpha(name="oracle")
def oracle(df, window: int = 10):
    return (ta.cs_rank(df["close"].pct_change(window)) >= ta.ts_gate(df["close"])) * 1.0
"""

DATASET = "wf_panel"
#: What the config hash of a run without walk-forward options is taken over, as before them.
SPLIT_KEYS = {
    "kind", "alpha", "source_sha", "dataset", "data_fingerprint", "profile_id", "profile",
    "config", "risk", "symbols", "to", "sectors", "engine_version", "grid", "combinations",
    "constraint",
    "split", "objective", "min_trades", "top_k_artifacts", "runner", "operators",
}  # fmt: skip
BARS = 300


# ---- pure functions --------------------------------------------------------------------------


def test_rolling_folds_follow_each_other_after_the_embargo() -> None:
    folds = opt.walk_forward_folds(100, "rolling", 30, 20, 5)
    assert folds == [
        {"train_start": 0, "train_end": 30, "test_start": 35, "test_end": 55},
        {"train_start": 20, "train_end": 50, "test_start": 55, "test_end": 75},
        {"train_start": 40, "train_end": 70, "test_start": 75, "test_end": 95},
    ]
    for before, after in itertools.pairwise(folds):
        assert before["test_end"] == after["test_start"], "no gap and no overlap"
    for fold in folds:
        assert fold["test_start"] - fold["train_end"] == 5
        assert fold["train_end"] - fold["train_start"] == 30


def test_expanding_folds_start_at_the_first_bar() -> None:
    folds = opt.walk_forward_folds(100, "expanding", 30, 20, 0)
    assert [f["train_start"] for f in folds] == [0, 0, 0]
    assert [(f["train_end"], f["test_start"], f["test_end"]) for f in folds] == [
        (30, 30, 50),
        (50, 50, 70),
        (70, 70, 90),
    ]


def test_exactly_one_fold_and_too_few_bars() -> None:
    assert len(opt.walk_forward_folds(45, "rolling", 20, 15, 10)) == 1
    with pytest.raises(ConfigError, match=r"needs at least .* = 45 bars, the range has 44"):
        opt.walk_forward_folds(44, "rolling", 20, 15, 10)


def test_options_are_checked() -> None:
    assert opt.walk_forward_options({}) is None
    assert opt.walk_forward_options({"walk_forward": None}) is None
    good = {"window_bars": 30, "step_bars": 10}
    assert opt.walk_forward_options({"walk_forward": good}) == {
        "mode": "rolling",
        "window_bars": 30,
        "step_bars": 10,
        "embargo_bars": 0,
    }
    bad: list[tuple[Any, str]] = [
        ("rolling", "must be a mapping"),
        ({**good, "test_bars": 5}, "unknown keys test_bars"),
        ({**good, "mode": "anchored"}, "mode 'anchored' is unknown"),
        ({"step_bars": 10}, "needs window_bars"),
        ({**good, "window_bars": 9}, "window_bars must be >= 10"),
        ({**good, "step_bars": 2}, "step_bars must be >= 10"),
        ({**good, "embargo_bars": -1}, "embargo_bars must be a whole number >= 0"),
        ({**good, "window_bars": True}, "window_bars must be a whole number"),
    ]
    for value, problem in bad:
        with pytest.raises(ConfigError, match=problem):
            opt.walk_forward_options({"walk_forward": value})
    with pytest.raises(ConfigError, match="no_split cannot be used together"):
        opt.walk_forward_options({"walk_forward": good, "no_split": True})
    with pytest.raises(ConfigError, match="test_start cannot be used together"):
        opt.walk_forward_options({"walk_forward": good, "test_start": "2024-01-02"})


def test_stability_scores() -> None:
    a, b = {"fast": 5, "slow": 20}, {"fast": 8, "slow": 20}
    out = opt.fold_stability([a, a, b, None, b], [[1.0, 2.0, 3.0]] * 5, ["fast", "slow"])
    # Consecutive pairs with a choice on both sides: (a, a), (a, b); (b, None), (None, b) skip.
    assert out["stability_score"] == pytest.approx(0.5)
    assert out["param_changes"] == {"fast": 1, "slow": 0}
    assert out["rank_stability"] == pytest.approx(1.0)
    reversed_ranks = opt.fold_stability([a, a], [[1.0, 2.0, 3.0], [3.0, 2.0, 1.0]], ["fast"])
    assert reversed_ranks["rank_stability"] == pytest.approx(-1.0)
    single = opt.fold_stability([a], [[1.0, 2.0, 3.0]], ["fast"])
    assert single["stability_score"] is None and single["rank_stability"] is None
    ineligible = opt.fold_stability([a, a], [[None, 2.0, 3.0], [1.0, None, 3.0]], ["fast"])
    assert ineligible["rank_stability"] is None, "fewer than 3 common eligible steps"


def test_stitched_drawdown_runs_over_the_whole_curve() -> None:
    first = {"datetime": ["t1", "t2"], "equity": [100.0, 120.0], "drawdown": [0.0, 0.0]}
    second = {"datetime": ["t3", "t4"], "equity": [90.0, 130.0], "drawdown": [0.0, 0.0]}
    out = opt.stitch_equity([first, second])
    assert out["datetime"] == ["t1", "t2", "t3", "t4"]
    assert out["drawdown"] == pytest.approx([0.0, 0.0, -0.25, 0.0])


# ---- runner ----------------------------------------------------------------------------------


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    registry.clear()
    clear_custom()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "probe.py").write_text(ALPHA)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, DATASET, symbols=4, bars_per_symbol=BARS)
    yield tmp_path
    registry.clear()
    clear_custom()


@pytest.fixture
def settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


@pytest.fixture
def store(settings: Settings) -> Iterator[Store]:
    opened = Store(settings.db_path)
    yield opened
    opened.close()


WALK = {"mode": "rolling", "window_bars": 80, "step_bars": 50, "embargo_bars": 5}


def _request(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "alpha": "probe",
        "dataset": DATASET,
        "grid": {"window": [3, 5, 10]},
        "min_trades": 0,
        "objective": "total_return",  # Sharpe is undefined on windows this short
        "walk_forward": dict(WALK),
    }
    base.update(changes)
    return base


def _times(settings: Settings, dataset: str = DATASET) -> list[str]:
    frame = pl.read_parquet(settings.data_dir / f"{dataset}.parquet")
    stamps = sorted(set(frame["datetime"].to_list()))
    return [t.strftime("%Y-%m-%dT%H:%M:%SZ") for t in stamps]


@pytest.mark.integration
def test_walk_forward_run_stores_folds_curve_and_steps(settings: Settings, store: Store) -> None:
    out = opt.run_optimization(settings, store, _request())
    walked = out["summary"]["walk_forward"]
    times = _times(settings)
    folds = walked["folds"]
    # 300 bars: train 80, embargo 5, test 50 -> folds test from 85, 135, 185, 235 (ends 285).
    assert len(folds) == 4
    assert walked["evaluations"] == 3 * 4
    assert walked["unused_bars"] == 15
    for number, fold in enumerate(folds):
        train_end = 80 + 50 * number
        assert fold["train_start"] == times[train_end - 80]
        assert fold["train_end"] == times[train_end - 1]
        assert fold["test_start"] == times[train_end + 5], "5 embargo bars are skipped"
        assert fold["test_end"] == times[train_end + 5 + 49]
        assert fold["params"] in ({"window": 3}, {"window": 5}, {"window": 10})
    for before, after in itertools.pairwise(folds):
        assert after["start_equity"] == pytest.approx(before["end_equity"]), "chained cash"
    assert out["best_params"] == folds[-1]["params"], "the last window's choice"
    assert out["summary"]["split_time"] == folds[0]["test_start"]

    run = store.get_run(out["run_id"])
    assert run["state"] == "succeeded" and run["metrics"]["walk_forward"]["folds"] == folds
    equity = store.get_series(out["run_id"], "equity")
    assert equity is not None
    assert equity["datetime"][0] == folds[0]["test_start"]
    assert equity["datetime"][-1] == folds[-1]["test_end"]
    assert len(equity["datetime"]) == walked["oos_bars"] == 200
    before = [t for t in times if t < folds[0]["test_start"]]
    assert not set(before) & set(equity["datetime"]), "no first training or embargo bar"
    assert equity["equity"][-1] == pytest.approx(folds[-1]["end_equity"])
    assert min(equity["drawdown"]) == pytest.approx(walked["oos_max_drawdown"])
    assert store.get_series(out["run_id"], "trades") is not None
    steps = store.get_series(out["run_id"], "steps")
    assert steps is not None and [s["rank"] for s in steps] == [1, 2, 3]
    assert steps[0]["params"] == out["best_params"]
    assert all(s["test"] is None for s in steps)


@pytest.mark.integration
def test_expanding_mode_trains_from_the_first_bar(settings: Settings, store: Store) -> None:
    walk = {**WALK, "mode": "expanding"}
    out = opt.run_optimization(settings, store, _request(walk_forward=walk))
    folds = out["summary"]["walk_forward"]["folds"]
    first = _times(settings)[0]
    assert {f["train_start"] for f in folds} == {first}
    assert [f["train_bars"] for f in folds] == [80, 130, 180, 230]


def _edited(settings: Settings, name: str, after: str) -> str:
    """A copy of the panel with every bar after ``after`` changed and the last 23 bars gone."""
    frame = pl.read_parquet(settings.data_dir / f"{DATASET}.parquet")
    last = sorted(set(frame["datetime"].to_list()))[-23]
    frame = frame.filter(pl.col("datetime") < last)
    cut = pl.lit(after).str.to_datetime("%Y-%m-%dT%H:%M:%SZ", time_zone="UTC")
    later = pl.col("datetime") > cut
    columns = ("open", "high", "low", "close")
    frame = frame.with_columns(
        [
            pl.when(later)
            .then(pl.col(c) * (3.0 - pl.col(c).rank().over("symbol") % 2))
            .otherwise(pl.col(c))
            for c in columns
        ]
    )
    frame = frame.with_columns(
        pl.max_horizontal(*columns).alias("high"), pl.min_horizontal(*columns).alias("low")
    )
    data_service.write_parquet_atomic(frame, settings.data_dir / f"{name}.parquet")
    return name


@pytest.mark.integration
def test_no_later_bar_changes_a_folds_choice_or_earlier_oos_points(
    settings: Settings, store: Store
) -> None:
    """The ``oracle`` alpha reads the length of the panel it is given, so a bar after a fold's
    training window would change its training objective if it reached the panel."""
    request = _request(alpha="oracle", grid={"window": [3, 5, 10, 20]}, config={"check": False})
    base = opt.run_optimization(settings, store, request)
    folds = base["summary"]["walk_forward"]["folds"]
    # Change every bar after the second fold's training window: its embargo, its test period
    # and every later fold.
    edited = _edited(settings, "wf_edited", folds[1]["train_end"])
    other = opt.run_optimization(settings, store, {**request, "dataset": edited})
    changed = other["summary"]["walk_forward"]["folds"]
    for fold in (0, 1):
        for key in ("params", "train", "eligible", "train_start", "train_end"):
            assert changed[fold][key] == folds[fold][key], (fold, key)
    assert len(changed) == 3, "the dropped bars took the last fold"
    assert any(changed[f]["test_metrics"] != folds[f]["test_metrics"] for f in (1, 2)), (
        "the edit reached the later folds"
    )
    first, again = (store.get_series(r["run_id"], "equity") for r in (base, other))
    assert first is not None and again is not None
    cut = folds[1]["train_end"]
    keep = [i for i, t in enumerate(first["datetime"]) if t <= cut]
    assert len(keep) > 40, "most of the first test fold is before the edit"
    assert [first["equity"][i] for i in keep] == [again["equity"][i] for i in keep]
    assert first["equity"][len(keep)] != again["equity"][len(keep)], "the edit is visible after"


@pytest.mark.integration
def test_the_oracle_would_see_the_edit_on_a_whole_panel(settings: Settings, store: Store) -> None:
    """The control of the test above: evaluated on the whole panel, the edit does change the
    training objective of the second fold's window, so the cut is what keeps it out."""
    base = opt.run_optimization(
        settings,
        store,
        _request(alpha="oracle", grid={"window": [3]}, config={"check": False}),
    )
    fold = base["summary"]["walk_forward"]["folds"][1]
    edited = _edited(settings, "wf_edited", fold["train_end"])
    spec = backtest_service.resolve_alpha(settings, {"alpha": "oracle"})
    profile = profile_service.get_profile(settings, "binance_spot")
    config = _core.BacktestConfig.from_dict(
        {"start": fold["train_start"], "end": fold["train_end"], "check": False}
    )
    totals = []
    for dataset in (DATASET, edited):
        panel = data_service.to_panel(data_service.read_frame(settings, dataset, None, None, None))
        weights = evaluate(spec, panel, {"window": 3})
        totals.append(_core.simulate(panel, weights, profile, config=config).metrics)
    assert totals[0]["total_return"] != totals[1]["total_return"]


@pytest.mark.integration
def test_ties_pick_the_lowest_step_index(settings: Settings, store: Store) -> None:
    """``flat`` ignores its parameter, so every combination ties in every fold."""
    out = opt.run_optimization(
        settings, store, _request(alpha="flat", grid={"window": [30, 10, 20]})
    )
    walked = out["summary"]["walk_forward"]
    assert [f["params"] for f in walked["folds"]] == [{"window": 30}] * 4
    assert [f["index"] for f in walked["folds"]] == [0] * 4
    assert walked["stability_score"] == 1.0
    assert walked["param_changes"] == {"window": 0}
    assert out["best_params"] == {"window": 30}


@pytest.mark.integration
def test_a_fold_without_an_eligible_step_holds_no_position(
    settings: Settings, store: Store
) -> None:
    out = opt.run_optimization(settings, store, _request(min_trades=10**9))
    folds = out["summary"]["walk_forward"]["folds"]
    assert all(f["params"] is None and f["test"] is None for f in folds)
    assert all(f["end_equity"] == pytest.approx(f["start_equity"]) for f in folds)
    assert out["best_params"] is None


@pytest.mark.integration
def test_combinations_times_folds_is_capped(settings: Settings, store: Store) -> None:
    request = _request(grid={"window": [3, 5, 10]}, max_combos=11)
    with pytest.raises(ConfigError, match="3 combinations on 4 folds, 12 evaluations"):
        opt.run_optimization(settings, store, request)
    total, failed = store.list_runs(state="failed")
    assert total == 1 and store.get_series(failed[0]["id"], "steps") is None
    assert opt.run_optimization(settings, store, {**request, "max_combos": 12})["run_id"]


@pytest.mark.integration
def test_too_few_bars_fails_the_run(settings: Settings, store: Store) -> None:
    walk = {"window_bars": 250, "step_bars": 50, "embargo_bars": 1}
    with pytest.raises(ConfigError, match="= 301 bars, the range has 300"):
        opt.run_optimization(settings, store, _request(walk_forward=walk))


@pytest.mark.integration
def test_cancel_between_folds_stores_a_cancelled_run(settings: Settings, store: Store) -> None:
    token = _core.CancelToken()
    seen: list[str] = []

    def progress(stage: str, percent: float, label: str) -> None:
        seen.append(label)
        if label.startswith("fold 2/"):
            token.cancel()

    with pytest.raises(CancelledError):
        opt.run_optimization(settings, store, _request(), cancel=token, progress=progress)
    total, runs = store.list_runs(state="cancelled")
    assert total == 1 and store.get_series(runs[0]["id"], "equity") is None
    assert not any(label.startswith("fold 3/") for label in seen)


@pytest.mark.integration
def test_jobs_do_not_change_the_result(settings: Settings, store: Store) -> None:
    one = opt.run_optimization(settings, store, _request())
    four = opt.run_optimization(settings, store, _request(), jobs=4)
    assert one["summary"] == four["summary"]


@pytest.mark.integration
def test_a_run_without_walk_forward_keeps_its_identity(settings: Settings, store: Store) -> None:
    """The config hash of a split run is the one it had before walk-forward existed."""
    request = _request()
    del request["walk_forward"]
    out = opt.run_optimization(settings, store, request)
    run = store.get_run(out["run_id"])
    assert "walk_forward" not in run["metrics"]
    assert "walk_forward" not in run["request"]
    with sqlite3.connect(settings.db_path) as db:
        (text,) = db.execute(
            "SELECT config_json FROM runs WHERE id = ?", (out["run_id"],)
        ).fetchone()
    config = json.loads(text)
    assert set(config) == SPLIT_KEYS
    assert run["config_hash"] == hashlib.sha256(text.encode()).hexdigest()
    assert config["runner"] == opt.RUNNER == 3
    assert store.get_series(out["run_id"], "equity") is None
    again = opt.run_optimization(settings, store, request, reuse=True)
    assert again.get("reused") and again["run_id"] == out["run_id"]
    walked = opt.run_optimization(settings, store, _request(), reuse=True)
    assert not walked.get("reused"), "a walk-forward run is a different run"


@pytest.mark.integration
def test_cli_walk_forward_json_and_text(home: Path) -> None:
    runner = CliRunner()
    args = [
        "optimize", "-a", "probe", "-d", DATASET, "-g", "window=[3,5]", "--min-trades", "0",
        "--walk-forward", "expanding", "--window-bars", "80", "--step-bars", "50",
        "--embargo-bars", "5", "--home", str(home),
    ]  # fmt: skip
    out = runner.invoke(app, [*args, "--json"])
    assert out.exit_code == 0, out.stdout + out.stderr
    envelope = json.loads(out.stdout)
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(envelope)
    walked = envelope["data"]["summary"]["walk_forward"]
    assert walked["mode"] == "expanding" and len(walked["folds"]) == 4
    text = runner.invoke(app, [*args, "--rerun"])
    assert text.exit_code == 0, text.stdout + text.stderr
    assert "Walk-forward folds" in text.stdout and "walk-forward expanding, 4 folds" in text.stdout
    lonely = runner.invoke(app, [*args[:9], "--window-bars", "80", "--home", str(home)])
    assert lonely.exit_code != 0
    assert "need --walk-forward" in lonely.stdout + lonely.stderr


def _wait(client: TestClient, job_id: str) -> dict[str, Any]:
    end = time.monotonic() + 60
    while time.monotonic() < end:
        job: dict[str, Any] = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["state"] in ("succeeded", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


@pytest.mark.integration
def test_api_stores_walk_forward_only_when_given(home: Path, settings: Settings) -> None:
    body = {
        "alpha": "probe",
        "dataset": DATASET,
        "grid": {"window": [3, 5]},
        "objective": "total_return",
    }
    with TestClient(create_app(settings, web_dist=home / "no_ui")) as client:
        plain = client.post("/api/v1/optimizations", json=body).json()
        walked = client.post("/api/v1/optimizations", json={**body, "walk_forward": WALK}).json()
        bad = client.post(
            "/api/v1/optimizations", json={**body, "walk_forward": {**WALK, "window_bars": 5}}
        )
        assert bad.status_code == 422
        for started in (plain, walked):
            assert _wait(client, started["job_id"])["state"] == "succeeded"
        split = client.get(f"/api/v1/optimizations/{plain['run_id']}").json()
        assert "walk_forward" not in split["request"]
        assert "walk_forward" not in split["metrics"]
        run = client.get(f"/api/v1/optimizations/{walked['run_id']}").json()
        assert run["request"]["walk_forward"] == WALK
        assert len(run["metrics"]["walk_forward"]["folds"]) == 4
        job = _wait(client, walked["job_id"])
        assert job["result"]["summary"]["folds"] == 4
        steps = client.get(f"/api/v1/optimizations/{walked['run_id']}/results").json()
        assert steps["total"] == 2 and steps["steps"][0]["rank"] == 1


def _spy_prechecks(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, str | None]]:
    """Record ``(params, last bar of the panel)`` of every pre-check; the real one still runs.
    The last bar is ``None`` when the pre-check reads the run's whole window itself."""
    from vector_trading.services import check as check_service

    real = check_service.precheck
    seen: list[tuple[Any, str | None]] = []

    def spy(*args: Any, **kwargs: Any) -> Any:
        names = ("settings", "request", "config", "panel", "fingerprint", "cancel", "keep")
        given = {**dict(zip(names, args, strict=False)), **kwargs}
        panel = given.get("panel")
        last = None
        if panel is not None:
            last = max(panel["datetime"].to_list()).strftime("%Y-%m-%dT%H:%M:%SZ")
        seen.append((given["request"].get("params"), last))
        return real(*args, **kwargs)

    monkeypatch.setattr(check_service, "precheck", spy)
    return seen


@pytest.mark.integration
def test_every_fold_s_choice_is_prechecked_on_its_own_test_fold(
    settings: Settings, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _spy_prechecks(monkeypatch)
    out = opt.run_optimization(settings, store, _request(grid={"window": [3, 5, 10, 20]}))
    folds = out["summary"]["walk_forward"]["folds"]
    assert len({json.dumps(f["params"]) for f in folds}) > 1, "the folds choose different sets"

    assert seen[0] == ({"window": 3}, None), "the first combination, on the whole window"
    assert seen[1:] == [(f["params"], f["test_end"]) for f in folds]
    run = store.get_run(out["run_id"])
    prechecks = run["diagnostics"]["prechecks"]
    assert [(c.get("fold"), c["index"], c["params"]) for c in prechecks] == [
        (None, 0, {"window": 3}),
        *[(f["fold"], f["index"], f["params"]) for f in folds],
    ]
    assert all(c["bars"] for c in prechecks)


@pytest.mark.integration
def test_a_fold_without_a_choice_or_a_run_without_the_check_prechecks_no_fold(
    settings: Settings, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _spy_prechecks(monkeypatch)
    opt.run_optimization(settings, store, _request(min_trades=10**9))
    assert seen == [({"window": 3}, None)]
    seen.clear()
    out = opt.run_optimization(settings, store, _request(config={"check": False}))
    assert seen == []
    assert store.get_run(out["run_id"])["diagnostics"]["prechecks"] == []
