"""Hyperliquid perpetual futures and spot historical OHLCV via public Info API (no auth)."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import httpx

from vector_trading.errors import ConfigError, DataError
from vector_trading.services.sources.base import (
    INTERVAL_SECONDS,
    Bar,
    Chunk,
    DownloadRequest,
    Group,
    Http,
    Market,
    NotFound,
    Quote,
    Source,
    SymbolInfo,
    windows,
)

__all__ = ["HyperliquidSource"]

INFO_URL = "https://api.hyperliquid.xyz/info"
KLINES = 5000  # Hyperliquid candleSnapshot retains up to 5,000 candles per interval
_MAJORS = ("BTC", "ETH", "SOL", "XRP", "DOGE", "HYPE", "HYPE/USDC", "PURR/USDC")


class HyperliquidSource(Source):
    """Hyperliquid public Info API source for ``perp-usdc`` and ``spot-usdc``."""

    id = "hyperliquid"
    name = "Hyperliquid"
    description = (
        "USDC-margined perpetual futures and spot pairs from the Hyperliquid public Info API."
    )
    notes = (
        "Public POST /info endpoint only. Prices are in USDC.",
        "Hyperliquid candleSnapshot retains up to 5,000 candles per coin and interval "
        "(about 3.5 days of 1m bars); older start dates are clamped.",
    )
    markets = (
        Market(
            "perp-usdc",
            "Perpetual futures, USDC-margined",
            "future",
            "USDC",
            "UTC",
            ("1m", "1d"),
            tradable=True,
            description="USDC-margined perpetual contracts (e.g. BTC, ETH, SOL). Panel names them BTC.PERP.",
            suffix=".PERP",
        ),
        Market(
            "spot-usdc",
            "Spot, USDC pairs",
            "crypto",
            "USDC",
            "UTC",
            ("1m", "1d"),
            tradable=True,
            description="On-chain spot pairs quoted in USDC (e.g. HYPE/USDC, PURR/USDC).",
        ),
    )
    min_delay = 0.1

    def __init__(self, http: Http | None = None) -> None:
        super().__init__(http)
        self._perp_cache: tuple[float, list[dict[str, Any]]] | None = None
        self._spot_cache: tuple[float, list[tuple[str, str]]] | None = None
        self._spot_to_coin: dict[str, str] = {}
        self._coin_to_spot: dict[str, str] = {}

    def _post_json(
        self,
        body: dict[str, Any],
        *,
        stop_retry: Callable[[httpx.Response], bool] | None = None,
    ) -> Any:
        return self.http.post_json(INFO_URL, body, stop_retry=stop_retry)

    def normalize_symbol(self, symbol: str) -> str:
        """Preserve mixed-case perp coins (e.g. ``kPEPE``) and spot identifiers."""
        text = symbol.strip()
        if not text or text.startswith("@"):
            return text
        upper = text.upper()
        if self._perp_cache is not None:
            perp_by_upper = {
                str(r["name"]).upper(): str(r["name"]) for r in self._perp_cache[1] if r.get("name")
            }
            if upper in perp_by_upper:
                return perp_by_upper[upper]
        if upper in self._spot_to_coin:
            for display in self._coin_to_spot.values():
                if display.upper() == upper:
                    return display
        if len(text) > 1 and text[0].islower() and text[1:].isupper():
            return text
        return upper

    def groups(self, market: Market) -> list[Group]:
        return [Group("MAJORS", "BTC, ETH, SOL, XRP, DOGE, HYPE")]

    def _perp_universe(self) -> list[dict[str, Any]]:
        if self._perp_cache and time.monotonic() - self._perp_cache[0] < 3600:
            return self._perp_cache[1]
        data = self._post_json({"type": "meta"}) or {}
        rows = [
            row
            for row in data.get("universe") or []
            if isinstance(row, dict) and not row.get("isDelisted")
        ]
        self._perp_cache = (time.monotonic(), rows)
        return rows

    def _spot_universe(self) -> list[tuple[str, str]]:
        """Return ``[(display_symbol, api_coin)]`` for USDC spot pairs."""
        if self._spot_cache and time.monotonic() - self._spot_cache[0] < 3600:
            return self._spot_cache[1]
        data = self._post_json({"type": "spotMeta"}) or {}
        token_names = {
            int(t["index"]): str(t["name"])
            for t in data.get("tokens") or []
            if isinstance(t, dict) and "index" in t and "name" in t
        }
        pairs: list[tuple[str, str]] = []
        for entry in data.get("universe") or []:
            if not isinstance(entry, dict):
                continue
            coin = str(entry.get("name") or "")
            if not coin:
                continue
            tokens = entry.get("tokens") or []
            if len(tokens) >= 2 and int(tokens[0]) in token_names and int(tokens[1]) in token_names:
                base = token_names[int(tokens[0])]
                quote = token_names[int(tokens[1])]
                if quote != "USDC":
                    continue
                display = f"{base}/{quote}"
            else:
                display = coin
            self._spot_to_coin[display.upper()] = coin
            self._coin_to_spot[coin] = display
            pairs.append((display, coin))
        self._spot_cache = (time.monotonic(), pairs)
        return pairs

    def _resolve_spot_coin(self, symbol: str) -> str:
        upper = symbol.strip().upper()
        if upper in self._spot_to_coin:
            return self._spot_to_coin[upper]
        if not symbol.startswith("@") and upper != "PURR/USDC":
            self._spot_universe()
            if upper in self._spot_to_coin:
                return self._spot_to_coin[upper]
        return symbol

    def symbols(
        self,
        market: Market,
        group: str | None = None,
        query: str | None = None,
        limit: int = 200,
    ) -> list[SymbolInfo]:
        q = (query or "").strip().upper()
        out: list[SymbolInfo] = []
        if market.id == "perp-usdc":
            for row in self._perp_universe():
                sym = str(row.get("name") or "")
                if not sym:
                    continue
                if group == "MAJORS" and sym not in _MAJORS:
                    continue
                name = f"{sym}/USDC Perp"
                if q and q not in sym.upper() and q not in name.upper():
                    continue
                out.append(SymbolInfo(sym, name, "HYPERLIQUID", market.kind, market.tradable))
        else:
            for display, _coin in self._spot_universe():
                if group == "MAJORS" and display not in _MAJORS:
                    continue
                if q and q not in display.upper():
                    continue
                out.append(
                    SymbolInfo(display, display, "HYPERLIQUID", market.kind, market.tradable)
                )
        out.sort(key=lambda item: (item.symbol not in _MAJORS, item.symbol))
        return out[:limit]

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        span = timedelta(seconds=INTERVAL_SECONDS[request.interval] * KLINES)
        start = request.start
        # Older candles are gone: asking for them only spends the rate limit on empty answers.
        floor = datetime.now(UTC) - span
        if start < floor < request.end:
            request.extra["clamped_start"] = floor.isoformat()
            start = floor
        return [
            Chunk(symbol, a, b)
            for symbol in request.symbols
            for a, b in windows(start, request.end, span)
        ]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        seconds = INTERVAL_SECONDS[request.interval]
        start_ms = int(chunk.start.timestamp() * 1000)
        end_ms = int(chunk.end.timestamp() * 1000)
        coin = (
            self._resolve_spot_coin(chunk.symbol) if request.market == "spot-usdc" else chunk.symbol
        )
        is_null_500 = False

        def _stop_on_null_500(response: httpx.Response) -> bool:
            nonlocal is_null_500
            if response.status_code == 500 and response.text.strip() == "null":
                is_null_500 = True
                return True
            return False

        try:
            rows = self._post_json(
                {
                    "type": "candleSnapshot",
                    "req": {
                        "coin": coin,
                        "interval": request.interval,
                        "startTime": start_ms,
                        "endTime": end_ms - 1,
                    },
                },
                stop_retry=_stop_on_null_500,
            )
        except NotFound:
            return []
        except DataError as exc:
            if is_null_500:
                raise ConfigError(
                    f"Hyperliquid: unknown or unsupported symbol '{chunk.symbol}' (HTTP 500 null). "
                    "Check the symbol name and casing."
                ) from exc
            raise
        if isinstance(rows, dict) and rows.get("error"):
            raise ConfigError(f"Hyperliquid: {rows['error']} (symbol {chunk.symbol}).")
        if not isinstance(rows, list):
            return []
        cutoff = datetime.now(UTC) + timedelta(seconds=1)
        by_end: dict[datetime, Bar] = {}
        for row in rows:
            if not isinstance(row, dict) or "t" not in row:
                continue
            open_ms = int(row["t"])
            if open_ms < start_ms or open_ms >= end_ms:
                continue
            end = datetime.fromtimestamp(open_ms / 1000 + seconds, UTC)
            if end > cutoff:
                continue
            by_end[end] = Bar(
                end,
                float(row["o"]),
                float(row["h"]),
                float(row["l"]),
                float(row["c"]),
                float(row["v"]),
            )
        return [by_end[k] for k in sorted(by_end)]

    def quotes(self, market: Market, symbols: list[str]) -> list[Quote]:
        """Latest price and 24h metrics from ``metaAndAssetCtxs`` (perp) or ``allMids`` (spot)."""
        now = datetime.now(UTC)
        wanted = {s.upper(): s for s in symbols}
        out: list[Quote] = []
        if market.id == "perp-usdc":
            payload = self._post_json({"type": "metaAndAssetCtxs"})
            if not isinstance(payload, list) or len(payload) < 2:
                return []
            universe = (payload[0] or {}).get("universe") or []
            ctxs = payload[1] or []
            for entry, ctx in zip(universe, ctxs, strict=False):
                if not isinstance(entry, dict) or not isinstance(ctx, dict):
                    continue
                coin = str(entry.get("name") or "")
                if coin.upper() not in wanted:
                    continue
                raw_price = ctx.get("midPx") or ctx.get("markPx") or ctx.get("oraclePx")
                if not raw_price:
                    continue
                price = float(raw_price)
                prev = float(ctx.get("prevDayPx") or 0.0)
                change_pct = 100.0 * (price - prev) / prev if prev > 0 else 0.0
                volume = float(ctx.get("dayNtlVlm") or 0.0)
                out.append(Quote(coin, price, change_pct, volume, now, ""))
            return out
        mids = self._post_json({"type": "allMids"}) or {}
        if not isinstance(mids, dict):
            return []
        if any(not s.startswith("@") and s.upper() != "PURR/USDC" for s in symbols):
            self._spot_universe()
        for sym in symbols:
            coin = self._resolve_spot_coin(sym)
            raw_mid = mids.get(coin) or mids.get(sym)
            if raw_mid is None:
                continue
            out.append(Quote(sym, float(raw_mid), 0.0, 0.0, now, ""))
        return out
