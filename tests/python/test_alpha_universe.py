"""An alpha's universe (Spec 27 section 15.7, D-132): the recipe, the resolve rule, the fit rule,
the panel built from market datasets, and the commands that write a universe into an alpha.

Every market dataset here is written to a temporary home; nothing reads the network.
"""

from __future__ import annotations

import ast
import copy
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import moved_profiles
import polars as pl
import pytest
from fake_vendor import serve

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.errors import ConfigError
from vector_trading.host import recipe, registry
from vector_trading.services import alphas as alpha_service
from vector_trading.services import dataset_meta, markets, ohlcv, symbol_lists, universe
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES
from vector_trading.services.sources.base import Market, Source

pytestmark = pytest.mark.integration


def _stand_in(source_id: str, name: str) -> type[Source]:
    """What the installed ``bybit`` and ``okx`` packages tell the broker markets: a name, and the
    currency and time zone of the two markets. The universe never fetches from them here."""
    markets_ = tuple(
        Market(m, m, "crypto", "USDT", "UTC", ("1m", "1d")) for m in ("spot-usdt", "perp-usdt")
    )
    return type(f"{name}StandIn", (Source,), {"id": source_id, "name": name, "markets": markets_})


@pytest.fixture(autouse=True)
def the_source_packages(monkeypatch: pytest.MonkeyPatch) -> None:
    serve(monkeypatch, "binance", "dnse")
    len(SOURCES)  # read the installed ones first
    for source_id, name in (("bybit", "Bybit"), ("okx", "OKX")):
        monkeypatch.setitem(SOURCES, source_id, _stand_in(source_id, name))


# ---- the markets as the lists hold them -------------------------------------------------------


def entry(
    symbol: str,
    value: float | None,
    rank: int | None,
    *,
    name: str | None = None,
    category: str | None = None,
    source_market: str = "spot-usdt",
) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "name": name or symbol,
        "category": category,
        "rank": rank,
        "value_per_day": value,
        "source_market": source_market,
    }


def market_symbols(market_id: str, symbols: list[dict[str, Any]]) -> dict[str, Any]:
    market = markets.get(market_id)
    return {
        "id": market.id,
        "broker": market.broker,
        "broker_name": market.broker_name,
        "type": market.type,
        "currency": "VND" if market.broker == "dnse" else "USDT",
        "symbols": symbols,
        "default_count": len(symbols),
        "added": [],
        "removed": [],
        "changed": None,
        "downloaded": {"1m": [], "1d": []},
    }


LISTS: dict[str, dict[str, Any]] = {
    "binance_spot": market_symbols(
        "binance_spot",
        [
            entry("BTCUSDT", 900.0, 1, name="Bitcoin", category="Layer 1"),
            entry("ETHUSDT", 500.0, 2, name="Ether", category="Layer 1"),
            entry("DOGEUSDT", 300.0, 3, name="Dogecoin", category="Meme"),
            entry("PEPEUSDT", 100.0, 4, name="Pepe", category="Meme"),
            entry("USDCUSDT", 100.0, 5, name="USD Coin", category="Stable"),
            entry("TONUSDT", None, None, name="Toncoin", category="Layer 1"),
        ],
    ),
    "binance_perp": market_symbols(
        "binance_perp",
        [
            entry("BTCUSDT", 2000.0, 1, source_market="perp-usdt"),
            entry("ETHUSDT", 1000.0, 2, source_market="perp-usdt"),
            entry("SOLUSDT", 400.0, 3, source_market="perp-usdt"),
        ],
    ),
    "dnse_stock": market_symbols(
        "dnse_stock",
        [
            entry("VCB", 800e9, 1, name="Vietcombank", category="Banks", source_market="hose"),
            entry("FPT", 700e9, 2, name="FPT Corp", category="Technology", source_market="hose"),
            entry("MBB", 400e9, 3, name="MB Bank", category="Banks", source_market="hose"),
            entry("VHM", 50e9, 4, name="Vinhomes", category="Real estate", source_market="hose"),
            entry("SHS", 20e9, 5, name="SHS Securities", category="Brokers", source_market="hnx"),
        ],
    ),
}


def universe_of(**patch: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "bar": "1d",
        "markets": ["binance_spot"],
        "filter": {"search": "", "categories": [], "top": None, "min_value": None},
        "include": [],
        "exclude": [],
    }
    filter_patch = patch.pop("filter", {})
    body.update(patch)
    body["filter"] = {**body["filter"], **filter_patch}
    return body


def chosen(settings: Settings | None = None, **patch: Any) -> list[str]:
    found = universe.resolve(settings, universe_of(**patch), lists=LISTS)
    return [row["key"] for row in found]


# ---- resolve (the cases of the design's resolve.test.ts) ---------------------------------------


def test_resolve_is_empty_with_no_filter_and_no_ticks_beyond_the_list_order() -> None:
    every = chosen()
    assert every == [
        "binance_spot:BTCUSDT",
        "binance_spot:ETHUSDT",
        "binance_spot:DOGEUSDT",
        "binance_spot:PEPEUSDT",
        "binance_spot:USDCUSDT",
        "binance_spot:TONUSDT",  # a null traded value sorts after every value
    ]


def test_resolve_takes_the_first_n_of_each_market_in_the_order_of_the_universe() -> None:
    found = chosen(markets=["binance_spot", "binance_perp"], filter={"top": 2})
    assert found == [
        "binance_spot:BTCUSDT",
        "binance_spot:ETHUSDT",
        "binance_perp:BTCUSDT",
        "binance_perp:ETHUSDT",
    ]
    assert chosen(markets=["binance_perp", "binance_spot"], filter={"top": 1}) == [
        "binance_perp:BTCUSDT",
        "binance_spot:BTCUSDT",
    ]


def test_resolve_applies_search_category_and_min_value_before_top() -> None:
    banks = chosen(markets=["dnse_stock"], filter={"categories": ["Banks"], "top": 2})
    assert banks == ["dnse_stock:VCB", "dnse_stock:MBB"]
    assert chosen(markets=["dnse_stock"], filter={"search": "vinhomes"}) == ["dnse_stock:VHM"]
    assert chosen(markets=["dnse_stock"], filter={"search": "vh"}) == ["dnse_stock:VHM"]
    rich = chosen(markets=["dnse_stock"], filter={"min_value": 100e9})
    assert rich == ["dnse_stock:VCB", "dnse_stock:FPT", "dnse_stock:MBB"]
    # top counts what the other filters left: the first two of the two memes, not of the market
    memes = chosen(filter={"categories": ["Meme"], "top": 5})
    assert memes == ["binance_spot:DOGEUSDT", "binance_spot:PEPEUSDT"]


def test_resolve_search_ignores_case_and_looks_at_the_name_too() -> None:
    assert chosen(filter={"search": "btc"}) == ["binance_spot:BTCUSDT"]
    assert chosen(filter={"search": "BITCOIN"}) == ["binance_spot:BTCUSDT"]
    assert chosen(filter={"search": "  coin "}) == [
        "binance_spot:BTCUSDT",
        "binance_spot:DOGEUSDT",
        "binance_spot:USDCUSDT",
        "binance_spot:TONUSDT",
    ]


def test_resolve_a_null_value_never_passes_min_value_and_sorts_after_every_value() -> None:
    assert "binance_spot:TONUSDT" not in chosen(filter={"min_value": 0})
    assert chosen(filter={"top": 6})[-1] == "binance_spot:TONUSDT"
    ties = chosen(filter={"min_value": 100, "categories": ["Meme", "Stable"]})
    # PEPEUSDT and USDCUSDT trade the same: the better rank comes first
    assert ties == ["binance_spot:DOGEUSDT", "binance_spot:PEPEUSDT", "binance_spot:USDCUSDT"]


def test_resolve_breaks_ties_of_value_and_rank_by_symbol() -> None:
    lists = {
        "binance_spot": market_symbols(
            "binance_spot",
            [
                entry("ZZZUSDT", None, None),
                entry("AAAUSDT", None, None),
                entry("MMMUSDT", 5.0, None),
            ],
        )
    }
    found = universe.resolve(None, universe_of(), lists=lists)
    assert [row["symbol"] for row in found] == ["MMMUSDT", "AAAUSDT", "ZZZUSDT"]


def test_resolve_include_adds_a_listed_symbol_and_exclude_removes_one() -> None:
    found = chosen(
        filter={"top": 2},
        include=["binance_spot:PEPEUSDT"],
        exclude=["binance_spot:BTCUSDT"],
    )
    assert found == ["binance_spot:ETHUSDT", "binance_spot:PEPEUSDT"]
    # a symbol the filter finds and the person ticked is found once
    assert chosen(filter={"top": 1}, include=["binance_spot:BTCUSDT"]) == ["binance_spot:BTCUSDT"]
    # an exclude of a key that is not chosen changes nothing
    assert chosen(filter={"top": 1}, exclude=["binance_spot:PEPEUSDT"]) == ["binance_spot:BTCUSDT"]


def test_resolve_refuses_an_include_that_is_not_a_symbol_of_a_list_naming_it() -> None:
    with pytest.raises(ConfigError, match="binance_spot:MATICUSDT"):
        chosen(include=["binance_spot:MATICUSDT"])
    with pytest.raises(ConfigError, match="bybit_spot:BTCUSDT"):  # a market the universe lacks
        chosen(include=["bybit_spot:BTCUSDT"])


def test_resolve_gives_every_row_its_market_symbol_and_entry() -> None:
    found = universe.resolve(None, universe_of(filter={"top": 1}), lists=LISTS)
    assert found == [
        {
            "key": "binance_spot:BTCUSDT",
            "market": "binance_spot",
            "symbol": "BTCUSDT",
            "entry": LISTS["binance_spot"]["symbols"][0],
        }
    ]


# ---- the recipe -------------------------------------------------------------------------------


def test_recipe_holds_instruments_or_a_universe_never_both() -> None:
    with pytest.raises(ConfigError, match="never both"):
        recipe.validate({"instruments": ["BTCUSDT"], "universe": universe_of()})
    with pytest.raises(ConfigError, match="never both"):
        registry.register_alpha(name="both", data={"instruments": ["X"], "universe": universe_of()})
    assert recipe.validate({"instruments": ["btcusdt"]}) == {"instruments": ["BTCUSDT"]}


def test_recipe_universe_is_written_in_full_with_its_defaults() -> None:
    plain = recipe.validate({"universe": {"bar": "1d", "markets": ["binance_spot"]}})
    assert plain == {"universe": universe_of()}
    full = universe_of(
        bar="1m",
        markets=["binance_spot", "dnse_stock"],
        filter={"search": "btc", "categories": ["Banks"], "top": 20, "min_value": 5e6},
        include=["binance_spot:TONUSDT"],
        exclude=["binance_spot:USDCUSDT"],
    )
    assert recipe.validate({"universe": copy.deepcopy(full)}) == {"universe": full}


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"bar": "5m"}, "bar"),
        ({"bar": None}, "bar"),
        ({"markets": []}, "markets"),
        ({"markets": "binance_spot"}, "markets"),
        ({"markets": [3]}, "markets"),
        ({"filter": {"top": 0}}, "top"),
        ({"filter": {"top": True}}, "top"),
        ({"filter": {"top": 2.5}}, "top"),
        ({"filter": {"min_value": -1}}, "min_value"),
        ({"filter": {"min_value": "5"}}, "min_value"),
        ({"filter": {"categories": "Banks"}}, "categories"),
        ({"filter": {"search": 3}}, "search"),
        ({"filter": {"colour": "red"}}, "colour"),
        ({"include": ["BTCUSDT"]}, "include"),
        ({"include": "binance_spot:BTCUSDT"}, "include"),
        ({"exclude": ["binance_spot:"]}, "exclude"),
        ({"flavour": 1}, "flavour"),
    ],
)
def test_recipe_universe_refuses_what_it_cannot_read_naming_the_field(
    patch: dict[str, Any], message: str
) -> None:
    body = universe_of()
    for key, value in patch.items():
        if key == "filter":
            body["filter"] = {**body["filter"], **value}
        else:
            body[key] = value
    with pytest.raises(ConfigError, match=message):
        recipe.validate({"universe": body})


def test_a_universe_recipe_read_without_running_is_the_registered_one() -> None:
    from vector_trading.host import spec as spec_mod

    body = universe_of(markets=["binance_spot", "binance_spot"], filter={"top": 5})
    source = (
        "from vector_trading import register_alpha\n\n"
        f"@register_alpha(name='uni', data={{'universe': {body!r}}})\n"
        "def uni(df, k: int = 2):\n    return df\n"
    )
    loaded = registry.load_source(source, "uni.py")[0]
    tree = ast.parse(source)
    fn, call = alpha_service.register_alpha_defs(tree, "uni")[0]
    declared = spec_mod.declared_in(fn, call)
    assert declared["data"] == loaded.data == recipe.validate({"universe": body})
    assert declared["params"] == loaded.params and declared["declared"] is False


def test_recipe_universe_takes_no_other_key_beside_it() -> None:
    with pytest.raises(ConfigError, match="interval"):
        recipe.validate({"universe": universe_of(), "interval": "1d"})
    with pytest.raises(ConfigError, match="universe"):
        recipe.validate({"universe": ["binance_spot"]})


def test_recipe_universe_repeats_are_kept_once() -> None:
    body = universe_of(
        markets=["binance_spot", "binance_spot"],
        include=["binance_spot:TONUSDT", "binance_spot:TONUSDT"],
    )
    out = recipe.validate({"universe": body})["universe"]
    assert out["markets"] == ["binance_spot"]
    assert out["include"] == ["binance_spot:TONUSDT"]


def test_recipe_universe_checks_its_markets_against_the_eight_broker_markets() -> None:
    universe.check(universe_of(markets=["binance_spot", "dnse_stock"]))
    with pytest.raises(ConfigError, match="not_a_market"):
        universe.check(universe_of(markets=["not_a_market"]))
    with pytest.raises(ConfigError, match="binance_perp"):  # a key of a market the universe lacks
        universe.check(universe_of(include=["binance_perp:BTCUSDT"]))


# ---- the fit rule (D-132) ---------------------------------------------------------------------


def test_fit_a_profile_fits_when_every_market_has_its_currency_and_time_zone(
    tmp_path: Path,
) -> None:
    s = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    moved_profiles.put(s.profiles_dir, "binance_perp", "vn_stock_hose", "vn_futures_vn30")
    crypto = universe_of(markets=["binance_spot", "bybit_perp", "okx_spot"])
    assert universe.currency_of(crypto) == "USDT"
    fits = universe.fitting_profiles(s, crypto)
    assert "binance_spot" in fits and "binance_perp" in fits
    assert not any(p.startswith("vn_") for p in fits)
    vietnam = universe_of(markets=["dnse_stock", "dnse_futures"])
    assert universe.currency_of(vietnam) == "VND"
    assert set(universe.fitting_profiles(s, vietnam)) >= {"vn_stock_hose", "vn_futures_vn30"}
    assert "binance_spot" not in universe.fitting_profiles(s, vietnam)


def test_fit_markets_of_two_currencies_fit_no_profile_and_have_no_currency(
    tmp_path: Path,
) -> None:
    s = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    mixed = universe_of(markets=["binance_spot", "dnse_stock"])
    assert universe.currency_of(mixed) is None
    assert universe.fitting_profiles(s, mixed) == []


def test_fit_check_refuses_a_profile_that_does_not_fit_naming_the_markets(tmp_path: Path) -> None:
    s = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    moved_profiles.put(s.profiles_dir, "vn_stock_hose")
    mixed = universe_of(markets=["binance_spot", "dnse_stock", "okx_perp"])
    with pytest.raises(ConfigError) as caught:
        universe.check_fit(s, {"universe": mixed}, "binance_spot")
    text = str(caught.value)
    assert "dnse_stock" in text and "binance_spot" in text and "VND" in text
    assert "okx_perp" not in text  # it has the profile's currency and time zone
    universe.check_fit(s, {"universe": universe_of(markets=["okx_perp"])}, "binance_spot")
    universe.check_fit(s, {"instruments": ["BTCUSDT"]}, "vn_stock_hose")  # not a universe
    universe.check_fit(s, None, "vn_stock_hose")


def test_fit_a_run_lists_the_venues_the_profile_was_not_made_for(tmp_path: Path) -> None:
    s = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    spec = type(
        "Spec", (), {"data": {"universe": universe_of(markets=["binance_spot", "bybit_perp"])}}
    )
    lines = universe.assumptions(s, spec, "binance_spot", {}, lists=LISTS_FOR_RUN)
    assert len(lines) == 1
    assert "binance_spot" in lines[0] and "bybit_perp" in lines[0]
    made_for_all = type("Spec", (), {"data": {"universe": universe_of(markets=["binance_spot"])}})
    named = {"dataset": "other"}  # a run that names its dataset does not read the universe
    assert universe.assumptions(s, spec, "binance_spot", named, lists=LISTS_FOR_RUN) == []
    assert universe.assumptions(s, made_for_all, "binance_spot", {}, lists=LISTS_FOR_RUN) == []
    assert universe.assumptions(s, type("Spec", (), {"data": None}), "binance_spot", {}) == []


LISTS_FOR_RUN = {
    **LISTS,
    "bybit_perp": market_symbols(
        "bybit_perp", [entry("BTCUSDT", 1.0, 1, source_market="perp-usdt")]
    ),
}


# ---- a temporary home with two downloaded market datasets --------------------------------------

DAYS = 130
FIRST = datetime(2024, 1, 2, tzinfo=UTC)  # the end of the first daily bar


def _bars(symbol: str, seed: int) -> pl.DataFrame:
    """A deterministic daily walk of DAYS bars (no randomness: the seed shifts a sine)."""
    import math

    closes = [
        100.0 + 10 * math.sin((day + seed) / 7.0) + day * 0.05 * (seed % 3) for day in range(DAYS)
    ]
    return pl.DataFrame(
        {
            "datetime": [FIRST + timedelta(days=d) for d in range(DAYS)],
            "symbol": [symbol] * DAYS,
            "open": [c - 0.2 for c in closes],
            "high": [c + 1.0 for c in closes],
            "low": [c - 1.0 for c in closes],
            "close": closes,
            "volume": [1000.0 + d for d in range(DAYS)],
        }
    ).cast({"datetime": pl.Datetime("ns", "UTC")})


def write_market(
    s: Settings,
    market_id: str,
    symbols: list[str],
    *,
    bar: str = "1d",
    listed: list[str] | None = None,
) -> None:
    """The downloaded dataset ``<market>_<bar>`` and the list file of the market, as the
    download of a list writes them."""
    market = markets.get(market_id)
    source_market = market.source_markets[0]
    frame = pl.concat([_bars(sym, n + len(market_id)) for n, sym in enumerate(symbols)])
    described = dataset_meta.download(
        [
            {
                "source": market.broker,
                "market": source_market,
                "symbols": symbols,
                "assigned_symbols": symbols,
                "scale": None,
            }
        ],
        interval=bar,
        request={"start": None, "end": None, "symbols": symbols},
        skipped=[],
        live=False,
    )
    described.update(kind="market", market_id=market_id, source=market.broker, market=source_market)
    dataset_meta.save(s.data_dir / f"{market_id}_{bar}.parquet", frame, described)
    names = listed or symbols
    rows = [
        entry(sym, 1000.0 - 10 * n, n + 1, source_market=source_market)
        for n, sym in enumerate(names)
    ]
    path = symbol_lists.path_of(s, market_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "schema": symbol_lists.SCHEMA,
                "id": market_id,
                "ranked": "2026-12-08T09:00:00Z",
                "default": names,
                "symbols": rows,
                "changed": None,
            }
        )
    )


class Home:
    """A temporary home with Binance spot and Bybit spot downloaded at 1d: both USDT, both UTC."""

    def __init__(self, tmp_path: Path) -> None:
        self.settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
        write_market(self.settings, "binance_spot", ["BTCUSDT", "ETHUSDT", "DOGEUSDT"])
        write_market(self.settings, "bybit_spot", ["BTCUSDT", "ETHUSDT", "SOLUSDT"])

    def run(self, *argv: str) -> dict[str, Any]:
        shared = runner.Shared(settings=self.settings)
        return runner.run_in_process(root_command(), list(argv), shared=shared)

    def ok(self, *argv: str) -> dict[str, Any]:
        envelope = self.run(*argv)
        assert envelope["ok"], envelope
        return envelope["data"]

    def error(self, *argv: str) -> dict[str, Any]:
        envelope = self.run(*argv)
        assert not envelope["ok"], envelope
        return envelope["error"]

    def new(self, universe: dict[str, Any], name: str = "wide", template: str = "cross_sectional"):
        return self.ok(
            "alphas", "new", name, "--template", template, "--data",
            json.dumps({"universe": universe}),
        )  # fmt: skip

    def source(self, name: str) -> str:
        return (self.settings.alphas_dir / f"{name}.py").read_text()


@pytest.fixture
def home(tmp_path: Path) -> Home:
    registry.clear()
    found = Home(tmp_path)
    yield found
    registry.clear()


BOTH = universe_of(
    markets=["binance_spot", "bybit_spot"],
    filter={"top": 2},
)


# ---- the commands: new, show, list, save ---------------------------------------------------------


def test_alphas_new_with_a_universe_answers_with_the_profiles_that_fit_and_the_currency(
    home: Home,
) -> None:
    moved_profiles.put(home.settings.profiles_dir, "vn_stock_hose")
    made = home.new(BOTH)
    assert made["name"] == "wide" and made["universe"] == BOTH
    assert made["currency"] == "USDT"
    assert "binance_spot" in made["profiles"] and "vn_stock_hose" not in made["profiles"]
    assert made["path"].endswith("wide.py")
    source = home.source("wide")
    assert '"universe": {' in source and '"top": 2' in source and '"min_value": None' in source
    shown = home.ok("alphas", "show", "wide")
    assert shown["universe"] == BOTH and shown["data"] == {"universe": BOTH}
    listed = {row["name"]: row for row in home.ok("alphas", "list")["items"]}
    assert listed["wide"]["universe"] == BOTH


def test_alphas_new_with_markets_of_two_currencies_has_no_currency_and_no_profile(
    home: Home,
) -> None:
    mixed = home.new(universe_of(markets=["binance_spot", "dnse_stock"]), "mixed", "blank")
    assert mixed["currency"] is None and mixed["profiles"] == []


def test_alphas_new_refuses_an_unknown_market_a_taken_name_and_the_wrong_template(
    home: Home,
) -> None:
    unknown = home.error(
        "alphas", "new", "odd", "--data", json.dumps({"universe": universe_of(markets=["nope"])})
    )
    assert "nope" in unknown["message"] and "binance_spot" in unknown["message"]
    spread = home.error(
        "alphas", "new", "odd", "--template", "spread", "--data", json.dumps({"universe": BOTH})
    )
    assert "spread" in spread["message"] and "cross_sectional" in spread["message"]
    both = home.error(
        "alphas", "new", "odd", "--data",
        json.dumps({"universe": BOTH, "instruments": ["BTCUSDT"]}),
    )  # fmt: skip
    assert "never both" in both["message"]
    assert not (home.settings.alphas_dir / "odd.py").exists()


@pytest.mark.parametrize("template", ["blank", "trend", "mean_reversion", "cross_sectional"])
def test_every_template_of_a_universe_creates_an_alpha_that_loads(
    home: Home, template: str
) -> None:
    home.new(BOTH, "tpl", template)
    spec = registry.ALPHAS.get("tpl")
    assert spec is not None and spec.data == {"universe": BOTH}


def test_alphas_save_data_changes_only_the_data_line_of_the_decorator(home: Home) -> None:
    home.new(BOTH)
    before = home.source("wide")
    other = universe_of(markets=["bybit_spot"], bar="1d", filter={"top": 1, "min_value": 5.5},
                        include=["bybit_spot:SOLUSDT"], exclude=["bybit_spot:ETHUSDT"])  # fmt: skip
    saved = home.ok("alphas", "save", "wide", "--data", json.dumps({"universe": other}))
    assert saved["universe"] == other and saved["currency"] == "USDT"
    assert "bybit_spot" in saved["profiles"] or "binance_spot" in saved["profiles"]
    after = home.source("wide")
    assert after != before
    # what is before the data block and what follows it are the same bytes
    head, tail = before.index("    data={"), before.index("\n)\ndef wide")
    assert after.startswith(before[:head]) and after.endswith(before[tail:])
    assert home.ok("alphas", "show", "wide")["universe"] == other
    assert saved["import_error"] is None


def test_alphas_save_data_adds_the_data_of_an_alpha_that_has_none(home: Home) -> None:
    home.ok("alphas", "new", "plain", "--template", "momentum")
    before = home.source("plain")
    home.ok("alphas", "save", "plain", "--data", json.dumps({"universe": BOTH}))
    after = home.source("plain")
    start = after.index(",\n    data={")
    block_end = after.index("\n)\n", start)
    assert after[:start] + after[block_end:] == before.replace('")\n', '"\n)\n', 1)
    shown = home.ok("alphas", "show", "plain")
    assert shown["universe"] == BOTH and shown["description"] == "Buy what rose, if the trend is up"


def data_literal(source: str) -> Any:
    """The ``data=`` of the decorator of a generated alpha, read as a literal (never run)."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.keyword) and node.arg == "data":
            return ast.literal_eval(node.value)
    raise AssertionError("no data= in the source")


@pytest.mark.parametrize(
    "search",
    ['a"b', "a\\b", "line\nbreak", "tab\t", "naïve 😀", "\ud800", '"""', "'''", "#; import os"],
)
def test_a_filter_text_is_written_into_the_source_as_the_same_text_and_no_code(
    search: str,
) -> None:
    body = universe_of(markets=["binance_spot"], filter={"search": search, "categories": [search]})
    given = recipe.validate({"universe": body})
    source = alpha_service.render_with_data("tricky", "blank", given)
    assert data_literal(source) == given  # read back as the same recipe, from the literal alone
    assert not [
        n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Import) and n.col_offset
    ]


def test_alphas_save_data_follows_the_if_match_and_takes_one_of_a_file_or_data(
    home: Home,
) -> None:
    made = home.new(BOTH)
    stale = home.error(
        "alphas", "save", "wide", "--data", json.dumps({"universe": BOTH}), "--if-match", "0" * 16
    )
    assert "changed on disk" in stale["message"]
    saved = home.ok(
        "alphas", "save", "wide", "--data", json.dumps({"universe": BOTH}),
        "--if-match", made["etag"],
    )  # fmt: skip
    assert saved["etag"] == made["etag"]  # the same universe: the same file
    file = home.settings.alphas_dir / "wide.py"
    both = home.error("alphas", "save", "wide", str(file), "--data", json.dumps({"universe": BOTH}))
    assert both["code"] == "USAGE"
    neither = home.error("alphas", "save", "wide")
    assert neither["code"] == "USAGE"
    instruments = home.error("alphas", "save", "wide", "--data", json.dumps({"instruments": ["X"]}))
    assert "universe" in instruments["message"]


def test_alphas_save_data_reads_a_file_only_on_a_persons_terminal(
    home: Home, tmp_path: Path
) -> None:
    home.new(BOTH)
    secret = tmp_path / "universe.json"
    secret.write_text(json.dumps({"universe": universe_of(markets=["bybit_spot"])}))
    before = home.source("wide")
    refused = home.error("alphas", "save", "wide", "--data", f"@{secret}")
    assert "--data names a file only on a command a person types" in refused["message"]
    assert home.source("wide") == before  # nothing was read, nothing written


def test_rewrite_data_keeps_every_other_byte_of_a_hand_written_file() -> None:
    first = "@register_alpha(\n    name='a',  # the first\n    data={'instruments': ['X']},\n)\n"
    second = "@register_alpha(name='b', data={'instruments': ['Y']}, tags=('t',))\n"
    old = (
        "from vector_trading import register_alpha\n\n\n"
        f"{first}def a(df):\n    return df['close']\n\n\n"
        f"{second}def b(df):\n    return df['close']\n"
    )
    new = alpha_service.rewrite_data(old, "b", {"universe": BOTH})
    assert new.startswith(old[: old.index(second)])  # a is untouched
    assert new.endswith(", tags=('t',))\ndef b(df):\n    return df['close']\n")
    assert "'instruments': ['Y']" not in new and '"universe": {' in new
    again = alpha_service.rewrite_data(old, "a", {"universe": BOTH})
    assert again.endswith(f"{second}def b(df):\n    return df['close']\n")  # b is untouched
    assert "# the first" in again and "'instruments': ['X']" not in again
    compile(new, "<t>", "exec")
    compile(again, "<t>", "exec")
    with pytest.raises(ConfigError, match="found 0"):
        alpha_service.rewrite_data(old, "missing", {"universe": BOTH})
    for bare in (
        "@register_alpha()\ndef c(df):\n    return df['close']\n",
        "@register_alpha(name='c',\n)\ndef c(df):\n    return df['close']\n",
        "@register_alpha(name='c')\ndef c(df):\n    return df['close']\n",
        "@register_alpha(\n    name='c'\n)\ndef c(df):\n    return df['close']\n",
    ):
        added = alpha_service.rewrite_data(bare, "c", {"universe": BOTH})
        compile(added, "<t>", "exec")
        assert added.count("data={") == 1 and ("name='c'" in bare) == ("name='c'" in added)
        assert "\n\n)" not in added


# ---- the run -----------------------------------------------------------------------------------


def test_a_run_with_no_dataset_builds_one_panel_of_the_chosen_symbols_and_runs(
    home: Home,
) -> None:
    home.new(BOTH)
    result = home.ok("backtest", "-a", "wide")
    assert result["dataset"] == "data_wide"
    shown = home.ok("data", "show", "data_wide")
    # the top 2 of each list; BTCUSDT and ETHUSDT are in both: renamed, every one of them
    assert shown["symbols"] == [
        "BTCUSDT_BINANCE_SPOT",
        "BTCUSDT_BYBIT_SPOT",
        "ETHUSDT_BINANCE_SPOT",
        "ETHUSDT_BYBIT_SPOT",
    ]
    assert shown["kind"] == "panel" and shown["interval"] == "1d"
    by_name = {i["name"]: i for i in shown["instruments"]}
    assert by_name["BTCUSDT_BYBIT_SPOT"]["source"] == "bybit"
    assert by_name["ETHUSDT_BINANCE_SPOT"]["source"] == "binance"
    assert by_name["BTCUSDT_BYBIT_SPOT"]["vendor_symbol"] == "BTCUSDT"
    assert result["metrics"] is not None and result["profile"] == "binance_spot"
    frame = pl.read_parquet(home.settings.data_dir / "data_wide.parquet")
    assert frame.height == 4 * DAYS


def test_a_name_only_one_market_gives_keeps_its_plain_name(home: Home) -> None:
    home.new(universe_of(markets=["binance_spot", "bybit_spot"], include=["bybit_spot:SOLUSDT"],
                         filter={"search": "doge"}), "mixed_names", "trend")  # fmt: skip
    home.ok("backtest", "-a", "mixed_names")
    symbols = home.ok("data", "show", "data_mixed_names")["symbols"]
    assert symbols == ["DOGEUSDT", "SOLUSDT"]


def test_a_run_lists_the_venues_the_profile_was_not_made_for(home: Home) -> None:
    home.new(BOTH)
    lines = home.ok("backtest", "-a", "wide")["assumptions"]
    unlike = [line for line in lines if "was not made for" in line]
    assert len(unlike) == 1 and unlike[0].split("not made for ")[1].startswith("bybit_spot:")
    home.new(universe_of(markets=["binance_spot"], filter={"top": 2}), "one", "trend")
    assert not [x for x in home.ok("backtest", "-a", "one")["assumptions"] if "not made" in x]


def test_a_profile_that_does_not_fit_the_universe_is_refused_naming_the_markets(
    home: Home,
) -> None:
    home.new(BOTH)
    moved_profiles.put(home.settings.profiles_dir, "vn_stock_hose")
    refused = home.error("backtest", "-a", "wide", "--profile", "vn_stock_hose")
    assert "bybit_spot" in refused["message"] and "binance_spot" in refused["message"]
    assert "USDT" in refused["message"] and "vn_stock_hose" in refused["message"]
    assert not (home.settings.data_dir / "data_wide.parquet").exists()  # refused before the build


def test_a_chosen_symbol_whose_dataset_is_not_downloaded_is_refused_with_the_command(
    home: Home,
) -> None:
    home.new(universe_of(markets=["binance_spot", "bybit_spot"], include=["bybit_spot:SOLUSDT"]))
    (home.settings.data_dir / "bybit_spot_1d.parquet").unlink()
    (home.settings.data_dir / "bybit_spot_1d.meta.json").unlink()
    gone = home.error("backtest", "-a", "wide")
    assert "vth data download --id bybit_spot_1d" in gone["message"]
    write_market(
        home.settings,
        "bybit_spot",
        ["BTCUSDT", "ETHUSDT"],
        listed=["BTCUSDT", "ETHUSDT", "SOLUSDT"],
    )
    lacking = home.error("backtest", "-a", "wide")
    assert (
        "SOLUSDT" in lacking["message"] and "vth data refresh bybit_spot_1d" in lacking["message"]
    )
    assert "download --id" not in lacking["message"]


def test_the_panel_is_reused_until_a_list_or_a_dataset_changes(home: Home) -> None:
    home.new(BOTH)
    home.ok("backtest", "-a", "wide")
    built = home.settings.data_dir / "data_wide.parquet"
    stamp = built.stat().st_mtime_ns
    home.ok("backtest", "-a", "wide", "--rerun")
    assert built.stat().st_mtime_ns == stamp  # nothing changed: reused
    path = symbol_lists.path_of(home.settings, "bybit_spot")
    content = json.loads(path.read_text())
    content["symbols"][0]["value_per_day"] = 1.0  # BTCUSDT no longer ranks first there
    path.write_text(json.dumps(content))
    home.ok("backtest", "-a", "wide", "--rerun")
    assert built.stat().st_mtime_ns != stamp  # a list changed: rebuilt
    stamp = built.stat().st_mtime_ns
    held = ["BTCUSDT", "ETHUSDT", "DOGEUSDT"]
    write_market(home.settings, "binance_spot", [*held, "XRPUSDT"], listed=held)
    home.ok("backtest", "-a", "wide", "--rerun")
    assert built.stat().st_mtime_ns != stamp  # a dataset's fingerprint changed: rebuilt


def test_a_universe_that_chooses_nothing_is_refused(home: Home) -> None:
    home.new(universe_of(markets=["binance_spot"], filter={"search": "zzz"}), "empty", "trend")
    refused = home.error("backtest", "-a", "empty")
    assert "chooses no symbol" in refused["message"]


def test_an_alpha_over_instruments_runs_as_before(home: Home) -> None:
    frame = _bars("BTCUSDT", 1)
    ohlcv.ingest(home.settings, frame, source="binance", market="spot-usdt", interval="1d")
    home.ok(
        "alphas", "new", "old", "--template", "trend", "--data",
        json.dumps({"instruments": ["BTCUSDT"], "interval": "1d"}),
    )  # fmt: skip
    shown = home.ok("alphas", "show", "old")
    assert shown["universe"] is None and shown["data"]["instruments"] == ["BTCUSDT"]
    assert {r["name"]: r for r in home.ok("alphas", "list")["items"]}["old"]["universe"] is None
    result = home.ok("backtest", "-a", "old")
    assert result["dataset"] == "data_old"
    assert not [x for x in result["assumptions"] if "not made for" in x]
    assert "universe" not in home.ok("alphas", "new", "old2", "--data",
                                     json.dumps({"instruments": ["BTCUSDT"]}))  # fmt: skip
