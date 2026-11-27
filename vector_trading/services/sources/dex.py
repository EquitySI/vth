"""DEX liquidity pool historical OHLCV from GeckoTerminal public API v2 (no auth)."""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.sources.base import (
    INTERVAL_SECONDS,
    Bar,
    Chunk,
    DownloadRequest,
    Group,
    Market,
    NotFound,
    Quote,
    Source,
    SymbolInfo,
    windows,
)

__all__ = ["DexSource"]

BASE = "https://api.geckoterminal.com/api/v2"
KLINES = 1000  # GeckoTerminal /ohlcv limit max is 1000
PUBLIC_HISTORY_DAYS = 180  # GeckoTerminal public API rejects requests older than 180 days (401)
MAX_QUOTES_BATCH = 30  # /pools/multi/{addresses} accepts at most 30 addresses per request
# After a 429 pause 5, 10, 20 and 30 s: longer than the vendor's one-minute window in total.
RATE_LIMIT_DELAY = 5.0
# These go into the URL path, so nothing that could change the path or the query is accepted.
_NETWORK = re.compile(r"[a-z0-9_-]+")
_POOL = re.compile(r"[A-Za-z0-9_.:-]+")
_TIMEFRAME = {"1m": ("minute", "1"), "1d": ("day", "1")}
_GROUPS = (
    ("trending", "Trending pools (all networks)"),
    ("eth", "Ethereum trending pools"),
    ("solana", "Solana trending pools"),
    ("base", "Base trending pools"),
    ("arbitrum", "Arbitrum trending pools"),
    ("bsc", "BNB Chain trending pools"),
    ("polygon_pos", "Polygon trending pools"),
)


def _parse_pool_id(symbol: str) -> tuple[str, str]:
    """Split a canonical ``<network>:<pool_address>`` identifier."""
    if ":" not in symbol:
        raise ConfigError(
            f"DEX symbol '{symbol}' must be '<network>:<pool_address>' (for example "
            "'eth:0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640')."
        )
    network, pool = symbol.split(":", 1)
    network = network.strip().lower()
    pool = pool.strip()
    if not network or not pool:
        raise ConfigError(
            f"DEX symbol '{symbol}' must include both network and pool address around ':'."
        )
    _check_network(network)
    if not _POOL.fullmatch(pool) or pool in (".", ".."):
        raise ConfigError(
            f"DEX symbol '{symbol}' has an invalid pool address. Use letters, digits, '_', '-', "
            "'.' or ':'."
        )
    return network, pool


def _check_network(network: str) -> None:
    if not _NETWORK.fullmatch(network):
        raise ConfigError(
            f"'{network}' is not a DEX network id. Use lower-case letters, digits, '_' or '-' "
            "(for example 'eth' or 'solana')."
        )


def _included_dex_names(payload: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in payload.get("included") or []:
        if not isinstance(item, dict) or item.get("type") != "dex":
            continue
        dex_id = str(item.get("id") or "")
        attrs = item.get("attributes") or {}
        dex_name = str(attrs.get("name") or dex_id)
        if dex_id:
            out[dex_id] = dex_name
    return out


def _pool_network(item: dict[str, Any], address: str, fallback: str | None) -> str:
    rels = item.get("relationships") or {}
    net_rel = ((rels.get("network") or {}).get("data") or {}).get("id")
    if net_rel:
        return str(net_rel)
    raw_id = str(item.get("id") or "")
    if address and raw_id.endswith(f"_{address}"):
        return raw_id[: -len(address) - 1]
    if "_" in raw_id:
        return raw_id.split("_", 1)[0]
    return fallback or ""


def _quote_from_pool(symbol: str, item: dict[str, Any], at: datetime) -> Quote | None:
    attrs = item.get("attributes") or {}
    raw_price = attrs.get("base_token_price_usd")
    if not raw_price:
        return None
    price = float(raw_price)
    if price <= 0:
        return None
    pct = (attrs.get("price_change_percentage") or {}).get("h24")
    vol_obj = attrs.get("volume_usd")
    vol_raw = vol_obj.get("h24") if isinstance(vol_obj, dict) else attrs.get("h24_volume_usd")
    return Quote(
        symbol,
        price,
        float(pct or 0.0),
        float(vol_raw or 0.0),
        at,
        "",
    )


class DexSource(Source):
    """GeckoTerminal public v2 source for on-chain DEX liquidity ``pools``."""

    id = "dex"
    name = "DEX Pools (GeckoTerminal)"
    description = (
        "Decentralized exchange liquidity pool OHLCV from GeckoTerminal public API v2 (USD)."
    )
    notes = (
        "Public GeckoTerminal v2 endpoints (no key). The vendor limits the request rate strictly.",
        "Symbols use canonical '<network>:<pool_address>' identifiers (e.g. eth:0x88e6...).",
        f"Public API OHLCV history is limited to the past {PUBLIC_HISTORY_DAYS} days; older start dates are clamped.",
        "Volume is in base tokens, estimated as the vendor's USD volume divided by the bar's close.",
        "A long 1m download is therefore slow: requests wait and retry.",
    )
    markets = (
        Market(
            "pools",
            "DEX liquidity pools (USD)",
            "crypto",
            "USD",
            "UTC",
            ("1m", "1d"),
            tradable=True,
            description="On-chain DEX pools identified as <network>:<pool_address>.",
        ),
    )
    min_delay = 2.1

    def _get(self, url: str, params: dict[str, Any] | None = None) -> Any:
        # ``run_download`` hands every source one client without a delay, so ask on each request.
        return self.http.get_json(
            url, params, min_delay=self.min_delay, rate_limit_delay=RATE_LIMIT_DELAY
        )

    def normalize_symbol(self, symbol: str) -> str:
        """Preserve ``<pool_address>`` casing (e.g. Solana base58); lowercase only ``<network>``."""
        text = symbol.strip()
        if ":" not in text:
            return text
        network, pool = text.split(":", 1)
        return f"{network.strip().lower()}:{pool.strip()}"

    def groups(self, market: Market) -> list[Group]:
        return [Group(gid, gname) for gid, gname in _GROUPS]

    def symbols(
        self,
        market: Market,
        group: str | None = None,
        query: str | None = None,
        limit: int = 200,
    ) -> list[SymbolInfo]:
        q = (query or "").strip()
        network_filter = group.strip().lower() if group and group != "trending" else None
        if network_filter:
            _check_network(network_filter)
        params: dict[str, Any] = {"include": "base_token,quote_token,dex"}
        if q:
            params["query"] = q
            if network_filter:
                params["network"] = network_filter
            url = f"{BASE}/search/pools"
        elif network_filter:
            url = f"{BASE}/networks/{network_filter}/trending_pools"
        else:
            url = f"{BASE}/networks/trending_pools"

        payload = self._get(url, params) or {}
        if not isinstance(payload, dict):
            return []
        dex_names = _included_dex_names(payload)
        out: list[SymbolInfo] = []
        for item in payload.get("data") or []:
            if not isinstance(item, dict):
                continue
            attrs = item.get("attributes") or {}
            address = str(attrs.get("address") or "")
            network = _pool_network(item, address, network_filter)
            if not network or not address:
                continue
            rels = item.get("relationships") or {}
            dex_id = str(((rels.get("dex") or {}).get("data") or {}).get("id") or "")
            dex_label = dex_names.get(dex_id) or dex_id
            pool_name = str(attrs.get("name") or address)
            display_name = f"{pool_name} ({dex_label})" if dex_label else pool_name
            out.append(
                SymbolInfo(
                    f"{network}:{address}",
                    display_name,
                    dex_label or network,
                    market.kind,
                    market.tradable,
                )
            )
        return out[:limit]

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        for symbol in request.symbols:
            _parse_pool_id(symbol)
        start = request.start
        floor = datetime.now(UTC) - timedelta(days=PUBLIC_HISTORY_DAYS)
        if start < floor:
            if floor >= request.end:
                raise ConfigError(
                    f"GeckoTerminal public API only serves the past {PUBLIC_HISTORY_DAYS} days of pool OHLCV."
                )
            request.extra["clamped_start"] = floor.isoformat()
            start = floor
        span = timedelta(seconds=INTERVAL_SECONDS[request.interval] * KLINES)
        return [
            Chunk(symbol, a, b)
            for symbol in request.symbols
            for a, b in windows(start, request.end, span)
        ]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        network, pool = _parse_pool_id(chunk.symbol)
        timeframe, aggregate = _TIMEFRAME[request.interval]
        seconds = INTERVAL_SECONDS[request.interval]
        start_s = chunk.start.timestamp()
        end_s = chunk.end.timestamp()
        try:
            payload = self._get(
                f"{BASE}/networks/{network}/pools/{pool}/ohlcv/{timeframe}",
                {
                    "aggregate": aggregate,
                    "before_timestamp": math.ceil(end_s) - 1,
                    "limit": KLINES,
                    "currency": "usd",
                },
            )
        except NotFound:
            return []
        if not isinstance(payload, dict):
            return []
        ohlcv_list = (((payload.get("data") or {}).get("attributes") or {}).get("ohlcv_list")) or []
        cutoff = datetime.now(UTC) + timedelta(seconds=1)
        by_end: dict[datetime, Bar] = {}
        for row in ohlcv_list:
            open_s = float(row[0])
            if open_s < start_s or open_s >= end_s:
                continue
            end = datetime.fromtimestamp(open_s + seconds, UTC)
            if end > cutoff:
                continue
            close = float(row[4])
            by_end[end] = Bar(
                end,
                float(row[1]),
                float(row[2]),
                float(row[3]),
                close,
                # row[5] is USD; the panel's volume is in base tokens
                float(row[5]) / close if close > 0 else 0.0,
            )
        return [by_end[k] for k in sorted(by_end)]

    def quotes(self, market: Market, symbols: list[str]) -> list[Quote]:
        """Latest USD pool prices and 24h changes from GeckoTerminal pool snapshots."""
        by_network: dict[str, list[tuple[str, str]]] = {}
        for symbol in symbols:
            network, pool = _parse_pool_id(symbol)
            by_network.setdefault(network, []).append((symbol, pool))
        now = datetime.now(UTC)
        out: list[Quote] = []
        for network, entries in by_network.items():
            for offset in range(0, len(entries), MAX_QUOTES_BATCH):
                batch = entries[offset : offset + MAX_QUOTES_BATCH]
                pools = [pool for _, pool in batch]
                orig_exact = {pool: orig for orig, pool in batch}
                orig_by_lower = {pool.lower(): orig for orig, pool in batch}
                try:
                    if len(pools) == 1:
                        payload = self._get(f"{BASE}/networks/{network}/pools/{pools[0]}")
                        data = (payload or {}).get("data")
                        items = [data] if isinstance(data, dict) else []
                    else:
                        payload = self._get(
                            f"{BASE}/networks/{network}/pools/multi/{','.join(pools)}"
                        )
                        items = [
                            row
                            for row in (payload or {}).get("data") or []
                            if isinstance(row, dict)
                        ]
                except NotFound:
                    continue
                for item in items:
                    address = str((item.get("attributes") or {}).get("address") or "")
                    sym = orig_exact.get(address) or orig_by_lower.get(address.lower())
                    if sym is None and len(batch) == 1:
                        sym = batch[0][0]
                    if sym is None:
                        continue
                    quote = _quote_from_pool(sym, item, now)
                    if quote is not None:
                        out.append(quote)
        return out
