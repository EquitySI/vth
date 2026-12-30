"""The run store: one SQLite file (Spec 26 section 5.3). A series payload is Parquet for a table
and zlib of its JSON otherwise; ``run_series.format`` names which (``services/series.py``), and
an equity table may carry a chart index in ``run_series.chart`` (version 3)."""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError, StoreError
from vector_trading.fence import refuse_alpha_code
from vector_trading.services import alerts as alerts_service
from vector_trading.services import alpha_sources, run_sorts, store_recover
from vector_trading.services import series as series_forms
from vector_trading.services.store_columns import STEP_COLUMNS as STEP_COLUMNS
from vector_trading.services.store_columns import STEP_METRICS as STEP_METRICS
from vector_trading.services.store_columns import STEP_TEST_METRICS as STEP_TEST_METRICS
from vector_trading.services.store_migrate import MIGRATIONS_DIR as MIGRATIONS_DIR
from vector_trading.services.store_migrate import _expected_shapes as _expected_shapes
from vector_trading.services.store_migrate import _migrations as _migrations
from vector_trading.services.store_migrate import _shape as _shape
from vector_trading.services.store_migrate import migrate as migrate

MIN_PREFIX = 4

#: The columns ``runs list --query`` looks in.
QUERIED = ("id", "alpha", "dataset", "profile")

#: The kinds the store writes (Spec 12 section 5.2). ``optimization`` is what optimizations
#: still write; ``optimize`` is its alias. A strategy fit and a look at its holdout are the
#: kinds of Spec 40 section 9.1.
KINDS = frozenset(
    {"backtest", "optimization", "optimize", "compare", "strategy_fit", "strategy_holdout"}
)

#: One stored artifact: ``(params_hash, variant, artifact_type, format, blob)``.
Artifact = tuple[str, str, str, str, bytes]

#: One ``run_steps`` row, bound by name from the dict that ``optimize.step_row`` makes.
INSERT_STEP = """
INSERT INTO run_steps (
    run_id, idx, params_hash, params_json, error, eligible, rank, seconds,
    sharpe_ratio, sortino_ratio, calmar_ratio, cagr, total_return, annual_volatility,
    max_drawdown, win_rate, profit_factor, trades, turnover, fee_rate, metrics_json,
    test_sharpe_ratio, test_cagr, test_total_return, test_max_drawdown, test_trades,
    test_metrics_json
) VALUES (
    :run_id, :idx, :params_hash, :params_json, :error, :eligible, :rank, :seconds,
    :sharpe_ratio, :sortino_ratio, :calmar_ratio, :cagr, :total_return, :annual_volatility,
    :max_drawdown, :win_rate, :profit_factor, :trades, :turnover, :fee_rate, :metrics_json,
    :test_sharpe_ratio, :test_cagr, :test_total_return, :test_max_drawdown, :test_trades,
    :test_metrics_json
)
"""

#: One finished step of a running optimization: written only while its run is ``running``, and a
#: step already written (same ``idx`` or ``params_hash``) is kept as it is.
ADD_STEP = """
INSERT OR IGNORE INTO run_steps (
    run_id, idx, params_hash, params_json, error, eligible, rank, seconds,
    sharpe_ratio, sortino_ratio, calmar_ratio, cagr, total_return, annual_volatility,
    max_drawdown, win_rate, profit_factor, trades, turnover, fee_rate, metrics_json,
    test_sharpe_ratio, test_cagr, test_total_return, test_max_drawdown, test_trades,
    test_metrics_json
)
SELECT
    :run_id, :idx, :params_hash, :params_json, :error, :eligible, :rank, :seconds,
    :sharpe_ratio, :sortino_ratio, :calmar_ratio, :cagr, :total_return, :annual_volatility,
    :max_drawdown, :win_rate, :profit_factor, :trades, :turnover, :fee_rate, :metrics_json,
    :test_sharpe_ratio, :test_cagr, :test_total_return, :test_max_drawdown, :test_trades,
    :test_metrics_json
WHERE EXISTS (SELECT 1 FROM runs WHERE id = :run_id AND state = 'running')
"""


def new_run_id() -> str:
    """A new run id: 16 random hex characters (Spec 12 section 5.2)."""
    return secrets.token_hex(8)


def step_value(step: dict[str, Any], column: str) -> Any:
    """The value of one ``STEP_COLUMNS`` column in a stored step."""
    if column in ("rank", "eligible", "train", "test"):
        return step.get(column)
    if column == "idx":
        return step.get("index")
    if column.startswith("test_"):
        return (step.get("test_metrics") or {}).get(column[len("test_") :])
    return (step.get("train_metrics") or {}).get(column)


def _check_page(page: int, page_size: int) -> None:
    if page < 1 or page_size < 1:
        raise ConfigError(f"page and page size start at 1, got {page} and {page_size}.")


def _trial(row: sqlite3.Row, objective: str) -> dict[str, Any]:
    """A ``run_steps`` row as the step record of the ``steps`` series."""
    train = json.loads(row["metrics_json"]) if row["error"] is None else None
    test = json.loads(row["test_metrics_json"]) if row["test_metrics_json"] else None
    return {
        "index": row["idx"],
        "params": json.loads(row["params_json"]),
        "error": row["error"],
        "train": (train or {}).get(objective),
        "test": (test or {}).get(objective),
        "train_metrics": train,
        "test_metrics": test,
        "trades": row["trades"],
        "eligible": bool(row["eligible"]),
        "rank": row["rank"],
    }


class Store:
    """Thread-safe access to the runs database."""

    def __init__(self, path: Path, clock: Callable[[], datetime] | None = None) -> None:
        refuse_alpha_code("the store")  # Spec 11 section 4.2: before any file is made
        self._alerts = alerts_service.AlertStore(path, clock or (lambda: datetime.now(UTC)))
        path.parent.mkdir(parents=True, exist_ok=True)
        store_recover.migrate_if_due(path)  # opening writes nothing (Spec 12 section 5.1)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._owned = store_recover.RunLocks(path)
        with self._tx() as c:
            store_recover.switch_to_wal(c)
            c.execute("PRAGMA foreign_keys=ON")

    def close(self) -> None:
        with self._lock:
            self._conn.close()
        self._owned.release_all()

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
        now = datetime.now(UTC)
        with self._owned.holding(run_id), self._tx() as c:
            c.execute(
                "INSERT INTO runs (id, kind, alpha, source_hash, dataset, dataset_fingerprint, "
                "profile, state, created, request_json, config_hash, config_json, "
                "engine_version, diagnostics_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    kind,
                    facts.get("alpha"),
                    facts.get("source_hash"),
                    facts.get("dataset"),
                    facts.get("dataset_fingerprint"),
                    facts.get("profile"),
                    "running",
                    now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    json.dumps(request),
                    facts.get("config_hash"),
                    facts.get("config_json"),
                    facts.get("engine_version"),
                    json.dumps(facts["diagnostics"]) if facts.get("diagnostics") else None,
                ),
            )
            alpha_sources.record_run(  # Spec 40 section 8.2, in the run's own transaction
                c, request, facts.get("alpha"), facts.get("source_hash"), now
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
        """The end update of a run (Spec 12 section 5.1, step 2) in one transaction: its state
        and results, its series, its artifacts and its ``run_steps`` rows, which replace the
        rows :meth:`add_step` wrote while it ran. Once committed, a ``succeeded`` or ``failed``
        run raises its alert (Spec 30 section 14.5)."""
        blobs = series_forms.encoded(series or {})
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
            for name, blob, fmt, chart in blobs:
                c.execute(
                    "INSERT OR REPLACE INTO run_series (run_id, name, payload, format, chart) "
                    "VALUES (?,?,?,?,?)",
                    (run_id, name, blob, fmt, chart),
                )
            for params_hash, variant, artifact_type, fmt, data in artifacts or []:
                c.execute(
                    "INSERT OR REPLACE INTO run_artifacts (run_id, params_hash, variant, "
                    "artifact_type, format, blob) VALUES (?,?,?,?,?,?)",
                    (run_id, params_hash, variant, artifact_type, fmt, data),
                )
            c.execute("DELETE FROM run_steps WHERE run_id=?", (run_id,))
            c.executemany(INSERT_STEP, ({"run_id": run_id, **row} for row in steps or []))
            run = c.execute("SELECT kind, alpha, dataset FROM runs WHERE id=?", (run_id,))
            facts = run.fetchone()
        self._owned.release(run_id)
        if facts is not None:  # after the commit: an alert never fails or undoes a run's end
            alerts_service.run_ended(
                self._alerts,
                run_id,
                state,
                run_kind=facts["kind"],
                alpha=facts["alpha"],
                dataset=facts["dataset"],
                duration_ms=duration_ms,
                metrics=metrics,
                error=error,
            )

    @staticmethod
    def _row(row: sqlite3.Row, tolerant: bool = False) -> dict[str, Any]:
        """A row of ``runs``. ``tolerant``: metrics that are not JSON are None, as the list's
        sorts read them (``run_sorts``), so one bad row never breaks the list."""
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
            try:
                out[key] = json.loads(raw) if raw else None
            except ValueError:
                if not tolerant or key != "metrics":
                    raise
                out[key] = None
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
        exclude: Sequence[str] = (),
        until: str | None = None,
        query: str | None = None,
    ) -> tuple[int, list[dict[str, Any]]]:
        """One page of runs and the count of all that match.

        ``since`` and ``until`` are ``created`` values (``YYYY-MM-DDTHH:MM:SSZ``): only runs
        created at or after ``since`` and at or before ``until`` match. Runs of a kind in
        ``exclude`` are in neither the page nor the count. ``query`` is text found, ignoring
        case, in the run's id, alpha, dataset or profile (``%`` and ``_`` are plain text).
        ``sort`` is a key of ``run_sorts.KEYS``; any other is ``created``.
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
        if until is not None:
            where.append("created<=?")
            args.append(until)
        if exclude:
            where.append(f"kind NOT IN ({','.join('?' * len(exclude))})")
            args.extend(exclude)
        if query:
            found = "%" + re.sub(r"([\\%_])", r"\\\1", query.lower()) + "%"
            where.append("(" + " OR ".join(f"lower({c}) LIKE ? ESCAPE '\\'" for c in QUERIED) + ")")
            args.extend([found] * len(QUERIED))
        clause = f" WHERE {' AND '.join(where)}" if where else ""
        order = run_sorts.order_by(sort, descending)  # a fixed text, never the caller's
        with self._tx() as c:
            total = c.execute(
                f"SELECT COUNT(*) FROM runs{clause}",  # noqa: S608 - columns are a fixed whitelist
                args,
            ).fetchone()[0]
            rows = c.execute(
                f"SELECT * FROM runs{clause} ORDER BY {order} LIMIT ? OFFSET ?",  # noqa: S608
                [*args, page_size, (page - 1) * page_size],
            ).fetchall()
        return total, [self._row(r, tolerant=True) for r in rows]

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

    def succeeded_backtests(self, alpha: str) -> list[dict[str, Any]]:
        """The succeeded backtests of ``alpha``, newest first, each with its dataset, profile
        and the ``range.symbols`` of its request (``None``: every symbol of the dataset). The
        symbols are read in SQL, so the request (which may hold the source) is never loaded."""
        with self._tx() as c:
            rows = c.execute(
                "SELECT id, dataset, profile, created, "
                "json_extract(request_json, '$.range.symbols') AS symbols "
                "FROM runs WHERE alpha = ? AND kind = 'backtest' AND state = 'succeeded' "
                "ORDER BY created DESC, rowid DESC",
                (alpha,),
            ).fetchall()
        out = []
        for row in rows:
            try:
                symbols = json.loads(row["symbols"]) if row["symbols"] else None
            except ValueError:  # a single text, not a list: json_extract gives it unquoted
                symbols = [row["symbols"]]
            out.append(
                {
                    **{k: row[k] for k in ("id", "dataset", "profile", "created")},
                    "symbols": symbols if isinstance(symbols, list) else None,
                }
            )
        return out

    def run_inputs(self, run_id: str) -> dict[str, Any] | None:
        """The inputs a run was keyed by (``config_json``: its profile, config and the rest), or
        None for a run stored without them."""
        with self._tx() as c:
            found = self._resolve(c, run_id)
            row = c.execute("SELECT config_json FROM runs WHERE id=?", (found,)).fetchone()
        if row is None or not row["config_json"]:
            return None
        inputs = json.loads(row["config_json"])
        return inputs if isinstance(inputs, dict) else None

    def get_series(self, run_id: str, name: str) -> Any | None:
        """The values of a stored series as they were stored, or None."""
        return self._series(run_id, name, series_forms.decoded)

    def get_series_table(self, run_id: str, name: str) -> Any | None:
        """A stored series as ``series.table`` reads it (a ``DataFrame`` for Parquet), or None."""
        return self._series(run_id, name, series_forms.table)

    def get_series_chart(self, run_id: str, name: str) -> bytes | None:
        """The chart index stored with a series (``series.chart_of``), or None."""
        return self._series(run_id, name, None)

    def _series(self, run_id: str, name: str, read: Any) -> Any | None:
        """``read(payload, format)`` of a stored series; with ``read`` None, its chart."""
        with self._tx() as c:
            found = self._resolve(c, run_id)
            row = c.execute(
                "SELECT payload, format, chart FROM run_series WHERE run_id=? AND name=?",
                (found, name),
            ).fetchone()
        if row is None or read is None:
            return bytes(row["chart"]) if row and row["chart"] is not None else None
        try:
            return read(row["payload"], row["format"])
        except ValueError as exc:
            if row["format"] in (None, series_forms.JSON, series_forms.PARQUET):
                raise
            raise StoreError(
                f"run '{found}' stores its series '{name}' in the format '{row['format']}', "
                "which this version of the store cannot read. Upgrade vector-trading."
            ) from exc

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

    def add_step(self, run_id: str, row: dict[str, Any]) -> None:
        """Write one finished step of a running optimization as its ``run_steps`` row (no rank
        yet). Nothing is written once the run is no longer ``running``, and a step already
        written, by its index or its parameter set, is kept."""
        with self._tx() as c:
            c.execute(ADD_STEP, {"run_id": run_id, **row})

    def trials(self, run_id: str) -> list[dict[str, Any]]:
        """The ``run_steps`` rows of a run as step records, in index order: while an
        optimization runs, the steps it has finished, unranked; ``train`` and ``test`` are
        the values of the objective of its request."""
        with self._tx() as c:
            found = self._resolve(c, run_id)
            run = c.execute("SELECT request_json FROM runs WHERE id=?", (found,)).fetchone()
            rows = c.execute(
                "SELECT * FROM run_steps WHERE run_id=? ORDER BY idx", (found,)
            ).fetchall()
        if run is None:
            return []
        objective = json.loads(run["request_json"]).get("objective") or "sharpe_ratio"
        return [_trial(row, objective) for row in rows]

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
        """Delete a run. A run a saved strategy version names, its fit or a look at that fit's
        holdout, is refused (Spec 40 section 9.1)."""
        with self._tx() as c:
            found = self._resolve(c, run_id)
            pinned = c.execute(
                "SELECT strategy, version FROM strategy_versions WHERE fit_run = ? "
                "OR fit_run IN (SELECT fit_run FROM strategy_looks WHERE look_run = ?) "
                "ORDER BY strategy, version LIMIT 1",
                (found, found),
            ).fetchone()
            if pinned is not None:
                raise StoreError(
                    f"run '{found}' belongs to the strategy version {pinned[0]}@{pinned[1]}, "
                    "which never changes: it cannot be deleted."
                )
            return c.execute("DELETE FROM runs WHERE id=?", (found,)).rowcount > 0
