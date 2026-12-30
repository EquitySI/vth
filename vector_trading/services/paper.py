"""Paper trading: the alpha runs bar by bar against the simulated account (Spec 15).

One loop (:func:`run_paper`) feeds closed bars to the alpha, turns its weights into target
positions with the same ``Simulator::step`` that the backtest repeats (D-42), and records
everything in one SQLite file. The file is also the control channel: ``pause``, ``resume`` and
``stop`` write a row that the loop reads (no network port, D-17).

A session of a saved strategy version (Spec 40 section 10.1) is the same loop with the members'
netted target in place of the alpha's weights; it also keeps each member's weighted target.

A bar of a symbol with a bad price (NaN, infinite, zero or negative; :func:`bad_prices`) is not
taken: it is not stored, the alpha and the simulator do not see it, and the symbol counts as
without a bar at that time (Spec 08 section 4.2, REC-R4). The other symbols trade on, and the event
``BAD_PRICE`` names the prices.

Restart works by replay: the file keeps every processed bar and every decision, so a new
process steps a fresh simulator through them (no alpha calls) and arrives at the same account,
risk state and order ids. A bar that was already processed is never decided twice.

The loop holds the write lock of the file for one bar at a time, never while the alpha runs, and
the file is in WAL mode while a session has it open, so a reader never waits for the loop. The
``STOP`` file beside it ends a session also when the control row cannot be written. While the feed
has no new bar the session looks at both several times a second (:class:`_Waiting`).

The one-shot signal path (:func:`signal_bar`) is the same alpha and ``Simulator.step`` call for a
single bar; ``vth signal`` and ``vth live run`` both use it.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import time as _time
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import closing, contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from vector_trading import _core
from vector_trading.cli import metrics_line
from vector_trading.errors import CancelledError, ConfigError, DataError, PaperError
from vector_trading.host import evaluate
from vector_trading.services import alerts as alerts_service
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import paper_gate, paper_history
from vector_trading.services import profiles as profile_service
from vector_trading.services.settings import Settings
from vector_trading.services.sqlite_wait import WAIT_SECONDS, once_free

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY, started_at TEXT, alpha TEXT, params TEXT, profile TEXT, feed TEXT,
    interval TEXT, config TEXT, risk TEXT, max_order_value REAL, max_orders_per_bar INTEGER);
CREATE TABLE IF NOT EXISTS member_targets (
    datetime TEXT, member TEXT, symbol TEXT, target REAL,
    PRIMARY KEY (datetime, member, symbol));
CREATE TABLE IF NOT EXISTS bars (
    datetime TEXT, symbol TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL,
    PRIMARY KEY (datetime, symbol));
CREATE TABLE IF NOT EXISTS decisions (
    datetime TEXT, symbol TEXT, raw_weight REAL, target_weight REAL, rule TEXT,
    PRIMARY KEY (datetime, symbol));
CREATE TABLE IF NOT EXISTS fills (
    fill_id TEXT PRIMARY KEY, client_id TEXT, datetime TEXT, symbol TEXT, side TEXT, qty REAL,
    price REAL, fee REAL, pnl REAL, reason TEXT);
CREATE TABLE IF NOT EXISTS equity (
    datetime TEXT PRIMARY KEY, cash REAL, positions_value REAL, equity REAL, drawdown REAL,
    decided INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, code TEXT, details TEXT);
CREATE TABLE IF NOT EXISTS control (
    id INTEGER PRIMARY KEY CHECK (id = 1), state TEXT, flatten_on_stop INTEGER,
    clear_breaker INTEGER, updated_at TEXT, updated_by TEXT);
CREATE TABLE IF NOT EXISTS account (id INTEGER PRIMARY KEY CHECK (id = 1), json TEXT);
"""

#: The columns of ``sessions`` for a strategy version, added to a new state file and to one made
#: before versions: its name, its number and its members' weights as JSON.
ADDED_COLUMNS = (("strategy", "TEXT"), ("version", "INTEGER"), ("members", "TEXT"))

#: The tables a paper state file holds; SQLite's own tables start with ``sqlite_``.
TABLES = frozenset(
    ("sessions", "member_targets", "bars", "decisions", "fills", "equity", "events", "control",
     "account")
)  # fmt: skip
#: The columns of ``sessions`` that every paper state file has had.
SESSION_COLUMNS = frozenset(
    ("id", "started_at", "alpha", "params", "profile", "feed", "interval", "config", "risk",
     "max_order_value", "max_orders_per_bar")
)  # fmt: skip

#: Alpha errors in a row that pause the session (Spec 15 section 6).
MAX_ALPHA_ERRORS = 3

#: How long a stop waits to write the control row, and a session that ends to write that it did:
#: the STOP file ends the session without either.
STOP_SECONDS = 5.0
#: How long ``--new-session`` waits for a session that is ending to close the old state file.
CLOSE_SECONDS = 10.0
#: The longest time between two looks at the control while a session waits for a bar. An
#: eighth, so that the steps of a wait add up to whole seconds exactly.
LOOK_SECONDS = 0.125
#: How long a session that is stopped in that wait tries to write that it stopped, and how long any
#: session that ends waits for a reader to close the state file. One look and both waits leave time
#: for the process to exit in the second that a stop has (Spec 15 section 8).
END_SECONDS = 0.25
#: Bars of the history stored in one transaction.
HISTORY_BARS = 200

Emit = Callable[[str, dict[str, Any]], None]


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def default_db(settings: Settings) -> Path:
    return settings.data_dir / "paper.sqlite3"


def _not_state(path: Path, why: str) -> PaperError:
    return PaperError(
        f"{path} is not a paper state file ({why}). Name another --db, or leave --db out to "
        "use the default state file."
    )


def _open(path: Path, timeout: float = WAIT_SECONDS) -> sqlite3.Connection:
    try:
        return sqlite3.connect(path, timeout=timeout)
    except sqlite3.OperationalError as exc:  # a directory, or a path SQLite cannot open
        raise _not_state(path, str(exc)) from exc


def _require_state(conn: sqlite3.Connection, path: Path) -> None:
    """Refuse a file that is not paper state, before anything is written to it: one that is not
    SQLite, or one with a table a state file does not have or without its ``sessions`` table.
    A file without tables (a new or an empty one) becomes a new state file."""
    try:
        found = conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")
        tables = {row[0] for row in found if not row[0].startswith("sqlite_")}
        columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
    except sqlite3.OperationalError:
        raise
    except sqlite3.DatabaseError as exc:  # not an SQLite file
        raise _not_state(path, str(exc)) from exc
    if not tables:
        return
    other = sorted(tables - TABLES)
    if other:
        raise _not_state(path, f"it has the tables {', '.join(other)}")
    if not SESSION_COLUMNS.issubset(columns):
        raise _not_state(path, "its sessions table is not that of a paper session")


def check_state(path: Path, timeout: float = WAIT_SECONDS) -> None:
    """Raise :class:`PaperError` unless ``path`` is a paper state file or has no tables."""
    with closing(_open(path, timeout)) as conn:
        _require_state(conn, path)


def _complete(conn: sqlite3.Connection) -> bool:
    """True when the file has every table and column and its control row."""
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}
    columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
    if TABLES - tables or {name for name, _ in ADDED_COLUMNS} - columns:
        return False
    return conn.execute("SELECT 1 FROM control WHERE id = 1").fetchone() is not None


@contextmanager
def connect(path: Path, timeout: float = WAIT_SECONDS) -> Iterator[sqlite3.Connection]:
    """A connection with the schema in place; it commits on success. A file that is not paper
    state is refused before anything is written to it. A file that is complete is not written to,
    so opening it does not wait for the writer."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(_open(path, timeout)) as conn:
        _require_state(conn, path)
        conn.row_factory = sqlite3.Row
        if not _complete(conn):
            conn.executescript(SCHEMA)
            have = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
            for name, kind in ADDED_COLUMNS:
                if name not in have:
                    conn.execute(f"ALTER TABLE sessions ADD COLUMN {name} {kind}")
            conn.execute(
                "INSERT OR IGNORE INTO control (id, state, flatten_on_stop, clear_breaker,"
                " updated_at, updated_by) VALUES (1, 'running', 0, 0, ?, 'init')",
                (_iso(datetime.now(UTC)),),
            )
            conn.commit()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


def _busy(exc: sqlite3.Error) -> bool:
    # The low byte is the primary code of an extended one.
    return getattr(exc, "sqlite_errorcode", 0) & 0xFF == sqlite3.SQLITE_BUSY


def _within(conn: sqlite3.Connection, seconds: float, run: Callable[[], Any]) -> Any:
    """What ``run()`` returns, called again while it finds the file busy, for up to ``seconds``
    (at most the wait of :func:`once_free`)."""
    deadline = _time.monotonic() + seconds

    def look() -> Any:
        try:
            return run()
        except sqlite3.OperationalError as exc:
            if _busy(exc) and _time.monotonic() >= deadline:
                raise PaperError(
                    f"the state file is still locked by another program after {seconds:g} s"
                ) from exc
            raise

    return once_free(conn, look)


def _begin(conn: sqlite3.Connection, seconds: float = WAIT_SECONDS) -> None:
    """Take the write lock."""
    _within(conn, seconds, lambda: conn.execute("BEGIN IMMEDIATE"))


def _single_file(conn: sqlite3.Connection, seconds: float) -> None:
    """Take the file out of WAL mode, which SQLite does only once no other connection has it
    open: then the state is that one file, without a ``-wal`` or ``-shm`` beside it."""
    _within(conn, seconds, lambda: conn.execute("PRAGMA journal_mode=DELETE").fetchone())


@contextmanager
def _session_file(path: Path) -> Iterator[sqlite3.Connection]:
    """The connection of a running session: in WAL mode a reader never waits for the session, nor
    the session for a reader. At its end the state is a single file again; if a reader has it open
    just then, the next session or ``--new-session`` does that."""
    with connect(path) as conn:
        _within(conn, WAIT_SECONDS, lambda: conn.execute("PRAGMA journal_mode=WAL").fetchone())
        try:
            yield conn
            conn.commit()
        finally:
            conn.rollback()
            with suppress(sqlite3.Error, PaperError):
                _single_file(conn, END_SECONDS)


# -- feeds ----------------------------------------------------------------------------------------


@dataclass
class Batch:
    """The closed bars of one bar time."""

    time: datetime
    rows: list[tuple[str, float, float, float, float, float]]


#: The prices of a bar, in the order of a row.
PRICES = ("open", "high", "low", "close")


def bad_prices(prices: Iterable[float]) -> dict[str, str]:
    """The bad ones of the ``open, high, low, close`` of a bar, as text (JSON has no NaN): a price
    has to be finite and above zero. An order fills at the open, a stop reads the high and the
    low, and a decision is made at the close, so one bad price makes the bar unusable."""
    return {
        name: str(price)
        for name, price in zip(PRICES, prices, strict=True)
        # A price that is not there at all is a fault of the data, which the panel check names.
        if price is not None and not (math.isfinite(price) and price > 0)
    }


def _stored_good(row: sqlite3.Row) -> bool:
    """Whether a row of ``bars`` has good prices. A state file from before bad prices were left out
    can hold one, and SQLite keeps a NaN as NULL."""
    prices = [row[name] for name in PRICES]
    return None not in prices and not bad_prices(prices)


def _without_bad(batch: Batch) -> tuple[Batch, dict[str, dict[str, str]]]:
    """The batch without the bars that have a bad price, and those prices by symbol."""
    bad = {row[0]: found for row in batch.rows if (found := bad_prices(row[1:5]))}
    if not bad:
        return batch, bad
    return Batch(batch.time, [row for row in batch.rows if row[0] not in bad]), bad


class DatasetFeed:
    """Bars of a dataset file: the history before ``start``, then the later bars in order.

    With ``follow`` the feed does not end: it waits for bars that a ``vth data live`` process
    writes into the dataset (only closed bars are ever stored there)."""

    def __init__(
        self,
        settings: Settings,
        dataset_id: str,
        symbols: list[str] | None = None,
        start: datetime | None = None,
        follow: bool = False,
        poll: float = 5.0,
        sleep: Callable[[float], None] = _time.sleep,
    ) -> None:
        self.settings = settings
        self.dataset_id = dataset_id
        self.symbols = symbols
        self.start = start
        self.follow = follow
        self.poll = poll
        self.sleep = sleep
        self.seen: set[datetime] = set()
        #: Asked every ``LOOK_SECONDS`` while the feed waits for a bar; True ends the feed. A paper
        #: session sets it. Without it the feed sleeps ``poll`` seconds at a time.
        self.over: Callable[[], bool] | None = None

    def describe(self) -> str:
        return f"dataset:{self.dataset_id}" + (":follow" if self.follow else "")

    def _batches(self) -> list[Batch]:
        frame = data_service.read_frame(self.settings, self.dataset_id, self.symbols)
        frame = frame.sort("datetime")
        by_time: dict[datetime, list[tuple[str, float, float, float, float, float]]] = defaultdict(
            list
        )
        for row in frame.select(
            "datetime", "symbol", "open", "high", "low", "close", "volume"
        ).iter_rows():
            when = row[0] if row[0].tzinfo else row[0].replace(tzinfo=UTC)
            by_time[when].append((row[1], row[2], row[3], row[4], row[5], row[6]))
        return [Batch(t, rows) for t, rows in sorted(by_time.items())]

    def _file(self) -> tuple[int, int, int] | None:
        """Which file the dataset is now: a writer replaces it, so new bars are another file."""
        try:
            found = data_service._path(self.settings, self.dataset_id).stat()
        except OSError:  # replaced just now: it is read, as without this look
            return None
        return found.st_ino, found.st_mtime_ns, found.st_size

    def _wait(self, cancel: Any) -> bool:
        """Wait until it is time to look for bars again; True when ``over`` ended the feed."""
        if self.over is None:
            self.sleep(self.poll)
            return False
        left = self.poll
        while True:
            step = min(left, LOOK_SECONDS)
            if self.over():
                return True
            self.sleep(step)
            cancel.check()
            left -= step
            if left <= 0:  # once more, so that a stop does not have to wait for the read
                return self.over()

    def history(self) -> list[Batch]:
        """Batches before the start (all existing ones when following)."""
        batches = self._batches()
        if self.follow:
            old = batches
        elif self.start is not None:
            old = [b for b in batches if b.time < self.start]
        else:
            old = []
        self.seen.update(b.time for b in old)
        return old

    def batches(self, cancel: Any) -> Iterator[Batch]:
        """The batches to trade on, oldest first. A following feed never ends."""
        last_signature: tuple[datetime, int] | None = None
        read: tuple[int, int, int] | None = None
        fresh: list[Batch] = []
        while True:
            cancel.check()
            file = None if self.over is None else self._file()
            if file is None or file != read:  # the same file has the same bars: a wait is cheap
                fresh = [b for b in self._batches() if b.time not in self.seen]
                read = file
            if not self.follow:
                for b in fresh:
                    self.seen.add(b.time)
                    yield b
                return
            ready = fresh[:-1]  # a later time exists, so these are complete
            if fresh:
                newest = fresh[-1]
                signature = (newest.time, len(newest.rows))
                if signature == last_signature:  # unchanged over two polls: complete
                    ready.append(newest)
                last_signature = signature
            for b in ready:
                self.seen.add(b.time)
                yield b
            fresh = fresh[len(ready) :]
            if self._wait(cancel):
                return


def parse_live_feed(text: str) -> dict[str, Any]:
    """``SOURCE:MARKET:SYM1,SYM2[:INTERVAL]`` as a request for the live feed."""
    parts = text.split(":")
    if len(parts) < 3 or not all(parts[:3]):
        raise ConfigError(
            "a live feed looks like live:SOURCE:MARKET:SYMBOLS[:INTERVAL], for example "
            "live:dnse:futures:VN30F1M:1m."
        )
    source, market, symbols = parts[0], parts[1], [s for s in parts[2].split(",") if s]
    interval = parts[3] if len(parts) > 3 and parts[3] else "1d"
    return {
        "source": source,
        "market": market,
        "symbols": symbols,
        "interval": interval,
        "dataset_id": f"paper_{source}_{market}".replace(".", "_"),
    }


def start_live_feed(
    settings: Settings,
    spec: dict[str, Any],
    http: Any,
    log: Callable[[str], None],
    poll: float | None = None,
    history_days: int | None = None,
) -> Callable[[], None]:
    """Download the recent history into the feed dataset and keep it current in a thread.

    Returns a function that stops the thread. The paper loop follows the dataset, so a bar is
    traded only after the source says it closed (the live job stores closed bars only)."""
    import threading

    from vector_trading.services import downloads

    days = history_days or (365 if spec["interval"] == "1d" else 14)
    now = datetime.now(UTC)
    body = {
        "source": spec["source"],
        "market": spec["market"],
        "symbols": spec["symbols"],
        "interval": spec["interval"],
        "start": (now - timedelta(days=days)).isoformat(),
        "end": now.isoformat(),
        "dataset_id": spec["dataset_id"],
        "mode": "replace",
    }
    downloads.run_download(settings, body, log=log, http=http)
    token = _core.CancelToken()

    def work() -> None:
        try:
            downloads.run_live(
                settings,
                spec["dataset_id"],
                token,
                lambda kind, payload: None,
                log=log,
                http=http,
                poll=poll,
            )
        except Exception as exc:  # the paper loop keeps what it has and reports stale bars
            log(f"live feed stopped: {exc}")

    thread = threading.Thread(target=work, name="paper-live-feed", daemon=True)
    thread.start()

    def stop() -> None:
        token.cancel()
        thread.join(timeout=5)

    return stop


# -- the session ----------------------------------------------------------------------------------


@dataclass
class PaperOptions:
    alpha: str
    dataset: str
    #: ``None`` is ``binance_spot``, or the profile a strategy version pins.
    profile: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)
    risk: dict[str, Any] = field(default_factory=dict)
    sectors: dict[str, str] | None = None
    start: datetime | None = None
    follow: bool = False
    poll: float = 5.0
    symbols: list[str] | None = None
    max_order_value: float | None = None
    max_orders_per_bar: int = 50
    buffer_bars: int = 1000
    min_bars: int | None = None
    new_session: bool = False
    db: Path | None = None
    realtime: bool = False
    #: A saved strategy version, ``NAME@V``, in place of an alpha; ``alpha`` then names it too.
    strategy: str | None = None


#: The time of a bar and its bad prices, as :func:`bad_prices` names them.
BadBar = tuple[datetime, dict[str, str]]


def load_priced(
    settings: Settings, dataset_id: str, profile: Any = None
) -> tuple[Any, dict[str, list[BadBar]]]:
    """The panel of a dataset without the bars that have a bad price, and those bars by symbol,
    oldest first. A dataset with good prices is read by ``load_panel`` alone. Every other fault is
    refused as ``load_panel`` refuses it, also when it is in a bar that is left out."""
    market = {} if profile is None else {"profile": profile}
    try:
        return data_service.load_panel(settings, dataset_id, **market), {}
    except DataError:
        frame = data_service.read_frame(settings, dataset_id)
        if not _only_prices_can_be_bad(frame):
            raise
        good = pl.all_horizontal(
            pl.col(name).cast(pl.Float64).is_between(0, math.inf, closed="none") for name in PRICES
        )
        left_out = frame.filter(~good).sort("datetime")
        if left_out.is_empty():
            raise
        bad: dict[str, list[BadBar]] = defaultdict(list)
        for when, symbol, *prices in left_out.select("datetime", "symbol", *PRICES).iter_rows():
            at = when if when.tzinfo else when.replace(tzinfo=UTC)
            bad[symbol].append((at.astimezone(UTC), bad_prices(prices)))
        return data_service.to_panel(frame.filter(good), None, profile), dict(bad)


def _only_prices_can_be_bad(frame: pl.DataFrame) -> bool:
    """Whether every row has a time, a symbol and prices that are numbers, and no bar is there
    twice. Taking a row out would hide such a fault; ``to_panel`` checks the rows that stay."""
    needed = ["datetime", "symbol", *PRICES]
    return (
        set(needed) <= set(frame.columns)
        and isinstance(frame["datetime"].dtype, pl.Datetime)
        and frame["symbol"].dtype == pl.String
        and all(frame[name].dtype.is_numeric() for name in PRICES)
        and not any(frame[name].null_count() for name in needed)
        and not (frame["symbol"] == "").any()
        and not frame.select("symbol", "datetime").is_duplicated().any()
    )


def newest_bar(panel: Any, bad: Mapping[str, list[BadBar]]) -> datetime | None:
    """The newest bar time of a dataset, also when no symbol has a good price there."""
    times = [when for bars in bad.values() for when, _ in bars]
    return max([panel.end, *times], default=None) if panel.end is not None else None


def only_bad(panel: Any, bad: Mapping[str, list[BadBar]], bar: datetime) -> list[str]:
    """The bad prices at ``bar`` when no symbol has a good price there, so that nothing can be
    decided. Empty when some symbol has a good one, and when ``bar`` is not in the dataset."""
    here = [
        f"{symbol} {name} {price}"
        for symbol, bars in sorted(bad.items())
        for when, prices in bars
        if when == bar
        for name, price in prices.items()
    ]
    return here if here and panel.slice_time(None, bar).end != bar else []


def bad_until(bad: Mapping[str, list[BadBar]], bar: datetime) -> dict[str, list[BadBar]]:
    """The bars of ``bad`` that a decision at ``bar`` left out."""
    found = {symbol: [one for one in bars if one[0] <= bar] for symbol, bars in bad.items()}
    return {symbol: bars for symbol, bars in found.items() if bars}


def undecided(
    alpha: str, profile: str, bar: datetime, panel: Any, bad: Mapping[str, list[BadBar]]
) -> SignalBar:
    """The answer at a bar where no symbol has a good price: no target and no order."""
    latest = newest_bar(panel, bad) or bar
    left_out = bad_until(bad, bar)
    return SignalBar(bar, alpha, profile, [], [], [], {}, panel.interval, latest, left_out)


@dataclass(frozen=True)
class SignalBar:
    """One closed bar of the signal path: the targets, the intents and the prices behind them."""

    bar_end: datetime
    alpha: str
    profile: str
    targets: list[dict[str, Any]]
    intents: list[dict[str, Any]]
    rejections: list[dict[str, Any]]
    closes: dict[str, float]
    interval: str
    latest: datetime
    #: The bars up to this one that were left out for a bad price, by symbol, oldest first.
    bad: dict[str, list[BadBar]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """The ``vt.signal.v1`` data: exactly the keys ``vth signal`` has always written."""
        return {
            "datetime": _iso(self.bar_end),
            "alpha": self.alpha,
            "profile": self.profile,
            "targets": self.targets,
            "intents": self.intents,
            "rejections": self.rejections,
        }


def signal_bar(
    settings: Settings,
    *,
    alpha: str | None,
    dataset: str | None,
    profile: str = "binance_spot",
    params: Mapping[str, Any] | None = None,
    cash: float = 10_000.0,
    holdings: Mapping[str, tuple[float, float | None]] | None = None,
    risk: Mapping[str, Any] | None = None,
    bar: datetime | None = None,
    max_order_value: float | None = None,
    max_orders_per_bar: int | None = None,
    leave_out_bad: bool = False,
) -> SignalBar:
    """Targets and order intents for one closed bar; shared by ``signal`` and ``live run``.

    ``holdings`` maps a symbol to ``(signed qty, average price or None)``; a missing price is the
    bar's close. ``bar`` defaults to the newest bar and must name an existing bar end. The order
    limits are the Rust ``Simulator`` checks: ``vth signal`` passes neither and is unchanged,
    ``vth live run`` passes both.

    A dataset with a bad price is refused, or with ``leave_out_bad`` (``vth live run``) read
    without the bars that have one; ``SignalBar.bad`` names them. When no symbol has a good price
    at the bar, nothing is decided there: an earlier bar never takes its place.
    """
    if not alpha:
        raise ConfigError("name an alpha with --alpha.")
    request: dict[str, Any] = {
        "alpha": alpha,
        "dataset": dataset,
        "profile": profile,
        "params": dict(params or {}),
        "config": {},
        "risk": dict(risk or {}),
    }
    spec = backtest_service.resolve_alpha(settings, request)
    dataset_id = backtest_service.dataset_for(settings, spec, request)
    market = profile_service.get_profile(settings, profile)
    bad: dict[str, list[BadBar]] = {}
    if leave_out_bad:
        panel, bad = load_priced(settings, dataset_id, market)
    else:
        panel = data_service.load_panel(settings, dataset_id, profile=market)
    latest = panel.end
    if latest is None:
        raise ConfigError(f"dataset '{dataset_id}' has no bars.")
    latest = newest_bar(panel, bad) or latest
    if bar is not None:
        if bar.tzinfo is None:
            bar = bar.replace(tzinfo=UTC)
        bar = bar.astimezone(UTC)
        if bar > latest:
            raise ConfigError(
                f"bar {_iso(bar)} is after the newest bar {_iso(latest)} of '{dataset_id}'."
            )
    decision = latest if bar is None else bar
    if only_bad(panel, bad, decision):
        return undecided(spec.name, profile, decision, panel, bad)
    if bar is not None:
        panel = panel.slice_time(None, bar)
        if panel.end != bar:
            raise ConfigError(
                f"bar {_iso(bar)} is not a bar end in '{dataset_id}'. "
                f"The dataset ends at {_iso(latest)}."
            )
    last = panel.end
    if last is None:
        shown = _iso(bar) if bar is not None else "the newest bar"
        raise ConfigError(f"bar {shown} is before the first bar of '{dataset_id}'.")
    weights = evaluate(spec, panel, request["params"]).to_list()
    times = panel["datetime"].to_list()
    symbols = panel["symbol"].to_list()
    raw = {
        symbol: float(weight)
        for when, symbol, weight in zip(times, symbols, weights, strict=True)
        if when == last and weight is not None and weight == weight
    }
    bars: dict[str, tuple[float, float, float, float, float]] = {}
    for when, symbol, open_, high, low, close, volume in zip(
        times,
        symbols,
        panel["open"].to_list(),
        panel["high"].to_list(),
        panel["low"].to_list(),
        panel["close"].to_list(),
        panel["volume"].to_list(),
        strict=True,
    ):
        if when == last:
            bars[symbol] = (open_, high, low, close, volume)
    held: dict[str, tuple[float, float]] = {}
    for symbol, (qty, price) in (holdings or {}).items():
        if price is None:
            if symbol not in bars:
                raise ConfigError(
                    f"holding '{symbol}' has no average price and no bar at {_iso(last)}. "
                    "Pass symbol,qty,avg_price."
                )
            price = bars[symbol][3]
        held[symbol] = (float(qty), float(price))
    cost = sum(q * p for q, p in held.values())
    sim = _core.Simulator(
        market,
        {"initial_cash": cash + cost},
        request["risk"],
        max_order_value=max_order_value,
        max_orders_per_bar=max_orders_per_bar,
    )
    if held:
        sim.seed_positions(held)
    out = sim.step(last, bars, raw)
    return SignalBar(
        bar_end=last,
        alpha=spec.name,
        profile=profile,
        targets=out["positions"],
        intents=sim.pending(),
        rejections=out["rejections"],
        closes={symbol: row[3] for symbol, row in bars.items()},
        interval=panel.interval,
        latest=latest,
        bad=bad_until(bad, last),
    )


def _bar_map(
    rows: list[tuple[str, float, float, float, float, float]],
) -> dict[str, tuple[float, float, float, float, float]]:
    return {r[0]: (r[1], r[2], r[3], r[4], r[5]) for r in rows}


def _log_event(
    conn: sqlite3.Connection, code: str, details: dict[str, Any], at: str | None = None
) -> None:
    conn.execute(
        "INSERT INTO events (at, code, details) VALUES (?, ?, ?)",
        (at or _iso(datetime.now(UTC)), code, json.dumps(details, default=str)),
    )


def _say_bad_prices(say: Emit, when: datetime, bad: dict[str, dict[str, str]]) -> None:
    named = "; ".join(
        f"{symbol} ({', '.join(f'{name} {price}' for name, price in prices.items())})"
        for symbol, prices in sorted(bad.items())
    )
    say("notice", {"message": f"bar {_iso(when)} has a bad price and counts as missing: {named}"})


def _log_bad_prices(
    conn: sqlite3.Connection, when: datetime, bad: dict[str, dict[str, str]]
) -> None:
    """Name the bad prices of one bar time, once: a restart may be given the same bar again."""
    stamp = _iso(when)
    asked = "SELECT 1 FROM events WHERE code = 'BAD_PRICE' AND at = ?"
    if conn.execute(asked, (stamp,)).fetchone() is None:
        _log_event(conn, "BAD_PRICE", {"datetime": stamp, "prices": bad}, stamp)


def _fingerprint(opts: PaperOptions, feed: str, interval: str) -> dict[str, Any]:
    return {"alpha": opts.alpha, "profile": opts.profile, "feed": feed, "interval": interval}


def _buffer_frame(
    buffer: dict[datetime, list[tuple[str, float, float, float, float, float]]],
) -> pl.DataFrame:
    rows = [(t, *r) for t in sorted(buffer) for r in sorted(buffer[t], key=lambda x: x[0])]
    frame = pl.DataFrame(
        rows,
        schema=["datetime", "symbol", "open", "high", "low", "close", "volume"],
        orient="row",
    ).with_columns(pl.col("datetime").cast(pl.Datetime("us", "UTC")))
    return frame.sort(["symbol", "datetime"])


@dataclass
class _Session:
    """What the end of a paper session reports; ``id`` is set once the session exists."""

    id: str = ""
    sim: Any = None
    processed: set[str] = field(default_factory=set)
    stopped_by: str = ""


def run_paper(
    settings: Settings,
    opts: PaperOptions,
    feed: DatasetFeed,
    cancel: Any,
    emit: Emit | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    """Run a paper session until the feed ends, the session is stopped or ``cancel`` fires.

    However a session ends, it raises one ``paper_stopped`` alert (Spec 30 section 14.5); a
    call that fails before there is a session raises none.
    """
    session = _Session()
    alerts = alerts_service.AlertStore(settings.db_path, clock)
    try:
        result = _run_session(settings, opts, feed, cancel, emit, clock, session, alerts)
    except BaseException as exc:
        if session.id:
            if isinstance(exc, CancelledError | KeyboardInterrupt | SystemExit):
                _alert_stopped(alerts, opts.alpha, session, "cancelled")
            else:
                error = str(exc) or type(exc).__name__
                _alert_stopped(alerts, opts.alpha, session, "error", error)
        raise
    finally:
        feed.over = None  # it holds the simulator and the closed state file
    _alert_stopped(alerts, opts.alpha, session, "stopped" if result["stopped"] else "data_end")
    return result


def _alert_stopped(
    alerts: alerts_service.AlertStore,
    alpha: str,
    session: _Session,
    reason: str,
    error: str | None = None,
) -> None:
    try:
        equity = session.sim.account()["equity"]
    except Exception:  # the alert is worth more than its equity
        equity = None
    alerts_service.paper_stopped(
        alerts,
        session=session.id,
        alpha=alpha,
        reason=reason,
        by=session.stopped_by if reason == "stopped" else None,
        error=error,
        equity=equity,
        bars=len(session.processed),
    )


def _run_session(
    settings: Settings,
    opts: PaperOptions,
    feed: DatasetFeed,
    cancel: Any,
    emit: Emit | None,
    clock: Callable[[], datetime],
    session: _Session,
    alerts: alerts_service.AlertStore,
) -> dict[str, Any]:
    say: Emit = emit or (lambda kind, payload: None)
    db_path = opts.db or default_db(settings)
    old_stop = _stop_mark(db_path)  # before the checks below, which take seconds
    if opts.max_order_value is None:
        raise ConfigError(
            "paper trading needs --max-order-value: the largest value of one order. "
            "Example: --max-order-value 2000."
        )
    version_run: Any = None
    if opts.strategy:
        from vector_trading.services import strategy_run

        version_run = strategy_run.start_paper(settings, opts, cancel)
        profile = version_run.profile
    else:
        opts.profile = opts.profile or "binance_spot"
        profile = profile_service.get_profile(settings, opts.profile)
        paper_gate.ready(
            settings,
            opts.alpha,
            opts.dataset,
            opts.params,
            opts.symbols,
            opts.buffer_bars,
            cancel,
            profile,
        )
    spec = version_run or backtest_service.resolve_alpha(settings, {"alpha": opts.alpha})
    config = _core.BacktestConfig.from_dict(opts.config or {})
    risk = _core.RiskConfig.from_dict(opts.risk or {})
    info = data_service.dataset_info(settings, opts.dataset)
    interval = info.get("interval") or "1d"
    interval_s = int(_core.panel_seconds(interval)) if interval else 86_400

    if opts.new_session:
        _set_aside(db_path, old_stop)

    with _session_file(db_path) as conn:
        sim = _core.Simulator(
            profile,
            config,
            risk,
            sectors=opts.sectors or None,
            max_order_value=opts.max_order_value,
            max_orders_per_bar=opts.max_orders_per_bar,
        )
        saved = conn.execute("SELECT * FROM sessions ORDER BY started_at DESC LIMIT 1").fetchone()
        want = _fingerprint(opts, feed.describe(), interval)
        session_id = "p_" + uuid.uuid4().hex[:8]
        restarted = False
        if saved is not None:
            have = {k: saved[k] for k in ("alpha", "profile", "feed", "interval")}
            if have != want:
                raise PaperError(
                    f"the state file {db_path} belongs to {have}, not to {want}. "
                    "Start with --new-session to archive it, or use another --db."
                )
            session_id = saved["id"]
            restarted = True
        else:
            _begin(conn)
            conn.execute(
                "INSERT INTO sessions (id, started_at, alpha, params, profile, feed, interval,"
                " config, risk, max_order_value, max_orders_per_bar, strategy, version, members)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    session_id,
                    _iso(clock()),
                    opts.alpha,
                    json.dumps(opts.params),
                    opts.profile,
                    feed.describe(),
                    interval,
                    json.dumps(opts.config),
                    json.dumps(opts.risk),
                    opts.max_order_value,
                    opts.max_orders_per_bar,
                    version_run.strategy if version_run else None,
                    version_run.version if version_run else None,
                    json.dumps(version_run.weights) if version_run else None,
                ),
            )

        tally = version_run.tally(config.initial_cash) if version_run else None
        buffer: dict[datetime, list[tuple[str, float, float, float, float, float]]] = {}
        processed: set[str] = set()
        last_seen = ""
        session.id, session.sim, session.processed = session_id, sim, processed
        if restarted:
            last_seen, fills, equity = _replay(conn, sim, buffer, processed)
            _begin(conn)
            changed = paper_history.reconcile(conn, fills, equity)
            if tally is not None:
                _replay_tally(conn, tally)
            _log_event(conn, "RESTART", {"session": session_id, "bars": len(processed)})
            say("notice", {"message": f"restarted session {session_id} from {len(processed)} bars"})
            if any(changed.values()):
                _save_account(conn, sim, sim.account(), tally)
                _log_event(conn, "HISTORY_RECONCILED", {"session": session_id, **changed})
                say(
                    "notice",
                    {
                        "message": "the restart made other fills than the file held: "
                        f"{changed['fills_added']} added, {changed['fills_rewritten']} rewritten "
                        f"and {changed['fills_removed']} removed fills, "
                        f"{changed['equity_rows']} equity rows changed"
                    },
                )
        conn.commit()

        past = feed.history()
        for first in range(0, len(past), HISTORY_BARS):
            _begin(conn)
            for given in past[first : first + HISTORY_BARS]:
                old, bad = _without_bad(given)
                if bad:
                    _say_bad_prices(say, old.time, bad)
                    _log_bad_prices(conn, old.time, bad)
                if not old.rows:
                    continue
                _remember(buffer, old, opts.buffer_bars)
                if _iso(old.time) not in processed:
                    _store_bar(conn, old)
            conn.commit()

        min_bars = opts.min_bars or int(getattr(spec, "lookback", None) or 0) + 2
        errors_in_row = 0
        bars_done = 0
        stopping = False
        waiting = _Waiting(conn, db_path, sim, clock, say)
        feed.over = waiting.over
        for given in feed.batches(cancel):
            cancel.check()
            stamp = _iso(given.time)
            if stamp in processed or stamp <= last_seen:
                continue  # already traded, or not newer than a bar already taken
            last_seen = stamp
            batch, bad = _without_bad(given)
            if bad:
                _say_bad_prices(say, batch.time, bad)
            if batch.rows:
                _remember(buffer, batch, opts.buffer_bars)
            closes = {row[0]: row[4] for row in batch.rows}
            if tally is not None:
                tally.settle(closes)
            # The alpha runs without the write lock: only a bar that may trade needs it.
            stale = opts.realtime and clock() - batch.time > timedelta(seconds=2 * interval_s)
            ready = bool(batch.rows) and len(buffer) >= min_bars
            decides = ready and not stale and _control(conn, db_path).state == "running"
            weights: dict[str, float] = {}
            targets: dict[str, dict[str, float]] = {}
            error: str | None = None
            if decides:
                try:
                    if version_run:
                        panel = data_service.to_panel(_buffer_frame(buffer), interval, profile)
                        targets = version_run.targets(panel, batch.time)
                        weights = version_run.net(targets)
                    else:
                        weights = _alpha_weights(
                            spec, buffer, batch.time, opts.params, interval, profile
                        )
                except Exception as exc:
                    error = str(exc)
            # The rest of the bar is one transaction, so the file has all of it or nothing. The
            # control that counts is the one read under the lock: a stop given while the alpha ran
            # or while this waited for the lock trades nothing more.
            control = _begin_bar(conn, db_path, cancel)
            if control.ends:
                _end_stopped(conn, db_path, clock, say)
                stopping, session.stopped_by = True, control.by
                break
            _store_bar(conn, batch)
            if bad:
                _log_bad_prices(conn, batch.time, bad)
            if control.clear_breaker:
                sim.clear_halt()
                conn.execute("UPDATE control SET clear_breaker = 0 WHERE id = 1")
                _log_event(conn, "BREAKER_CLEARED", {})
            if control.state == "stopped":
                _write_stopped(conn, db_path, clock)
            flatten = control.state == "stopped"
            if not ready or control.state == "paused" or not (flatten or stale or decides):
                conn.commit()  # `decides` is false here when a pause ended after this bar began
                continue
            if flatten:
                weights, targets, error = {}, {}, None
            if error is not None:
                errors_in_row += 1
                _log_event(conn, "ALPHA_ERROR", {"error": error, "datetime": stamp}, stamp)
                if errors_in_row >= MAX_ALPHA_ERRORS:
                    conn.execute(
                        "UPDATE control SET state='paused', updated_by='engine', updated_at=? "
                        "WHERE id = 1",
                        (_iso(clock()),),
                    )
                    _log_event(
                        conn, "PAUSED", {"reason": f"{MAX_ALPHA_ERRORS} alpha errors in a row"}
                    )
                conn.commit()
                say("error", {"code": "ALPHA_ERROR", "message": error, "datetime": stamp})
                if errors_in_row >= MAX_ALPHA_ERRORS:
                    alerts_service.paper_paused(
                        alerts,
                        session=session_id,
                        alpha=opts.alpha,
                        errors=MAX_ALPHA_ERRORS,
                        last_error=error,
                    )
                continue
            if decides:
                errors_in_row = 0
            if stale:
                _log_event(conn, "STALE_BAR", {"datetime": stamp}, stamp)
            # A stale bar is filled and marked but decides nothing (`last=True`).
            out = sim.step(batch.time, _bar_map(batch.rows), weights, last=stale)
            _persist(conn, stamp, out, weights, decided=not stale)
            processed.add(stamp)
            bars_done += 1
            if tally is not None and targets:
                tally.decide(closes, out["equity"]["equity"], targets)
                _persist_targets(conn, stamp, targets)
            account = sim.account()
            _save_account(conn, sim, account, tally)
            stopping = flatten and not account["positions"] and not sim.pending()
            if stopping:
                _log_event(conn, "STOPPED", {"flatten": True})
            conn.commit()
            if stale:
                say("notice", {"message": f"stale bar {stamp}: no orders"})
            say(
                "bar",
                {
                    "datetime": stamp,
                    "equity": out["equity"]["equity"],
                    "trades": len(out["trades"]),
                    "events": out["events"],
                },
            )
            if stopping:
                session.stopped_by = control.by
                break
        final = sim.account()
        if waiting.ended is not None:
            stopping, session.stopped_by = True, waiting.ended.by
        elif not stopping:  # the feed ended; a stop after its last bar still counts as one
            last = _control(conn, db_path)
            stopping, session.stopped_by = last.state == "stopped", last.by
        return {
            "session": session_id,
            "db": str(db_path),
            "bars_processed": bars_done,
            "restarted": restarted,
            "stopped": stopping,
            "equity": final["equity"],
            "cash": final["cash"],
            "positions": final["positions"],
        }


def _save_account(
    conn: sqlite3.Connection, sim: Any, account: dict[str, Any], tally: Any = None
) -> None:
    """The snapshot ``status`` reads: the account, the metrics line of the session so far and,
    for a strategy version, each member's contribution."""
    computed = sim.metrics()
    line = {key: computed[key] for key in metrics_line.KEYS}
    snapshot = {**account, "metrics": line}
    if tally is not None:
        snapshot["contributions"] = tally.total
    conn.execute("INSERT OR REPLACE INTO account VALUES (1, ?)", (json.dumps(snapshot),))


def _persist_targets(
    conn: sqlite3.Connection, stamp: str, targets: dict[str, dict[str, float]]
) -> None:
    conn.executemany(
        "INSERT OR REPLACE INTO member_targets VALUES (?,?,?,?)",
        [
            (stamp, member, symbol, value)
            for member, of in targets.items()
            for symbol, value in of.items()
        ],
    )


def _replay_tally(conn: sqlite3.Connection, tally: Any) -> None:
    """Count the contributions of the stored bars again (no alpha calls)."""
    closes: dict[str, dict[str, float]] = defaultdict(dict)
    for r in conn.execute("SELECT datetime, symbol, open, high, low, close FROM bars"):
        if _stored_good(r):
            closes[r["datetime"]][r["symbol"]] = r["close"]
    equity = dict(conn.execute("SELECT datetime, equity FROM equity").fetchall())
    targets: dict[str, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    for r in conn.execute("SELECT datetime, member, symbol, target FROM member_targets"):
        targets[r["datetime"]][r["member"]][r["symbol"]] = r["target"]
    for stamp in sorted(closes):
        tally.settle(closes[stamp])
        if stamp in targets:
            tally.decide(closes[stamp], equity[stamp], targets[stamp])


def _remember(
    buffer: dict[datetime, list[tuple[str, float, float, float, float, float]]],
    batch: Batch,
    cap: int,
) -> None:
    buffer[batch.time] = batch.rows
    while len(buffer) > cap:
        buffer.pop(min(buffer))


def _store_bar(conn: sqlite3.Connection, batch: Batch) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO bars VALUES (?,?,?,?,?,?,?)",
        [(_iso(batch.time), *row) for row in batch.rows],
    )


def _alpha_weights(
    spec: Any,
    buffer: dict[datetime, list[tuple[str, float, float, float, float, float]]],
    when: datetime,
    params: dict[str, Any],
    interval: str,
    profile: Any = None,
) -> dict[str, float]:
    frame = _buffer_frame(buffer)
    panel = data_service.to_panel(frame, interval, profile)
    series = evaluate(spec, panel, params)
    values = series.to_list()
    times = frame["datetime"].to_list()
    symbols = frame["symbol"].to_list()
    out: dict[str, float] = {}
    for t, s, v in zip(times, symbols, values, strict=True):
        if t == when and v is not None and v == v:
            out[s] = float(v)
    return out


def _persist(
    conn: sqlite3.Connection,
    stamp: str,
    out: dict[str, Any],
    weights: dict[str, float],
    decided: bool,
) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO equity VALUES (?,?,?,?,?,?)",
        paper_history.equity_row(stamp, out["equity"], decided),
    )
    for p in out["positions"]:
        conn.execute(
            "INSERT OR REPLACE INTO decisions VALUES (?,?,?,?,?)",
            (stamp, p["symbol"], p["raw_weight"], p["target_weight"], p["rule"]),
        )
    for symbol, weight in weights.items():
        conn.execute(
            "INSERT OR IGNORE INTO decisions VALUES (?,?,?,?,?)",
            (stamp, symbol, weight, None, "NONE"),
        )
    for t in out["trades"]:
        # A plain INSERT: a fill that takes a stored id fails the bar loudly, it is not dropped.
        conn.execute(paper_history.FILL_SQL, paper_history.fill_row(t))
    for event in out["events"]:
        _log_event(conn, event.get("type", "EVENT"), event, stamp)


def _replay(
    conn: sqlite3.Connection,
    sim: Any,
    buffer: dict[datetime, list[tuple[str, float, float, float, float, float]]],
    processed: set[str],
) -> tuple[str, list[paper_history.Row], list[paper_history.Row]]:
    """Step a fresh simulator through the stored bars and decisions (no alpha calls).

    Returns the newest stored bar time (or ``""``): the feed must not offer a bar at or before it
    again. Also the ``fills`` and ``equity`` rows the replay makes, in order, that
    ``paper_history.reconcile`` compares with the stored ones."""
    rows = conn.execute("SELECT * FROM bars ORDER BY datetime, symbol").fetchall()
    by_time: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for r in rows:
        if _stored_good(r):
            by_time[r["datetime"]].append(r)
    decided = {
        r["datetime"]: bool(r["decided"])
        for r in conn.execute("SELECT datetime, decided FROM equity").fetchall()
    }
    fills: list[paper_history.Row] = []
    equity: list[paper_history.Row] = []
    raw: dict[str, dict[str, float]] = defaultdict(dict)
    for d in conn.execute("SELECT datetime, symbol, raw_weight FROM decisions").fetchall():
        raw[d["datetime"]][d["symbol"]] = d["raw_weight"]
    for stamp in sorted(by_time):
        batch_rows = [
            (r["symbol"], r["open"], r["high"], r["low"], r["close"], r["volume"])
            for r in by_time[stamp]
        ]
        buffer[_parse(stamp)] = batch_rows
        if stamp in decided:
            out = sim.step(
                _parse(stamp), _bar_map(batch_rows), raw.get(stamp, {}), last=not decided[stamp]
            )
            processed.add(stamp)
            fills.extend(paper_history.fill_row(t) for t in out["trades"])
            equity.append(paper_history.equity_row(stamp, out["equity"], decided[stamp]))
    return max(by_time, default=""), fills, equity


# -- control and status ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Control:
    """What the session has to do now: the control row, and the STOP file above it."""

    state: str
    flatten: bool
    clear_breaker: bool
    by: str

    @property
    def ends(self) -> bool:
        """The session ends before it trades another bar."""
        return self.state == "stopped" and not self.flatten


def _stop_file(db: Path) -> Path:
    return db.with_name("STOP")


def check_stop_file(db: Path) -> bool:
    """True when the STOP file next to the state database exists."""
    return _stop_file(db).exists()


def _stop_mark(db: Path) -> tuple[int, int] | None:
    """Which STOP file is there now; every ``paper stop`` makes another one."""
    try:
        found = _stop_file(db).stat()
    except OSError:
        return None
    return found.st_ino, found.st_mtime_ns


def _stop_flattens(db: Path) -> bool | None:
    """What the STOP file says about closing the positions first: ``paper stop`` writes it. None
    for a file of another origin (``touch STOP``), where the control row says it."""
    path = _stop_file(db)
    if not path.is_file():
        return None
    try:
        with path.open("rb") as file:
            words = file.read(64).split()
    except OSError:
        return None
    return {b"now": False, b"flatten": True}.get(words[1]) if len(words) == 2 else None


def _write_stop_file(db: Path, flatten: bool) -> None:
    """Make the STOP file in one step: a session never reads half of it."""
    part = db.with_name(f".STOP-{uuid.uuid4().hex}")
    try:
        part.write_text("stop flatten\n" if flatten else "stop now\n")
        os.replace(part, _stop_file(db))
    finally:
        part.unlink(missing_ok=True)


def _control_now(conn: sqlite3.Connection, db: Path) -> _Control:
    """The control at this moment. A STOP file stops the session also when the row cannot be
    read; without one the row is needed."""
    stopped = check_stop_file(db)
    says = _stop_flattens(db) if stopped else None
    try:
        row = conn.execute("SELECT * FROM control WHERE id = 1").fetchone()
    except sqlite3.Error:
        if not stopped:
            raise
        return _Control("stopped", bool(says), False, "STOP file")
    flatten, clear = bool(row["flatten_on_stop"]), bool(row["clear_breaker"])
    if not stopped:
        return _Control(row["state"], flatten, clear, row["updated_by"])
    return _Control("stopped", flatten if says is None else says, clear, "STOP file")


def _control(conn: sqlite3.Connection, db: Path) -> _Control:
    """The control, without the write lock."""
    found: _Control = _within(conn, WAIT_SECONDS, lambda: _control_now(conn, db))
    return found


def _begin_bar(conn: sqlite3.Connection, db: Path, cancel: Any) -> _Control:
    """The control under the write lock, which the session then holds; without the lock when the
    session has to end, so a stop does not wait for whoever has it."""

    def look() -> _Control:
        cancel.check()
        now = _control_now(conn, db)
        if now.ends:
            return now
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        return _control_now(conn, db)

    found: _Control = _within(conn, WAIT_SECONDS, look)
    return found


def _write_stopped(conn: sqlite3.Connection, db: Path, clock: Callable[[], datetime]) -> None:
    """Copy the stop of the STOP file to the control row. Not after a resume took the file away:
    that resume is for the next start."""
    if check_stop_file(db):
        conn.execute(
            "UPDATE control SET state = 'stopped', updated_by = 'STOP file', updated_at = ?,"
            " flatten_on_stop = ifnull(?, flatten_on_stop) WHERE id = 1",
            (_iso(clock()), _stop_flattens(db)),
        )


def _end_stopped(
    conn: sqlite3.Connection,
    db: Path,
    clock: Callable[[], datetime],
    say: Emit,
    flatten: bool = False,
    seconds: float | None = None,
) -> None:
    """Write that the session stopped. It has stopped also when that cannot be written."""
    try:
        if not conn.in_transaction:
            _begin(conn, STOP_SECONDS if seconds is None else seconds)
        _write_stopped(conn, db, clock)
        _log_event(conn, "STOPPED", {"flatten": flatten})
        conn.commit()
    except (sqlite3.Error, PaperError) as exc:
        conn.rollback()
        say("notice", {"message": f"the session stopped; its state file does not say so: {exc}"})


#: What a flatten says while it needs bars that are not there yet, to whoever gave the stop and in
#: the output of the session.
_FLATTEN_WAITS = (
    "The positions close at the open of the next bars, so a session that waits for a bar goes on "
    "until those bars come. `vth paper stop` without --flatten ends it now and keeps the positions."
)


@dataclass
class _Waiting:
    """What a session does while its feed has no new bar: it looks at the control. It decides
    nothing, and it writes nothing until it ends."""

    conn: sqlite3.Connection
    db: Path
    sim: Any
    clock: Callable[[], datetime]
    say: Emit
    #: The control that was last told to the person: its state, and whether it flattens.
    told: tuple[str, bool] = ("running", False)
    #: The stop that ended the session in the wait.
    ended: _Control | None = None

    def over(self) -> bool:
        """True when a stop ends the session now."""
        try:
            control: _Control = _within(self.conn, 0, lambda: _control_now(self.conn, self.db))
        except PaperError:  # no STOP file, and the row is locked: the next look reads it
            return False
        flatten = control.state == "stopped" and control.flatten
        if control.ends or (flatten and self._flat()):
            _end_stopped(self.conn, self.db, self.clock, self.say, flatten, END_SECONDS)
            self.ended = control
            return True
        if (control.state, flatten) != self.told:
            self.told = control.state, flatten
            self.say("notice", {"message": self._message(control.state)})
        return False

    def _flat(self) -> bool:
        """Nothing is held, and no order waits for the open of the next bar."""
        return not self.sim.account()["positions"] and not self.sim.pending()

    @staticmethod
    def _message(state: str) -> str:
        if state == "stopped":
            return _FLATTEN_WAITS
        if state == "paused":
            return "paused: nothing is traded until `vth paper resume`"
        return "running: the next bar is traded"


def _set_aside(db: Path, stop: tuple[int, int] | None) -> None:
    """Move the state file of the last session and its STOP file away (``--new-session``).

    ``stop`` marks the STOP file from before the start began. One that came later is meant for the
    session that is starting: it stays, and ends that session before its first bar.

    The STOP file goes last: if this ends in between, it still stops what starts next. A session
    that has not ended keeps both, so its stop is not taken from it."""
    stamp = _iso(datetime.now(UTC)).replace(":", "")
    if db.exists():
        check_state(db)
        with closing(_open(db)) as conn:
            try:
                _single_file(conn, CLOSE_SECONDS)
                _begin(conn, CLOSE_SECONDS)
            except (sqlite3.OperationalError, PaperError) as exc:
                raise PaperError(
                    f"another program still has {db} open, for example a paper session that has "
                    "not ended. Stop it with `vth paper stop`, wait until it has ended, then "
                    "start again. Nothing was archived."
                ) from exc
            conn.rollback()
        db.rename(db.with_name(f"{db.stem}.{stamp}.old"))
    if stop is not None and _stop_mark(db) == stop:
        # Not *.old: those are read as state files.
        _stop_file(db).rename(db.with_name(f"{db.stem}.{stamp}.STOP"))


def set_control(
    db: Path, state: str, flatten: bool = False, clear_breaker: bool = False, by: str = "cli"
) -> dict[str, Any]:
    """Tell the running loop what to do: the answer is its status.

    A stop writes the STOP file first, then the control row. If the row cannot be written the
    answer has a ``warning`` that says so: the STOP file ends the session without it. A flatten that
    needs the open of a later bar says that in the ``warning`` too.
    """
    if state not in ("running", "paused", "stopped"):
        raise ConfigError("state must be running, paused or stopped.")
    if not db.exists():
        raise PaperError(f"there is no paper state at {db}. Start a session first.")
    if state == "stopped":
        return _stop(db, flatten, by)
    with connect(db) as conn:
        _begin(conn)
        _write_control(conn, state, flatten, clear_breaker, by)
        # Under the lock, so that a session sees both changes or none; back if the row fails.
        stop_file, kept = _stop_file(db), None
        if stop_file.exists():
            kept = stop_file.read_bytes()
            stop_file.unlink()
        try:
            conn.commit()
        except sqlite3.Error:
            if kept is not None:
                stop_file.write_bytes(kept)
            raise
    return _answer(status(db))


def _write_control(
    conn: sqlite3.Connection, state: str, flatten: bool, clear_breaker: bool, by: str
) -> None:
    conn.execute(
        "UPDATE control SET state = ?, flatten_on_stop = ?, clear_breaker = ?, updated_at = ?,"
        " updated_by = ? WHERE id = 1",
        (state, int(flatten), int(clear_breaker), _iso(datetime.now(UTC)), by),
    )
    _log_event(conn, f"CONTROL_{state.upper()}", {"flatten": flatten, "by": by})


def _stop(db: Path, flatten: bool, by: str) -> dict[str, Any]:
    with suppress(sqlite3.OperationalError):  # too busy to be asked what it is
        check_state(db, timeout=0)
    no_file: OSError | None = None
    warning: str | None = None
    try:
        _write_stop_file(db, flatten)
    except OSError as exc:
        no_file = exc
    try:
        with connect(db, STOP_SECONDS) as conn:
            _begin(conn, STOP_SECONDS)
            _write_control(conn, "stopped", flatten, False, by)
    except (sqlite3.Error, PaperError) as exc:
        if no_file is not None:
            raise PaperError(
                f"the session was not told to stop: the STOP file cannot be written ({no_file}), "
                f"nor the state file ({exc})."
            ) from exc
        warning = (
            f"The control row was not written ({exc}). The STOP file beside the state file ends "
            "the session without it."
        )
    else:
        if no_file is not None:
            warning = (
                f"The STOP file was not written ({no_file}). The control row ends the session "
                "without it."
            )
    try:
        shown = status(db, STOP_SECONDS)
        if flatten and (shown["positions"] or _ordered(db)):
            warning = _FLATTEN_WAITS if warning is None else f"{warning} {_FLATTEN_WAITS}"
    except (sqlite3.Error, PaperError):
        shown = _no_status(check_stop_file(db))
    answer = {**_answer(shown), "control_state": "stopped", "flatten_on_stop": flatten}
    return answer if warning is None else {**answer, "warning": warning}


def _ordered(db: Path) -> bool:
    """True when the last bar decided to hold something: its orders fill at the next open."""
    with connect(db, STOP_SECONDS) as conn:
        found = conn.execute(
            "SELECT 1 FROM decisions WHERE target_weight != 0"
            " AND datetime = (SELECT MAX(datetime) FROM equity) LIMIT 1"
        ).fetchone()
    return found is not None


def _answer(shown: dict[str, Any]) -> dict[str, Any]:
    """The answer of a control command: ``status`` without the figures only that command shows."""
    return {k: v for k, v in shown.items() if k not in ("metrics", "members", "residual")}


def _no_status(stop_file: bool) -> dict[str, Any]:
    """The shape of :func:`status` when the state file cannot be read."""
    unknown = ("last_bar", "equity", "cash", "drawdown")
    return {
        "session": None,
        "control_state": None,
        "flatten_on_stop": False,
        "stop_file": stop_file,
        **dict.fromkeys(unknown),
        "positions": [],
        "counts": {"bars": 0, "fills": 0, "decisions": 0},
        "events": [],
    }


def status(db: Path, timeout: float = WAIT_SECONDS) -> dict[str, Any]:
    """The session, its control state, equity, metrics line, positions and latest events.

    ``metrics`` is None until the session has traded its first bar. A session of a strategy
    version names it in ``session.strategy`` and has its ``members`` and ``residual``; a session
    of an alpha has ``None``, ``[]`` and ``None``.
    """
    if not db.exists():
        raise PaperError(f"there is no paper state at {db}. Start a session first.")
    with connect(db, timeout) as conn:
        session = conn.execute("SELECT * FROM sessions ORDER BY started_at DESC LIMIT 1").fetchone()
        control = conn.execute("SELECT * FROM control WHERE id = 1").fetchone()
        last = conn.execute("SELECT * FROM equity ORDER BY datetime DESC LIMIT 1").fetchone()
        account = conn.execute("SELECT json FROM account WHERE id = 1").fetchone()
        events = conn.execute(
            "SELECT at, code, details FROM events ORDER BY id DESC LIMIT 10"
        ).fetchall()
        counts = {
            "bars": conn.execute("SELECT COUNT(*) FROM bars").fetchone()[0],
            "fills": conn.execute("SELECT COUNT(*) FROM fills").fetchone()[0],
            "decisions": conn.execute("SELECT COUNT(DISTINCT datetime) FROM decisions").fetchone()[
                0
            ],
        }
        snapshot = json.loads(account["json"]) if account else {}
        positions = [
            {
                "symbol": s,
                "qty": p["qty"],
                "avg_price": p["avg_price"],
                "market_value": p["qty"] * snapshot.get("last_prices", {}).get(s, p["avg_price"]),
            }
            for s, p in (snapshot.get("positions") or {}).items()
        ]
        shown = dict(session) if session else None
        members, residual = _version_figures(shown, snapshot)
        return {
            "session": shown,
            "control_state": control["state"],
            "flatten_on_stop": bool(control["flatten_on_stop"]),
            "stop_file": db.with_name("STOP").exists(),
            "last_bar": last["datetime"] if last else None,
            "equity": last["equity"] if last else None,
            "cash": last["cash"] if last else None,
            "drawdown": last["drawdown"] if last else None,
            "metrics": snapshot.get("metrics"),
            "members": members,
            "residual": residual,
            "positions": positions,
            "counts": counts,
            "events": [
                {"at": e["at"], "code": e["code"], "details": json.loads(e["details"])}
                for e in events
            ],
        }


def _version_figures(
    session: dict[str, Any] | None, snapshot: dict[str, Any]
) -> tuple[list[dict[str, Any]], float | None]:
    """The ``members`` and ``residual`` of a session; its stored version columns become
    ``session.strategy``."""
    if session is None:
        return [], None
    name, number = session.pop("strategy"), session.pop("version")
    weights = session.pop("members")
    session["strategy"] = None if name is None else {"name": name, "version": number}
    if name is None:
        return [], None
    from vector_trading.services import strategy_run

    total_return = (snapshot.get("metrics") or {}).get("total_return")
    return strategy_run.rows(json.loads(weights), snapshot.get("contributions"), total_return)


def version_sessions(db: Path) -> list[dict[str, Any]]:
    """The session of ``db`` when it runs a strategy version, as ``strategies list`` and
    ``show`` name it."""
    if not db.exists():
        return []
    with connect(db) as conn:
        session = conn.execute("SELECT * FROM sessions ORDER BY started_at DESC LIMIT 1").fetchone()
        control = conn.execute("SELECT state FROM control WHERE id = 1").fetchone()
    if session is None or session["strategy"] is None:
        return []
    return [
        {
            "strategy": session["strategy"],
            "version": session["version"],
            "session": session["id"],
            "since": session["started_at"],
            "state": control["state"],
        }
    ]


def read_table(db: Path, name: str, limit: int = 200) -> dict[str, list[Any]]:
    """The latest rows of ``equity``, ``fills`` or ``decisions`` as column lists."""
    if name not in ("equity", "fills", "decisions", "events"):
        raise ConfigError("table must be equity, fills, decisions or events.")
    with connect(db) as conn:
        rows = conn.execute(
            f"SELECT * FROM {name} ORDER BY rowid DESC LIMIT ?",  # noqa: S608 (name is checked above)
            (max(1, min(limit, 5000)),),
        ).fetchall()
    rows = rows[::-1]
    columns = rows[0].keys() if rows else []
    return {c: [r[c] for r in rows] for c in columns}
