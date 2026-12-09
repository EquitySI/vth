"""The symbol list of each broker market (Spec 27 section 15.3): what a download of the market's
datasets fetches. ``<home>/data/markets/<market>.json`` holds it.

A list is ranked once, from the source's public market data. Without ``http`` nothing here
reaches the network.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data as data_service
from vector_trading.services import dataset_meta, markets
from vector_trading.services.markets import BARS, SYMBOL_RE, BrokerMarket
from vector_trading.services.settings import Settings
from vector_trading.services.sources import Http, get_source

SCHEMA = "vt.data.market.v1"
#: How many symbols a default list holds, at most.
DEFAULT_COUNT = 100
MAX_SYMBOLS = 500
FIND_LIMIT = 50
#: The longest query of ``find``: it is matched against names here and never sent to a source.
QUERY_MAX = 64
#: A ranking reads the network while another process waits for it.
LOCK_WAIT_S = 180.0
#: A source that serves traded values: its ranking without any is not a ranking.
_VALUED = ("binance", "bybit", "okx")


def path_of(settings: Settings, market_id: str) -> Path:
    return settings.data_dir / "markets" / f"{markets.get(market_id).id}.json"


def _entry(
    symbol: str, name: str, rank: int | None, value: float | None, source_market: str
) -> dict[str, Any]:
    """A ``SymbolEntry``; a vendor's name is shown to a person, so it keeps printable text."""
    shown = "".join(ch for ch in name if ch.isprintable())[:128]
    return {
        "symbol": symbol,
        "name": shown or symbol,
        "category": None,  # no source serves a sector or a coin group
        "rank": rank,
        "value_per_day": value,
        "source_market": source_market,
    }


# ---- the file ---------------------------------------------------------------------------------


def _checked_entry(raw: Any, market: BrokerMarket) -> dict[str, Any]:
    symbol, rank, value = raw["symbol"], raw["rank"], raw["value_per_day"]
    if not SYMBOL_RE.fullmatch(symbol):
        raise ValueError("symbol")
    if raw["source_market"] not in market.source_markets:
        raise ValueError("source_market")
    if rank is not None and type(rank) is not int:
        raise ValueError("rank")
    if value is not None and not (type(value) in (int, float) and math.isfinite(value)):
        raise ValueError("value_per_day")
    return _entry(symbol, str(raw["name"]), rank, value, raw["source_market"])


def _read(settings: Settings, market: BrokerMarket) -> dict[str, Any] | None:
    """The market's file, or ``None`` when it has none yet."""
    path = path_of(settings, market.id)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_bytes())
        if raw["schema"] != SCHEMA or raw["id"] != market.id:
            raise ValueError("schema")
        default = list(raw["default"])
        if not all(SYMBOL_RE.fullmatch(s) for s in default):
            raise ValueError("default")
        symbols = [_checked_entry(e, market) for e in raw["symbols"]]
        if len(symbols) > MAX_SYMBOLS or len({e["symbol"] for e in symbols}) != len(symbols):
            raise ValueError("symbols")
        changed = raw["changed"]
        if changed is not None and not isinstance(changed, str):
            raise ValueError("changed")
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise DataError(
            f"cannot read the symbol list markets/{path.name}: it is not a {SCHEMA} file. "
            "Delete it to rank the market again."
        ) from exc
    return {**raw, "default": default, "symbols": symbols, "changed": changed}


def _write(settings: Settings, market: BrokerMarket, content: dict[str, Any]) -> None:
    path = path_of(settings, market.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    data_service.write_text_atomic(path, json.dumps(content, indent=1) + "\n")


def _locked(settings: Settings, market: BrokerMarket) -> Any:
    folder = settings.data_dir / ".lock"
    folder.mkdir(parents=True, exist_ok=True)
    # a dataset id cannot start with '.', so no dataset's lock has this name
    return _core.FileLock(str(folder / f".market-{market.id}.lock"), LOCK_WAIT_S)


# ---- what the source serves -------------------------------------------------------------------


def _ranked(market: BrokerMarket, http: Http) -> list[dict[str, Any]]:
    """The symbols the source ranks, best first, as entries without a rank."""
    out: dict[str, dict[str, Any]] = {}
    source = get_source(market.broker, http)
    for source_market in market.source_markets:
        for found in source.rank(source.market(source_market), http):
            if SYMBOL_RE.fullmatch(found.symbol):
                entry = _entry(found.symbol, found.name, None, found.value_per_day, source_market)
                out.setdefault(found.symbol, entry)
    return list(out.values())


def _catalog(market: BrokerMarket, http: Http) -> list[dict[str, Any]]:
    """Every symbol the broker lists in the market, as entries without a rank."""
    if market.broker in _VALUED:
        return _ranked(market, http)
    out: dict[str, dict[str, Any]] = {}
    source = get_source(market.broker, http)
    for source_market in market.source_markets:
        listed = source.symbols(source.market(source_market), limit=100_000)
        for found in listed:
            if SYMBOL_RE.fullmatch(found.symbol):
                entry = _entry(found.symbol, found.name, None, None, source_market)
                out.setdefault(found.symbol, entry)
    return list(out.values())


def _default(market: BrokerMarket, http: Http) -> dict[str, Any]:
    entries = _ranked(market, http)[:DEFAULT_COUNT]
    if market.broker in _VALUED and all(e["value_per_day"] is None for e in entries):
        entries = []
    if not entries:
        raise DataError(
            f"{market.broker_name} served nothing to rank for {market.id}. Retry later."
        )
    symbols = [{**e, "rank": number} for number, e in enumerate(entries, 1)]
    return {
        "schema": SCHEMA,
        "id": market.id,
        "ranked": dataset_meta.stamp(datetime.now(UTC)),
        "default": [e["symbol"] for e in symbols],
        "symbols": symbols,
        "changed": None,
    }


def _content(settings: Settings, market: BrokerMarket, http: Http | None) -> dict[str, Any] | None:
    """The list file; with ``http`` a market without one is ranked and saved first."""
    found = _read(settings, market)
    if found is not None or http is None:
        return found
    with _locked(settings, market):
        found = _read(settings, market)  # another process may have ranked it meanwhile
        if found is None:
            found = _default(market, http)
            _write(settings, market, found)
    return found


# ---- the list ---------------------------------------------------------------------------------


def held(settings: Settings, market_id: str, bar: str) -> list[str]:
    """The symbols the market's dataset of this bar size holds, ``[]`` while it has none."""
    target = settings.data_dir / f"{markets.dataset_id(market_id, bar)}.parquet"
    if not target.is_file():
        return []
    try:
        raw = dataset_meta.load_raw(dataset_meta.sidecar_path(target)) or {}
    except DataError:
        return []
    if raw.get("kind") != "market" or raw.get("market_id") != market_id:
        return []
    return sorted(i.get("vendor_symbol") or i["name"] for i in raw.get("instruments") or [])


def entries(settings: Settings, market_id: str, http: Http | None = None) -> list[dict[str, Any]]:
    """The entries of the market's list: what a download fetches."""
    content = _content(settings, markets.get(market_id), http)
    return content["symbols"] if content else []


def _market_symbols(
    settings: Settings, market: BrokerMarket, content: dict[str, Any] | None
) -> dict[str, Any]:
    default = content["default"] if content else []
    symbols = content["symbols"] if content else []
    names = [e["symbol"] for e in symbols]
    return {
        "id": market.id,
        "broker": market.broker,
        "broker_name": market.broker_name,
        "type": market.type,
        "currency": market.currency,
        "symbols": symbols,
        "default_count": len(default),
        "added": [s for s in names if s not in default],
        "removed": [s for s in default if s not in names],
        "changed": content["changed"] if content else None,
        "downloaded": {bar: held(settings, market.id, bar) for bar in BARS},
    }


def get(settings: Settings, market_id: str, http: Http | None = None) -> dict[str, Any]:
    """``MarketSymbols``. Without ``http`` only the file is read: a market without one has an
    empty list."""
    market = markets.get(market_id)
    return _market_symbols(settings, market, _content(settings, market, http))


def missing(settings: Settings, market_id: str, bar: str) -> list[str]:
    """The symbols of the list that the dataset of this bar size does not hold."""
    have = set(held(settings, market_id, bar))
    return [e["symbol"] for e in entries(settings, market_id) if e["symbol"] not in have]


def save(settings: Settings, market_id: str, symbols: list[str], http: Http) -> dict[str, Any]:
    """Make ``symbols`` the market's list. A symbol the list holds keeps its entry without a
    request; any other is looked up in the source's public market data."""
    market = markets.get(market_id)
    wanted = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
    if not wanted:
        raise ConfigError(f"give at least one symbol for {market.id}: a list is never empty.")
    if len(wanted) > MAX_SYMBOLS:
        raise ConfigError(f"a list holds at most {MAX_SYMBOLS} symbols, got {len(wanted)}.")
    bad = [s for s in wanted if not SYMBOL_RE.fullmatch(s)]
    if bad:
        # ascii() keeps a control character or an escape sequence of the person's text inert
        raise ConfigError(f"{bad[0][:64]!a} is not a symbol of {market.id}.")
    content = _content(settings, market, http)
    if content is None:  # pragma: no cover - ``http`` ranks a market without a list
        raise DataError(f"{market.id} has no symbol list.")
    known = {e["symbol"]: e for e in content["symbols"]}
    if any(s not in known for s in wanted):
        known = {**{e["symbol"]: e for e in _catalog(market, http)}, **known}
        unknown = [s for s in wanted if s not in known]
        if unknown:
            raise ConfigError(f"{market.broker_name} lists no '{unknown[0]}' in {market.id}.")
    ranks = {symbol: number for number, symbol in enumerate(content["default"], 1)}
    kept = [s for s in content["default"] if s in set(wanted)]
    added = [s for s in wanted if s not in ranks]
    with _locked(settings, market):
        content = {
            **content,
            "symbols": [{**known[s], "rank": ranks.get(s)} for s in (*kept, *added)],
            "changed": dataset_meta.stamp(datetime.now(UTC)),
        }
        _write(settings, market, content)
    return _market_symbols(settings, market, content)


def reset(settings: Settings, market_id: str, http: Http) -> dict[str, Any]:
    """Rank the market again and make the default its list."""
    market = markets.get(market_id)
    with _locked(settings, market):
        content = _default(market, http)
        _write(settings, market, content)
    return _market_symbols(settings, market, content)


def find(settings: Settings, market_id: str, query: str, http: Http) -> list[dict[str, Any]]:
    """At most 50 symbols the broker lists whose symbol or name holds ``query``."""
    market = markets.get(market_id)
    text = query.strip().upper()
    if len(text) > QUERY_MAX:
        raise ConfigError(f"a query is at most {QUERY_MAX} characters, got {len(text)}.")
    content = _content(settings, market, http)  # a market without a list is ranked first
    ranks = {s: number for number, s in enumerate(content["default"], 1)} if content else {}
    found = [
        {**e, "rank": ranks.get(e["symbol"])}
        for e in _catalog(market, http)
        if text in e["symbol"] or text in e["name"].upper()
    ]
    return found[:FIND_LIMIT]
