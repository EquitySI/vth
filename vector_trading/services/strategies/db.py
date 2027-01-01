"""The tables of Spec 40 section 9.2 as this package reads and inserts them."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from typing import Any

from vector_trading.errors import StoreError
from vector_trading.services import alpha_sources
from vector_trading.services.settings import Settings
from vector_trading.services.strategies.errors import StrategyNotFound


def now() -> datetime:
    return datetime.now(UTC)


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(alpha_sources.TIME_FORMAT)


@contextmanager
def connect(settings: Settings) -> Iterator[sqlite3.Connection]:
    with alpha_sources.connect(settings.db_path) as conn:
        conn.row_factory = sqlite3.Row
        yield conn


def source(conn: sqlite3.Connection, source_hash: str) -> dict[str, str] | None:
    row = conn.execute(
        "SELECT source, first_saved, name FROM alpha_sources WHERE source_hash = ?",
        (source_hash,),
    ).fetchone()
    return None if row is None else dict(row)


def variants(conn: sqlite3.Connection, dataset: str, candidates: set[str]) -> int:
    """The earlier fits on ``dataset`` with a candidate in common."""
    rows = conn.execute(
        "SELECT request_json FROM runs WHERE kind = 'strategy_fit' AND dataset = ? "
        "AND state = 'succeeded'",
        (dataset,),
    ).fetchall()
    count = 0
    for row in rows:
        request = json.loads(row["request_json"])
        if request.get("until") or request.get("reproduce_of"):
            continue
        names = {c["alpha"] for c in request.get("candidates", [])}
        if names & candidates:
            count += 1
    return count


def looks_at(conn: sqlite3.Connection, dataset: str, first: str, last: str) -> int:
    """The looks at a holdout of ``dataset`` that overlaps the days ``first`` to ``last``."""
    row = conn.execute(
        "SELECT COUNT(*) FROM strategy_looks "
        "WHERE dataset = ? AND first_day <= ? AND last_day >= ?",
        (dataset, last, first),
    ).fetchone()
    return int(row[0])


def add_look(
    conn: sqlite3.Connection,
    fit_run: str,
    look_run: str,
    dataset: str,
    first: str,
    last: str,
    by: str,
    at: str,
) -> None:
    conn.execute(
        "INSERT INTO strategy_looks (fit_run, look_run, dataset, first_day, last_day, by, at) "
        "VALUES (?,?,?,?,?,?,?)",
        (fit_run, look_run, dataset, first, last, by, at),
    )


def looks_of(conn: sqlite3.Connection, fit_run: str) -> list[dict[str, str]]:
    rows = conn.execute(
        "SELECT look_run AS run, by, at FROM strategy_looks WHERE fit_run = ? ORDER BY seq",
        (fit_run,),
    ).fetchall()
    return [dict(row) for row in rows]


def names(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    rows = conn.execute("SELECT name, created FROM strategies ORDER BY name").fetchall()
    return [(row["name"], row["created"]) for row in rows]


def versions(conn: sqlite3.Connection, name: str) -> list[dict[str, Any]]:
    """Every version row of a strategy, newest first; ``StrategyNotFound`` for an unknown
    name."""
    rows = conn.execute(
        "SELECT * FROM strategy_versions WHERE strategy = ? ORDER BY version DESC", (name,)
    ).fetchall()
    if not rows:
        raise StrategyNotFound(f"Strategy '{name}' does not exist.")
    return [{**dict(row), "pins": json.loads(row["pins_json"])} for row in rows]


def version(conn: sqlite3.Connection, name: str, number: int | None) -> dict[str, Any]:
    """One version row, the newest when ``number`` is ``None``."""
    found = versions(conn, name)
    if number is None:
        return found[0]
    for row in found:
        if row["version"] == number:
            return row
    raise StrategyNotFound(f"Strategy '{name}' has no version {number}.")


def add_version(
    conn: sqlite3.Connection,
    name: str,
    fit_run: str,
    refit_of: int | None,
    pins: dict[str, Any],
    note: str,
    by: str,
    at: str,
) -> int:
    """Insert the next version of ``name`` and return its number. The write lock is taken
    first, so two saves never give the same number."""
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("INSERT OR IGNORE INTO strategies (name, created) VALUES (?,?)", (name, at))
    newest = conn.execute(
        "SELECT COALESCE(MAX(version), 0) FROM strategy_versions WHERE strategy = ?", (name,)
    ).fetchone()[0]
    number = int(newest) + 1
    conn.execute(
        "INSERT INTO strategy_versions "
        "(strategy, version, created, created_by, note, fit_run, refit_of, pins_json) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (name, number, at, by, note, fit_run, refit_of, json.dumps(pins, sort_keys=True)),
    )
    return number


def assignments(conn: sqlite3.Connection, account: str, limit: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT action, strategy, version, run_mode, symbols_json, execution_profile_json, "
        "effective_from, preview_id, gates_json, by, at FROM account_assignments "
        "WHERE account = ? ORDER BY seq DESC LIMIT ?",
        (account, limit),
    ).fetchall()
    out = []
    for row in rows:
        item = _chosen(row)
        item["gates"] = json.loads(item.pop("gates_json"))
        out.append(item)
    return out


def _chosen(row: sqlite3.Row) -> dict[str, Any]:
    """An assignment with its ``run_mode``, ``symbols`` and ``execution_profile``. A file that no
    vth has upgraded yet has no column for them, and every row of it is from before the choice."""
    item = {"run_mode": None, **dict(row)}
    symbols = item.pop("symbols_json", None)
    item["symbols"] = None if symbols is None else json.loads(symbols)
    profile = item.pop("execution_profile_json", None)
    item["execution_profile"] = None if profile is None else json.loads(profile)
    return item


def assigned(conn: sqlite3.Connection, account: str, at: str) -> dict[str, Any]:
    """What ``account`` runs at the decision bar ``at`` (Spec 40 section 9.2): the ``active``
    row, the newest one whose ``effective_from`` is at or before ``at``; the ``pending`` row,
    the newest one after it, or ``None``; and ``current``, the newest row of all, which a roll
    back undoes. A row of an unassign has no strategy: the account runs none."""
    rows = conn.execute(
        "SELECT * FROM account_assignments WHERE account = ? ORDER BY seq", (account,)
    ).fetchall()
    keep: tuple[str, ...] = ("seq", "action", "strategy", "version", "effective_from", "run_mode")
    keep += ("symbols", "execution_profile")
    found = [{key: row[key] for key in keep} for row in map(_chosen, rows)]
    active = [row for row in found if row["effective_from"] <= at]
    pending = [row for row in found if row["effective_from"] > at]
    return {
        "active": dict(active[-1]) if active else None,
        "pending": dict(pending[-1]) if pending else None,
        "previous": found[-2] if len(found) > 1 else None,
        "current": found[-1] if found else None,
        "rows": found,
    }


def in_force(settings: Settings, account: str, at: datetime) -> dict[str, Any] | None:
    """The row of ``account`` in force at the decision bar ``at``, for the look right before an
    order leaves. It only reads: it takes no write lock and upgrades nothing, so a busy home does
    not hold up an order. An error is raised, never read as "no row"."""
    if not settings.db_path.exists():
        return None
    uri = f"{settings.db_path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
        conn.row_factory = sqlite3.Row
        table = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'account_assignments'"
        if conn.execute(table).fetchone() is None:
            return None
        found: dict[str, Any] | None = assigned(conn, account, stamp(at))["active"]
        return found


def chosen_profiles(settings: Settings, at: datetime) -> list[dict[str, Any]]:
    """``account``, ``strategy``, ``version`` and ``execution_profile`` of each assignment that may
    still decide an order and names a profile: the row in force at ``at`` and the one that waits for
    its bar. It only reads. ``StoreError`` when that cannot be read: never an empty answer."""
    if not settings.db_path.exists():
        return []
    try:
        uri = f"{settings.db_path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
            conn.row_factory = sqlite3.Row
            table = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?"
            if conn.execute(table, ("account_assignments",)).fetchone() is None:
                return []
            listed = conn.execute("SELECT DISTINCT account FROM account_assignments ORDER BY 1")
            found = []
            for (account,) in listed.fetchall():
                state = assigned(conn, account, stamp(at))
                for row in (state["active"], state["pending"]):
                    if row is not None and row["execution_profile"] is not None:
                        kept = {name: row[name] for name in ("strategy", "version")}
                        kept["execution_profile"] = row["execution_profile"]
                        found.append({"account": account, **kept})
            return found
    except sqlite3.Error as error:
        said = f"the assignments of the strategies cannot be read ({error}). Check the database."
        raise StoreError(said) from None


def add_assignment(
    conn: sqlite3.Connection,
    account: str,
    action: str,
    target: tuple[str, int] | None,
    effective_from: str,
    preview_id: str,
    gates: list[dict[str, Any]],
    by: str,
    at: str,
    *,
    run_mode: str | None = None,
    symbols: Sequence[str] | None = None,
    execution_profile: Mapping[str, str] | None = None,
) -> None:
    """Insert one change of an account. The table is inserts only: nothing is updated or
    deleted, so every earlier version stays available to roll back to. ``run_mode``, ``symbols``
    and ``execution_profile`` are what the person chose (``strategies.choice``), ``None`` without
    a choice."""
    name, number = target if target is not None else (None, None)
    kept = None if execution_profile is None else json.dumps(dict(execution_profile))
    conn.execute(
        "INSERT INTO account_assignments "
        "(account, action, strategy, version, effective_from, preview_id, gates_json, by, at, "
        "run_mode, symbols_json, execution_profile_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            account,
            action,
            name,
            number,
            effective_from,
            preview_id,
            json.dumps(gates, sort_keys=True),
            by,
            at,
            run_mode,
            None if symbols is None else json.dumps(list(symbols)),
            kept,
        ),
    )


def add_decision(
    conn: sqlite3.Connection,
    account: str,
    bar: str,
    dry_run: bool,
    ref: tuple[str, int],
    targets: dict[str, float],
    members: dict[str, dict[str, float]],
    orders: int,
    errors: int,
    at: str,
) -> None:
    """Keep one decision of a version on an account. ``matched`` stays ``NULL``: it is read
    against the version's backtest when a stage asks for it."""
    conn.execute(
        "INSERT OR REPLACE INTO strategy_decisions "
        "(account, bar, dry_run, strategy, version, targets_json, members_json, matched, "
        "orders, errors, at) VALUES (?,?,?,?,?,?,?,NULL,?,?,?)",
        (
            account,
            bar,
            int(dry_run),
            ref[0],
            ref[1],
            json.dumps(targets, sort_keys=True),
            json.dumps(members, sort_keys=True),
            orders,
            errors,
            at,
        ),
    )


def decisions_of(
    conn: sqlite3.Connection, account: str, ref: tuple[str, int], dry_run: bool | None = None
) -> list[dict[str, Any]]:
    """The decisions of a version on an account, oldest bar first."""
    query = (
        "SELECT bar, dry_run, targets_json, orders, errors, at FROM strategy_decisions "
        "WHERE account = ? AND strategy = ? AND version = ?"
    )
    args: list[Any] = [account, ref[0], ref[1]]
    if dry_run is not None:
        query += " AND dry_run = ?"
        args.append(int(dry_run))
    rows = conn.execute(query + " ORDER BY bar, dry_run", args).fetchall()
    return [{**dict(row), "targets": json.loads(row["targets_json"])} for row in rows]


def accounts_of(conn: sqlite3.Connection, name: str, at: str) -> list[dict[str, Any]]:
    """The accounts on any version of ``name``: the active one, and one that waits for its
    bar."""
    rows = conn.execute(
        "SELECT account, strategy, version, effective_from FROM account_assignments ORDER BY seq"
    ).fetchall()
    active: dict[str, sqlite3.Row] = {}
    pending: dict[str, sqlite3.Row] = {}
    for row in rows:
        if row["effective_from"] <= at:
            active[row["account"]] = row
            pending.pop(row["account"], None)
        else:
            pending[row["account"]] = row
    out = []
    for state, held in (("active", active), ("pending", pending)):
        for account, row in held.items():
            if row["strategy"] == name:
                out.append(
                    {
                        "account": account,
                        "environment": "SANDBOX" if "-sandbox:" in account else "LIVE",
                        "version": row["version"],
                        "state": state,
                        "since": row["effective_from"],
                    }
                )
    return sorted(out, key=lambda item: (item["account"], item["state"]))
