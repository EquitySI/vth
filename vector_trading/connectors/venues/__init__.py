"""The venue vocabulary: the live connectors and who ships them, the sealed names, the base.

This module is **data and one abstract base**: it imports nothing from a venue distribution, so
the ``install`` hint of ``CONNECTOR_ENVIRONMENT_UNAVAILABLE`` still names the package that is not
installed (Spec 34, section 5). Core holds no wire code of a venue: every venue connector, the
sandbox ones and the live ones, is a plugin that imports only the public connector API, which this
module is part of (section 12.1).
"""

from __future__ import annotations

from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import Environment
from vector_trading.connectors.venues.fence import require_sandbox_host as _require_sandbox_host
from vector_trading.connectors.venues.table import VENUES, Venue, venue_rows

__all__ = [
    "KNOWN_LIVE",
    "LIVE_NAMES",
    "SEALED",
    "SEALED_PREFIXES",
    "VENUES",
    "Venue",
    "VenueBase",
    "install_for",
    "venue_rows",
]

#: Each venue's live connector id and the distribution that ships it (Spec 34, section 12.3).
#:
#: A lookup, never an import: ``details.install`` and the ``connectors list`` row of a live
#: connector name a package that need not be installed. The values are fixed in core so a review
#: can read them in one place. The package of a sandbox connector is in ``demo_guard.ORDER_ROWS``.
KNOWN_LIVE: dict[str, str] = {
    "binance": "vector-trading-connectors",
    "okx": "vector-trading-connectors",
    "bybit": "vector-trading-connectors",
    "dnse": "vector-trading-connectors",
    "ssi": "vector-trading-connectors",
}

#: The name a live connector is listed under while its package is not installed.
LIVE_NAMES: dict[str, str] = {
    "binance": "Binance Spot",
    "okx": "OKX Spot",
    "bybit": "Bybit",
    "dnse": "DNSE OpenAPI",
    "ssi": "SSI",
}

#: Names a venue's ``wire.py`` owns: defined once per venue and never redefined by a half
#: (Spec 34, section 6, behaviour 27). ``HOSTS`` and ``MARKERS`` are data; the rest are the
#: mapping functions, including the fills-cursor rule (``fills_cursor``).
SEALED: tuple[str, ...] = (
    "ERROR_TABLE",
    "HOSTS",
    "MARKERS",
    "fills_cursor",
    "map_error",
    "map_status",
    "sign",
)

#: Prefix of every sealed parser name (``parse_instruments``, ``parse_order``, ...).
SEALED_PREFIXES: tuple[str, ...] = ("parse_",)


def install_for(connector_id: str, environment: Environment | str) -> str | None:
    """The distribution that ships ``(connector_id, environment)``, or ``None``.

    A live connector has the one of ``KNOWN_LIVE``, a sandbox connector the one of its row in the
    order table. The import is deferred because ``demo_guard`` is a layer above this data.
    """
    if str(environment) == str(Environment.LIVE):
        return KNOWN_LIVE.get(connector_id)
    from vector_trading.connectors.demo_guard import ORDER_ROWS

    row = ORDER_ROWS.get(connector_id)
    return row.package if row is not None and row.environment is Environment.SANDBOX else None


class VenueBase(Connector):
    """Shared parent of a venue's base class (``<V>Base``); abstract, so never registered.

    A venue's ``<V>Base`` holds the flow both connectors inherit and the complete host tables; a
    connector declares only the environment it serves and what differs (Spec 34, sections 3 and
    6). It stays abstract because no abstract operation is implemented here: the base is code to
    inherit, not a connector to open.
    """

    require_sandbox_host = _require_sandbox_host
