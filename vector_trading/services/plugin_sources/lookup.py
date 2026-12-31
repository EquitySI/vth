"""Which source holds an item, what is installed, and the name rule over both (Spec 41 section 8.6).

The sources are read in the order of the shipped list; an item is the first source's that holds it.
A source that cannot be read is skipped, and the refusal of the last one is what a person sees when
no source could be read at all.

``extensions/names.py`` decides what a name means; this module gives it the lines of the catalog and
the installed plugins. ``lines``, ``installed``, ``official``, ``renamed`` and ``address`` read this
machine only: the local copy of a catalog and the install records.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.extensions import names
from vector_trading.services.plugin_sources import _clean, registry
from vector_trading.services.plugin_sources.base import (
    CatalogUnavailable,
    Listing,
    PluginSource,
    SourceCatalog,
)

__all__ = [
    "FROM_CATALOG",
    "Found",
    "address",
    "find_item",
    "installed",
    "lines",
    "official",
    "read_all",
    "renamed",
    "typed",
]

_TEXT_MAX = 120

#: The source of what the shipped catalog lists, as the name rule reads it.
FROM_CATALOG: dict[str, Any] = {"kind": "catalog"}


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


def find_item(
    text: str,
    sources: Sequence[PluginSource] | None = None,
    *,
    command: str | None = None,
    notice: Callable[[str], None] | None = None,
) -> Found:
    """The item ``text`` names, in the first source that holds it; ``CatalogUnavailable`` when no
    source could be read, ``ConfigError`` when the sources that could be read do not hold it.

    Without ``command`` nobody can answer a question, so ``text`` is a full id or an exact package
    name. With it ``text`` is what a person typed for ``vth plugins <command>``, read by the name
    rule (``names.resolve``); ``notice`` says when it was a former name."""
    if not isinstance(text, str) or not 0 < len(text) <= _TEXT_MAX:
        raise ConfigError("an item is named by its id, such as owner/name or owner.slug")
    read, failed = read_all(sources)
    held: dict[str, Found] = {}
    for source, catalog in read:
        for listing in catalog.entries:
            held.setdefault(listing.id, Found(source, catalog, listing))
    known = tuple(names.line_of(found.listing.entry) for found in held.values())
    if command is None:
        plugin = names.exact(text, known)
        if plugin is None and (parts := names.split(text)) is not None:
            _refuse_former(text, names.former_line(*parts, known))
    else:
        choice = names.resolve(text, names.Known(known, known), command=command)
        plugin = None if choice is None else choice.plugin
        if choice is not None and choice.notice and notice is not None:
            notice(choice.notice)
    if plugin is not None:
        return held[plugin.id]
    if not read and failed:
        raise CatalogUnavailable(failed[-1][1])
    where = ", ".join(f"{source.id} ({catalog.as_of})" for source, catalog in read)
    raise ConfigError(f"no source holds {_clean(text, 60)}; read: {where or 'none'}")


def _refuse_former(text: str, line: names.Named | None) -> None:
    if line is not None:
        raise ConfigError(f"{_clean(text, 60)} is now {line.full}: use that id")


# ---------------------------------------------------------------------- this machine


def lines() -> tuple[names.Named, ...]:
    """The lines of the local copy of every shipped source's catalog, without any request; the
    first source wins when two hold one id."""
    found: dict[str, names.Named] = {}
    for source in registry.sources():
        cached = getattr(source, "cached", None)
        catalog = cached() if callable(cached) else None
        if isinstance(catalog, SourceCatalog):
            for listing in catalog.entries:
                found.setdefault(listing.id, names.line_of(listing.entry))
    return tuple(found.values())


def official(owner: str, source: Mapping[str, Any] | None) -> bool:
    """Whether an installed plugin of ``owner`` came from EquitySI, by its recorded ``source``
    (``names.is_official``): the mark, and the data only an official page may read."""
    shipped: list[str] = []
    for listed in registry.sources():
        git = getattr(listed, "git_url", None)
        shipped += [listed.url, *([git] if isinstance(git, str) else [])]
    return names.is_official(owner, source, shipped)


def renamed(plugin_id: str) -> str | None:
    """What ``update`` says of an installed plugin whose id a line of the catalog had before
    (``names.renamed_text``); ``None`` for every other id."""
    parts = names.split(plugin_id)
    line = None if parts is None else names.former_line(*parts, lines())
    return None if line is None else names.renamed_text(plugin_id, line)


def address(url: str, notice: Callable[[str], None] | None = None) -> str:
    """``url``, or the present address of the repository when it names a former one of a line of
    the catalog. ``notice`` names both: a person typed the address."""
    current = names.current_address(url, lines())
    if current != url and notice is not None:
        notice(f"{url} is now {current}")
    return current


def installed(first: str | None = None) -> tuple[names.Named, ...]:
    """Every plugin installed here, of all kinds, from the install records: packages, profiles of
    both kinds, datasets, then pages, or the kind ``first`` before the others."""
    former = {line.id: line.former for line in lines()}

    def named(
        plugin_id: str, owner: str, name: str, kind: str, source: Any, package: str | None = None
    ) -> names.Named:
        mark = official(owner, source)
        return names.Named(plugin_id, owner, name, kind, mark, package, former.get(plugin_id, ()))

    out = [named(*row) for row in (*_packages(), *_copies(), *_pages())]
    return tuple(out if first is None else sorted(out, key=lambda plugin: plugin.kind != first))


def _packages() -> list[tuple[str, str, str, str, Any, str]]:
    from vector_trading.services import plugin_manager as pm
    from vector_trading.services.plugin_check import GROUP_KIND, _others, _source
    from vector_trading.services.plugin_packages import identity

    rows = [
        (spec.name, spec.kind, dist)
        for spec in pm.CATALOG
        if (dist := pm._distribution(spec.name)) is not None
    ]
    for name, dist, group, _entries in _others(
        pm._distributions(), [spec.name for spec in pm.CATALOG]
    ):
        rows.append((str(dist.metadata["Name"] or name), GROUP_KIND[group], dist))
    out: list[tuple[str, str, str, str, Any, str]] = []
    for name, kind, dist in rows:
        who = identity(name)
        out.append((who.id, who.owner, who.slug, kind, _source(dist), name))
    return out


def _copies() -> list[tuple[str, str, str, str, Any]]:
    from vector_trading.services import plugin_datasets, plugin_exec_profiles, plugin_profiles
    from vector_trading.services.plugin_address import source_of

    out = []
    for kind, records in (
        ("profile", plugin_profiles._records()),
        ("execution-profile", plugin_exec_profiles.records()),
        ("dataset", plugin_datasets.records()),
    ):
        for record in records:
            parts = names.split(str(record.get("id", "")))
            if parts is not None:
                out.append((str(record["id"]), *parts, kind, source_of(record)))
    return out


def _pages() -> list[tuple[str, str, str, str, Any]]:
    from vector_trading.services import js_plugins as host
    from vector_trading.services.js_plugin_layout import split_id

    out = []
    for plugin_id, folder in host.plugin_layouts(host.plugins_root()):
        owner, name = split_id(plugin_id)
        record = host.layout(folder).record
        out.append((plugin_id, owner, name, "page", (record or {}).get("source")))
    return out


def typed(
    text: str,
    command: str,
    *,
    notice: Callable[[str], None] | None = None,
    first: str | None = None,
) -> names.Named | None:
    """The installed plugin that a person means by ``text`` for ``vth plugins <command>``, or
    ``None`` when nothing installed has the name (``names.resolve``)."""
    if not isinstance(text, str) or not 0 < len(text) <= _TEXT_MAX:
        raise ConfigError("give a plugin id, such as owner/name or owner.slug")
    known = names.Known(installed(first), lines(), installed=True)
    choice = names.resolve(text, known, command=command)
    if choice is None:
        return None
    if choice.notice and notice is not None:
        notice(choice.notice)
    return choice.plugin
