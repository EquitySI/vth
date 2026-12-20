"""The rows of ``data list`` and the facts ``data show`` adds (Spec 27 sections 14.1 and 15.5).

Every dataset file is a row; with ``--all``, so is each broker market and bar size that has no
dataset yet. Nothing here reads the network.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vector_trading.errors import DataError
from vector_trading.lazy import polars as pl
from vector_trading.services import data as data_service
from vector_trading.services import (
    data_cache,
    dataset_check,
    dataset_meta,
    dataset_tier,
    downloads,
    markets,
    symbol_lists,
)
from vector_trading.services.markets import BARS, MARKETS, BrokerMarket, available
from vector_trading.services.settings import Settings


def _market_fields(
    settings: Settings, market: BrokerMarket | None, warnings: list[str]
) -> dict[str, Any]:
    if market is None:
        return {"market_id": None, "broker": None, "broker_name": None, "type": None, "listed": []}
    try:
        listed = [e["symbol"] for e in symbol_lists.entries(settings, market.id)]
    except DataError as exc:  # one damaged list does not hide the other datasets
        listed = []
        if str(exc) not in warnings:
            warnings.append(str(exc))
    return {
        "market_id": market.id,
        "broker": market.broker,
        "broker_name": market.broker_name,
        "type": market.type,
        "listed": listed,
    }


def _market_of(path: Path) -> BrokerMarket | None:
    """The broker market of a dataset of kind ``market``."""
    try:
        meta = dataset_meta.load_raw(dataset_meta.sidecar_path(path)) or {}
    except DataError:
        return None
    if meta.get("kind") != "market":
        return None
    return next((m for m in MARKETS if m.id == meta.get("market_id")), None)


def _memory_bytes(path: Path, rows: Any) -> int | None:
    """The estimate of Spec 27 section 12.4 for the whole dataset."""
    if type(rows) is not int:
        return None
    try:
        if path.suffix == ".parquet":
            schema = pl.read_parquet_schema(path)
        else:
            schema = pl.scan_csv(path).collect_schema()
    except Exception:  # a file that cannot be read is listed as invalid
        return None
    numeric = [n for n, t in schema.items() if n not in ("datetime", "symbol") and t.is_numeric()]
    return data_cache.estimate_bytes(rows, len(numeric))


def describe(
    settings: Settings,
    info: dict[str, Any],
    warnings: list[str],
    sources: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The row of a dataset file: its facts, its market, what is happening to it, where it comes
    from (``tier``, ``owner``, ``plugin``) and whether the file still matches its sidecar
    (``stale``, ``stale_reason``). ``sources`` are
    ``dataset_tier.dataset_sources()``, read here when not given."""
    if sources is None:
        sources = dataset_tier.dataset_sources()
    path = settings.data_dir / info["file"]
    market = _market_of(path) if info.get("kind") == "market" else None
    state, error = downloads.state_of(settings, info["id"])
    row = {
        **info,
        **_market_fields(settings, market, warnings),
        "state": state or "downloaded",
        "memory_bytes": _memory_bytes(path, info.get("rows")),
        "cached": path in data_cache.files(),
        "error": error,
        **dataset_tier.item_fields(sources.get(info["id"])),
        **dataset_check.staleness(path, info.get("fingerprint")),
    }
    if market is not None:
        row.update(source=market.broker, market=market.source_market)
    return row


def _not_downloaded(
    settings: Settings, market: BrokerMarket, bar: str, warnings: list[str]
) -> dict[str, Any]:
    dataset_id = markets.dataset_id(market.id, bar)
    state, error = downloads.state_of(settings, dataset_id)
    return {
        "id": dataset_id,
        "file": None,
        "size_bytes": None,
        "modified": None,
        "fingerprint": None,
        "rows": None,
        "valid": True,
        "problems": [],
        "symbols": [],
        "interval": bar,
        "start": None,
        "end": None,
        "source": market.broker,
        "market": market.source_market,
        "refreshable": False,
        "live": False,
        "kind": "market",
        "venues": [{"source": market.broker, "market": m} for m in market.source_markets],
        **_market_fields(settings, market, warnings),
        "state": state or "not_downloaded",
        "memory_bytes": None,
        "cached": False,
        "error": error,
        **dataset_tier.item_fields(None),
        **dataset_check.FRESH,
    }


def items(settings: Settings, everything: bool = False) -> tuple[list[dict[str, Any]], list[str]]:
    """The rows and the warnings, one for each stale row. With ``everything``, the markets'
    datasets that do not exist follow, in the order of the markets and then of the bar sizes."""
    warnings: list[str] = []
    sources = dataset_tier.dataset_sources()
    rows = [describe(settings, i, warnings, sources) for i in data_service.list_datasets(settings)]
    warnings += [
        f"dataset '{row['id']}' is stale: {row['stale_reason']}" for row in rows if row["stale"]
    ]
    if everything:
        held = {row["id"] for row in rows}
        rows += [
            _not_downloaded(settings, market, bar, warnings)
            for market in available()
            for bar in BARS
            if markets.dataset_id(market.id, bar) not in held
        ]
    return rows, warnings


def missing(settings: Settings, row: dict[str, Any]) -> list[str]:
    """The listed symbols a market's dataset does not hold: what a refresh fetches whole."""
    if row["market_id"] is None:
        return []
    return [symbol for symbol in row["listed"] if symbol not in set(row["symbols"])]
