"""The run store: one SQLite file (Spec 26 section 5.3). Series payloads are compressed JSON."""

from __future__ import annotations

import json
import sqlite3
import threading
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import StoreError

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    alpha TEXT,
    source_hash TEXT,
    dataset TEXT,
    dataset_fingerprint TEXT,
    profile TEXT,
    state TEXT NOT NULL,
    created TEXT NOT NULL,
    duration_ms INTEGER,
    request_json TEXT NOT NULL,
    metrics_json TEXT,
    diagnostics_json TEXT,
    events_json TEXT,
    error TEXT
);
CREATE INDEX IF NOT EXISTS runs_alpha ON runs(alpha);
CREATE INDEX IF NOT EXISTS runs_created ON runs(created DESC);
CREATE TABLE IF NOT EXISTS run_series (
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    payload BLOB NOT NULL,
    PRIMARY KEY (run_id, name)
);
"""

SORTABLE = {"created", "alpha", "duration_ms", "dataset", "profile"}


class Store:
    """Thread-safe access to the runs database."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._tx() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.executescript(SCHEMA)
            c.execute("UPDATE runs SET state='failed', error='interrupted' WHERE state='running'")

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except sqlite3.Error as exc:
                self._conn.rollback()
                raise StoreError(f"database error: {exc}. Check the database file.") from exc

    def create_run(self, run_id: str, kind: str, request: dict[str, Any], **facts: Any) -> None:
        with self._tx() as c:
            c.execute(
                "INSERT INTO runs (id, kind, alpha, source_hash, dataset, dataset_fingerprint, "
                "profile, state, created, request_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    kind,
                    facts.get("alpha"),
                    facts.get("source_hash"),
                    facts.get("dataset"),
                    facts.get("dataset_fingerprint"),
                    facts.get("profile"),
                    "running",
                    datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    json.dumps(request),
                ),
            )

    def finish_run(
        self,
        run_id: str,
        state: str,
        duration_ms: int,
        metrics: dict[str, Any] | None = None,
        diagnostics: dict[str, Any] | None = None,
        events: list[Any] | None = None,
        series: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        with self._tx() as c:
            c.execute(
                "UPDATE runs SET state=?, duration_ms=?, metrics_json=?, diagnostics_json=?, "
                "events_json=?, error=? WHERE id=?",
                (
                    state,
                    duration_ms,
                    json.dumps(metrics) if metrics is not None else None,
                    json.dumps(diagnostics) if diagnostics is not None else None,
                    json.dumps(events) if events is not None else None,
                    error,
                    run_id,
                ),
            )
            for name, payload in (series or {}).items():
                blob = zlib.compress(json.dumps(payload).encode("utf-8"), 6)
                c.execute(
                    "INSERT OR REPLACE INTO run_series (run_id, name, payload) VALUES (?,?,?)",
                    (run_id, name, blob),
                )

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        out = {
            k: row[k]
            for k in (
                "id",
                "kind",
                "alpha",
                "source_hash",
                "dataset",
                "profile",
                "state",
                "created",
                "duration_ms",
                "error",
                "dataset_fingerprint",
            )
        }
        out["request"] = json.loads(row["request_json"])
        for key in ("metrics", "diagnostics", "events"):
            raw = row[f"{key}_json"]
            out[key] = json.loads(raw) if raw else None
        return out

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._tx() as c:
            row = c.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return self._row(row) if row else None

    def list_runs(
        self,
        alpha: str | None = None,
        dataset: str | None = None,
        profile: str | None = None,
        kind: str | None = None,
        state: str | None = None,
        sort: str = "created",
        descending: bool = True,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[int, list[dict[str, Any]]]:
        where, args = [], []
        for column, value in (
            ("alpha", alpha),
            ("dataset", dataset),
            ("profile", profile),
            ("kind", kind),
            ("state", state),
        ):
            if value:
                where.append(f"{column}=?")
                args.append(value)
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        order = sort if sort in SORTABLE else "created"
        direction = "DESC" if descending else "ASC"
        with self._tx() as c:
            total = c.execute(
                f"SELECT COUNT(*) FROM runs{clause}",  # noqa: S608 - columns are a fixed whitelist
                args,
            ).fetchone()[0]
            rows = c.execute(
                f"SELECT * FROM runs{clause} ORDER BY {order} {direction} LIMIT ? OFFSET ?",  # noqa: S608
                [*args, page_size, (max(1, page) - 1) * page_size],
            ).fetchall()
        return total, [self._row(r) for r in rows]

    def backtest_summaries(self) -> list[dict[str, Any]]:
        """Every backtest of a registered alpha, newest first, without the heavy payloads."""
        with self._tx() as c:
            rows = c.execute(
                "SELECT id, alpha, dataset, profile, state, created, duration_ms, metrics_json "
                "FROM runs WHERE kind='backtest' AND alpha IS NOT NULL "
                "ORDER BY created DESC, rowid DESC"  # rowid: the order they were stored in
            ).fetchall()
        return [
            {
                **{k: r[k] for k in ("id", "alpha", "dataset", "profile", "state", "created")},
                "duration_ms": r["duration_ms"],
                "metrics": json.loads(r["metrics_json"]) if r["metrics_json"] else None,
            }
            for r in rows
        ]

    def get_series(self, run_id: str, name: str) -> Any | None:
        with self._tx() as c:
            row = c.execute(
                "SELECT payload FROM run_series WHERE run_id=? AND name=?", (run_id, name)
            ).fetchone()
        return json.loads(zlib.decompress(row["payload"])) if row else None

    def delete_run(self, run_id: str) -> bool:
        with self._tx() as c:
            return c.execute("DELETE FROM runs WHERE id=?", (run_id,)).rowcount > 0
