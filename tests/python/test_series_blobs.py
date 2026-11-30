"""Stored run series (``Store.finish_run``): a table as Parquet that reads back exactly, any other
series the zlib of its JSON, the same bytes as compressing them one by one, stored in the order
given and rolled back with the run update."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.series import JSON, PARQUET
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


#: The series of ``SERIES`` that are tables, stored as Parquet; the others stay zlib JSON.
TABLES = {"equity", "positions"}


def stored(path: Path, run_id: str) -> list[tuple[str, bytes]]:
    with sqlite3.connect(path) as db:
        rows = db.execute(
            "SELECT name, payload FROM run_series WHERE run_id=? ORDER BY rowid", (run_id,)
        )
        return [(name, bytes(payload)) for name, payload in rows]


def formats(path: Path, run_id: str) -> list[tuple[str, str]]:
    with sqlite3.connect(path) as db:
        rows = db.execute(
            "SELECT name, format FROM run_series WHERE run_id=? ORDER BY rowid", (run_id,)
        )
        return [(name, fmt) for name, fmt in rows]


@pytest.fixture
def store(tmp_path: Path) -> Store:
    store = Store(tmp_path / "runs.sqlite3")
    store.create_run("r_series01", "backtest", {"alpha": "a"})
    return store


def test_each_series_is_stored_as_compressing_it_alone_in_the_given_order(
    store: Store, tmp_path: Path
) -> None:
    store.finish_run("r_series01", "succeeded", 5, series=SERIES)
    path = tmp_path / "runs.sqlite3"
    expected = one_by_one(SERIES)
    assert [name for name, _ in stored(path, "r_series01")] == list(SERIES)
    assert formats(path, "r_series01") == [(n, PARQUET if n in TABLES else JSON) for n in SERIES]
    for name, blob in stored(path, "r_series01"):
        if name not in TABLES:
            assert blob == expected[name]
    for name, payload in SERIES.items():
        assert repr(store.get_series("r_series01", name)) == repr(payload)


def test_a_series_that_is_not_json_stores_nothing_of_the_run(store: Store, tmp_path: Path) -> None:
    with pytest.raises(TypeError):
        store.finish_run("r_series01", "succeeded", 5, series={**SERIES, "bad": {"x": [object()]}})
    assert stored(tmp_path / "runs.sqlite3", "r_series01") == []
    assert store.get_run("r_series01")["state"] != "succeeded"


def test_no_series_stores_none(store: Store, tmp_path: Path) -> None:
    store.finish_run("r_series01", "failed", 5, error="boom")
    assert stored(tmp_path / "runs.sqlite3", "r_series01") == []


# A job still storing its run when the server shuts down: the main thread has ended and the
# interpreter is waiting for the job's thread, so no thread pool takes new work.
AT_SHUTDOWN = """
import sys, threading, time
from vector_trading.services.store import Store

store = Store(__import__("pathlib").Path(sys.argv[1]))

def job():
    while threading.main_thread().is_alive():
        time.sleep(0.01)
    time.sleep(0.2)
    series = {"equity": {"equity": [1.0, 1.5]}, "trades": {"qty": []}}
    store.finish_run("r_series01", "succeeded", 5, series=series)

threading.Thread(target=job).start()
"""


def test_a_run_stored_while_the_process_shuts_down_keeps_its_series(
    store: Store, tmp_path: Path
) -> None:
    path = tmp_path / "runs.sqlite3"
    done = subprocess.run(
        [sys.executable, "-c", AT_SHUTDOWN, str(path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert "Error" not in done.stderr, done.stderr
    expected = one_by_one({"equity": {"equity": [1.0, 1.5]}, "trades": {"qty": []}})
    assert stored(path, "r_series01")[1] == ("trades", expected["trades"])
    assert formats(path, "r_series01") == [("equity", PARQUET), ("trades", JSON)]
    assert repr(store.get_series("r_series01", "equity")) == repr({"equity": [1.0, 1.5]})
    assert store.get_run("r_series01")["state"] == "succeeded"
