"""Data sources (Spec 27): ``dnse``, ``binance``, ``yahoo``, ``tradingview`` and ``synthetic``,
and the sources installed packages register in the entry-point group ``vector_trading.sources`` (Spec 41 section 4).
``okx``, ``bybit``, ``hyperliquid``, ``dex`` and ``vietnam`` are installed packages (``MOVED``); the
official package of a row of ``MOVED`` also takes over the id of a source the core still has."""

from __future__ import annotations

import base64
import hashlib
import logging
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from types import MappingProxyType
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.sources.base import Http, Source
from vector_trading.services.sources.binance import BinanceSource
from vector_trading.services.sources.dnse import DnseSource
from vector_trading.services.sources.synthetic import SyntheticSource
from vector_trading.services.sources.tradingview import TradingViewSource
from vector_trading.services.sources.yahoo import YahooSource

log = logging.getLogger(__name__)

#: The entry-point group of installed sources (the same name as ``extensions.contracts.SOURCE_GROUP``,
#: which cannot be imported here: it imports this package).
ENTRY_POINT_GROUP = "vector_trading.sources"
#: What a source id served by core is reported as in a clash message.
CORE = "vector-trading (core)"

#: The source ids that have a plugin: id -> the catalog id of its package. Only that package may
#: serve the id. While the core has a class of its own for it, the package must also be proved by
#: its install (``install_proof``). ``synthetic`` has no row, so no package can take it.
MOVED: dict[str, str] = {
    "okx": "equitysi/okx",
    "bybit": "equitysi/bybit",
    "hyperliquid": "equitysi/hyperliquid",
    "dex": "equitysi/dex",
    "vietnam": "equitysi/vietnam-ssi",
    "binance": "equitysi/binance-market-data",
    "dnse": "equitysi/dnse-market-data",
    "yahoo": "equitysi/yahoo-market-data",
    "tradingview": "equitysi/tradingview-market-data",
}

#: ``(source, market)`` to ``(time zone, close)`` of every market of a source that left core. A bar
#: file or a dataset of a source that is not installed stays readable, and a daily bar made from
#: its minutes ends where the vendor's trading day ends (``Market.close``): the installed package's
#: own markets take the place of these rows when it is installed.
MOVED_CLOSES: dict[tuple[str, str], tuple[str, str]] = {
    **{
        (source, market): ("UTC", "24:00")
        for source, markets in (
            ("okx", ("spot-usdt", "perp-usdt")),
            ("bybit", ("spot-usdt", "perp-usdt")),
            ("hyperliquid", ("perp-usdc", "spot-usdc")),
            ("dex", ("pools",)),
        )
        for market in markets
    },
    **{
        ("vietnam", market): ("Asia/Ho_Chi_Minh", close)
        for market, close in (
            ("hose", "14:45"),
            ("hnx", "14:45"),
            ("upcom", "15:00"),
            ("etf", "14:45"),
            ("futures", "14:45"),
            ("index", "14:45"),
        )
    },
}

_CORE: dict[str, type[Source]] = {
    DnseSource.id: DnseSource,
    BinanceSource.id: BinanceSource,
    YahooSource.id: YahooSource,
    TradingViewSource.id: TradingViewSource,
    SyntheticSource.id: SyntheticSource,
}
#: The core's own sources, whoever serves their ids now.
CORE_SOURCES: Mapping[str, type[Source]] = MappingProxyType(_CORE)


@dataclass(frozen=True)
class SourceProblem:
    """An installed source package that was not added to ``SOURCES``, and why."""

    package: str  # the distribution name, or "?"
    entry_point: str  # the entry-point name
    error: str

    def __str__(self) -> str:
        return f"source package '{self.package}' (entry point '{self.entry_point}'): {self.error}"


@dataclass(frozen=True)
class Discovery:
    """What ``discover_sources`` found: the accepted sources and the packages it refused."""

    sources: dict[str, type[Source]]
    problems: tuple[SourceProblem, ...]


def _classes(value: Any) -> list[Any]:
    """The classes an entry-point value stands for: a class, a tuple or list of classes, or a
    zero-argument callable returning either (Spec 41 section 4)."""
    if not isinstance(value, (type, tuple, list)) and callable(value):
        value = value()
    if isinstance(value, (tuple, list)):
        return list(value)
    return [value]


def claim_problem(cls: type[Source], package: str) -> str | None:
    """Why ``package`` is not the one that may take the id of ``cls``, or ``None``: the package of
    the id's row in ``MOVED`` may, and so may any package when neither ``MOVED`` nor the core has
    the id (Spec 27 section 3.1). The loader and the check of ``vth plugins`` both ask this; only
    the loader's answer lets a package serve, because it also asks for the proof of the install."""
    from vector_trading.connectors import install_proof
    from vector_trading.services.plugin_review_facts import distribution_of

    row = MOVED.get(cls.id)
    if row is None:
        return f"the source id '{cls.id}' is already served by {CORE}." if cls.id in _CORE else None
    owner = distribution_of(row.replace("/", "."))
    if install_proof.package_name(owner) != install_proof.package_name(package):
        here = f" and is served by {CORE}" if cls.id in _CORE else ""
        return f"the source id '{cls.id}' belongs to the plugin {row}{here}."
    return None


def _claim_problem(cls: type[Source], package: str) -> str | None:
    """Why ``package`` may not serve the id of ``cls``, or ``None``: ``claim_problem``, and for an
    id the core still has the proof of the install (Spec 27 section 3.1)."""
    from vector_trading.connectors import install_proof
    from vector_trading.services.plugin_review_facts import distribution_of

    refused = claim_problem(cls, package)
    if refused is not None or cls.id not in _CORE:
        return refused
    row = MOVED[cls.id]
    owner = distribution_of(row.replace("/", "."))
    why = install_proof.problem(cls, owner)
    if why is None:
        return None
    return (
        f"the source id '{cls.id}' is served by {CORE} until the plugin {row} is installed from "
        f"the plugin catalog: {why}."
    )


def _read_group() -> Discovery:
    from vector_trading.connectors import install_proof
    from vector_trading.extensions.testing import check_source

    found: dict[str, type[Source]] = {}
    owner: dict[str, str] = {}
    problems: list[SourceProblem] = []
    entries = sorted(
        metadata.entry_points(group=ENTRY_POINT_GROUP),
        key=lambda e: (e.dist.name if e.dist else "", e.name),
    )
    for entry in entries:
        package = entry.dist.name if entry.dist else "?"
        try:
            for cls in _classes(entry.load()):
                check_source(cls)
                install_proof.record_origin(cls, entry.dist)
                if found.get(cls.id) is cls:
                    continue  # the same class named twice
                if cls.id in owner:
                    raise ConfigError(
                        f"the source id '{cls.id}' is already served by {owner[cls.id]}."
                    )
                refused = _claim_problem(cls, package)
                if refused is not None:
                    raise ConfigError(refused)
                found[cls.id] = cls
                owner[cls.id] = f"package '{package}'"
        except Exception as exc:  # a broken package must never break the list
            problems.append(SourceProblem(package, entry.name, f"{type(exc).__name__}: {exc}"))
    for problem in problems:
        log.warning("%s", problem)
    return Discovery(found, tuple(problems))


_discovery: Discovery | None = None


def discover_sources(*, refresh: bool = False) -> Discovery:
    """The sources installed packages register in ``vector_trading.sources`` (Spec 41 section 4).

    The group is read once per process (``refresh`` reads it again). A package that does not
    import, whose entry point fails or returns something else than ``Source`` subclasses, that
    breaks the contract (``check_source``), or whose source id is already served or belongs to
    another package (``MOVED``) is listed in ``problems`` by its name and logged; it never raises."""
    global _discovery
    if _discovery is None or refresh:
        _discovery = _read_group()
    return _discovery


def source_problems() -> tuple[SourceProblem, ...]:
    """The installed source packages that were refused, by name."""
    return discover_sources().problems


class _Sources(dict[str, type[Source]]):
    """``SOURCES``: the core sources, and the installed ones added on the first read, so that
    importing this package never imports a third-party package."""

    _loaded = False

    def _load(self) -> None:
        if not self._loaded:
            self._loaded = True
            for source_id, cls in discover_sources().sources.items():
                if super().get(source_id) in (None, _CORE.get(source_id)):
                    super().__setitem__(source_id, cls)

    def __getitem__(self, key: str) -> type[Source]:
        self._load()
        return super().__getitem__(key)

    def __contains__(self, key: object) -> bool:
        self._load()
        return super().__contains__(key)

    def __iter__(self) -> Iterator[str]:
        self._load()
        return super().__iter__()

    def __len__(self) -> int:
        self._load()
        return super().__len__()

    def get(self, key: str, default: Any = None) -> Any:
        self._load()
        return super().get(key, default)

    def keys(self) -> Any:
        self._load()
        return super().keys()

    def values(self) -> Any:
        self._load()
        return super().values()

    def items(self) -> Any:
        self._load()
        return super().items()


#: id -> class: the core sources (DNSE first: it is the primary market of this project), then the
#: sources of installed packages.
SOURCES: dict[str, type[Source]] = _Sources(_CORE)


def register_source(source: type[Source]) -> None:
    """Add a data source (a ``Source`` subclass with an ``id``)."""
    if not source.id:
        raise ConfigError("a source needs an 'id'.")
    len(SOURCES)  # read the installed ones first, so this one is the last word
    SOURCES[source.id] = source


def install_command(source_id: str) -> str | None:
    """The command that installs the plugin of a source, or ``None`` for an id without one."""
    plugin = MOVED.get(source_id)
    return None if plugin is None else f"vth plugins install {plugin}"


def source_class(source_id: str) -> type[Source]:
    """The class of a source. A source whose plugin is not installed is refused with the command
    that installs it (``plugin_starter.sentence``; the datasets already downloaded from it stay
    readable) and the plugin in ``details.plugin``; any other unknown id with the list of sources."""
    try:
        return SOURCES[source_id]
    except KeyError:
        from vector_trading.services import plugin_starter

        unknown = ConfigError(f"unknown data source '{source_id}'. Sources: {', '.join(SOURCES)}.")
        error = plugin_starter.refused(unknown, "dataset", source_id)
        if source_id in MOVED:
            error.args = (f"{error} (datasets already downloaded from it stay readable)",)
        raise error from None


def get_source(source_id: str, http: Http | None = None) -> Source:
    """A source instance; ``http`` lets tests inject a mock transport."""
    return source_class(source_id)(http)


def download_hosts(source_id: str, market_id: str) -> tuple[str, ...]:
    """The hosts a download of a market contacts, as the class of its source says. They are a part
    of the ``hosts`` of the class: its client reaches no other."""
    source = get_source(source_id)
    found = tuple(host.strip().lower() for host in source.download_hosts(market_id))
    outside = sorted(set(found) - (source.http.hosts or frozenset()))
    if outside:
        raise ConfigError(
            f"the source '{source_id}' downloads from {', '.join(outside)}, which its class does "
            "not name in hosts."
        )
    return found


def known_closes() -> dict[tuple[str, str], tuple[str, str]]:
    """``(source, market)`` to ``(time zone, close)`` of every market a source serves: the
    installed sources', and ``MOVED_CLOSES`` for a source that left core and is not installed."""
    closes = dict(MOVED_CLOSES)
    for cls in SOURCES.values():
        for market in cls.markets:
            closes[(cls.id, market.id)] = (market.timezone, market.close)
    return closes


def shipped_pyproject(dist: metadata.Distribution) -> str | None:
    """The ``pyproject.toml`` a package ships beside its metadata, with the SHA-256 that ``RECORD``
    states for it. ``pip`` keeps no ``[tool.vth]`` table, so a package ships the file itself (the
    setuptools line ``license-files = ["LICENSE", "pyproject.toml"]``)."""
    for file in dist.files or ():
        if file.name != "pyproject.toml" or not file.parts[0].endswith(".dist-info"):
            continue
        content = Path(str(dist.locate_file(file))).read_bytes()
        digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).rstrip(b"=").decode()
        if file.hash is not None and (file.hash.mode, file.hash.value) == ("sha256", digest):
            return content.decode("utf-8")
    return None


def package_of(source_id: str) -> str | None:
    """The installed package that serves a source; ``None`` for a source of the core."""
    from vector_trading.connectors import install_proof

    cls = SOURCES.get(source_id)
    origin = None if cls is None else install_proof.origin_of(cls)
    return None if origin is None else origin.package


def needs_login(source_id: str) -> bool:
    """Whether a download from a source may need a login. The core's own sources need none, and an
    installed one needs none when the manifest it ships says ``credentials = []``. Everything else
    does: a source that is not installed, or one whose manifest cannot be read."""
    from vector_trading.extensions.manifest import parse_package_manifest

    cls = SOURCES.get(source_id)
    if cls is not None and cls is _CORE.get(source_id):
        return False
    package = package_of(source_id)
    if package is None:
        return True
    try:
        text = shipped_pyproject(metadata.distribution(package))
        manifest = None if text is None else parse_package_manifest(text)
    except Exception as exc:  # whatever is wrong, the manifest says nothing
        log.warning("the manifest of %s cannot be read: %s", package, type(exc).__name__)
        return True
    return manifest is None or manifest.kind != "dataset" or bool(manifest.credentials)


def describe_sources() -> list[dict[str, Any]]:
    """Every source with its markets (for the download form), and whether it may need a login."""
    out = []
    for cls in SOURCES.values():
        out.append(
            {
                "id": cls.id,
                "name": cls.name,
                "description": cls.description,
                "notes": list(cls.notes),
                "needs_login": needs_login(cls.id),
                "markets": [m.to_dict() for m in cls.markets],
            }
        )
    return out


__all__ = [
    "CORE_SOURCES",
    "ENTRY_POINT_GROUP",
    "MOVED",
    "MOVED_CLOSES",
    "SOURCES",
    "Discovery",
    "Http",
    "Source",
    "SourceProblem",
    "claim_problem",
    "describe_sources",
    "discover_sources",
    "download_hosts",
    "get_source",
    "install_command",
    "known_closes",
    "needs_login",
    "package_of",
    "register_source",
    "shipped_pyproject",
    "source_class",
    "source_problems",
]
