"""Four execution algorithms for the tests: the core ships ``market`` and ``limit`` only.

``EvenSlices`` slices with ``standard_slices``, ``WeightedSlices`` with ``vwap_slices`` and the
volume of the prior sessions, ``FollowTouch`` prices each child from the quote (``needs_touch``),
and ``EvenSteps`` is ``EvenSlices`` that can work an order by an execution profile too.
They are no copy of a rule: the amounts, the grid and the checks are those of
``services/execution/algos/common.py``. Each has a name of its own, and takes another one where
something that was saved holds the name.

``in_core`` puts algorithms into the table of the core, ``installed`` installs them as packages.
Both take them away again. Nothing here is in the wheel. The lint of installed algorithms reads
this file, so it imports no clock, no network and no connector.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime
from decimal import ROUND_DOWN, Decimal
from types import MappingProxyType, SimpleNamespace
from typing import Any
from unittest import mock

from vector_trading.services.execution import (
    EXEC_CONTRACT_REVISION,
    Bar,
    Child,
    Constraints,
    Decision,
    ExecutionNoProfile,
    ExecutionParam,
    ExecutionSliceTooSmall,
    Finish,
    OrderType,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Send,
    Side,
    Slice,
    Snapshot,
    Step,
    StepView,
    TimeInForce,
    Wait,
    follow,
    plugins,
)
from vector_trading.services.execution.algos import BUILTIN_ALGOS
from vector_trading.services.execution.algos.common import (
    check_parent,
    grid,
    parse_options,
    resolve_standard,
    standard_slices,
    uniform_weights,
    vwap_slices,
)
from vector_trading.services.execution.plan import ceil_to_step, floor_to_step

NO_OPTIONS: Mapping[str, str] = MappingProxyType({})
MIN_SESSIONS = 3


def _count(parent: ParentOrder, algo: str) -> int:
    window = parent.window
    return int((window.end - window.start) // window.require_interval(algo))


def _turn(snapshot: Snapshot, state: ParentState, algo: str) -> Finish | Wait | None:
    """What a grid says before a child is priced; ``None``: the next child is due."""
    parent = state.parent
    if state.next_index >= _count(parent, algo):
        return Finish("plan-complete")
    if snapshot.at >= parent.window.end:
        return Finish("window-end")
    due = parent.window.start + parent.window.require_interval(algo) * state.next_index
    return Wait(due) if snapshot.at < due else None


def _even(parent: ParentOrder, constraints: Constraints, index: int, count: int) -> Decimal:
    """The quantity of one even slice, as ``standard_slices`` planned it."""
    qty = floor_to_step(parent.qty / Decimal(count), constraints.step_size)
    return parent.qty - qty * (count - 1) if index == count - 1 else qty


def _rule(parent: ParentOrder) -> PriceRule:
    return PriceRule.MARKET if parent.limit_price is None else PriceRule.LIMIT


class EvenSlices:
    """Equal slices on the interval grid, the remainder on the last."""

    version = "1.0.0"
    options_schema = NO_OPTIONS
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history = None

    def __init__(self, name: str = "even-slices") -> None:
        self.name = name

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        parse_options(self.name, self.options_schema, parent.options)
        check_parent(parent, constraints)
        grid(parent, self.name)

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        return standard_slices(
            parent,
            constraints,
            algo=self.name,
            price_rule=_rule(parent),
            price=parent.limit_price,
        )

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        turn = _turn(snapshot, state, self.name)
        if turn is not None:
            return turn
        parent, index, count = state.parent, state.next_index, _count(state.parent, self.name)
        due = parent.window.start + parent.window.require_interval(self.name) * index
        qty = _even(parent, snapshot.constraints, index, count)
        row = Slice(index, due, qty, _rule(parent), parent.limit_price)
        return resolve_standard(parent, row, snapshot, planned_count=count)


class EvenSteps(EvenSlices):
    """The same algorithm of contract revision 2: an even pace by an execution profile."""

    contract_revision = 2

    def __init__(self, name: str = "even-steps") -> None:
        super().__init__(name)

    def next_step(self, view: StepView) -> Step:
        return follow(view)


class WeightedSlices:
    """Slices weighted by the volume of the prior sessions, or equal ones with ``fallback``."""

    version = "1.0.0"
    options_schema: Mapping[str, str] = MappingProxyType(
        {"lookback_days": "int", "fallback": "enum"}
    )
    contract_revision = EXEC_CONTRACT_REVISION

    def __init__(self, name: str = "weighted-slices") -> None:
        self.name = name
        self.plan_with_history = self._plan_with_history

    def _options(self, parent: ParentOrder) -> tuple[int, bool]:
        values = parse_options(self.name, self.options_schema, parent.options)
        lookback, fallback = values.get("lookback_days", 5), values.get("fallback")
        if not isinstance(lookback, int) or not 1 <= lookback <= 20:
            raise ExecutionParam(
                f"option 'lookback_days' of '{self.name}' must be an int between 1 and 20, "
                f"got {lookback!r}.",
                details={"field": "lookback_days", "value": str(lookback)},
            )
        if fallback not in (None, "twap"):
            raise ExecutionParam(
                f"option 'fallback' of '{self.name}' must be 'twap', got {fallback!r}.",
                details={"field": "fallback", "value": str(fallback)},
            )
        return lookback, fallback is not None

    def _no_profile(self, parent: ParentOrder, text: str, sessions: int, empty: list[int]) -> Any:
        return ExecutionNoProfile(
            f"algorithm '{self.name}' {text}",
            details={"symbol": parent.symbol, "sessions": sessions, "empty_buckets": empty},
        )

    def _volumes(
        self, parent: ParentOrder, history: tuple[Bar, ...], lookback: int
    ) -> tuple[Decimal, ...]:
        """The mean share of each bucket in the prior sessions, else ``EXEC_NO_PROFILE``."""
        start, count = parent.window.start, _count(parent, self.name)
        interval = int(parent.window.require_interval(self.name).total_seconds())
        by_date: dict[date, list[Bar]] = {}
        for bar in history:
            if bar[0] < start and bar[0].date() < start.date():
                by_date.setdefault(bar[0].date(), []).append(bar)
        sessions: list[dict[int, Decimal]] = []
        for day in sorted(by_date, reverse=True):
            opened = datetime.combine(day, start.timetz())
            volumes: dict[int, Decimal] = {}
            for at, _close, volume in by_date[day]:
                seconds = int((at - opened).total_seconds())
                if 0 < seconds <= count * interval:
                    index = (seconds - 1) // interval
                    volumes[index] = volumes.get(index, Decimal(0)) + volume
            if volumes:
                sessions.append(volumes)
            if len(sessions) >= lookback:
                break
        empty = sorted(
            {index for index in range(count) for one in sessions if one.get(index, 0) <= 0}
        )
        if len(sessions) < MIN_SESSIONS:
            text = (
                f"needs at least {MIN_SESSIONS} prior sessions for {parent.symbol}, found "
                f"{len(sessions)}; use --fallback twap or a later window."
            )
            raise self._no_profile(parent, text, len(sessions), empty)
        if empty:
            text = (
                f"found an empty volume bucket for {parent.symbol} at "
                f"{', '.join(map(str, empty))}; use --fallback twap."
            )
            raise self._no_profile(parent, text, len(sessions), empty)
        means = [
            sum((one[index] for one in sessions), Decimal(0)) / Decimal(len(sessions))
            for index in range(count)
        ]
        total = sum(means, Decimal(0))
        shares = [(mean / total).quantize(Decimal("1e-18"), ROUND_DOWN) for mean in means[:-1]]
        return (*shares, Decimal(1) - sum(shares, Decimal(0)))

    def _weights(
        self, parent: ParentOrder, history: tuple[Bar, ...]
    ) -> tuple[tuple[Decimal, ...], str]:
        lookback, fallback = self._options(parent)
        try:
            return self._volumes(parent, history, lookback), "volume"
        except ExecutionNoProfile:
            if not fallback:
                raise
            return uniform_weights(parent.window.slices), "uniform"

    def _sliced(
        self, parent: ParentOrder, constraints: Constraints, weights: tuple[Decimal, ...]
    ) -> tuple[Slice, ...]:
        return vwap_slices(
            parent,
            constraints,
            weights,
            algo=self.name,
            price_rule=_rule(parent),
            price=parent.limit_price,
        )

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        self._options(parent)
        check_parent(parent, constraints)
        grid(parent, self.name)

    def profile(self, parent: ParentOrder, history: tuple[Bar, ...]) -> str:
        return self._weights(parent, history)[1]

    def profile_error_details(self, parent: ParentOrder, snapshot: Snapshot) -> dict[str, Any]:
        """The details the runtime reports when ``decide`` refuses for want of a profile."""
        try:
            self._volumes(parent, snapshot.history, self._options(parent)[0])
        except ExecutionNoProfile as error:
            return dict(error.details)
        return {"symbol": parent.symbol, "sessions": None, "empty_buckets": []}

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        if not self._options(parent)[1]:
            text = (
                f"cannot plan {parent.symbol} without its volume history; use --fallback twap or "
                "run the executor source."
            )
            raise self._no_profile(parent, text, 0, [])
        return self._sliced(parent, constraints, uniform_weights(parent.window.slices))

    def _plan_with_history(
        self, parent: ParentOrder, constraints: Constraints, history: tuple[Bar, ...]
    ) -> tuple[Slice, ...]:
        return self._sliced(parent, constraints, self._weights(parent, history)[0])

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        turn = _turn(snapshot, state, self.name)
        if turn is not None:
            return turn
        parent, index, limits = state.parent, state.next_index, snapshot.constraints
        try:
            weights = self._weights(parent, snapshot.history)[0]
        except ExecutionNoProfile as error:
            return Refuse(error.code, str(error))
        sizes = [floor_to_step(parent.qty * weight, limits.step_size) for weight in weights[:-1]]
        sizes.append(parent.qty - sum(sizes, Decimal(0)))
        qty = sizes[index]
        if qty <= 0 or qty < limits.min_qty:
            return Refuse(
                ExecutionSliceTooSmall.code,
                f"algorithm '{self.name}' plans a slice of {qty} for {parent.symbol}, below "
                f"min_qty {limits.min_qty}; use a longer --interval or a larger parent.",
            )
        due = parent.window.start + parent.window.require_interval(self.name) * index
        row = Slice(index, due, qty, _rule(parent), parent.limit_price, weights[index])
        return resolve_standard(parent, row, snapshot, planned_count=len(weights))


class FollowTouch:
    """Even slices at the touch: join the own side (GTC) or take the other one (IOC)."""

    version = "1.0.0"
    options_schema: Mapping[str, str] = MappingProxyType({"touch": "enum"})
    contract_revision = EXEC_CONTRACT_REVISION
    plan_with_history = None
    needs_touch = True

    def __init__(self, name: str = "follow-touch") -> None:
        self.name = name

    def _touch(self, parent: ParentOrder) -> str:
        touch = parse_options(self.name, self.options_schema, parent.options).get("touch", "join")
        if touch not in ("join", "take"):
            raise ExecutionParam(
                f"option 'touch' of '{self.name}' must be one of join, take, got {touch!r}.",
                details={"field": "touch", "value": str(touch)},
            )
        return str(touch)

    def validate(self, parent: ParentOrder, constraints: Constraints) -> None:
        self._touch(parent)
        check_parent(parent, constraints)
        grid(parent, self.name)

    def plan(self, parent: ParentOrder, constraints: Constraints) -> tuple[Slice, ...]:
        rule = PriceRule.TOUCH_TAKE if self._touch(parent) == "take" else PriceRule.TOUCH_JOIN
        if parent.limit_price is not None:
            rule = PriceRule.TOUCH_CLAMPED
        return standard_slices(parent, constraints, algo=self.name, price_rule=rule, price=None)

    def decide(self, snapshot: Snapshot, state: ParentState) -> Decision:
        turn = _turn(snapshot, state, self.name)
        if turn is not None:
            return turn
        parent, index, quote = state.parent, state.next_index, snapshot.quote
        if quote is None:
            return self._no_quote(f"has no touch for {parent.symbol}; nothing was submitted.")
        if quote.bid <= 0 or quote.ask <= 0 or quote.bid >= quote.ask:
            return self._no_quote(
                f"read an inverted touch for {parent.symbol} (bid {quote.bid}, ask {quote.ask}); "
                "nothing was submitted."
            )
        take, tick = self._touch(parent) == "take", snapshot.constraints.tick_size
        if parent.side is Side.BUY:
            price = ceil_to_step(quote.ask, tick) if take else floor_to_step(quote.bid, tick)
            price = min(price, parent.limit_price or price)
        else:
            price = floor_to_step(quote.bid, tick) if take else ceil_to_step(quote.ask, tick)
            price = max(price, parent.limit_price or price)
        if price <= 0:
            return self._no_quote(f"resolved a non-positive price for {parent.symbol}.")
        qty = _even(parent, snapshot.constraints, index, _count(parent, self.name))
        if qty <= 0:
            text = f"algorithm '{self.name}' planned an empty slice {index} for {parent.symbol}."
            return Refuse(ExecutionSliceTooSmall.code, text)
        tif = TimeInForce.IOC if take else TimeInForce.GTC
        return Send(Child(index, qty, price, OrderType.LIMIT, tif))

    def _no_quote(self, text: str) -> Refuse:
        return Refuse("EXEC_NO_QUOTE", f"algorithm '{self.name}' {text}")


#: The test algorithm that does the work of each algorithm that is in a plugin.
KINDS: Mapping[str, Any] = MappingProxyType(
    {"best-bid-ask": FollowTouch, "twap": EvenSlices, "vwap": WeightedSlices}
)
#: One of each, under its own name.
TEST_ALGOS = (EvenSlices(), WeightedSlices(), FollowTouch())
#: The names that saved answers and saved runs hold: the two of the core and those of ``KINDS``.
SAVED_NAMES = ("best-bid-ask", "limit", "market", "twap", "vwap")


def stand_in(name: str) -> Any:
    """The algorithm of the core, or for a name of ``KINDS`` the test algorithm under that name."""
    return KINDS[name](name) if name in KINDS else BUILTIN_ALGOS[name]


@contextmanager
def in_core(*algos: Any) -> Iterator[None]:
    """The core with ``algos`` beside its own, for the time of a test."""
    with mock.patch.dict(BUILTIN_ALGOS, {algo.name: algo for algo in algos}):
        yield


@contextmanager
def installed(*algos: Any) -> Iterator[None]:
    """Each of ``algos`` as an installed package of its own, ``equitysi.<name>``, and nothing else
    installed; the core is without an algorithm of these names. A package that the test installs
    itself is loaded as always."""
    entries = [
        SimpleNamespace(
            name=algo.name,
            value="exec_algos:algo",
            dist=SimpleNamespace(name=f"equitysi.{algo.name}"),
            algo=algo,
        )
        for algo in algos
    ]
    names, load = {algo.name for algo in algos}, plugins._load_entry
    core = {name: item for name, item in BUILTIN_ALGOS.items() if name not in names}

    def load_entry(entry: Any, package: str) -> list[object]:
        algo = getattr(entry, "algo", None)
        return load(entry, package) if algo is None else [algo]

    with (
        mock.patch.dict(BUILTIN_ALGOS, core, clear=True),
        mock.patch.object(plugins, "_entry_points", return_value=entries),
        mock.patch.object(plugins, "_load_entry", load_entry),
    ):
        yield
