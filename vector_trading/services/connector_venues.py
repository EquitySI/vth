"""The venue list of the account center (``connectors venues``, ``GET /connectors/venues``) and
the owner of a connector row.

One row per venue of the table (``connectors/venues/table.py``, Spec 33 section 15.1), in its
order, with what the PC can say about it: ``readiness`` (``not_installed`` while the package of
its live connector is absent or the venue is only planned, ``needs_setup`` while it has no
account, else ``ready``), the fields and auth steps of its connectors, the package to install
and how many accounts use it, whichever of its connectors they are of. A venue whose package is
not installed lists no fields. ``plugin`` is the catalog id of that package and
``restart_pending`` says it changed after this process started (CCR-41-14). ``missing`` names the
plugin of each connector of the venue that is not installed, with the one sentence of Spec 37
section 16.2, and ``reads_only`` the environments whose installed connector has no right to order
(``demo_guard.require_order_right``). No value of an account appears, and nothing here reads the
network.

The owner of a connector is the owner of the distribution its module comes from. Core is
``equitysi`` and ``official``; an installed package is ``official`` when its files came from
EquitySI (``names.is_official``, CCR-41-23), else ``community``; a package that is not installed has
the tier of its owner. A connector loaded from a file (``VT_CONNECTORS``) has no owner and is
``community``. A mark from here gives no right to order.
"""

from __future__ import annotations

import inspect
from collections.abc import Iterable, Mapping
from importlib import metadata
from typing import Any

from vector_trading.connectors import registry
from vector_trading.connectors.models import Environment
from vector_trading.connectors.venues import KNOWN_LIVE, VENUES, Venue
from vector_trading.connectors.venues.split import SANDBOX_SUFFIX, SECOND_SANDBOX
from vector_trading.extensions import ids
from vector_trading.extensions.ids import tier_of
from vector_trading.extensions.kinds import TIERS

__all__ = ["READINESS", "owner_fields", "plugin_fields", "venue_list", "with_owners"]

READINESS = ("not_installed", "needs_setup", "ready")
_CORE = "vector_trading"


def _modules(row: Mapping[str, Any]) -> list[str]:
    """The modules of the loaded classes of a ``connectors list`` row."""
    return [str(h.get("module") or "") for h in row.get("halves") or []]


def _provides(dist: metadata.Distribution, tops: frozenset[str]) -> set[str]:
    """The names of ``tops`` that ``dist`` installs, by the rule of
    ``metadata.packages_distributions``: its ``top_level.txt``, else its files."""
    declared = (dist.read_text("top_level.txt") or "").split()
    if declared:
        return set(tops.intersection(declared))
    record = dist.read_text("RECORD")
    if record is not None and not any(top in record for top in tops):
        return set()  # most packages: their files are neither parsed nor looked up on disk
    found = set()
    for path in dist.files or ():
        name = path.parts[0] if len(path.parts) > 1 else inspect.getmodulename(path) or str(path)
        if name in tops:
            found.add(name)
    return found


def _packages_of(rows: Iterable[Mapping[str, Any]]) -> dict[str, list[str]]:
    """``metadata.packages_distributions()`` for the top-level packages of the connectors in
    ``rows``. Core needs none, so no package is read while no plugin serves one; the answer
    is read anew each time, so an install or a removal shows at once."""
    tops = frozenset(m.split(".", 1)[0] for row in rows for m in _modules(row) if m) - {_CORE}
    found: dict[str, list[str]] = {}
    if tops:
        for dist in metadata.distributions():
            for top in _provides(dist, tops):
                found.setdefault(top, []).append(dist.metadata["Name"])
    return found


def _owner_of_distribution(name: str) -> str:
    return ids.identity(name).owner


def _owner_of_module(
    module: str, packages: Mapping[str, list[str]]
) -> tuple[str | None, str | None]:
    """``(owner, distribution)`` of a loaded connector module; core has no distribution of its
    own here, and a module loaded from a file has neither."""
    top = module.split(".", 1)[0]
    if top == _CORE:
        return ids.MAINTAINER_OWNER, None
    found = packages.get(top) or []
    if not found:
        return None, None
    name = sorted(found)[0]
    return _owner_of_distribution(name), name


def _installed_tier(owner: str, distribution: str | None) -> str:
    """The tier of an installed connector: core is official, a package follows its source."""
    if distribution is None:
        return tier_of(owner)
    from vector_trading.services import plugin_manager as pm
    from vector_trading.services.plugin_check import _source
    from vector_trading.services.plugin_sources import lookup

    dist = pm._distribution(distribution)
    source = None if dist is None else _source(dist)
    return TIERS[0 if lookup.official(owner, source) else 1]


def owner_fields(row: Mapping[str, Any], packages: Mapping[str, list[str]]) -> dict[str, Any]:
    """``{owner, tier}`` of one ``connectors list`` row; ``packages`` is
    ``importlib.metadata.packages_distributions()``, or its part for the rows (``_packages_of``)."""
    if row.get("installed"):
        owners = {_owner_of_module(m, packages) for m in _modules(row) if m}
        owner, distribution = owners.pop() if len(owners) == 1 else (None, None)
        tier = TIERS[1] if owner is None else _installed_tier(owner, distribution)
        return {"owner": owner, "tier": tier}
    package = row.get("install")
    owner = _owner_of_distribution(str(package)) if package else ids.MAINTAINER_OWNER
    return {"owner": owner, "tier": tier_of(owner)}


def with_owners(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """``connectors list`` rows with their ``owner`` and ``tier`` added."""
    rows = list(rows)
    packages = _packages_of(rows)
    return [{**row, **owner_fields(row, packages)} for row in rows]


def _distribution(
    venue: Venue, live: Mapping[str, Any] | None, packages: Mapping[str, list[str]]
) -> str | None:
    """The distribution that ships the venue's live connector: the one its module comes from when
    it is installed, else the package the table names; ``None`` for core and a planned venue."""
    if live is not None and live.get("installed"):
        tops = sorted({m.split(".", 1)[0] for m in _modules(live) if m} - {_CORE})
        found = sorted(packages.get(tops[0]) or []) if len(tops) == 1 else []
        return found[0] if found else None
    return KNOWN_LIVE.get(venue.live)


def plugin_fields(
    venue: Venue, live: Mapping[str, Any] | None, packages: Mapping[str, list[str]]
) -> dict[str, Any]:
    """``{plugin, restart_pending}`` of a venue row (CCR-41-14): the catalog id of the package
    that ships its live connector (``equitysi.connectors``), and whether that package changed after
    this process started."""
    from vector_trading.services.plugin_review_facts import restart_pending

    name = _distribution(venue, live, packages)
    if name is None:
        return {"plugin": None, "restart_pending": False}
    return {"plugin": ids.identity(name).id, "restart_pending": restart_pending(name)}


def _sentence(connector_id: str) -> str:
    from vector_trading.services import plugin_starter

    known = plugin_starter.sentence("connector", connector_id)
    return known or f"The connector '{connector_id}' is not installed."


def _missing(venue: Venue, rows: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The plugins of the venue's connectors that are not installed, as the client shows them:
    ``listed`` is false for one the catalog does not list yet, which has no install to offer."""
    from vector_trading.services import plugin_starter

    halves = [(venue.sandbox, "SANDBOX")]
    if venue.state == "built":
        halves.insert(0, (venue.live, "LIVE"))
    out = []
    for connector_id, environment in halves:
        if connector_id is None or (rows.get(connector_id) or {}).get("installed"):
            continue
        row = plugin_starter.serving("connector", connector_id)
        if row is not None:
            out.append(
                {
                    "connector": connector_id, "environment": environment, "plugin": row.plugin,
                    "listed": plugin_starter.listed(row.plugin), "message": _sentence(connector_id),
                }
            )  # fmt: skip
    return out


def _reads_only(venue: Venue, classes: Mapping[tuple[str, Environment], type]) -> list[str]:
    """The environments whose installed connector may not order, asked of the one check of an
    order."""
    from vector_trading.connectors import demo_guard
    from vector_trading.connectors.errors import AccountHalted

    out = []
    for connector_id, environment in (
        (venue.live, Environment.LIVE),
        (venue.sandbox, Environment.SANDBOX),
    ):
        cls = classes.get((connector_id or "", environment))
        if connector_id is None or cls is None:
            continue
        try:
            url = demo_guard.class_base_url(cls, environment)
            demo_guard.require_order_right(connector_id, environment, cls, url)
        except AccountHalted:
            out.append(environment.value)
    return out


def _venue_id(connector: str, row: Mapping[str, Any] | None) -> str:
    """The venue an account of ``connector`` belongs to: what the connector's row says, else, for
    an account whose plugin was removed, what the id says (Spec 34 sections 12.2 and 12.8)."""
    said = (row or {}).get("venue")
    return str(said or SECOND_SANDBOX.get(connector) or connector.removesuffix(SANDBOX_SUFFIX))


def _readiness(venue: Venue, live: Mapping[str, Any] | None, accounts: int) -> tuple[str, str]:
    if venue.state != "built" or live is None:
        return "not_installed", "Not built yet."
    if not live.get("installed"):
        return "not_installed", _sentence(venue.live)
    if accounts == 0:
        return "needs_setup", "No account yet: add one."
    return "ready", ""


def venue_list(
    connectors: Iterable[dict[str, Any]], accounts: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """The venue rows from the ``connectors list`` rows and the account views of
    ``connectors accounts``. A planned venue is the maintainer's."""
    rows = {str(row["id"]): row for row in connectors}
    packages = _packages_of(rows.values())
    classes = registry.discover()
    used: dict[str, int] = {}
    for account in accounts:
        connector = str(account.get("key") or "").split(":", 1)[0]
        venue_id = _venue_id(connector, rows.get(connector))
        used[venue_id] = used.get(venue_id, 0) + 1
    out = []
    for venue in VENUES:
        live = rows.get(venue.live)
        sandbox = rows.get(venue.sandbox) if venue.sandbox else None
        count = used.get(venue.venue, 0)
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
                **plugin_fields(venue, live, packages),
                "missing": _missing(venue, rows),
                "reads_only": _reads_only(venue, classes),
            }
        )
    return out
