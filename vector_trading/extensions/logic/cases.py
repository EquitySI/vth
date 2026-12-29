"""The parents an execution package is asked about (Spec 43 section 5.2): seeded, so a printed seed
repeats a run, and close to the edges, because that is where a plan goes wrong.

Most parents are ones an algorithm can plan: on the step and on the tick, with room for their slices
and options that suit the quantity. ``off_step`` turns such a parent into one that must be refused.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol, TypeVar

from vector_trading.connectors.models import Constraints, Quote, Side
from vector_trading.services.execution.models import History, ParentOrder, Snapshot, Window

__all__ = ["Case", "Draws", "Shape", "cases", "off_step"]

T = TypeVar("T")

_SYMBOL = "BTCUSDT"
_DAY = datetime(2026, 1, 5, tzinfo=UTC)
_STEPS = ("1", "0.1", "0.001", "0.5", "5", "100", "0.00000001", "0.000000000001")
_TICKS = ("0.01", "0.5", "1", "0.000001", "5")
_LOTS = (5, 12, 60, 1_000, 1_000_000)
_PAST_DAYS = 6


class Draws(Protocol):
    """The part of ``random.Random`` the cases are drawn with."""

    def randint(self, a: int, b: int) -> int: ...

    def choice(self, seq: Sequence[T]) -> T: ...


@dataclass(frozen=True)
class Shape:
    """What an algorithm says about itself: its name, its options and whether it plans with bars."""

    name: str
    options: Mapping[str, str]
    history: bool = False


@dataclass(frozen=True)
class Case:
    """One parent with the market it is walked through."""

    parent: ParentOrder
    constraints: Constraints
    history: History
    first: datetime
    late: timedelta
    touch: bool
    reference: Decimal | None

    def snapshot(self, at: datetime) -> Snapshot:
        """What the runtime would show at ``at``: the plan's own constraints, never newer bars."""
        price = self.reference or self.parent.limit_price or self.constraints.tick_size
        quote = Quote(_SYMBOL, price, price + self.constraints.tick_size, *(Decimal(10),) * 2, at)
        return Snapshot(
            at=at,
            constraints=self.constraints,
            quote=quote if self.touch else None,
            history=self.history,
            reference_price=self.reference,
        )


def _options(rng: Draws, shape: Shape, qty: Decimal, step: Decimal, slots: int) -> dict[str, Any]:
    """Options of the declared kinds. A decimal is most often a clip: the quantity in a few parts,
    rounded up to the step. A text or an enum is left out: only its author knows its values."""
    options: dict[str, Any] = {}
    for key, kind in shape.options.items():
        if rng.randint(0, 9) == 0:
            continue
        if kind == "decimal":
            parts = rng.randint(1, max(2, slots))
            clip = -((qty / parts) // -step) * step
            odd = rng.choice((step, Decimal("0.5"), Decimal(1), clip + step / 2))
            options[key] = str(clip if rng.randint(0, 9) else odd)
        elif kind == "int":
            options[key] = rng.randint(1, max(2, slots))
    return options


def _draw(rng: Draws, shape: Shape, number: int) -> Case:
    step, tick = Decimal(rng.choice(_STEPS)), Decimal(rng.choice(_TICKS))
    qty = step * rng.randint(1, rng.choice(_LOTS))
    price = tick * rng.randint(1, rng.choice((20, 10_000)))
    slots = rng.randint(1, 8)
    seconds = rng.choice((1, 7, 60, 900))
    span = seconds * slots + rng.choice((0, 0, 1, seconds - 1))
    start = _DAY + timedelta(seconds=rng.randint(0, 86_399))
    interval = None if rng.randint(0, 4) == 0 else timedelta(seconds=seconds)
    window = Window(start, start + timedelta(seconds=span), interval)
    limit = price if rng.randint(0, 1) else None
    history: History = ()
    if shape.history:
        every = timedelta(seconds=seconds)
        history = tuple(
            (start - timedelta(days=day) + every * (slot + 1), price, Decimal(rng.randint(1, 50)))
            for day in range(_PAST_DAYS, 0, -1)
            for slot in range(slots)
        )
    parent = ParentOrder(
        parent_id=f"case-{number}",
        account="fake:main",
        symbol=_SYMBOL,
        side=rng.choice((Side.BUY, Side.SELL)),
        qty=qty,
        limit_price=limit,
        window=window,
        algo=shape.name,
        options=_options(rng, shape, qty, step, slots),
    )
    constraints = Constraints(
        symbol=_SYMBOL,
        tick_size=tick,
        step_size=step,
        min_qty=rng.choice((step, step, Decimal(0), step * 3, step * 3 / 2)),
        max_qty=qty * rng.choice((1, 10)),
        min_notional=rng.choice((Decimal(0), Decimal(0), step * price, Decimal(10))),
    )
    return Case(
        parent=parent,
        constraints=constraints,
        history=history,
        first=start + timedelta(seconds=rng.choice((0, 0, -1, -seconds, span // 2))),
        late=timedelta(microseconds=rng.choice((0, 0, 1, 250_000, 1_000_000 * seconds))),
        touch=bool(rng.randint(0, 3)),
        reference=rng.choice((price, price, price + tick, None)),
    )


def _known(shape: Shape, limit: Decimal | None) -> Case:
    """The example of the rule itself: quantity 1.0 at step 0.1 (Spec 43 section 3, PKG-EXE-R2)."""
    start = _DAY + timedelta(hours=9)
    clip = {key: "0.5" for key, kind in shape.options.items() if kind == "decimal"}
    window = Window(start, start + timedelta(minutes=30), timedelta(minutes=15))
    parent = ParentOrder(
        "case-0", "fake:main", _SYMBOL, Side.BUY, Decimal("1.0"), limit, window, shape.name, clip
    )
    numbers = (Decimal(text) for text in ("0.01", "0.1", "0.1", "1000", "10"))
    constraints = Constraints(_SYMBOL, *numbers)
    return Case(parent, constraints, (), start, timedelta(0), True, Decimal(100))


def cases(rng: Draws, shape: Shape, count: int) -> Iterator[Case]:
    """``count`` cases for one algorithm: the known example without and with a limit, then drawn."""
    for number in range(count):
        if number < 2 and not shape.history:
            yield _known(shape, Decimal(100) if number else None)
        else:
            yield _draw(rng, shape, number)


def off_step(rng: Draws, case: Case) -> Case:
    """The same parent with a part of one step more: an algorithm must refuse it."""
    part = case.constraints.step_size * rng.choice((5, 1, 9)) / 10
    return replace(case, parent=replace(case.parent, qty=case.parent.qty + part))
