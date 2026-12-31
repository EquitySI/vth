"""The conformance suite of the extension kinds that are Python packages (Spec 41 section 6).

One function per kind. A package's own tests call it, and the install check child runs it. Each
runs offline: no function here opens a connection (a source gets a transport that refuses every
request unless the caller passes its own mock). A function raises ``ExtensionCheckError`` that
lists every problem it found, or returns ``None``.
"""

from __future__ import annotations

import importlib
import inspect
import itertools
import json
import math
import re
from collections.abc import Iterable, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
import polars as pl

from vector_trading.connectors import registry
from vector_trading.connectors.base import Connector, hostname
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.errors import ConfigError, DataError, VectorTradingError
from vector_trading.extensions.contracts import (
    CONNECTOR_CONTRACT_REVISION,
    CONNECTOR_MIN_CONTRACT_REVISION,
    DATASET_SCHEMA,
    SOURCE_CONTRACT_REVISION,
    SOURCE_MIN_CONTRACT_REVISION,
    Chunk,
    DownloadRequest,
    Http,
    Source,
    StreamBar,
)
from vector_trading.intervals import INTERVAL_SECONDS
from vector_trading.services.execution import plugins as execution_plugins
from vector_trading.services.execution.errors import ExecutionPluginError
from vector_trading.services.sources.base import MODES, bars_frame

__all__ = [
    "FRAME_MAX_ROWS",
    "HARNESS_ANSWERS_SCHEMA",
    "HARNESS_KEY",
    "ExtensionCheckError",
    "check_algo",
    "check_connector",
    "check_frame",
    "check_harness",
    "check_source",
    "to_frame",
]

#: The most rows a source's ``load`` may return from a fixture (Spec 41 section 2.1).
FRAME_MAX_ROWS: Final = 2_000_000

#: The saved answers of a chat harness, and the made-up key its ``{key}`` stands for.
HARNESS_ANSWERS_SCHEMA: Final = "vt.harness.answers.v1"
HARNESS_KEY: Final = "made-up-provider-key-0123456789"

_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_CLOSE = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00")
_MARKET_KINDS = frozenset({"stock", "etf", "future", "index", "crypto", "any"})
_CONNECTOR_METHODS = (
    "connect",
    "close",
    "auth",
    "instruments",
    "constraints",
    "account",
    "submit",
    "cancel",
    "open_orders",
    "fills_since",
    "quote",
    "doctor",
)


class ExtensionCheckError(ConfigError):  # type: ignore[misc]
    """An extension broke its contract; ``problems`` lists every finding, one per line."""

    def __init__(self, kind: str, subject: str, problems: list[str]) -> None:
        self.problems = problems
        lines = "\n".join(f"  - {p}" for p in problems)
        super().__init__(f"{kind} '{subject}' does not meet the extension contract:\n{lines}")


def _finish(kind: str, subject: str, problems: list[str]) -> None:
    if problems:
        raise ExtensionCheckError(kind, subject, problems)


def _name(thing: object) -> str:
    return getattr(thing, "__qualname__", None) or type(thing).__name__


def _offline() -> Http:
    """An HTTP layer whose transport refuses every request: a check never reaches a network."""

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("the extension check is offline", request=request)

    return Http(transport=httpx.MockTransport(refuse), retries=0)


# ------------------------------------------------------------------------------- source


def _check_market(cls: type[Source], market: Any, problems: list[str]) -> None:
    from vector_trading.services.sources.base import Market

    if not isinstance(market, Market):
        problems.append(f"markets holds {market!r}, which is not a Market.")
        return
    where = f"market '{market.id}'"
    if not isinstance(market.id, str) or not _ID.fullmatch(market.id):
        problems.append(f"{where}: id must be lower-case letters, digits and hyphens.")
    if not isinstance(market.name, str) or not market.name.strip():
        problems.append(f"{where}: name is empty.")
    if market.kind not in _MARKET_KINDS:
        problems.append(f"{where}: kind '{market.kind}' is not one of {sorted(_MARKET_KINDS)}.")
    if not isinstance(market.currency, str) or not market.currency.strip():
        problems.append(f"{where}: currency is empty.")
    try:
        ZoneInfo(market.timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError, OSError):
        problems.append(f"{where}: timezone '{market.timezone}' is not an IANA zone.")
    if not isinstance(market.close, str) or not _CLOSE.fullmatch(market.close):
        problems.append(f"{where}: close '{market.close}' must be HH:MM or 24:00.")
    intervals = market.intervals
    if not isinstance(intervals, tuple) or not intervals:
        problems.append(f"{where}: intervals must be a non-empty tuple.")
    else:
        unknown = [i for i in intervals if i not in INTERVAL_SECONDS]
        if unknown:
            problems.append(
                f"{where}: interval {', '.join(map(repr, unknown))} is not one of "
                f"{', '.join(INTERVAL_SECONDS)}."
            )


_NUMBERS = ("open", "high", "low", "close", "volume")


def check_frame(frame: Any, *, what: str = "load returned") -> list[str]:
    """Every way ``frame`` breaks the dataset format (Spec 41 sections 2.1 and 2.2): a polars
    ``DataFrame`` of ``DATASET_SCHEMA`` (``datetime`` the bar end in UTC), 1 to ``FRAME_MAX_ROWS``
    rows, no null, NaN or infinity, a trimmed ``symbol`` with no space, ``datetime`` strictly
    increasing per symbol, sorted by ``(symbol, datetime)`` and unique on it, positive prices,
    ``low <= open, close <= high`` and ``volume >= 0``. ``what`` starts each message."""
    if not isinstance(frame, pl.DataFrame):
        return [f"{what} {type(frame).__name__}, not a polars DataFrame."]
    if dict(frame.schema) != DATASET_SCHEMA:
        return [f"{what} the columns {dict(frame.schema)}, not {DATASET_SCHEMA}."]
    if frame.is_empty():
        return [f"{what} no rows; give the check a transport that serves one."]
    if frame.height > FRAME_MAX_ROWS:
        return [f"{what} {frame.height} rows, over the limit of {FRAME_MAX_ROWS}."]
    problems: list[str] = []
    nulls = [
        name for name, count in zip(frame.columns, frame.null_count().row(0), strict=True) if count
    ]
    if nulls:
        problems.append(f"{what} a null in {', '.join(nulls)}.")
        frame = frame.drop_nulls()
    for name in _NUMBERS:
        values = frame[name]
        if values.is_nan().any() or values.is_infinite().any():
            problems.append(f"{what} a NaN or an infinity in {name}.")
    frame = frame.filter(pl.all_horizontal(pl.col(n).is_finite() for n in _NUMBERS))
    symbol = pl.col("symbol")
    if (
        frame.select(
            (symbol.str.len_chars() == 0)
            | (symbol != symbol.str.strip_chars())
            | symbol.str.contains(r"\s")
        )
        .to_series()
        .any()
    ):
        problems.append(f"{what} a symbol that is empty, untrimmed or holds a space.")
    keys = frame.select("symbol", "datetime")
    if keys.is_duplicated().any():
        problems.append(f"{what} a repeated (symbol, datetime).")
    step = pl.col("datetime").cast(pl.Int64).diff().over("symbol")
    if frame.select(step <= 0).to_series().any():
        problems.append(f"{what} a datetime that does not increase within its symbol.")
    if not frame.equals(frame.sort("symbol", "datetime")):
        problems.append(f"{what} rows it did not sort by (symbol, datetime).")
    prices = ("open", "high", "low", "close")
    if frame.select(pl.any_horizontal(*(pl.col(p) <= 0 for p in prices))).to_series().any():
        problems.append(f"{what} a non-positive price.")
    bad = frame.filter(
        (pl.col("low") > pl.col("open"))
        | (pl.col("low") > pl.col("close"))
        | (pl.col("high") < pl.col("open"))
        | (pl.col("high") < pl.col("close"))
    )
    if bad.height:
        problems.append(f"{what} a bar whose low or high does not contain open and close.")
    if frame.select(pl.col("volume") < 0).to_series().any():
        problems.append(f"{what} a negative volume.")
    return problems


def _check_frame(frame: Any, problems: list[str]) -> None:
    problems.extend(check_frame(frame))


def to_frame(updates: Iterable[StreamBar]) -> pl.DataFrame:
    """The dataset format of realtime updates (Spec 41 section 2.2): the schema of ``load``, one
    row per ``(symbol, bar end)`` with the later update of a bar winning, sorted. A bar with a
    non-positive price, a NaN or an infinity is dropped, as ``append_bars`` drops it."""
    rows = []
    for update in updates:
        bar = update.bar
        numbers = (bar.open, bar.high, bar.low, bar.close, bar.volume)
        if all(isinstance(v, int | float) and math.isfinite(v) for v in numbers):
            rows.append((update.symbol, bar))
    return bars_frame(rows)


def check_source(
    cls: type[Source],
    *,
    http: Http | None = None,
    request: DownloadRequest | None = None,
) -> None:
    """Check a ``Source`` class against the data contract (Spec 41 sections 2.1 and 2.2).

    Without ``http`` the check is static plus a ``plan`` call over a transport that refuses every
    request (a ``DataError`` from it is accepted). With ``http`` (a mock the package's test
    builds) it also runs ``load`` for ``request`` (default: the first symbol of the first market
    over the last two days) and checks the frame it returns."""
    problems: list[str] = []
    if not (isinstance(cls, type) and issubclass(cls, Source)):
        raise ExtensionCheckError("source", _name(cls), ["it is not a subclass of Source."])
    if not isinstance(cls.id, str) or not _ID.fullmatch(cls.id):
        problems.append(f"id {cls.id!r} must be lower-case letters, digits and hyphens.")
    for field in ("name", "description"):
        if not isinstance(getattr(cls, field), str) or not getattr(cls, field).strip():
            problems.append(f"{field} is empty.")
    if not isinstance(cls.notes, tuple) or not all(isinstance(n, str) for n in cls.notes):
        problems.append("notes must be a tuple of strings.")
    revision = cls.contract_revision
    if (
        not isinstance(revision, int)
        or isinstance(revision, bool)
        or not SOURCE_MIN_CONTRACT_REVISION <= revision <= SOURCE_CONTRACT_REVISION
    ):
        problems.append(
            f"contract_revision {revision!r}: this core implements {SOURCE_CONTRACT_REVISION}."
        )
    if not isinstance(cls.markets, tuple) or not cls.markets:
        problems.append("markets must be a non-empty tuple of Market.")
    else:
        ids = [getattr(m, "id", None) for m in cls.markets]
        if len(set(ids)) != len(ids):
            problems.append("markets repeats an id.")
        for market in cls.markets:
            _check_market(cls, market, problems)
    if cls.plan is Source.plan:
        problems.append("plan is not implemented.")
    if cls.fetch is Source.fetch:
        problems.append("fetch is not implemented.")
    if not isinstance(cls.streams, bool):
        problems.append("streams must be a bool.")
    elif cls.streams and cls.stream is Source.stream:
        problems.append("streams is True but stream is not implemented.")
    modes = cls.modes
    if (
        not isinstance(modes, tuple)
        or len(set(modes)) != len(modes)
        or "offline" not in modes
        or not set(modes) <= set(MODES)
    ):
        problems.append(f"modes {modes!r} must be a tuple of offline and, optionally, realtime.")
    elif cls.streams is True and "realtime" not in modes:
        problems.append("streams is True but modes does not name realtime.")
    if cls.load is not Source.load:
        names = list(inspect.signature(cls.load).parameters)
        if names[:3] != ["self", "request", "cancel"]:
            problems.append("load must keep the signature load(self, request, cancel).")
    if problems:
        _finish("source", cls.id or _name(cls), problems)

    try:
        source = cls(http or _offline())
    except Exception as exc:
        raise ExtensionCheckError(
            "source", cls.id, [f"constructing it with an Http failed: {type(exc).__name__}: {exc}"]
        ) from exc
    try:
        reached = {str(host) for m in source.markets for host in source.download_hosts(m.id)}
    except Exception as exc:
        raise ExtensionCheckError(
            "source", cls.id, [f"download_hosts failed: {type(exc).__name__}: {exc}"]
        ) from exc
    outside = sorted(reached - set(cls.hosts or ()))
    if outside:
        problems.append(f"download_hosts names {', '.join(outside)}, which is not in hosts.")
    market = source.markets[0]
    if request is None:
        end = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        request = DownloadRequest(
            source=source.id,
            market=market.id,
            symbols=[source.normalize_symbol("test")],
            interval=market.intervals[0],
            start=end - timedelta(days=2),
            end=end,
        )
    try:
        chunks = source.plan(request)
    except (DataError, ConfigError) as exc:
        if http is not None:
            problems.append(f"plan failed: {type(exc).__name__}: {exc}")
        chunks = []
    except Exception as exc:
        problems.append(f"plan raised {type(exc).__name__}: {exc}")
        chunks = []
    if not isinstance(chunks, list) or not all(isinstance(c, Chunk) for c in chunks):
        problems.append("plan must return a list of Chunk.")
    else:
        for chunk in chunks:
            if (
                not isinstance(chunk.symbol, str)
                or chunk.start.tzinfo is None
                or chunk.end.tzinfo is None
                or chunk.start >= chunk.end
            ):
                problems.append(
                    f"plan returned a Chunk with a naive datetime or start >= end: {chunk}."
                )
                break
    if http is not None and not problems:
        try:
            _check_frame(source.load(request, None), problems)
        except VectorTradingError as exc:
            problems.append(f"load failed: {type(exc).__name__}: {exc}")
    _finish("source", source.id, problems)


# -------------------------------------------------------------------------------- algo


def _distribution(module: str) -> str:
    """The package a module belongs to, which says whose a name of ``OFFICIAL_PACKAGES`` is:
    ``<owner>.<slug>`` for ``vth.community_<owner>.<slug>``, else the top-level name."""
    parts = module.split(".")
    if len(parts) > 2 and parts[0] == "vth" and parts[1].startswith("community_"):
        return f"{parts[1].removeprefix('community_')}.{parts[2]}"
    return parts[0] or "package"


def check_algo(algo: Any, *, lint: bool = True) -> None:
    """Check an ``ExecutionAlgo`` (a class made with no arguments, or an instance) against the
    seam of Spec 35 section 12: name, version, ``contract_revision``, ``options_schema``, the
    three methods, and with ``lint`` the ``lint_algo`` review of its source files. It runs no
    ``decide``: the package's own table-driven tests do that with ``run_algo``."""
    try:
        instance = algo() if isinstance(algo, type) else algo
    except Exception as exc:
        raise ExtensionCheckError(
            "execution algorithm",
            _name(algo),
            [f"creating it with no arguments failed: {type(exc).__name__}: {exc}"],
        ) from exc
    package = _distribution(type(instance).__module__)
    problems: list[str] = []
    try:
        execution_plugins._check_algo(instance, package)
    except ExecutionPluginError as exc:
        problems.append(str(exc))
    if lint and not problems:
        files = execution_plugins._source_files(instance)
        if files is None:
            problems.append("its methods have no readable Python source, so lint_algo cannot run.")
        else:
            try:
                execution_plugins._lint_files(package, getattr(instance, "name", None), files)
            except ExecutionPluginError as exc:
                problems.append(str(exc))
    _finish("execution algorithm", str(getattr(instance, "name", _name(algo))), problems)


# ----------------------------------------------------------------------------- connector


def check_connector(cls: type[Connector]) -> None:
    """Check a ``Connector`` class without a network (Spec 41 section 2.4).

    It applies the registration rules of the registry (id, fields, auth steps, capabilities, the
    environment halves, ``contract_revision``), then requires every coroutine of the contract,
    ``hosts`` declared in lower case for every environment the class serves, and
    ``sandbox_headers`` and ``base_urls`` that stay on those hosts. The behaviours of Spec 33
    section 9 run in the package's own tests with ``ConnectorContract``."""
    if not (isinstance(cls, type) and issubclass(cls, Connector)):
        raise ExtensionCheckError("connector", _name(cls), ["it is not a subclass of Connector."])
    problems: list[str] = []
    try:
        registry._validate(cls)
    except ConnectorConfigError as exc:
        problems.append(str(exc))
    for method in _CONNECTOR_METHODS:
        if not inspect.iscoroutinefunction(getattr(cls, method, None)):
            problems.append(f"{method} must be an async function.")
    capabilities = getattr(cls, "capabilities", None)
    environments = list(getattr(capabilities, "environments", ()) or ())
    for environment in environments:
        listed = cls.hosts.get(environment, ())
        if not listed:
            problems.append(f"hosts declares no host for {environment.value}.")
        elif any(not isinstance(h, str) or h != h.lower() or "/" in h for h in listed):
            problems.append(f"hosts for {environment.value} must be lower-case host names.")
        else:
            base = cls.base_urls.get(environment)
            if base is not None and hostname(base) not in listed:
                problems.append(
                    f"base_urls for {environment.value} names {hostname(base)}, "
                    "which is not in hosts."
                )
    revision = getattr(cls, "contract_revision", 1)
    if isinstance(revision, int) and not (
        CONNECTOR_MIN_CONTRACT_REVISION <= revision <= CONNECTOR_CONTRACT_REVISION
    ):
        problems.append(
            f"contract_revision {revision} is outside {CONNECTOR_MIN_CONTRACT_REVISION} to "
            f"{CONNECTOR_CONTRACT_REVISION}."
        )
    _finish("connector", str(getattr(cls, "id", _name(cls))), problems)


# ---- a chat harness ----------------------------------------------------------------------------

_PLAYS = itertools.count(1)


def _chat(name: str) -> Any:
    """A module of the chat, loaded by its name only: the contract of a connector follows the
    imports of this file (Spec 34 behaviour 27), and no venue has a part in the chat."""
    return importlib.import_module(f"vector_trading.services.chat.{name}")


class _Played:
    """A program that is not started: it "prints" the saved output of one turn."""

    ended = None

    def __init__(self, turn: Mapping[str, Any]) -> None:
        self._turn = turn
        self.words: list[str] | None = None
        self.added: dict[str, str] = {}

    def __call__(self, words: list[str], *, environment: dict[str, str], **_: Any) -> _Played:
        import os

        self.words = words[1:]
        self.added = {k: v for k, v in environment.items() if os.environ.get(k) != v}
        return self

    def __enter__(self) -> _Played:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def text(self, name: str, end: str = "\n") -> str:
        lines = self._turn.get(name) or []
        shown = [line if isinstance(line, str) else json.dumps(line) for line in lines]
        return ("\n".join(shown) + (end if shown else "")).replace("{key}", HARNESS_KEY)

    def lines(self) -> Iterator[bytes]:
        cut_lines = _chat("harness_run").cut_lines
        output = self.text("output", self._turn.get("last_line_end", "\n"))
        yield from cut_lines(iter([output.encode("utf-8")]))

    def end(self) -> tuple[int, str]:
        return int(self._turn.get("exit_code", 0)), self.text("errors")


def _played(cls: Any, turn: Mapping[str, Any]) -> dict[str, Any]:
    """What a harness class makes of one saved turn, in the form of the saved answers."""
    from vector_trading.errors import CancelledError

    base, parse_settings = _chat("drivers.base"), _chat("harness_find").parse_settings

    program = _Played(turn)

    class Player(_chat("harness_driver").PluginDriver):  # type: ignore[misc]
        def _ask_model_ids(self, binary_path: str, stop: Any = None) -> list[str] | None:
            return [model.id for model in self._parsed(program.text("models"))] or None

        def _fields(self) -> dict[str, Any]:
            settings = cls.settings
            path = f"{settings.folder}/{settings.file}" if settings is not None else ""
            text = (turn.get("home") or {}).get(path)
            return {} if text is None else parse_settings(text.encode("utf-8"), settings)

        def _folder(self, request: Any) -> Path | None:
            return None  # a check makes no folder

    asked = turn["turn"]
    provider = asked.get("provider")
    endpoint = None
    if provider:
        key = HARNESS_KEY if provider["key"] else None
        endpoint = base.ProviderEndpoint(provider["name"], provider["base_url"], key)
    opened: list[str] = []
    request = base.SendRequest(
        prompt=asked["message"],
        session_id="s_1",
        model=asked.get("model"),
        reasoning=asked.get("effort"),
        conversation_id=asked.get("conversation_id"),
        extra_args=list(asked.get("extra_words") or ()),
        files=[Path("{files}") / name for name in asked.get("files") or ()],
        provider=endpoint,
        on_conversation=opened.append,
        thread_usage=asked.get("thread_usage"),
    )
    events: list[dict[str, Any]] = []
    failure = None
    try:
        # A path of its own for each turn: a list of models is remembered by the program's path.
        for event in Player(cls, start=program).send(f"saved-answers-{next(_PLAYS)}", request):
            events.append(event)
    except (ConfigError, CancelledError) as error:
        failure = {"error": type(error).__name__, "message": str(error)}
    started = program.words is not None
    return {
        "words": program.words,
        "environment": program.added,
        "folder": f"{{home}}/{cls.folder}" if started and cls.folder else None,
        "opened": opened,
        "events": events,
        "failure": failure,
    }


def _plain(value: Any) -> Any:
    """``value`` as the saved answers have it: the key as a name, and no field that says nothing."""
    if isinstance(value, str):
        return value.replace(HARNESS_KEY, "{key}")
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items() if item is not None}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def check_harness(cls: Any, answers: Path | Mapping[str, Any] | None = None) -> None:
    """The declarations of a chat harness, and every turn of its saved ``answers``: the words, the
    variables, the folder, the events and the one error must be the saved ones. No program is
    started and no file but ``answers`` is read (Spec 29 section 10)."""
    problems: list[str] = _chat("harness_contract").contract_problems(cls)
    if problems or answers is None:
        _finish("chat harness", _name(cls), problems)
        return
    document = json.loads(answers.read_text("utf-8")) if isinstance(answers, Path) else answers
    turns = document.get("turns") if isinstance(document, Mapping) else None
    if not turns or document.get("schema") != HARNESS_ANSWERS_SCHEMA:
        problems.append(f"the saved answers must be {HARNESS_ANSWERS_SCHEMA} with some turns")
    elif document.get("harness") != cls.name:
        problems.append(f"the saved answers are those of {document.get('harness')!r}")
    for turn in turns or () if not problems else ():
        got = _plain(_played(cls, turn))
        names = ["words", "environment", "folder", "events", "failure"]
        wanted = _plain({name: turn.get(name) for name in (*names, "opened")})
        if wanted.get("opened"):  # else it is only in the answer
            names.append("opened")
        for name in names:
            if got.get(name) != wanted.get(name):
                shown = f"{str(got.get(name))[:600]}, not the saved {str(wanted.get(name))[:600]}"
                problems.append(f"turn {turn.get('name')!r}: {name} is {shown}")
    _finish("chat harness", _name(cls), problems)
