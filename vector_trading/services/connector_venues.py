"""The venue list of the account center (``connectors venues``, ``GET /connectors/venues``) and
the owner of a connector row.

One row per venue of the table (``connectors/venues/table.py``, Spec 33 section 15.1), in its
order, with what the PC can say about it: ``readiness`` (``not_installed`` while the package of
its live connector is absent or the venue is only planned, ``needs_setup`` while it has no
account, else ``ready``), the fields and auth steps of its connectors, the package to install
and how many accounts use it. A venue whose package is not installed lists no fields. No value
of an account appears, and nothing here reads the network.

The owner of a connector is the owner of the distribution its module comes from: core and the
maintainer's packages are ``equitysi`` (``official``), any other package is ``community``. A
connector loaded from a file (``VT_CONNECTORS``) has no owner and is ``community``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from importlib import metadata
from typing import Any

from vector_trading.connectors.venues import KNOWN_LIVE, VENUES, Venue
from vector_trading.extensions import ids
from vector_trading.extensions.entry import tier_of

__all__ = ["READINESS", "owner_fields", "venue_list", "with_owners"]

READINESS = ("not_installed", "needs_setup", "ready")
_CORE = "vector_trading"


def _owner_of_distribution(name: str) -> str:
    from vector_trading.services import plugin_packages

    return plugin_packages.identity(name).owner


def _owner_of_module(module: str, packages: Mapping[str, list[str]]) -> str | None:
    top = module.split(".", 1)[0]
    if top == _CORE:
        return ids.MAINTAINER_OWNER
    found = packages.get(top) or []
    return _owner_of_distribution(sorted(found)[0]) if found else None


def owner_fields(row: Mapping[str, Any], packages: Mapping[str, list[str]]) -> dict[str, Any]:
    """``{owner, tier}`` of one ``connectors list`` row; ``packages`` is
    ``importlib.metadata.packages_distributions()``."""
    owner: str | None
    if row.get("installed"):
        modules = [str(h.get("module") or "") for h in row.get("halves") or []]
        owners = {_owner_of_module(m, packages) for m in modules if m}
        owner = owners.pop() if len(owners) == 1 else None
    else:
        package = row.get("install")
        owner = _owner_of_distribution(str(package)) if package else ids.MAINTAINER_OWNER
    return {"owner": owner, "tier": tier_of(owner) if owner is not None else "community"}


def with_owners(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """``connectors list`` rows with their ``owner`` and ``tier`` added."""
    packages = metadata.packages_distributions()
    return [{**row, **owner_fields(row, packages)} for row in rows]


def _readiness(venue: Venue, live: Mapping[str, Any] | None, accounts: int) -> tuple[str, str]:
    if venue.state != "built" or live is None:
        return "not_installed", "Not built yet."
    if not live.get("installed"):
        package = KNOWN_LIVE.get(venue.live)
        return "not_installed", f"Install '{package}' at the PC's terminal."
    if accounts == 0:
        return "needs_setup", "No account yet: add one."
    return "ready", ""


def venue_list(
    connectors: Iterable[dict[str, Any]], accounts: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """The venue rows from the ``connectors list`` rows and the account views of
    ``connectors accounts``. A planned venue is the maintainer's."""
    rows = {str(row["id"]): row for row in connectors}
    packages = metadata.packages_distributions()
    used: dict[str, int] = {}
    for account in accounts:
        connector = str(account.get("key") or "").split(":", 1)[0]
        used[connector] = used.get(connector, 0) + 1
    out = []
    for venue in VENUES:
        live = rows.get(venue.live)
        sandbox = rows.get(venue.sandbox) if venue.sandbox else None
        count = used.get(venue.live, 0) + (used.get(venue.sandbox, 0) if venue.sandbox else 0)
        readiness, detail = _readiness(venue, live, count)
        installed = readiness != "not_installed"
        source = live or sandbox
        tier = (
            owner_fields(source, packages)
            if source is not None
            else {"owner": ids.MAINTAINER_OWNER, "tier": tier_of(ids.MAINTAINER_OWNER)}
        )
        out.append(
            {
                **venue.row(),
                "readiness": readiness,
                "detail": detail or None,
                "package": None if installed else KNOWN_LIVE.get(venue.live),
                "accounts": count,
                "fields": list(live["fields"]) if installed and live else [],
                "auth_steps": list(live["auth_steps"]) if installed and live else [],
                "sandbox_fields": list(sandbox["fields"]) if sandbox else [],
                "sandbox_auth_steps": list(sandbox["auth_steps"]) if sandbox else [],
                **tier,
            }
        )
    return out
