"""The evidence behind the gates of Spec 40 section 10.3: a reproduce on today's engine, the
paper, sandbox and shadow stages, and the looks at the holdout. Each function reads what the
home holds and answers ``(ok, words)``; none of them writes.

A refit inherits the paper stage, the sandbox stage and the holdout look of the version it
refits (section 10.3), so those three read the whole line: the version, the one it refits, and
so on back.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import vector_trading
from vector_trading.connectors.venues.split import SANDBOX_SUFFIX, SECOND_SANDBOX
from vector_trading.services import alpha_sources, paper, strategy_run
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import choice, db, decide, versions
from vector_trading.services.strategies.errors import StrategyGate

#: The gate numbers of section 12. A home may raise them, never lower them.
DEFAULTS: dict[str, float] = {
    "paper_days": 14,
    "paper_bars": 100,
    "sandbox_days": 7,
    "sandbox_fills": 10,
    "shadow_decisions": 5,
    "match_tolerance": 0.001,
}

Fills = Callable[[str], list[dict[str, Any]]]


def numbers(settings: Settings) -> dict[str, float]:
    """The gate numbers: the defaults, raised by ``strategies.gates`` of
    ``<home>/data/settings.json``. A number below its default, or one that is not a number, is
    ignored."""
    out = dict(DEFAULTS)
    try:
        raw = json.loads((settings.data_dir / "settings.json").read_bytes())
        asked = raw["strategies"]["gates"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return out
    if isinstance(asked, Mapping):
        for key, default in DEFAULTS.items():
            value = asked.get(key)
            if isinstance(value, int | float) and not isinstance(value, bool) and value >= default:
                out[key] = value
    return out


@dataclass
class Context:
    """What the evidence reads: the home, the gate numbers, the clock and the accounts."""

    settings: Settings
    now: datetime
    #: The redacted views of every account (``ConnectorService.accounts``).
    accounts: list[dict[str, Any]]
    #: The fills of an account, oldest first (its fill journal).
    fills: Fills
    gates: dict[str, float] = field(default_factory=dict)
    _runs: dict[str, strategy_run.VersionRun] = field(default_factory=dict)
    _targets: dict[str, dict[datetime, dict[str, float]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.gates = self.gates or numbers(self.settings)

    def backtest(self, ref: str) -> dict[datetime, dict[str, float]]:
        """The version's net target at every bar of its dataset, computed once."""
        if ref not in self._targets:
            run = self._runs[ref] = strategy_run.load(self.settings, ref)
            self._targets[ref] = decide.targets_by_bar(self.settings, run)
        return self._targets[ref]


def _time(text: str) -> datetime:
    return datetime.strptime(text, alpha_sources.TIME_FORMAT).replace(tzinfo=UTC)


def _stamp(moment: datetime) -> str:
    return db.stamp(moment)


def line(conn: sqlite3.Connection, name: str, number: int) -> list[int]:
    """The versions of ``name`` a refit inherits from: ``number``, then the version it refits,
    and so on back."""
    out = [number]
    while True:
        row = conn.execute(
            "SELECT refit_of FROM strategy_versions WHERE strategy = ? AND version = ?",
            (name, out[-1]),
        ).fetchone()
        if row is None or row["refit_of"] is None or row["refit_of"] in out:
            return out
        out.append(int(row["refit_of"]))


# -- reproducible ------------------------------------------------------------------------------


def reproducible(conn: sqlite3.Connection, ref: str) -> tuple[bool, str]:
    """A passed ``strategies reproduce`` of the version on today's engine version."""
    engine = vector_trading.__version__
    rows = conn.execute(
        "SELECT id, created, engine_version, request_json, metrics_json FROM runs "
        "WHERE kind = 'strategy_fit' AND state = 'succeeded' ORDER BY created DESC, rowid DESC"
    ).fetchall()
    seen: list[tuple[str, str, bool]] = []
    for row in rows:
        if json.loads(row["request_json"]).get("reproduce_of") != ref:
            continue
        passed = bool(json.loads(row["metrics_json"])["reproduced"]["ok"])
        if passed and row["engine_version"] == engine:
            return True, f"reproduced on engine {engine} by run {row['id']}, {row['created']}"
        seen.append((row["id"], row["engine_version"], passed))
    how = f"Run 'vth strategies reproduce {ref}' first."
    if not seen:
        return False, f"Reproducible: {ref} was never reproduced on engine {engine}. {how}"
    run_id, found, passed = seen[0]
    if not passed:
        return False, f"Reproducible: the newest reproduce of {ref} (run {run_id}) failed. {how}"
    return False, (
        f"Reproducible: {ref} was reproduced on engine {found} (run {run_id}), "
        f"and today's engine is {engine}. {how}"
    )


#: The metric blocks a paper start shows, in this order (Spec 40 section 10.3).
BLOCKS = ("out_of_sample", "in_sample", "equal_weight")


def before_paper(settings: Settings, ref: str) -> dict[str, Any]:
    """What a paper session of ``NAME@V`` shows before it starts (Spec 40 section 10.3): its
    ``reproducible`` gate, its out-of-sample, in-sample and equal-weight blocks and every
    warning. A version that is not reproducible on today's engine is refused."""
    name, number = versions.parse_ref(ref)
    with db.connect(settings) as conn:
        row = db.version(conn, name, number)
        ok, words = reproducible(conn, f"{name}@{number}")
    if not ok:
        raise StrategyGate(f"A gate fails: {words}", [("reproducible", words)])
    pins = row["pins"]
    metrics = pins["metrics"] or {}
    return {
        "strategy": {"name": name, "version": number},
        "reproducible": words,
        "metrics": {key: metrics[key] for key in BLOCKS if metrics.get(key) is not None},
        "warnings": list(pins["warnings"]),
    }


# -- stages ------------------------------------------------------------------------------------


def _days(first: datetime, last: datetime) -> int:
    """The calendar days from ``first`` to ``last``, both counted."""
    return (last.date() - first.date()).days + 1


def _archives(settings: Settings) -> list[Path]:
    """The state files of the paper sessions: the current one, then the archived ones that
    ``paper start --new-session`` set aside."""
    base = paper.default_db(settings)
    found = [base] if base.exists() else []
    return found + sorted(base.parent.glob(f"{base.stem}.*.old"))


def _paper_sessions(settings: Settings, name: str, number: int) -> list[dict[str, Any]]:
    """The paper sessions of ``name@number``: the bars each decided and its raw weights."""
    out: list[dict[str, Any]] = []
    for path in _archives(settings):
        try:
            with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)) as conn:
                conn.row_factory = sqlite3.Row
                sessions = conn.execute(
                    "SELECT id, started_at, feed FROM sessions WHERE strategy = ? AND version = ?",
                    (name, number),
                ).fetchall()
                for session in sessions:
                    bars = [
                        r[0]
                        for r in conn.execute(
                            "SELECT DISTINCT datetime FROM member_targets ORDER BY datetime"
                        )
                    ]
                    raw: dict[str, dict[str, float]] = {}
                    for r in conn.execute("SELECT datetime, symbol, raw_weight FROM decisions"):
                        raw.setdefault(r["datetime"], {})[r["symbol"]] = r["raw_weight"] or 0.0
                    out.append({**dict(session), "bars": bars, "raw": raw})
        except sqlite3.Error:
            continue  # a state file made before versions has no strategy column
    return out


def _compare(
    ctx: Context,
    ref: str,
    seen: Mapping[datetime, Mapping[str, float]],
    symbols: Iterable[str] | None = None,
) -> tuple[int, int]:
    """``(checked, matched)``: a decision is checked once the dataset holds its bar, and
    matches when every instrument's target is within ``match_tolerance`` of the version's
    backtest on that bar. With chosen ``symbols`` only their targets are compared."""
    held = ctx.backtest(ref)
    chosen = None if symbols is None else set(symbols)

    def of(targets: Mapping[str, float]) -> Mapping[str, float]:
        return targets if chosen is None else {s: w for s, w in targets.items() if s in chosen}

    tolerance = float(ctx.gates["match_tolerance"])
    checked = matched = 0
    for bar in sorted(seen):
        if bar not in held:
            continue
        checked += 1
        matched += decide.within(of(seen[bar]), of(held[bar]), tolerance)
    return checked, matched


def paper_progress(
    ctx: Context, conn: sqlite3.Connection, name: str, number: int, live: bool
) -> dict[str, Any]:
    """The paper stage on the line of ``name@number`` as numbers: a session of the version on a
    live feed for ``paper_days`` days (and for a live account ``paper_bars`` decided bars),
    every checked decision matching the version's backtest. The best session counts: ``ok``,
    ``words`` (the gate's evidence), ``days`` of ``need_days``, ``bars`` of ``need_bars``,
    ``checked`` and ``matched``, the ``problems`` that fail it whatever the counts, and the
    days each count was reached (``days_on``, ``bars_on``; ``None`` until it is)."""
    need_days, need_bars = int(ctx.gates["paper_days"]), int(ctx.gates["paper_bars"])
    best: dict[str, Any] | None = None
    for version in line(conn, name, number):
        ref = f"{name}@{version}"
        for session in _paper_sessions(ctx.settings, name, version):
            bars = [_time(text) for text in session["bars"]]
            days = _days(bars[0], bars[-1]) if bars else 0
            followed = str(session["feed"]).endswith(":follow")
            held = set(session["bars"])
            seen = {_time(t): r for t, r in session["raw"].items() if t in held}
            checked, matched = _compare(ctx, ref, seen) if bars else (0, 0)
            problems = []
            if not followed:
                problems.append("the session replays a dataset, not a live feed")
            if checked != matched:
                problems.append(f"{checked - matched} of {checked} checked decisions differ")
            enough = days >= need_days and (not live or len(bars) >= need_bars)
            ok = enough and not problems and checked > 0
            of = f"{days} of {need_days} days" + (
                f" and {len(bars)} of {need_bars} decided bars" if live else ""
            )
            words = (
                f"{days} days and {len(bars)} decided bars of {ref} on a live feed, "
                f"{matched} of {checked} checked decisions matched "
                f"(session {session['id']} of {ref})"
                if ok
                else f"Paper stage: {of}"
                + ("".join(f"; {p}" for p in problems))
                + f" (session {session['id']} of {ref})."
            )
            rank = (days, len(bars))
            if best is None or (ok, rank) > (best["ok"], best["rank"]):
                first = bars[0].date() if bars else None
                best = {
                    "ok": ok,
                    "words": words,
                    "rank": rank,
                    "days": days,
                    "need_days": need_days,
                    "bars": len(bars),
                    "need_bars": need_bars,
                    "checked": checked,
                    "matched": matched,
                    "problems": problems,
                    "days_on": (
                        (first + timedelta(days=need_days - 1)).isoformat()
                        if first is not None and days >= need_days
                        else None
                    ),
                    "bars_on": (
                        bars[need_bars - 1].date().isoformat() if len(bars) >= need_bars else None
                    ),
                }
    if best is None:
        return {
            "ok": False,
            "words": (
                f"Paper stage: no paper session of {name}@{number} on a live feed. "
                f"Start one with 'vth paper start --strategy {name}@{number}'."
            ),
            "days": 0,
            "need_days": need_days,
            "bars": 0,
            "need_bars": need_bars,
            "checked": 0,
            "matched": 0,
            "problems": ["no paper session on a live feed"],
            "days_on": None,
            "bars_on": None,
        }
    best.pop("rank")
    return best


def paper_stage(
    ctx: Context, conn: sqlite3.Connection, name: str, number: int, live: bool
) -> tuple[bool, str]:
    """The paper stage on the line of ``name@number`` (:func:`paper_progress`) as the gate
    reads it: ``(ok, words)``."""
    found = paper_progress(ctx, conn, name, number, live)
    return bool(found["ok"]), str(found["words"])


def _windows(
    rows: list[dict[str, Any]],
    versions: set[tuple[str, int]],
    now: datetime,
    symbols: Iterable[str] | None = None,
) -> list[tuple[datetime, datetime]]:
    """When one of ``versions`` was active on an account and sent its orders, up to ``now``: no time
    on paper, and none of a row that did not run all of ``symbols`` (LIV-R31)."""
    out = []
    for index, row in enumerate(rows):
        if (row["strategy"], row["version"]) not in versions:
            continue
        if not choice.covers(choice.Choice.of(row), symbols):
            continue
        start = _time(row["effective_from"])
        end = _time(rows[index + 1]["effective_from"]) if index + 1 < len(rows) else now
        if start < min(end, now):
            out.append((start, min(end, now)))
    return out


def _venue(connector: str) -> str:
    """The venue a sandbox connector is a test system of (Spec 34 sections 12.2 and 12.8):
    ``binance-sandbox`` and ``binance-demo`` are both of ``binance``."""
    return SECOND_SANDBOX.get(connector, connector.removesuffix(SANDBOX_SUFFIX))


def sandbox_progress(
    ctx: Context,
    conn: sqlite3.Connection,
    name: str,
    number: int,
    connector: str,
    symbols: Iterable[str] | None = None,
) -> dict[str, Any]:
    """The sandbox stage on the line of ``name@number`` as numbers: the version active on a
    sandbox account of the venue of ``connector`` for ``sandbox_days`` days, with
    ``sandbox_fills`` filled orders and no decision that ended in an error. The best account
    counts: ``ok``, ``words``, ``days`` of ``need_days``, ``fills`` of ``need_fills``,
    ``errors`` and the ``account``. Only the time that ran all of the chosen ``symbols`` counts."""
    need_days, need_fills = int(ctx.gates["sandbox_days"]), int(ctx.gates["sandbox_fills"])
    members = {(name, version) for version in line(conn, name, number)}
    sandbox = [
        view
        for view in ctx.accounts
        if view["environment"] == "SANDBOX" and _venue(str(view["connector"])) == connector
    ]
    best: dict[str, Any] | None = None
    for view in sorted(sandbox, key=lambda v: v["key"]):
        key = view["key"]
        rows = db.assigned(conn, key, _stamp(ctx.now))["rows"]
        windows = _windows(rows, members, ctx.now, symbols)
        if not windows:
            continue
        days = sum(int((end - start).total_seconds() // 86_400) for start, end in windows)
        fills = sum(
            1
            for fill in ctx.fills(key)
            if any(start <= _time(fill["at"]) < end for start, end in windows)
        )
        errors = 0
        for version in line(conn, name, number):
            for found in db.decisions_of(conn, key, (name, version), dry_run=False):
                at = _time(found["bar"])
                if any(start <= at < end for start, end in windows):
                    errors += found["errors"] > 0
        ok = days >= need_days and fills >= need_fills and errors == 0
        words = (
            f"{days} days and {fills} fills on {key}, no decision ended in an error"
            if ok
            else f"Sandbox stage: {days} of {need_days} days, {fills} of {need_fills} fills, "
            f"{errors} decisions that ended in an error on {key}."
        )
        if best is None or (ok, (days, fills)) > (best["ok"], (best["days"], best["fills"])):
            best = {
                "ok": ok,
                "words": words,
                "days": days,
                "need_days": need_days,
                "fills": fills,
                "need_fills": need_fills,
                "errors": errors,
                "account": key,
            }
    if best is None:
        return {
            "ok": False,
            "words": (
                f"Sandbox stage: {name}@{number} has not run on a sandbox account of "
                f"{connector}. Assign it to one first."
            ),
            "days": 0,
            "need_days": need_days,
            "fills": 0,
            "need_fills": need_fills,
            "errors": 0,
            "account": None,
        }
    return best


def sandbox_stage(
    ctx: Context,
    conn: sqlite3.Connection,
    name: str,
    number: int,
    connector: str,
    symbols: Iterable[str] | None = None,
) -> tuple[bool, str]:
    """The sandbox stage on the line of ``name@number`` (:func:`sandbox_progress`) as the gate
    reads it: ``(ok, words)``."""
    found = sandbox_progress(ctx, conn, name, number, connector, symbols)
    return bool(found["ok"]), str(found["words"])


def shadow_stage(
    ctx: Context,
    conn: sqlite3.Connection,
    account: str,
    name: str,
    number: int,
    symbols: Iterable[str] | None = None,
) -> tuple[bool, str]:
    """The shadow stage of a refit: ``shadow_decisions`` dry-run decisions of the refit on the
    account, every one matching its backtest, on the chosen ``symbols`` where there are some."""
    need = int(ctx.gates["shadow_decisions"])
    found = db.decisions_of(conn, account, (name, number), dry_run=True)
    seen = {_time(row["bar"]): row["targets"] for row in found}
    checked, matched = _compare(ctx, f"{name}@{number}", seen, symbols) if seen else (0, 0)
    ok = len(seen) >= need and checked == len(seen) and matched == checked
    if ok:
        return True, f"{matched} of {need} dry-run decisions matched on {account}"
    differ = (
        f"; {checked - matched} of {checked} differ from the backtest" if checked != matched else ""
    )
    return False, (
        f"Shadow stage: {len(seen)} of {need} dry-run decisions of {name}@{number} on "
        f"{account}{differ}. Run 'vth live run --connector {account} --strategy "
        f"{name}@{number} --dry-run' on each bar."
    )


def holdout_looked_at(conn: sqlite3.Connection, name: str, number: int) -> tuple[bool, str]:
    """At least one look at the holdout of the version, or of a version it refits."""
    runs = []
    for version in line(conn, name, number):
        row = conn.execute(
            "SELECT fit_run FROM strategy_versions WHERE strategy = ? AND version = ?",
            (name, version),
        ).fetchone()
        runs.append(row["fit_run"])
    looks = [look for fit in runs for look in db.looks_of(conn, fit)]
    if not looks:
        return False, (
            f"Holdout looked at: no look at the holdout of {name}@{number}. "
            f"Run 'vth strategies holdout {runs[0]}' once."
        )
    seen = " The holdout was seen more than once (holdout_seen)." if len(looks) > 1 else ""
    return True, f"{len(looks)} look at the holdout, newest by {looks[-1]['by']}.{seen}"
