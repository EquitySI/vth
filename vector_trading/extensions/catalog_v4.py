"""The lines of a version 4 catalog (``vth.plugin.catalog.v4``, Spec 41 section 15.7).

Version 4 is version 3 plus the kinds that came later. A line of a kind that this vth does not know
is left out and counted, so that a kind of a later vth never takes the whole catalog away. Every
other line passes the checks of version 3, and a fault in it refuses the catalog. The module is
pure, as ``catalog_v3.py`` is.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any, Final

from vector_trading.extensions.catalog import CatalogEntry
from vector_trading.extensions.catalog_v3 import ManifestAt, read_entry_v3
from vector_trading.extensions.contracts import CATALOG_KINDS, FORMER_KINDS, PLUGIN_KINDS

__all__ = ["is_later_kind", "read_entries_v4"]

_KIND: Final = re.compile(r"[a-z][a-z0-9-]{0,39}", re.ASCII)


def is_later_kind(kind: object) -> bool:
    """Whether ``kind`` is the name of a kind this vth does not know: a text of the form of a kind
    that is none of ``PLUGIN_KINDS``. A former name (``js``, ``source``) is no later kind."""
    return (
        isinstance(kind, str)
        and _KIND.fullmatch(kind) is not None
        and kind not in PLUGIN_KINDS
        and kind not in CATALOG_KINDS
        and kind not in FORMER_KINDS
    )


def read_entries_v4(
    listed: Sequence[Any], manifest_at: ManifestAt | None
) -> tuple[tuple[CatalogEntry, ...], int]:
    """``(the entries, how many lines were left out)``. Of a line that is left out only the kind is
    read: what else it must hold is known to a later vth."""
    entries = []
    left_out = 0
    for index, raw in enumerate(listed):
        if isinstance(raw, dict) and is_later_kind(raw.get("kind")):
            left_out += 1
            continue
        entries.append(read_entry_v3(raw, index, manifest_at, PLUGIN_KINDS))
    return tuple(entries), left_out
