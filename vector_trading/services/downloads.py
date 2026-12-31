"""Download jobs: plan, fetch with progress, write Parquet and a provenance sidecar (Spec 27)."""

from __future__ import annotations

import itertools
import os
import re
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from vector_trading.errors import CancelledError, ConfigError, DataError
from vector_trading.services import data as data_service
from vector_trading.services import (
    data_cache,
    data_migrate,
    dataset_meta,
    markets,
    ohlcv,
    symbol_lists,
)
from vector_trading.services.settings import Settings
from vector_trading.services.sources import SOURCES, Http, get_source
from vector_trading.services.sources.base import (
    INTERVAL_SECONDS,
    POLL_MIN_SECONDS,
    STORED,
    Bar,
    DownloadRequest,
    Quote,
    Source,
    StreamBar,
    StreamError,
    clean,
    parse_day,
    poll_wait,
)

Progress = Callable[[float, str, dict[str, Any]], None]
MAX_SYMBOLS = 500
#: ``source`` and ``market`` of a dataset that has more than one leg.
COMPOSITE, MULTI = "composite", "multi"
#: What a name given by a ``symbol_map``, a ``symbol_template`` or a merge rename may look like.
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9_.-]{0,63}$")
#: How far before the last bar a refresh reads again, to merge a late correction of a recent bar.
OVERLAP = timedelta(days=2)
_PLACEHOLDERS = ("{symbol}", "{source}", "{market}")
_LEG_KEYS = ("source", "market", "symbols", "symbol_map", "symbol_template", "scale", "start")
_ONE_SOURCE_KEYS = ("source", "market", "symbols", "symbol_map", "scale")
_SCHEMA: dict[str, Any] = {
    "datetime": pl.Datetime("ns", "UTC"),
    "symbol": pl.String,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
}


def meta_path(settings: Settings, dataset_id: str) -> Path:
    if not data_service.ID_RE.match(dataset_id):
        raise ConfigError(f"dataset id '{dataset_id}' is invalid.")
    return settings.data_dir / f"{dataset_id}.meta.json"


def read_meta(settings: Settings, dataset_id: str) -> dict[str, Any] | None:
    """The provenance of a dataset (see ``dataset_meta.recipe``), or ``None`` for an upload or
    a sample."""
    data_migrate.ensure(settings)
    return dataset_meta.recipe(meta_path(settings, dataset_id))


def _source_meta(settings: Settings, dataset_id: str, what: str) -> dict[str, Any]:
    """The sidecar of a dataset that came from a source, or an error that says what to do."""
    meta = read_meta(settings, dataset_id)
    if meta is None or "source" not in meta:
        raise ConfigError(
            f"dataset '{dataset_id}' was not downloaded from a source (it is an upload, a merge "
            f"or a saved selection of the OHLCV store), so it has no source {what}. Download it "
            "again with the Download page."
        )
    return meta


def _utc(frame: pl.DataFrame) -> pl.DataFrame:
    """The ``datetime`` column as UTC nanosecond datetimes (any stored form)."""
    column = frame["datetime"]
    if column.dtype == pl.String:
        column = column.str.to_datetime(time_zone="UTC")
    elif isinstance(column.dtype, pl.Datetime):
        column = (
            column.dt.replace_time_zone("UTC")
            if column.dtype.time_zone is None
            else column.dt.convert_time_zone("UTC")
        )
    elif column.dtype.is_integer():
        column = column.cast(pl.Datetime("ns")).dt.replace_time_zone("UTC")
    return frame.with_columns(column.cast(_SCHEMA["datetime"]).alias("datetime"))


# ---- panel names and legs ---------------------------------------------------------------------


@dataclass(frozen=True)
class _Feed:
    """One vendor symbol of one market, and the ``symbol`` it has in a dataset's panel."""

    source: str
    market: str
    symbol: str
    name: str
    scale: float | None = None

    @property
    def origin(self) -> tuple[str, str, str]:
        return self.source, self.market, self.symbol

    def __str__(self) -> str:
        return f"{self.source}/{self.market} {self.symbol}"


def assigned_name(value: Any, symbol: str) -> str:
    """The panel name ``value`` gives to ``symbol``: trimmed and upper-cased. Keeping the symbol
    as it is stays allowed whatever its characters (``^GSPC``); a new name must be safe."""
    if not isinstance(value, str):
        raise ConfigError(f"the name for symbol '{symbol}' must be text, got {value!r}.")
    name = value.strip()
    if name == symbol:
        return symbol
    name = name.upper()
    if name != symbol and not SYMBOL_RE.match(name):
        raise ConfigError(
            f"'{value}' is not a valid name for symbol '{symbol}'. Use 1 to 64 letters, digits, "
            "'_', '-' or '.', starting with a letter or digit."
        )
    return name


def _upper(symbol: str) -> str:
    return symbol.strip().upper()


def _normalizer(source: Source | None) -> Callable[[str], str]:
    """How a source spells a symbol. A source whose symbols are case-sensitive (a pool address,
    ``kPEPE``) defines ``normalize_symbol``; for the others symbols are upper-case."""
    normalize: Callable[[str], str] = getattr(source, "normalize_symbol", _upper)
    return normalize


def _symbols(values: Any, normalize: Callable[[str], str]) -> list[str]:
    values = values or []
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ConfigError(f"symbols must be a list of symbol names, got {values!r}.")
    return list(dict.fromkeys(normalize(v) for v in values if v.strip()))


def _leg_bodies(body: dict[str, Any]) -> list[dict[str, Any]]:
    """The legs a request asks for. A single-source request is one leg."""
    legs = body.get("legs")
    if legs is None:
        return [{k: body.get(k) for k in (*_ONE_SOURCE_KEYS, "symbol_template")}]
    if not isinstance(legs, list) or not legs:
        raise ConfigError("legs must be a list with at least one leg.")
    mixed = [k for k in _ONE_SOURCE_KEYS if body.get(k) not in (None, "", [], {})]
    if mixed:
        raise ConfigError(
            f"a request with legs cannot also set {', '.join(mixed)}. Set them in each leg."
        )
    out = []
    for number, leg in enumerate(legs, 1):
        if not isinstance(leg, dict):
            raise ConfigError(f"leg {number} must be an object, got {leg!r}.")
        unknown = sorted(set(leg) - set(_LEG_KEYS))
        if unknown:
            raise ConfigError(
                f"leg {number} has unknown field(s) {', '.join(unknown)}. "
                f"A leg takes {', '.join(_LEG_KEYS)}."
            )
        missing = [k for k in ("source", "market", "symbols") if not leg.get(k)]
        if missing:
            raise ConfigError(f"leg {number} needs {', '.join(missing)}.")
        template = leg.get("symbol_template")
        if template is None:
            template = body.get("symbol_template")  # the default of every leg
        out.append({**leg, "symbol_template": template})
    return out


def _names(
    leg: dict[str, Any],
    symbols: list[str],
    source: str,
    market: str,
    normalize: Callable[[str], str],
) -> dict[str, str]:
    """Vendor symbol to panel name for one leg: ``symbol_map`` first, then ``symbol_template``,
    else the vendor symbol."""
    symbol_map = leg.get("symbol_map") or {}
    if not isinstance(symbol_map, dict):
        raise ConfigError("symbol_map must be an object: vendor symbol to new name.")
    given: dict[str, Any] = {}
    for key, value in symbol_map.items():
        symbol = normalize(str(key))
        if symbol in given and given[symbol] != value:
            raise ConfigError(f"symbol_map names '{symbol}' twice with different names.")
        given[symbol] = value
    unused = sorted(set(given) - set(symbols))
    if unused:
        raise ConfigError(
            f"symbol_map names {', '.join(unused)}, which {source}/{market} does not download. "
            "Add them to symbols or remove them from the map."
        )
    template = leg.get("symbol_template")
    if template is not None:
        if not isinstance(template, str):
            raise ConfigError(f"symbol_template must be text, got {template!r}.")
        bad = sorted(set(re.findall(r"\{[^{}]*\}", template)) - set(_PLACEHOLDERS))
        if bad:
            raise ConfigError(
                f"symbol_template has unknown placeholder(s) {', '.join(bad)}. "
                f"Use {', '.join(_PLACEHOLDERS)}."
            )
    out: dict[str, str] = {}
    for symbol in symbols:
        if symbol in given:
            out[symbol] = assigned_name(given[symbol], symbol)
        elif template is not None:
            filled = template
            for token, text in zip(_PLACEHOLDERS, (symbol, source, market), strict=True):
                filled = filled.replace(token, text)
            out[symbol] = assigned_name(filled, symbol)
        else:
            out[symbol] = symbol
    return out


def _collision(first: _Feed, second: _Feed) -> ConfigError:
    return ConfigError(
        f"'{first}' and '{second}' would both be stored as symbol '{second.name}', and one would "
        "overwrite the other's bars. Give each feed a distinct name with symbol_map or "
        "symbol_template (for example {symbol}_{source})."
    )


def _claim(claimed: dict[str, _Feed], feed: _Feed) -> bool:
    """Record ``feed`` under its panel name. ``False`` when the same feed was already listed."""
    other = claimed.setdefault(feed.name, feed)
    if other is feed:
        return True
    if other.origin != feed.origin:
        raise _collision(other, feed)
    if (other.scale or 1.0) != (feed.scale or 1.0):
        raise ConfigError(f"'{feed}' is listed twice with different scales. List it once.")
    return False


def _combine(kept: Iterable[_Feed], new: Iterable[_Feed]) -> list[_Feed]:
    """The feeds of a dataset after a merge: a feed downloaded again replaces its old record; a
    different feed under a name the dataset already has is a collision."""
    out = {feed.name: feed for feed in kept}
    for feed in new:
        old = out.get(feed.name)
        if old is not None and old.origin != feed.origin:
            raise _collision(old, feed)
        out[feed.name] = feed
    return list(out.values())


def _group(feeds: list[_Feed]) -> list[list[_Feed]]:
    """Feeds as legs: one per source, market and scale (a leg lists a vendor symbol once)."""
    groups: list[list[_Feed]] = []
    for feed in feeds:
        for group in groups:
            head = group[0]
            if (head.source, head.market, head.scale or 1.0) == (
                feed.source,
                feed.market,
                feed.scale or 1.0,
            ) and all(f.symbol != feed.symbol for f in group):
                group.append(feed)
                break
        else:
            groups.append([feed])
    return groups


def _meta_legs(meta: dict[str, Any]) -> list[dict[str, Any]]:
    """The legs recorded in a sidecar; a single-source sidecar is one leg."""
    if meta.get("legs"):
        return list(meta["legs"])
    symbols = list(meta.get("symbols") or [])
    symbol_map = meta.get("symbol_map") or {}
    return [
        {
            "source": meta["source"],
            "market": meta["market"],
            "interval": meta["interval"],
            "scale": meta.get("scale"),
            "symbols": symbols,
            "symbol_map": symbol_map,
            "assigned_symbols": [symbol_map.get(s, s) for s in symbols],
        }
    ]


def _meta_feeds(meta: dict[str, Any] | None) -> list[_Feed]:
    if meta is None or "source" not in meta:
        return []
    return [
        _Feed(leg["source"], leg["market"], symbol, name, leg.get("scale"))
        for leg in _meta_legs(meta)
        for symbol, name in zip(leg["symbols"], leg["assigned_symbols"], strict=True)
    ]


def _leg_record(group: list[_Feed], interval: str, fresh: set[str]) -> dict[str, Any]:
    """A leg as the sidecar keeps it; ``fresh`` names the feeds of the download being written."""
    feeds = sorted(group, key=lambda f: f.symbol)
    return {
        "source": feeds[0].source,
        "market": feeds[0].market,
        "interval": interval,
        "scale": next((f.scale for f in feeds if f.name in fresh), group[0].scale),
        "symbols": [f.symbol for f in feeds],
        "symbol_map": {f.symbol: f.name for f in feeds},
        "assigned_symbols": [f.name for f in feeds],
    }


def _check_one_interval(
    previous: dict[str, Any] | None, feeds: list[_Feed], kept: list[_Feed], interval: str
) -> None:
    if kept and previous and previous["interval"] != interval and len(_group(feeds)) > 1:
        raise ConfigError(
            f"the dataset holds {previous['interval']} bars and this download is {interval}. "
            "A dataset with several legs has one bar size: use the same interval or another "
            "dataset id."
        )


def check_names(settings: Settings, body: dict[str, Any]) -> None:
    """Fail on a bad panel name or a name collision before a job is queued. Needs no vendor;
    ``run_download`` repeats the check and is the authority."""
    claimed: dict[str, _Feed] = {}
    for leg in _leg_bodies(body):
        source, market = str(leg.get("source") or ""), str(leg.get("market") or "")
        # an unknown source is for run_download to report
        normalize = _normalizer(get_source(source) if source in SOURCES else None)
        symbols = _symbols(leg.get("symbols"), normalize)
        for symbol, name in _names(leg, symbols, source, market, normalize).items():
            # scales are compared by run_download, which knows each market's default
            _claim(claimed, _Feed(source, market, symbol, name))
    dataset_id = body.get("dataset_id") or ""
    merging = body.get("mode") == "merge" and data_service.ID_RE.match(dataset_id)
    if merging and (settings.data_dir / f"{dataset_id}.parquet").is_file():
        _combine(_meta_feeds(read_meta(settings, dataset_id)), claimed.values())


def _held(target: Path, old: pl.DataFrame, claimed: dict[str, _Feed]) -> list[dict[str, Any]]:
    """The instruments a dataset already holds, checked against the feeds merged into it: a name
    of a known venue never takes bars of another one."""
    held = list(dataset_meta.identity(target, old)["instruments"])
    for found in held:
        feed = claimed.get(found["name"])
        if feed is None or not found.get("source"):
            continue
        if (found["source"], found["market"]) != (feed.source, feed.market):
            raise ConfigError(
                f"'{feed}' would add bars to symbol '{feed.name}', which holds "
                f"{found['source']}/{found['market']} bars. Give the feed another name with "
                "symbol_map or symbol_template, or use another dataset id."
            )
    return held


def _store(
    settings: Settings,
    frame: pl.DataFrame,
    legs: list[dict[str, Any]],
    interval: str,
    http: Http | None = None,
) -> int:
    """Put the bars of a dataset into the OHLCV store, each leg under its own source."""
    added = 0
    for leg in legs:
        part = (
            frame
            if len(legs) == 1
            else frame.filter(pl.col("symbol").is_in(leg["assigned_symbols"]))
        )
        if part.height:
            added += ohlcv.ingest(
                settings,
                part,
                source=leg["source"],
                market=leg["market"],
                interval=interval,
                suffix=get_source(leg["source"], http).market(leg["market"]).suffix,
                scale=leg.get("scale"),
            )
    return added


def _request(source: Source, body: dict[str, Any], now: datetime) -> DownloadRequest:
    symbols = _symbols(body.get("symbols"), _normalizer(source))
    market = source.market(body.get("market") or source.markets[0].id)
    scale = body.get("scale")
    if scale is not None and (not isinstance(scale, (int, float)) or scale <= 0):
        raise ConfigError(f"scale must be a positive number, got {scale!r}.")
    return DownloadRequest(
        source=source.id,
        market=market.id,
        symbols=symbols,
        interval=body.get("interval") or "1d",
        start=parse_day(body.get("start"), now - timedelta(days=365)),
        end=parse_day(body.get("end"), now),
        scale=float(scale) if scale else market.default_scale,
    )


def _present(
    settings: Settings,
    dataset_id: str,
    mode: str,
    claimed: dict[str, _Feed],
    interval: str,
) -> tuple[dict[str, Any] | None, list[_Feed], pl.DataFrame | None, list[dict[str, Any]]]:
    """What the dataset holds now, checked against the feeds a download claims: its sidecar's
    recipe, and for a merge into an existing file its feeds, rows and instruments."""
    target = settings.data_dir / f"{dataset_id}.parquet"
    previous = read_meta(settings, dataset_id)
    kept = _meta_feeds(previous) if mode == "merge" and target.is_file() else []
    _check_one_interval(previous, _combine(kept, claimed.values()), kept, interval)
    if mode != "merge" or not target.is_file():
        return previous, kept, None, []
    old = _utc(data_service._read(target))
    return previous, kept, old, _held(target, old, claimed)


# ---- what a download of an id is doing ----------------------------------------------------------

#: One file per running download and one per failed id, under the data folder.
STATE_DIR = ".downloads"
_NUMBERS = itertools.count(1)
_STOPPED = "The download stopped before it finished. Download it again."


def _running(folder: Path, dataset_id: str) -> tuple[bool, list[Path]]:
    """Whether a live process downloads the id, and the files of processes that are gone."""
    live, dead = False, []
    for path in folder.glob(f"{dataset_id}~*.running"):
        pid = path.name.split("~")[1]
        try:
            recorded = path.read_text()
        except OSError:
            continue  # it has just ended
        start = data_cache.process_start(int(pid)) if pid.isdecimal() else None
        if start is None or (recorded and start and recorded != start):
            dead.append(path)
        else:
            live = True
    return live, dead


def state_of(settings: Settings, dataset_id: str) -> tuple[str | None, str | None]:
    """``("downloading", None)`` while a download writes the id, ``("failed", message)`` when
    its last one failed or was killed, else ``(None, None)``."""
    folder = settings.data_dir / STATE_DIR
    if not data_service.ID_RE.match(dataset_id) or not folder.is_dir():
        return None, None
    live, dead = _running(folder, dataset_id)
    if live:
        return "downloading", None
    try:
        return "failed", (folder / f"{dataset_id}~.failed").read_text(errors="replace")
    except OSError:
        return ("failed", _STOPPED) if dead else (None, None)


@contextmanager
def _tracked(settings: Settings, dataset_id: str) -> Iterator[None]:
    """Record the download of ``dataset_id`` for :func:`state_of`. A cancelled one leaves no
    mark: nothing failed."""
    folder = settings.data_dir / STATE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    mark = folder / f"{dataset_id}~{os.getpid()}~{next(_NUMBERS)}.running"
    failed = folder / f"{dataset_id}~.failed"
    mark.write_text(data_cache.process_start(os.getpid()) or "")
    try:
        yield
    except CancelledError:
        raise
    except Exception as exc:
        data_service.write_text_atomic(failed, str(exc)[:2000])
        raise
    else:
        for stale in (failed, *_running(folder, dataset_id)[1]):
            stale.unlink(missing_ok=True)
    finally:
        mark.unlink(missing_ok=True)


# ---- a market's dataset, downloaded by its list ------------------------------------------------


def _market_kind(target: Path) -> str | None:
    """The market of a dataset of kind ``market``, else ``None``."""
    meta = dataset_meta.load_raw(dataset_meta.sidecar_path(target)) or {}
    return meta.get("market_id") if meta.get("kind") == "market" else None


def _refresh_legs(
    target: Path, broker: str, entries: list[dict[str, Any]], bar: str
) -> list[dict[str, Any]]:
    """Each listed symbol the dataset holds from its newest bar, and each one it does not hold
    from the dataset's first bar. Symbols that start on the same day share a leg."""
    frame = _utc(data_service._read(target))
    ends = dict(frame.group_by("symbol").agg(pl.col("datetime").max()).iter_rows())
    first = min(_first_bars(frame).values()) - timedelta(seconds=INTERVAL_SECONDS[bar])
    groups: dict[tuple[str, datetime], list[str]] = {}
    for entry in entries:
        newest = ends.get(entry["symbol"])
        start = first
        if newest is not None:
            start = (newest - OVERLAP).replace(hour=0, minute=0, second=0, microsecond=0)
            start = max(start, first)
        groups.setdefault((entry["source_market"], start), []).append(entry["symbol"])
    return [
        {"source": broker, "market": market, "symbols": symbols, "start": start.isoformat()}
        for (market, start), symbols in sorted(groups.items())
    ]


def _check_by_list(settings: Settings, body: dict[str, Any]) -> None:
    """Refuse a request by list that cannot be met, before anything is recorded or sent."""
    dataset_id = body["dataset_id"]
    market_id, bar = markets.parse_dataset_id(dataset_id)
    if body.get("interval") not in (None, bar):
        raise ConfigError(f"'{dataset_id}' holds {bar} bars. Leave the interval out or give {bar}.")
    data_migrate.ensure(settings)
    target = settings.data_dir / f"{dataset_id}.parquet"
    if target.is_file() and _market_kind(target) != market_id:
        kind = dataset_meta.identity(target)["kind"]
        raise ConfigError(
            f"'{dataset_id}' is a dataset of kind '{kind}', not the dataset of {market_id}. "
            "Delete it first, or download into another id."
        )


def _by_list(settings: Settings, body: dict[str, Any], http: Http) -> dict[str, Any]:
    """The request of a market's dataset: one leg per source market with listed symbols."""
    market_id, bar = markets.parse_dataset_id(body["dataset_id"])
    market = markets.get(market_id)
    entries = symbol_lists.entries(settings, market_id, http)
    if not entries:
        raise ConfigError(f"the symbol list of {market_id} is empty.")
    if body.get("refresh"):
        target = settings.data_dir / f"{body['dataset_id']}.parquet"
        legs = _refresh_legs(target, market.broker, entries, bar)
    else:
        legs = [
            {"source": market.broker, "market": source_market, "symbols": symbols}
            for source_market in market.source_markets
            if (symbols := [e["symbol"] for e in entries if e["source_market"] == source_market])
        ]
    rest = {k: body.get(k) for k in ("dataset_id", "start", "end", "mode", "refresh")}
    return {**rest, "interval": bar, "legs": legs, "market_id": market_id}


def run_download(
    settings: Settings,
    body: dict[str, Any],
    cancel: Any = None,
    progress: Progress | None = None,
    log: Callable[[str], None] | None = None,
    http: Http | None = None,
) -> dict[str, Any]:
    """Download ``body`` (see Spec 27 section 4) into ``{dataset_id}.parquet``. With
    ``by_list`` the id names a market's dataset and its symbol list says what to fetch (Spec 27
    section 15.4)."""
    dataset_id = body.get("dataset_id") or ""
    if not data_service.ID_RE.match(dataset_id):
        raise ConfigError(
            f"dataset id '{dataset_id}' is invalid. Use letters, digits, '_', '-' or '.', "
            "starting with a letter or digit."
        )
    if body.get("mode", "replace") not in ("replace", "merge"):
        raise ConfigError("mode must be 'replace' or 'merge'.")
    if body.get("by_list"):
        _check_by_list(settings, body)
    say = log or (lambda message: None)
    http = http or Http(cancel=cancel, log=say)
    with _tracked(settings, dataset_id):
        if body.get("by_list"):
            body = _by_list(settings, body, http)
        return _download(settings, body, cancel, progress, say, http)


def _download(
    settings: Settings,
    body: dict[str, Any],
    cancel: Any,
    progress: Progress | None,
    say: Callable[[str], None],
    http: Http,
) -> dict[str, Any]:
    report: Progress = progress or (lambda percent, label, info: None)
    dataset_id = body["dataset_id"]
    mode = body.get("mode") or "replace"
    market_id = body.get("market_id")
    interval = body.get("interval") or "1d"
    now = datetime.now(UTC)
    legs: list[tuple[Source, DownloadRequest, dict[str, str]]] = []
    claimed: dict[str, _Feed] = {}
    starts: dict[tuple[str, str], str] = {}  # the legs that name their own start
    for leg in _leg_bodies(body):
        source = get_source(leg.get("source") or "", http)
        request = _request(
            source,
            {
                "market": leg.get("market"),
                "symbols": leg.get("symbols"),
                "scale": leg.get("scale"),
                "interval": interval,
                "start": leg.get("start") or body.get("start"),
                "end": body.get("end"),
            },
            now,
        )
        if leg.get("start"):
            starts[source.id, request.market] = dataset_meta.stamp(request.start)
        names = _names(leg, request.symbols, source.id, request.market, _normalizer(source))
        fresh = [
            symbol
            for symbol in request.symbols
            if _claim(
                claimed, _Feed(source.id, request.market, symbol, names[symbol], request.scale)
            )
        ]
        if fresh or not request.symbols:  # a leg that only repeats an earlier one adds nothing
            request.symbols = fresh
            legs.append((source, request, names))
    if len(claimed) > MAX_SYMBOLS:
        raise ConfigError(f"at most {MAX_SYMBOLS} symbols per download, got {len(claimed)}.")
    target = settings.data_dir / f"{dataset_id}.parquet"
    data_migrate.ensure(settings)  # before any dataset lock: the migration takes them too
    # what the file already holds; checked before any request so a collision costs nothing
    _present(settings, dataset_id, mode, claimed, interval)
    tasks = []
    for number, (source, request, _) in enumerate(legs):
        tasks += [(number, chunk) for chunk in source.plan(request)]
        if "clamped_start" in request.extra:
            say(
                f"{source.name} keeps {request.interval} bars of these symbols back to "
                f"{request.extra['clamped_start'][:10]} only; starting there."
            )
    total = len(tasks)
    rows: dict[str, list[Any]] = {k: [] for k in _SCHEMA}
    seen: set[str] = set()
    began = time.monotonic()
    closed = datetime.now(UTC)
    for done, (number, chunk) in enumerate(tasks):
        if cancel is not None:
            cancel.check()
        source, request, names = legs[number]
        name = names[chunk.symbol]
        scale = request.scale or 1.0
        label = f"{name} {chunk.start:%Y-%m-%d}"
        report(
            100.0 * done / total * 0.95,
            label,
            {
                "chunks_done": done,
                "chunks_total": total,
                "rows": len(rows["close"]),
                "symbol": name,
            },
        )
        for bar in clean(source.fetch(chunk, request)):
            if bar.end > closed:
                continue  # a bar still forming is not data yet: its close would change (look-ahead)
            rows["datetime"].append(bar.end)
            rows["symbol"].append(name)
            rows["open"].append(bar.open * scale)
            rows["high"].append(bar.high * scale)
            rows["low"].append(bar.low * scale)
            rows["close"].append(bar.close * scale)
            rows["volume"].append(bar.volume)
            seen.add(name)
    skipped = [name for name in claimed if name not in seen]
    for name in skipped:
        feed = claimed[name]
        who = name if name == feed.symbol else f"{name} ({feed})"
        say(f"{who}: no data for this period (unknown symbol, or not traded). Skipped.")
    start = min(request.start for _, request, _ in legs)
    stop = max(request.end for _, request, _ in legs)
    if not seen:
        vendors = ", ".join(dict.fromkeys(source.name for source, _, _ in legs))
        raise DataError(
            f"{vendors} returned no bars for {', '.join(list(claimed)[:5])} between "
            f"{start:%Y-%m-%d} and {stop:%Y-%m-%d}. Check the symbols, the market "
            "and the period."
        )
    report(
        96.0, "writing", {"chunks_done": total, "chunks_total": total, "rows": len(rows["close"])}
    )
    # Adjacent request windows can both return the boundary bar; keep one per (symbol, bar end).
    frame = pl.DataFrame(rows, schema=_SCHEMA).unique(
        subset=["symbol", "datetime"], keep="last", maintain_order=True
    )
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    # read again, merge and write while no other process writes this dataset
    with data_service.locked(target):
        previous, kept, old, held = _present(settings, dataset_id, mode, claimed, interval)
        if old is not None:
            if body.get("refresh"):
                frame = _from_first_bar(frame, old)
            old = old.select(frame.columns).cast(frame.schema).sort(["symbol", "datetime"])
            frame = pl.concat([old, frame]).unique(
                subset=["symbol", "datetime"], keep="last", maintain_order=True
            )
        frame = frame.sort(["symbol", "datetime"])
        changed = old is None or not frame.equals(old)
        feeds = _combine(kept, [feed for name, feed in claimed.items() if name in seen])
        if market_id:  # a symbol the list no longer has keeps its bars, not its leg
            feeds = [feed for feed in feeds if feed.name in claimed]
        records = [_leg_record(group, interval, seen) for group in _group(feeds)]
        written = dataset_meta.stamp(datetime.now(UTC))
        live = bool(body.get("live", (previous or {}).get("live", False)))
        # one leg: ``symbols`` of the request are the vendor's; several: the names in the file
        requested = [f.symbol for f in claimed.values()] if len(records) == 1 else list(claimed)
        described = dataset_meta.download(
            records,
            interval=interval,
            request={
                "start": dataset_meta.stamp(start),
                "end": dataset_meta.stamp(stop) if body.get("end") else None,
                "symbols": requested,
            },
            skipped=skipped,
            live=live,
            starts=None if market_id else starts,
        )
        present = set(frame["symbol"].to_list())
        others = [
            i for i in held if i["name"] in present and i["name"] not in {f.name for f in feeds}
        ]
        if others:  # bars the file held before that no leg of this download covers
            described["instruments"] += others
            described.update(kind="panel", source=None, market=None)
        if market_id:
            market = markets.get(market_id)
            described.update(
                kind="market",
                market_id=market_id,
                source=market.broker,
                market=market.source_market,
            )
        created = (previous or {}).get("created") if mode == "merge" else None
        if changed:
            # the Rust panel validator is the authority: refuse to store a file it would reject
            data_service.to_panel(frame)
            dataset_meta.save(target, frame, described, created=created or written)
        elif previous is None:
            dataset_meta.write(target, frame, described, created=created or written)
    if changed:
        listed = [name for record in records for name in record["assigned_symbols"]]
        stored = frame.filter(pl.col("symbol").is_in(listed)) if market_id else frame
        _store(settings, stored, records, interval, http)
    info = data_service.dataset_info(settings, dataset_id)
    report(100.0, "done", {"chunks_done": total, "chunks_total": total, "rows": frame.height})
    return {
        "dataset_id": dataset_id,
        "rows": info["rows"],
        "downloaded_rows": len(rows["close"]),
        "symbols": info["symbols"],
        "start": info["start"],
        "end": info["end"],
        "skipped": skipped,
        "size_bytes": info["size_bytes"],
        "live": live,
        "duration_ms": int((time.monotonic() - began) * 1000),
    }


def _first_bars(frame: pl.DataFrame) -> dict[str, datetime]:
    """The end of each symbol's first bar."""
    return dict(frame.group_by("symbol").agg(pl.col("datetime").min()).iter_rows())


def _from_first_bar(frame: pl.DataFrame, old: pl.DataFrame) -> pl.DataFrame:
    """The refreshed bars ``frame`` without those that end before the symbol's first bar in
    ``old``, or before the first bar of all for a symbol that ``old`` does not hold."""
    firsts = _first_bars(old)
    floor = pl.col("symbol").replace_strict(
        firsts, default=min(firsts.values()), return_dtype=_SCHEMA["datetime"]
    )
    return frame.filter(pl.col("datetime") >= floor)


def refresh_body(settings: Settings, dataset_id: str) -> dict[str, Any]:
    """The request that brings a downloaded dataset up to date: merge mode, from ``OVERLAP``
    before the last bar and never from before the first one. ``refresh`` makes the merge hold
    each symbol to its own first bar. A market's dataset follows its symbol list, never the
    stored request."""
    data_migrate.ensure(settings)
    target = meta_path(settings, dataset_id).with_name(f"{dataset_id}.parquet")
    if target.is_file() and _market_kind(target):
        return {"dataset_id": dataset_id, "by_list": True, "refresh": True, "mode": "merge"}
    meta = _source_meta(settings, dataset_id, "to refresh from")
    keys = _utc(data_service._read(data_service._path(settings, dataset_id)))
    firsts = _first_bars(keys)
    ends = dict(keys.group_by("symbol").agg(pl.col("datetime").max()).iter_rows())
    size = timedelta(seconds=INTERVAL_SECONDS[meta["interval"]])

    def resume(names: Iterable[str]) -> str:
        held = [name for name in names if name in ends] or list(ends)
        newest = max(ends[name] for name in held)
        return max(newest - OVERLAP, min(firsts[name] for name in held) - size).isoformat()

    common = {
        "interval": meta["interval"],
        "end": None,
        "dataset_id": dataset_id,
        "mode": "merge",
        "refresh": True,
        "live": meta.get("live", False),
    }
    if meta.get("legs"):
        # each leg continues from its own last bar: a venue that lags the others gets no gap
        legs = [
            {**{k: leg.get(k) for k in _ONE_SOURCE_KEYS}, "start": resume(leg["assigned_symbols"])}
            for leg in meta["legs"]
        ]
        first = min((leg["start"] for leg in legs), key=datetime.fromisoformat)
        return {**common, "legs": legs, "start": first}
    return {
        **common,
        "source": meta["source"],
        "market": meta["market"],
        "symbols": meta["symbols"],
        **({"symbol_map": meta["symbol_map"]} if meta.get("symbol_map") else {}),
        "start": resume(ends),
        "scale": meta.get("scale"),
    }


def _keys(settings: Settings, dataset_id: str) -> pl.DataFrame:
    return _utc(data_service._read(settings.data_dir / f"{dataset_id}.parquet"))


def _poll_seconds(meta: dict[str, Any], http: Http | None) -> float:
    """How often a live dataset is checked: at the pace of its slowest source (``poll_wait``)."""
    sources = {leg["source"] for leg in _meta_legs(meta)}
    return max(poll_wait(get_source(source, http), meta["interval"]) for source in sources)


def quotes(settings: Settings, dataset_id: str, http: Http | None = None) -> list[dict[str, Any]]:
    """The latest prices of the symbols of a downloaded dataset (the vendor's realtime snapshot),
    under the dataset's panel names. Each leg asks its vendor for at most 100 symbols."""
    meta = _source_meta(settings, dataset_id, "for realtime prices")
    as_vendor = not meta.get("legs") and not meta.get("symbol_map")
    out: list[dict[str, Any]] = []
    for leg in _meta_legs(meta):
        source = get_source(leg["source"], http)
        market = source.market(leg["market"])
        normalize = _normalizer(source)
        symbols = [normalize(s) for s in list(leg["symbols"])[:100]]
        found = source.quotes(market, symbols)
        if not as_vendor:
            # a vendor quotes at the market's default scale; show the panel's units
            default = market.default_scale or 1.0
            factor = leg["scale"] / default if leg.get("scale") else 1.0
            found = [
                replace(q, symbol=_panel_name(leg["symbol_map"], q.symbol), price=q.price * factor)
                for q in found
            ]
        out += [q.to_dict() for q in found]
    return out


def _panel_name(symbol_map: dict[str, str], symbol: str) -> str:
    """The panel name of a symbol as a vendor spells it: the exact symbol, else the only one
    that differs from it in case."""
    if symbol in symbol_map:
        return symbol_map[symbol]
    close = [name for key, name in symbol_map.items() if key.casefold() == symbol.casefold()]
    return close[0] if len(close) == 1 else symbol


def _append_to_dataset(settings: Settings, dataset_id: str, frame: pl.DataFrame) -> int:
    """Merge bars (``datetime, symbol, open..volume``, one row per bar) into the file of a
    downloaded dataset (last write wins) and return the number of rows that were new or changed."""
    target = settings.data_dir / f"{dataset_id}.parquet"
    data_migrate.ensure(settings)  # before the lock: the migration takes dataset locks too
    with data_service.locked(target):
        old = _utc(data_service._read(target)).select(frame.columns).cast(frame.schema)
        old = old.sort(["symbol", "datetime"])
        merged = (
            pl.concat([old, frame])
            .unique(subset=["symbol", "datetime"], keep="last", maintain_order=True)
            .sort(["symbol", "datetime"])
        )
        if merged.equals(old):
            return 0
        data_service.to_panel(merged)  # the Rust panel validator is the authority
        meta = dataset_meta.identity(target)
        dataset_meta.save(target, merged, meta, created=meta.get("created"))
    return frame.join(old, on=frame.columns, how="anti").height


def run_stream(
    settings: Settings,
    dataset_id: str,
    meta: dict[str, Any],
    source: Source,
    cancel: Any,
    emit: Callable[[str, dict[str, Any]], None],
    log: Callable[[str], None] | None = None,
    flush_every: float = 1.0,
    quote_every: float = 5.0,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
    max_batches: int | None = None,
    catch_up: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """Keep a downloaded dataset current from the vendor's realtime stream (Spec 27 section 5.2).

    Updates arrive as a list (the buffer): a bar is re-sent on every trade of its period, so the
    buffer keeps the latest update per bar. Once a bar's period is over it is **closed**: closed
    bars go to the Rust store in one call (a late correction of an older bar replaces it there)
    and into the dataset file through ``append_bars`` (Spec 41 section 2.2: a bar that ends
    before the dataset's first bar is not written there), and a ``bar`` event reports them; a
    bar still forming is never stored. ``quote`` events carry the latest prices. A broken link
    is retried; five failures in a row end the feed. ``catch_up`` runs before every connection:
    a push carries only what happens from now on, so it loads the bars that closed meanwhile."""
    from vector_trading.extensions.contracts import append_bars

    say = log or (lambda message: None)
    market = source.market(meta["market"])
    interval = meta["interval"]
    symbols = list(meta["symbols"])
    symbol_map = meta.get("symbol_map") or {}
    scale = meta.get("scale") or 1.0
    buffer: dict[tuple[str, datetime], StreamBar] = {}
    latest: dict[str, StreamBar] = {}
    first_prices: dict[str, float] = {}
    total_new = 0
    failures = 0
    batches = 0
    last_flush = last_quote = time.monotonic()

    def flush() -> None:
        nonlocal total_new
        now = clock()
        done = [k for k, u in buffer.items() if u.bar.end <= now]
        if not done:
            return
        rows: dict[str, list[Any]] = {k: [] for k in _SCHEMA}
        closed: list[StreamBar] = []  # in the units and names of the dataset
        for key in sorted(done, key=lambda k: (k[1], k[0])):
            update = buffer.pop(key)
            for bar in clean([update.bar]):
                name = _panel_name(symbol_map, update.symbol)
                o, h, lo, c = (
                    bar.open * scale,
                    bar.high * scale,
                    bar.low * scale,
                    bar.close * scale,
                )
                closed.append(StreamBar(name, interval, Bar(bar.end, o, h, lo, c, bar.volume)))
                rows["datetime"].append(bar.end)
                rows["symbol"].append(name)
                rows["open"].append(o)
                rows["high"].append(h)
                rows["low"].append(lo)
                rows["close"].append(c)
                rows["volume"].append(bar.volume)
        if not rows["close"]:
            return
        frame = pl.DataFrame(rows, schema=_SCHEMA)
        stored = ohlcv.ingest_columns(
            settings,
            {"datetime": rows["datetime"], **{k: rows[k] for k in _SCHEMA if k != "datetime"}},
            source=meta["source"],
            market=meta["market"],
            interval=interval,
            suffix=market.suffix,
            scale=meta.get("scale"),
        )
        # the one writer of a realtime update; it drops bars before the dataset's first bar
        added = append_bars(dataset_id, closed, settings=settings, now=now)
        if not (stored or added):
            return
        total_new += added
        newest = frame["datetime"].max()
        emit(
            "bar",
            {
                "dataset_id": dataset_id,
                "new_bars": added,
                "last": newest.strftime("%Y-%m-%dT%H:%M:%SZ"),  # type: ignore[union-attr]
                "bars": [
                    {**r, "datetime": r["datetime"].strftime("%Y-%m-%dT%H:%M:%SZ")}
                    for r in frame.tail(200).to_dicts()
                ],
            },
        )

    def quote() -> None:
        out = []
        for symbol, update in sorted(latest.items()):
            opened = first_prices.get(symbol) or update.bar.open
            change = 100.0 * (update.bar.close - opened) / opened if opened else 0.0
            out.append(
                Quote(
                    _panel_name(symbol_map, symbol),
                    update.bar.close * scale,
                    change,
                    update.bar.volume,
                    clock(),
                    "",
                ).to_dict()
            )
        if out:
            emit("quote", {"dataset_id": dataset_id, "quotes": out})

    while True:
        cancel.check()
        try:
            if catch_up is not None:
                catch_up()
            for batch in source.stream(market, symbols, interval, cancel):
                failures = 0
                batches += 1
                for update in batch:
                    buffer[(update.symbol, update.bar.end)] = update
                    if (
                        update.symbol not in latest
                        or update.bar.end >= latest[update.symbol].bar.end
                    ):
                        latest[update.symbol] = update
                    first_prices.setdefault(update.symbol, update.bar.open)
                if time.monotonic() - last_flush >= flush_every:
                    flush()
                    last_flush = time.monotonic()
                if time.monotonic() - last_quote >= quote_every:
                    quote()
                    last_quote = time.monotonic()
                if max_batches is not None and batches >= max_batches:
                    flush()
                    return {"dataset_id": dataset_id, "batches": batches, "new_bars": total_new}
            raise StreamError("the stream ended.")
        except DataError as exc:
            failures += 1
            say(f"live stream failed ({failures}/5): {exc}")
            if failures >= 5:
                raise
            for _ in range(min(30, 2**failures)):
                cancel.check()
                sleep(1.0)


def check_live(settings: Settings, dataset_id: str) -> dict[str, Any]:
    """The recipe of a dataset that a feed can keep current, or an error that says why not: it
    came from no source, or a source of it only loads history (``modes``)."""
    meta = _source_meta(settings, dataset_id, "to keep live")
    for source in dict.fromkeys(leg["source"] for leg in _meta_legs(meta)):
        if "realtime" not in get_source(source).modes:
            raise ConfigError(
                f"dataset '{dataset_id}' comes from the source '{source}', which only loads "
                f"history. Bring it up to date with `vth data refresh {dataset_id}`."
            )
    return meta


def _wait(seconds: float, cancel: Any, sleep: Callable[[float], None]) -> None:
    """Sleep ``seconds`` a second at a time, so that a cancel is seen at once."""
    while seconds > 0:
        cancel.check()
        sleep(min(1.0, seconds))
        seconds -= 1.0


def run_live(
    settings: Settings,
    dataset_id: str,
    cancel: Any,
    emit: Callable[[str, dict[str, Any]], None],
    log: Callable[[str], None] | None = None,
    http: Http | None = None,
    poll: float | None = None,
    max_polls: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
    answered: Callable[[str | None], None] = lambda trouble: None,
) -> dict[str, Any]:
    """Keep a downloaded dataset current until cancelled (Spec 27 section 5.1).

    Each poll merges the bars that closed since the last one into the Parquet file and emits a
    ``bar`` event with them, then a ``quote`` event with the latest prices. A network error is
    logged and retried at the next poll; five in a row end the feed. A dataset with several legs
    is always polled, even when a vendor of one of them can push bars. ``answered`` is told after
    each poll, and after each load before a connection: ``None``, or the words of the error."""
    say = log or (lambda message: None)
    meta = check_live(settings, dataset_id)
    if not meta.get("legs"):
        pushed = get_source(meta["source"], http)
        if pushed.streams:
            loaded = float("-inf")

            def catch_up() -> None:
                nonlocal loaded  # a link that keeps breaking asks for history no faster than a poll
                _wait(POLL_MIN_SECONDS - (time.monotonic() - loaded), cancel, sleep)
                try:
                    body = refresh_body(settings, dataset_id)
                    run_download(settings, body, cancel=cancel, log=say, http=http)
                except DataError as exc:
                    answered(str(exc))
                    raise
                answered(None)
                loaded = time.monotonic()

            return run_stream(
                settings,
                dataset_id,
                meta,
                pushed,
                cancel,
                emit,
                say,
                sleep=sleep,
                catch_up=catch_up,
            )
    wait = max(1.0, poll if poll is not None else _poll_seconds(meta, http))
    failures = 0
    polls = 0
    total_new = 0
    while True:
        cancel.check()
        try:
            before = _keys(settings, dataset_id).select("symbol", "datetime")
            body = refresh_body(settings, dataset_id)
            run_download(settings, body, cancel=cancel, log=say, http=http)
            after = _keys(settings, dataset_id)
            new = after.join(before, on=["symbol", "datetime"], how="anti").sort("datetime")
            if new.height:
                total_new += new.height
                emit(
                    "bar",
                    {
                        "dataset_id": dataset_id,
                        "new_bars": new.height,
                        "last": new["datetime"].max().strftime("%Y-%m-%dT%H:%M:%SZ"),  # type: ignore[union-attr]
                        "bars": [
                            {**r, "datetime": r["datetime"].strftime("%Y-%m-%dT%H:%M:%SZ")}
                            for r in new.tail(200).to_dicts()
                        ],
                    },
                )
            emit("quote", {"dataset_id": dataset_id, "quotes": quotes(settings, dataset_id, http)})
            failures = 0
            answered(None)
        except DataError as exc:
            failures += 1
            answered(str(exc))
            say(f"live update failed ({failures}/5): {exc}")
            if failures >= 5:
                raise
        polls += 1
        if max_polls is not None and polls >= max_polls:
            return {"dataset_id": dataset_id, "polls": polls, "new_bars": total_new}
        _wait(wait, cancel, sleep)


def sync_ohlcv(settings: Settings) -> dict[str, Any]:
    """Put every downloaded dataset into the OHLCV store (for files downloaded before the store
    existed). Safe to repeat: a bar already stored is replaced by itself."""
    added = 0
    done: list[str] = []
    skipped: list[str] = []
    data_migrate.ensure(settings)
    for sidecar in sorted(settings.data_dir.glob("*.meta.json")):
        dataset_id = sidecar.name.removesuffix(".meta.json")
        target = settings.data_dir / f"{dataset_id}.parquet"
        meta = dataset_meta.recipe(sidecar)
        if meta is None or "source" not in meta or not target.is_file():
            continue
        if meta["interval"] not in STORED:
            skipped.append(dataset_id)  # the store keeps 1m and 1d only
            continue
        added += _store(
            settings,
            _utc(data_service._read(target)).select(list(_SCHEMA)),
            _meta_legs(meta),
            meta["interval"],
        )
        done.append(dataset_id)
    return {"datasets": done, "rows_added": added, "skipped": skipped}
