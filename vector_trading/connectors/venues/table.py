"""The venue table of Spec 33 section 15.5: one row per venue, in the order of section 15.1.

This module is **data**: it imports nothing from a venue distribution, so the account center can
list a venue whose live connector is not installed, and a venue that is only planned. A venue's
own card sets its row to ``built`` (section 15.6). ``connectors list`` returns the rows as the
additive ``venues`` array of ``vt.connectors.list.v1``; a row holds no account data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

__all__ = ["VENUES", "Venue", "venue_rows"]


@dataclass(frozen=True, slots=True)
class Venue:
    """One venue of the account center (Spec 33 sections 15.1, 15.2 and 15.5)."""

    venue: str
    name: str
    #: ``stock_brokers`` or ``crypto_exchanges``.
    group: str
    region: str
    #: The sandbox connector id, or ``None`` when the venue has no test environment.
    sandbox: str | None
    #: The live connector id.
    live: str
    #: ``built`` or ``planned``.
    state: str
    #: ``spot``, ``perpetual``, ``margin`` and ``short``, each ``yes``, ``later`` or ``no``.
    capabilities: dict[str, str]
    #: The vth source id (or ``None``) and whether its data is public.
    market_data: dict[str, Any]

    def row(self) -> dict[str, Any]:
        """The venue as the JSON row of ``connectors list``: a new copy, in the spec's key order."""
        return {
            "venue": self.venue,
            "name": self.name,
            "group": self.group,
            "region": self.region,
            "sandbox": self.sandbox,
            "live": self.live,
            "state": self.state,
            "capabilities": dict(self.capabilities),
            "market_data": dict(self.market_data),
        }


def _capabilities(perpetual: str) -> dict[str, str]:
    """Spot is built or in the first connector for all ten; margin and short come later."""
    return {"spot": "yes", "perpetual": perpetual, "margin": "later", "short": "later"}


def _data(source: str | None) -> dict[str, Any]:
    return {"source": source, "public": source is not None}


def _venue(
    venue: str,
    name: str,
    group: str,
    region: str,
    *,
    sandbox: bool,
    state: str,
    perpetual: str,
    source: str | None,
) -> Venue:
    return Venue(
        venue=venue,
        name=name,
        group=group,
        region=region,
        sandbox=f"{venue}-sandbox" if sandbox else None,
        live=venue,
        state=state,
        capabilities=_capabilities(perpetual),
        market_data=_data(source),
    )


_BROKERS = "stock_brokers"
_EXCHANGES = "crypto_exchanges"

#: The ten rows of Spec 33 section 15.1, in its order. The market data source is the one of
#: section 15.2: ``alpaca`` and ``ibkr`` have none in vth.
VENUES: tuple[Venue, ...] = (
    _venue(
        "dnse",
        "DNSE",
        _BROKERS,
        "Vietnam",
        sandbox=True,
        state="built",
        perpetual="no",
        source="dnse",
    ),
    _venue(
        "ssi",
        "SSI",
        _BROKERS,
        "Vietnam",
        sandbox=False,
        state="built",
        perpetual="no",
        source="vietnam",
    ),
    _venue(
        "alpaca",
        "Alpaca Markets",
        _BROKERS,
        "United States",
        sandbox=True,
        state="planned",
        perpetual="no",
        source=None,
    ),
    _venue(
        "ibkr",
        "Interactive Brokers",
        _BROKERS,
        "many markets",
        sandbox=True,
        state="planned",
        perpetual="no",
        source=None,
    ),
    _venue(
        "binance",
        "Binance",
        _EXCHANGES,
        "global",
        sandbox=True,
        state="built",
        perpetual="later",
        source="binance",
    ),
    _venue(
        "okx",
        "OKX",
        _EXCHANGES,
        "global",
        sandbox=True,
        state="built",
        perpetual="later",
        source="okx",
    ),
    _venue(
        "bybit",
        "Bybit",
        _EXCHANGES,
        "global",
        sandbox=True,
        state="built",
        perpetual="later",
        source="bybit",
    ),
    _venue(
        "bitget",
        "Bitget",
        _EXCHANGES,
        "global",
        sandbox=True,
        state="planned",
        perpetual="later",
        source="bitget",
    ),
    _venue(
        "gate",
        "Gate.io",
        _EXCHANGES,
        "global",
        sandbox=True,
        state="planned",
        perpetual="later",
        source="gate",
    ),
    _venue(
        "htx",
        "HTX",
        _EXCHANGES,
        "global",
        sandbox=False,
        state="planned",
        perpetual="later",
        source="htx",
    ),
)


def venue_rows() -> list[dict[str, Any]]:
    """The table as the ``venues`` array of ``connectors list``; every call returns new rows."""
    return [venue.row() for venue in VENUES]
