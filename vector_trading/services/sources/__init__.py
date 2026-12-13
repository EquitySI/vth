"""Data sources (Spec 27): ``dnse``, ``binance``, ``yahoo``, ``tradingview`` and ``synthetic``,
and the sources installed packages register in the entry-point group ``vector_trading.sources`` (Spec 41 section 4).
``okx``, ``bybit``, ``hyperliquid``, ``dex`` and ``vietnam`` are installed packages (``MOVED``)."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from importlib import metadata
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

#: The sources that left core: id -> (the distribution, its folder in a community repository).
#: Core names no repository, so the install command it prints has a placeholder for the URL.
MOVED: dict[str, tuple[str, str]] = {
    "okx": ("vth-data-okx", "data/okx"),
    "bybit": ("vth-data-bybit", "data/bybit"),
    "hyperliquid": ("vth-data-hyperliquid", "data/hyperliquid"),
    "dex": ("vth-data-dex", "data/dex"),
    "vietnam": ("vth-data-vietnam-ssi", "data/vietnam-ssi"),
}

#: ``(source, market)`` to ``(time zone, close)`` of every market of a source in ``MOVED``. A bar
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


def _read_group() -> Discovery:
    from vector_trading.extensions.testing import check_source

    found: dict[str, type[Source]] = {}
    owner: dict[str, str] = dict.fromkeys(_CORE, CORE)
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
                if found.get(cls.id) is cls:
                    continue  # the same class named twice
                if cls.id in owner:
                    raise ConfigError(
                        f"the source id '{cls.id}' is already served by {owner[cls.id]}."
                    )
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
    breaks the contract (``check_source``), or whose source id is already served (by core or an
    earlier package) is listed in ``problems`` by its name and logged; it never raises."""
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
                super().setdefault(source_id, cls)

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
    """The command that installs a source that left core, or ``None`` for any other id."""
    moved = MOVED.get(source_id)
    if moved is None:
        return None
    distribution, folder = moved
    return f"vth plugins install {distribution} --url <community URL> --folder {folder}"


def source_class(source_id: str) -> type[Source]:
    """The class of a source. A source that left core and is not installed is refused with the
    command that installs it (the datasets already downloaded from it stay readable); any other
    unknown id with the list of sources."""
    try:
        return SOURCES[source_id]
    except KeyError:
        command = install_command(source_id)
        if command is not None:
            raise ConfigError(
                f"the data source '{source_id}' is not installed. Install it with `{command}`. "
                "Datasets already downloaded from it stay readable."
            ) from None
        raise ConfigError(
            f"unknown data source '{source_id}'. Sources: {', '.join(SOURCES)}."
        ) from None


def get_source(source_id: str, http: Http | None = None) -> Source:
    """A source instance; ``http`` lets tests inject a mock transport."""
    return source_class(source_id)(http)


def known_closes() -> dict[tuple[str, str], tuple[str, str]]:
    """``(source, market)`` to ``(time zone, close)`` of every market a source serves: the
    installed sources', and ``MOVED_CLOSES`` for a moved source that is not installed."""
    closes = dict(MOVED_CLOSES)
    for cls in SOURCES.values():
        for market in cls.markets:
            closes[(cls.id, market.id)] = (market.timezone, market.close)
    return closes


def describe_sources() -> list[dict[str, Any]]:
    """Every source with its markets (for the download form)."""
    out = []
    for cls in SOURCES.values():
        out.append(
            {
                "id": cls.id,
                "name": cls.name,
                "description": cls.description,
                "notes": list(cls.notes),
                "markets": [m.to_dict() for m in cls.markets],
            }
        )
    return out


__all__ = [
    "ENTRY_POINT_GROUP",
    "MOVED",
    "MOVED_CLOSES",
    "SOURCES",
    "Discovery",
    "Http",
    "Source",
    "SourceProblem",
    "describe_sources",
    "discover_sources",
    "get_source",
    "install_command",
    "known_closes",
    "register_source",
    "source_class",
    "source_problems",
]
