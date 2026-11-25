"""``vwap``: TWAP's grid with weights from the prior sessions' volume profile (section 8)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from decimal import ROUND_DOWN, Decimal
from types import MappingProxyType
from typing import Any

from vector_trading.connectors.models import Constraints
from vector_trading.services.execution.algos.base import EXEC_CONTRACT_REVISION, HistoryPlanner
from vector_trading.services.execution.algos.common import (
    check_parent,
    grid,
    parse_options,
    resolve_standard,
    uniform_weights,
    vwap_slices,
)
from vector_trading.services.execution.errors import (
    ExecutionNoProfile,
    ExecutionParam,
    ExecutionSliceTooSmall,
)
from vector_trading.services.execution.models import (
    Bar,
    Decision,
    Finish,
    History,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Slice,
    Snapshot,
    Wait,
)
from vector_trading.services.execution.plan import floor_to_step

__all__ = ["VwapAlgo", "profile_weights"]

_WEIGHT_PLACES = Decimal("1e-18")
_DEFAULT_LOOKBACK = 5
_MAX_LOOKBACK = 20
_MIN_SESSIONS = 3


def profile_weights(
    parent: ParentOrder, history: tuple[Bar, ...], lookback_days: int
) -> tuple[tuple[Decimal, ...], int]:
    """The normalized bucket weights and the usable-session count of one parent.

    Only bars strictly before ``window.start`` are read and only prior UTC dates count as
    sessions, so the profile is closed and causal (Spec 06 section 5). A session is usable when
    it has at least one bar in one of the parent's buckets; an empty bucket in a usable session
    is ``EXEC_NO_PROFILE`` with the bucket indexes.
    """
    window_interval = parent.window.require_interval("vwap")
    n = int((parent.window.end - parent.window.start) // window_interval)
    interval = int(window_interval.total_seconds())
    start = parent.window.start
    start_time = start.timetz()
    by_date: dict[date, list[Bar]] = {}
    for bar_at, _close, volume in history:
        if bar_at >= start or bar_at.date() >= start.date():
            continue
        by_date.setdefault(bar_at.date(), []).append((bar_at, _close, volume))
    dates = sorted(by_date, reverse=True)
    sessions: list[list[Decimal]] = []
    empty: set[int] = set()
    for session_date in dates:
        bucket_start = datetime.combine(session_date, start_time)
        if bucket_start.tzinfo is None:  # pragma: no cover - timetz() keeps UTC for a Window
            bucket_start = bucket_start.replace(tzinfo=UTC)
        volumes = [Decimal("0")] * n
        seen = [False] * n
        for bar_at, _close, volume in by_date[session_date]:
            seconds = int((bar_at - bucket_start).total_seconds())
            if seconds <= 0 or seconds > n * interval:
                continue
            index = (seconds - 1) // interval
            volumes[index] += volume
            seen[index] = True
        if not any(seen):
            continue
        for index, present in enumerate(seen):
            if not present or volumes[index] <= 0:
                empty.add(index)
        sessions.append(volumes)
        if len(sessions) >= lookback_days:
            break
    if len(sessions) < _MIN_SESSIONS:
        raise ExecutionNoProfile(
            f"algorithm 'vwap' needs at least {_MIN_SESSIONS} prior sessions for "
            f"{parent.symbol}, found {len(sessions)}; use --fallback twap or a later window.",
            details={
                "symbol": parent.symbol,
                "sessions": len(sessions),
                "empty_buckets": sorted(empty),
            },
        )
    if empty:
        raise ExecutionNoProfile(
            f"algorithm 'vwap' found an empty volume bucket for {parent.symbol} at "
            f"{', '.join(str(item) for item in sorted(empty))}; use --fallback twap.",
            details={
                "symbol": parent.symbol,
                "sessions": len(sessions),
                "empty_buckets": sorted(empty),
            },
        )
    count = Decimal(len(sessions))
    means = [
        sum((session[index] for session in sessions), Decimal("0")) / count for index in range(n)
    ]
    total = sum(means, Decimal("0"))
    if total <= 0:
        raise ExecutionNoProfile(
            f"algorithm 'vwap' read no volume for {parent.symbol} in the prior sessions; "
            "use --fallback twap.",
            details={
                "symbol": parent.symbol,
                "sessions": len(sessions),
                "empty_buckets": list(range(n)),
            },
        )
    weights = [(mean / total).quantize(_WEIGHT_PLACES, rounding=ROUND_DOWN) for mean in means[:-1]]
    weights.append(Decimal("1") - sum(weights, Decimal("0")))
    return tuple(weights), len(sessions)


class VwapAlgo:
    """Weights from the prior ``lookback_days`` sessions; an explicit ``fallback=twap``."""

    name = "vwap"
    version = "1.0.0"
    options_schema: Mapping[str, str] = MappingProxyType(
        {"lookback_days": "int", "fallback": "enum"}
    )
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history: HistoryPlanner | None

    def __init__(self) -> None:
        """Bind the optional history-aware planner once; the algorithm stays stateless."""
        self.plan_with_history = self._plan_with_history

    def _options(self, parent: ParentOrder) -> tuple[int, str | None]:
        values = parse_options(self.name, self.options_schema, parent.options)
        lookback = values.get("lookback_days", _DEFAULT_LOOKBACK)
        if not isinstance(lookback, int) or not 1 <= lookback <= _MAX_LOOKBACK:
            raise ExecutionParam(
                f"option 'lookback_days' of 'vwap' must be an int between 1 and "
                f"{_MAX_LOOKBACK}, got {lookback!r}.",
                details={"field": "lookback_days", "value": str(lookback)},
            )
        fallback = values.get("fallback")
        if fallback is not None and fallback != "twap":
            raise ExecutionParam(
                f"option 'fallback' of 'vwap' must be 'twap', got {fallback!r}.",
                details={"field": "fallback", "value": str(fallback)},
            )
        return lookback, fallback

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        self._options(parent)
        check_parent(parent, constraints)
        grid(parent, self.name)

    def _weights(
        self, parent: ParentOrder, history: tuple[Bar, ...]
    ) -> tuple[tuple[Decimal, ...], str]:
        lookback, fallback = self._options(parent)
        if fallback == "twap":
            try:
                weights, _ = profile_weights(parent, history, lookback)
            except ExecutionNoProfile:
                return uniform_weights(parent.window.slices), "uniform"
            return weights, "volume"
        weights, _ = profile_weights(parent, history, lookback)
        return weights, "volume"

    def profile(self, parent: ParentOrder, history: tuple[Bar, ...]) -> str:
        """``touch`` is never this algorithm's; a real profile is ``volume``, a fallback uniform."""
        return self._weights(parent, history)[1]

    def profile_error_details(self, parent: ParentOrder, snapshot: Snapshot) -> dict[str, Any]:
        """The ``EXEC_NO_PROFILE`` details the runtime reports when ``decide`` refuses."""
        lookback, _fallback = self._options(parent)
        try:
            profile_weights(parent, snapshot.history, lookback)
        except ExecutionNoProfile as error:
            return dict(error.details)
        return {"symbol": parent.symbol, "sessions": None, "empty_buckets": []}

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        """Without history there is no profile; ``plan_with_history`` is the runtime's path."""
        _lookback, fallback = self._options(parent)
        if fallback != "twap":
            raise ExecutionNoProfile(
                f"algorithm 'vwap' cannot plan {parent.symbol} without its volume history; "
                "use --fallback twap or run the executor source.",
                details={"symbol": parent.symbol, "sessions": 0, "empty_buckets": []},
            )
        return vwap_slices(
            parent,
            constraints,
            uniform_weights(parent.window.slices),
            algo=self.name,
            price_rule=PriceRule.LIMIT if parent.limit_price is not None else PriceRule.MARKET,
            price=parent.limit_price,
        )

    def _plan_with_history(
        self, parent: ParentOrder, constraints: Constraints, history: History
    ) -> tuple[Slice, ...]:
        """The persisted plan: the volume profile, or the explicit uniform fallback."""
        weights, _profile = self._weights(parent, history)
        return vwap_slices(
            parent,
            constraints,
            weights,
            algo=self.name,
            price_rule=PriceRule.LIMIT if parent.limit_price is not None else PriceRule.MARKET,
            price=parent.limit_price,
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        parent = state.parent
        interval = parent.window.require_interval(self.name)
        n = int((parent.window.end - parent.window.start) // interval)
        index = state.next_index
        if index >= n:
            return Finish("plan-complete")
        if snapshot.at >= parent.window.end:
            return Finish("window-end")
        due = parent.window.start + interval * index
        if snapshot.at < due:
            return Wait(due)
        try:
            weights, _profile = self._weights(parent, snapshot.history)
        except ExecutionNoProfile as error:
            return Refuse(error.code, str(error))
        step = snapshot.constraints.step_size
        if index == n - 1:
            allocated = sum(
                (floor_to_step(parent.qty * weight, step) for weight in weights[:-1]),
                Decimal("0"),
            )
            qty = parent.qty - allocated
        else:
            qty = floor_to_step(parent.qty * weights[index], step)
        if qty <= 0 or qty < snapshot.constraints.min_qty:
            refusal = ExecutionSliceTooSmall(
                f"algorithm 'vwap' plans a slice of {qty} for {parent.symbol}, below min_qty "
                f"{snapshot.constraints.min_qty}; use a longer --interval or a larger parent.",
                details={
                    "qty": str(qty),
                    "n": n,
                    "min_qty": str(snapshot.constraints.min_qty),
                    "min_notional": str(snapshot.constraints.min_notional),
                },
            )
            return Refuse(refusal.code, str(refusal))
        slice_ = Slice(
            index=index,
            due_at=due,
            qty=qty,
            price_rule=PriceRule.LIMIT if parent.limit_price is not None else PriceRule.MARKET,
            price=parent.limit_price,
            weight=weights[index],
        )
        return resolve_standard(parent, slice_, snapshot, planned_count=n)
