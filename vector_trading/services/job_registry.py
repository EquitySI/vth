"""The job registry of the main: one durable row per gateway job (Spec 28 section 3.1).

The rows live in ``<data>/jobs.sqlite3``, apart from ``vt.sqlite``: opening this file never marks
anything as interrupted. A running job carries its owner (process id and a random instance id) and
a heartbeat the owner writes every 10 s. A reader that finds a running row whose heartbeat is older
than the stale window and whose owner process is gone settles it as ``lost``; while the owner still
lives the row only shows ``health: unverifiable``. A job placed on a worker is never settled so:
the worker may still run it, and only its answer settles the job (``services/dispatch/recovery``).

A row of a remote call keeps the command path and never the argv, the standard input, the envelope
or the error message ([Spec 30](30_MOBILE_REMOTE.md) section 3.11). A local row keeps its standard
input only for a command ``jobs retry`` can run again: ``connectors add --fields-file -`` reads
secrets there.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import sqlite3
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError

JOB_ID_RE = re.compile(r"^jb_[0-9a-f]{12}$")
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
STATES = ("queued", "placed", "running", "succeeded", "failed", "lost", "cancelled")
TERMINAL = frozenset({"succeeded", "failed", "lost", "cancelled"})
#: Commands a person may retry: deterministic and with no effect on an account.
RETRYABLE = frozenset({"backtest", "compare", "check", "optimize", "data download"})
HEARTBEAT_SECONDS = 10.0
STALE_SECONDS = 30.0
MAX_KEPT_BYTES = 1 << 20
KEEP_JOBS = 2000
REMEMBERED = 64
PLACEMENT_MAIN = "main: gateway call"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id               TEXT PRIMARY KEY,
    request_id       TEXT,
    caller           TEXT NOT NULL,
    origin           TEXT NOT NULL CHECK (origin IN ('local', 'remote')),
    command          TEXT NOT NULL,
    argv             TEXT,
    stdin            TEXT,
    kind             TEXT NOT NULL CHECK (kind IN ('call', 'stream')),
    target           TEXT NOT NULL DEFAULT 'main',
    worker_id        TEXT,
    placement        TEXT NOT NULL,
    state            TEXT NOT NULL CHECK (state IN
                       ('queued', 'placed', 'running', 'succeeded', 'failed', 'lost', 'cancelled')),
    attempts         INTEGER NOT NULL DEFAULT 1,
    retry_of         TEXT,
    durable          INTEGER NOT NULL DEFAULT 0 CHECK (durable IN (0, 1)),
    created          TEXT NOT NULL,
    started          TEXT,
    finished         TEXT,
    heartbeat        TEXT,
    owner_pid        INTEGER,
    owner_id         TEXT,
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
    error_code       TEXT,
    error_message    TEXT,
    result           TEXT,
    result_ref       TEXT,
    events           INTEGER NOT NULL DEFAULT 0,
    progress         REAL NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_request ON jobs (caller, request_id)
    WHERE request_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS jobs_created ON jobs (created);
"""

_FMT = "%Y-%m-%dT%H:%M:%SZ"


def _fmt(value: datetime) -> str:
    return value.astimezone(UTC).strftime(_FMT)


def _parse(value: str) -> datetime:
    return datetime.strptime(value, _FMT).replace(tzinfo=UTC)


def pid_alive(pid: int) -> bool:
    """True when a process ``pid`` exists. Unknown on Windows: counted as alive."""
    if os.name != "posix":
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def check_request_id(value: str) -> str:
    if not REQUEST_ID_RE.fullmatch(value):
        raise ConfigError("a request id is 8 to 128 letters, digits or the signs . _ : -")
    return value


def check_job_id(value: str) -> str:
    if not JOB_ID_RE.fullmatch(value):
        raise ConfigError(f"'{value}' is not a job id (jb_ and 12 hex digits)")
    return value


def _result_ref(envelope: dict[str, Any]) -> str | None:
    data = envelope.get("data")
    if isinstance(data, dict):
        for key in ("run_id", "id"):
            value = data.get(key)
            if isinstance(value, str) and 0 < len(value) <= 64:
                return value
    return None


def _kept(text: str | None) -> str | None:
    if text is None or len(text.encode("utf-8")) > MAX_KEPT_BYTES:
        return None
    return text


class JobRegistry:
    """The ``jobs`` table of one home, safe to share between threads and processes."""

    def __init__(
        self,
        data_dir: Path,
        *,
        clock: Callable[[], datetime] | None = None,
        pid: int | None = None,
        alive: Callable[[int], bool] = pid_alive,
        stale: float = STALE_SECONDS,
        heartbeat: float = HEARTBEAT_SECONDS,
    ) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "jobs.sqlite3"
        self.events_dir = data_dir / "jobs"
        self._clock = clock or (lambda: datetime.now(UTC))
        self.pid = os.getpid() if pid is None else pid
        self.owner_id = secrets.token_hex(6)
        self._alive = alive
        self.stale = stale
        self.heartbeat_seconds = heartbeat
        self._lock = threading.Lock()
        #: Cancel tokens of the jobs this instance runs, by job id.
        self._tokens: dict[str, Any] = {}
        self._remembered: OrderedDict[str, dict[str, Any]] = OrderedDict()
        #: The last progress percent of each running job, written with the heartbeat.
        self._progress: dict[str, float] = {}
        self._beat: threading.Thread | None = None
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    @contextlib.contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """A connection for one piece of work: it is committed, or rolled back after an error, and
        closed. SQLite removes the ``-wal`` and ``-shm`` files with the last connection."""
        with contextlib.closing(sqlite3.connect(str(self.path), timeout=5.0)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            with conn:
                yield conn

    def now(self) -> str:
        return _fmt(self._clock())

    def event_path(self, job_id: str) -> Path:
        return self.events_dir / f"{job_id}.ndjson"

    # -- writing ----------------------------------------------------------------------------------

    def open(
        self,
        *,
        command: str,
        argv: list[str],
        stdin: str | None,
        kind: str,
        caller: str,
        request_id: str | None = None,
        durable: bool = False,
        retry_of: str | None = None,
        attempts: int = 1,
    ) -> tuple[str, dict[str, Any] | None]:
        """Create a queued job; with a request id already used by ``caller``, return that job.

        Returns ``(job_id, existing)``: ``existing`` is the earlier row, else None.
        """
        origin = "remote" if caller.startswith("device:") else "local"
        local = origin == "local"
        job_id = "jb_" + secrets.token_hex(6)
        now = self.now()
        existing: dict[str, Any] | None = None
        with self._lock, self._connect() as conn:
            conn.isolation_level = None
            conn.execute("BEGIN IMMEDIATE;")
            try:
                if request_id is not None:
                    row = conn.execute(
                        "SELECT * FROM jobs WHERE caller = ? AND request_id = ?",
                        (caller, request_id),
                    ).fetchone()
                    if row is not None:
                        existing = dict(row)
                if existing is None:
                    conn.execute(
                        "INSERT INTO jobs (id, request_id, caller, origin, command, argv, stdin, "
                        "kind, placement, state, attempts, retry_of, durable, created, owner_pid, "
                        "owner_id) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?)",
                        (
                            job_id,
                            request_id,
                            caller,
                            origin,
                            command,
                            json.dumps(argv) if local else None,
                            _kept(stdin) if local and command in RETRYABLE else None,
                            kind,
                            PLACEMENT_MAIN,
                            attempts,
                            retry_of,
                            int(durable),
                            now,
                            self.pid,
                            self.owner_id,
                        ),
                    )
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise
        if existing is not None:
            return str(existing["id"]), self._view(existing)
        return job_id, None

    def start(self, job_id: str, token: Any = None) -> None:
        """Mark the job running; ``token`` lets a cancel from any process reach it."""
        now = self.now()
        with self._lock:
            if token is not None:
                self._tokens[job_id] = token
            with self._connect() as conn:
                conn.execute(
                    "UPDATE jobs SET state = 'running', started = ?, heartbeat = ? "
                    "WHERE id = ? AND state = 'queued'",
                    (now, now, job_id),
                )
        self._ensure_beat()

    def finish(self, job_id: str, envelope: dict[str, Any], events: int = 0) -> str:
        """Record the end of a job from its envelope; returns the final state."""
        ok = bool(envelope.get("ok"))
        raw = envelope.get("error")
        error: dict[str, Any] = raw if isinstance(raw, dict) else {}
        code = None if ok else str(error.get("code") or "ERROR")
        state = "succeeded" if ok else "cancelled" if code == "CANCELLED" else "failed"
        with self._lock:
            self._tokens.pop(job_id, None)
            progress = 100.0 if ok else self._progress.get(job_id, 0.0)
            self._progress.pop(job_id, None)
            with self._connect() as conn:
                row = conn.execute("SELECT origin FROM jobs WHERE id = ?", (job_id,)).fetchone()
                if row is None:
                    return state
                local = row["origin"] == "local"
                if not local:
                    self._remember(job_id, envelope)
                message = str(error.get("message") or "")[:500] if local and not ok else None
                result = _kept(json.dumps(envelope, default=str)) if local else None
                conn.execute(
                    "UPDATE jobs SET state = ?, finished = ?, heartbeat = ?, error_code = ?, "
                    "error_message = ?, result = ?, result_ref = ?, events = ?, progress = ? "
                    "WHERE id = ? AND state NOT IN ('succeeded', 'failed', 'lost', 'cancelled')",
                    (
                        state,
                        self.now(),
                        self.now(),
                        code,
                        message,
                        result,
                        _result_ref(envelope) if ok else None,
                        events,
                        progress,
                        job_id,
                    ),
                )
        return state

    def note_progress(self, job_id: str, percent: Any) -> None:
        """Keep the last progress percent of a running job (written with the next heartbeat)."""
        if isinstance(percent, int | float) and not isinstance(percent, bool):
            with self._lock:
                self._progress[job_id] = max(0.0, min(float(percent), 100.0))

    def _remember(self, job_id: str, envelope: dict[str, Any]) -> None:
        """Keep a remote call's envelope in memory only, for a replay of its request id."""
        self._remembered[job_id] = envelope
        while len(self._remembered) > REMEMBERED:
            self._remembered.popitem(last=False)

    def remembered(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._remembered.get(job_id)

    def request_cancel(self, job_id: str) -> dict[str, Any]:
        """Ask the job to stop. A job of a process that is gone is settled ``lost`` instead."""
        job = self.get(job_id)
        if job is None:
            raise ConfigError(f"job '{job_id}' not found")
        if job["state"] in TERMINAL:
            return {"job_id": job_id, "cancel_requested": False, "state": job["state"]}
        with self._lock:
            token = self._tokens.get(job_id)
            with self._connect() as conn:
                conn.execute("UPDATE jobs SET cancel_requested = 1 WHERE id = ?", (job_id,))
        if token is not None:
            token.cancel()
        return {"job_id": job_id, "cancel_requested": True, "state": job["state"]}

    def cancel_placed(self, worker_id: str) -> int:
        """Cancel the jobs placed on a revoked worker that have not started there.

        A job already running there stays as it is: whether it stopped is not known."""
        with self._lock, self._connect() as conn:
            return conn.execute(
                "UPDATE jobs SET state = 'cancelled', finished = ?, error_code = 'WORKER_REVOKED', "
                "error_message = 'its worker was revoked' "
                "WHERE worker_id = ? AND state IN ('queued', 'placed')",
                (self.now(), worker_id),
            ).rowcount

    def place(self, job_id: str, worker_id: str | None, reason: str) -> None:
        """Keep where a job runs: on a worker (state ``placed``) or, with no worker, the main."""
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET placement = ?, target = COALESCE(?, target), worker_id = ?, "
                "state = CASE WHEN ? IS NULL THEN state ELSE 'placed' END "
                "WHERE id = ? AND state = 'queued'",
                (reason, worker_id, worker_id, worker_id, job_id),
            )

    def remote_beat(self, job_id: str, running: bool, progress: Any) -> None:
        """A dispatched job's worker answered: write the heartbeat, its progress and its start."""
        now = self.now()
        value = float(progress) if isinstance(progress, int | float) else 0.0
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET heartbeat = ?, progress = MAX(progress, ?), "
                "state = CASE WHEN ? THEN 'running' ELSE state END, "
                "started = CASE WHEN ? THEN COALESCE(started, ?) ELSE started END "
                "WHERE id = ? AND state IN ('placed', 'running')",
                (now, max(0.0, min(value, 100.0)), running, running, now, job_id),
            )

    def settle(self, job_id: str, state: str, code: str, message: str) -> None:
        """End a job the dispatcher can no longer follow (``lost``) or that failed before it ran."""
        if state not in TERMINAL:
            raise ConfigError(f"'{state}' is not a final state")
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET state = ?, finished = ?, error_code = ?, error_message = ? "
                "WHERE id = ? AND state NOT IN ('succeeded', 'failed', 'lost', 'cancelled')",
                (state, self.now(), code, message[:500], job_id),
            )

    def reopen(self, job_id: str, code: str) -> bool:
        """Run again the end of a job that failed with ``code`` (an import retried after its hash
        check refused it); True when it was reopened."""
        with self._lock, self._connect() as conn:
            return (
                conn.execute(
                    "UPDATE jobs SET state = 'running', finished = NULL, error_code = NULL, "
                    "error_message = NULL WHERE id = ? AND state = 'failed' AND error_code = ?",
                    (job_id, code),
                ).rowcount
                == 1
            )

    def prune(self, keep: int = KEEP_JOBS) -> int:
        """Delete the oldest finished jobs past ``keep`` rows, with their event files."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE state IN ('succeeded', 'failed', 'lost', 'cancelled') "
                "ORDER BY created DESC, rowid DESC LIMIT -1 OFFSET ?",
                (keep,),
            ).fetchall()
            ids = [str(r["id"]) for r in rows]
            conn.executemany("DELETE FROM jobs WHERE id = ?", [(i,) for i in ids])
        for job_id in ids:
            with contextlib.suppress(OSError):
                self.event_path(job_id).unlink()
        return len(ids)

    # -- the owner's heartbeat ------------------------------------------------------------------

    def beat(self) -> list[str]:
        """Write the heartbeat of this instance's running jobs and pass on cancel requests.

        Returns the ids whose cancel was requested from another process."""
        now = self.now()
        with self._lock:
            ids = list(self._tokens)
            if not ids:
                return []
            marks = ",".join("?" * len(ids))
            with self._connect() as conn:
                conn.execute(
                    f"UPDATE jobs SET heartbeat = ? WHERE state = 'running' AND id IN ({marks})",  # noqa: S608 - only ? marks
                    (now, *ids),
                )
                conn.executemany(
                    "UPDATE jobs SET progress = ? WHERE id = ? AND state = 'running'",
                    [(p, i) for i, p in self._progress.items() if i in self._tokens],
                )
                rows = conn.execute(
                    f"SELECT id FROM jobs WHERE cancel_requested = 1 AND id IN ({marks})",  # noqa: S608
                    ids,
                ).fetchall()
            asked = [str(r["id"]) for r in rows]
            tokens = [self._tokens[i] for i in asked if i in self._tokens]
        for token in tokens:
            token.cancel()
        return asked

    def _ensure_beat(self) -> None:
        with self._lock:
            if self._beat is not None and self._beat.is_alive():
                return
            self._beat = threading.Thread(target=self._beat_loop, name="vt-job-beat", daemon=True)
            self._beat.start()

    def _beat_loop(self) -> None:
        """Every second pass on cancel requests; every heartbeat period write the heartbeat.

        The thread ends when this instance runs no job."""
        ticks = 0
        period = max(1, int(self.heartbeat_seconds))
        stop = threading.Event()
        while not stop.wait(1.0):
            with self._lock:
                if not self._tokens:
                    return
            ticks += 1
            with contextlib.suppress(sqlite3.Error):
                if ticks % period == 0:
                    self.beat()
                else:
                    self._pass_cancels()

    def _pass_cancels(self) -> None:
        with self._lock:
            ids = list(self._tokens)
            if not ids:
                return
            marks = ",".join("?" * len(ids))
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT id FROM jobs WHERE cancel_requested = 1 AND id IN ({marks})",  # noqa: S608
                    ids,
                ).fetchall()
            tokens = [self._tokens[str(r["id"])] for r in rows if str(r["id"]) in self._tokens]
        for token in tokens:
            token.cancel()

    # -- reading ----------------------------------------------------------------------------------

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return None if row is None else self._view(dict(row))

    def list_jobs(
        self, state: str | None = None, command: str | None = None, limit: int = 50
    ) -> list[dict[str, Any]]:
        where: list[str] = []
        args: list[Any] = []
        if state is not None:
            if state not in STATES:
                raise ConfigError(f"--state must be one of {', '.join(STATES)}")
            where.append("state = ?")
            args.append(state)
        if command is not None:
            where.append("command = ?")
            args.append(command)
        sql = "SELECT * FROM jobs"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY created DESC, rowid DESC LIMIT ?"
        with self._lock, self._connect() as conn:
            rows = conn.execute(sql, (*args, limit)).fetchall()
        return [self._view(dict(r)) for r in rows]

    def _view(self, row: dict[str, Any]) -> dict[str, Any]:
        """The public form of a row, after settling a running job whose owner is gone."""
        health = "ok"
        if row["state"] == "running" and self._stale(row):
            # A worker's job outlives the process that followed it: only its worker can say.
            owner = row["owner_pid"] is not None and self._alive(int(row["owner_pid"]))
            if owner or row["worker_id"] is not None:
                health = "unverifiable"
            else:
                self._settle_lost(str(row["id"]))
                row = {**row, "state": "lost", "finished": self.now(), "error_code": "LOST"}
        argv = json.loads(row["argv"]) if row.get("argv") else None
        return {
            "id": row["id"],
            "request_id": row["request_id"],
            "command": row["command"],
            "argv": argv,
            "kind": row["kind"],
            "origin": row["origin"],
            "caller": row["caller"],
            "target": row["target"],
            "worker_id": row["worker_id"],
            "placement": row["placement"],
            "state": row["state"],
            "health": health if row["state"] == "running" else None,
            "attempts": row["attempts"],
            "retry_of": row["retry_of"],
            "durable": bool(row["durable"]),
            "created": row["created"],
            "started": row["started"],
            "finished": row["finished"],
            "heartbeat": row["heartbeat"],
            "cancel_requested": bool(row["cancel_requested"]),
            "error": None
            if row["error_code"] is None
            else {"code": row["error_code"], "message": row["error_message"]},
            "result_ref": row["result_ref"],
            "result_kept": row["result"] is not None,
            "events": row["events"],
            "progress": row["progress"],
            "_result": row["result"],
            "_stdin": row["stdin"],
        }

    def _stale(self, row: dict[str, Any]) -> bool:
        beat = row.get("heartbeat") or row.get("started") or row["created"]
        return (self._clock() - _parse(str(beat))).total_seconds() > self.stale

    def _settle_lost(self, job_id: str) -> None:
        now = self.now()
        with self._connect() as conn:
            conn.execute(
                "UPDATE jobs SET state = 'lost', finished = ?, error_code = 'LOST', "
                "error_message = 'the process that ran it stopped' "
                "WHERE id = ? AND state = 'running'",
                (now, job_id),
            )


def public(job: dict[str, Any]) -> dict[str, Any]:
    """A job without its kept envelope and standard input."""
    return {k: v for k, v in job.items() if not k.startswith("_")}


def kept_result(job: dict[str, Any]) -> dict[str, Any] | None:
    raw = job.get("_result")
    return json.loads(raw) if isinstance(raw, str) else None


__all__ = [
    "JOB_ID_RE",
    "PLACEMENT_MAIN",
    "REQUEST_ID_RE",
    "RETRYABLE",
    "STATES",
    "TERMINAL",
    "JobRegistry",
    "check_job_id",
    "check_request_id",
    "kept_result",
    "pid_alive",
    "public",
]
