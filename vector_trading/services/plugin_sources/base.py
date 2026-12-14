"""The seam of a plugin source and what one source holds (Spec 41 section 15).

A source publishes one catalog, the root ``index.json`` of a repository, for every kind of item. The
core installer takes only a folder of plain files from a source (``stage``) and reads nothing else
of it; the assets and the entry text of an item are blobs of the pinned revision (``read_file``).
So a later service is another entry of the shipped list and needs no change of the installer.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from vector_trading.extensions.catalog import CatalogEntry

if TYPE_CHECKING:
    from vector_trading._core import ConfigError, DataError
else:
    from vector_trading.errors import ConfigError, DataError

__all__ = [
    "Asset",
    "CatalogUnavailable",
    "FileMissing",
    "FileTooLarge",
    "Listing",
    "PluginSource",
    "SourceCatalog",
    "StagedFolder",
]


class CatalogUnavailable(DataError):
    """A source has no catalog to show: it has never been read and the read failed."""


class FileMissing(LookupError):
    """The pinned revision of a source holds no file at that path."""


class FileTooLarge(ConfigError):
    """A file of the pinned revision is larger than the limit it was read with."""


@dataclass(frozen=True)
class Asset:
    """One image of an item as the catalog lists it: its repository path, the SHA-256 and size
    the bytes must have, and its alternative text."""

    path: str
    sha256: str
    bytes: int
    alt: str = ""


@dataclass(frozen=True)
class Listing:
    """One item of a catalog: its id, the catalog line, the repository folder that holds its entry
    text and assets, and the images the catalog lists for it."""

    id: str
    entry: CatalogEntry
    entry_dir: str
    cover: Asset | None
    screenshots: tuple[Asset, ...]

    @property
    def assets(self) -> tuple[Asset, ...]:
        return (() if self.cover is None else (self.cover,)) + self.screenshots


@dataclass(frozen=True)
class SourceCatalog:
    """What one source holds at ``commit``, the pin every install and every file read uses.

    ``index_revision`` and ``generated_at`` are the fields of the document; ``checked_at`` is when
    the source last asked its remote. ``offline`` is true when the last read of the remote failed
    and this is the last good copy; ``error`` then says why."""

    source_id: str
    commit: str
    index_revision: int | None
    generated_at: str | None
    checked_at: str
    offline: bool
    error: str | None
    entries: tuple[Listing, ...]

    @property
    def revision(self) -> str:
        """The pin of this read (a commit SHA, or any opaque pin of a service)."""
        return self.commit

    @property
    def as_of(self) -> str:
        """``as of <generated_at>, offline`` for a copy that could not be refreshed, else the
        time of the document."""
        when = self.generated_at or self.checked_at
        return f"as of {when}, offline" if self.offline else f"as of {when}"

    def find(self, plugin_id: str) -> Listing:
        """The item called ``plugin_id``; ``ConfigError`` when the source does not hold it."""
        for listing in self.entries:
            if listing.id == plugin_id:
                return listing
        raise ConfigError(f"the source {self.source_id} holds no item {plugin_id}.")

    def holds(self, plugin_id: str) -> Listing | None:
        return next((item for item in self.entries if item.id == plugin_id), None)


@dataclass(frozen=True)
class StagedFolder:
    """The files of one version, written into ``path`` as plain files, read at ``revision``.

    ``content_id`` names the content (for git, the tree of the folder): a version that is released
    again with other files has another one."""

    path: Path
    revision: str
    content_id: str


@runtime_checkable
class PluginSource(Protocol):
    """Where items come from. ``id`` matches ``^[a-z0-9-]+$``; ``url`` is the repository; ``hosts``
    are what the source connects to and ``sends`` is one sentence on what leaves the machine, both
    shown to the person.

    ``catalog`` is read-only for the caller: it may refresh a local cache, at most once per 60 s,
    and never in the background. ``stage`` writes the files of one JS version at the pin ``commit``
    into the empty folder ``into``. ``read_file`` gives the bytes of one file of that pin, at most
    ``limit`` of them; ``FileMissing`` when there is none."""

    id: str
    url: str
    hosts: tuple[str, ...]
    sends: str

    def catalog(self, *, refresh: bool = False) -> SourceCatalog: ...

    def stage(self, listing: Listing, version: str, commit: str, into: Path) -> StagedFolder: ...

    def read_file(self, commit: str, path: str, *, limit: int) -> bytes: ...


def asset_map(catalog: SourceCatalog) -> Mapping[str, Asset]:
    """Every image the catalog lists, by path."""
    return {asset.path: asset for item in catalog.entries for asset in item.assets}
