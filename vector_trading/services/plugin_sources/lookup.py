"""Which source holds an item, and the installed side of a comparison with a catalog.

The sources are read in the order of the shipped list; an item is the first source's that holds it.
A source that cannot be read is skipped, and the refusal of the last one is what a person sees when
no source could be read at all.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from vector_trading.errors import ConfigError
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.base import (
    CatalogUnavailable,
    Listing,
    PluginSource,
    SourceCatalog,
)

__all__ = ["Found", "find_item", "read_all"]


@dataclass(frozen=True)
class Found:
    source: PluginSource
    catalog: SourceCatalog
    listing: Listing


def read_all(
    sources: Sequence[PluginSource] | None = None,
) -> tuple[list[tuple[PluginSource, SourceCatalog]], list[tuple[PluginSource, str]]]:
    """``(read, failed)``: the catalog of each source that has one, and the reason of each that
    has none."""
    read: list[tuple[PluginSource, SourceCatalog]] = []
    failed: list[tuple[PluginSource, str]] = []
    for source in registry.sources() if sources is None else sources:
        try:
            read.append((source, source.catalog()))
        except CatalogUnavailable as exc:
            failed.append((source, str(exc)))
    return read, failed


def find_item(plugin_id: str, sources: Sequence[PluginSource] | None = None) -> Found:
    """The first source that holds ``plugin_id``; ``CatalogUnavailable`` when no source could be
    read, ``ConfigError`` when the sources that could be read do not hold it."""
    read, failed = read_all(sources)
    for source, catalog in read:
        listing = catalog.holds(plugin_id)
        if listing is not None:
            return Found(source, catalog, listing)
    if not read and failed:
        raise CatalogUnavailable(failed[-1][1])
    where = ", ".join(f"{source.id} ({catalog.as_of})" for source, catalog in read)
    raise ConfigError(f"no source holds {plugin_id[:60]}; read: {where or 'none'}")
