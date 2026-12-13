"""Call the real vendors once and print what came back. Run by hand: it needs the network.

Usage: python scripts/smoke_sources.py [dnse|binance|yahoo|vietnam ...]

With no name it runs every case of a source that is installed. ``vietnam`` is a community package
(``vth plugins install``): while it is not installed its cases are skipped, and named, not failed.
"""

from __future__ import annotations

import sys
import tempfile
from datetime import UTC, datetime, timedelta

import polars as pl

from vector_trading.services import dataset_query, downloads
from vector_trading.services.settings import load_settings
from vector_trading.services.sources import SOURCES, get_source, install_command

TODAY = datetime.now(UTC)
CASES = {
    "vietnam": [
        (
            "hose daily",
            {
                "source": "vietnam",
                "market": "hose",
                "symbols": ["FPT", "ACB", "VCB"],
                "interval": "1d",
                "start": "2022-01-01",
            },
        ),
        (
            "hnx daily",
            {
                "source": "vietnam",
                "market": "hnx",
                "symbols": ["SHS", "PVS"],
                "interval": "1d",
                "start": "2024-01-01",
            },
        ),
        (
            "upcom daily",
            {
                "source": "vietnam",
                "market": "upcom",
                "symbols": ["BSR", "ACV"],
                "interval": "1d",
                "start": "2024-01-01",
            },
        ),
        (
            "etf daily",
            {
                "source": "vietnam",
                "market": "etf",
                "symbols": ["E1VFVN30"],
                "interval": "1d",
                "start": "2024-01-01",
            },
        ),
        (
            "vn30 futures daily",
            {
                "source": "vietnam",
                "market": "futures",
                "symbols": ["VN30F1M", "VN30F2M"],
                "interval": "1d",
                "start": "2024-01-01",
            },
        ),
        (
            "index daily",
            {
                "source": "vietnam",
                "market": "index",
                "symbols": ["VNINDEX", "VN30"],
                "interval": "1d",
                "start": "2024-01-01",
            },
        ),
        (
            "hose 15m",
            {
                "source": "vietnam",
                "market": "hose",
                "symbols": ["FPT"],
                "interval": "15m",
                "start": (TODAY - timedelta(days=60)).date().isoformat(),
            },
        ),
    ],
    "dnse": [
        (
            "VN30 stocks 1m",
            {
                "source": "dnse",
                "market": "hose",
                "symbols": ["FPT", "VNM"],
                "interval": "1m",
                "start": (TODAY - timedelta(days=5)).date().isoformat(),
            },
        ),
        (
            "VN30F1M 1d",
            {
                "source": "dnse",
                "market": "futures",
                "symbols": ["VN30F1M"],
                "interval": "1d",
                "start": (TODAY - timedelta(days=60)).date().isoformat(),
            },
        ),
    ],
    "binance": [
        (
            "spot 1m",
            {
                "source": "binance",
                "market": "spot-usdt",
                "symbols": ["BTCUSDT", "ETHUSDT"],
                "interval": "1m",
                "start": (TODAY - timedelta(days=2)).date().isoformat(),
            },
        ),
    ],
    "yahoo": [
        (
            "global daily",
            {
                "source": "yahoo",
                "market": "global",
                "symbols": ["AAPL", "^GSPC"],
                "interval": "1d",
                "start": "2024-01-01",
            },
        ),
    ],
}


def main(names: list[str]) -> int:
    failures = 0
    with tempfile.TemporaryDirectory() as home:
        settings = load_settings({"VT_HOME": home}).ensure()
        for name in names or list(CASES):
            if name not in SOURCES:
                print(f"SKIP {name:8} not installed: {install_command(name) or 'unknown source'}")
                continue
            for label, body in CASES[name]:
                dataset = f"{name}_{label}".replace(" ", "_")
                try:
                    result = downloads.run_download(
                        settings, {**body, "dataset_id": dataset}, log=lambda m: print("   ", m)
                    )
                    stats = dataset_query.stats(settings, dataset)
                    row = stats["per_symbol"][0]
                    live = downloads.quotes(settings, dataset)
                    print(
                        f"OK   {name:8} {label:20} rows={result['rows']:6} symbols={result['symbols']} {result['start'][:10]}..{result['end'][:10]} "
                        f"{row['symbol']} close {row['first_close']:.2f} -> {row['last_close']:.2f} issues={stats['quality']['issues']} "
                        f"live {live[0]['symbol']}={live[0]['price']:.2f}"
                    )
                except Exception as exc:  # report every case, then fail at the end
                    failures += 1
                    print(f"FAIL {name:8} {label:20} {type(exc).__name__}: {exc}")
        for source in names or []:
            if source in SOURCES:
                _ = get_source(source)
        _ = pl
    return failures


if __name__ == "__main__":
    sys.exit(1 if main(sys.argv[1:]) else 0)
