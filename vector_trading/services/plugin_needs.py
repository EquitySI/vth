"""What this home names and nothing here serves (Spec 37 section 14.3).

``needs`` reads the accounts, the datasets, the follow list, the alphas, the strategies, the
person's own profiles and the schedules of one home, and gives the ids that no installed code
serves, each with the places that use it. It writes nothing and sends nothing; an account gives its
connector and its environment, never a credential.
"""

from __future__ import annotations

import ast
import functools
import json
import os
import re
import shlex
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import PurePath
from typing import Final

from vector_trading.errors import ConfigError, VectorTradingError
from vector_trading.services.plugin_starter import WORDS, Row, rows, serving
from vector_trading.services.settings import Settings

__all__ = ["Home", "Need", "needs", "summary"]


@dataclass(frozen=True)
class Need:
    """An id this home names and nothing here serves, and the places that use it."""

    kind: str
    id: str
    places: tuple[str, ...]

    @property
    def plugin(self) -> str | None:
        """The plugin that serves it, or ``None`` when no row does."""
        row = serving(self.kind, self.id)
        return None if row is None else row.plugin


@dataclass(frozen=True)
class Home:
    """What ``needs`` found, and what of the home it could not read."""

    needs: tuple[Need, ...]
    unread: tuple[str, ...]

    @property
    def rows(self) -> tuple[Row, ...]:
        """The plugins that serve the needs, in the order of the list."""
        wanted = {need.plugin for need in self.needs}
        return tuple(row for row in rows() if row.plugin in wanted)

    @property
    def unknown(self) -> tuple[Need, ...]:
        """The needs no row of the list serves."""
        return tuple(need for need in self.needs if need.plugin is None)


#: ``(kind, id, place)``: one use of an id in this home.
_Use = tuple[str, str, str]


def _accounts(settings: Settings) -> Iterator[_Use]:
    from vector_trading.connectors import registry
    from vector_trading.connectors.credentials import FileStore
    from vector_trading.connectors.errors import ConnectorError

    documents = FileStore(settings.home / "connectors", env=os.environ).list()
    available = registry.discover() if documents else {}
    for document in documents:
        connector_id, environment = document.connector, document.environment
        try:
            registry.resolve_account(connector_id, environment, available)
        except ConnectorError:
            if registry.is_legacy_account(connector_id, environment):
                connector_id = registry.LEGACY_SANDBOX[connector_id]
            yield "connector", connector_id, f"account {document.key}"


def _dataset_sources(settings: Settings, dataset_id: str) -> list[str]:
    from vector_trading.services import dataset_meta

    meta = dataset_meta.recipe(settings.data_dir / f"{dataset_id}.meta.json") or {}
    legs = meta.get("legs") or [meta]
    return [str(leg["source"]) for leg in legs if leg.get("source")]


def _datasets(settings: Settings) -> Iterator[_Use]:
    for path in sorted(settings.data_dir.glob("*.meta.json")):
        dataset_id = path.name.removesuffix(".meta.json")
        try:
            found = _dataset_sources(settings, dataset_id)
        except (VectorTradingError, KeyError, TypeError, ValueError):
            continue  # a sidecar that cannot be read names no source: ``data list`` reports it
        for source in found:
            yield "dataset", source, f"dataset {dataset_id}"


def _follows(settings: Settings) -> Iterator[_Use]:
    from vector_trading.services import follows

    for item in follows.followed(settings):
        for source in _dataset_sources(settings, item.dataset):
            yield "dataset", source, f"follow {item.dataset}"


def _profiles(settings: Settings) -> Iterator[_Use]:
    from vector_trading.services import profiles

    for path in profiles._yaml_files(settings.profiles_dir):
        try:
            parent = profiles._mapping(profiles._read(path)).get(profiles.EXTENDS)
        except ConfigError:
            continue  # ``profiles list`` reports it
        if isinstance(parent, str) and parent:
            yield "profile", parent, f"profile {path.name}"


def _alphas(settings: Settings) -> Iterator[_Use]:
    from vector_trading.host import spec

    folder = settings.alphas_dir
    for path in sorted(folder.glob("*.py")) if folder.is_dir() else []:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for call in node.decorator_list:
                name = getattr(call, "func", None)
                if getattr(name, "id", getattr(name, "attr", None)) != "register_alpha":
                    continue
                try:
                    declared = spec.declared_in(node, call)  # type: ignore[arg-type]
                except ConfigError:
                    continue  # ``alphas check`` reports it
                for part in (*declared["targets"], *declared["legs"]):
                    if part.get("profile"):
                        yield "profile", str(part["profile"]), f"alpha {declared['name']}"


def _strategies(settings: Settings) -> Iterator[_Use]:
    """The profile of the newest version of each strategy and of every version an account runs."""
    if not settings.db_path.is_file():
        return
    with closing(sqlite3.connect(f"{settings.db_path.as_uri()}?mode=ro", uri=True)) as conn:
        held = conn.execute("SELECT name FROM sqlite_master WHERE name = 'strategy_versions'")
        if held.fetchone() is None:
            return
        found = conn.execute(
            "SELECT strategy, version, pins_json FROM strategy_versions v WHERE version = "
            "(SELECT MAX(version) FROM strategy_versions WHERE strategy = v.strategy) "
            "OR EXISTS (SELECT 1 FROM account_assignments a WHERE a.strategy = v.strategy "
            "AND a.version = v.version AND a.seq = "
            "(SELECT MAX(seq) FROM account_assignments WHERE account = a.account)) "
            "ORDER BY strategy, version"
        ).fetchall()
    for name, version, pins in found:
        profile = (json.loads(pins).get("profile") or {}).get("id")
        if profile:
            yield "profile", str(profile), f"strategy {name} version {version}"


_ENDS = frozenset({"&&", "||", ";", "|", "&"})


def _commands(words: Sequence[str]) -> Iterator[list[str]]:
    """The arguments of each ``vth`` command in ``words``; a word that is itself a command line
    (``sh -c "vth ..."``) is read too."""
    for at, word in enumerate(words):
        if " " in word.strip():
            yield from _commands(_split(word))
        elif PurePath(word.strip("`'\"()")).name in ("vth", "vth.exe"):
            rest = list(words[at + 1 :])
            end = next((i for i, part in enumerate(rest) if part in _ENDS), len(rest))
            yield rest[:end]


def _split(text: str) -> list[str]:
    try:
        words = shlex.split(text)
    except ValueError:  # an apostrophe in a sentence
        words = text.split()
    return [word for word in words if word]


def _option(args: Sequence[str], *names: str) -> str | None:
    for at, word in enumerate(args):
        name, equals, value = word.partition("=")
        if name in names:
            given = value if equals else next(iter(args[at + 1 : at + 2]), "")
            return given.strip("`'\".,;:()") or None
    return None


def _command_uses(args: Sequence[str], place: str) -> Iterator[_Use]:
    from vector_trading.services import markets

    if args[:1] == ["exec"] and (algo := _option(args, "--algo")) is not None:
        yield "execution", algo, place
    if list(args[:2]) != ["data", "download"]:
        return
    if (source := _option(args, "--source", "-s")) is not None:
        yield "dataset", source, place
    elif (market := markets.of_dataset(_option(args, "--id") or "")) is not None:
        yield "dataset", markets.get(market[0]).broker, place
    legs = next((args[at + 1] for at, w in enumerate(args[:-1]) if w == "--legs"), None)
    try:
        for leg in json.loads(legs or "[]"):
            yield "dataset", str(leg["source"]), place
    except (ValueError, KeyError, TypeError):
        return  # a file or standard input: what it holds is not in the schedule


def _schedules(settings: Settings) -> Iterator[_Use]:
    from vector_trading.services.bots import paths
    from vector_trading.services.bots.commands import load_commands_file
    from vector_trading.services.bots.schedule_model import load_schedules_file

    root = paths.bots_root(settings.home)
    for bot_id in paths.list_bot_ids(root):
        file = paths.schedule_file(root, bot_id)
        if not file.is_file():
            continue
        registry = paths.commands_file(root, bot_id)
        held = (
            load_commands_file(registry.read_bytes(), bot_id=bot_id) if registry.is_file() else []
        )
        programs = {item["name"]: [item["program"], *item["args"]] for item in held}
        for schedule in load_schedules_file(file.read_bytes(), bot_id=bot_id):
            place = f"schedule {bot_id}/{schedule['id']}"
            if schedule["kind"] == "command":
                lines = [programs.get(str(schedule["command"]), [])]
            else:
                lines = [_split(line) for line in str(schedule["prompt"]).splitlines()]
            for words in lines:
                for args in _commands(words):
                    yield from _command_uses(args, place)


#: What of a home names an id, and how a person calls it.
_READERS: Final[tuple[tuple[str, Callable[[Settings], Iterator[_Use]]], ...]] = (
    ("accounts", _accounts),
    ("datasets", _datasets),
    ("follows", _follows),
    ("alphas", _alphas),
    ("strategies", _strategies),
    ("profiles", _profiles),
    ("schedules", _schedules),
)


def _here(settings: Settings) -> Callable[[str, str], bool]:
    """Whether something here serves an id. A connector is asked for with its account."""

    @functools.cache
    def held(kind: str) -> frozenset[str]:
        if kind == "dataset":
            from vector_trading.services.sources import SOURCES

            return frozenset(SOURCES)
        if kind == "profile":
            from vector_trading.services import profiles

            return frozenset(profiles.profile_files(settings))
        from vector_trading.services.execution.algos import BUILTIN_ALGOS
        from vector_trading.services.execution.plugins import discover_algos

        return frozenset({*BUILTIN_ALGOS, *discover_algos()})

    def here(kind: str, item_id: str) -> bool:
        if kind == "connector":
            return False
        return (kind == "profile" and re.search(r"[/\\.]", item_id) is not None) or (
            item_id in held(kind)
        )

    return here


def needs(settings: Settings) -> Home:
    """The ids this home names and nothing here serves: the connectors of its accounts, the data
    sources of its datasets, follows and download schedules, the market profiles of its alphas and
    strategies and of ``extends`` in a person's own profile, and the algorithms of its schedules.
    It reads this home only and changes nothing."""
    here = _here(settings)
    found: dict[tuple[str, str], list[str]] = {}
    unread = []
    for what, reader in _READERS:
        try:
            for kind, item_id, place in reader(settings):
                if not here(kind, item_id):
                    places = found.setdefault((kind, item_id), [])
                    if place not in places:
                        places.append(place)
        except (VectorTradingError, OSError, ValueError, KeyError, sqlite3.Error) as exc:
            unread.append(f"the {what} of this home cannot be read: {exc}")
    ordered = sorted(found.items(), key=lambda item: (list(WORDS).index(item[0][0]), item[0][1]))
    return Home(
        tuple(Need(kind, item_id, tuple(places)) for (kind, item_id), places in ordered),
        tuple(unread),
    )


def summary(settings: Settings) -> tuple[bool, str]:
    """Whether this home has every plugin it uses, and the line ``vth doctor`` shows: each missing
    plugin with one place that uses it, and the command that installs them."""
    from vector_trading.services.plugin_starter import _listed

    home = needs(settings)
    if not home.needs and not home.unread:
        return True, "every plugin this home uses is here"
    said: list[str] = []
    command = False
    for row in home.rows:
        places = [
            place for need in home.needs if need.plugin == row.plugin for place in need.places
        ]
        listed = _listed(row.plugin)
        command = command or listed
        more = f" and {len(places) - 1} more" if len(places) > 1 else ""
        later = "" if listed else ", not in the catalog yet"
        said.append(f"missing {row.plugin} ({places[0]}{more}{later})")
    said += [f"no plugin serves the {WORDS[n.kind]} '{n.id}' ({n.places[0]})" for n in home.unknown]
    said += home.unread
    end = ". Run: vth plugins install --missing" if command else ""
    return False, "; ".join(said) + end
