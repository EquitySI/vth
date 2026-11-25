"""The pure ``ExecutionAlgo`` protocol and its optional history-aware planner (Spec 35 §4)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol

from vector_trading.connectors.models import Constraints
from vector_trading.services.execution.models import (
    Decision,
    History,
    ParentOrder,
    ParentState,
    Slice,
    Snapshot,
)

__all__ = ["EXEC_CONTRACT_REVISION", "ExecutionAlgo", "HistoryPlanner", "history_planner"]

#: The execution algorithm contract this core implements (Spec 35 section 12).
EXEC_CONTRACT_REVISION = 1

#: The optional planner for algorithms whose slices depend on prior-session volume (VWAP).
HistoryPlanner = Callable[[ParentOrder, Constraints, History], tuple[Slice, ...]]


class ExecutionAlgo(Protocol):
    """One scheduling algorithm: pure plan and decide, no connector, service, clock or I/O."""

    name: str
    version: str
    options_schema: Mapping[str, str]
    contract_revision: int
    #: Declared, not probed: ``None`` (or absent for a structural implementation) means the
    #: runtime uses the required ``plan``; a callable receives the plan-time ``History``.
    plan_with_history: HistoryPlanner | None = None

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        """Refuse a parent that cannot be planned; ``EXEC_PARAM`` names the field."""

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        """Return the whole parent up front, deterministically."""

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        """Return exactly one ``Send``, ``Wait``, ``Finish`` or ``Refuse``."""


def history_planner(algo: ExecutionAlgo) -> HistoryPlanner | None:
    """The algorithm's optional history-aware planner, or ``None`` when it does not declare one."""
    planner = getattr(algo, "plan_with_history", None)
    return planner if callable(planner) else None
