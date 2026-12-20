"""Paper trading: the alpha runs bar by bar against the simulated account (Spec 15).

One loop (:func:`run_paper`) feeds closed bars to the alpha, turns its weights into target
positions with the same ``Simulator::step`` that the backtest repeats (D-42), and records
everything in one SQLite file. The file is also the control channel: ``pause``, ``resume`` and
``stop`` write a row that the loop reads (no network port, D-17).

A session of a saved strategy version (Spec 40 section 10.1) is the same loop with the members'
netted target in place of the alpha's weights; it also keeps each member's weighted target.

Restart works by replay: the file keeps every processed bar and every decision, so a new
process steps a fresh simulator through them (no alpha calls) and arrives at the same account,
risk state and order ids. A bar that was already processed is never decided twice.

The one-shot signal path (:func:`signal_bar`) is the same alpha and ``Simulator.step`` call for a
single bar; ``vth signal`` and ``vth live run`` both use it.
"""

from __future__ import annotations

import json
import sqlite3
import time as _time
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from vector_trading import _core
from vector_trading.cli import metrics_line
from vector_trading.errors import CancelledError, ConfigError, PaperError
from vector_trading.host import evaluate
from vector_trading.services import alerts as alerts_service
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services import paper_gate, paper_history
from vector_trading.services import profiles as profile_service
from vector_trading.services.settings import Settings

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


def _open(path: Path) -> sqlite3.Connection:
    try:
        return sqlite3.connect(path, timeout=30)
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


def check_state(path: Path) -> None:
    """Raise :class:`PaperError` unless ``path`` is a paper state file or has no tables."""
    with closing(_open(path)) as conn:
        _require_state(conn, path)


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    """A connection with the schema in place; it commits on success. A file that is not paper
    state is refused before anything is written to it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(_open(path)) as conn:
        _require_state(conn, path)
        conn.row_factory = sqlite3.Row
        conn.executescript(SCHEMA)
        have = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
        for name, kind in ADDED_COLUMNS:
            if name not in have:
                conn.execute(f"ALTER TABLE sessions ADD COLUMN {name} {kind}")
        conn.execute(
            "INSERT OR IGNORE INTO control (id, state, flatten_on_stop, clear_breaker, updated_at,"
            " updated_by) VALUES (1, 'running', 0, 0, ?, 'init')",
            (_iso(datetime.now(UTC)),),
        )
        conn.commit()
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise


# -- feeds ----------------------------------------------------------------------------------------


@dataclass
class Batch:
    """The closed bars of one bar time."""

    time: datetime
    rows: list[tuple[str, float, float, float, float, float]]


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
        while True:
            cancel.check()
            fresh = [b for b in self._batches() if b.time not in self.seen]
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
            self.sleep(self.poll)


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
) -> SignalBar:
    """Targets and order intents for one closed bar; shared by ``signal`` and ``live run``.

    ``holdings`` maps a symbol to ``(signed qty, average price or None)``; a missing price is the
    bar's close. ``bar`` defaults to the newest bar and must name an existing bar end. The order
    limits are the Rust ``Simulator`` checks: ``vth signal`` passes neither and is unchanged,
    ``vth live run`` passes both.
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
    panel = data_service.load_panel(settings, dataset_id, profile=market)
    latest = panel.end
    if latest is None:
        raise ConfigError(f"dataset '{dataset_id}' has no bars.")
    if bar is not None:
        if bar.tzinfo is None:
            bar = bar.replace(tzinfo=UTC)
        bar = bar.astimezone(UTC)
        if bar > latest:
            raise ConfigError(
                f"bar {_iso(bar)} is after the newest bar {_iso(latest)} of '{dataset_id}'."
            )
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
    db_path = opts.db or default_db(settings)
    config = _core.BacktestConfig.from_dict(opts.config or {})
    risk = _core.RiskConfig.from_dict(opts.risk or {})
    info = data_service.dataset_info(settings, opts.dataset)
    interval = info.get("interval") or "1d"
    interval_s = int(_core.panel_seconds(interval)) if interval else 86_400

    if opts.new_session and db_path.exists():
        check_state(db_path)
        archive = db_path.with_name(
            f"{db_path.stem}.{_iso(datetime.now(UTC)).replace(':', '')}.old"
        )
        db_path.rename(archive)

    with connect(db_path) as conn:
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

        for old in feed.history():
            _remember(conn, buffer, old, opts.buffer_bars, store=_iso(old.time) not in processed)
        conn.commit()

        min_bars = opts.min_bars or int(getattr(spec, "lookback", None) or 0) + 2
        errors_in_row = 0
        bars_done = 0
        stopping = False
        for batch in feed.batches(cancel):
            cancel.check()
            stamp = _iso(batch.time)
            if stamp in processed or stamp <= last_seen:
                continue  # already traded, or not newer than a bar already taken
            last_seen = stamp
            _remember(conn, buffer, batch, opts.buffer_bars)
            closes = {row[0]: row[4] for row in batch.rows}
            if tally is not None:
                tally.settle(closes)
            if check_stop_file(db_path):
                conn.execute(
                    "UPDATE control SET state='stopped', updated_by='STOP file', updated_at=? "
                    "WHERE id = 1",
                    (_iso(clock()),),
                )
            control = conn.execute("SELECT * FROM control WHERE id = 1").fetchone()
            if control["clear_breaker"]:
                sim.clear_halt()
                conn.execute("UPDATE control SET clear_breaker = 0 WHERE id = 1")
                _log_event(conn, "BREAKER_CLEARED", {})
            if control["state"] == "stopped" and not control["flatten_on_stop"]:
                _log_event(conn, "STOPPED", {"flatten": False})
                break
            if len(buffer) < min_bars:
                conn.commit()
                continue
            if control["state"] == "paused":
                conn.commit()
                continue
            flatten = control["state"] == "stopped" and bool(control["flatten_on_stop"])
            stale = opts.realtime and clock() - batch.time > timedelta(seconds=2 * interval_s)
            weights: dict[str, float] = {}
            targets: dict[str, dict[str, float]] = {}
            if flatten or stale:
                if stale:
                    _log_event(conn, "STALE_BAR", {"datetime": stamp}, stamp)
                    say("notice", {"message": f"stale bar {stamp}: no orders"})
            else:
                try:
                    if version_run:
                        panel = data_service.to_panel(_buffer_frame(buffer), interval, profile)
                        targets = version_run.targets(panel, batch.time)
                        weights = version_run.net(targets)
                    else:
                        weights = _alpha_weights(
                            spec, buffer, batch.time, opts.params, interval, profile
                        )
                    errors_in_row = 0
                except Exception as exc:
                    errors_in_row += 1
                    _log_event(conn, "ALPHA_ERROR", {"error": str(exc), "datetime": stamp}, stamp)
                    say("error", {"code": "ALPHA_ERROR", "message": str(exc), "datetime": stamp})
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
                    if errors_in_row >= MAX_ALPHA_ERRORS:
                        alerts_service.paper_paused(
                            alerts,
                            session=session_id,
                            alpha=opts.alpha,
                            errors=MAX_ALPHA_ERRORS,
                            last_error=str(exc),
                        )
                    continue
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
            conn.commit()
            say(
                "bar",
                {
                    "datetime": stamp,
                    "equity": out["equity"]["equity"],
                    "trades": len(out["trades"]),
                    "events": out["events"],
                },
            )
            if flatten and not account["positions"] and not sim.pending():
                _log_event(conn, "STOPPED", {"flatten": True})
                stopping = True
                break
        final = sim.account()
        control = conn.execute("SELECT state, updated_by FROM control WHERE id = 1").fetchone()
        state, session.stopped_by = control["state"], control["updated_by"]
        return {
            "session": session_id,
            "db": str(db_path),
            "bars_processed": bars_done,
            "restarted": restarted,
            "stopped": stopping or state == "stopped",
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
    for r in conn.execute("SELECT datetime, symbol, close FROM bars"):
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
    conn: sqlite3.Connection,
    buffer: dict[datetime, list[tuple[str, float, float, float, float, float]]],
    batch: Batch,
    cap: int,
    store: bool = True,
) -> None:
    buffer[batch.time] = batch.rows
    while len(buffer) > cap:
        buffer.pop(min(buffer))
    if store:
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


def set_control(
    db: Path, state: str, flatten: bool = False, clear_breaker: bool = False, by: str = "cli"
) -> dict[str, Any]:
    """Write the control row that the running loop reads."""
    if state not in ("running", "paused", "stopped"):
        raise ConfigError("state must be running, paused or stopped.")
    if not db.exists():
        raise PaperError(f"there is no paper state at {db}. Start a session first.")
    with connect(db) as conn:
        conn.execute(
            "UPDATE control SET state = ?, flatten_on_stop = ?, clear_breaker = ?, updated_at = ?,"
            " updated_by = ? WHERE id = 1",
            (state, int(flatten), int(clear_breaker), _iso(datetime.now(UTC)), by),
        )
        _log_event(conn, f"CONTROL_{state.upper()}", {"flatten": flatten, "by": by})
    stop_file = db.with_name("STOP")
    if state == "stopped":
        stop_file.write_text("stop\n")
    elif stop_file.exists():
        stop_file.unlink()
    answer = status(db)
    for shown_by_status_only in ("metrics", "members", "residual"):
        del answer[shown_by_status_only]
    return answer


def status(db: Path) -> dict[str, Any]:
    """The session, its control state, equity, metrics line, positions and latest events.

    ``metrics`` is None until the session has traded its first bar. A session of a strategy
    version names it in ``session.strategy`` and has its ``members`` and ``residual``; a session
    of an alpha has ``None``, ``[]`` and ``None``.
    """
    if not db.exists():
        raise PaperError(f"there is no paper state at {db}. Start a session first.")
    with connect(db) as conn:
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


def check_stop_file(db: Path) -> bool:
    """True when the STOP file next to the state database exists."""
    return db.with_name("STOP").exists()
