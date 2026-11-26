"""Data sources (Spec 27): ``dnse``, ``vietnam``, ``binance``, ``okx``, ``bybit``, ``hyperliquid``, ``dex``, ``yahoo`` and ``synthetic``."""

from __future__ import annotations

from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.sources.base import Http, Source
from vector_trading.services.sources.binance import BinanceSource
from vector_trading.services.sources.bybit import BybitSource
from vector_trading.services.sources.dex import DexSource
from vector_trading.services.sources.dnse import DnseSource
from vector_trading.services.sources.hyperliquid import HyperliquidSource
from vector_trading.services.sources.okx import OkxSource
from vector_trading.services.sources.synthetic import SyntheticSource
from vector_trading.services.sources.vietnam import VietnamSource
from vector_trading.services.sources.yahoo import YahooSource

#: id -> class. Vietnam first: it is the primary market of this project.
SOURCES: dict[str, type[Source]] = {
    DnseSource.id: DnseSource,
    VietnamSource.id: VietnamSource,
    BinanceSource.id: BinanceSource,
    OkxSource.id: OkxSource,
    BybitSource.id: BybitSource,
    HyperliquidSource.id: HyperliquidSource,
    DexSource.id: DexSource,
    YahooSource.id: YahooSource,
    SyntheticSource.id: SyntheticSource,
}


def register_source(source: type[Source]) -> None:
    """Add a data source (a ``Source`` subclass with an ``id``)."""
    if not source.id:
        raise ConfigError("a source needs an 'id'.")
    SOURCES[source.id] = source


def get_source(source_id: str, http: Http | None = None) -> Source:
    """A source instance; ``http`` lets tests inject a mock transport."""
    try:
        return SOURCES[source_id](http)
    except KeyError:
        raise ConfigError(
            f"unknown data source '{source_id}'. Sources: {', '.join(SOURCES)}."
        ) from None


def describe_sources() -> list[dict[str, Any]]:
    """Every source with its markets (for the download form)."""
    out = []
    for cls in SOURCES.values():
        out.append(
            {
                "id": cls.id,
                "name": cls.name,
                "description": cls.description,
                "notes": list(cls.notes),
                "markets": [m.to_dict() for m in cls.markets],
            }
        )
    return out


__all__ = ["SOURCES", "Http", "Source", "describe_sources", "get_source", "register_source"]
