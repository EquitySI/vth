"""The even pace of an execution profile (Spec 44 section 11): the names only."""

from __future__ import annotations

from vector_trading.services.execution.step_check import Place, StepView

__all__ = ["follow"]


def follow(view: StepView) -> Place:
    return Place(view.due - view.filled, view.ask, cross=True)
