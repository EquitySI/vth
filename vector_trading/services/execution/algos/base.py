"""The pure ``ExecutionAlgo`` protocol and the option rules of Spec 35 sections 4 and 8."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from vector_trading.connectors.models import Constraints
from vector_trading.services.execution.models import (
    Decision,
    ParentOrder,
    ParentState,
    Slice,
    Snapshot,
)

__all__ = ["EXEC_CONTRACT_REVISION", "ExecutionAlgo"]

#: The execution algorithm contract this core implements (Spec 35 section 12).
EXEC_CONTRACT_REVISION = 1


class ExecutionAlgo(Protocol):
    """One scheduling algorithm: pure plan and decide, no connector, service, clock or I/O."""

    name: str
    version: str
    options_schema: Mapping[str, str]
    contract_revision: int

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        """Refuse a parent that cannot be planned; ``EXEC_PARAM`` names the field."""

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        """Return the whole parent up front, deterministically."""

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        """Return exactly one ``Send``, ``Wait``, ``Finish`` or ``Refuse``."""
