"""One id, one environment: the data and rules of the sandbox and live split (Spec 34, 12).

``registry`` applies these at registration and resolution and exposes ``LEGACY_SANDBOX``; this
module holds no registry state and defines no connector class.
"""

from __future__ import annotations

import functools
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Final, cast

from vector_trading.connectors.base import Connector
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.models import Environment
from vector_trading.connectors.venues import KNOWN_LIVE, LIVE_NAMES, install_for

__all__ = [
    "LEGACY_SANDBOX",
    "SANDBOX_SUFFIX",
    "SECOND_SANDBOX",
    "VENUE_OF",
    "advice",
    "is_test",
    "kind_and_venue",
    "legacy_class",
    "not_installed",
    "validate",
]

#: An id ends with this, or is in ``SECOND_SANDBOX``, exactly when its class serves ``SANDBOX``
#: only (Spec 34, section 12.2).
SANDBOX_SUFFIX: Final = "-sandbox"

#: The connector of a venue's second test system, and its venue (section 12.8). Fixed in code: any
#: other id must end with ``SANDBOX_SUFFIX`` to serve ``SANDBOX``.
SECOND_SANDBOX: Final[Mapping[str, str]] = MappingProxyType({"binance-demo": "binance"})

#: The venue ids an account made before the split may carry with ``SANDBOX``, and the core
#: sandbox connector that serves such a document (section 12.4). A fixed table: it grows with no
#: new venue, because no account of a new venue predates the split.
LEGACY_SANDBOX: Final[Mapping[str, str]] = MappingProxyType(
    {
        "binance": "binance-sandbox",
        "bybit": "bybit-sandbox",
        "dnse": "dnse-sandbox",
        "okx": "okx-sandbox",
    }
)

#: Every core sandbox connector and its venue.
VENUE_OF: Final[Mapping[str, str]] = MappingProxyType(
    {sandbox: venue for venue, sandbox in LEGACY_SANDBOX.items()} | dict(SECOND_SANDBOX)
)


def _names_sandbox(connector_id: str) -> bool:
    """Whether an id says its class serves ``SANDBOX``."""
    return connector_id.endswith(SANDBOX_SUFFIX) or connector_id in SECOND_SANDBOX


def is_test(cls: type[Connector]) -> bool:
    """Whether ``cls`` is a fake: in memory, no network, serving both environments."""
    from vector_trading.connectors import fake

    named = cls.id == "fake" or cls.id.startswith("fake-")
    return named and issubclass(cls, fake._FakeBase)


def validate(cls: type[Connector]) -> None:
    """One venue connector, one environment, and the id says it (section 12.2)."""
    if is_test(cls):
        return
    environments = set(cls.capabilities.environments)
    where = f"{cls.__module__}.{cls.__qualname__}"
    if len(environments) != 1:
        raise ConnectorConfigError(
            f"connector '{cls.id}' from {where} declares {len(environments)} environments. A "
            f"venue connector serves exactly one: SANDBOX as '<venue>{SANDBOX_SUFFIX}', or LIVE "
            "as '<venue>'. Upgrade the package that ships it."
        )
    sandbox = Environment.SANDBOX in environments
    if sandbox != _names_sandbox(cls.id):
        rule = (
            f"serves SANDBOX, so its id must end with '{SANDBOX_SUFFIX}'"
            if sandbox
            else f"serves LIVE, so its id must not end with '{SANDBOX_SUFFIX}' or be one of "
            f"{', '.join(sorted(SECOND_SANDBOX))}"
        )
        raise ConnectorConfigError(
            f"connector '{cls.id}' from {where} {rule}. Upgrade the package that ships it."
        )


def kind_and_venue(cls: type[Connector]) -> tuple[str, str]:
    """The ``kind`` and ``venue`` of a registered connector's row (section 12.3)."""
    if is_test(cls):
        return "test", cls.id
    if _names_sandbox(cls.id):
        return "sandbox", SECOND_SANDBOX.get(cls.id, cls.id.removesuffix(SANDBOX_SUFFIX))
    return "live", cls.id


def advice(connector_id: str, environment: Environment, installed: bool) -> str | None:
    """What to use instead of a key with no class, for a venue's own ids (section 12.2)."""
    sandbox = LEGACY_SANDBOX.get(connector_id)
    if environment is Environment.SANDBOX and connector_id in KNOWN_LIVE:
        use = (
            f"for a test account use '{sandbox}'"
            if sandbox
            else "this venue has no sandbox connector"
        )
        return f"connector '{connector_id}' serves LIVE, not SANDBOX; {use}."
    if environment is not Environment.LIVE:
        return None
    venue = VENUE_OF.get(connector_id)
    if venue is not None:
        return (
            f"connector '{connector_id}' serves SANDBOX, not LIVE; for a live account use "
            f"'{venue}'."
        )
    if connector_id in KNOWN_LIVE and not installed:
        hint = f", or use '{sandbox}' for a test account" if sandbox else ""
        return (
            f"connector '{connector_id}' is not installed. Install "
            f"'{KNOWN_LIVE[connector_id]}' at the PC's terminal for LIVE{hint}."
        )
    return None


@functools.cache
def legacy_class(cls: type[Connector], venue: str) -> type[Connector]:
    """``cls`` answering to the venue id, so an old account keeps its name everywhere.

    Only the id differs: the environment fence, the hosts and the module are ``cls``'s own, so
    the account's credential file, journals, halt file, order ids and field variables stay.
    """
    return cast(
        "type[Connector]",
        type(cls.__name__, (cls,), {"id": venue, "__module__": cls.__module__}),
    )


def not_installed(connector_id: str) -> dict[str, Any]:
    """The row of a venue's live connector whose package is absent: data, nothing imported.

    It carries every key of an installed row, empty where only the package could say, so a
    client reads one shape.
    """
    return {
        "id": connector_id,
        "name": LIVE_NAMES.get(connector_id, connector_id),
        "version": "",
        "description": "Real money. Install the connector package at the PC's terminal.",
        "fields": [],
        "auth_steps": [],
        "capabilities": {
            "markets": [],
            "order_types": [],
            "tifs": [],
            "environments": [Environment.LIVE.value],
            "supports_cancel": False,
            "supports_partial_fill": False,
            "supports_stream": False,
            "supports_quote": False,
            "instrument_source": "venue",
            "notes": "",
        },
        "halves": [],
        "kind": "live",
        "venue": connector_id,
        "installed": False,
        "install": install_for(connector_id, Environment.LIVE),
    }
