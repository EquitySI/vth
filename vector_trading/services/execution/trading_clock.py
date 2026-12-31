"""The trading time of one run by an execution profile (Spec 44 section 9): the names only."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from vector_trading.services.execution.profiles.model import Timing

__all__ = ["Schedule", "due_qty", "schedule"]


@dataclass(frozen=True)
class Schedule:
    start: datetime
    pace: timedelta
    slices: int

    def elapsed(self, at: datetime) -> timedelta:
        return at - self.start

    def slice_at(self, at: datetime) -> int:
        return min(self.slices, self.elapsed(at) // self.pace + 1)


def schedule(timing: Timing, decided: datetime) -> Schedule | None:
    return Schedule(decided, timing.pace, -(-timing.window // timing.pace))


def due_qty(qty: Decimal, slice_: int, slices: int, step: Decimal) -> Decimal:
    return qty * slice_ / slices
