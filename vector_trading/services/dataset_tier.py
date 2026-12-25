"""Where a dataset or a profile comes from: ``tier``, ``owner`` and ``plugin`` of its row.

A dataset or profile file vth installed from a catalog item has an install record
(``plugin_datasets``, ``plugin_profiles``); its row takes the item's owner (``owner/name``) and
the tier of its source (``names.is_official``, CCR-41-23): only an install from the shipped catalog
writes such a record, so an item of the maintainer is ``official`` and any other ``community``.
Any other row (a built-in, a download, an import, a file the person wrote) is ``official`` with
no owner and no plugin. Nothing here reads the network.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from vector_trading.extensions.contracts import TIERS
from vector_trading.services.plugin_sources import lookup

__all__ = ["dataset_sources", "item_fields", "profile_fields"]

#: The fields of a row that no catalog item installed.
NOT_INSTALLED: dict[str, Any] = {"tier": TIERS[0], "owner": None, "plugin": None}


def item_fields(item_id: str | None) -> dict[str, Any]:
    """``{tier, owner, plugin}`` of a row installed from the catalog item ``item_id``
    (``owner/name``); the fields of :data:`NOT_INSTALLED` for None or a malformed id."""
    if not item_id or "/" not in item_id:
        return dict(NOT_INSTALLED)
    owner = item_id.split("/", 1)[0]
    tier = TIERS[0 if lookup.official(owner, lookup.FROM_CATALOG) else 1]
    return {"tier": tier, "owner": owner, "plugin": item_id}


def dataset_sources(records: Iterable[Mapping[str, Any]] | None = None) -> dict[str, str]:
    """``{dataset id: catalog item id}`` of every dataset installed from the catalog."""
    if records is None:
        from vector_trading.services import plugin_datasets

        records = plugin_datasets.records()
    return {
        str(r["dataset_id"]): str(r["id"])
        for r in records
        if isinstance(r.get("dataset_id"), str) and isinstance(r.get("id"), str)
    }


def profile_fields(path: Path) -> dict[str, Any]:
    """``{tier, owner, plugin}`` of the profile file at ``path``."""
    from vector_trading.services import plugin_profiles

    origin = plugin_profiles.origin_of(path)
    return item_fields(origin.split(":", 1)[1] if origin else None)
