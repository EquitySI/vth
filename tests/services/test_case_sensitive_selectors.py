"""Instrument names keep their case: mixed-case names (``kPEPE.PERP``, a base58 ``solana:`` pool, an
all-lowercase ``eth:0x`` pool) are selected as written through ``ohlcv.panel``, ``ohlcv.select``,
``ohlcv.remove`` and alpha ``data=`` recipes, while tickers stored in capitals (``BTCUSDT``) still
match in any case and upper-case aliases (``KPEPE_HL``) still match. No network."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import polars as pl
import pytest

from vector_trading.errors import ConfigError, DataError
from vector_trading.host import recipe
from vector_trading.services import ohlcv
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import get_source
from vector_trading.services.sources.base import Http

POOL = "solana:Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE"
EVM = "eth:0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640"
STORED = ("kPEPE.PERP", POOL, EVM, "BTCUSDT", "KPEPE_HL")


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


def put(settings: Settings, symbol: str, suffix: str = "", market: str = "crypto") -> None:
    ohlcv.ingest(
        settings, daily(symbol), source="test", market=market, interval="1d", suffix=suffix
    )


@pytest.fixture
def store(tmp_path: Path) -> Settings:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    put(settings, "kPEPE", ".PERP")
    for name in STORED[1:]:
        put(settings, name)
    return settings


def instruments(summary: list[dict[str, object]]) -> list[object]:
    return sorted(str(r["instrument"]) for r in summary)


# ---- ohlcv.panel, select and remove ---------------------------------------------------------


def test_panel_selects_mixed_case_names_and_tickers_in_any_case(store: Settings) -> None:
    frame, summary = ohlcv.panel_frame(
        store,
        {"instruments": ["kPEPE.PERP", POOL, EVM, "btcusdt", "KPEPE_HL"], "interval": "1d"},
    )
    assert instruments(summary) == sorted(STORED)
    assert sorted(frame["symbol"].unique().to_list()) == sorted(STORED)


@pytest.mark.parametrize("wrong", ["kpepe.perp", "KPEPE.PERP", POOL.lower(), EVM.upper()])
def test_panel_refuses_a_mixed_case_name_in_another_case(store: Settings, wrong: str) -> None:
    with pytest.raises(DataError, match=f"{wrong} is not in the store"):
        ohlcv.panel_frame(store, {"instruments": ["kPEPE.PERP", wrong], "interval": "1d"})


def test_select_by_symbol_matches_as_written_and_tickers_in_any_case(store: Settings) -> None:
    def picked(symbols: list[str]) -> list[str]:
        rows = ohlcv.select(store, {"symbols": symbols}).collect()
        return sorted(rows["instrument"].unique().to_list())

    assert picked(["kPEPE"]) == ["kPEPE.PERP"]
    assert picked(["btcusdt", "kpepe_hl"]) == ["BTCUSDT", "KPEPE_HL"]
    assert picked([EVM, POOL]) == sorted([EVM, POOL])
    assert picked(["KPEPE", POOL.lower()]) == []


def test_remove_deletes_only_the_names_it_matches(store: Settings) -> None:
    assert ohlcv.remove(store, {"instruments": ["kpepe.perp"]}) == 0
    assert ohlcv.remove(store, {"instruments": ["kPEPE.PERP"]}) == 5
    assert ohlcv.remove(store, {"symbols": ["btcusdt"]}) == 5
    left = ohlcv.select(store, {}).collect()
    assert sorted(left["instrument"].unique().to_list()) == sorted([POOL, EVM, "KPEPE_HL"])


def test_both_spellings_stored_resolve_to_their_own_bars(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    put(settings, "kPEPE", ".PERP")
    put(settings, "KPEPE", ".PERP")
    _, upper = ohlcv.panel_frame(settings, {"instruments": ["KPEPE.PERP"], "interval": "1d"})
    assert instruments(upper) == ["KPEPE.PERP"]
    # the mixed spelling also finds the capitals (the rule every name had before)
    _, mixed = ohlcv.panel_frame(
        settings, {"instruments": ["kPEPE.PERP"], "interval": "1d", "align_to": "kPEPE.PERP"}
    )
    assert instruments(mixed) == ["KPEPE.PERP", "kPEPE.PERP"]
    assert [r["instrument"] for r in mixed if r["clock"]] == ["kPEPE.PERP"]


# ---- the names the crypto sources store ------------------------------------------------------


def offline() -> Http:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"no network in this test: {request.url}")

    return Http(transport=httpx.MockTransport(refuse))


def test_names_the_crypto_sources_store_are_selected_by_name(tmp_path: Path) -> None:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    hyperliquid = get_source("hyperliquid", offline())
    dex = get_source("dex", offline())
    perp = hyperliquid.normalize_symbol(" kPEPE ")
    put(settings, perp, hyperliquid.market("perp-usdc").suffix, "perp-usdc")
    pools = [dex.normalize_symbol(p) for p in ("SOLANA:" + POOL.split(":")[1], EVM)]
    for pool in pools:
        put(settings, pool, dex.market("pools").suffix, "pools")
    assert pools == [POOL, EVM]
    names = ["kPEPE.PERP", POOL, EVM]
    _, summary = ohlcv.panel_frame(settings, {"instruments": names, "interval": "1d"})
    assert instruments(summary) == sorted(names)
    _, summary = ohlcv.panel_frame(settings, recipe.validate({"instruments": names}))
    assert instruments(summary) == sorted(names)


# ---- data= recipes ---------------------------------------------------------------------------


def test_a_recipe_keeps_mixed_case_names_and_vendor_ids_as_written() -> None:
    data = recipe.validate({"instruments": [" kPEPE.PERP ", POOL, EVM, "KPEPE_HL"]})
    assert data["instruments"] == ["kPEPE.PERP", POOL, EVM, "KPEPE_HL"]


def test_a_recipe_still_reads_an_all_lowercase_ticker_in_capitals() -> None:
    assert recipe.validate({"instruments": ["btcusdt", "vn30f1m"]})["instruments"] == [
        "BTCUSDT",
        "VN30F1M",
    ]


def test_a_recipe_drops_repeats_but_keeps_two_spellings() -> None:
    data = recipe.validate(
        {"instruments": ["kPEPE.PERP", "kPEPE.PERP", "btcusdt", "BTCUSDT", "KPEPE.PERP"]}
    )
    assert data["instruments"] == ["kPEPE.PERP", "BTCUSDT", "KPEPE.PERP"]


@pytest.mark.parametrize(
    ("names", "key", "spelled"),
    [
        (["kPEPE.PERP", "BTCUSDT"], "btcusdt", "BTCUSDT"),
        (["kPEPE.PERP", "BTCUSDT"], "kPEPE.PERP", "kPEPE.PERP"),
        (["kPEPE.PERP", "BTCUSDT"], "KPEPE.PERP", "kPEPE.PERP"),
        (["kPEPE.PERP", "KPEPE.PERP"], "KPEPE.PERP", "KPEPE.PERP"),
        (["kPEPE.PERP", "KPEPE.PERP"], "kPEPE.PERP", "kPEPE.PERP"),
        ([EVM, POOL], EVM, EVM),
        ([EVM, POOL], POOL.lower(), POOL),
    ],
)
def test_read_at_and_align_to_take_the_spelling_of_their_instrument(
    names: list[str], key: str, spelled: str
) -> None:
    data = recipe.validate({"instruments": names, "read_at": {key: "1d"}, "align_to": key})
    assert data["read_at"] == {spelled: "1d"}
    assert data["align_to"] == spelled


@pytest.mark.parametrize(
    ("data", "text"),
    [
        ({"instruments": ["kPEPE.PERP"], "read_at": {"PEPE.PERP": "1d"}}, "not in the instruments"),
        ({"instruments": ["kPEPE.PERP"], "align_to": "kPEPE"}, "not in the instruments"),
        ({"instruments": ["kPEPE.PERP"], "read_at": {"kpepe.perp": "7m"}}, "unknown"),
    ],
)
def test_a_recipe_refuses_names_outside_its_instruments(data: dict[str, object], text: str) -> None:
    with pytest.raises(ConfigError, match=text):
        recipe.validate(data)


def test_a_recipe_builds_a_panel_of_its_names(store: Settings) -> None:
    data = recipe.validate(
        {
            "instruments": [" kPEPE.PERP ", POOL, EVM, "btcusdt", "KPEPE_HL"],
            "interval": "1d",
            "read_at": {"btcusdt": "1d"},
            "align_to": "kPEPE.PERP",
        }
    )
    _, summary = ohlcv.panel_frame(store, data)
    assert instruments(summary) == sorted(STORED)
    assert [r["instrument"] for r in summary if r["clock"]] == ["kPEPE.PERP"]
