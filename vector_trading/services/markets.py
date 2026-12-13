"""The broker markets (Spec 27 section 15.1): the market of one type that a broker vth trades with
serves through its data source. Each has one dataset per bar size, ``<market>_<bar>``."""

from __future__ import annotations

import re
from dataclasses import dataclass

from vector_trading.errors import ConfigError
from vector_trading.services.sources import SOURCES, source_class
from vector_trading.services.sources.base import Market

#: The bar sizes of a market's datasets.
BARS = ("1m", "1d")
#: What a symbol of a market's list may look like: it becomes a name in a file and a request.
SYMBOL_RE = re.compile(r"[A-Z0-9][A-Z0-9_.-]{0,63}")


@dataclass(frozen=True)
class BrokerMarket:
    id: str
    broker: str
    #: ``spot``, ``perpetual``, ``stock`` or ``futures``.
    type: str
    source_markets: tuple[str, ...]

    @property
    def broker_name(self) -> str:
        cls = SOURCES.get(self.broker)  # a source that is not installed is still named
        return cls.name if cls else self.broker

    @property
    def currency(self) -> str:
        return self._source_market().currency

    @property
    def timezone(self) -> str:
        return self._source_market().timezone

    @property
    def source_market(self) -> str | None:
        """The one source market, or ``None`` when the market spans several."""
        return self.source_markets[0] if len(self.source_markets) == 1 else None

    def _source_market(self) -> Market:
        first = self.source_markets[0]
        return next(m for m in source_class(self.broker).markets if m.id == first)


def _crypto(broker: str) -> tuple[BrokerMarket, BrokerMarket]:
    return (
        BrokerMarket(f"{broker}_spot", broker, "spot", ("spot-usdt",)),
        BrokerMarket(f"{broker}_perp", broker, "perpetual", ("perp-usdt",)),
    )


MARKETS: tuple[BrokerMarket, ...] = (
    *_crypto("binance"),
    *_crypto("bybit"),
    *_crypto("okx"),
    BrokerMarket("dnse_stock", "dnse", "stock", ("hose", "hnx", "upcom")),
    BrokerMarket("dnse_futures", "dnse", "futures", ("futures",)),
)
_BY_ID = {market.id: market for market in MARKETS}


def available() -> tuple[BrokerMarket, ...]:
    """The broker markets whose source is installed: ``bybit`` and ``okx`` are packages, so
    their markets are listed and ranked only where the package is. A market of another source
    stays known by id, and a dataset of it stays readable."""
    return tuple(market for market in MARKETS if market.broker in SOURCES)


def get(market_id: str) -> BrokerMarket:
    found = _BY_ID.get(market_id)
    if found is None:
        raise ConfigError(f"'{market_id}' is not a broker market. Use one of {', '.join(_BY_ID)}.")
    return found


def dataset_id(market_id: str, bar: str) -> str:
    """The id of a market's dataset of one bar size."""
    if bar not in BARS:
        raise ConfigError(f"a market's dataset has bars of {' or '.join(BARS)}, not '{bar}'.")
    return f"{get(market_id).id}_{bar}"


def of_dataset(name: str) -> tuple[str, str] | None:
    """``(market id, bar)`` of a market's dataset id, ``None`` for any other id."""
    market_id, _, bar = name.rpartition("_")
    return (market_id, bar) if market_id in _BY_ID and bar in BARS else None


def parse_dataset_id(name: str) -> tuple[str, str]:
    """``(market id, bar)`` of ``<market>_<bar>``; any other text is a ``ConfigError``."""
    found = of_dataset(name)
    if found is None:
        raise ConfigError(
            f"'{name}' is not a market dataset id. Use <market>_<bar> with a market of "
            f"{', '.join(_BY_ID)} and a bar of {' or '.join(BARS)}."
        )
    return found
