"""The venue half vocabulary: which distribution ships each half, the sealed names, the base.

This module is **data and one abstract base**: it imports nothing from a venue distribution, so
the ``install`` hint of ``CONNECTOR_ENVIRONMENT_UNAVAILABLE`` still names the package that is not
installed (Spec 34, section 5). A venue's own modules live under this package
(``<venue>/wire.py``, ``<venue>/base.py``, ``<venue>/sandbox.py``); the live half lives in the
external distribution and imports only the public connector API.
"""

from __future__ import annotations

from vector_trading.connectors.base import Connector
from vector_trading.connectors.models import Environment

__all__ = [
    "KNOWN_HALVES",
    "SEALED",
    "SEALED_PREFIXES",
    "VenueBase",
    "install_for",
]

#: The distribution that ships each half of each venue, by environment (Spec 34, section 2.1).
#:
#: ``vector-trading`` ships every core sandbox half; ``vector-trading-connectors`` ships every
#: live half. A lookup, never an import: ``details.install`` names a package that need not be
#: installed. The values are fixed in core so a review can read them in one place; the
#: distribution of a live half is changed here, not in the error path.
KNOWN_HALVES: dict[str, dict[Environment, str]] = {
    "binance": {
        Environment.SANDBOX: "vector-trading",
        Environment.LIVE: "vector-trading-connectors",
    },
    "okx": {
        Environment.SANDBOX: "vector-trading",
        Environment.LIVE: "vector-trading-connectors",
    },
    "dnse": {
        Environment.SANDBOX: "vector-trading",
        Environment.LIVE: "vector-trading-connectors",
    },
    "bybit": {
        Environment.SANDBOX: "vector-trading",
        Environment.LIVE: "vector-trading-connectors",
    },
    "ssi": {
        Environment.LIVE: "vector-trading-connectors",
    },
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
    """The distribution that ships ``(connector_id, environment)``, or ``None`` when unknown."""
    wanted = str(environment)
    for candidate, distribution in KNOWN_HALVES.get(connector_id, {}).items():
        if str(candidate) == wanted:
            return distribution
    return None


class VenueBase(Connector):
    """Shared parent of a venue's base class (``<V>Base``); abstract, so never registered.

    A venue's ``<V>Base`` holds the flow both halves inherit and the complete host tables; a
    half declares only the environment it serves and what differs (Spec 34, sections 3 and 6).
    It stays abstract because no abstract operation is implemented here: the base is code to
    inherit, not a connector to open.
    """
