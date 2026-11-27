"""Instrument names keep their case: mixed-case names (``kPEPE.PERP``, a base58 ``solana:`` pool)
are selected as written through ``ohlcv.panel`` and alpha ``data=`` recipes, while tickers stored
in capitals (``BTCUSDT``) still match in any case. No network."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from vector_trading.host import recipe
from vector_trading.services import ohlcv
from vector_trading.services.settings import Settings, load_settings

POOL = "solana:Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE"
STORED = ("kPEPE.PERP", POOL, "BTCUSDT", "KPEPE_HL")


def daily(symbol: str, count: int = 5) -> pl.DataFrame:
    ends = [datetime(2024, 1, 2, tzinfo=UTC) + timedelta(days=i) for i in range(count)]
    close = [100.0 + i for i in range(count)]
    return pl.DataFrame(
        {
            "datetime": ends,
            "symbol": [symbol] * count,
            "open": close,
            "high": [c + 1.0 for c in close],
            "low": [c - 1.0 for c in close],
            "close": close,
            "volume": [10.0] * count,
        },
        schema={
            "datetime": pl.Datetime("us", "UTC"),
            "symbol": pl.String,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
        },
    )


@pytest.fixture
def store(tmp_path: Path) -> Settings:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    for name in STORED:
        ohlcv.ingest(settings, daily(name), source="test", market="crypto", interval="1d")
    return settings


def test_panel_selects_mixed_case_names_and_tickers_in_any_case(store: Settings) -> None:
    frame, summary = ohlcv.panel_frame(
        store, {"instruments": ["kPEPE.PERP", POOL, "btcusdt", "KPEPE_HL"], "interval": "1d"}
    )
    assert sorted(r["instrument"] for r in summary) == sorted(STORED)
    assert sorted(frame["symbol"].unique().to_list()) == sorted(STORED)


def test_a_recipe_keeps_the_case_of_its_names(store: Settings) -> None:
    data = recipe.validate(
        {
            "instruments": [" kPEPE.PERP ", POOL, "btcusdt"],
            "interval": "1d",
            "read_at": {"btcusdt": "1d"},
            "align_to": "kPEPE.PERP",
        }
    )
    assert data["instruments"] == ["kPEPE.PERP", POOL, "BTCUSDT"]
    assert data["read_at"] == {"BTCUSDT": "1d"}
    assert data["align_to"] == "kPEPE.PERP"
    _, summary = ohlcv.panel_frame(store, data)
    assert sorted(r["instrument"] for r in summary) == sorted(["kPEPE.PERP", POOL, "BTCUSDT"])
    assert [r["instrument"] for r in summary if r["clock"]] == ["kPEPE.PERP"]
