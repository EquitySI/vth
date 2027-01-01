"""The runs by an execution profile that a package of contract revision 2 is asked about (Spec 43
section 5.2): ``PKG-EXE-R4`` and ``PKG-EXE-R5``.

A run is walked look by look, as the core walks it: the core makes the view, the package answers
from its own process, and the core's own ``ask`` judges the step. No rule is written here a second
time. In the first kind of run anything may happen to an order and to the quote. In the second kind
every order fills at once, and nothing but the pace holds the order back.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Final, cast

from vector_trading.connectors.models import Constraints, Quote, Side
from vector_trading.extensions.logic import step_wire
from vector_trading.extensions.logic.cases import Draws, Shape, _options
from vector_trading.extensions.logic.report import BROKEN, NOT_PROVED
from vector_trading.services.execution.algos.base import SteppingAlgo
from vector_trading.services.execution.models import Finish, ParentOrder, Wait, Window
from vector_trading.services.execution.profiles.model import (
    Algorithm,
    ExecutionProfile,
    Hours,
    LatestEnd,
    OptionValue,
    Price,
    Size,
    Span,
    Timing,
    VolumeShare,
)
from vector_trading.services.execution.rules import Fill, Work, WorkOrder
from vector_trading.services.execution.step_check import (
    Place,
    RefusedStep,
    Step,
    StepView,
    TakeBack,
    _may_not_rest,
    ask,
)
from vector_trading.services.execution.trading_clock import Schedule, schedule

__all__ = ["ENDS", "STEP", "STEP_RULES", "Run", "known_run", "run_case", "walk"]

STEP: Final = "PKG-EXE-R4"
ENDS: Final = "PKG-EXE-R5"
STEP_RULES: Final = (STEP, ENDS)

_SYMBOL = "BTCUSDT"
_DAY = datetime(2026, 1, 5, tzinfo=UTC)
_SECOND = timedelta(seconds=1)
_MINUTE = timedelta(minutes=1)
_TRIES = 50
_ZONES = ("UTC", "Asia/Ho_Chi_Minh", "America/New_York")
_SESSIONS = (Span(9 * 60, 11 * 60 + 30), Span(13 * 60, 14 * 60 + 30))
_PAUSE = Span(10 * 60, 10 * 60 + 15)
_BAD_VALUE = (ArithmeticError, KeyError, TypeError, ValueError)

#: What the walk calls: the question for a view, and the finding ``(rule, message, state)``.
Question = Callable[[StepView], dict[str, Any]]
Found = Callable[[str, str, str], None]


@dataclass(frozen=True)
class Run:
    """One run: its profile, its time, the order at the start, and the parent that ``validate`` is
    asked about first. ``smooth``: every order fills at once."""

    profile: ExecutionProfile
    plan: Schedule
    work: Work
    parent: ParentOrder
    smooth: bool

    def about(self) -> str:
        """For a finding."""
        timing, work = self.profile.timing, self.work
        limit = "no limit" if work.limit_price is None else f"limit {work.limit_price}"
        options = dict(self.parent.options)
        return (
            f"{work.side.value} {work.qty} at step {work.constraints.step_size}, {limit}, "
            f"{self.plan.slices} slices every {timing.pace}, largest "
            f"{self.profile.size.share_of_order}" + (f", options {options}" if options else "")
        )


# ---------------------------------------------------------------------- the runs


def _run(
    shape: Shape,
    number: int,
    timing: Timing,
    price: Price,
    size: Size,
    work: Work,
    options: dict[str, Any],
    *,
    smooth: bool,
) -> Run | None:
    """The run, or ``None`` when no trading time is left for it."""
    plan = schedule(timing, work.at)
    if plan is None:
        return None
    kinds: dict[str, OptionValue] = {
        name: Decimal(value) if shape.options.get(name) == "decimal" else value
        for name, value in options.items()
    }
    profile = ExecutionProfile(
        id=f"case-{number}",
        version="1.0.0",
        title="A case",
        summary="A case of the logic check.",
        algorithm=Algorithm(shape.name, "1", kinds),
        timing=timing,
        price=price,
        size=size,
        max_quote_age=timedelta(seconds=3),
        values={},
    )
    window = Window(plan.start, max(plan.end, plan.start + timing.pace), timing.pace)
    parent = ParentOrder(
        parent_id=f"step-{number}",
        account="fake:main",
        symbol=_SYMBOL,
        side=work.side,
        qty=work.qty,
        limit_price=work.limit_price,
        window=window,
        algo=shape.name,
        options=options,
    )
    return Run(profile, plan, replace(work, at=plan.start), parent, smooth)


def known_run(shape: Shape, *, smooth: bool) -> Run:
    """The examples of the two rules: an order of 10 at step 1 in 10 minutes, a slice a minute."""
    timing = Timing(
        hours=None,
        window=10 * _MINUTE,
        pace=_MINUTE,
        latest_end=LatestEnd(14 * _MINUTE, None),
        pauses=(),
        at_end="last-order",
        last_order_before=_MINUTE,
    )
    one = Decimal(1)
    rules = Constraints(_SYMBOL, Decimal("0.1"), one, one, Decimal(0), Decimal(0))
    share = one if smooth else Decimal("0.1")
    at = _DAY + timedelta(hours=9)
    quote = Quote(_SYMBOL, Decimal(1500), Decimal("1500.1"), Decimal(5), Decimal(5), at)
    work = Work(at, Side.BUY, Decimal(10), None, rules, quote)
    clip = {name: "1" for name, kind in shape.options.items() if kind == "decimal"}
    price, size = Price("passive", 20 * _SECOND, 1), Size(share, None, None)
    run = _run(shape, 0, timing, price, size, work, clip, smooth=smooth)
    assert run is not None  # noqa: S101 - always has time left
    return run


def run_case(rng: Draws, shape: Shape, number: int, *, smooth: bool) -> Run:
    """A drawn run: near an opening, a pause, a break and the last close more often than not. It is
    the known one when no draw leaves trading time."""
    for _ in range(_TRIES):
        run = _drawn(rng, shape, number, smooth=smooth)
        if run is not None and (not smooth or _has_room(run.plan)):
            return run
    return known_run(shape, smooth=smooth)


def _has_room(plan: Schedule) -> bool:
    """Whether an order may still rest, inside the window, once the last slice is due. It may not
    where only a pause, closed hours or a last second are left before the window is over."""
    due = plan.moment((plan.slices - 1) * plan.pace)
    return any(
        not _may_not_rest(plan, at) and plan.elapsed(at) <= plan.window
        for at in (max(start, due) for start, _ in plan.pieces)
    )


def _drawn(rng: Draws, shape: Shape, number: int, *, smooth: bool) -> Run | None:
    pace = rng.choice((1, 7, 60, 300)) * _SECOND
    slots = rng.randint(1, 8)
    window = pace * slots - rng.choice((0, 0, 1)) * (pace // 2)
    always = rng.randint(0, 3) == 0
    after = window + rng.choice((0, 1, 60, 600)) * _SECOND
    before = rng.choice((None, timedelta(0), 5 * _MINUTE, 95 * _MINUTE))
    kept = rng.choice((None, pace, pace * 2))
    timing = Timing(
        hours=None if always else Hours(rng.choice(_ZONES), tuple(range(7)), _SESSIONS),
        window=window,
        pace=pace,
        latest_end=LatestEnd(after, None if always else before),
        pauses=(_PAUSE,) if not always and rng.randint(0, 1) else (),
        at_end="cancel" if kept is None else "last-order",
        last_order_before=kept,
    )
    first = rng.choice(("passive", "passive", "cross"))
    rest = pace / rng.choice((1, 1, 2)) if first == "passive" else None
    price = Price(cast(Any, first), rest, rng.choice((None, 1, 2)))
    step, tick = Decimal(rng.choice(("1", "0.001", "100"))), Decimal(rng.choice(("0.1", "5")))
    qty = step * rng.randint(1, rng.choice((5, 40, 1000)))
    at_price = tick * rng.randint(2, 5_000)
    share = VolumeShare(Decimal("0.1"), 5 * _MINUTE) if rng.randint(0, 3) == 0 else None
    size = Size(
        share_of_order=Decimal(rng.choice(("0.1", "0.35", "1"))),
        value=qty * at_price / 2 if rng.randint(0, 3) == 0 else None,
        volume_share=share,
    )
    least = step * rng.choice((1, 1, 2, 3))
    value = step * at_price * rng.choice((0, 0, 1))
    limit = rng.choice((None, None, at_price, at_price + tick, at_price - tick))
    if smooth:
        size, least, value, limit = Size(Decimal(1), None, None), step, Decimal(0), None
    decided = _DAY + timedelta(seconds=rng.randint(0, 86_399))
    if not always and rng.randint(0, 3):
        zone = {"UTC": 0, "Asia/Ho_Chi_Minh": 7, "America/New_York": -5}
        assert timing.hours is not None  # noqa: S101 - not always
        near = rng.choice((540, 600, 615, 690, 780, 865)) * _MINUTE
        near += rng.randint(-600, 60) * _SECOND
        decided = _DAY + near - timedelta(hours=zone[timing.hours.timezone])
    rules = Constraints(_SYMBOL, tick, step, least, qty * rng.choice((0, 1)), value)
    bars = tuple(
        (decided.replace(second=0) + _MINUTE * minute, at_price, step * rng.randint(0, 200))
        for minute in range(-5, 60)
    )
    work = Work(
        at=decided,
        side=rng.choice((Side.BUY, Side.SELL)),
        qty=qty,
        limit_price=limit,
        constraints=rules,
        quote=Quote(_SYMBOL, at_price, at_price + tick, Decimal(10), Decimal(10), decided),
        bars=bars if share else (),
        bars_since=_DAY - timedelta(days=9) if share else None,
    )
    options = _options(rng, shape, qty, step, slots)
    return _run(shape, number, timing, price, size, work, options, smooth=smooth)


# ---------------------------------------------------------------------- the walk


@dataclass
class _Package:
    """The package as an algorithm: ``ask`` calls it like any other. What stopped the process is
    kept, because ``ask`` takes every exception for one of the algorithm."""

    question: Question
    stopped: BaseException | None = None
    said: str = ""

    def next_step(self, view: StepView) -> Step:
        self.said = ""
        try:
            answer = self.question(view)
        except BaseException as error:
            self.stopped = error
            raise
        if "error" in answer:
            self.said = f"next_step raised {answer['error']}: {answer.get('message', '')}"
            raise RuntimeError
        try:
            step = step_wire.read_step(answer["step"])
        except _BAD_VALUE as error:
            self.said = f"next_step returned a value the core refuses: {error}"
            raise
        if step is None:
            self.said = f"next_step gave a {answer['step']['other']}, none of the four steps"
            raise TypeError
        return step


@dataclass
class _Desk:
    """The orders of a run and what becomes of them."""

    rng: Draws
    run: Run
    at: datetime
    qty: Decimal
    orders: list[WorkOrder] = field(default_factory=list)

    @property
    def filled(self) -> Decimal:
        return sum((order.filled for order in self.orders), Decimal(0))

    def work(self) -> Work:
        """What the core knows at this look."""
        work, tick = self.run.work, self.run.work.constraints.tick_size
        quote = work.quote
        assert quote is not None  # noqa: S101 - every run is made with one
        quote = replace(quote, at=self.at)
        if not self.run.smooth:
            moved = tick * self.rng.choice((0, 0, 0, 1, -1))
            if quote.bid + moved > 0:
                quote = replace(quote, bid=quote.bid + moved, ask=quote.ask + moved)
            quote = replace(quote, at=self.at - self.rng.choice((0, 0, 0, 1, 4)) * _SECOND)
        return replace(work, at=self.at, qty=self.qty, quote=quote, orders=tuple(self.orders))

    def act(self, step: Step) -> None:
        """Do what the step says, and let some time go by."""
        if isinstance(step, Place):
            self._place(step)
        elif isinstance(step, TakeBack):
            self.orders = [
                replace(order, state=self.rng.choice(("settled", "settled", "unknown")))
                if order.client_order_id == step.client_order_id
                else order
                for order in self.orders
            ]
        elif isinstance(step, Wait):
            early = not self.run.smooth and self.rng.randint(0, 2) == 0
            self.at = self.at + (step.until - self.at) / (2 if early else 1)
        if not self.run.smooth:
            self.at += self.rng.choice((0, 0, 1)) * _SECOND
            self._happen()

    def _place(self, step: Place) -> None:
        name, now = f"case-{len(self.orders)}", self.at
        order = WorkOrder(name, now, step.qty, step.price, step.price, "open", cross=step.cross)
        if self.run.smooth or step.cross:
            order = self._fill(order, whole=self.run.smooth or bool(self.rng.randint(0, 2)))
            lost = not self.run.smooth and self.rng.randint(0, 5) == 0
            order = replace(order, state="unknown" if lost else "settled")
        self.orders.append(order)

    def _fill(self, order: WorkOrder, *, whole: bool) -> WorkOrder:
        """The rest of the order, or a part of it in whole steps, filled now."""
        step, left = self.run.work.constraints.step_size, order.qty - order.filled
        part = left if whole else step * self.rng.randint(0, int(left / step))
        if part == 0:
            return order
        return replace(order, filled=order.filled + part, fills=(*order.fills, Fill(self.at, part)))

    def _happen(self) -> None:
        """Between two looks: fills of what rests, the result of what was unknown, and sometimes
        another order when nothing is open."""
        for index, order in enumerate(self.orders):
            if order.state == "open" and self.rng.randint(0, 3) == 0:
                self.orders[index] = self._fill(order, whole=bool(self.rng.randint(0, 1)))
                if self.orders[index].filled == order.qty:
                    self.orders[index] = replace(self.orders[index], state="settled")
            elif order.state == "unknown" and self.rng.randint(0, 1):
                self.orders[index] = replace(order, state="settled")
        if all(order.state == "settled" for order in self.orders) and self.rng.randint(0, 30) == 0:
            self.qty = self.run.work.constraints.step_size * self.rng.randint(1, 1000)


def walk(rng: Draws, run: Run, question: Question, found: Found) -> None:
    """One run from its start to its end; ``found`` takes what the package broke."""
    desk = _Desk(rng, run, run.plan.start, run.work.qty)
    package = _Package(question)
    steps = int(run.work.qty / run.work.constraints.step_size)
    limit = 64 + 8 * run.plan.slices + (steps if run.smooth else 0)
    for _ in range(limit):
        if run.smooth and desk.filled == desk.qty:
            return
        if desk.at >= run.plan.end or (run.smooth and _too_late(run.plan, desk.at)):
            if run.smooth:
                said = f"{desk.filled} of {desk.qty} is placed at the end of the window"
                found(ENDS, f"{run.about()}: {said}, though every order filled at once", BROKEN)
            return
        work = desk.work()
        step = ask(cast(SteppingAlgo, package), run.profile, run.plan, work)
        if package.stopped is not None:
            raise package.stopped
        if isinstance(step, RefusedStep):
            seconds = run.plan.elapsed(work.at)
            said = package.said or step.message
            found(STEP, f"{run.about()}, {seconds} after the start: {said}", BROKEN)
            return
        if isinstance(step, Finish):
            return
        desk.act(step)
    if run.smooth:
        found(ENDS, f"{run.about()}: no end after {limit} steps", NOT_PROVED)


def _too_late(plan: Schedule, at: datetime) -> bool:
    return plan.elapsed(at) > plan.window
