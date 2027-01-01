"""The pure ``ExecutionAlgo`` protocol and its optional history-aware planner (Spec 35 §4)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Protocol

from vector_trading.connectors.models import Constraints
from vector_trading.services.execution.models import (
    Decision,
    History,
    ParentOrder,
    ParentState,
    Slice,
    Snapshot,
)

if TYPE_CHECKING:
    from vector_trading.services.execution.step_check import Step, StepView

__all__ = [
    "EXEC_CONTRACT_REVISION",
    "EXEC_MAX_CONTRACT_REVISION",
    "ExecutionAlgo",
    "HistoryPlanner",
    "SteppingAlgo",
    "history_planner",
    "methods_of",
    "needs_touch",
]

#: The execution algorithm contract of a class that has no ``next_step`` (Spec 35 section 12). A
#: class takes its revision from this name, so the number stays.
EXEC_CONTRACT_REVISION = 1
#: The highest contract that this core takes: it adds ``next_step``. Such a class writes the
#: number 2.
EXEC_MAX_CONTRACT_REVISION = 2

#: The optional planner for algorithms whose slices depend on the volume of prior sessions.
HistoryPlanner = Callable[[ParentOrder, Constraints, History], tuple[Slice, ...]]


class ExecutionAlgo(Protocol):
    """One scheduling algorithm: pure plan and decide, no connector, service, clock or I/O.

    One more field is optional: ``needs_touch = True`` says that it prices from the touch
    (:func:`needs_touch`). It is no member here, so an algorithm without it still has this type.
    """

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


class SteppingAlgo(ExecutionAlgo, Protocol):
    """An algorithm of contract revision 2: it can work an order by an execution profile too. All
    of revision 1 stays, and without a profile it runs by those methods as before."""

    def next_step(self, view: StepView) -> Step:
        """Return exactly one ``Place``, ``TakeBack``, ``Wait`` or ``Finish``; pure, like the rest.

        ``algos.pace.follow`` gives the whole answer for an even pace or for a curve."""


def methods_of(revision: int) -> tuple[str, ...]:
    """The methods that a class of this contract revision must have."""
    first = ("validate", "plan", "decide")
    return first if revision == EXEC_CONTRACT_REVISION else (*first, "next_step")


def history_planner(algo: ExecutionAlgo) -> HistoryPlanner | None:
    """The algorithm's optional history-aware planner, or ``None`` when it does not declare one."""
    planner = getattr(algo, "plan_with_history", None)
    return planner if callable(planner) else None


def needs_touch(algo: ExecutionAlgo) -> bool:
    """Whether the algorithm declares ``needs_touch = True``; absent means ``False``. The runtime
    then checks the quote before every child, and only such an algorithm may plan a touch price."""
    return getattr(algo, "needs_touch", False) is True
