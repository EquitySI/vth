"""``research summary``: what the research did in a window of time (the Research summary page).

Every figure is counted from ``runs.created`` (indexed) and the strategy tables, so a number
here is the one ``runs list --since --until`` finds. Windowed metrics are not computed: an
alpha is shown with the metrics of its latest succeeded backtest inside the window, as that run
stored them. Nothing here writes or reads the network.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db

__all__ = ["STRATEGY_KINDS", "summary"]

#: Runs of a strategy (Spec 40): counted as runs, never as an alpha's.
STRATEGY_KINDS = ("strategy_fit", "strategy_holdout")
#: The states a run ends in, and the one it has while it works.
STATES = ("succeeded", "failed", "cancelled", "running")


def _where(since: str | None, until: str | None, column: str = "created") -> tuple[str, list[str]]:
    parts: list[str] = []
    args: list[str] = []
    if since is not None:
        parts.append(f"{column}>=?")
        args.append(since)
    if until is not None:
        parts.append(f"{column}<=?")
        args.append(until)
    return (" AND ".join(parts) or "1=1"), args


def _runs(conn: sqlite3.Connection, since: str | None, until: str | None) -> dict[str, Any]:
    clause, args = _where(since, until)
    total = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    by_state = {state: 0 for state in STATES}
    by_kind: dict[str, int] = {}
    window = 0
    rows = conn.execute(
        f"SELECT kind, state, COUNT(*) AS n FROM runs WHERE {clause} "  # noqa: S608 - fixed text
        "GROUP BY kind, state ORDER BY kind, state",
        args,
    ).fetchall()
    for row in rows:
        window += row["n"]
        by_state[row["state"]] = by_state.get(row["state"], 0) + row["n"]
        by_kind[row["kind"]] = by_kind.get(row["kind"], 0) + row["n"]
    return {"total": total, "in_window": window, "by_state": by_state, "by_kind": by_kind}


def _days(conn: sqlite3.Connection, since: str | None, until: str | None) -> list[dict[str, Any]]:
    clause, args = _where(since, until)
    rows = conn.execute(
        "SELECT substr(created, 1, 10) AS day, COUNT(*) AS n, "  # noqa: S608 - fixed text
        f"SUM(state = 'failed') AS failed FROM runs WHERE {clause} "
        "GROUP BY day ORDER BY day",
        args,
    ).fetchall()
    return [{"day": r["day"], "runs": r["n"], "failed": int(r["failed"] or 0)} for r in rows]


def _alphas(conn: sqlite3.Connection, since: str | None, until: str | None) -> list[dict[str, Any]]:
    clause, args = _where(since, until)
    kinds = ",".join("?" * len(STRATEGY_KINDS))
    counted = conn.execute(
        f"SELECT alpha, COUNT(*) AS n, SUM(state = 'failed') AS failed, MAX(created) AS last "  # noqa: S608
        f"FROM runs WHERE {clause} AND alpha IS NOT NULL AND kind NOT IN ({kinds}) "
        "GROUP BY alpha",
        [*args, *STRATEGY_KINDS],
    ).fetchall()
    latest = {
        row["alpha"]: row
        for row in conn.execute(
            "SELECT alpha, id, kind, state, created, dataset, profile, metrics_json FROM ("  # noqa: S608
            "SELECT *, ROW_NUMBER() OVER (PARTITION BY alpha ORDER BY created DESC, rowid DESC) "
            f"AS pick FROM runs WHERE {clause} AND alpha IS NOT NULL AND kind='backtest' "
            "AND state='succeeded') WHERE pick=1",
            args,
        ).fetchall()
    }
    items = []
    for row in counted:
        found = latest.get(row["alpha"])
        items.append(
            {
                "alpha": row["alpha"],
                "runs": row["n"],
                "failed": int(row["failed"] or 0),
                "last_run_at": row["last"],
                "latest": None
                if found is None
                else {
                    "id": found["id"],
                    "kind": found["kind"],
                    "state": found["state"],
                    "created": found["created"],
                    "dataset": found["dataset"],
                    "profile": found["profile"],
                    "metrics": json.loads(found["metrics_json"]) if found["metrics_json"] else None,
                },
            }
        )
    items.sort(key=lambda item: (item["last_run_at"] or "", item["alpha"]), reverse=True)
    return items


def _strategies(conn: sqlite3.Connection, since: str | None, until: str | None) -> dict[str, Any]:
    clause, args = _where(since, until)
    total = conn.execute("SELECT COUNT(*) FROM strategies").fetchone()[0]
    created = conn.execute(
        f"SELECT COUNT(*) FROM strategies WHERE {clause}",  # noqa: S608 - fixed text
        args,
    ).fetchone()[0]
    versions = conn.execute(
        f"SELECT COUNT(*) FROM strategy_versions WHERE {clause}",  # noqa: S608 - fixed text
        args,
    ).fetchone()[0]
    return {"total": total, "created": created, "versions": versions}


def _profiles(
    conn: sqlite3.Connection, since: str | None, until: str | None
) -> list[dict[str, Any]]:
    """Each profile in use: the runs of the window that used it and the strategies whose newest
    version pins it; most runs first."""
    clause, args = _where(since, until)
    runs = {
        row["profile"]: row["n"]
        for row in conn.execute(
            f"SELECT profile, COUNT(*) AS n FROM runs WHERE {clause} "  # noqa: S608 - fixed text
            "AND profile IS NOT NULL AND profile != '' GROUP BY profile",
            args,
        ).fetchall()
    }
    strategies: dict[str, int] = {}
    for row in conn.execute(
        "SELECT json_extract(v.pins_json, '$.profile.id') AS profile FROM strategy_versions v "
        "WHERE v.version = (SELECT MAX(version) FROM strategy_versions w "
        "WHERE w.strategy = v.strategy)"
    ).fetchall():
        if isinstance(row["profile"], str) and row["profile"]:
            strategies[row["profile"]] = strategies.get(row["profile"], 0) + 1
    rows = [
        {"id": name, "runs": runs.get(name, 0), "strategies": strategies.get(name, 0)}
        for name in set(runs) | set(strategies)
    ]
    return sorted(rows, key=lambda r: (-r["runs"], -r["strategies"], r["id"]))


def summary(settings: Settings, since: str | None, until: str | None) -> dict[str, Any]:
    """``vt.research.summary.v1``: the runs, alphas and strategies of the window.

    ``since`` and ``until`` are ``created`` texts (``YYYY-MM-DDTHH:MM:SSZ``, both included);
    None leaves that side open. ``alphas.items`` holds each alpha that ran inside the window,
    newest first, with its latest succeeded backtest there (``latest``, null when it has none).
    ``days`` holds each UTC day with a run, oldest first. ``profiles`` holds each profile a
    run of the window or a strategy's newest version uses.
    """
    with db.connect(settings) as conn:
        alphas = _alphas(conn, since, until)
        return {
            "since": since,
            "until": until,
            "runs": _runs(conn, since, until),
            "alphas": {"ran": len(alphas), "items": alphas},
            "strategies": _strategies(conn, since, until),
            "days": _days(conn, since, until),
            "profiles": _profiles(conn, since, until),
        }
