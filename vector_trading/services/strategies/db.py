"""The tables of Spec 40 section 9.2 as this package reads and inserts them."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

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
        "SELECT action, strategy, version, effective_from, preview_id, gates_json, by, at "
        "FROM account_assignments WHERE account = ? ORDER BY seq DESC LIMIT ?",
        (account, limit),
    ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["gates"] = json.loads(item.pop("gates_json"))
        out.append(item)
    return out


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
