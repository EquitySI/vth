"""Where a run ran (``runs list`` and ``runs show``, ``ran_on``): the worker a main dispatched it
to, read from the job rows of ``jobs.sqlite3`` (the job's ``result_ref`` is the run id it
imported) and the worker's name from ``remote.sqlite3``.

The ``runs`` table has no such column: a run the main ran itself has no job row with a worker,
and gets no ``ran_on``. Both files are opened read-only and only when they exist, so a read
here never creates one.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from vector_trading.services.settings import Settings

__all__ = ["ran_on"]


def _read(path: Path, sql: str, args: list[str]) -> list[sqlite3.Row]:
    if not path.is_file():
        return []
    try:
        conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error:
        return []
    try:
        conn.row_factory = sqlite3.Row
        return conn.execute(sql, args).fetchall()
    except sqlite3.Error:
        return []  # an older file without the table or column: no worker ran a run
    finally:
        conn.close()


def ran_on(settings: Settings, run_ids: Iterable[str]) -> dict[str, dict[str, str]]:
    """Run id to ``{worker_id, name, job_id}`` for each run of ``run_ids`` a worker ran: the
    newest job that brought it back. A worker the main no longer holds is named by its id."""
    ids = sorted(set(run_ids))
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    jobs = _read(
        settings.data_dir / "jobs.sqlite3",
        "SELECT id, worker_id, result_ref FROM jobs "  # noqa: S608 - placeholders only
        f"WHERE worker_id IS NOT NULL AND state = 'succeeded' AND result_ref IN ({marks}) "
        "ORDER BY created, rowid",
        ids,
    )
    if not jobs:
        return {}
    workers = sorted({row["worker_id"] for row in jobs})
    names = {
        row["id"]: row["name"]
        for row in _read(
            settings.home / "remote" / "remote.sqlite3",
            f"SELECT id, name FROM nodes WHERE id IN ({','.join('?' * len(workers))})",  # noqa: S608 - placeholders only
            workers,
        )
    }
    out: dict[str, dict[str, Any]] = {}
    for row in jobs:  # oldest first: the newest job of a run is kept
        worker = row["worker_id"]
        out[row["result_ref"]] = {
            "worker_id": worker,
            "name": names.get(worker) or worker,
            "job_id": row["id"],
        }
    return out
