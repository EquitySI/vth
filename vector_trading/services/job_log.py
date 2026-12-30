"""What ``vth jobs show`` adds to a job row (UX11-03): its log tail, its starts and its import.

One row per job in the ``job_log`` table of the main's ``jobs.sqlite3``, beside the registry and
the dispatch facts:

- ``log``: the last :data:`MAX_LINES` lines of the job, each ``{at, text, error}``. A worker keeps
  them with the job's result in its spool (``node_server``) and the main keeps them when it sees
  the job end; a job of the main reads them from its event file.
- ``starts`` and ``failed_starts``: a job the worker did not take (it did not answer, or ran
  another job) is started again, up to :data:`MAX_STARTS` starts (``dispatcher.submit``).
- ``result_sha256`` and ``imported_at``: the hash of the result the main checked and imported.

The table is made by ``CREATE TABLE IF NOT EXISTS`` like ``dispatch_facts``: opening an older
``jobs.sqlite3`` adds it and changes nothing else. A line holds what the job printed for a person;
it never holds a token, the job's arguments or its standard input.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError

MAX_LINES = 200
MAX_LINE_CHARS = 500
MAX_STARTS = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS job_log (
    job_id        TEXT PRIMARY KEY,
    starts        INTEGER NOT NULL DEFAULT 0,
    failed_starts INTEGER NOT NULL DEFAULT 0,
    start_error   TEXT,
    log           TEXT,
    result_sha256 TEXT,
    imported_at   TEXT
);
"""

#: The ``--kind`` words of ``jobs list`` (the job page's kinds) and the command each one is.
KINDS = {
    "backtest": "backtest",
    "optimize": "optimize",
    "data_download": "data download",
    "alpha_check": "check",
    "schedule": "bots command",
}

_FMT = "%Y-%m-%dT%H:%M:%SZ"
_lock = threading.Lock()


def stamp(value: datetime | None = None) -> str:
    return (value or datetime.now(UTC)).astimezone(UTC).strftime(_FMT)


def line(text: str, at: str, error: bool = False) -> dict[str, Any]:
    """One log line: its time, its words (cut to :data:`MAX_LINE_CHARS`) and whether it is an
    error."""
    return {"at": at, "text": text.rstrip()[:MAX_LINE_CHARS], "error": bool(error)}


def event_line(event: dict[str, Any], at: str, stage: str | None = None) -> dict[str, Any] | None:
    """The log line of one event of a job, or None: a notice, an error, a cancel, and a progress
    event whose stage differs from ``stage`` (the last one logged)."""
    name = event.get("event")
    if name == "notice":
        return line(str(event.get("message") or ""), at)
    if name in ("error", "cancelled"):
        error = event.get("error")
        said = error.get("message") if isinstance(error, dict) else None
        text = str(event.get("message") or said or name)
        return line(text, at, error=True)
    if name == "progress" and event.get("stage") and event.get("stage") != stage:
        label = str(event.get("label") or "").strip()
        return line(f"{event['stage']}{': ' + label if label else ''}", at)
    return None


def tail(lines: Iterable[Any]) -> list[dict[str, Any]]:
    """The last :data:`MAX_LINES` well-formed lines."""
    kept = [
        line(str(x.get("text") or ""), str(x.get("at") or ""), bool(x.get("error")))
        for x in lines
        if isinstance(x, dict)
    ]
    return kept[-MAX_LINES:]


def events_log(path: Path, at: str) -> list[dict[str, Any]]:
    """The log of a job of the main, from its event file (``JobRegistry.event_path``); its
    events carry no time, so each line has ``at`` (the job's own time)."""
    if not path.is_file():
        return []
    found: list[dict[str, Any]] = []
    stage: str | None = None
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        made = event_line(event, at, stage)
        if made is not None:
            found.append(made)
            if event.get("event") == "progress":
                stage = str(event.get("stage"))
    return found[-MAX_LINES:]


class JobLog:
    """The ``job_log`` table of one home's ``jobs.sqlite3``."""

    def __init__(self, data_dir: Path, clock: Callable[[], datetime] | None = None) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "jobs.sqlite3"
        self._clock = clock or (lambda: datetime.now(UTC))
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """A connection for one piece of work, as in ``JobRegistry``: closed at its end."""
        with contextlib.closing(sqlite3.connect(str(self.path), timeout=5.0)) as conn:
            conn.row_factory = sqlite3.Row
            with conn:
                yield conn

    def _write(self, job_id: str, sql: str, args: tuple[Any, ...]) -> None:
        with _lock, self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO job_log (job_id) VALUES (?)", (job_id,))
            conn.execute(f"UPDATE job_log SET {sql} WHERE job_id = ?", (*args, job_id))  # noqa: S608 - fixed text

    def started(self, job_id: str) -> None:
        """One more start was sent to the worker."""
        self._write(job_id, "starts = starts + 1", ())

    def start_failed(self, job_id: str, code: str, message: str) -> None:
        """The last start did not take; why, in a few words."""
        error = json.dumps({"code": code, "message": message[:MAX_LINE_CHARS], "at": self.now()})
        self._write(job_id, "failed_starts = failed_starts + 1, start_error = ?", (error,))

    def keep(self, job_id: str, lines: Any) -> None:
        """Keep the job's log tail as its worker sent it."""
        if isinstance(lines, list):
            self._write(job_id, "log = ?", (json.dumps(tail(lines)),))

    def imported(self, job_id: str, sha256: str | None) -> None:
        """The result with hash ``sha256`` is in the main's store now."""
        self._write(job_id, "result_sha256 = ?, imported_at = ?", (sha256, self.now()))

    def now(self) -> str:
        return stamp(self._clock())

    def many(self, job_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        ids = list(dict.fromkeys(job_ids))
        found: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), 500):
            part = ids[start : start + 500]
            marks = ",".join("?" * len(part))
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT * FROM job_log WHERE job_id IN ({marks})",  # noqa: S608 - only ? marks
                    part,
                ).fetchall()
            found.update({str(r["job_id"]): dict(r) for r in rows})
        return found

    def log(self, job_id: str) -> list[dict[str, Any]]:
        row = self.many([job_id]).get(job_id) or {}
        kept = json.loads(row["log"]) if isinstance(row.get("log"), str) else []
        return tail(kept)


def facts(job: dict[str, Any], row: dict[str, Any] | None) -> dict[str, Any]:
    """The fields ``jobs list`` and ``jobs show`` add to a job: its starts and its import."""
    row = row or {}
    started = 1 if job.get("started") else 0
    error = json.loads(row["start_error"]) if isinstance(row.get("start_error"), str) else None
    return {
        "starts": int(row.get("starts") or started),
        "failed_starts": int(row.get("failed_starts") or 0),
        "start_error": error,
        "result_sha256": row.get("result_sha256"),
        "imported_at": row.get("imported_at"),
    }


def kind_command(kind: str) -> str:
    """The command of a ``--kind`` word; the command itself is taken too."""
    if kind in KINDS:
        return KINDS[kind]
    if kind in KINDS.values():
        return kind
    raise ConfigError(f"--kind must be one of {', '.join(KINDS)}")


def list_jobs(
    registry: Any,
    *,
    state: str | None = None,
    command: str | None = None,
    worker: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """``registry.list_jobs`` with a worker too: a node id, or ``main`` for the jobs that ran
    here."""
    if worker is None:
        found: list[dict[str, Any]] = registry.list_jobs(state, command, limit)
        return found
    from vector_trading.services.job_registry import STATES

    where = ["worker_id IS NULL" if worker == "main" else "worker_id = ?"]
    args: list[Any] = [] if worker == "main" else [worker]
    if state is not None:
        if state not in STATES:
            raise ConfigError(f"--state must be one of {', '.join(STATES)}")
        where.append("state = ?")
        args.append(state)
    if command is not None:
        where.append("command = ?")
        args.append(command)
    sql = (
        f"SELECT * FROM jobs WHERE {' AND '.join(where)} ORDER BY created DESC, rowid DESC LIMIT ?"  # noqa: S608 - fixed text, ? marks
    )
    with registry._lock, registry._connect() as conn:
        rows = conn.execute(sql, (*args, limit)).fetchall()
    return [registry._view(dict(r)) for r in rows]


__all__ = [
    "KINDS",
    "MAX_LINES",
    "MAX_STARTS",
    "JobLog",
    "event_line",
    "events_log",
    "facts",
    "kind_command",
    "line",
    "list_jobs",
    "stamp",
    "tail",
]
