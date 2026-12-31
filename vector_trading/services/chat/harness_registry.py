"""Which package serves which harness name (Spec 29 section 10).

An installed package offers a harness with an entry point in ``vector_trading.harnesses`` whose
name is the harness name, so who offers what is known without an import, and a turn imports the
plugin of its own harness and no other.

A name in the list of the core (``plugin_starter.json``) belongs to the package of its row. While
the core still has a driver of the name, that package must also be proved to be the one it says it
is (``install_proof``); then it takes the name over. A name without a row that the core has is the
core's alone, and any other name is served by the one package that offers it: when two do, neither
serves it. A package that is refused is a ``Problem`` with its reason; it breaks nothing else.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
import threading
from collections.abc import Iterable, Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError, VectorTradingError
from vector_trading.services.chat.harness_contract import (
    ChatHarness,
    contract_problems,
    is_harness_name,
)
from vector_trading.services.chat.harness_lint import source_problem

__all__ = [
    "GROUP",
    "Offer",
    "Problem",
    "Use",
    "choosable",
    "decide",
    "entry_points",
    "forget",
    "installed_names",
    "instruction_files",
    "is_choosable",
    "missing",
    "offers",
    "plugin_of",
    "problems",
    "read_class",
    "serving",
    "uses",
]

logger = logging.getLogger(__name__)

GROUP: Final = "vector_trading.harnesses"
KIND: Final = "harness"


@dataclass(frozen=True)
class Offer:
    """An installed package that offers a harness of this name."""

    name: str
    package: str
    entry: Any


@dataclass(frozen=True)
class Problem:
    """Why ``package`` does not serve ``name``."""

    package: str
    name: str
    reason: str

    def __str__(self) -> str:
        return f"the package '{self.package}' does not serve the harness '{self.name}': " + (
            self.reason
        )


_LOCK = threading.RLock()
#: What was read of each offer: its class, or why there is none. A module is imported once.
_READ: dict[tuple[str, str, str, str], type[ChatHarness] | str] = {}
#: The classes whose install was proved. A change of the package needs a new start of vth.
_PROVED: set[type] = set()
_FOUND: tuple[object, list[Any]] | None = None
_WARNED: set[Problem] = set()


def forget() -> None:
    """Read the installed packages again: for tests, and after an install in this process."""
    global _FOUND
    with _LOCK:
        _FOUND = None
        _READ.clear()
        _PROVED.clear()
        _WARNED.clear()


def _stamp() -> object:
    """What changes when a package is installed or removed: the folders Python imports from."""
    found = []
    for folder in dict.fromkeys(sys.path):
        try:
            found.append((folder, Path(folder or ".").stat().st_mtime_ns))
        except OSError:
            continue
    return tuple(found)


def entry_points() -> list[metadata.EntryPoint]:
    """The entry points of every installed package in the group."""
    return list(metadata.entry_points(group=GROUP))


def offers() -> tuple[Offer, ...]:
    """Every harness an installed package offers, by name and package. Nothing is imported."""
    global _FOUND
    with _LOCK:
        stamp = (entry_points, _stamp())
        if _FOUND is None or _FOUND[0] != stamp:
            _FOUND = (stamp, entry_points())
        entries = _FOUND[1]
    found: dict[tuple[str, str], Offer] = {}
    for entry in entries:
        package = entry.dist.name if entry.dist else "?"
        # One folder may be on the path twice; that is still one package.
        found.setdefault((entry.name, _key(package)), Offer(entry.name, package, entry))
    return tuple(found[key] for key in sorted(found))


def _key(package: str) -> str:
    from vector_trading.connectors.install_proof import package_name

    return package_name(package)


def _row_of(name: str) -> tuple[str, str] | None:
    """``(plugin, distribution)`` of the row of the core's list that has the name."""
    from vector_trading.services import plugin_starter
    from vector_trading.services.plugin_review_facts import distribution_of

    row = plugin_starter.serving(KIND, name)
    return None if row is None else (row.plugin, distribution_of(row.plugin.replace("/", ".")))


def _core() -> Mapping[str, Any]:
    from vector_trading.services.chat import harnesses  # it imports this module

    return harnesses.KNOWN_DRIVERS


def decide(offered: Iterable[Offer]) -> tuple[dict[str, Offer], list[Problem]]:
    """``(name -> the one offer that may serve it, the refused ones)``, before any import."""
    by_name: dict[str, list[Offer]] = {}
    for offer in offered:
        by_name.setdefault(offer.name, []).append(offer)
    may: dict[str, Offer] = {}
    refused: list[Problem] = []
    for name, here in sorted(by_name.items()):
        row = _row_of(name)
        why = ""
        if not is_harness_name(name):
            why = "the name is not 1 to 64 lower-case letters, digits and '-'"
        elif row is not None:
            why = f"the name belongs to the plugin {row[0]}"
        elif name in _core():
            why = "the core itself serves this name"
        allowed = [o for o in here if row is not None and _key(o.package) == _key(row[1])]
        if not why:
            allowed = here
            if len(here) > 1:
                shown = " and ".join(sorted(offer.package for offer in here))
                allowed, why = [], f"{shown} both offer it, so neither serves it; remove one"
        refused += [Problem(o.package, name, why) for o in here if o not in allowed]
        for offer in allowed:
            may[name] = offer
    return may, refused


def _loaded(offer: Offer) -> type[ChatHarness] | str:
    """The class of an offer, checked; or why it does not run. Its source is read first."""
    from vector_trading.connectors import install_proof

    entry = offer.entry
    dist = entry.dist
    key = (offer.name, offer.package, str(entry.value), str(getattr(dist, "version", "")))
    with _LOCK:
        if key not in _READ:
            _READ[key] = read_class(offer)
            held = _READ[key]
            if isinstance(held, type):
                install_proof.record_origin(held, dist)
        return _READ[key]


def read_class(offer: Offer) -> type[ChatHarness] | str:
    """The class of an offer, or why it does not run. Its source is read before it is imported."""
    try:
        why = source_problem(offer.entry)
        if why is not None:
            return why
        cls = offer.entry.load()
        broken = contract_problems(cls)
        if not broken and cls.name != offer.name:
            broken = ["its class has another name than its entry point"]
    except KeyboardInterrupt:
        raise
    except BaseException as exc:  # whatever its code does, the others go on
        return f"it cannot be loaded ({type(exc).__name__})"
    if broken:
        return "; ".join(broken)
    return cls  # type: ignore[no-any-return]


def _served(offer: Offer) -> type[ChatHarness] | str:
    from vector_trading.connectors import install_proof

    cls = _loaded(offer)
    if isinstance(cls, str) or offer.name not in _core() or cls in _PROVED:
        return cls
    why = install_proof.problem(cls, offer.package)
    if why is not None:
        return f"{why}, so the core goes on to serve the name"
    _PROVED.add(cls)
    return cls


def _warn(problem: Problem) -> None:
    with _LOCK:
        if problem in _WARNED:
            return
        _WARNED.add(problem)
    logger.warning("%s", problem)


def serving(name: str) -> type[ChatHarness] | None:
    """The class of the plugin that serves ``name``, or ``None``: the core does, or nobody."""
    offer = decide(o for o in offers() if o.name == name)[0].get(name)
    if offer is None:
        return None
    cls = _served(offer)
    if isinstance(cls, str):
        _warn(Problem(offer.package, name, cls))
        return None
    return cls


def problems() -> tuple[Problem, ...]:
    """Every offer that serves nothing, with its reason. This imports every plugin."""
    may, refused = decide(offers())
    for name, offer in may.items():
        cls = _served(offer)
        if isinstance(cls, str):
            refused.append(Problem(offer.package, name, cls))
    return tuple(sorted(refused, key=lambda p: (p.name, p.package)))


def installed_names() -> tuple[str, ...]:
    """The names an installed package may serve. Nothing is imported."""
    return tuple(sorted(decide(offers())[0]))


def choosable() -> tuple[str, ...]:
    """The names a new bot or schedule may have: the core's, the installed ones, and those in the
    core's list of plugins, installed or not."""
    from vector_trading.services import plugin_starter

    listed = (name for row in plugin_starter.rows() if row.kind == KIND for name in row.provides)
    return tuple(sorted({*_core(), *installed_names(), *listed}))


def is_choosable(name: str) -> bool:
    """Whether ``name`` is one of ``choosable``."""
    return name in _core() or name in choosable()


def instruction_files() -> tuple[str, ...]:
    """The files a harness here reads in place of ``AGENTS.md``. Every plugin is imported, and one
    that does not run is left out: its file belongs to nobody then and is not touched."""
    found = {driver.instruction_file for driver in _core().values()}
    for name in installed_names():
        cls = serving(name)
        if cls is not None:
            found.add(cls.instruction_file)
    return tuple(sorted(found - {"AGENTS.md"}))


def plugin_of(name: str) -> str | None:
    """The plugin of a name: of its row, else of the package that offers it."""
    row = _row_of(name)
    if row is not None:
        return row[0]
    offered = [offer.package for offer in offers() if offer.name == name]
    if len(offered) != 1:
        return None
    from vector_trading.services.plugin_packages import identity

    who = identity(offered[0])
    return f"{who.owner}/{who.slug}"


def missing(name: str) -> str:
    """What a person reads when nothing here serves ``name``: which plugin has it, and what to
    run. No other harness is named as a stand-in."""
    from vector_trading.services import plugin_starter

    row = _row_of(name)
    here = [p for p in problems_of(name) if row is None or _key(p.package) == _key(row[1])]
    if here:
        reason = here[0].reason.rstrip(".")
        return f"The harness '{name}' is in the package '{here[0].package}', but {reason}."
    if row is not None:
        return str(plugin_starter.sentence(KIND, name))
    known = ", ".join(sorted({*_core(), *installed_names()}))
    return (
        f"No harness '{name}' is installed. Look for its plugin with: "
        f"vth plugins catalog --kind harness. Installed: {known}."
    )


def problems_of(name: str) -> tuple[Problem, ...]:
    """``problems`` of one name; only its own plugin is imported."""
    may, refused = decide(o for o in offers() if o.name == name)
    offer = may.get(name)
    cls = _served(offer) if offer is not None else None
    if offer is not None and isinstance(cls, str):
        refused.append(Problem(offer.package, name, cls))
    return tuple(refused)


# ---- what of a home names a harness ------------------------------------------------------------


@dataclass(frozen=True)
class Use:
    """One place of a home that names a harness. ``what``: ``default``, ``bot``, ``schedule``,
    ``chat`` or ``setting``."""

    harness: str
    what: str
    place: str


def _settings(home: Path) -> Iterator[Use]:
    from vector_trading.services.chat import harnesses

    config = harnesses.load_config(harnesses.get_config_path(home))
    if config.default_harness:
        yield Use(config.default_harness, "default", "the saved chat default")
    for name in config.harnesses:
        yield Use(name, "setting", f"the settings of {name}")


def _bots(home: Path) -> Iterator[Use]:
    from vector_trading.services.bots import paths
    from vector_trading.services.bots.model import load_bot
    from vector_trading.services.bots.schedule_model import load_schedules_file

    root = paths.bots_root(home)
    for bot_id in paths.list_bot_ids(root):
        bot = load_bot(paths.bot_dir(root, bot_id))
        if bot.harness.name:
            yield Use(bot.harness.name, "bot", bot_id)
        file = paths.schedule_file(root, bot_id)
        for item in load_schedules_file(file.read_bytes(), bot_id=bot_id) if file.is_file() else ():
            if item.get("harness"):
                yield Use(str(item["harness"]), "schedule", f"{bot_id}/{item['id']}")


def _chats(home: Path) -> Iterator[Use]:
    from vector_trading.services.chat import harnesses

    path = harnesses.get_db_path(home)
    if not path.is_file():
        return
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
        for name, title in conn.execute("SELECT harness, title FROM sessions ORDER BY id"):
            yield Use(str(name), "chat", str(title))


def uses(home: Path) -> tuple[tuple[Use, ...], tuple[str, ...]]:
    """``(what of this home names a harness, what could not be read)``. Nothing is changed."""
    found: list[Use] = []
    unread: list[str] = []
    for what, reader in (("settings", _settings), ("bots", _bots), ("chats", _chats)):
        try:
            found += reader(home)
        except (VectorTradingError, ConfigError, OSError, ValueError, sqlite3.Error):
            unread.append(what)
    return tuple(dict.fromkeys(found)), tuple(unread)
