"""Stored series formats (issue #479): a table is stored as Parquet and reads back as exactly the
values stored, anything else stays zlib JSON byte for byte, the version 3 upgrade only adds
columns and keeps its copy, and the equity route answers a table with the rows ``downsample``
keeps."""

from __future__ import annotations

import json
import math
import random
import sqlite3
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

from vector_trading.errors import StoreError
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import series as forms
from vector_trading.services.series import downsample, pick_rows, thin
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}


def exact(value: Any) -> str:
    """Equal texts mean equal values, Python types, column order, -0.0 and NaN included."""
    return repr(value)


def as_json(value: Any) -> Any:
    """What the zlib JSON form reads back as."""
    return json.loads(json.dumps(value))


def stored(path: Path, run_id: str) -> dict[str, tuple[bytes, str | None, bytes | None]]:
    with sqlite3.connect(path) as db:
        rows = db.execute(
            "SELECT name, payload, format, chart FROM run_series WHERE run_id=?", (run_id,)
        ).fetchall()
    return {name: (bytes(p), fmt, chart) for name, p, fmt, chart in rows}


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
    opened = Store(tmp_path / "runs.sqlite3")
    opened.create_run("r_format01", "backtest", {"alpha": "a"})
    yield opened
    opened.close()


# -- the exact round trip -----------------------------------------------------------------------

FLOATS = [0.0, -0.0, 1.5, -2.25, math.inf, -math.inf, math.nan, 5e-324, 1.7976931348623157e308]
INTS = [0, 1, -1, 2**63 - 1, -(2**63), 42]
TEXTS = ["", "a", "é", "日本", "x" * 40]


def random_payload(rng: random.Random) -> dict[str, list[Any]]:
    rows = rng.randint(1, 30)
    payload: dict[str, list[Any]] = {}
    for c in range(rng.randint(1, 5)):
        pool: list[Any] = rng.choice([FLOATS, INTS, [True, False], TEXTS, [None]])
        if rng.random() < 0.2:
            pool = pool + rng.choice([FLOATS, INTS, [True, False], TEXTS])  # mixed: JSON
        column = [rng.choice(pool) if rng.random() > 0.2 else None for _ in range(rows)]
        payload[rng.choice(["equity", "datetime", "w", "", "é"]) + str(c)] = column
    return payload


def test_random_payloads_read_back_exactly_in_both_formats(store: Store, tmp_path: Path) -> None:
    rng = random.Random(479)  # noqa: S311 - seeded test data
    formats: set[str | None] = set()
    for i in range(300):
        series = {f"s{j}": random_payload(rng) for j in range(3)}
        run_id = f"r_rand{i:05d}"
        store.create_run(run_id, "backtest", {"alpha": "a"})
        store.finish_run(run_id, "succeeded", 1, series=series)
        rows = stored(tmp_path / "runs.sqlite3", run_id)
        for name, payload in series.items():
            assert exact(store.get_series(run_id, name)) == exact(as_json(payload)), payload
            formats.add(rows[name][1])
            if rows[name][1] == forms.JSON:
                assert rows[name][0] == zlib.compress(json.dumps(payload).encode("utf-8"), 6)
    assert formats == {forms.JSON, forms.PARQUET}


@pytest.mark.parametrize(
    "payload",
    [
        {"x": [1, 2.5]},
        {"x": [True, 1]},
        {"x": [-math.inf, 0, False]},
        {"x": [[1]]},
        {"x": [2**63]},
        {"x": ["\ud800"]},
        {"x": [1.0], "y": [1.0, 2.0]},
        {"x": []},
        {"": [1.0]},
        [{"step": 1, "score": 0.5}],
        {"x": (1.0,)},
    ],
    ids=repr,
)
def test_what_parquet_cannot_hold_exactly_stays_json(
    store: Store, tmp_path: Path, payload: Any
) -> None:
    store.finish_run("r_format01", "succeeded", 1, series={"s": payload})
    blob, fmt, chart = stored(tmp_path / "runs.sqlite3", "r_format01")["s"]
    assert fmt == forms.JSON and chart is None
    assert blob == zlib.compress(json.dumps(payload).encode("utf-8"), 6)
    if "\ud800" not in json.dumps(payload):
        assert exact(store.get_series("r_format01", "s")) == exact(as_json(payload))


def test_a_table_is_stored_as_parquet_and_read_as_a_table(store: Store, tmp_path: Path) -> None:
    payload = {"datetime": ["2024-01-01T01:00:00Z", "t2"], "equity": [1.0, None], "n": [1, 2]}
    store.finish_run("r_format01", "succeeded", 1, series={"equity": payload})
    assert stored(tmp_path / "runs.sqlite3", "r_format01")["equity"][1] == forms.PARQUET
    found = store.get_series_table("r_format01", "equity")
    assert isinstance(found, pl.DataFrame)
    assert found.schema == {"datetime": pl.String, "equity": pl.Float64, "n": pl.Int64}
    assert exact(store.get_series("r_format01", "equity")) == exact(payload)


def test_a_row_without_a_format_reads_as_json(store: Store, tmp_path: Path) -> None:
    payload = {"equity": [1.0, 2.0]}
    with sqlite3.connect(tmp_path / "runs.sqlite3") as db:
        db.execute(
            "INSERT INTO run_series (run_id, name, payload) VALUES (?,?,?)",
            ("r_format01", "equity", zlib.compress(json.dumps(payload).encode(), 6)),
        )
    assert store.get_series("r_format01", "equity") == payload
    assert store.get_series_table("r_format01", "equity") == payload
    assert store.get_series_chart("r_format01", "equity") is None


def test_an_unknown_format_is_a_store_error_naming_it(store: Store, tmp_path: Path) -> None:
    with sqlite3.connect(tmp_path / "runs.sqlite3") as db:
        db.execute(
            "INSERT INTO run_series (run_id, name, payload, format) VALUES (?,?,?,?)",
            ("r_format01", "equity", b"\x00", "arrow+lz4"),
        )
    for read in (store.get_series, store.get_series_table):
        with pytest.raises(StoreError, match=r"r_format01.*'equity'.*'arrow\+lz4'"):
            read("r_format01", "equity")


def test_a_failed_finish_stores_no_series(store: Store, tmp_path: Path) -> None:
    table = {"equity": [float(i) for i in range(20_000)]}
    with pytest.raises(TypeError):
        store.finish_run(
            "r_format01", "succeeded", 1, series={"equity": table, "bad": {"x": [object()]}}
        )
    assert stored(tmp_path / "runs.sqlite3", "r_format01") == {}


# -- thinning a table ---------------------------------------------------------------------------

KEYS = st.one_of(
    st.lists(st.one_of(st.none(), st.sampled_from([0.0, -0.0, 1.0, -1.0, 2.5])), max_size=300),
    st.lists(st.one_of(st.none(), st.floats(allow_nan=False, width=64)), max_size=300),
    st.lists(st.one_of(st.none(), st.integers(-3, 3)), max_size=300),
    st.lists(st.one_of(st.none(), st.integers(-(2**63), 2**63 - 1)), max_size=300),
)


@settings(max_examples=400, deadline=None)
@given(values=KEYS, max_points=st.integers(4, 120))
def test_thinning_a_table_keeps_the_rows_of_downsample(values: list[Any], max_points: int) -> None:
    payload = {"datetime": [str(i) for i in range(len(values))], "equity": values}
    frame = forms.table_of(payload)
    if frame is None:
        return  # an empty table, or a column of None only and no type
    assert exact(thin(frame, "equity", max_points)) == exact(
        downsample(payload, "equity", max_points)
    )


@settings(max_examples=300, deadline=None)
@given(values=KEYS, size=st.integers(1, 70))
def test_pick_rows_is_the_rule_of_downsample_sized(values: list[Any], size: int) -> None:
    payload = {"row": list(range(len(values))), "equity": values}
    frame = forms.table_of(payload)
    if frame is None or frame["equity"].dtype not in (pl.Float64, pl.Int64):
        return
    assert (
        pick_rows(frame["equity"], size) == forms.downsample_sized(payload, "equity", size)["row"]
    )


def test_a_nan_key_is_thinned_by_downsample() -> None:
    values = [1.0, math.nan, 0.5, 3.0] * 30
    payload = {"t": list(range(120)), "equity": values}
    frame = forms.table_of(payload)
    assert frame is not None
    assert exact(thin(frame, "equity", 20)) == exact(downsample(payload, "equity", 20))


def test_json_is_thinned_by_downsample() -> None:
    payload: dict[str, list[Any]] = {"t": list(range(100)), "equity": [1, 2.5] * 50}
    assert thin(payload, "equity", 10) == downsample(payload, "equity", 10)


# -- the equity route and the upgrade -----------------------------------------------------------


def equity_table(rows: int, seed: int) -> dict[str, list[Any]]:
    rng = random.Random(seed)  # noqa: S311 - seeded test data
    level = 1.0
    equity: list[Any] = []
    for _ in range(rows):
        level *= 1.0 + rng.gauss(0.0, 0.01)
        equity.append(level if rng.random() > 0.01 else None)
    return {
        "datetime": [f"2024-01-01T00:{i // 60 % 60:02d}:{i % 60:02d}Z" for i in range(rows)],
        "equity": equity,
        "drawdown": [0.0 if v is None else -v / 10 for v in equity],
    }


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Path]:
    registry.clear()
    yield tmp_path
    registry.clear()


def client_for(home: Path) -> TestClient:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    client = TestClient(create_app(settings, web_dist=home / "no_ui", scheduler=False))
    client.headers.update(HEADERS)
    return client


def bodies(home: Path, run_id: str, points: list[int]) -> list[Any]:
    with client_for(home) as client:
        out = []
        for max_points in points:
            got = client.get(f"/api/v1/runs/{run_id}/equity", params={"max_points": max_points})
            assert got.status_code == 200, got.text
            out.append(got.json())
        return out


@pytest.mark.parametrize("rows", [40, 3_000, 15_000])
def test_the_equity_route_returns_the_rows_of_downsample(home: Path, rows: int) -> None:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    table = equity_table(rows, rows)
    store = Store(settings.db_path)
    store.create_run("r_route001", "backtest", {"alpha": "a"})
    store.finish_run("r_route001", "succeeded", 1, series={"equity": table})
    assert store.get_series_chart("r_route001", "equity") is None  # under 16,384 rows
    store.close()
    points = [50, 2000, 50_000]
    expected = [as_json(downsample(table, "equity", p)) for p in points]
    assert bodies(home, "r_route001", points) == expected


def make_version_2(path: Path, payload: dict[str, list[Any]]) -> None:
    """A version 2 file (the migrations 0001 and 0002) holding one run with a zlib JSON equity
    series, as the store wrote it before version 3."""
    root = Path(forms.__file__).with_name("migrations")
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, "
                 "applied_at TEXT NOT NULL)")  # fmt: skip
    for version in (1, 2):
        sql = next(root.glob(f"{version:04d}_*.sql")).read_text(encoding="utf-8")
        conn.executescript(sql)
        conn.execute("INSERT INTO schema_migrations VALUES (?, '2026-11-01T00:00:00Z')", (version,))
    conn.execute(
        "INSERT INTO runs (id, kind, alpha, state, created, request_json) "
        "VALUES ('r_old00001', 'backtest', 'a', 'succeeded', '2026-11-01T00:00:00Z', '{}')"
    )
    conn.execute(
        "INSERT INTO run_series (run_id, name, payload) VALUES (?,?,?)",
        ("r_old00001", "equity", zlib.compress(json.dumps(payload).encode("utf-8"), 6)),
    )
    conn.commit()
    conn.close()


def test_a_version_2_file_upgrades_keeps_its_copy_and_reads_as_before(home: Path) -> None:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    table = equity_table(5_000, 2)
    make_version_2(settings.db_path, table)
    before = [as_json(downsample(table, "equity", p)) for p in (50, 2000)]
    with sqlite3.connect(settings.db_path) as db:
        rows_before = db.execute("SELECT run_id, name, payload FROM run_series").fetchall()

    store = Store(settings.db_path)
    copy = settings.db_path.with_name(settings.db_path.name + ".v2.bak")
    assert copy.exists()
    with sqlite3.connect(copy) as db:
        assert db.execute("SELECT run_id, name, payload FROM run_series").fetchall() == rows_before
    with sqlite3.connect(settings.db_path) as db:
        assert [r[0] for r in db.execute("SELECT version FROM schema_migrations")] == [
            1,
            2,
            3,
            4,
            5,
            6,
            7,
            8,
            9,
            10,
        ]
        after = db.execute("SELECT run_id, name, payload, format, chart FROM run_series")
        assert after.fetchall() == [(*rows_before[0], None, None)]
    assert exact(store.get_series("r_old00001", "equity")) == exact(table)
    store.close()
    assert bodies(home, "r_old00001", [50, 2000]) == before
