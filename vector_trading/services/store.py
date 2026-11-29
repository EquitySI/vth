"""The run store: one SQLite file (Spec 26 section 5.3). Series payloads are compressed JSON."""

from __future__ import annotations

import json
import math
import secrets
import sqlite3
import threading
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError, StoreError

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
MIN_PREFIX = 4

SCHEMA_MIGRATIONS = """
CREATE TABLE schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
)
"""

SORTABLE = {"created", "alpha", "duration_ms", "dataset", "profile"}

#: The training metrics a step stores, as the ``run_steps`` columns (Spec 12 section 5.3).
STEP_METRICS = (
    "sharpe_ratio",
    "sortino_ratio",
    "calmar_ratio",
    "cagr",
    "total_return",
    "annual_volatility",
    "max_drawdown",
    "win_rate",
    "profit_factor",
    "trades",
    "turnover",
    "fee_rate",
)

#: The test metrics a step stores as ``run_steps`` columns, without their ``test_`` prefix.
STEP_TEST_METRICS = ("sharpe_ratio", "cagr", "total_return", "max_drawdown", "trades")

#: Every column ``runs show --order-by`` accepts: ``rank``, ``idx``, ``eligible``, the train
#: and test objective, and the metric columns of ``run_steps``.
STEP_COLUMNS = (
    "rank",
    "idx",
    "eligible",
    "train",
    "test",
    *STEP_METRICS,
    *(f"test_{m}" for m in STEP_TEST_METRICS),
)

#: The kinds the store writes (Spec 12 section 5.2). ``optimization`` is what optimizations
#: still write; ``optimize`` is its alias.
KINDS = frozenset({"backtest", "optimization", "optimize", "compare"})

#: One stored artifact: ``(params_hash, variant, artifact_type, format, blob)``.
Artifact = tuple[str, str, str, str, bytes]

#: The columns of a ``run_steps`` row after ``run_id``, in the order they are written.
STEP_ROW_COLUMNS = (
    "idx",
    "params_hash",
    "params_json",
    "error",
    "eligible",
    "rank",
    "seconds",
    *STEP_METRICS,
    "metrics_json",
    *(f"test_{m}" for m in STEP_TEST_METRICS),
    "test_metrics_json",
)

INSERT_STEP = (
    f"INSERT INTO run_steps (run_id, {', '.join(STEP_ROW_COLUMNS)}) "  # noqa: S608 - fixed names
    f"VALUES (?{', ?' * len(STEP_ROW_COLUMNS)})"
)


def new_run_id() -> str:
    """A new run id: 16 random hex characters (Spec 12 section 5.2)."""
    return secrets.token_hex(8)


def _migrations() -> list[tuple[int, str]]:
    """``(version, sql)`` of every ``NNNN_<name>.sql`` file, in order; versions run 1, 2, ..."""
    found = sorted(
        (int(p.name[:4]), p.read_text(encoding="utf-8"))
        for p in MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")
    )
    if [v for v, _ in found] != list(range(1, len(found) + 1)):
        raise StoreError(f"the migrations in {MIGRATIONS_DIR} are not numbered 0001, 0002, ...")
    return found


def _statements(sql: str) -> Iterator[str]:
    buffer = ""
    for line in sql.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            if buffer.strip():
                yield buffer
            buffer = ""
    if buffer.strip() and not all(
        part.strip().startswith("--") or not part.strip() for part in buffer.splitlines()
    ):
        raise StoreError(f"a migration ends with an unfinished statement: {buffer.strip()!r}")


Shape = dict[str, frozenset[str]]


def _shape(conn: sqlite3.Connection) -> Shape:
    """Every table, view and trigger with its column names, except indexes and ``sqlite_*``."""
    entries = conn.execute(
        "SELECT name, type FROM sqlite_master WHERE type != 'index' AND name NOT LIKE 'sqlite\\_%' "
        "ESCAPE '\\'"
    ).fetchall()
    shape: Shape = {}
    for name, kind in entries:
        if kind == "table":
            columns = conn.execute("SELECT name FROM pragma_table_info(?)", (name,)).fetchall()
            shape[name] = frozenset(c[0] for c in columns)
        else:
            shape[f"{kind}:{name}"] = frozenset()
    return shape


def _expected_shapes(migrations: list[tuple[int, str]]) -> dict[int, Shape]:
    """The shape of each version, made by applying the migrations to an empty database."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute(SCHEMA_MIGRATIONS)
        shapes: dict[int, Shape] = {}
        for version, sql in migrations:
            for statement in _statements(sql):
                conn.execute(statement)
            shapes[version] = _shape(conn)
        return shapes
    finally:
        conn.close()


def step_value(step: dict[str, Any], column: str) -> Any:
    """The value of one ``STEP_COLUMNS`` column in a stored step."""
    if column in ("rank", "eligible", "train", "test"):
        return step.get(column)
    if column == "idx":
        return step.get("index")
    if column.startswith("test_"):
        return (step.get("test_metrics") or {}).get(column[len("test_") :])
    return (step.get("train_metrics") or {}).get(column)


def _finite(value: Any) -> Any:
    """``value`` with NaN and infinity as ``None``, in lists and dicts too (Spec 03 section 10)."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(v) for v in value]
    return value


def _metrics_json(metrics: dict[str, Any]) -> str:
    return json.dumps(_finite(metrics), sort_keys=True, separators=(",", ":"), allow_nan=False)


def step_row(
    step: dict[str, Any], params_hash: str, params_json: str, seconds: float
) -> dict[str, Any]:
    """The ``run_steps`` row of one ranked step record (Spec 12 section 5.3).

    A step with an ``error`` has no metrics: its metric columns are ``NULL`` and its
    ``metrics_json`` is ``{}``. The test columns are ``NULL`` when the step has no test metrics
    (no split, or an error).
    """
    train = step.get("train_metrics") or {}
    test = step.get("test_metrics")
    return {
        "idx": step["index"],
        "params_hash": params_hash,
        "params_json": params_json,
        "error": step.get("error"),
        "eligible": int(bool(step.get("eligible"))),
        "rank": step.get("rank"),
        "seconds": seconds,
        **{m: _finite(train.get(m)) for m in STEP_METRICS},
        "metrics_json": _metrics_json(train),
        **{f"test_{m}": _finite((test or {}).get(m)) for m in STEP_TEST_METRICS},
        "test_metrics_json": _metrics_json(test) if test is not None else None,
    }


def _check_page(page: int, page_size: int) -> None:
    if page < 1 or page_size < 1:
        raise ConfigError(f"page and page size start at 1, got {page} and {page_size}.")


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _refuse(path: Path, why: str) -> StoreError:
    return StoreError(
        f"the database {path} {why}. It was left unchanged: move it or set VT_DB_PATH to "
        "another file."
    )


def _backup(path: Path, version: int) -> None:
    """Copy the database next to itself as ``<name>.v<version>.bak``; keep an existing copy.

    The caller holds the write lock and has changed nothing yet, so a second connection reads
    exactly the committed file, including pages still in the -wal file.
    """
    target = path.with_name(f"{path.name}.v{version}.bak")
    if target.exists():
        return
    partial = target.with_name(target.name + ".partial")
    partial.unlink(missing_ok=True)
    source = sqlite3.connect(path, timeout=60)
    copy = sqlite3.connect(partial)
    try:
        source.backup(copy)
    finally:
        copy.close()
        source.close()
    partial.replace(target)


def migrate(path: Path) -> None:
    """Bring the file to the newest schema, or raise ``StoreError`` and change nothing.

    The cases follow Spec 12 section 5.5. It all runs in one write transaction, so a second
    opener waits and then finds the file current, and a failure leaves the old version. The copy
    is taken inside that transaction before the first change.
    """
    migrations = _migrations()
    try:
        shapes = _expected_shapes(migrations)
    except sqlite3.Error as exc:
        raise StoreError(f"the migrations in {MIGRATIONS_DIR} do not apply: {exc}") from exc
    conn = sqlite3.connect(path, timeout=60, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            current, adopt = _version(conn, path, shapes, len(migrations))
            if current < len(migrations):
                if current > 0:
                    _backup(path, current)
                if current == 0 or adopt:
                    if adopt or "schema_migrations" not in _shape(conn):
                        conn.execute(SCHEMA_MIGRATIONS)
                    current = 0
                for version, sql in migrations[current:]:
                    for statement in _statements(sql):
                        conn.execute(statement)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                        (version, _now()),
                    )
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
    except sqlite3.Error as exc:
        raise StoreError(f"could not upgrade the database {path}: {exc}") from exc
    finally:
        conn.close()


def _version(
    conn: sqlite3.Connection, path: Path, shapes: dict[int, Shape], latest: int
) -> tuple[int, bool]:
    """``(version, adopt)`` of the file; version 0 is a file with no table.

    ``adopt`` marks a version 1 file from before versioned migrations: it has no
    ``schema_migrations``, and applying ``0001`` to it only adds what it lacks. Any shape the
    store does not know raises ``StoreError``. Nothing here writes.
    """
    shape = _shape(conn)
    log_shape = {"schema_migrations": shapes[1]["schema_migrations"]}
    if not shape:
        return 0, False
    if "schema_migrations" in shape:
        if shape["schema_migrations"] != log_shape["schema_migrations"]:
            raise _refuse(path, "has a schema_migrations table of another shape")
        recorded = [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY 1")]
        top = max(recorded, default=0)
        if top > latest:
            raise StoreError(
                f"the database {path} has schema version {top}, newer than version {latest} "
                "that this version of the store knows. It was left unchanged: upgrade "
                "vector-trading or set VT_DB_PATH to another file."
            )
        if recorded != list(range(1, top + 1)) or shape != shapes.get(top, log_shape):
            raise _refuse(path, f"does not have the tables of its recorded version {top}")
        return top, False
    v1 = {name: cols for name, cols in shapes[1].items() if name != "schema_migrations"}
    if "runs" not in shape or any(v1.get(name) != cols for name, cols in shape.items()):
        raise _refuse(path, "is not a run store this version knows (no schema_migrations)")
    return 1, True


class Store:
    """Thread-safe access to the runs database."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        migrate(path)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._tx() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("UPDATE runs SET state='failed', error='interrupted' WHERE state='running'")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except sqlite3.Error as exc:
                self._conn.rollback()
                raise StoreError(f"database error: {exc}. Check the database file.") from exc
            except BaseException:
                self._conn.rollback()
                raise

    def create_run(self, run_id: str, kind: str, request: dict[str, Any], **facts: Any) -> None:
        if kind not in KINDS:
            raise StoreError(
                f"run kind '{kind}' is unknown. Use one of {', '.join(sorted(KINDS))}."
            )
        with self._tx() as c:
            c.execute(
                "INSERT INTO runs (id, kind, alpha, source_hash, dataset, dataset_fingerprint, "
                "profile, state, created, request_json, config_hash, config_json, "
                "engine_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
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
                    facts.get("config_hash"),
                    facts.get("config_json"),
                    facts.get("engine_version"),
                ),
            )

    def find_by_config_hash(self, config_hash: str, kind: str) -> str | None:
        """The newest succeeded run of ``kind`` with this ``config_hash``, or ``None``.

        A failed, cancelled, interrupted or still running run is never returned, and a run
        stored before version 2 has no ``config_hash``, so it never matches.
        """
        alias = "optimize" if kind == "optimization" else kind
        with self._tx() as c:
            row = c.execute(
                "SELECT id FROM runs WHERE config_hash=? AND state='succeeded' "
                "AND kind IN (?, ?) ORDER BY created DESC, rowid DESC LIMIT 1",
                (config_hash, kind, alias),
            ).fetchone()
        return str(row[0]) if row else None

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
        artifacts: list[Artifact] | None = None,
        steps: list[dict[str, Any]] | None = None,
    ) -> None:
        """The end update of a run (Spec 12 section 5.1, step 2): its state and results, its
        series, artifacts and ``run_steps`` rows (made by :func:`step_row`), in one transaction.
        """
        rows = [(run_id, *(row[c] for c in STEP_ROW_COLUMNS)) for row in steps or []]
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
            for params_hash, variant, artifact_type, fmt, data in artifacts or []:
                c.execute(
                    "INSERT OR REPLACE INTO run_artifacts (run_id, params_hash, variant, "
                    "artifact_type, format, blob) VALUES (?,?,?,?,?,?)",
                    (run_id, params_hash, variant, artifact_type, fmt, data),
                )
            c.executemany(INSERT_STEP, rows)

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
                "config_hash",
                "engine_version",
            )
        }
        out["request"] = json.loads(row["request_json"])
        for key in ("metrics", "diagnostics", "events"):
            raw = row[f"{key}_json"]
            out[key] = json.loads(raw) if raw else None
        return out

    def _resolve(self, c: sqlite3.Connection, run_id: str) -> str | None:
        """The stored id that ``run_id`` names: itself, or the one id it is a prefix of.

        ``None`` when no run matches; ``StoreError`` when a prefix matches more than one.
        """
        if c.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone():
            return run_id
        if len(run_id) < MIN_PREFIX:
            return None
        found = c.execute(
            "SELECT id FROM runs WHERE substr(id, 1, ?) = ? ORDER BY id LIMIT 3",
            (len(run_id), run_id),
        ).fetchall()
        if len(found) > 1:
            shown = ", ".join(r[0] for r in found[:2]) + (", ..." if len(found) > 2 else "")
            raise StoreError(
                f"run id '{run_id}' matches more than one run ({shown}). Type more of the id."
            )
        return found[0][0] if found else None

    def find_run(self, run_id: str) -> dict[str, Any] | None:
        """The run with this id or unique prefix, or ``None`` when there is none."""
        with self._tx() as c:
            found = self._resolve(c, run_id)
            row = c.execute("SELECT * FROM runs WHERE id=?", (found,)).fetchone() if found else None
        return self._row(row) if row else None

    def get_run(self, run_id: str) -> dict[str, Any]:
        """The run with this id or unique prefix; ``StoreError`` when it is unknown or ambiguous."""
        run = self.find_run(run_id)
        if run is None:
            short = (
                f" A prefix needs at least {MIN_PREFIX} characters."
                if len(run_id) < MIN_PREFIX
                else ""
            )
            raise StoreError(f"run '{run_id}' was not found.{short} List them with: vth runs list.")
        return run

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
        since: str | None = None,
    ) -> tuple[int, list[dict[str, Any]]]:
        """One page of runs and the count of all that match.

        ``since`` is a ``created`` value (``YYYY-MM-DDTHH:MM:SSZ``): only runs created at or
        after it match.
        """
        _check_page(page, page_size)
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
        if since is not None:
            where.append("created>=?")
            args.append(since)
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
                [*args, page_size, (page - 1) * page_size],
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
            found = self._resolve(c, run_id)
            row = c.execute(
                "SELECT payload FROM run_series WHERE run_id=? AND name=?", (found, name)
            ).fetchone()
        return json.loads(zlib.decompress(row["payload"])) if row else None

    def list_steps(
        self,
        run_id: str,
        order_by: str = "rank",
        descending: bool = False,
        min_trades: int = 0,
        eligible_only: bool = False,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[int, list[dict[str, Any]]]:
        """One page of the steps of an optimization and the count of all that match.

        ``order_by`` is one of ``STEP_COLUMNS``. A step without a value for it comes last in
        either direction; equal values keep the step order.
        """
        if order_by not in STEP_COLUMNS:
            raise ConfigError(
                f"--order-by '{order_by}' is not a step column. Use one of "
                f"{', '.join(STEP_COLUMNS)}."
            )
        _check_page(page, page_size)
        steps: list[dict[str, Any]] = self.get_series(run_id, "steps") or []
        kept = [
            s
            for s in steps
            if (s.get("trades") or 0) >= min_trades and (s.get("eligible") or not eligible_only)
        ]
        kept.sort(key=lambda s: s.get("index") or 0)
        valued = [s for s in kept if step_value(s, order_by) is not None]
        missing = [s for s in kept if step_value(s, order_by) is None]
        valued.sort(key=lambda s: step_value(s, order_by), reverse=descending)
        ordered = valued + missing
        start = (page - 1) * page_size
        return len(ordered), ordered[start : start + page_size]

    def get_step(self, run_id: str, rank: int) -> dict[str, Any] | None:
        """The step of an optimization with this rank, or ``None``."""
        steps: list[dict[str, Any]] = self.get_series(run_id, "steps") or []
        return next((s for s in steps if s.get("rank") == rank), None)

    def list_artifacts(self, run_id: str) -> list[dict[str, str]]:
        """``{params_hash, variant, artifact_type, format}`` of each artifact of a run."""
        with self._tx() as c:
            found = self._resolve(c, run_id)
            rows = c.execute(
                "SELECT params_hash, variant, artifact_type, format FROM run_artifacts "
                "WHERE run_id=? ORDER BY params_hash, variant, artifact_type",
                (found,),
            ).fetchall()
        return [
            {k: r[k] for k in ("params_hash", "variant", "artifact_type", "format")} for r in rows
        ]

    def get_artifact(
        self, run_id: str, params_hash: str, variant: str, artifact_type: str
    ) -> bytes:
        """One stored artifact; ``StoreError`` when the run has none of that name."""
        with self._tx() as c:
            found = self._resolve(c, run_id)
            row = c.execute(
                "SELECT blob FROM run_artifacts WHERE run_id=? AND params_hash=? AND variant=? "
                "AND artifact_type=?",
                (found, params_hash, variant, artifact_type),
            ).fetchone()
        if row is None:
            raise StoreError(
                f"run '{run_id}' has no '{artifact_type}' artifact of variant '{variant}'."
            )
        return bytes(row[0])

    def delete_run(self, run_id: str) -> bool:
        with self._tx() as c:
            found = self._resolve(c, run_id)
            return c.execute("DELETE FROM runs WHERE id=?", (found,)).rowcount > 0
