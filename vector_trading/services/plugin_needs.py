"""What this home names and nothing here serves (Spec 37 section 16.3).

``needs`` reads the accounts, the execution profiles they follow, the datasets, the follow list, the
alphas, the strategies, the person's own profiles, the schedules, the bots and the chats of one
home, and gives the ids that nothing here serves, each with the places that use it. It writes
nothing and sends nothing; an account gives its connector and its environment, never a credential.

``uses`` reads the same places for the other question: what of this home uses the ids that one
plugin serves, before that plugin is removed. It imports no plugin, and what it cannot read is
said, never left out.
"""

from __future__ import annotations

import ast
import functools
import json
import os
import re
import shlex
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any, Final

from vector_trading.errors import ConfigError, VectorTradingError
from vector_trading.services import plugin_needs_harness
from vector_trading.services.plugin_starter import WORDS, Row, rows, serving
from vector_trading.services.settings import Settings

__all__ = ["Home", "Need", "kept_connectors", "needs", "summary", "uses"]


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
#: Told what one reader left out, in words: a name, never a path or a value.
_Skip = Callable[[str], None]


def _accounts(settings: Settings, skip: _Skip) -> Iterator[_Use]:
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


def _execution_profile(profile_id: str) -> str:
    """The name that the list of plugins has for an execution profile: its own name when a plugin
    of the list brings it, else the whole id."""
    name = profile_id.rpartition("/")[2]
    row = serving("execution-profile", name)
    return name if row is not None and row.plugin == profile_id else profile_id


def _followed_profiles(settings: Settings, skip: _Skip) -> Iterator[_Use]:
    """The execution profile that each account follows, its own choice or that of its strategy,
    and the algorithm of it."""
    from vector_trading.services.execution import profile_choice
    from vector_trading.services.execution.profiles import store
    from vector_trading.services.strategies import db as strategy_db

    chosen = [(one.account, one.id, one.version) for one in profile_choice.choices(settings)]
    for row in strategy_db.chosen_profiles(settings, strategy_db.now()):
        told = row["execution_profile"]
        if told["id"] != profile_choice.NONE:
            chosen.append((row["account"], told["id"], told["version"]))
    for account, profile_id, version in chosen:
        place = f"account {account}"
        yield "execution-profile", _execution_profile(profile_id), place
        owner, name, _ = store.split(profile_id)
        try:
            _, profile = store.load(settings, str(owner), name, version)
        except ConfigError:
            continue  # the account says what is wrong: ``exec profiles use``
        yield "execution", profile.algorithm.name, place


def _dataset_sources(settings: Settings, dataset_id: str) -> list[str]:
    from vector_trading.services import dataset_meta

    meta = dataset_meta.recipe(settings.data_dir / f"{dataset_id}.meta.json") or {}
    legs = meta.get("legs") or [meta]
    return [str(leg["source"]) for leg in legs if leg.get("source")]


def _datasets(settings: Settings, skip: _Skip) -> Iterator[_Use]:
    for path in sorted(settings.data_dir.glob("*.meta.json")):
        dataset_id = path.name.removesuffix(".meta.json")
        try:
            found = _dataset_sources(settings, dataset_id)
        except (VectorTradingError, KeyError, TypeError, ValueError):
            skip(f"the dataset {dataset_id}")  # it names no source: ``data list`` reports it
            continue
        for source in found:
            yield "dataset", source, f"dataset {dataset_id}"


def _follows(settings: Settings, skip: _Skip) -> Iterator[_Use]:
    from vector_trading.services import follows

    for item in follows.followed(settings):
        for source in _dataset_sources(settings, item.dataset):
            yield "dataset", source, f"follow {item.dataset}"


def _profiles(settings: Settings, skip: _Skip) -> Iterator[_Use]:
    from vector_trading.services import profiles

    for path in profiles._yaml_files(settings.profiles_dir):
        try:
            parent = profiles._mapping(profiles._read(path)).get(profiles.EXTENDS)
        except ConfigError:
            skip(f"the market profile {path.name}")  # ``profiles list`` reports it
            continue
        if isinstance(parent, str) and parent:
            yield "profile", parent, f"profile {path.name}"


def _alphas(settings: Settings, skip: _Skip) -> Iterator[_Use]:
    from vector_trading.host import spec

    folder = settings.alphas_dir
    for path in sorted(folder.glob("*.py")) if folder.is_dir() else []:
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError, ValueError):
            skip(f"the alpha file {path.name}")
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
                    skip(f"the alpha file {path.name}")  # ``alphas check`` reports it
                    continue
                for part in (*declared["targets"], *declared["legs"]):
                    if part.get("profile"):
                        yield "profile", str(part["profile"]), f"alpha {declared['name']}"


def _versions(settings: Settings) -> list[tuple[str, int, dict[str, Any]]]:
    """``(strategy, version, pins)`` of the newest version of each strategy and of every version an
    account runs."""
    if not settings.db_path.is_file():
        return []
    with closing(sqlite3.connect(f"{settings.db_path.as_uri()}?mode=ro", uri=True)) as conn:
        held = conn.execute("SELECT name FROM sqlite_master WHERE name = 'strategy_versions'")
        if held.fetchone() is None:
            return []
        found = conn.execute(
            "SELECT strategy, version, pins_json FROM strategy_versions v WHERE version = "
            "(SELECT MAX(version) FROM strategy_versions WHERE strategy = v.strategy) "
            "OR EXISTS (SELECT 1 FROM account_assignments a WHERE a.strategy = v.strategy "
            "AND a.version = v.version AND a.seq = "
            "(SELECT MAX(seq) FROM account_assignments WHERE account = a.account)) "
            "ORDER BY strategy, version"
        ).fetchall()
    return [(str(name), int(version), json.loads(pins)) for name, version, pins in found]


def _strategies(settings: Settings, skip: _Skip) -> Iterator[_Use]:
    """The market profile of each of ``_versions``."""
    for name, version, pins in _versions(settings):
        profile = (pins.get("profile") or {}).get("id")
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
    if args[:1] == ["exec"] and (named := _option(args, "--execution-profile")) is not None:
        profile_id = named.partition("@")[0]
        if "/" in profile_id:  # a name alone may mean any owner's: the run says what is missing
            yield "execution-profile", _execution_profile(profile_id), place
    if args[:1] == ["chat"] and (name := _option(args, "--harness", "-h")) is not None:
        yield "harness", name, place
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


def _programs(root: Path, bot_id: str) -> dict[str, list[str]]:
    """The words of each registered command of a bot, by its name."""
    from vector_trading.services.bots import paths
    from vector_trading.services.bots.commands import load_commands_file

    file = paths.commands_file(root, bot_id)
    held = load_commands_file(file.read_bytes(), bot_id=bot_id) if file.is_file() else []
    return {item["name"]: [item["program"], *item["args"]] for item in held}


def _scheduled(root: Path, bot_id: str) -> Iterator[tuple[str, list[str]]]:
    """``(schedule id, arguments)`` of each ``vth`` command that the schedules of a bot run."""
    from vector_trading.services.bots import paths
    from vector_trading.services.bots.schedule_model import load_schedules_file

    file = paths.schedule_file(root, bot_id)
    if not file.is_file():
        return
    programs = _programs(root, bot_id)
    for schedule in load_schedules_file(file.read_bytes(), bot_id=bot_id):
        if schedule["kind"] == "command":
            lines = [programs.get(str(schedule["command"]), [])]
        else:
            lines = [_split(line) for line in str(schedule["prompt"]).splitlines()]
        for words in lines:
            for args in _commands(words):
                yield str(schedule["id"]), args


def _schedules(settings: Settings, skip: _Skip) -> Iterator[_Use]:
    from vector_trading.services.bots import paths

    root = paths.bots_root(settings.home)
    for bot_id in paths.list_bot_ids(root):
        for schedule_id, args in _scheduled(root, bot_id):
            yield from _command_uses(args, f"schedule {bot_id}/{schedule_id}")


#: What of a home names an id, and how a person calls it.
_READERS: Final[tuple[tuple[str, Callable[[Settings, _Skip], Iterator[_Use]]], ...]] = (
    ("accounts", _accounts),
    ("execution profiles", _followed_profiles),
    ("datasets", _datasets),
    ("follows", _follows),
    ("alphas", _alphas),
    ("strategies", _strategies),
    ("profiles", _profiles),
    ("schedules", _schedules),
    ("harnesses", plugin_needs_harness.places),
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
        if kind == "harness":
            return plugin_needs_harness.here()
        if kind == "execution-profile":
            from vector_trading.services.execution.profiles import store

            found = (f"{owner}/{name}" for owner, name in store.names(settings))
            return frozenset(map(_execution_profile, found))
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
    strategies and of ``extends`` in a person's own profile, the execution profiles of its accounts
    and schedules, the algorithms of both, and the chat harnesses of its bots, schedules, chats and
    saved default.
    It reads this home only and changes nothing."""
    here = _here(settings)
    found: dict[tuple[str, str], list[str]] = {}
    unread = []
    for what, reader in _READERS:
        try:
            for kind, item_id, place in reader(settings, lambda _what: None):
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
    from vector_trading.services.plugin_starter import listed

    home = needs(settings)
    if not home.needs and not home.unread:
        return True, "every plugin this home uses is here"
    said: list[str] = []
    command = False
    for row in home.rows:
        places = [
            place for need in home.needs if need.plugin == row.plugin for place in need.places
        ]
        known = listed(row.plugin)
        command = command or known
        more = f" and {len(places) - 1} more" if len(places) > 1 else ""
        later = "" if known else ", not in the catalog yet"
        said.append(f"missing {row.plugin} ({places[0]}{more}{later})")
    said += [f"no plugin serves the {WORDS[n.kind]} '{n.id}' ({n.places[0]})" for n in home.unknown]
    said += home.unread
    end = ". Run: vth plugins install --missing" if command else ""
    return False, "; ".join(said) + end


# ---- what uses one plugin ---------------------------------------------------------------------

#: What a damaged or locked store raises; the answer is then that it could not be checked.
_UNREADABLE = (
    VectorTradingError,
    OSError,
    ValueError,
    LookupError,
    TypeError,
    AttributeError,
    sqlite3.Error,
)
_ACCOUNT = re.compile(r"([a-z0-9-]+):[A-Za-z0-9_.-]+")
#: ``(kind, name)`` of what uses a plugin.
_Named = tuple[str, str]


def kept_connectors(settings: Settings) -> dict[str, str]:
    """``{connector id: distribution}``, the package each connector id of an account came from, as
    vth kept it when the account was added. A damaged file is an error here, not an empty answer."""
    file = settings.home / "connectors" / "plugins.json"
    if not file.is_file():
        return {}
    kept = json.loads(file.read_bytes())
    if not isinstance(kept, dict) or not all(isinstance(name, str) for name in kept.values()):
        raise ValueError(f"{file.name} is not a map of names")
    return {str(connector_id): name for connector_id, name in kept.items()}


def _of_accounts(settings: Settings, served: frozenset[str]) -> Iterator[_Named]:
    from vector_trading.connectors import registry
    from vector_trading.connectors.credentials import FileStore

    for document in FileStore(settings.home / "connectors", env=os.environ).list():
        connector_id = document.connector
        if registry.is_legacy_account(connector_id, document.environment):
            connector_id = registry.LEGACY_SANDBOX[connector_id]
        if connector_id in served:
            yield "account", document.key


def _names_one(args: Sequence[str], served: Mapping[str, frozenset[str]]) -> bool:
    """Whether the arguments of a ``vth`` command name an id of ``served``."""
    if any(item_id in served.get(kind, ()) for kind, item_id, _place in _command_uses(args, "")):
        return True
    words = {part.strip("`'\".,;()") for word in args for part in (word, word.partition("=")[2])}
    accounts = {found[1] for word in words if (found := _ACCOUNT.fullmatch(word)) is not None}
    return bool(
        accounts & served.get("connector", frozenset())
        or words & (served.get("profile", frozenset()) | served.get("data", frozenset()))
    )


def _of_bot(root: Path, bot_id: str, served: Mapping[str, frozenset[str]]) -> Iterator[_Named]:
    for name, words in _programs(root, bot_id).items():
        if any(_names_one(args, served) for args in _commands(words)):
            yield "bot", f"{bot_id}/{name}"
    for schedule_id, args in _scheduled(root, bot_id):
        if _names_one(args, served):
            yield "schedule", f"{bot_id}/{schedule_id}"


def _listed(folder: Path) -> bool:
    """Whether ``folder`` is there. One that may not be read is an ``OSError``: a search in it
    would find nothing and say nothing."""
    if not folder.is_dir():
        return False
    with os.scandir(folder):
        return True


def uses(
    settings: Settings, served: Mapping[str, Iterable[str]]
) -> tuple[tuple[_Named, ...], tuple[str, ...]]:
    """What of this home uses the ids that one plugin serves, and what could not be checked.

    ``served`` has the ids by kind: ``connector``, ``dataset`` (a data source), ``profile``,
    ``execution``, ``harness``, and ``data`` (a dataset by its own id). A use is ``(kind, name)``:
    an ``account``, a ``download`` (a dataset that came from the source), a ``follow``, an
    ``alpha``, a ``strategy``, a ``profile`` (one that extends it), a command of a ``bot``, a
    ``schedule``, an ``agent`` (a bot that chats with the harness), a ``chat`` or the ``default`` of
    the chat. Both answers are names only: no path, no value and no text of an error. No plugin is
    imported, nothing is written and nothing is sent."""
    from vector_trading.services import follows, profiles
    from vector_trading.services.bots import paths

    ids = {kind: frozenset(given) for kind, given in served.items() if given}
    none: frozenset[str] = frozenset()
    connectors, sources = ids.get("connector", none), ids.get("dataset", none)
    markets, data = ids.get("profile", none), ids.get("data", none)
    found: set[_Named] = set()
    unread: list[str] = []

    def check(what: str, read: Callable[[], Iterable[_Named]]) -> None:
        try:
            found.update(read())
        except _UNREADABLE:
            unread.append(what)

    def placed(kind: str, reader: Callable[[Settings, _Skip], Iterator[_Use]]) -> Iterator[_Named]:
        """The places of a reader of ``needs`` that name a served id, without their first word."""
        for of, item_id, place in reader(settings, unread.append):
            if item_id in ids.get(of, none):
                yield kind, place.partition(" ")[2]

    def accounts() -> Iterator[_Named]:
        if _listed(settings.home / "connectors"):
            yield from _of_accounts(settings, connectors)

    def downloads() -> Iterator[_Named]:
        if _listed(settings.data_dir):
            yield from placed("download", _datasets)

    def followed() -> Iterator[_Named]:
        if sources:
            yield from placed("follow", _follows)
        yield from (("follow", f.dataset) for f in follows.followed(settings) if f.dataset in data)

    def alphas() -> Iterator[_Named]:
        if _listed(settings.alphas_dir):
            yield from placed("alpha", _alphas)

    def strategies() -> Iterator[_Named]:
        for name, version, pins in _versions(settings):
            market = (pins.get("profile") or {}).get("id")
            if market in markets or (pins.get("data") or {}).get("dataset") in data:
                yield "strategy", f"{name} version {version}"

    def extending() -> Iterator[_Named]:
        if _listed(settings.profiles_dir):
            for _kind, name in placed("profile", _profiles):
                yield "profile", profiles._declared_id(settings.profiles_dir / name)

    if connectors:
        check("the accounts", accounts)
    if ids.get("execution"):
        check("the execution profiles", lambda: placed("account", _followed_profiles))
    if sources:
        check("the datasets", downloads)
    if sources or data:
        check("the followed datasets", followed)
    if markets:
        check("the alphas", alphas)
        check("the market profiles", extending)
    if markets or data:
        check("the saved strategies", strategies)
    if harnesses := ids.get("harness", none):
        check(
            "what uses the chat harness",
            lambda: plugin_needs_harness.using(settings, harnesses, unread.append),
        )
    if ids:
        root = paths.bots_root(settings.home)
        bots: list[str] = []

        def listed() -> Iterable[_Named]:
            bots.extend(paths.list_bot_ids(root) if _listed(root) else ())
            return ()

        check("the bots", listed)
        for bot_id in bots:
            check(f"the bot {bot_id}", functools.partial(_of_bot, root, bot_id, ids))
    return tuple(sorted(found)), tuple(sorted(set(unread)))
