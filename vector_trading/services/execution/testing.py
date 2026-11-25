"""In-process test helpers: a fake clock, a scripted source and a pure decision walk.

Spec 35 section 5: every algorithm has a table-driven test on ``run_algo`` with no network and
no ``sleep``; the clock is advanced by the caller.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal

from vector_trading.connectors.models import Constraints, OrderStatus
from vector_trading.services.execution.algos import ExecutionAlgo
from vector_trading.services.execution.errors import ExecutionParam
from vector_trading.services.execution.models import (
    Bar,
    ChildState,
    Decision,
    Finish,
    ParentOrder,
    ParentState,
    Refuse,
    Send,
    Snapshot,
    Wait,
)
from vector_trading.services.execution.plan import validate_plan

__all__ = ["FakeClock", "ScriptedSource", "run_algo"]


class FakeClock:
    """A clock tests move by hand; ``sleep_until`` advances it and never sleeps."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> datetime:
        """Move the clock by ``timedelta(**delta)`` and return the new reading."""
        self.now += timedelta(**delta)
        return self.now

    def set(self, now: datetime) -> datetime:
        """Jump to an exact instant and return it."""
        self.now = now
        return self.now

    async def sleep_until(self, at: datetime) -> None:
        """The runtime's sleeper: advance exactly to ``at``; a past instant cannot progress."""
        if at <= self.now:
            raise ValueError(f"sleep_until({at!r}) is not after {self.now!r}.")
        self.now = at


class ScriptedSource:
    """A ``MarketSource`` over a fixed snapshot list keyed by time; no I/O."""

    def __init__(
        self,
        snapshots: Sequence[Snapshot],
        constraints: Constraints | None = None,
        history: tuple[Bar, ...] = (),
    ) -> None:
        if not snapshots and constraints is None:
            raise ValueError("a ScriptedSource needs snapshots or constraints.")
        self.snapshots = tuple(snapshots)
        self._constraints = constraints or self.snapshots[0].constraints
        self._history = history or (self.snapshots[0].history if self.snapshots else ())

    async def constraints(self, target: str, symbol: str) -> Constraints:
        """The fixed constraints."""
        del target, symbol
        return self._constraints

    async def history(self, target: str, symbol: str, *, before: datetime) -> tuple[Bar, ...]:
        """The fixed bars strictly before ``before``."""
        del target, symbol
        return tuple(item for item in self._history if item[0] < before)

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Snapshot:
        """The latest scripted snapshot at or before ``at``; a gap is a test error."""
        del target, symbol
        chosen: Snapshot | None = None
        for item in self.snapshots:
            if item.at <= at:
                chosen = item
        if chosen is None:
            raise ExecutionParam(
                f"the scripted source has no snapshot at or before {at.isoformat()}.",
                details={"field": "snapshot"},
            )
        return chosen


def run_algo(
    algo: ExecutionAlgo, parent: ParentOrder, snapshots: Sequence[Snapshot]
) -> list[Decision]:
    """Plan once, then one decision per snapshot; stop at ``Finish`` or ``Refuse``.

    ``Wait`` decisions are recorded as they are: the caller supplies snapshots at or after the
    due times. No network, no clock and no sleep is involved.
    """
    if not snapshots:
        raise ValueError("run_algo needs at least one snapshot.")
    constraints = snapshots[0].constraints
    algo.validate(parent, constraints)
    planner = getattr(algo, "plan_with_history", None)
    if callable(planner):
        slices = planner(parent, constraints, snapshots[0].history)
    else:
        slices = algo.plan(parent, constraints)
    validate_plan(parent, slices, algo.name)
    decisions: list[Decision] = []
    children: list[ChildState] = []
    next_index = 0
    for snapshot in snapshots:
        state = ParentState(
            parent=parent,
            attempt=1,
            children=tuple(children),
            filled_qty=Decimal("0"),
            remaining_qty=parent.qty,
            next_index=next_index,
        )
        decision = algo.decide(snapshot, state)
        decisions.append(decision)
        if isinstance(decision, Wait):
            if decision.until <= snapshot.at:
                raise AssertionError(f"Wait({decision.until!r}) is not after {snapshot.at!r}.")
            continue
        if isinstance(decision, Send):
            child = decision.child
            expected = slices[next_index] if next_index < len(slices) else None
            if expected is None or child.index != expected.index or child.qty != expected.qty:
                raise AssertionError(
                    f"Send child {child.index} qty {child.qty} does not match slice {next_index}."
                )
            children.append(
                ChildState(
                    index=child.index,
                    client_order_id=f"{parent.parent_id}-{child.index:04d}",
                    qty=child.qty,
                    price=child.price,
                    status=OrderStatus.NEW,
                )
            )
            next_index += 1
            continue
        if isinstance(decision, (Finish, Refuse)):
            break
    return decisions
