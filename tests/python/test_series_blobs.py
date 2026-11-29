"""Stored run series (``Store.finish_run``): each one the zlib of its JSON, the same bytes as
compressing them one by one, stored in the order given and rolled back with the run update."""

from __future__ import annotations

import json
import sqlite3
import zlib
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.store import Store

SERIES: dict[str, Any] = {
    "equity": {"datetime": ["2024-01-01T01:00:00Z"] * 3, "equity": [1.0, 1.5, None]},
    "trades": {"datetime": [], "qty": []},
    "positions": {
        "datetime": [f"2024-01-01T{h:02d}:00:00Z" for h in range(24)] * 50,
        "weight": [i / 7 for i in range(1200)],
    },
    "steps": [{"step": 1, "score": 0.5}],
}


def one_by_one(series: dict[str, Any]) -> dict[str, bytes]:
    return {name: zlib.compress(json.dumps(p).encode("utf-8"), 6) for name, p in series.items()}


def stored(path: Path, run_id: str) -> list[tuple[str, bytes]]:
    with sqlite3.connect(path) as db:
        rows = db.execute(
            "SELECT name, payload FROM run_series WHERE run_id=? ORDER BY rowid", (run_id,)
        )
        return [(name, bytes(payload)) for name, payload in rows]


@pytest.fixture
def store(tmp_path: Path) -> Store:
    store = Store(tmp_path / "runs.sqlite3")
    store.create_run("r_series01", "backtest", {"alpha": "a"})
    return store


def test_each_series_is_stored_as_compressing_it_alone_in_the_given_order(
    store: Store, tmp_path: Path
) -> None:
    store.finish_run("r_series01", "succeeded", 5, series=SERIES)
    expected = one_by_one(SERIES)
    assert stored(tmp_path / "runs.sqlite3", "r_series01") == list(expected.items())
    for name, payload in SERIES.items():
        assert store.get_series("r_series01", name) == payload


def test_a_series_that_is_not_json_stores_nothing_of_the_run(store: Store, tmp_path: Path) -> None:
    with pytest.raises(TypeError):
        store.finish_run("r_series01", "succeeded", 5, series={**SERIES, "bad": {"x": [object()]}})
    assert stored(tmp_path / "runs.sqlite3", "r_series01") == []
    assert store.get_run("r_series01")["state"] != "succeeded"


def test_no_series_stores_none(store: Store, tmp_path: Path) -> None:
    store.finish_run("r_series01", "failed", 5, error="boom")
    assert stored(tmp_path / "runs.sqlite3", "r_series01") == []
