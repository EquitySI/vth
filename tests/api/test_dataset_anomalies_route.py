"""``GET /api/v1/datasets/{id}/anomalies``: the spread and anomaly view over HTTP (CDATA-04)."""

from __future__ import annotations

import hashlib
import json
import pathlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services import data_migrate
from vector_trading.services.settings import load_settings

T0 = datetime(2024, 1, 1, tzinfo=UTC)
URL = "/api/v1/datasets/venues/anomalies"


def write_venues(home: pathlib.Path) -> pathlib.Path:
    """BTC_BINANCE closes 101, 102, 99 and BTC_HL 100, 100, 100 at hours 0 to 2."""
    rows = []
    for symbol, closes in (("BTC_BINANCE", [101.0, 102.0, 99.0]), ("BTC_HL", [100.0] * 3)):
        for i, close in enumerate(closes):
            rows.append(
                {"datetime": T0 + timedelta(hours=i), "symbol": symbol, "open": close,
                 "high": close * 1.001, "low": close * 0.999, "close": close, "volume": 10.0}
            )  # fmt: skip
    path = home / "data" / "venues.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(rows).with_columns(
        pl.col("datetime").cast(pl.Datetime("us", "UTC"))
    ).write_parquet(path)
    return path


@pytest.fixture
def home(tmp_path: pathlib.Path) -> pathlib.Path:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    write_venues(settings.home)
    assert (settings.data_dir / "venues.parquet").is_file()
    return tmp_path


@pytest.fixture
def api(home: pathlib.Path) -> Iterator[TestClient]:
    registry.clear()
    app = create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "none")
    with TestClient(app) as client:
        yield client
    registry.clear()


def test_the_route_returns_the_spread_of_a_against_b(api: TestClient) -> None:
    r = api.get(URL, params={"a": "BTC_BINANCE", "b": "BTC_HL"})
    assert r.status_code == 200, r.text
    out: dict[str, Any] = json.loads(r.text)  # strict JSON: the body has no NaN
    assert out["spread"]["bars"] == 3
    assert out["spread"]["mean"] == pytest.approx((100 + 200 - 100) / 3)
    assert out["coverage"]["both"] == 3
    assert out["zscore"]["look_ahead"] is True


def test_the_route_passes_the_period_and_thresholds(api: TestClient) -> None:
    params = {
        "a": "BTC_BINANCE", "b": "BTC_HL", "from": "2024-01-01T01:00:00Z",
        "to": "2024-01-01T02:00:00Z", "threshold_pct": 2, "z_threshold": 3,
        "max_points": 10, "max_anomalies": 5,
    }  # fmt: skip
    out = api.get(URL, params=params).json()
    assert out["coverage"]["both"] == 2
    assert out["thresholds"] == {"pct": 2.0, "z": 3.0}
    assert out["anomalies"]["by_kind"]["spike"] == 1  # 99 / 102 - 1 = -2.94 %


@pytest.mark.parametrize(
    ("params", "status", "text"),
    [
        ({"a": "BTC_BINANCE"}, 422, "query.b"),
        ({"a": "BTC_HL", "b": "BTC_HL"}, 422, "two different symbols"),
        ({"a": "BTC_BINANCE", "b": "NOPE"}, 422, "no symbol 'NOPE'"),
        ({"a": "BTC_BINANCE", "b": "BTC_HL", "threshold_pct": 0}, 422, "query.threshold_pct"),
        ({"a": "BTC_BINANCE", "b": "BTC_HL", "threshold_pct": "nan"}, 422, "threshold"),
        ({"a": "BTC_BINANCE", "b": "BTC_HL", "z_threshold": "inf"}, 422, "threshold"),
        ({"a": "BTC_BINANCE", "b": "BTC_HL", "max_points": 5001}, 422, "query.max_points"),
        ({"a": "BTC_BINANCE", "b": "BTC_HL", "max_anomalies": 0}, 422, "query.max_anomalies"),
        ({"a": "X" * 129, "b": "BTC_HL"}, 422, "query.a"),
    ],
)
def test_bad_requests_are_clear_errors(
    api: TestClient, params: dict[str, Any], status: int, text: str
) -> None:
    r = api.get(URL, params=params)
    assert r.status_code == status, r.text
    assert text in r.text


def test_an_unknown_dataset_is_an_error(api: TestClient) -> None:
    r = api.get("/api/v1/datasets/missing/anomalies", params={"a": "A", "b": "B"})
    assert r.status_code == 404
    assert "not found" in r.json()["error"]["message"]


def test_the_route_leaves_the_dataset_byte_identical(api: TestClient, home: pathlib.Path) -> None:
    path = home / "data" / "venues.parquet"
    # the first use of a home writes its sidecars; the route itself must write nothing
    data_migrate.ensure(load_settings({"VT_HOME": str(home)}))
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    names = sorted(p.name for p in path.parent.iterdir())
    assert api.get(URL, params={"a": "BTC_BINANCE", "b": "BTC_HL"}).status_code == 200
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert sorted(p.name for p in path.parent.iterdir()) == names


def test_a_paired_phone_cannot_reach_the_route(home: pathlib.Path) -> None:
    """In remote mode only the gateway routes answer; this one is a 404 like ``/stats``."""
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    with TestClient(app) as client:
        state: RemoteState = app.state.remote
        code = state.store.create_code(ttl_seconds=300)
        paired = client.post(
            "/api/v1/remote/pair",
            json={"code": code.code, "device_name": "phone", "platform": "ios"},
        )
        headers = {"Authorization": f"Bearer {paired.json()['token']}"}
        for path in (URL, "/api/v1/datasets/venues/stats"):
            r = client.get(path, params={"a": "BTC_BINANCE", "b": "BTC_HL"}, headers=headers)
            assert r.status_code == 404, path
