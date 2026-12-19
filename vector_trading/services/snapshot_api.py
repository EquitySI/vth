"""``SnapshotStore``: the run database as the Python API reads it (Spec 12 section 5.4).

It wraps the service ``Store`` (unchanged) and answers typed records: a run is a
:class:`RunRecord`, an optimization step a :class:`StepRecord`, and a listing a :class:`Page` of
them. Steps come from the ``steps`` series a finished optimization stores (also the only place a
run stored before version 2 has them), or from its ``run_steps`` rows while it runs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Generic, Self, TypeVar

from vector_trading.errors import ConfigError
from vector_trading.services.store import KINDS, STEP_COLUMNS, Store, step_value


@dataclass(frozen=True)
class RunRecord:
    """One stored run: its facts, its request and, once it ended, its results."""

    id: str
    kind: str
    state: str
    created: str
    alpha: str | None = None
    dataset: str | None = None
    profile: str | None = None
    source_hash: str | None = None
    dataset_fingerprint: str | None = None
    config_hash: str | None = None
    engine_version: str | None = None
    duration_ms: int | None = None
    error: str | None = None
    request: dict[str, Any] = field(default_factory=dict, hash=False)
    metrics: dict[str, Any] | None = field(default=None, hash=False)
    diagnostics: dict[str, Any] | None = field(default=None, hash=False)
    events: list[dict[str, Any]] | None = field(default=None, hash=False)

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> RunRecord:
        values: dict[str, Any] = {name: row.get(name) for name in cls.__dataclass_fields__}
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class StepRecord:
    """One combination of an optimization: ``train`` and ``test`` are the objective in each
    period, ``rank`` is ``None`` for a step that failed or is not ranked yet."""

    index: int
    params: dict[str, Any] = field(hash=False)
    rank: int | None = None
    eligible: bool = False
    trades: int | None = None
    train: float | None = None
    test: float | None = None
    error: str | None = None
    train_metrics: dict[str, Any] | None = field(default=None, hash=False)
    test_metrics: dict[str, Any] | None = field(default=None, hash=False)

    @classmethod
    def from_step(cls, step: Mapping[str, Any]) -> StepRecord:
        values: dict[str, Any] = {name: step.get(name) for name in cls.__dataclass_fields__}
        values["params"] = dict(step.get("params") or {})
        return cls(**values)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


T = TypeVar("T")


@dataclass(frozen=True)
class Page(Generic[T]):
    """One page of a listing: ``total`` counts every item that matches, on all pages."""

    items: list[T] = field(hash=False)
    page: int
    page_size: int
    total: int

    @property
    def pages(self) -> int:
        return -(-self.total // self.page_size)


def _since(value: date | datetime | str | None) -> str | None:
    """``since`` as the ``created`` text it compares with: a date is the first second of that
    UTC day, a datetime needs its time zone, a text is passed as it is."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ConfigError(f"since {value.isoformat()} has no time zone. Give one, as UTC.")
        moment = value.astimezone(UTC)
    else:
        moment = datetime(value.year, value.month, value.day, tzinfo=UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


class SnapshotStore:
    """The run database at ``path``. Open it, read it and close it (or use ``with``)."""

    def __init__(self, path: str | Path) -> None:
        self._store = Store(Path(path))

    def close(self) -> None:
        self._store.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close()

    def find_by_config_hash(self, config_hash: str) -> str | None:
        """The id of the newest succeeded run with this ``config_hash``, of any kind, or
        ``None``. A run that failed, was cancelled or still runs never matches."""
        found = {self._store.find_by_config_hash(config_hash, kind) for kind in sorted(KINDS)}
        runs = [self._store.get_run(run_id) for run_id in found if run_id is not None]
        newest = max(runs, key=lambda run: (run["created"], run["id"]), default=None)
        return None if newest is None else str(newest["id"])

    def get_run(self, run_id: str) -> RunRecord:
        """The run with this id or a unique prefix of it; ``StoreError`` when it is unknown or
        the prefix names more than one run."""
        return RunRecord.from_row(self._store.get_run(run_id))

    def list_runs(
        self,
        *,
        alpha: str | None = None,
        profile: str | None = None,
        kind: str | None = None,
        since: date | datetime | str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[RunRecord]:
        """The runs, newest first. ``alpha``, ``profile`` and ``kind`` match exactly; ``since``
        keeps the runs created at or after it."""
        total, rows = self._store.list_runs(
            alpha=alpha,
            profile=profile,
            kind=kind,
            since=_since(since),
            page=page,
            page_size=page_size,
        )
        return Page([RunRecord.from_row(row) for row in rows], page, page_size, total)

    def list_steps(
        self,
        run_id: str,
        *,
        order_by: str = "rank",
        descending: bool = False,
        min_trades: int | None = None,
        eligible_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[StepRecord]:
        """The steps of an optimization ordered by ``order_by``, one of ``STEP_COLUMNS``. A step
        without a value for it comes last either way; equal values keep the step order."""
        if order_by not in STEP_COLUMNS:
            raise ConfigError(
                f"order_by '{order_by}' is not a step column. Use one of {', '.join(STEP_COLUMNS)}."
            )
        found = self._store.get_run(run_id)["id"]
        if self._store.get_series(found, "steps") is not None:
            total, steps = self._store.list_steps(
                found, order_by, descending, min_trades or 0, eligible_only, page, page_size
            )
        else:
            total, steps = _page_of(
                self._store.trials(found),
                order_by,
                descending,
                min_trades or 0,
                eligible_only,
                page,
                page_size,
            )
        return Page([StepRecord.from_step(step) for step in steps], page, page_size, total)

    def get_artifact(
        self, run_id: str, params_hash: str, variant: str, artifact_type: str
    ) -> bytes:
        """One stored artifact of a run; ``StoreError`` when it has none of that name."""
        return self._store.get_artifact(run_id, params_hash, variant, artifact_type)

    def list_artifacts(self, run_id: str) -> list[dict[str, str]]:
        """``{params_hash, variant, artifact_type, format}`` of each artifact of a run."""
        return self._store.list_artifacts(run_id)

    def get_series(self, run_id: str, name: str) -> Any | None:
        """A stored series of a run (``equity``, ``trades``, ``positions``, ``steps``), or
        ``None``."""
        return self._store.get_series(run_id, name)

    def backtest_summaries(self) -> list[dict[str, Any]]:
        """Every backtest of a registered alpha, newest first, without its series."""
        return self._store.backtest_summaries()

    def create_run(self, run_id: str, kind: str, request: dict[str, Any], **facts: Any) -> None:
        """Store a new run in the state ``running`` (step 1 of the lifecycle)."""
        self._store.create_run(run_id, kind, request, **facts)

    def finish_run(self, run_id: str, state: str, duration_ms: int, **results: Any) -> None:
        """End a run with its state and results (step 2 of the lifecycle): ``metrics``,
        ``diagnostics``, ``events``, ``series``, ``error``, ``artifacts`` and ``steps``."""
        self._store.finish_run(run_id, state, duration_ms, **results)

    def delete_run(self, run_id: str) -> bool:
        """Delete a run and everything stored with it."""
        return self._store.delete_run(run_id)


def _page_of(
    steps: list[dict[str, Any]],
    order_by: str,
    descending: bool,
    min_trades: int,
    eligible_only: bool,
    page: int,
    page_size: int,
) -> tuple[int, list[dict[str, Any]]]:
    """One page of ``steps`` with the order and filters of ``Store.list_steps``."""
    if page < 1 or page_size < 1:
        raise ConfigError(f"page and page size start at 1, got {page} and {page_size}.")
    kept = [
        s
        for s in steps
        if (s.get("trades") or 0) >= min_trades and (s.get("eligible") or not eligible_only)
    ]
    kept.sort(key=lambda s: s.get("index") or 0)
    valued = [s for s in kept if step_value(s, order_by) is not None]
    missing = [s for s in kept if step_value(s, order_by) is None]
    valued.sort(key=lambda s: step_value(s, order_by), reverse=descending)
    start = (page - 1) * page_size
    ordered = valued + missing
    return len(ordered), ordered[start : start + page_size]
