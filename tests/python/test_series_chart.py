"""The equity chart index (issue #479, part b): stored with a long equity table, it answers the
equity route with today's rule on buckets rounded up to whole blocks of 64 rows, and every case
it cannot answer falls back to the exact rows of ``downsample``."""

from __future__ import annotations

import json
import math
import random
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import series as forms
from vector_trading.services.series import (
    CHART_BLOCK,
    chart_of,
    downsample,
    downsample_sized,
    thin,
    thin_chart,
)
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}


def walk(rows: int, seed: int, *, ints: bool = False) -> dict[str, list[Any]]:
    """A seeded random walk with ties, None and signed zeros in its equity column."""
    rng = random.Random(seed)  # noqa: S311 - seeded test data
    level = 0.0
    equity: list[Any] = []
    for _ in range(rows):
        level = round(level + rng.choice([-1.0, 0.0, 1.0, 0.5]), 1)
        roll = rng.random()
        if roll < 0.01:
            equity.append(None)
        elif ints:
            equity.append(int(level))
        elif level == 0.0 and roll < 0.5:
            equity.append(-0.0)
        else:
            equity.append(level)
    return {"datetime": [str(i) for i in range(rows)], "equity": equity}


def expected(table: dict[str, list[Any]], max_points: int) -> dict[str, list[Any]]:
    n = len(table["equity"])
    size = max(1, -(-n * 4 // max_points))
    span = CHART_BLOCK * -(-size // CHART_BLOCK)
    return downsample_sized(table, "equity", span)


def chart(table: dict[str, list[Any]]) -> bytes:
    frame = forms.table_of(table)
    assert frame is not None
    built = chart_of(frame)
    assert built is not None
    return built


@pytest.mark.parametrize("ints", [False, True], ids=["float", "int"])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_the_index_answers_with_the_whole_block_rule(seed: int, ints: bool) -> None:
    table = walk(150_000 + seed * 7_777, seed, ints=ints)
    index = chart(table)
    rng = random.Random(seed)  # noqa: S311 - seeded test data
    n = len(table["equity"])
    answered = 0
    for max_points in [50, 200, 2000, *rng.sample(range(50, 2300), 8)]:
        got = thin_chart(index, max_points)
        if -(-n * 4 // max_points) < 16 * CHART_BLOCK:
            assert got is None, max_points
            continue
        answered += 1
        assert got is not None, max_points
        assert repr(got) == repr(expected(table, max_points)), max_points
        rows = got["datetime"]
        assert rows[0] == "0" and rows[-1] == table["datetime"][-1]
        assert len(rows) <= max_points + 4
    assert answered >= 3


def test_the_index_holds_at_most_four_rows_of_each_block() -> None:
    table = walk(100_000, 9)
    index = chart(table)
    import polars as pl

    found = pl.read_parquet(index)
    assert found.height <= 4 * math.ceil(100_000 / CHART_BLOCK)
    assert found.columns == ["datetime", "equity", "__row", "__block"]


@pytest.mark.parametrize(
    ("rows", "max_points"),
    [(150_000, 50_000), (40_000, 2000), (150_000, 160_000)],
    ids=["bucket under 16 blocks", "40,000 rows at 2000 points", "fewer rows than points"],
)
def test_the_index_declines_when_buckets_are_small(rows: int, max_points: int) -> None:
    assert thin_chart(chart(walk(rows, 4)), max_points) is None


@pytest.mark.parametrize(
    "table",
    [
        pytest.param({"equity": [1.0, math.nan] * 10_000}, id="nan key"),
        pytest.param({"equity": [1.0] * 16_383}, id="16,383 rows"),
        pytest.param({"value": [1.0] * 20_000}, id="no equity column"),
        pytest.param({"equity": [1.0] * 20_000, "__x": [1] * 20_000}, id="column __x"),
        pytest.param({"equity": ["a"] * 20_000}, id="text key"),
    ],
)
def test_no_index_is_built_where_it_could_not_answer(table: dict[str, list[Any]]) -> None:
    frame = forms.table_of(table)
    assert frame is not None
    assert chart_of(frame) is None


# -- through the store and the route ------------------------------------------------------------


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    registry.clear()
    yield tmp_path
    registry.clear()


def route(home: Path, run_id: str, points: list[int]) -> list[Any]:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    app = create_app(settings, web_dist=home / "no_ui", scheduler=False)
    with TestClient(app) as client:
        client.headers.update(HEADERS)
        out = []
        for max_points in points:
            got = client.get(f"/api/v1/runs/{run_id}/equity", params={"max_points": max_points})
            assert got.status_code == 200, got.text
            out.append(got.json())
        return out


def store_run(home: Path, run_id: str, table: dict[str, list[Any]]) -> Store:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    store = Store(settings.db_path)
    store.create_run(run_id, "backtest", {"alpha": "a"})
    store.finish_run(run_id, "succeeded", 1, series={"equity": table})
    return store


def test_the_route_answers_a_million_row_walk_from_the_index(home: Path) -> None:
    rng = random.Random(1_000_000)  # noqa: S311 - seeded test data
    level = 1.0
    equity = []
    for _ in range(1_000_000):
        level *= 1.0 + rng.gauss(0.0, 0.001)
        equity.append(level)
    table = {"datetime": list(range(1_000_000)), "equity": equity}
    store_run(home, "r_chart001", table).close()
    got = route(home, "r_chart001", [2000])
    assert got == [json.loads(json.dumps(expected(table, 2000)))]


def test_a_run_without_an_index_answers_with_the_exact_rows(home: Path) -> None:
    table = walk(40_000, 5)
    store = store_run(home, "r_chart002", table)
    assert store.get_series_chart("r_chart002", "equity") is not None
    store.close()
    with sqlite3.connect(load_settings({"VT_HOME": str(home)}).db_path) as db:
        db.execute("UPDATE run_series SET chart=NULL WHERE run_id='r_chart002'")
    points = [50, 2000]
    exact = [json.loads(json.dumps(downsample(table, "equity", p))) for p in points]
    assert route(home, "r_chart002", points) == exact


def test_the_route_falls_back_where_the_index_declines(home: Path) -> None:
    table = walk(40_000, 6)
    store_run(home, "r_chart003", table).close()
    got = route(home, "r_chart003", [50, 50_000])
    frame = forms.table_of(table)
    assert got[1] == json.loads(json.dumps(thin(frame, "equity", 50_000)))
    assert got[1] == json.loads(json.dumps(downsample(table, "equity", 50_000)))
    assert got[0] == json.loads(json.dumps(expected(table, 50)))
