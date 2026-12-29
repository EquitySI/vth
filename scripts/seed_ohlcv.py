"""Download a starter set of real market data into the OHLCV store, save the cross-market
panels the example alphas read, and run each alpha once (needs the network).

Usage: python scripts/seed_ohlcv.py [start-date] [--no-runs]

It needs four plugins: the data sources ``equitysi/dnse-market-data`` and
``equitysi/binance-market-data``, and for the runs the market profiles ``equitysi/binance-perp`` and
``equitysi/vn-futures-vn30``. While one is not installed it says which command installs it, and
downloads nothing.

Each download is also a dataset file (so it can be refreshed and kept live); the same bars are
upserted into the one OHLCV frame ``data/store/ohlcv.parquet``. Run it again to top everything up.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta

from vector_trading.host import registry
from vector_trading.services import backtest, downloads, ohlcv, plugin_starter
from vector_trading.services.profiles import profile_files
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES, get_source
from vector_trading.services.store import Store

VN30_BASKET = "VN30"
CRYPTO = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT", "LTCUSDT"]


def plan(start: str) -> list[dict[str, object]]:
    recent_vn = (
        (datetime.now(UTC) - timedelta(days=30)).date().isoformat()
    )  # about the depth served
    recent_crypto = (datetime.now(UTC) - timedelta(days=7)).date().isoformat()
    return [
        {"dataset_id": "vn_futures_1d", "source": "dnse", "market": "futures",
         "symbols": ["VN30F1M", "VN30F2M"], "interval": "1d", "start": start},
        {"dataset_id": "vn_index_1d", "source": "dnse", "market": "index",
         "symbols": ["VN30", "VNINDEX"], "interval": "1d", "start": start},
        {"dataset_id": "vn30_stocks_1d", "source": "dnse", "market": "hose",
         "group": VN30_BASKET, "interval": "1d", "start": start},
        {"dataset_id": "crypto_spot_1d", "source": "binance", "market": "spot-usdt",
         "symbols": CRYPTO, "interval": "1d", "start": start},
        {"dataset_id": "crypto_perp_1d", "source": "binance", "market": "perp-usdt",
         "symbols": CRYPTO, "interval": "1d", "start": start},
        {"dataset_id": "vn_futures_1m", "source": "dnse", "market": "futures",
         "symbols": ["VN30F1M", "VN30F2M"], "interval": "1m", "start": recent_vn},
        {"dataset_id": "crypto_spot_1m", "source": "binance", "market": "spot-usdt",
         "symbols": ["BTCUSDT", "ETHUSDT"], "interval": "1m", "start": recent_crypto},
        {"dataset_id": "crypto_perp_1m", "source": "binance", "market": "perp-usdt",
         "symbols": ["BTCUSDT", "ETHUSDT"], "interval": "1m", "start": recent_crypto},
    ]  # fmt: skip


def views(settings: Settings, start: str) -> dict[str, dict[str, object]]:
    """The saved selections: each is the panel one family of alphas reads."""
    stocks = [x["instrument"] for x in ohlcv.catalog(settings)["series"] if x["market"] == "hose"]
    return {
        # VN30F1M is the clock; the index, the stocks and Bitcoin are stamped on its bar ends
        "xm_vn30f_1d": dict(
            instruments=["VN30F1M", "VN30", "VNINDEX", "BTCUSDT", "ETHUSDT", *stocks],
            interval="1d", start=start, align_to="VN30F1M",
        ),
        # the Bitcoin perpetual is the clock; spot, Ether and the Vietnam indices are stamped on it
        "xm_btc_perp_1d": dict(
            instruments=["BTCUSDT.PERP", "BTCUSDT", "ETHUSDT", "VN30", "VNINDEX"],
            interval="1d", start=start, align_to="BTCUSDT.PERP",
        ),
        # 60m bars are resampled from the stored 1m bars
        "xm_btc_perp_60m": dict(
            instruments=["BTCUSDT.PERP", "BTCUSDT"], interval="60m", align_to="BTCUSDT.PERP"
        ),
        "crypto_perp_1d": dict(
            instruments=[f"{c}.PERP" for c in CRYPTO], interval="1d", start=start
        ),
    }  # fmt: skip


VN = {"profile": "vn_futures_vn30", "config": {"initial_cash": 2_000_000_000.0}}
PERP = {"profile": "binance_perp", "config": {"initial_cash": 100_000.0}}
RUNS = [
    ("vn30f_trend_vol", "xm_vn30f_1d", VN, {}),
    ("vn30f_basis_reversion", "xm_vn30f_1d", VN, {}),
    ("vn30f_breadth_regime", "xm_vn30f_1d", VN, {}),
    ("vn30f_btc_risk_on", "xm_vn30f_1d", VN, {}),
    ("btc_perp_basis_trend", "xm_btc_perp_1d", PERP, {}),
    # the same alpha on 60m bars: windows are in bars, so 24 bars is one day
    ("btc_perp_basis_trend", "xm_btc_perp_60m", PERP,
     {"fast": 120, "slow": 480, "z_window": 240}),
    ("crypto_perp_momentum_ls", "crypto_perp_1d", PERP, {"top_pct": 0.25, "bottom_pct": 0.25}),
]  # fmt: skip


def missing(settings: Settings, start: str, runs: bool) -> list[str]:
    """What a person reads for each plugin this script needs that is not installed."""
    sources = dict.fromkeys(str(body["source"]) for body in plan(start))
    out = [plugin_starter.sentence("dataset", name) for name in sources if name not in SOURCES]
    if runs:
        profiles = dict.fromkeys(str(base["profile"]) for _, _, base, _ in RUNS)
        known = profile_files(settings)
        out += [plugin_starter.sentence("profile", name) for name in profiles if name not in known]
    return [text for text in out if text is not None]


def run_all(settings: Settings) -> int:
    store = Store(settings.db_path)
    registry.discover_alphas(settings.alphas_dir)
    failures = 0
    for alpha, dataset, base, params in RUNS:
        request = {"alpha": alpha, "dataset": dataset, "params": params,
                   "risk": {"max_gross_leverage": 1.0}, **base}  # fmt: skip
        try:
            result = backtest.run_backtest(settings, store, request)
            m = result["metrics"]
            print(f"RUN  {alpha:26} {dataset:16} return {m['total_return']:+8.1%} "
                  f"sharpe {m['sharpe_ratio'] or 0:5.2f} max dd {m['max_drawdown']:7.1%} "
                  f"trades {int(m['trades'])}")  # fmt: skip
        except Exception as exc:
            failures += 1
            print(f"FAIL {alpha:26} {dataset:16} {type(exc).__name__}: {exc}")
    return failures


def main(start: str, runs: bool = True) -> int:
    settings = load_settings().ensure()
    absent = missing(settings, start, runs)
    if absent:
        print("\n".join(absent))
        return len(absent)
    failures = 0
    for body in plan(start):
        group = body.pop("group", None)
        if group:
            source = get_source(str(body["source"]))
            found = source.symbols(source.market(str(body["market"])), str(group), None, 500)
            body["symbols"] = [s.symbol for s in found]
        label = body["dataset_id"]
        try:
            result = downloads.run_download(settings, body, log=lambda m: print("   ", m))
            print(f"OK   {label:16} {result['rows']:7} rows  {len(result['symbols'])} symbols  "
                  f"{result['start'][:10]}..{result['end'][:10]}")  # fmt: skip
        except Exception as exc:  # report every download, then fail at the end
            failures += 1
            print(f"FAIL {label:16} {type(exc).__name__}: {exc}")
    for name, selection in views(settings, start).items():
        saved = ohlcv.materialize(settings, selection, name)
        print(f"VIEW {name:16} {saved['total']:7} rows  {len(saved['instruments'])} instruments")
    if runs:
        failures += run_all(settings)
    catalog = ohlcv.catalog(settings)
    print(f"store: {catalog['rows']} rows, {len(catalog['series'])} series")
    for m in catalog["markets"]:
        print(f"  {m['value']:12} {m['instruments']:3} instruments {m['rows']:8} rows")
    return failures


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sys.exit(1 if main(args[0] if args else "2022-01-01", "--no-runs" not in sys.argv) else 0)
