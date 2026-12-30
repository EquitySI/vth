"""What the main knows about a dispatched job beyond its state (DIST-08).

One row per job placed on a worker, in the ``dispatch_facts`` table of the main's
``jobs.sqlite3`` beside the job registry: whether a stop was sent and confirmed, since when and
how many times the worker did not answer, and what happened to the result (waiting in the worker's
spool, or refused by its hash check). It also keeps the process that follows the job now, so
recovery leaves a followed job alone, and, for a download, the main's fingerprint of the dataset
when the job was placed, so a result taken later still refuses a dataset the main changed
meanwhile. The job's state stays in the registry; these facts never change it. Nothing here holds
a token, a credential or an argument of the job.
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

STOPS = ("sent", "stop_unknown")
RESULT_STATES = ("waiting", "import_failed")

SCHEMA = """
CREATE TABLE IF NOT EXISTS dispatch_facts (
    job_id             TEXT PRIMARY KEY,
    stop               TEXT CHECK (stop IN ('sent', 'stop_unknown')),
    stop_at            TEXT,
    unverifiable_since TEXT,
    missed             INTEGER NOT NULL DEFAULT 0,
    result_state       TEXT CHECK (result_state IN ('waiting', 'import_failed')),
    spooled            TEXT,
    import_failure     TEXT,
    checked_at         TEXT,
    follower_pid       INTEGER,
    expected           TEXT,
    expected_set       INTEGER NOT NULL DEFAULT 0
);
"""

_FMT = "%Y-%m-%dT%H:%M:%SZ"
_lock = threading.Lock()


class Facts:
    """The ``dispatch_facts`` table of one home's ``jobs.sqlite3``."""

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

    def now(self) -> str:
        return self._clock().astimezone(UTC).strftime(_FMT)

    def _write(self, job_id: str, sql: str, args: tuple[Any, ...]) -> None:
        with _lock, self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO dispatch_facts (job_id) VALUES (?)", (job_id,))
            conn.execute(f"UPDATE dispatch_facts SET {sql} WHERE job_id = ?", (*args, job_id))  # noqa: S608 - fixed text

    # -- writing ----------------------------------------------------------------------------------

    def follow(self, job_id: str, pid: int) -> None:
        """Process ``pid`` follows the job from now on."""
        self._write(job_id, "follower_pid = ?", (pid,))

    def unfollow(self, job_id: str) -> None:
        self._write(job_id, "follower_pid = NULL", ())

    def expect(self, job_id: str, fingerprint: str | None) -> None:
        """The main's fingerprint of the dataset a download writes, when it was placed."""
        self._write(job_id, "expected = ?, expected_set = 1", (fingerprint,))

    def missed(self, job_id: str) -> None:
        """The worker did not answer: unverifiable from now on, one more miss."""
        now = self.now()
        self._write(
            job_id,
            "unverifiable_since = COALESCE(unverifiable_since, ?), missed = missed + 1, "
            "checked_at = ?",
            (now, now),
        )

    def answered(self, job_id: str) -> None:
        """The worker answered about the job: it is verifiable again."""
        self._write(job_id, "unverifiable_since = NULL, missed = 0, checked_at = ?", (self.now(),))

    def stop(self, job_id: str, confirmed: bool) -> None:
        """A stop was sent: ``sent`` when the worker answered it, else ``stop_unknown``."""
        self._write(
            job_id, "stop = ?, stop_at = ?", ("sent" if confirmed else "stop_unknown", self.now())
        )

    def waiting(self, job_id: str, finished_at: str | None, size: int) -> None:
        """The job finished on its worker and its result waits there to be imported."""
        spooled = json.dumps({"finished_at": finished_at or self.now(), "bytes": int(size)})
        self._write(job_id, "result_state = 'waiting', spooled = ?", (spooled,))

    def import_failed(self, job_id: str, expected: str, got: str, size: int) -> None:
        """The result pulled from the worker did not match the hash it announced."""
        failure = {"expected": expected, "got": got, "bytes": int(size), "at": self.now()}
        self._write(
            job_id,
            "result_state = 'import_failed', import_failure = ?",
            (json.dumps(failure),),
        )

    def imported(self, job_id: str) -> None:
        """The result is in the main's store: nothing waits any more."""
        self._write(job_id, "result_state = NULL, spooled = NULL, import_failure = NULL", ())

    # -- reading ----------------------------------------------------------------------------------

    def get(self, job_id: str) -> dict[str, Any] | None:
        return self.many([job_id]).get(job_id)

    def many(self, job_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        ids = list(dict.fromkeys(job_ids))
        found: dict[str, dict[str, Any]] = {}
        for start in range(0, len(ids), 500):
            part = ids[start : start + 500]
            marks = ",".join("?" * len(part))
            with self._connect() as conn:
                rows = conn.execute(
                    f"SELECT * FROM dispatch_facts WHERE job_id IN ({marks})",  # noqa: S608 - only ? marks
                    part,
                ).fetchall()
            found.update({str(r["job_id"]): public(dict(r)) for r in rows})
        return found

    def follower(self, job_id: str) -> int | None:
        """The process that follows the job, as written (it may have stopped since)."""
        row = self._raw(job_id)
        return None if row is None or row["follower_pid"] is None else int(row["follower_pid"])

    def expected(self, job_id: str) -> tuple[bool, str | None]:
        """``(known, fingerprint)`` of the dataset a download writes, as at its placement."""
        row = self._raw(job_id)
        if row is None or not row["expected_set"]:
            return False, None
        return True, row["expected"]

    def _raw(self, job_id: str) -> sqlite3.Row | None:
        with self._connect() as conn:
            row: sqlite3.Row | None = conn.execute(
                "SELECT * FROM dispatch_facts WHERE job_id = ?", (job_id,)
            ).fetchone()
        return row


def _json(text: Any) -> Any:
    return json.loads(text) if isinstance(text, str) else None


def public(row: dict[str, Any] | None) -> dict[str, Any]:
    """The ``dispatch`` block of ``jobs show`` and ``jobs list`` (empty facts when none)."""
    row = row or {}
    return {
        "stop": row.get("stop"),
        "stop_at": row.get("stop_at"),
        "unverifiable_since": row.get("unverifiable_since"),
        "missed": int(row.get("missed") or 0),
        "result_state": row.get("result_state"),
        "spooled": _json(row.get("spooled")),
        "import_failure": _json(row.get("import_failure")),
        "checked_at": row.get("checked_at"),
    }


__all__ = ["RESULT_STATES", "STOPS", "Facts", "public"]
