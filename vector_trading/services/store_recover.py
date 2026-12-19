"""What opening the run store may change, and who owns a running run (Spec 12 section 5.1).

The process that creates a run holds a lock file for it until the run's end update; the operating
system frees the lock when that process dies. A ``running`` run whose lock is free therefore has
no owner left, and :func:`interrupt_dead_runs` marks it ``failed`` with ``error = 'interrupted'``.
Only ``serve``, ``worker`` and ``runs list``/``show`` call it: any other open of a current store
writes nothing. This module loads no heavy library.
"""

from __future__ import annotations

import contextlib
import hashlib
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from vector_trading.errors import StoreError
from vector_trading.fence import refuse_alpha_code
from vector_trading.services import store_migrate
from vector_trading.services.alerts import _switch_to_wal
from vector_trading.services.bots._lock import FileLock

#: How long a write here waits for another writer, in seconds.
BUSY_SECONDS = 30


def migrate_if_due(path: Path) -> None:
    """Bring the file to the newest schema. The write lock is taken only when an upgrade is due,
    so a current file is only read and its opener never waits for a writer."""
    if not _current(path):
        store_migrate.migrate(path)


def _current(path: Path) -> bool:
    """Whether the file has the newest schema, read in one snapshot; ``False`` when in doubt."""
    if not path.is_file():
        return False
    migrations = store_migrate._migrations()
    try:
        shapes = store_migrate._expected_shapes(migrations)
        with closing(sqlite3.connect(path, timeout=BUSY_SECONDS, isolation_level=None)) as conn:
            conn.execute("BEGIN")
            version, adopt = store_migrate._version(conn, path, shapes, len(migrations))
            conn.execute("ROLLBACK")
    except (sqlite3.Error, StoreError):
        return False  # the migration itself says what is wrong
    return version == len(migrations) and not adopt


def switch_to_wal(conn: sqlite3.Connection) -> None:
    """Put the file in WAL mode, trying again while another connection holds the write lock."""
    if conn.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
        _switch_to_wal(conn)


def lock_dir(db_path: Path) -> Path:
    """The folder of the run locks of a store file: ``.<name>.runs`` next to the file itself, so
    a link to it and its own path name the same locks."""
    real = db_path.resolve()
    return real.with_name(f".{real.name}.runs")


def lock_path(db_path: Path, run_id: str) -> Path:
    """The lock file of one run, named by a hash of its id so any id is a plain file name."""
    digest = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:32]
    return lock_dir(db_path) / f"{digest}.lock"


def _drop(lock: FileLock) -> None:
    """Remove the lock file, then release it: a later probe finds no file or a free lock."""
    with contextlib.suppress(OSError):
        lock.path.unlink()
    lock.release()


class RunLocks:
    """The locks of the runs one ``Store`` created and has not ended."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._held: dict[str, FileLock] = {}
        self._mutex = threading.Lock()

    @contextmanager
    def holding(self, run_id: str) -> Iterator[None]:
        """Take the run's lock for the block that inserts its row and keep it when the block
        succeeds; a block that raises leaves no lock behind."""
        lock = FileLock(lock_path(self._db_path, run_id))
        try:
            taken = lock.try_acquire()
        except OSError as exc:
            raise StoreError(f"could not lock run '{run_id}': {exc}") from exc
        if not taken:
            raise StoreError(f"run '{run_id}' is already running in another process.")
        try:
            yield
        except BaseException:
            _drop(lock)
            raise
        with self._mutex:
            self._held[run_id] = lock

    def release(self, run_id: str) -> None:
        """Release the lock of a run after its end update; nothing when this store has none."""
        with self._mutex:
            lock = self._held.pop(run_id, None)
        if lock is not None:
            _drop(lock)

    def release_all(self) -> None:
        """Release every lock: the runs not ended yet have no owner once the store is closed."""
        with self._mutex:
            locks = list(self._held.values())
            self._held.clear()
        for lock in locks:
            _drop(lock)


def interrupt_dead_runs(db_path: Path) -> list[str]:
    """Mark ``failed`` with ``error = 'interrupted'`` every ``running`` run whose lock is free,
    drop the ``run_steps`` rows it wrote while it ran, and return the ids of those runs in order.

    A run whose owner still holds its lock, in this process or another, is left as it is.
    """
    refuse_alpha_code("the store")  # Spec 11 section 4.2: before any file is made
    db_path.parent.mkdir(parents=True, exist_ok=True)
    migrate_if_due(db_path)
    dead: list[str] = []
    try:
        with closing(sqlite3.connect(db_path, timeout=BUSY_SECONDS)) as conn:
            running = conn.execute("SELECT id FROM runs WHERE state='running' ORDER BY id")
            for (run_id,) in running.fetchall():
                path = lock_path(db_path, run_id)
                probe = FileLock(path)
                if path.exists() and not probe.try_acquire():
                    continue  # its owner is alive
                try:
                    with conn:
                        ended = conn.execute(
                            "UPDATE runs SET state='failed', error='interrupted' "
                            "WHERE id=? AND state='running'",
                            (run_id,),
                        )
                        if ended.rowcount:
                            conn.execute("DELETE FROM run_steps WHERE run_id=?", (run_id,))
                            dead.append(run_id)
                finally:
                    if probe.held:
                        _drop(probe)
    except sqlite3.Error as exc:
        raise StoreError(f"database error: {exc}. Check the database file.") from exc
    return dead
