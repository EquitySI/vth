"""One rule for the names of plugins (Spec 41 section 8.6): what a person reads, what a typed name
means, which plugin is official, and where a renamed one is now.

* A plugin of EquitySI is shown by its name, any other as ``<owner>/<name>`` (``display_name``).
* Official means that the files came from EquitySI (``is_official``). The recorded source of an
  installed plugin decides, never the name a person typed.
* A typed name is a full id, an exact package name, a bare name or a former name, in that order
  (``resolve``). Two plugins that fit are refused with their full ids; none is preferred.
* A former name is a word that its author wrote, so it never chooses code for a person: a bare one
  installs nothing, and the present name of a plugin of the catalog is never read as a former one.
* An address with a former repository name leads to the present one (``current_address``), without
  the redirect of a host.

The module is pure: no disk, network, clock or environment. ``services/plugin_sources/lookup.py``
gives it the lines of the catalog and what is installed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids

__all__ = [
    "Choice",
    "Known",
    "Named",
    "current_address",
    "display_name",
    "exact",
    "former_line",
    "is_official",
    "line_of",
    "renamed_text",
    "resolve",
    "split",
]

#: The login of EquitySI at the host of its repositories, compared without regard to case.
_OFFICIAL_ADDRESS: Final = re.compile(
    r"https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100})"
)
_ADDRESS: Final = re.compile(
    r"https://([A-Za-z0-9.-]+)/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?/?"
)


@dataclass(frozen=True)
class Named:
    """A plugin as the name rule sees it: a line of the catalog or an installed plugin. ``id`` is
    the internal id (``<owner>/<name>``, ``<owner>.<slug>`` of a package, or the name of a package
    without an owner), ``kind`` one of the five kinds, ``package`` the distribution name of a
    package, ``former`` its former names and ``repository`` its present address."""

    id: str
    owner: str
    name: str
    kind: str
    official: bool
    package: str | None = None
    former: tuple[str, ...] = ()
    repository: str | None = None

    @property
    def full(self) -> str:
        """The full id as a person types it: ``<owner>/<name>``."""
        return ids.display_id(self.owner, self.name) if self.owner else self.name

    @property
    def display_name(self) -> str:
        """How a person reads it: ``display_name`` of its owner, name and mark."""
        return display_name(self.owner, self.name, self.official)


@dataclass(frozen=True)
class Known:
    """What a typed name may mean. ``plugins`` are the candidates: the lines of the catalog
    (``installed`` false) or the installed plugins, first the one that wins when two share one id.
    ``lines`` are the lines of the catalog, whose present names are never read as former ones."""

    plugins: tuple[Named, ...]
    lines: tuple[Named, ...] = ()
    installed: bool = False


@dataclass(frozen=True)
class Choice:
    """The plugin a typed name means, and what to tell the person when it was a former name."""

    plugin: Named
    notice: str | None = None


def line_of(entry: Any) -> Named:
    """The ``Named`` of a ``catalog.CatalogEntry``."""
    return Named(
        id=entry.id,
        owner=entry.owner,
        name=entry.slug or entry.name,
        kind=entry.plugin_kind,
        official=entry.tier == "official",
        package=entry.name if entry.package else None,
        former=tuple(entry.former_names),
        repository=entry.repository,
    )


def is_official(owner: str, source: Mapping[str, Any] | None, shipped: Iterable[str]) -> bool:
    """Whether an installed plugin came from EquitySI: its owner is ``equitysi`` and its files came
    from the shipped catalog (only such an install records the kind ``catalog``), from one of the
    ``shipped`` addresses, or from a repository of the login EquitySI at ``https://github.com``
    (the host exact, the login without regard to case). A folder, any other address and no record
    are not official."""
    if owner != ids.MAINTAINER_OWNER or not source:
        return False
    if source.get("kind") == "catalog":
        return True
    url = source.get("url")
    if source.get("kind") != "git" or not isinstance(url, str):
        return False
    address = url.removesuffix("/")
    if address in {known.removesuffix("/") for known in shipped if known}:
        return True
    match = _OFFICIAL_ADDRESS.fullmatch(address)
    return (
        match is not None
        and match[1].lower() == ids.MAINTAINER_OWNER
        and match[2] not in (".", "..")
    )


def display_name(owner: str, name: str, official: bool) -> str:
    """How a person reads a plugin: the name alone when it is official or has no owner, else
    ``<owner>/<name>``."""
    return name if official or not owner else ids.display_id(owner, name)


def split(text: str) -> tuple[str, str] | None:
    """``(owner, name)`` of ``<owner>/<name>`` or ``<owner>.<name>``, with ``vth/<name>`` read as
    ``equitysi/<name>``; ``None`` for a bare name."""
    for separator in "/.":
        owner, found, name = text.partition(separator)
        if found:
            former = separator == "/" and owner == ids.FORMER_OWNER
            return (ids.MAINTAINER_OWNER if former else owner), name
    return None


def exact(text: str, plugins: Sequence[Named]) -> Named | None:
    """The one of ``plugins`` that ``text`` names in full: by its id, by ``<owner>/<name>`` or
    ``<owner>.<name>``, or by its exact package name. Never a bare or a former name. Two that
    ``<owner>/<name>`` fits (a page and a package) are told apart by the id alone."""
    for plugin in plugins:
        if plugin.owner and plugin.id == text:
            return plugin
    parts = split(text)
    if parts is not None and parts[0]:
        found = _distinct(p for p in plugins if (p.owner, p.name) == parts)
        if len(found) > 1:
            raise _refusal(text, found, "", former=False)
        if found:
            return found[0]
    return next((p for p in plugins if p.package is not None and _is_package(text, p)), None)


def resolve(text: str, known: Known, *, command: str) -> Choice | None:
    """The plugin that the typed ``text`` means for ``vth plugins <command>``, or ``None`` when no
    candidate has the name. The first step that matches decides: a full id, an exact package name, a
    bare name that exactly one candidate has, a former name.

    ``ConfigError`` when a bare name fits several candidates, when a bare former name would choose
    a plugin of the catalog, and when it is the present name of a plugin that is not installed."""
    plugin = exact(text, known.plugins)
    if plugin is not None:
        return Choice(plugin)
    parts = split(text)
    if parts is None:
        return _bare(text, known, command)
    found = _distinct(p for p in known.plugins if p.owner == parts[0] and parts[1] in p.former)
    if len(found) > 1:
        raise _refusal(text, found, command, former=True)
    return Choice(found[0], f"{text} is now {found[0].full}") if found else None


def _bare(text: str, known: Known, command: str) -> Choice | None:
    found = _distinct(p for p in known.plugins if p.name == text)
    if len(found) > 1:
        raise _refusal(text, found, command, former=False)
    if found:
        return Choice(found[0])
    former = _distinct(p for p in known.plugins if text in p.former)
    if not former:
        return None
    present = _distinct(line for line in known.lines if line.name == text)
    if present:
        now, before = _listed(present), _listed(former)
        missing = "which is" if len(present) == 1 else "which are"
        raise ConfigError(
            f"{text} is {now}, {missing} not installed. {before} had this name before. "
            "Give the full id."
        )
    if len(former) > 1:
        raise _refusal(text, former, command, former=True)
    notice = f"{text} is now {former[0].full}"
    if not known.installed:
        raise ConfigError(f"{notice}. Run: vth plugins {command} {former[0].full}")
    return Choice(former[0], notice)


def _is_package(text: str, plugin: Named) -> bool:
    """A distribution name with an owner in it is its id and must be exact; any other is compared
    as pip compares names."""
    package = plugin.package or ""
    if plugin.owner and package == plugin.id:
        return package == text
    return "/" not in text and ids.pip_key(package) == ids.pip_key(text)


def _distinct(plugins: Iterable[Named]) -> list[Named]:
    """``plugins`` without a second one of an id, sorted by their full ids."""
    seen: dict[str, Named] = {}
    for plugin in plugins:
        seen.setdefault(plugin.id, plugin)
    return sorted(seen.values(), key=lambda p: (p.full, p.id))


def _listed(plugins: Sequence[Named]) -> str:
    return " and ".join(p.full for p in plugins)


def _refusal(text: str, found: Sequence[Named], command: str, *, former: bool) -> ConfigError:
    """Every plugin the name fits, each with its full id to copy; none is preferred."""
    names = [p.full for p in found]
    rows = []
    for plugin in found:
        copy = plugin.id if names.count(plugin.full) > 1 else plugin.full
        tier = "official" if plugin.official else "community"
        rows.append((copy, plugin.kind, tier, f"vth plugins {command} {copy}" if command else ""))
    wide = [max(len(row[at]) for row in rows) for at in range(3)]
    lines = [
        "  " + "  ".join([*(cell.ljust(wide[at]) for at, cell in enumerate(row[:3])), row[3]])
        for row in rows
    ]
    what = "a former name" if former else "the name"
    head = f"{text} is {what} of {len(found)} plugins. Give the full id:"
    return ConfigError("\n".join([head, *(line.rstrip() for line in lines)]))


def former_line(owner: str, name: str, lines: Sequence[Named]) -> Named | None:
    """The line of the catalog whose former id is ``<owner>/<name>``, or ``None``: also when a line
    has that id at present."""
    if not owner or any((line.owner, line.name) == (owner, name) for line in lines):
        return None
    return next((line for line in lines if line.owner == owner and name in line.former), None)


def renamed_text(installed_id: str, line: Named) -> str:
    """What ``update`` says of an installed plugin whose id is a former one of ``line``: the new id
    is another plugin, so a person removes the one and installs the other."""
    text = (
        f"{installed_id} is now {line.id}. Run: vth plugins remove {installed_id}, "
        f"then: vth plugins install {line.id}."
    )
    if line.kind != "connector":
        return text
    return (
        f"{text} Your accounts are kept. The page of {line.id} says whether you must add them "
        "again."
    )


def current_address(url: str, lines: Iterable[Named]) -> str:
    """The present ``repository`` of the line that ``url`` named before: the same host and login,
    and a former name of the line as its last part, without regard to case. Any other address, the
    present one of a line included, is given back as it is."""
    parts = _address(url)
    if parts is None:
        return url
    with_address = [(line, at) for line in lines if (at := _address(line.repository or ""))]
    if any(at == parts for _line, at in with_address):
        return url
    for line, at in with_address:
        if at[:2] == parts[:2] and parts[2] in {name.lower() for name in line.former}:
            return line.repository or url
    return url


def _address(url: str) -> tuple[str, str, str] | None:
    """``(host, login, last part)`` of an address in lower case."""
    match = _ADDRESS.fullmatch(url)
    return None if match is None else (match[1].lower(), match[2].lower(), match[3].lower())
