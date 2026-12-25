"""The id rules of plugins and packages, written once (Spec 41 sections 5.3, 8 and 15).

Two families, one owner rule. A Python package is ``<owner>.<slug>`` (``kimnt93.ppo``), listed as
``kimnt93/ppo`` and imported as ``vth.community_kimnt93.ppo``. A JS plugin is ``<owner>/<name>``
(``kimnt93/yahoo``). ``owner`` is the author's GitHub login, lower-cased. The catalog parser, the
installer and the validators of both plugin repositories take their rules from this module and
re-implement none of them. The module is pure: no disk, network, clock or environment.
"""

from __future__ import annotations

import contextlib
import re
from dataclasses import dataclass
from typing import Final, Literal

from vector_trading.errors import ConfigError
from vector_trading.extensions.kinds import TIERS

__all__ = [
    "FORMER_OWNER",
    "JS_NAME_MAX",
    "LEGACY",
    "MAINTAINER_OWNER",
    "OWNER_MAX",
    "RESERVED_OWNERS",
    "SLUG_MAX",
    "Identity",
    "LegacyPackage",
    "check_former_names",
    "check_js_name",
    "check_owner",
    "check_repository",
    "check_slug",
    "display_id",
    "find_collisions",
    "identity",
    "import_path",
    "js_id",
    "js_parts",
    "legacy_package",
    "normalize_js_id",
    "parse_js_id",
    "parse_python_id",
    "pip_key",
    "python_id",
    "python_parts",
    "tier_of",
]

#: The owner of the official plugins and packages, the one source of ``tier`` (official exactly
#: when the owner is this one); only the maintainers may publish under it.
MAINTAINER_OWNER: Final = "equitysi"

#: The owner of the official JS plugins before ``equitysi``: nobody may claim it, and the id
#: ``vth/<name>`` and a store folder ``vth/<name>/`` are read as ``equitysi/<name>``.
FORMER_OWNER: Final = "vth"

#: Owners nobody may claim. ``equitysi`` (``MAINTAINER_OWNER``) is the one the maintainers may use
#: (``check_owner``); ``vth`` is the product name and nobody may claim it.
RESERVED_OWNERS: Final = (
    "equitysi",
    "vth",
    "vector-trading",
    "js",
    "py",
    "api",
    "static",
    "plugins",
    "packages",
    "catalog",
    "install",
    "admin",
    "root",
    "core",
    "official",
    "community",
    "example",
)

OWNER_MAX: Final = 39
SLUG_MAX: Final = 40
JS_NAME_MAX: Final = 48
#: The most names an entry of a version 3 catalog may have had before.
FORMER_NAMES_MAX: Final = 10

_OWNER = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_SLUG = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
_JS_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
_LEGACY_PYTHON_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_REPOSITORY = re.compile(r"https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9-]{1,48})")
_PIP_SEPARATORS = re.compile(r"[-_.]+")


@dataclass(frozen=True)
class LegacyPackage:
    """One of the seven packages that shipped before the namespace: it keeps its distribution
    name, module and version, and is owned by ``equitysi``; ``slug`` is the folder name. ``kind``
    and ``folder`` are those of a version 1 catalog line; ``plugin_kind`` is its kind and
    ``entry_folder`` its folder in a version 2 repository (``dataset/equitysi/okx``)."""

    name: str
    slug: str
    kind: Literal["source", "execution", "connector"]
    folder: str

    @property
    def owner(self) -> str:
        return MAINTAINER_OWNER

    @property
    def id(self) -> str:
        return f"{MAINTAINER_OWNER}.{self.slug}"

    @property
    def plugin_kind(self) -> str:
        return "dataset" if self.kind == "source" else self.kind

    @property
    def entry_folder(self) -> str:
        return f"{self.plugin_kind}/{MAINTAINER_OWNER}/{self.slug}"


def _legacy(
    name: str, slug: str, kind: Literal["source", "execution", "connector"], top: str
) -> LegacyPackage:
    return LegacyPackage(name, slug, kind, f"{top}/{slug}")


#: The seven packages of the community repository that predate the namespace, by distribution name.
LEGACY: Final[dict[str, LegacyPackage]] = {
    package.name: package
    for package in (
        _legacy("vector-trading-connectors", "connectors", "connector", "broker"),
        _legacy("vector-trading-exec", "exec", "execution", "execution"),
        _legacy("vth-data-bybit", "bybit", "source", "data"),
        _legacy("vth-data-dex", "dex", "source", "data"),
        _legacy("vth-data-hyperliquid", "hyperliquid", "source", "data"),
        _legacy("vth-data-okx", "okx", "source", "data"),
        _legacy("vth-data-vietnam-ssi", "vietnam-ssi", "source", "data"),
    )
}


def check_owner(owner: str, *, maintainer: bool = False) -> str:
    """``owner`` when it is a valid owner, else ``ConfigError``.

    1 to 39 characters of ``[a-z0-9-]`` with no leading, trailing or doubled hyphen. A reserved
    owner is refused; ``equitysi`` alone passes, and only when ``maintainer`` is true (the
    caller knows whether the author is a maintainer; this module cannot)."""
    if not isinstance(owner, str) or not _OWNER.fullmatch(owner) or len(owner) > OWNER_MAX:
        raise ConfigError(
            f"owner {owner!r} must be 1 to {OWNER_MAX} lower-case letters, digits and single "
            "hyphens, with no hyphen at either end."
        )
    if owner in RESERVED_OWNERS and not (owner == MAINTAINER_OWNER and maintainer):
        raise ConfigError(
            f"owner {owner!r} is reserved"
            + (" for the maintainers." if owner == MAINTAINER_OWNER else ".")
        )
    return owner


def check_slug(slug: str) -> str:
    """``slug`` when it is a valid Python package slug, else ``ConfigError``.

    It starts with a letter (it becomes a Python identifier): ``[a-z][a-z0-9]*(-[a-z0-9]+)*``,
    1 to 40 characters."""
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug) or len(slug) > SLUG_MAX:
        raise ConfigError(
            f"slug {slug!r} must be 1 to {SLUG_MAX} lower-case letters, digits and single "
            "hyphens, starting with a letter."
        )
    return slug


def check_js_name(name: str) -> str:
    """``name`` when it is a valid JS plugin name (the manifest rule), else ``ConfigError``."""
    if not isinstance(name, str) or not _JS_NAME.fullmatch(name) or len(name) > JS_NAME_MAX:
        raise ConfigError(
            "name must be lower-case letters, digits and hyphens, starting with a letter or "
            f"digit, at most {JS_NAME_MAX} characters; found {name!r}."
        )
    return name


def check_repository(url: str, owner: str, name: str) -> str:
    """``url`` when it is the repository of the plugin ``name`` of ``owner``, else ``ConfigError``:
    ``https://github.com/<login>/<name>``, where the login is ``owner`` and the last part is
    ``name``, both without regard to case (only ASCII letters, so no look-alike passes)."""
    match = _REPOSITORY.fullmatch(url) if isinstance(url, str) else None
    if match is None or (match[1].lower(), match[2].lower()) != (owner, name):
        raise ConfigError(
            f"repository must be https://github.com/{owner}/{name} (upper or lower case); "
            f"found {url!r}."
        )
    return url


def check_former_names(names: list[str], *, package: bool) -> tuple[str, ...]:
    """The former names of an entry: a list of 1 to 10 names under the name rule of its kind
    (``check_slug`` of a package, ``check_js_name`` of any other), else ``ConfigError``."""
    if not isinstance(names, list) or not 1 <= len(names) <= FORMER_NAMES_MAX:
        raise ConfigError(f"former_names must be a list of 1 to {FORMER_NAMES_MAX} names.")
    return tuple(check_slug(name) if package else check_js_name(name) for name in names)


def python_id(owner: str, slug: str, *, maintainer: bool = False) -> str:
    """The id of a Python package: ``<owner>.<slug>``."""
    return f"{check_owner(owner, maintainer=maintainer)}.{check_slug(slug)}"


def js_id(owner: str, name: str, *, maintainer: bool = False) -> str:
    """The id of a JS plugin: ``<owner>/<name>``."""
    return f"{check_owner(owner, maintainer=maintainer)}/{check_js_name(name)}"


def display_id(owner: str, slug: str) -> str:
    """How a person reads an id of either family: ``<owner>/<slug>``."""
    return f"{owner}/{slug}"


def parse_python_id(text: str, *, maintainer: bool = False) -> tuple[str, str]:
    """``(owner, slug)`` of ``kimnt93.ppo`` or ``kimnt93/ppo`` (both spellings are accepted; the
    stored form is the dot one). The owner never holds a dot, so the first separator splits."""
    if not isinstance(text, str):
        raise ConfigError(f"{text!r} is not a package id (<owner>.<slug>).")
    owner, separator, slug = text.replace("/", ".", 1).partition(".")
    if not separator:
        raise ConfigError(f"{text!r} is not a package id; it looks like <owner>.<slug>.")
    return check_owner(owner, maintainer=maintainer), check_slug(slug)


def parse_js_id(text: str, *, maintainer: bool = False) -> tuple[str, str]:
    """``(owner, name)`` of ``kimnt93/yahoo``."""
    if not isinstance(text, str):
        raise ConfigError(f"{text!r} is not a plugin id (<owner>/<name>).")
    owner, separator, name = text.partition("/")
    if not separator:
        raise ConfigError(f"{text!r} is not a plugin id; it looks like <owner>/<name>.")
    return check_owner(owner, maintainer=maintainer), check_js_name(name)


def normalize_js_id(text: str) -> str:
    """The plugin id of ``text``, an id in full: ``<owner>/<name>`` as it is and the former
    official id ``vth/<name>`` as ``equitysi/<name>``. A bare name is refused: two owners may use
    one name, and only ``names.resolve`` says which one a person means."""
    owner, slash, name = text.partition("/")
    if not slash:
        raise ConfigError(f"{text[:60]!r} is not a full id: give the full id <owner>/<name>.")
    if owner == FORMER_OWNER:
        return js_id(MAINTAINER_OWNER, name, maintainer=True)
    owner, name = parse_js_id(text, maintainer=True)
    return f"{owner}/{name}"


def import_path(owner: str, slug: str) -> str:
    """The import path of a namespaced package: ``vth.community_<owner_>.<slug_>`` with each
    ``-`` turned into ``_``. The ``community_`` prefix keeps a login that starts with a digit
    importable."""
    check_owner(owner, maintainer=True)
    check_slug(slug)
    return f"vth.community_{owner.replace('-', '_')}.{slug.replace('-', '_')}"


def pip_key(name: str) -> str:
    """The PEP 503 normalized form of a distribution name: what pip compares."""
    return _PIP_SEPARATORS.sub("-", name).lower()


def find_collisions(names: list[str] | tuple[str, ...]) -> list[tuple[str, str]]:
    """Every pair of distribution names that pip treats as one (``a-b.c`` and ``a.b-c``), in the
    order they are given. An empty list means every name is distinct to pip."""
    seen: dict[str, str] = {}
    out: list[tuple[str, str]] = []
    for name in names:
        key = pip_key(name)
        if key in seen:
            out.append((seen[key], name))
        else:
            seen[key] = name
    return out


def legacy_package(name: str) -> LegacyPackage | None:
    """The legacy package whose distribution name is ``name`` (PEP 503 compared), or ``None``."""
    key = pip_key(name)
    return next((p for p in LEGACY.values() if pip_key(p.name) == key), None)


def js_parts(name: str, owner: str | None) -> tuple[str, str, str]:
    """``(name, owner, prefix)`` of a catalog line of a JS plugin; ``prefix`` is the version
    folder without its number. No ``owner`` means ``equitysi`` and the folder ``plugins/<name>``."""
    if owner is None:
        return check_js_name(name), MAINTAINER_OWNER, f"plugins/{name}"
    check_owner(owner, maintainer=True)
    return check_js_name(name), owner, f"plugins/{owner}/{name}"


def python_parts(
    name: str, owner: str | None, slug: str | None, kind: str, folder: str, kind_folder: str
) -> tuple[str, str, str]:
    """``(owner, slug, folder)`` of a catalog line of a Python package of ``kind``, whose folder in
    its repository is ``kind_folder``. ``owner`` and ``slug`` come together or not at all.

    Without them the line is ``equitysi`` with the old name rule (``[a-z0-9]+(-[a-z0-9]+)*``,
    at most 64). With them ``name`` is the id and ``folder`` is ``<kind_folder>/<name>``; the
    legacy seven keep their name, kind and folder and give their folder name as slug."""
    legacy = legacy_package(name)
    if owner is None and slug is None:
        if not _LEGACY_PYTHON_NAME.fullmatch(name) or len(name) > 64:
            raise ConfigError(
                "name must be lower-case letters, digits and hyphens, starting with a letter or "
                "digit, at most 64 characters."
            )
        return MAINTAINER_OWNER, legacy.slug if legacy else name, folder
    if owner is None or slug is None:
        raise ConfigError("owner and slug come together; only one of them is given.")
    check_owner(owner, maintainer=True)
    check_slug(slug)
    if owner == MAINTAINER_OWNER and legacy is not None:
        if (slug, kind, folder) != (legacy.slug, legacy.kind, legacy.folder):
            raise ConfigError(
                f"{name} is a legacy package: slug {legacy.slug}, kind {legacy.kind}, "
                f"folder {legacy.folder}."
            )
        return owner, slug, folder
    if name != f"{owner}.{slug}":
        raise ConfigError(f"name must be the id {owner}.{slug}; found {name!r}.")
    if folder != f"{kind_folder}/{name}":
        raise ConfigError(f"folder must be {kind_folder}/{name}; found {folder!r}.")
    return owner, slug, folder


@dataclass(frozen=True)
class Identity:
    """How a person reads a package: ``id`` (``kimnt93.ppo``, ``equitysi.exec`` for a legacy
    package, the name for any other), ``owner``, ``slug`` and ``display`` (``kimnt93/ppo``). A
    package whose name has no owner has the owner ``""`` and its own name as ``display``."""

    id: str
    owner: str
    slug: str
    display: str


def identity(name: str) -> Identity:
    """The identity of a distribution ``name`` as its metadata spells it (CCR-37-14): a legacy
    package is owned by ``equitysi`` with its folder name as slug, ``<owner>.<slug>`` is a
    namespaced package, and any other name names no owner (CCR-37-23)."""
    legacy = legacy_package(name)
    if legacy is not None:
        return Identity(legacy.id, legacy.owner, legacy.slug, display_id(legacy.owner, legacy.slug))
    if "." in name:
        with contextlib.suppress(ConfigError):
            owner, slug = parse_python_id(name, maintainer=True)
            if f"{owner}.{slug}" == name:
                return Identity(name, owner, slug, display_id(owner, slug))
    key = pip_key(name)
    return Identity(key, "", key, name)


def tier_of(owner: str) -> str:
    """``official`` when ``owner`` is ``equitysi``, else ``community``: derived, never written by
    an author (Spec 41 section 15)."""
    return TIERS[0] if owner == MAINTAINER_OWNER else TIERS[1]
