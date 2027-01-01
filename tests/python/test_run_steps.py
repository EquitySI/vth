"""Optimization steps in the ``run_steps`` table (Spec 12 section 5.3).

A sweep writes one ``run_steps`` row per combination in the transaction of its end update, next to
the ``steps`` series that today's readers read. Covered: the columns and values of a real sweep on
a temporary database, a failed combination, a split and an unsplit run, ``jobs`` 1 and 4, a
cancelled, an interrupted and a refused run, a failure while writing, non-finite numbers, the
upgrade of a version 1 file and a version 2 file written before this change, and every reader of
the stored steps on old and new runs.
"""

from __future__ import annotations

import json
import math
import sqlite3
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading.cli import metrics_line
from vector_trading.cli.main import app
from vector_trading.errors import CancelledError, LookaheadBiasError, StoreError
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services import store as store_module
from vector_trading.services import store_recover
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import STEP_METRICS, STEP_TEST_METRICS, Store
from vector_trading.ta import clear_custom

pytestmark = pytest.mark.integration

ALPHA = """
from vector_trading import register_alpha, ta


@register_alpha(name="probe")
def probe(df, window: int = 10, mode: str = "fast"):
    if window == 13:
        raise RuntimeError("boom on window 13")
    ranks = ta.cs_rank(df["close"].pct_change(window))
    return (ranks >= 0.5) * 1.0


def row_count(x):
    return x * 0.0 + float(len(x))


if "ts_row_count" not in ta.CUSTOM:
    ta.register_ta("ts_row_count")(row_count)


@register_alpha(name="peek")
def peek(df, window: int = 1):
    return ta.ts_row_count(df["close"]) * float(window)


SEEN = set()


@register_alpha(name="once")
def once(df, window: int = 5):
    # Fails the first time it sees window 7 only: two copies of one parameter set differ.
    if window == 7 and window not in SEEN:
        SEEN.add(window)
        raise RuntimeError("first call of window 7")
    ranks = ta.cs_rank(df["close"].pct_change(window))
    return (ranks >= 0.5) * 1.0
"""

#: 400 hourly bars: the training period has fewer than 20 daily returns, so the ratio metrics are
#: null (Spec 10 section 5) and every objective is null.
DATASET = "steps_panel"
#: 400 daily bars: long enough for the ratio metrics.
DAILY = "steps_daily"
RATIOS = ("sharpe_ratio", "sortino_ratio", "calmar_ratio")
GRID = {"window": [5, 13, 10, 20]}
HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}

#: A step as the code before version 2 stored it: only in the ``steps`` series.
OLD_STEPS = [
    {
        "index": 0, "params": {"window": 5}, "train": 1.5, "test": 0.5,
        "train_metrics": {"sharpe_ratio": 1.5, "trades": 40},
        "test_metrics": {"sharpe_ratio": 0.5, "trades": 12},
        "trades": 40, "eligible": True, "rank": 1,
    },
    {
        "index": 1, "params": {"window": 10}, "train": 0.7, "test": 0.9,
        "train_metrics": {"sharpe_ratio": 0.7, "trades": 30},
        "test_metrics": {"sharpe_ratio": 0.9, "trades": 9},
        "trades": 30, "eligible": True, "rank": 2,
    },
]  # fmt: skip


def _settings(home: Path, max_jobs: int = 4) -> Settings:
    return load_settings({"VT_HOME": str(home), "VT_MAX_JOBS": str(max_jobs)}).ensure()


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    registry.clear()
    clear_custom()
    (tmp_path / "alphas").mkdir()
    (tmp_path / "alphas" / "probe.py").write_text(ALPHA)
    data_service.generate_sample(_settings(tmp_path), DATASET, symbols=4, bars_per_symbol=400)
    data_service.generate_sample(
        _settings(tmp_path), DAILY, symbols=4, bars_per_symbol=400, interval="1d"
    )
    yield tmp_path
    registry.clear()


@pytest.fixture
def settings(home: Path) -> Settings:
    return _settings(home)


@pytest.fixture
def store(settings: Settings) -> Iterator[Store]:
    opened = Store(settings.db_path)
    yield opened
    opened.close()


def _request(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"alpha": "probe", "dataset": DATASET, "grid": GRID, "min_trades": 1}
    base.update(changes)
    return base


def _query(path: Path, sql: str, *args: Any) -> list[dict[str, Any]]:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def _rows(path: Path, run_id: str) -> list[dict[str, Any]]:
    return _query(path, "SELECT * FROM run_steps WHERE run_id=? ORDER BY idx", run_id)


def _series(store: Store, run_id: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = store.get_series(run_id, "steps") or []
    return steps


def _finite(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _assert_rows_match_series(rows: list[dict[str, Any]], steps: list[dict[str, Any]]) -> None:
    """Each ``run_steps`` row holds what the ``steps`` series holds for that step."""
    by_index = {s["index"]: s for s in steps}
    assert [r["idx"] for r in rows] == sorted(by_index)
    for row in rows:
        step = by_index[row["idx"]]
        params = backtest_service.canonical_json(step["params"])
        assert row["params_json"] == params
        assert row["params_hash"] == backtest_service.params_hash(step["params"])
        assert row["rank"] == step["rank"]
        assert row["error"] == step["error"]
        assert row["eligible"] == int(step["eligible"])
        assert isinstance(row["seconds"], float) and row["seconds"] >= 0
        train = step["train_metrics"] or {}
        test = step["test_metrics"]
        for name in STEP_METRICS:
            assert row[name] == _finite(train.get(name)), name
        for name in STEP_TEST_METRICS:
            assert row[f"test_{name}"] == _finite((test or {}).get(name)), name
        assert json.loads(row["metrics_json"]) == {k: _finite(v) for k, v in train.items()}
        if test is None:
            assert row["test_metrics_json"] is None
        else:
            assert json.loads(row["test_metrics_json"]) == {k: _finite(v) for k, v in test.items()}


# ---- a real sweep ----------------------------------------------------------------------------


def test_a_split_sweep_writes_one_row_per_step(settings: Settings, store: Store) -> None:
    result = optimize_service.run_optimization(settings, store, _request(), run_id="o_split001")
    rows = _rows(settings.db_path, result["run_id"])
    steps = _series(store, result["run_id"])
    assert len(rows) == len(GRID["window"]) == len(steps)
    _assert_rows_match_series(rows, steps)
    failed = [r for r in rows if r["error"] is not None]
    assert [json.loads(r["params_json"]) for r in failed] == [{"window": 13}]
    assert failed[0]["error"].endswith("RuntimeError: boom on window 13")
    assert failed[0]["rank"] is None and failed[0]["eligible"] == 0
    assert failed[0]["metrics_json"] == "{}" and failed[0]["test_metrics_json"] is None
    assert all(failed[0][m] is None for m in STEP_METRICS)
    ok = [r for r in rows if r["error"] is None]
    # The hourly panel is too short for ratios: each is null, so each objective is null, every
    # step is ineligible and the steps rank by index (Spec 10 section 5, Spec 12 section 4).
    assert [(r["idx"], r["rank"], r["eligible"]) for r in ok] == [(0, 1, 0), (2, 2, 0), (3, 3, 0)]
    for row in ok:
        assert [row[m] for m in RATIOS] == [None, None, None]
        assert [row[f"test_{m}"] for m in ("sharpe_ratio",)] == [None]
        train, test = json.loads(row["metrics_json"]), json.loads(row["test_metrics_json"])
        assert [train[m] for m in RATIOS] == [None, None, None]
        assert test["sharpe_ratio"] is None
        assert row["trades"] == train["trades"] > 0
        assert row["test_trades"] == test["trades"] > 0
        assert row["cagr"] == train["cagr"] and isinstance(row["cagr"], float)
        assert row["test_cagr"] == test["cagr"] and isinstance(row["test_cagr"], float)


def test_a_daily_sweep_stores_its_ratio_metrics(settings: Settings, store: Store) -> None:
    result = optimize_service.run_optimization(
        settings, store, _request(dataset=DAILY), run_id="o_daily001"
    )
    rows = _rows(settings.db_path, result["run_id"])
    _assert_rows_match_series(rows, _series(store, result["run_id"]))
    ok = [r for r in rows if r["error"] is None]
    assert len(ok) == 3
    for row in ok:
        train = json.loads(row["metrics_json"])
        assert row["sharpe_ratio"] == train["sharpe_ratio"]
        assert isinstance(row["sharpe_ratio"], float) and math.isfinite(row["sharpe_ratio"])
        assert isinstance(row["test_sharpe_ratio"], float)
        assert row["eligible"] == 1
    by_sharpe = sorted(ok, key=lambda r: (-r["sharpe_ratio"], r["idx"]))
    assert [r["rank"] for r in by_sharpe] == [1, 2, 3]


def test_an_unsplit_sweep_leaves_the_test_columns_null(settings: Settings, store: Store) -> None:
    result = optimize_service.run_optimization(settings, store, _request(no_split=True))
    rows = _rows(settings.db_path, result["run_id"])
    _assert_rows_match_series(rows, _series(store, result["run_id"]))
    test_columns = [f"test_{m}" for m in STEP_TEST_METRICS] + ["test_metrics_json"]
    assert all(row[c] is None for row in rows for c in test_columns)
    assert all(json.loads(r["metrics_json"]) for r in rows if r["error"] is None)


def test_jobs_one_and_four_store_the_same_rows(settings: Settings, store: Store) -> None:
    grid = {"window": [5, 13, 10, 20, 30, 40]}
    stored = []
    for jobs, run_id in ((1, "o_jobs0001"), (4, "o_jobs0004")):
        optimize_service.run_optimization(
            settings, store, _request(grid=grid), run_id=run_id, jobs=jobs
        )
        rows = _rows(settings.db_path, run_id)
        stored.append(
            [{k: v for k, v in r.items() if k not in ("run_id", "seconds")} for r in rows]
        )
    assert len(stored[0]) == 6
    assert stored[0] == stored[1]


def test_the_command_line_sweep_stores_rows_that_readers_show(home: Path) -> None:
    runner = CliRunner()
    args = ["optimize", "--alpha", "probe", "-d", DATASET, "-g", "window=[5,13,10]",
            "--min-trades", "1", "--home", str(home), "--json"]  # fmt: skip
    out = runner.invoke(app, args, env={"VT_MAX_JOBS": "4"})
    assert out.exit_code == 0, out.output
    run_id = json.loads(out.stdout)["data"]["run_id"]
    settings = _settings(home)
    assert len(_rows(settings.db_path, run_id)) == 3
    shown = runner.invoke(app, ["runs", "steps", run_id, "--home", str(home), "--json"])
    assert shown.exit_code == 0, shown.output
    assert len(json.loads(shown.stdout)["data"]["steps"]) == 3


# ---- a grid that repeats a parameter set (decision on issue 439: first occurrence) ---------

REPEATED = {"window": [5, 13, 10, 5, 13, 20]}


@pytest.mark.parametrize("no_split", [False, True], ids=["split", "no_split"])
def test_a_repeated_parameter_set_stores_its_first_occurrence(
    settings: Settings, store: Store, no_split: bool
) -> None:
    stored = []
    for jobs in (1, 4):
        run_id = f"o_rep{int(no_split)}{jobs:04d}"
        optimize_service.run_optimization(
            settings, store, _request(grid=REPEATED, no_split=no_split), run_id=run_id, jobs=jobs
        )
        steps = _series(store, run_id)
        rows = _rows(settings.db_path, run_id)
        assert [s["index"] for s in sorted(steps, key=lambda s: s["index"])] == [0, 1, 2, 3, 4, 5]
        assert [(s["index"], s["rank"]) for s in steps] == [
            (0, 1), (2, 2), (3, 3), (5, 4), (1, None), (4, None)
        ]  # fmt: skip
        firsts = [s for s in steps if s["index"] in (0, 1, 2, 5)]
        _assert_rows_match_series(rows, firsts)
        assert [(r["idx"], r["rank"], json.loads(r["params_json"])) for r in rows] == [
            (0, 1, {"window": 5}),
            (1, None, {"window": 13}),
            (2, 2, {"window": 10}),
            (5, 4, {"window": 20}),
        ]
        assert rows[1]["error"].endswith("RuntimeError: boom on window 13")
        hashes = {r["params_hash"] for r in rows}
        assert {a["params_hash"] for a in store.list_artifacts(run_id)} == hashes - {
            rows[1]["params_hash"]
        }
        stored.append(
            [{k: v for k, v in r.items() if k not in ("run_id", "seconds")} for r in rows]
        )
    assert stored[0] == stored[1]


def test_copies_of_one_parameter_set_that_differ_store_the_first_as_it_ran(
    settings: Settings, store: Store
) -> None:
    request = _request(alpha="once", grid={"window": [7, 5, 7]}, config={"check": False})
    optimize_service.run_optimization(settings, store, request, run_id="o_once0001")
    steps = sorted(_series(store, "o_once0001"), key=lambda s: s["index"])
    assert steps[0]["error"].endswith("RuntimeError: first call of window 7")
    assert steps[2]["error"] is None and steps[2]["rank"] == 2
    rows = _rows(settings.db_path, "o_once0001")
    assert [(r["idx"], r["rank"]) for r in rows] == [(0, None), (1, 1)]
    _assert_rows_match_series(rows, steps[:2])
    # The artifacts of window 7 are those of step 2, the copy that ran: they are keyed by the
    # parameter set, not by the step.
    seven = backtest_service.params_hash({"window": 7})
    assert seven in {a["params_hash"] for a in store.list_artifacts("o_once0001")}


# ---- runs that end without steps -------------------------------------------------------------


def test_a_cancelled_sweep_stores_no_rows(settings: Settings, store: Store) -> None:
    token = _core.CancelToken()

    def progress(stage: str, percent: float, label: str) -> None:
        if stage == "search" and label.startswith("3/"):
            token.cancel()

    with pytest.raises(CancelledError):
        optimize_service.run_optimization(
            settings, store, _request(grid={"window": [5, 10, 20, 30, 40]}), cancel=token,
            progress=progress, run_id="o_cancel01", jobs=2,
        )  # fmt: skip
    run = store.get_run("o_cancel01")
    assert run["state"] == "cancelled"
    assert _rows(settings.db_path, "o_cancel01") == []
    assert store.get_series("o_cancel01", "steps") is None


def test_an_interrupted_sweep_is_failed_once_its_store_is_closed_without_rows(
    settings: Settings, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    def crash(*args: Any, **kwargs: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(store, "finish_run", crash)
    with pytest.raises(KeyboardInterrupt):
        optimize_service.run_optimization(settings, store, _request(), run_id="o_crash001")
    assert _query(settings.db_path, "SELECT state FROM runs WHERE id='o_crash001'") == [
        {"state": "running"}
    ]
    assert store_recover.interrupt_dead_runs(settings.db_path) == []  # its store is open
    store.close()
    assert store_recover.interrupt_dead_runs(settings.db_path) == ["o_crash001"]
    reopened = Store(settings.db_path)
    try:
        run = reopened.get_run("o_crash001")
    finally:
        reopened.close()
    assert (run["state"], run["error"]) == ("failed", "interrupted")
    assert _rows(settings.db_path, "o_crash001") == []


def test_a_refused_run_stores_no_rows(settings: Settings, store: Store) -> None:
    with pytest.raises(LookaheadBiasError):
        optimize_service.run_optimization(
            settings, store, _request(alpha="peek", grid={"window": [1, 2]}), run_id="o_peek0001"
        )
    assert store.get_run("o_peek0001")["state"] == "failed"
    assert _rows(settings.db_path, "o_peek0001") == []


def test_a_failure_while_writing_the_rows_leaves_no_half_written_run(
    settings: Settings, store: Store
) -> None:
    store._conn.execute(
        "CREATE TEMP TRIGGER refuse_second_step BEFORE INSERT ON main.run_steps "
        "WHEN NEW.idx = 1 BEGIN SELECT RAISE(ABORT, 'disk full'); END"
    )
    with pytest.raises(StoreError, match="disk full"):
        optimize_service.run_optimization(settings, store, _request(), run_id="o_half0001")
    run = store.get_run("o_half0001")
    assert run["state"] == "failed" and "disk full" in run["error"]
    assert run["metrics"] is None
    assert _rows(settings.db_path, "o_half0001") == []
    assert store.get_series("o_half0001", "steps") is None
    assert store.list_artifacts("o_half0001") == []


def test_an_error_that_is_not_sqlite_rolls_the_end_update_back(store: Store) -> None:
    store.create_run("o_typeerr1", "optimization", {})
    with pytest.raises(TypeError):
        store.finish_run(
            "o_typeerr1", "succeeded", 5, metrics={"a": 1},
            series={"steps": [], "broken": object()},
        )  # fmt: skip
    store.finish_run("o_typeerr1", "failed", 6, error="TypeError")
    run = store.get_run("o_typeerr1")
    assert (run["state"], run["metrics"]) == ("failed", None)
    assert store.get_series("o_typeerr1", "steps") is None


def test_deleting_a_run_removes_its_rows(settings: Settings, store: Store) -> None:
    result = optimize_service.run_optimization(settings, store, _request())
    assert _rows(settings.db_path, result["run_id"])
    assert store.delete_run(result["run_id"])
    assert _rows(settings.db_path, result["run_id"]) == []


# ---- values ----------------------------------------------------------------------------------


def test_non_finite_numbers_are_stored_as_null() -> None:
    step = {
        "index": 3, "params": {"window": 5}, "error": None, "eligible": True, "rank": 2,
        "train_metrics": {"sharpe_ratio": math.inf, "cagr": math.nan, "trades": 4,
                          "nested": [1.0, -math.inf]},
        "test_metrics": {"sharpe_ratio": -math.inf, "trades": 0},
    }  # fmt: skip
    row = optimize_service.step_row(step, "abcd" * 4, '{"window":5}', 0.25)
    assert row["sharpe_ratio"] is None and row["cagr"] is None and row["trades"] == 4
    assert row["test_sharpe_ratio"] is None and row["test_trades"] == 0
    assert json.loads(row["metrics_json"]) == {
        "sharpe_ratio": None,
        "cagr": None,
        "trades": 4,
        "nested": [1.0, None],
    }
    assert json.loads(row["test_metrics_json"]) == {"sharpe_ratio": None, "trades": 0}
    assert (row["idx"], row["rank"], row["eligible"], row["seconds"]) == (3, 2, 1, 0.25)


# ---- old databases and the readers -----------------------------------------------------------


def _v1_file(path: Path) -> None:
    """A version 1 file as the store made it before versioned migrations, with one old
    optimization whose steps are only in the ``steps`` series."""
    baseline = (store_module.MIGRATIONS_DIR / "0001_baseline.sql").read_text(encoding="utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(baseline)
        conn.execute(
            "INSERT INTO runs (id, kind, alpha, dataset, profile, state, created, duration_ms, "
            "request_json, metrics_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("o_old00001", "optimization", "probe", DATASET, "binance_spot", "succeeded",
             "2026-11-20T10:00:00Z", 1200, json.dumps(_request()),
             json.dumps({"objective": "sharpe_ratio", "combinations": 2})),
        )  # fmt: skip
        conn.execute(
            "INSERT INTO run_series (run_id, name, payload) VALUES (?,?,?)",
            ("o_old00001", "steps", zlib.compress(json.dumps(OLD_STEPS).encode("utf-8"), 6)),
        )
        conn.commit()
    finally:
        conn.close()


def _old_payload(path: Path) -> bytes:
    rows = _query(path, "SELECT payload FROM run_series WHERE run_id='o_old00001'")
    return bytes(rows[0]["payload"])


def _readers(home: Path, store: Store, run_id: str) -> dict[str, Any]:
    """What each reader of the stored steps returns for one run."""
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app

    runner = CliRunner()
    out: dict[str, Any] = {
        "list_steps": store.list_steps(run_id, order_by="test_sharpe_ratio", descending=True),
        "get_step": store.get_step(run_id, 1),
    }
    for name, argv in (
        ("runs steps", ["runs", "steps", run_id]),
        ("runs show", ["runs", "show", run_id, "--order-by", "rank"]),
    ):
        result = runner.invoke(app, [*argv, "--home", str(home), "--json"])
        assert result.exit_code == 0, result.output
        out[name] = json.loads(result.stdout)["data"]
    with TestClient(create_app(_settings(home), scheduler=False)) as client:
        response = client.get(f"/api/v1/optimizations/{run_id}/results", headers=HEADERS)
        assert response.status_code == 200, response.text
        out["route"] = response.json()
    return out


def test_a_version_1_file_upgrades_and_its_old_run_still_reads(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import completion

    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    settings = _settings(home)
    _v1_file(settings.db_path)
    before = _old_payload(settings.db_path)
    store = Store(settings.db_path)
    try:
        versions = _query(settings.db_path, "SELECT version FROM schema_migrations ORDER BY 1")
        assert [v["version"] for v in versions] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        assert _old_payload(settings.db_path) == before
        assert _rows(settings.db_path, "o_old00001") == []

        old = _readers(home, store, "o_old00001")
        assert old["list_steps"][0] == 2
        assert [s["index"] for s in old["list_steps"][1]] == [1, 0]
        assert old["get_step"] == OLD_STEPS[0]
        # ``runs steps`` gives every key of the metrics line, null for one the old run lacks,
        # and the trial id; an old run stored no curves, so no trial has a curve run.
        assert old["runs steps"]["steps"] == [
            {
                **step,
                **{
                    split: step[split] and {**dict.fromkeys(metrics_line.KEYS), **step[split]}
                    for split in ("train_metrics", "test_metrics")
                },
                "id": f"o_old00001#{step['index']}",
                "curve_run": None,
            }
            for step in OLD_STEPS
        ]
        assert [s["index"] for s in old["runs show"]["steps"]["items"]] == [0, 1]
        assert old["route"]["steps"] == OLD_STEPS

        result = optimize_service.run_optimization(settings, store, _request())
        new_id = result["run_id"]
        steps = _series(store, new_id)
        _assert_rows_match_series(_rows(settings.db_path, new_id), steps)
        new = _readers(home, store, new_id)
        by_rank = sorted(steps, key=lambda s: (s["rank"] is None, s["rank"] or 0))
        order = [(s["index"], s["rank"]) for s in by_rank]
        assert new["list_steps"][0] == len(GRID["window"])
        assert new["get_step"]["index"] == by_rank[0]["index"]
        for name in ("runs steps", "route"):
            assert [(s["index"], s["rank"]) for s in new[name]["steps"]] == order, name
        assert [(s["index"], s["rank"]) for s in new["runs show"]["steps"]["items"]] == order
    finally:
        store.close()


def test_a_version_2_run_stored_before_this_change_still_reads(
    settings: Settings, store: Store
) -> None:
    store.create_run("o_v2old001", "optimization", _request(), alpha="probe")
    store.finish_run(
        "o_v2old001", "succeeded", 900, metrics={"objective": "sharpe_ratio"},
        series={"steps": OLD_STEPS},
    )  # fmt: skip
    assert _rows(settings.db_path, "o_v2old001") == []
    total, items = store.list_steps("o_v2old001")
    assert total == 2 and [s["rank"] for s in items] == [1, 2]
    assert store.get_step("o_v2old001", 2) == OLD_STEPS[1]


def test_a_reused_run_reads_back_without_new_rows(settings: Settings, store: Store) -> None:
    first = optimize_service.run_optimization(settings, store, _request(), reuse=True)
    count = _query(settings.db_path, "SELECT COUNT(*) AS n FROM run_steps")[0]["n"]
    again = optimize_service.run_optimization(settings, store, _request(), reuse=True)
    assert again["reused"] is True and again["run_id"] == first["run_id"]
    assert again["best_params"] == first["best_params"]
    assert _query(settings.db_path, "SELECT COUNT(*) AS n FROM run_steps")[0]["n"] == count


def test_writing_rows_changes_no_schema(settings: Settings, store: Store) -> None:
    """Writing rows leaves the file at the newest version with the shape the migrations make."""
    optimize_service.run_optimization(settings, store, _request())
    conn = sqlite3.connect(settings.db_path)
    try:
        shape = store_module._shape(conn)
    finally:
        conn.close()
    expected = store_module._expected_shapes(store_module._migrations())
    assert shape == expected[max(expected)] and max(expected) == 10
