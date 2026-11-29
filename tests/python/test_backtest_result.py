"""``BacktestResult`` carries its run identity and writes itself to Parquet (Spec 10 section 6).

A result holds ``alpha_name``, ``params``, ``data_fingerprint`` and ``engine_version``.
``to_parquet(directory)`` writes ``equity.parquet``, ``trades.parquet``, ``positions.parquet`` and
``result.json`` directly in the directory; the files read back equal to the result.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from panels import make_panel

import vector_trading
from vector_trading import _core
from vector_trading.host import registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store
from vector_trading.ta import clear_custom

PROFILES = Path(vector_trading.__file__).resolve().parent / "profiles"

ALPHA = """
from vector_trading import register_alpha, ta


@register_alpha(name="result_mom")
def result_mom(df, lookback: int = 10, ema_span: int = 20, top_pct: float = 0.5):
    trend = df["close"] > ta.ts_ema(df["close"], span=ema_span)
    ranks = ta.cs_rank(df["close"].pct_change(lookback))
    return ((ranks >= (1.0 - top_pct)) & trend) * 1.0
"""

DATASET = "result_panel"
TABLES = ("equity", "trades", "positions")
UTC_NS = pl.Datetime("ns", "UTC")

SPOT: dict[str, Any] = {
    "market_id": "binance_spot",
    "currency": "USDT",
    "timezone": "UTC",
    "trading_sessions": ["00:00-24:00"],
    "trading_days_per_year": 365,
    "allow_short": False,
    "lot_size": 0.01,
    "min_notional": 5.0,
    "taker_fee_bps": 10.0,
}


@pytest.fixture
def settings(tmp_path: Path) -> Iterator[Settings]:
    """A temporary home with one alpha file, a profile and a generated sample dataset."""
    registry.clear()
    clear_custom()
    home = tmp_path / "home"
    (home / "alphas").mkdir(parents=True)
    (home / "alphas" / "result.py").write_text(ALPHA)
    (home / "profiles").mkdir()
    shutil.copy(PROFILES / "binance_spot.yaml", home / "profiles" / "result_prof.yaml")
    found = load_settings({"VT_HOME": str(home)}).ensure()
    data_service.generate_sample(found, DATASET, symbols=3, bars_per_symbol=300)
    yield found
    registry.clear()


@pytest.fixture
def run(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> tuple[dict[str, Any], Any]:
    """A real backtest through the service; returns its output and the ``BacktestResult``."""
    seen: list[Any] = []
    real = _core.simulate

    def spy(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        seen.append(result)
        return result

    monkeypatch.setattr(backtest_service._core, "simulate", spy)
    store = Store(settings.db_path)
    try:
        request = {
            "alpha": "result_mom",
            "dataset": DATASET,
            "profile": "result_prof",
            "params": {"lookback": 5},
            "check": False,
        }
        out = backtest_service.run_backtest(settings, store, request)
    finally:
        store.close()
    assert len(seen) == 1
    return out, seen[0]


def _dataset_file(settings: Settings) -> Path:
    return settings.data_dir / f"{DATASET}.parquet"


def _simulate(weight: float, **kwargs: Any) -> Any:
    df = make_panel([("A", h, 100.0 + h) for h in range(1, 31)])
    config = _core.BacktestConfig(
        slippage_bps=0.0, check=False, record_positions=kwargs.pop("record_positions", True)
    )
    weights = df["close"] * 0.0 + weight
    return _core.simulate(df, weights, _core.MarketProfile(**SPOT), config=config, **kwargs)


def _read_back(directory: Path, result: Any) -> None:
    """Every table file reads back with the result's columns, dtypes and values."""
    for table in TABLES:
        columns = getattr(result, table)
        path = directory / f"{table}.parquet"
        if columns is None:
            assert not path.exists()
            continue
        frame = pl.read_parquet(path)
        assert frame.columns == list(columns)
        assert frame.to_dict(as_series=False) == columns
        for name, dtype in frame.schema.items():
            if name in ("datetime", "price_time"):
                assert dtype == UTC_NS, name
            elif name in ("symbol", "side", "reason", "fill_id", "client_id", "rule"):
                assert dtype == pl.String, name
            else:
                assert dtype == pl.Float64, name
    expected = {k: v for k, v in result.to_dict().items() if k not in TABLES}
    expected["files"] = {
        t: (f"{t}.parquet" if getattr(result, t) is not None else None) for t in TABLES
    }
    assert json.loads((directory / "result.json").read_text()) == expected


def test_a_real_run_carries_the_four_identity_attributes(
    settings: Settings, run: tuple[dict[str, Any], Any]
) -> None:
    _, result = run
    digest = hashlib.sha256(_dataset_file(settings).read_bytes()).hexdigest()
    assert result.alpha_name == "result_mom"
    assert result.params == {"lookback": 5, "ema_span": 20, "top_pct": 0.5}
    assert result.data_fingerprint == "vt1:" + digest
    assert result.engine_version == "0.1.0" == vector_trading.__version__ == _core.__version__


def test_the_service_output_reports_the_result_identity(
    run: tuple[dict[str, Any], Any],
) -> None:
    out, result = run
    assert out["alpha_name"] == result.alpha_name
    assert out["params"] == result.params
    assert out["data_fingerprint"] == result.data_fingerprint
    assert out["engine_version"] == result.engine_version


def test_to_dict_carries_the_identity(run: tuple[dict[str, Any], Any]) -> None:
    _, result = run
    d = result.to_dict()
    assert d["alpha_name"] == "result_mom"
    assert d["params"] == {"lookback": 5, "ema_span": 20, "top_pct": 0.5}
    assert d["data_fingerprint"] == result.data_fingerprint
    assert d["engine_version"] == "0.1.0"


def test_to_parquet_of_a_real_run_reads_back_equal(
    tmp_path: Path, run: tuple[dict[str, Any], Any]
) -> None:
    _, result = run
    assert result.trades["symbol"], "the run should trade"
    directory = tmp_path / "export" / "nested"
    assert result.to_parquet(directory) is None
    assert sorted(p.name for p in directory.iterdir()) == [
        "equity.parquet",
        "positions.parquet",
        "result.json",
        "trades.parquet",
    ]
    _read_back(directory, result)


def test_empty_tables_read_back_with_their_schema(tmp_path: Path) -> None:
    result = _simulate(0.0)
    assert result.trades["symbol"] == []
    result.to_parquet(str(tmp_path))
    trades = pl.read_parquet(tmp_path / "trades.parquet")
    assert trades.height == 0
    assert trades.schema["datetime"] == UTC_NS
    assert trades.schema["pnl"] == pl.Float64
    _read_back(tmp_path, result)


def test_without_positions_no_positions_file_is_left(tmp_path: Path) -> None:
    (tmp_path / "positions.parquet").write_bytes(b"old export")
    (tmp_path / "notes.txt").write_text("mine")
    result = _simulate(1.0, record_positions=False)
    assert result.positions is None
    result.to_parquet(tmp_path)
    assert not (tmp_path / "positions.parquet").exists()
    assert (tmp_path / "notes.txt").read_text() == "mine"
    _read_back(tmp_path, result)


def test_a_symlinked_target_is_replaced_and_its_target_kept(tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("keep")
    directory = tmp_path / "out"
    directory.mkdir()
    for name in ("equity.parquet", "result.json", ".trades.parquet.tmp"):
        (directory / name).symlink_to(outside)
    result = _simulate(1.0)
    result.to_parquet(directory)
    assert outside.read_text() == "keep"
    assert not (directory / "equity.parquet").is_symlink()
    assert not (directory / ".trades.parquet.tmp").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out", "outside.txt"]
    _read_back(directory, result)


def test_a_failed_export_raises_and_leaves_no_partial_file(tmp_path: Path) -> None:
    (tmp_path / "trades.parquet").mkdir()
    result = _simulate(1.0)
    with pytest.raises(_core.DataError, match=r"trades\.parquet"):
        result.to_parquet(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["equity.parquet", "trades.parquet"]


def test_simulate_without_identity_records_none() -> None:
    result = _simulate(1.0)
    assert result.alpha_name is None
    assert result.params == {}
    assert result.data_fingerprint is None
    assert result.engine_version == _core.__version__
