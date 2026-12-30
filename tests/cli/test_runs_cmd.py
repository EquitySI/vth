"""The ``runs`` flags of Spec 13 section 4.5 and the store reads behind them.

Every test seeds a store in a temporary home with ``HOME`` and ``VT_HOME`` pointing there; no
data is loaded and nothing is downloaded.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from typer.testing import CliRunner

from vector_trading.cli import metrics_line
from vector_trading.cli.commands import common, runs_text
from vector_trading.cli.commands import runs as runs_cmd
from vector_trading.cli.main import app, root_command
from vector_trading.cli.runner import Shared, run_in_process
from vector_trading.errors import ConfigError
from vector_trading.services import run_sorts
from vector_trading.services.backtest import params_hash
from vector_trading.services.settings import load_settings
from vector_trading.services.store import STEP_COLUMNS, Store

BACKTEST = "aaaa1111bbbb2222"
OPTIMIZATION = "cccc3333dddd4444"
COMPARE = "eeee5555ffff6666"
TIMES = ["2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", "2026-01-03T00:00:00Z"]


def _parquet(columns: dict[str, list[Any]]) -> bytes:
    buffer = io.BytesIO()
    pl.DataFrame(columns).write_parquet(buffer, compression="zstd")
    return buffer.getvalue()


def _equity(start: float) -> dict[str, list[Any]]:
    return {"datetime": TIMES, "equity": [start, start + 1.0, start + 2.0]}


def _step(index: int, rank: int, train: float, test: float, trades: int, eligible: bool) -> Any:
    return {
        "index": index,
        "params": {"lookback": 10 * (index + 1)},
        "error": None,
        "train": train,
        "test": test,
        "train_metrics": {"sharpe_ratio": train, "trades": trades, "cagr": train / 10},
        "test_metrics": {"sharpe_ratio": test, "trades": trades // 2},
        "trades": trades,
        "eligible": eligible,
        "rank": rank,
    }


#: Three steps: rank 1 has the best train but the worst test objective.
STEPS = [
    _step(0, 1, 2.0, 0.1, 40, True),
    _step(1, 2, 1.5, 0.9, 35, True),
    _step(2, 3, 1.0, 0.5, 10, False),
]


def _seed(db: Path) -> None:
    store = Store(db)
    store.create_run(BACKTEST, "backtest", {"alpha": "a1"}, alpha="a1", dataset="d1")
    store.finish_run(
        BACKTEST,
        "succeeded",
        5,
        metrics={"total_return": 0.1, "sharpe_ratio": 1.0},
        series={
            "equity": _equity(100.0),
            "trades": {"datetime": TIMES[:1], "symbol": ["BTC"], "side": ["buy"]},
        },
        artifacts=[(params_hash({}), "main", "result", "json", b'{"ok": true}')],
    )
    store.create_run(OPTIMIZATION, "optimization", {"alpha": "a1"}, alpha="a1", dataset="d1")
    artifacts = []
    for step, start in ((STEPS[0], 200.0), (STEPS[1], 300.0)):
        tag = params_hash(step["params"])
        artifacts.append((tag, "train", "equity", "parquet+zstd", _parquet(_equity(start))))
        artifacts.append((tag, "test", "equity", "parquet+zstd", _parquet(_equity(start + 50))))
    store.finish_run(
        OPTIMIZATION,
        "succeeded",
        7,
        metrics={"objective": "sharpe_ratio"},
        series={"steps": STEPS},
        artifacts=artifacts,
    )
    store.create_run(COMPARE, "compare", {"alpha": "a1"}, alpha="a1", dataset="d1")
    tag = params_hash({"lookback": 10})
    store.finish_run(
        COMPARE,
        "succeeded",
        9,
        metrics={"total_return": 0.2},
        artifacts=[
            (tag, name, "equity", "parquet+zstd", _parquet(_equity(start)))
            for name, start in (("raw", 400.0), ("managed", 500.0), ("benchmark", 600.0))
        ]
        + [(tag, "managed", "result", "json", b'{"variant": "managed"}')],
    )
    store.close()
    conn = sqlite3.connect(db)
    for run_id, created in (
        (BACKTEST, "2026-01-01T00:00:00Z"),
        (OPTIMIZATION, "2026-02-01T00:00:00Z"),
        (COMPARE, "2026-03-01T12:00:00Z"),
    ):
        conn.execute("UPDATE runs SET created=? WHERE id=?", (created, run_id))
    conn.commit()
    conn.close()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    home = tmp_path / "vt"
    (home / "alphas").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VT_HOME", str(home))
    _seed(load_settings({"VT_HOME": str(home)}).db_path)
    return home


@pytest.fixture
def db(home: Path) -> Path:
    return load_settings({"VT_HOME": str(home)}).db_path


@pytest.fixture
def store(db: Path) -> Iterator[Store]:
    opened = Store(db)
    yield opened
    opened.close()


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str, input: str | None = None) -> Any:
        return runner.invoke(app, ["runs", *args, "--home", str(home)], input=input)

    return run


def _envelope(result: Any) -> dict[str, Any]:
    """The JSON envelope: the last stdout line (the runner echoes typed input before it)."""
    document: dict[str, Any] = json.loads(result.stdout.splitlines()[-1])
    return document


def _data(result: Any) -> Any:
    assert result.exit_code == 0, result.stdout + result.stderr
    document = _envelope(result)
    assert document["ok"] is True
    return document["data"]


def _error(result: Any) -> dict[str, Any]:
    document = _envelope(result)
    assert document["ok"] is False
    error: dict[str, Any] = document["error"]
    return error


def _ids(store: Store) -> set[str]:
    return {r["id"] for r in store.list_runs(page_size=100)[1]}


# ---- store: runs list --since and paging -------------------------------------------------------


def test_store_since_keeps_runs_created_on_or_after_it(store: Store) -> None:
    total, rows = store.list_runs(since="2026-02-01T00:00:00Z")
    assert total == 2
    assert [r["id"] for r in rows] == [COMPARE, OPTIMIZATION]


def test_store_since_is_bound_not_spliced_into_the_sql(store: Store) -> None:
    assert store.list_runs(since="9999' OR 1=1 --")[0] == 0
    assert len(_ids(store)) == 3


def test_store_until_keeps_runs_created_on_or_before_it(store: Store) -> None:
    total, rows = store.list_runs(until="2026-02-01T00:00:00Z")
    assert total == 2
    assert [r["id"] for r in rows] == [OPTIMIZATION, BACKTEST]
    window = store.list_runs(since="2026-01-15T00:00:00Z", until="2026-02-28T23:59:59Z")
    assert [r["id"] for r in window[1]] == [OPTIMIZATION]
    assert store.list_runs(until="0000' OR 1=1 --")[0] == 0


@pytest.mark.parametrize(("page", "page_size"), [(0, 20), (1, 0), (1, -1)])
def test_store_list_runs_refuses_a_page_below_one(store: Store, page: int, page_size: int) -> None:
    with pytest.raises(ConfigError):
        store.list_runs(page=page, page_size=page_size)


# ---- store: the steps behind runs show -----------------------------------------------------------


def test_store_steps_default_to_rank_order(store: Store) -> None:
    total, steps = store.list_steps(OPTIMIZATION)
    assert total == 3
    assert [s["rank"] for s in steps] == [1, 2, 3]


@pytest.mark.parametrize(
    ("column", "descending", "ranks"),
    [
        ("test_sharpe_ratio", False, [1, 3, 2]),
        ("test_sharpe_ratio", True, [2, 3, 1]),
        ("sharpe_ratio", True, [1, 2, 3]),
        ("trades", False, [3, 2, 1]),
        ("idx", True, [3, 2, 1]),
    ],
)
def test_store_steps_order_by_a_step_column(
    store: Store, column: str, descending: bool, ranks: list[int]
) -> None:
    _, steps = store.list_steps(OPTIMIZATION, order_by=column, descending=descending)
    assert [s["rank"] for s in steps] == ranks


def test_store_steps_without_a_value_come_last_in_both_directions(store: Store) -> None:
    for descending in (False, True):
        _, steps = store.list_steps(OPTIMIZATION, order_by="win_rate", descending=descending)
        assert [s["rank"] for s in steps] == [1, 2, 3]


@pytest.mark.parametrize("column", ["created", "rank; DROP TABLE runs", "params", ""])
def test_store_steps_refuse_a_column_that_is_not_a_step_column(store: Store, column: str) -> None:
    with pytest.raises(ConfigError, match="not a step column"):
        store.list_steps(OPTIMIZATION, order_by=column)
    assert column not in STEP_COLUMNS
    assert len(_ids(store)) == 3


def test_store_steps_filter_trades_and_eligibility_and_page(store: Store) -> None:
    assert [s["rank"] for s in store.list_steps(OPTIMIZATION, min_trades=30)[1]] == [1, 2]
    assert [s["rank"] for s in store.list_steps(OPTIMIZATION, eligible_only=True)[1]] == [1, 2]
    total, steps = store.list_steps(OPTIMIZATION, page=2, page_size=2)
    assert total == 3
    assert [s["rank"] for s in steps] == [3]


def test_store_get_step_finds_a_rank(store: Store) -> None:
    found = store.get_step(OPTIMIZATION, 2)
    assert found is not None and found["index"] == 1
    assert store.get_step(OPTIMIZATION, 9) is None


# ---- --since and --until parsing ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "created"),
    [
        ("2026-02-01", "2026-02-01T00:00:00Z"),
        ("2026-02-01T09:30:00Z", "2026-02-01T09:30:00Z"),
        ("2026-02-01T09:30:00+02:00", "2026-02-01T07:30:00Z"),
    ],
)
def test_since_reads_a_date_or_an_aware_datetime_as_utc(value: str, created: str) -> None:
    assert common.created_bound(value, "--since") == created


@pytest.mark.parametrize(
    ("value", "created"),
    [
        ("2026-02-01", "2026-02-01T23:59:59Z"),
        ("2026-12-31", "2026-12-31T23:59:59Z"),
        ("2026-02-01T09:30:00+02:00", "2026-02-01T07:30:00Z"),
    ],
)
def test_until_takes_a_date_whole(value: str, created: str) -> None:
    assert common.created_bound(value, "--until", end=True) == created


@pytest.mark.parametrize("value", ["2026-02-01T09:30:00", "yesterday", "' OR 1=1 --"])
def test_since_refuses_a_naive_datetime_or_text(value: str) -> None:
    with pytest.raises(ConfigError, match="--until"):
        common.created_bound(value, "--until")


# ---- runs list ----------------------------------------------------------------------------------


def test_list_since_shows_only_newer_runs(vth: Callable[..., Any]) -> None:
    data = _data(vth("list", "--since", "2026-03-01", "--json"))
    assert data["total"] == 1
    assert [r["id"] for r in data["items"]] == [COMPARE]


def test_list_since_refuses_a_naive_datetime(vth: Callable[..., Any]) -> None:
    result = vth("list", "--since", "2026-03-01T00:00:00", "--json")
    assert result.exit_code == 1
    assert _error(result)["code"] == "CONFIG_ERROR"


def test_list_sorts_by_total_return_with_a_run_without_metrics_last(
    vth: Callable[..., Any],
) -> None:
    best = _data(vth("list", "--sort", "total_return", "--json"))
    assert [r["id"] for r in best["items"]] == [COMPARE, BACKTEST, OPTIMIZATION]
    worst = _data(vth("list", "--sort", "total_return", "--asc", "--json"))
    assert [r["id"] for r in worst["items"]] == [BACKTEST, COMPARE, OPTIMIZATION]


#: Id to ``(created, request, metrics_json)`` of the runs of the sort tests, in the order they are
#: stored. ``even`` and ``odd`` are equal in every figure, ``odd`` the newer; ``twin`` is as new as
#: ``odd`` and stored after it.
SORTED_RUNS: dict[str, tuple[str, dict[str, Any], str | None]] = {
    "even000000000000": (
        "2026-04-01T00:00:00Z",
        {},
        '{"total_return": 0.3, "sharpe_ratio": 1.5, "max_drawdown": -0.2, "trades": 10}',
    ),
    "odd0000000000000": (
        "2026-04-02T00:00:00Z",
        {},
        '{"total_return": 0.3, "sharpe_ratio": 1.5, "max_drawdown": -0.2, "trades": 10}',
    ),
    "twin000000000000": (
        "2026-04-02T00:00:00Z",
        {},
        '{"total_return": 0.3, "sharpe_ratio": 1.5, "max_drawdown": -0.2, "trades": 10}',
    ),
    "high000000000000": (
        "2026-04-03T00:00:00Z",
        {},
        '{"total_return": 1, "sharpe_ratio": 2.5, "max_drawdown": -0.1, "trades": 200}',
    ),
    "low0000000000000": (
        "2026-04-04T00:00:00Z",
        {},
        '{"total_return": -0.4, "sharpe_ratio": -1, "max_drawdown": -0.3, "trades": 0}',
    ),
    "book000000000000": (
        "2026-04-05T00:00:00Z",
        {"book": {"name": "b", "legs": [{}, {}]}},
        '{"total_return": 0.5, "sharpe_ratio": 2.0, "max_drawdown": -0.15}',
    ),
    "none000000000000": ("2026-04-06T00:00:00Z", {}, None),
    "nulls00000000000": (
        "2026-04-07T00:00:00Z",
        {},
        '{"total_return": null, "sharpe_ratio": null, "max_drawdown": null, "trades": null}',
    ),
    "broken0000000000": ("2026-04-08T00:00:00Z", {}, '{"total_return": 9, "trades'),
}
NO_VALUE = ["broken0000000000", "nulls00000000000", "none000000000000"]
EQUAL = ["twin000000000000", "odd0000000000000", "even000000000000"]


@pytest.fixture
def figures(db: Path) -> Path:
    """The store of :data:`SORTED_RUNS` alone."""
    store = Store(db)
    for run_id in (BACKTEST, OPTIMIZATION, COMPARE):
        store.delete_run(run_id)
    for run_id, (_created, request, _metrics) in SORTED_RUNS.items():
        store.create_run(run_id, "backtest", request, alpha="a1", dataset="d1")
        store.finish_run(run_id, "succeeded", 5)
    store.close()
    with contextlib.closing(sqlite3.connect(db)) as conn, conn:
        for run_id, (created, _request, metrics) in SORTED_RUNS.items():
            conn.execute(
                "UPDATE runs SET created=?, metrics_json=? WHERE id=?", (created, metrics, run_id)
            )
    return db


@pytest.mark.parametrize(
    ("key", "descending", "valued"),
    [
        ("total_return", True, ["high", "book", "=", "low"]),
        ("total_return", False, ["low", "=", "book", "high"]),
        ("sharpe_ratio", True, ["high", "book", "=", "low"]),
        ("sharpe_ratio", False, ["low", "=", "book", "high"]),
        ("max_drawdown", True, ["high", "book", "=", "low"]),
        ("max_drawdown", False, ["low", "=", "book", "high"]),
        ("trades", True, ["high", "=", "low"]),
        ("trades", False, ["low", "=", "high"]),
    ],
)
def test_list_sorts_by_a_figure_in_both_directions(
    figures: Path, vth: Callable[..., Any], key: str, descending: bool, valued: list[str]
) -> None:
    """Equal values go newest first (the later stored of two created in one second first), and a
    run without the figure is last, newest first too, whichever way the sort runs."""
    want: list[str] = []
    for word in valued:
        want += EQUAL if word == "=" else [word.ljust(16, "0")]
    if key == "trades":  # a book run has no count of trades
        want += [*NO_VALUE[:2], "none000000000000", "book000000000000"]
    else:
        want += NO_VALUE
    way = () if descending else ("--asc",)
    data = _data(vth("list", "--sort", key, *way, "--json"))
    assert [r["id"] for r in data["items"]] == want
    assert data["total"] == len(SORTED_RUNS)


def test_list_pages_follow_the_sort_by_a_figure(figures: Path, vth: Callable[..., Any]) -> None:
    whole = [r["id"] for r in _data(vth("list", "--sort", "sharpe_ratio", "--json"))["items"]]
    pages: list[str] = []
    for page in ("1", "2", "3"):
        args = ("--sort", "sharpe_ratio", "--page", page, "--page-size", "4", "--json")
        pages += [r["id"] for r in _data(vth("list", *args))["items"]]
    assert pages == whole


def test_list_shows_a_run_with_unreadable_metrics_as_one_without(
    figures: Path, vth: Callable[..., Any]
) -> None:
    items = {r["id"]: r for r in _data(vth("list", "--json"))["items"]}
    assert items["broken0000000000"]["metrics"] is None
    assert items["high000000000000"]["metrics"]["total_return"] == 1


@pytest.mark.parametrize(
    "key",
    ["", "win_rate", "metrics_json", "$.total_return", "total_return; DROP TABLE runs", "1) --"],
)
def test_list_sorts_by_created_for_a_key_it_does_not_know(
    figures: Path, vth: Callable[..., Any], key: str
) -> None:
    by_created = [r["id"] for r in _data(vth("list", "--json"))["items"]]
    data = _data(vth("list", "--sort", key, "--json"))
    assert [r["id"] for r in data["items"]] == by_created
    assert key not in run_sorts.KEYS
    assert _data(vth("list", "--json"))["total"] == len(SORTED_RUNS)


@pytest.mark.parametrize("metrics", ['{"trades": "999"}', '{"trades": [999]}', "[1, 2]", "7", ""])
def test_store_counts_a_figure_that_is_no_number_as_none(figures: Path, metrics: str) -> None:
    with contextlib.closing(sqlite3.connect(figures)) as conn, conn:
        conn.execute("UPDATE runs SET metrics_json=? WHERE id='high000000000000'", (metrics,))
    store = Store(figures)
    for descending in (True, False):
        ids = [r["id"] for r in store.list_runs(sort="trades", descending=descending)[1]]
        assert ids.index("high000000000000") > max(ids.index(run_id) for run_id in EQUAL)
    store.close()


def test_no_text_of_a_caller_is_in_the_order_of_the_list() -> None:
    known = {run_sorts.order_by(key, way) for key in run_sorts.KEYS for way in (True, False)}
    assert len(known) == 2 * len(run_sorts.KEYS)
    assert run_sorts.order_by("x' OR 1=1 --", True) == run_sorts.order_by("created", True)
    assert run_sorts.order_by("x' OR 1=1 --", False) == run_sorts.order_by("created", False)


def test_list_until_includes_the_whole_day(vth: Callable[..., Any]) -> None:
    data = _data(vth("list", "--until", "2026-03-01", "--json"))
    assert [r["id"] for r in data["items"]] == [COMPARE, OPTIMIZATION, BACKTEST]
    data = _data(vth("list", "--until", "2026-02-28", "--json"))
    assert [r["id"] for r in data["items"]] == [OPTIMIZATION, BACKTEST]


def test_list_since_and_until_make_a_window(vth: Callable[..., Any]) -> None:
    data = _data(vth("list", "--since", "2026-01-02", "--until", "2026-02-01", "--json"))
    assert (data["total"], [r["id"] for r in data["items"]]) == (1, [OPTIMIZATION])
    result = vth("list", "--until", "2026-03-01T00:00:00", "--json")
    assert result.exit_code == 1
    assert "--until" in _error(result)["message"]


def test_list_pages(vth: Callable[..., Any]) -> None:
    data = _data(vth("list", "--page", "2", "--page-size", "2", "--json"))
    assert (data["total"], data["page"], data["page_size"]) == (3, 2, 2)
    assert [r["id"] for r in data["items"]] == [BACKTEST]
    assert vth("list", "--page-size", "0").exit_code == 2


# ---- runs show ----------------------------------------------------------------------------------


def test_show_order_by_and_min_trades_as_in_the_spec_example(vth: Callable[..., Any]) -> None:
    data = _data(
        vth("show", "cccc", "--order-by", "test_sharpe_ratio", "--min-trades", "30", "--json")
    )
    assert data["run"]["id"] == OPTIMIZATION
    steps = data["steps"]
    assert (steps["total"], steps["order_by"], steps["desc"]) == (2, "test_sharpe_ratio", False)
    assert [s["rank"] for s in steps["items"]] == [1, 2]


def test_show_desc(vth: Callable[..., Any]) -> None:
    data = _data(vth("show", OPTIMIZATION, "--order-by", "test_sharpe_ratio", "--desc", "--json"))
    assert [s["rank"] for s in data["steps"]["items"]] == [2, 3, 1]


def test_show_order_by_refuses_an_unknown_column(vth: Callable[..., Any]) -> None:
    result = vth("show", OPTIMIZATION, "--order-by", "rank desc; DROP TABLE runs", "--json")
    assert result.exit_code == 1
    assert _error(result)["code"] == "CONFIG_ERROR"
    assert _data(vth("list", "--json"))["total"] == 3


def test_show_eligible_only(vth: Callable[..., Any]) -> None:
    data = _data(vth("show", OPTIMIZATION, "--eligible-only", "--json"))
    assert [s["rank"] for s in data["steps"]["items"]] == [1, 2]


def test_show_pages_the_steps(vth: Callable[..., Any]) -> None:
    data = _data(vth("show", OPTIMIZATION, "--page", "2", "--page-size", "1", "--json"))
    steps = data["steps"]
    assert (steps["total"], steps["page"], steps["page_size"]) == (3, 2, 1)
    assert [s["rank"] for s in steps["items"]] == [2]
    text = vth("show", OPTIMIZATION, "--page-size", "1").stdout
    assert "3 steps, page 1 (next: --page 2)" in text


def test_show_with_curve_includes_the_best_steps_equity(vth: Callable[..., Any]) -> None:
    data = _data(vth("show", OPTIMIZATION, "--with-curve", "--json"))
    assert data["curve"]["train"] == _equity(200.0)
    assert data["curve"]["test"] == _equity(250.0)
    assert "curve" not in _data(vth("show", OPTIMIZATION, "--json"))
    assert _data(vth("show", BACKTEST, "--with-curve", "--json"))["curve"] == {
        "main": _equity(100.0)
    }
    assert (
        "Curve: test 3 points, train 3 points" in vth("show", OPTIMIZATION, "--with-curve").stdout
    )


def test_show_a_backtest_has_no_steps(vth: Callable[..., Any]) -> None:
    data = _data(vth("show", BACKTEST, "--json"))
    assert data["run"]["id"] == BACKTEST
    assert "steps" not in data


def test_show_gives_each_step_a_trial_id_and_the_run_of_its_curve(vth: Callable[..., Any]) -> None:
    items = _data(vth("show", OPTIMIZATION, "--json"))["steps"]["items"]
    assert {s["id"]: s["curve_run"] for s in items} == {
        f"{OPTIMIZATION}#0": OPTIMIZATION,
        f"{OPTIMIZATION}#1": OPTIMIZATION,
        f"{OPTIMIZATION}#2": None,
    }
    steps = _data(vth("steps", OPTIMIZATION, "--json"))["steps"]
    assert [(s["id"], s["curve_run"]) for s in steps] == [(s["id"], s["curve_run"]) for s in items]


def test_a_repeated_parameter_set_keeps_its_curve_on_its_first_step() -> None:
    steps = [
        {"index": 0, "params": {"w": 1}},
        {"index": 1, "params": {"w": 2}},
        {"index": 2, "params": {"w": 1}},
    ]
    curved = runs_text.curve_steps(steps, {params_hash({"w": 1})})
    assert curved == {0}
    trials = runs_text.trials("r1", steps, curved)
    assert [(t["id"], t["curve_run"]) for t in trials] == [
        ("r1#0", "r1"),
        ("r1#1", None),
        ("r1#2", None),
    ]


# ---- runs series --what returns -----------------------------------------------------------------

RETURNS_RUN = "abcd0000abcd1111"
HOUR = 3_600


def _hours(*offsets: int) -> list[str]:
    """Bar end times: 2026-03-02T00:00Z plus each offset in hours."""
    from datetime import UTC, datetime, timedelta

    start = datetime(2026, 3, 2, tzinfo=UTC)
    return [(start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ") for h in offsets]


def _returns_run(db: Path, timezone: str, equity: list[float], times: list[str]) -> None:
    store = Store(db)
    inputs = {
        "profile": {"timezone": timezone, "currency": "VND"},
        "config": {"initial_cash": 100.0},
    }
    store.create_run(
        RETURNS_RUN,
        "backtest",
        {"alpha": "a1", "profile": "vn"},
        alpha="a1",
        config_json=json.dumps(inputs),
    )
    store.finish_run(
        RETURNS_RUN, "succeeded", 1, series={"equity": {"datetime": times, "equity": equity}}
    )
    store.close()


def test_series_returns_buckets_days_in_the_profile_time_zone(
    db: Path, vth: Callable[..., Any]
) -> None:
    # 15:00Z and 20:00Z on 2 March: one UTC day, two days in Asia/Ho_Chi_Minh (UTC+7).
    _returns_run(db, "Asia/Ho_Chi_Minh", [110.0, 121.0, 133.1], _hours(15, 20, 30))
    data = _data(vth("series", RETURNS_RUN, "--what", "returns", "--json"))
    assert (data["timezone"], data["currency"], data["initial_cash"]) == (
        "Asia/Ho_Chi_Minh",
        "VND",
        100.0,
    )
    assert data["date"] == ["2026-03-02", "2026-03-03"]
    assert data["equity"] == [110.0, 133.1]
    assert data["days"] == 2
    assert data["return"][0] == pytest.approx(0.10)
    assert data["return"][1] == pytest.approx(133.1 / 110.0 - 1.0)


def test_series_returns_reads_every_bar_not_the_thinned_curve(
    db: Path, vth: Callable[..., Any]
) -> None:
    hours = list(range(1, 24 * 40 + 1))
    equity = [100.0 + h for h in hours]
    _returns_run(db, "UTC", equity, _hours(*hours))
    data = _data(vth("series", RETURNS_RUN, "--what", "returns", "--max-points", "4", "--json"))
    assert data["days"] == 40
    assert data["equity"] == [100.0 + 24 * d for d in range(1, 41)]
    assert data["return"][0] == pytest.approx(0.24)
    text = vth("series", RETURNS_RUN, "--what", "returns").stdout
    assert "timezone" in text and "2026-03-02" in text and "+24.00%" in text


def test_series_returns_of_a_run_stored_without_inputs_uses_its_request(
    vth: Callable[..., Any],
) -> None:
    from vector_trading import _core

    data = _data(vth("series", BACKTEST, "--what", "returns", "--json"))
    cash = _core.BacktestConfig.from_dict({}).initial_cash
    assert data["initial_cash"] == cash
    assert data["date"] == ["2025-12-31", "2026-01-01", "2026-01-02"]
    assert data["return"][0] == pytest.approx(100.0 / cash - 1.0)
    assert data["return"][2] == pytest.approx(102.0 / 101.0 - 1.0)


def test_series_returns_refuses_a_leg_and_a_run_without_equity(vth: Callable[..., Any]) -> None:
    result = vth("series", BACKTEST, "--what", "returns", "--leg", "a", "--json")
    assert result.exit_code == 1 and "--leg" in _error(result)["message"]
    result = vth("series", OPTIMIZATION, "--what", "returns", "--json")
    assert result.exit_code != 0 and "equity" in _error(result)["message"]
    result = vth("series", BACKTEST, "--what", "nope", "--json")
    assert "returns" in _error(result)["message"]


# ---- runs series --what weights -----------------------------------------------------------------

WEIGHTS_RUN = "abcd2222abcd3333"
FIT_RUN = "abcd4444abcd5555"
ALPHAS = Path(__file__).resolve().parents[2] / "alphas"


def _weights_table(bars: int) -> dict[str, list[Any]]:
    """Run weights as a backtest stores them: A long on every bar, B short from the second."""
    table: dict[str, list[Any]] = {k: [] for k in ("datetime", "symbol", "quantity")}
    table |= {"market_value": [], "weight": []}
    for hour, when in enumerate(_hours(*range(bars))):
        for symbol, quantity in (("A", 2.0), ("B", -1.0)):
            if symbol == "B" and hour == 0:
                continue
            value = quantity * (100.0 + hour)
            table["datetime"].append(when)
            table["symbol"].append(symbol)
            table["quantity"].append(quantity)
            table["market_value"].append(value)
            table["weight"].append(value / 1_000.0)
    return table


def _store_run(db: Path, run_id: str, kind: str, series: dict[str, Any]) -> None:
    store = Store(db)
    store.create_run(run_id, kind, {"alpha": "a1"}, alpha="a1", dataset="d1")
    store.finish_run(run_id, "succeeded", 1, series=series)
    store.close()


def test_series_weights_of_a_backtest_is_its_stored_run_weights(
    db: Path, vth: Callable[..., Any]
) -> None:
    table = _weights_table(3)
    _store_run(db, WEIGHTS_RUN, "backtest", {"equity": _equity(100.0), "weights": table})
    assert _data(vth("series", WEIGHTS_RUN, "--what", "weights", "--json")) == table
    text = vth("series", WEIGHTS_RUN, "--what", "weights")
    assert text.exit_code == 0 and text.stdout.strip() == "5 points of weights"


def test_series_weights_keeps_one_symbol_and_thins_to_max_points(
    db: Path, vth: Callable[..., Any]
) -> None:
    table = _weights_table(40)
    _store_run(db, WEIGHTS_RUN, "backtest", {"weights": table})
    only_b = _data(vth("series", WEIGHTS_RUN, "--what", "weights", "--symbol", "B", "--json"))
    assert set(only_b["symbol"]) == {"B"} and len(only_b["symbol"]) == 39
    pairs = zip(table["symbol"], table["weight"], strict=True)
    assert only_b["weight"] == [w for s, w in pairs if s == "B"]
    args = ("--what", "weights", "--symbol", "A", "--max-points", "8", "--json")
    thinned = _data(vth("series", WEIGHTS_RUN, *args))
    assert 2 <= len(thinned["datetime"]) <= 12 < 40
    assert thinned["datetime"][0] == table["datetime"][0]
    assert thinned["datetime"][-1] == table["datetime"][-1], "the last bar is kept"
    assert list(thinned) == ["datetime", "symbol", "quantity", "market_value", "weight"]


def test_series_weights_of_a_backtest_stored_without_them_is_the_missing_table_error(
    vth: Callable[..., Any],
) -> None:
    weights = vth("series", BACKTEST, "--what", "weights", "--json")
    positions = vth("series", BACKTEST, "--what", "positions", "--json")
    assert weights.exit_code == positions.exit_code != 0
    assert _error(weights)["code"] == _error(positions)["code"]
    assert _error(weights)["message"] == f"run '{BACKTEST}' has no 'weights' table."
    text = vth("series", BACKTEST, "--what", "weights")
    assert text.exit_code == positions.exit_code


def test_series_weights_of_a_fit_keeps_its_fold_and_member_table(
    db: Path, vth: Callable[..., Any]
) -> None:
    rows = 12
    table = {
        "fold": [i // 3 for i in range(rows)],
        "first_day": ["2026-01-01"] * rows,
        "member": [f"m{i % 3}" for i in range(rows)],
        "target": ["BTC"] * rows,
        "weight": [0.1 * (i % 3 + 1) for i in range(rows)],
    }
    _store_run(db, FIT_RUN, "strategy_fit", {"weights": table})
    args = ("--what", "weights", "--max-points", "4", "--json")
    assert _data(vth("series", FIT_RUN, *args)) == table


def test_series_a_backtest_lists_weights_among_the_tables(vth: Callable[..., Any]) -> None:
    message = _error(vth("series", BACKTEST, "--what", "nope", "--json"))["message"]
    assert message == "'what' must be equity, trades, positions, returns, weights."


def test_a_backtest_run_answers_series_weights_with_the_engines_rows(
    home: Path, vth: Callable[..., Any]
) -> None:
    from vector_trading.services import backtest as backtest_service
    from vector_trading.services import data as data_service

    settings = load_settings({"VT_HOME": str(home)}).ensure()
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    data_service.generate_sample(settings, bars_per_symbol=200)
    request = {"alpha": "sample_momentum", "dataset": "sample_panel", "params": {"lookback": 5}}
    results: dict[str, Any] = {}
    store = Store(settings.db_path)
    try:
        run_id = backtest_service.run_backtest(settings, store, request, results=results)["run_id"]
        equity = store.get_series(run_id, "equity")
    finally:
        store.close()
    args = ("--what", "weights", "--max-points", "1000000", "--json")
    data = _data(vth("series", run_id, *args))
    assert data["symbol"], "the run held symbols"
    assert data == backtest_service.iso_table(results["main"].weights)
    for i, when in enumerate(equity["datetime"]):
        bar = [w for t, w in zip(data["datetime"], data["weight"], strict=True) if t == when]
        assert sum(bar) == pytest.approx(equity["net_exposure"][i], abs=1e-12)
        assert sum(map(abs, bar)) == pytest.approx(equity["gross_exposure"][i], abs=1e-12)


# ---- runs export --------------------------------------------------------------------------------


def _typed(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    """Make ``vth runs <args>`` this process's command line on a terminal it leads: ``-o``
    works on a person's own terminal."""
    from vector_trading.cli import runner

    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.setattr(sys, "argv", ["vth", "runs", *args])
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)


def test_export_the_spec_example_writes_the_test_curve_of_step_one(
    vth: Callable[..., Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "equity.parquet"
    args = ("--what", "equity", "--step", "1", "--variant", "test", "-o", str(out))
    _typed(monkeypatch, "export", "cccc", *args, "--json")
    data = _data(vth("export", "cccc", *args, "--json"))
    assert data == {"path": str(out), "what": "equity"}
    assert pl.read_parquet(out).to_dict(as_series=False) == _equity(250.0)


def test_export_step_picks_another_rank(vth: Callable[..., Any]) -> None:
    result = vth("export", OPTIMIZATION, "--step", "2", "--variant", "train", "--format", "json")
    assert result.exit_code == 0, result.stdout
    assert json.loads(result.stdout) == _equity(300.0)
    missing = vth("export", OPTIMIZATION, "--step", "3", "--variant", "train", "--json")
    assert _error(missing)["code"] == "STORE_ERROR"


def test_export_variant_is_required_when_a_step_has_several(vth: Callable[..., Any]) -> None:
    result = vth("export", OPTIMIZATION, "--json")
    assert _error(result)["code"] == "CONFIG_ERROR"
    assert "test, train" in _error(result)["message"]
    bad = vth("export", OPTIMIZATION, "--variant", "nope", "--json")
    assert _error(bad)["code"] == "CONFIG_ERROR"


def test_export_variant_of_a_comparison(vth: Callable[..., Any]) -> None:
    assert _error(vth("export", COMPARE, "--json"))["code"] == "CONFIG_ERROR"
    managed = vth("export", COMPARE, "--variant", "managed", "--format", "csv")
    assert managed.exit_code == 0, managed.stdout
    assert managed.stdout.splitlines()[1] == "2026-01-01T00:00:00Z,500.0"
    raw = vth("export", COMPARE, "--variant", "raw", "--format", "json")
    assert json.loads(raw.stdout) == _equity(400.0)
    result_json = vth("export", COMPARE, "--what", "result", "--variant", "managed")
    assert json.loads(result_json.stdout) == {"variant": "managed"}
    whole = vth("export", COMPARE, "--what", "result")
    assert json.loads(whole.stdout)["id"] == COMPARE


def test_export_format_parquet_of_a_backtest_series(
    vth: Callable[..., Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "trades.parquet"
    args = ("export", BACKTEST, "--what", "trades", "--format", "parquet", "-o", str(out))
    _typed(monkeypatch, *args)
    result = vth(*args)
    assert result.exit_code == 0, result.stdout
    assert pl.read_parquet(out).to_dict(as_series=False)["symbol"] == ["BTC"]


def test_export_format_parquet_needs_a_file_and_a_table(vth: Callable[..., Any]) -> None:
    assert _error(vth("export", BACKTEST, "--format", "parquet", "--json"))["code"] == (
        "CONFIG_ERROR"
    )
    result = vth("export", BACKTEST, "--what", "result", "--format", "parquet", "-o", "x", "--json")
    assert _error(result)["code"] == "CONFIG_ERROR"
    assert _error(vth("export", BACKTEST, "--format", "xml", "--json"))["code"] == "CONFIG_ERROR"


def test_export_a_backtest_has_one_step(vth: Callable[..., Any]) -> None:
    assert _error(vth("export", BACKTEST, "--step", "2", "--json"))["code"] == "CONFIG_ERROR"
    assert vth("export", BACKTEST, "--step", "0").exit_code == 2


def test_export_writes_nothing_without_out(vth: Callable[..., Any], tmp_path: Path) -> None:
    before = sorted(p.name for p in tmp_path.iterdir())
    result = vth("export", BACKTEST, "--what", "equity")
    assert result.stdout.startswith("datetime,equity\n")
    assert sorted(p.name for p in tmp_path.iterdir()) == before


# ---- runs delete --------------------------------------------------------------------------------


def test_delete_without_yes_and_no_terminal_deletes_nothing(
    vth: Callable[..., Any], store: Store
) -> None:
    result = vth("delete", BACKTEST, "--json")
    assert result.exit_code == 1
    assert _error(result)["code"] == "CONFIG_ERROR"
    assert "--yes" in _error(result)["message"]
    assert BACKTEST in _ids(store)


def test_delete_yes_deletes_the_run_a_prefix_names(vth: Callable[..., Any], store: Store) -> None:
    assert _data(vth("delete", "aaaa", "--yes", "--json")) == {"deleted": BACKTEST}
    assert BACKTEST not in _ids(store)


def test_delete_asks_on_a_terminal(
    vth: Callable[..., Any], store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runs_cmd, "_can_prompt", lambda env: True)
    refused = vth("delete", BACKTEST, "--json", input="n\n")
    assert refused.exit_code == 4
    assert _error(refused)["code"] == "CANCELLED"
    assert _error(refused)["message"] == "Cancelled. Nothing was changed."
    assert BACKTEST in _ids(store)
    assert f"Delete run {BACKTEST}" in refused.stderr
    assert _data(vth("delete", BACKTEST, "--json", input="y\n")) == {"deleted": BACKTEST}
    assert BACKTEST not in _ids(store)


def test_delete_through_the_gateway_needs_yes(home: Path, store: Store) -> None:
    shared = Shared(settings=load_settings({"VT_HOME": str(home)}).ensure(), store=store)
    refused = run_in_process(root_command(), ["runs", "delete", BACKTEST], shared=shared)
    assert refused["ok"] is False
    assert refused["error"]["code"] == "CONFIG_ERROR"
    assert BACKTEST in _ids(store)


# ---- the metrics line (Spec 16 section 17.5) ----------------------------------------------------

KEYS = set(metrics_line.KEYS)
ALPHAS = Path(__file__).resolve().parents[2] / "alphas"


def test_a_row_that_lacks_a_key_of_the_line_holds_it_as_null(vth: Callable[..., Any]) -> None:
    rows = {r["id"]: r["metrics"] for r in _data(vth("list", "--json"))["items"]}
    for run_id in (BACKTEST, OPTIMIZATION, COMPARE):
        assert set(rows[run_id]) >= KEYS
        assert _data(vth("show", run_id, "--json"))["run"]["metrics"] == rows[run_id]
    assert rows[BACKTEST] == {
        **dict.fromkeys(KEYS),
        "total_return": 0.1,
        "sharpe_ratio": 1.0,
    }
    assert rows[OPTIMIZATION] == {**dict.fromkeys(KEYS), "objective": "sharpe_ratio"}
    compared = _data(vth("compare", BACKTEST, COMPARE, "--json"))["metrics"]
    assert compared == {BACKTEST: rows[BACKTEST], COMPARE: rows[COMPARE]}
    listed = vth("list").stdout
    assert "Return +10.0 %  Sharpe 1.00  MDD -  Fee - / Turnover -  Win -" in listed
    (optimization,) = [line for line in listed.splitlines() if line.startswith(OPTIMIZATION)]
    assert optimization.endswith(" -")


def test_a_run_with_no_result_keeps_null_metrics(vth: Callable[..., Any], store: Store) -> None:
    store.create_run("9999aaaa0000bbbb", "backtest", {}, alpha="a1", dataset="d1")
    store.finish_run("9999aaaa0000bbbb", "failed", 1, error="boom")
    assert _data(vth("show", "9999", "--json"))["run"]["metrics"] is None
    assert "Return" not in vth("show", "9999").stdout
    # ``compare`` has an object per run, also for one with no result.
    both = _data(vth("compare", "9999", BACKTEST, "--json"))["metrics"]
    assert both["9999"] == dict.fromkeys(KEYS)


def test_every_step_holds_the_keys_and_shows_a_train_and_a_test_line(
    vth: Callable[..., Any],
) -> None:
    for command, key in (("show", "items"), ("steps", "steps")):
        data = _data(vth(command, OPTIMIZATION, "--json"))
        steps = data["steps"][key] if command == "show" else data[key]
        for step in steps:
            assert set(step["train_metrics"]) >= KEYS and set(step["test_metrics"]) >= KEYS
            assert step["train_metrics"]["fee_rate"] is None
        text = vth(command, OPTIMIZATION).stdout
        assert "Metrics line" in text
        assert "   1  train  Return -  Sharpe 2.00  MDD -" in text
        assert "   1  test   Return -  Sharpe 0.10  MDD -" in text


@pytest.fixture
def sample(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Any]:
    """``vth`` on a temporary home that holds the sample alpha and its dataset."""
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    home = tmp_path / "sample"
    (home / "alphas").mkdir(parents=True)
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    monkeypatch.setenv("HOME", str(tmp_path))
    runner = CliRunner()

    def run(*args: str) -> Any:
        result = runner.invoke(app, [*args, "--home", str(home)])
        assert result.exit_code == 0, result.stdout + result.stderr
        return result

    run("data", "sample", "--bars", "600")
    return run


BACKTEST_ARGS = ("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json")


def test_a_backtest_of_the_sample_shows_the_line_in_list_show_and_compare(
    sample: Callable[..., Any],
) -> None:
    ran = _data(sample(*BACKTEST_ARGS))
    other = _data(sample(*BACKTEST_ARGS, "--stop-loss", "0.03"))
    run_id, other_id = ran["run_id"], other["run_id"]
    engine = {key: ran["metrics"][key] for key in metrics_line.KEYS}
    assert all(value is not None for value in engine.values()), engine
    line = metrics_line.text(engine)

    (row,) = [r for r in _data(sample("runs", "list", "--json"))["items"] if r["id"] == run_id]
    shown = _data(sample("runs", "show", run_id, "--json"))["run"]["metrics"]
    compared = _data(sample("runs", "compare", run_id, other_id, "--json"))["metrics"]
    for metrics in (row["metrics"], shown, compared[run_id]):
        assert {key: metrics[key] for key in metrics_line.KEYS} == engine
    assert set(compared[other_id]) >= KEYS

    assert line in sample("runs", "list").stdout
    assert line in sample("runs", "show", run_id).stdout.splitlines()
    text = sample("runs", "compare", run_id, other_id).stdout
    assert f"{run_id}  {line}" in text
    assert f"{other_id}  Return " in text


def test_an_optimization_of_the_sample_shows_the_lines_of_its_steps(
    sample: Callable[..., Any],
) -> None:
    optimized = _data(
        sample(
            "optimize", "-a", "sample_momentum", "-d", "sample_panel",
            "-g", "lookback=10..20:10", "--json",
        )
    )  # fmt: skip
    items = _data(sample("runs", "show", optimized["run_id"], "--json"))["steps"]["items"]
    assert len(items) == 2
    text = sample("runs", "show", optimized["run_id"]).stdout
    for step in items:
        for split in ("train", "test"):
            metrics = step[f"{split}_metrics"]
            if metrics is not None:
                assert metrics_line.text(metrics) in text
        assert metrics_line.text(step["train_metrics"]) != metrics_line.text({})


# ---- the real command line ----------------------------------------------------------------------


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a person's own call (``--out`` and
# ``--output`` work only there). What the child prints is passed on.
TERMINAL = """\
import os, pty, sys
pid, fd = pty.fork()
if pid == 0:
    os.execv(sys.argv[1], sys.argv[1:])
while True:
    try:
        chunk = os.read(fd, 65536)
    except OSError:
        break
    if not chunk:
        break
    os.write(1, chunk)
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


def _cli(home: Path, *args: str, typed: bool = False) -> subprocess.CompletedProcess[str]:
    """``vth runs <args>`` in a new process; ``typed`` runs it on a new terminal."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env.update({"HOME": str(home.parent), "VT_HOME": str(home)})
    terminal = [sys.executable, "-c", TERMINAL] if typed else []
    return subprocess.run(
        [*terminal, sys.executable, "-m", "vector_trading.cli.main", "runs", *args],
        capture_output=True,
        text=True,
        env=env,
        stdin=subprocess.DEVNULL,
        timeout=120,
        check=False,
    )


def test_cli_list_since_show_order_by_and_export(home: Path, tmp_path: Path) -> None:
    listed = _cli(home, "list", "--since", "2026-02-01", "--json")
    assert listed.returncode == 0, listed.stderr
    assert json.loads(listed.stdout)["data"]["total"] == 2
    shown = _cli(home, "show", "cccc", "--order-by", "test_sharpe_ratio", "--desc", "--json")
    assert shown.returncode == 0, shown.stderr
    assert [s["rank"] for s in json.loads(shown.stdout)["data"]["steps"]["items"]] == [2, 3, 1]
    out = tmp_path / "equity.parquet"
    exported = _cli(
        home, "export", "cccc", "--step", "1", "--variant", "test", "-o", str(out), typed=True
    )
    assert exported.returncode == 0, exported.stdout + exported.stderr
    assert pl.read_parquet(out)["equity"].to_list() == [250.0, 251.0, 252.0]


def test_cli_delete_refuses_without_yes_then_deletes_with_it(home: Path, db: Path) -> None:
    refused = _cli(home, "delete", BACKTEST)
    assert refused.returncode == 1
    assert "--yes" in refused.stderr
    deleted = _cli(home, "delete", BACKTEST, "--yes", "--json")
    assert deleted.returncode == 0, deleted.stderr
    assert json.loads(deleted.stdout)["data"] == {"deleted": BACKTEST}
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM runs WHERE id=?", (BACKTEST,)).fetchone() == (0,)
    finally:
        conn.close()


# ---- UX11-05: runs list --query and where a run ran (ran_on) -------------------------------------


def test_list_query_matches_the_id_alpha_dataset_and_profile(
    vth: Callable[..., Any], db: Path
) -> None:
    conn = sqlite3.connect(db)
    conn.execute("UPDATE runs SET alpha='Mom_x', profile='binance_spot' WHERE id=?", (COMPARE,))
    conn.commit()
    conn.close()
    assert [r["id"] for r in _data(vth("list", "--query", "cccc", "--json"))["items"]] == [
        OPTIMIZATION
    ]
    found = _data(vth("list", "--query", "mom_X", "--json"))
    assert (found["total"], [r["id"] for r in found["items"]]) == (1, [COMPARE])
    assert _data(vth("list", "--query", "BINANCE", "--json"))["total"] == 1
    assert _data(vth("list", "--query", "d1", "--json"))["total"] == 3
    both = _data(vth("list", "--query", "a1", "--kind", "backtest", "--json"))
    assert [r["id"] for r in both["items"]] == [BACKTEST]


@pytest.mark.parametrize("text", ["%", "_", "a%1", "\\"])
def test_list_query_takes_wildcards_as_plain_text(vth: Callable[..., Any], text: str) -> None:
    assert _data(vth("list", "--query", text, "--json"))["total"] == 0


def test_store_query_is_bound_not_spliced(store: Store) -> None:
    total, _rows = store.list_runs(query="' OR 1=1 --")
    assert total == 0


def _worker_ran(home: Path, run_id: str, job_id: str, worker: str, name: str | None) -> None:
    from vector_trading.services.job_registry import JobRegistry

    settings = load_settings({"VT_HOME": str(home)})
    registry = JobRegistry(settings.data_dir)
    conn = sqlite3.connect(registry.path)
    conn.execute(
        "INSERT INTO jobs (id, caller, origin, command, kind, target, worker_id, placement, "
        "state, created, result_ref) VALUES (?, 'terminal', 'local', 'backtest', 'stream', ?, "
        "?, 'named', 'succeeded', '2026-01-01T00:00:00Z', ?)",
        (job_id, worker, worker, run_id),
    )
    conn.commit()
    conn.close()
    if name is None:
        return
    from vector_trading.services.remote.nodes import node_store

    node = {
        "id": worker, "name": name, "url": "https://worker.test:8443", "fingerprint": "ab" * 32,
        "public_key": "key", "device_id": "dev1", "version": "0.1.0", "protocol": 1,
    }  # fmt: skip
    node_store(home).add(node, "token")


def test_a_run_a_worker_ran_says_where_in_list_and_show(
    home: Path, vth: Callable[..., Any]
) -> None:
    _worker_ran(home, BACKTEST, "jb_0123456789ab", "nd_one", "gpu box")
    listed = {r["id"]: r for r in _data(vth("list", "--json"))["items"]}
    expected = {"worker_id": "nd_one", "name": "gpu box", "job_id": "jb_0123456789ab"}
    assert listed[BACKTEST]["ran_on"] == expected
    assert "ran_on" not in listed[OPTIMIZATION]  # it ran on the main
    shown = _data(vth("show", BACKTEST, "--json"))
    assert shown["run"]["ran_on"] == expected
    assert "ran_on" not in _data(vth("show", COMPARE, "--json"))["run"]
    text = vth("show", BACKTEST)
    assert text.exit_code == 0 and "gpu box (nd_one, job jb_0123456789ab)" in text.stdout


def test_a_worker_no_longer_known_is_named_by_its_id(home: Path, vth: Callable[..., Any]) -> None:
    _worker_ran(home, OPTIMIZATION, "jb_aaaaaaaaaaaa", "nd_gone", None)
    shown = _data(vth("show", OPTIMIZATION, "--json"))["run"]
    assert shown["ran_on"] == {
        "worker_id": "nd_gone",
        "name": "nd_gone",
        "job_id": "jb_aaaaaaaaaaaa",
    }


def test_reading_where_runs_ran_creates_no_file(home: Path, vth: Callable[..., Any]) -> None:
    settings = load_settings({"VT_HOME": str(home)})
    _data(vth("list", "--json"))
    _data(vth("show", BACKTEST, "--json"))
    assert not (settings.data_dir / "jobs.sqlite3").exists()
    assert not (home / "remote").exists()


# ---- FINAL-7505: the zone of the end of a run's period (end_zone) ----------------------------------


@pytest.mark.parametrize(
    ("end", "zone"),
    [("2024-04-30", "unknown"), ("2024-05-01T00:00:00Z", "known"), (None, None)],
)
def test_show_says_whether_the_zone_of_the_end_is_known(
    vth: Callable[..., Any], db: Path, end: str | None, zone: str | None
) -> None:
    conn = sqlite3.connect(db)
    inputs = json.dumps({"kind": "backtest", "to": end})
    conn.execute("UPDATE runs SET config_json=? WHERE id=?", (inputs, BACKTEST))
    conn.commit()
    stored = conn.execute("SELECT * FROM runs WHERE id=?", (BACKTEST,)).fetchone()
    shown = _data(vth("show", BACKTEST, "--json"))["run"]
    assert "end_zone" in shown and shown["end_zone"] == zone
    lines = [line.split() for line in vth("show", BACKTEST).stdout.splitlines()]
    assert (["end_zone", "unknown"] in lines) == (zone == "unknown")
    assert any(line[:1] == ["end_zone"] for line in lines) == (zone == "unknown")
    assert conn.execute("SELECT * FROM runs WHERE id=?", (BACKTEST,)).fetchone() == stored
    conn.close()


# ---- BACK-04: only a run with no live owner is marked interrupted ---------------------------------

DEAD = "0dead0dead0dead0"


def _plant_running(db: Path, run_id: str) -> None:
    """A ``running`` row whose process is gone: no process holds its lock."""
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO runs (id, kind, state, created, request_json) VALUES (?,?,?,?,?)",
        (run_id, "backtest", "running", "2026-03-01T00:00:00Z", "{}"),
    )
    conn.commit()
    conn.close()


@pytest.mark.parametrize("args", [("list", "--json"), ("show", DEAD, "--json")])
def test_list_and_show_mark_a_run_with_no_owner_interrupted(
    vth: Callable[..., Any], db: Path, args: tuple[str, ...]
) -> None:
    _plant_running(db, DEAD)
    _data(vth(*args))
    run = _data(vth("show", DEAD, "--json"))["run"]
    assert (run["state"], run["error"]) == ("failed", "interrupted")


def test_list_and_show_leave_a_run_whose_store_is_open_running(
    vth: Callable[..., Any], store: Store
) -> None:
    store.create_run(DEAD, "backtest", {})
    listed = {r["id"]: r for r in _data(vth("list", "--json"))["items"]}
    assert (listed[DEAD]["state"], listed[DEAD]["error"]) == ("running", None)
    assert _data(vth("show", DEAD, "--json"))["run"]["state"] == "running"


def test_another_runs_command_marks_nothing(vth: Callable[..., Any], db: Path) -> None:
    _plant_running(db, DEAD)
    assert vth("delete", BACKTEST, "--yes", "--json").exit_code == 0
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT state FROM runs WHERE id=?", (DEAD,)).fetchone() == ("running",)
    finally:
        conn.close()


# ---- BACK-05: a prefix that names two runs is the caller's error ---------------------------------


def test_a_prefix_that_names_two_runs_is_a_user_error(
    vth: Callable[..., Any], store: Store
) -> None:
    store.create_run("aaaa9999bbbb0000", "backtest", {})
    store.finish_run("aaaa9999bbbb0000", "succeeded", 1)
    for args in (("show", "aaaa"), ("delete", "aaaa", "--yes"), ("export", "aaaa")):
        result = vth(*args, "--json")
        assert result.exit_code == 1, (args, result.stdout)
        error = _error(result)
        assert error["code"] == "STORE_ERROR"
        assert error["message"] == (
            f"run id 'aaaa' matches more than one run ({BACKTEST}, aaaa9999bbbb0000). "
            "Type more of the id."
        )
    assert _ids(store) >= {BACKTEST, "aaaa9999bbbb0000"}


def test_the_kind_help_names_every_kind_the_store_writes() -> None:
    listing = root_command().commands["runs"].commands["list"]  # type: ignore[attr-defined]
    (kind,) = (p for p in listing.params if p.name == "kind")
    assert kind.help == "backtest, optimization, compare, strategy_fit or strategy_holdout."
