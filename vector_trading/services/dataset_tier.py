"""Where a dataset or a profile comes from: ``tier``, ``owner`` and ``plugin`` of its row.

A dataset or profile file that vth installed as a plugin has an install record
(``plugin_datasets``, ``plugin_profiles``); its row takes the item's owner (``owner/name``) and the
tier of the source its record names (``names.is_official``, CCR-41-23), as ``vth plugins list``
does: an item of the maintainer from the shipped catalog or from EquitySI's own address is
``official``, the same id from a local folder, and any item of another owner, is ``community``.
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

#: The fields of a row that no plugin installed.
NOT_INSTALLED: dict[str, Any] = {"tier": TIERS[0], "owner": None, "plugin": None}


def item_fields(item_id: str | None) -> dict[str, Any]:
    """``{tier, owner, plugin}`` of the dataset installed from the item ``item_id``
    (``owner/name``), by its install record; the fields of :data:`NOT_INSTALLED` for None or a
    malformed id. An id without a record names no source, so it is not official."""
    if not item_id or "/" not in item_id:
        return dict(NOT_INSTALLED)
    from vector_trading.services import plugin_datasets  # loads polars: not for ``profiles list``

    return _fields(item_id, plugin_datasets.record_of(item_id))


def _fields(item_id: str, record: dict[str, Any] | None) -> dict[str, Any]:
    from vector_trading.services.plugin_address import source_of

    owner = item_id.split("/", 1)[0]
    official = record is not None and lookup.official(owner, source_of(record))
    return {"tier": TIERS[0 if official else 1], "owner": owner, "plugin": item_id}


def dataset_sources(records: Iterable[Mapping[str, Any]] | None = None) -> dict[str, str]:
    """``{dataset id: item id}`` of every dataset that a plugin installed."""
    if records is None:
        from vector_trading.services import plugin_datasets

        records = plugin_datasets.records()
    return {
        str(r["dataset_id"]): str(r["id"])
        for r in records
        if isinstance(r.get("dataset_id"), str) and isinstance(r.get("id"), str)
    }


def profile_fields(path: Path) -> dict[str, Any]:
    """``{tier, owner, plugin}`` of the profile file at ``path``, by its install record."""
    from vector_trading.services import plugin_profiles

    record = next((r for r in plugin_profiles._records() if r.get("file") == path.name), None)
    item_id = "" if record is None else str(record.get("id"))
    return _fields(item_id, record) if "/" in item_id else dict(NOT_INSTALLED)
