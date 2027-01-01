"""One order worked by an execution profile (Spec 44 section 13).

:meth:`ProfileRun.look` is one look: it reads what became of the own orders, asks the hard rules and
the algorithm for the next step, does it and says when the next look is due. It never sleeps and it
reads the time from the clock it was given, so whoever calls it can work several runs side by side.

Every order goes through ``ConnectorService.submit`` with the limits of the profile. What may have
reached the venue counts as sent until its result is read, and while a result is missing nothing
new goes out (``EXP-R10``). After a halt nothing is written any more, cancels included, and a stop
by a person sends at most one cancel for each open order (``EXP-R15``). The end of the profile
(``timing.at_end``) is done here and not by the algorithm.

A live session keeps a run over many bars (Spec 44 section 15, ``services.live_profile``): it takes
back what is open before a bar is decided (:meth:`ProfileRun.stand_down`), gives the run the
quantity of the newest decision (:meth:`ProfileRun.resize`) and sets the :class:`Bounds` that its
other orders leave.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any, Final, Literal, Protocol

from vector_trading.connectors.caller_limits import (
    REFUSED_BY,
    RUN_CAP,
    SMALLEST_ORDER,
    CallerLimits,
)
from vector_trading.connectors.errors import (
    AccountHalted,
    CallerGone,
    ConnectorError,
    UnknownOrderState,
)
from vector_trading.connectors.models import Constraints, Quote, Side
from vector_trading.connectors.service import ConnectorService
from vector_trading.errors import VectorTradingError
from vector_trading.services.execution.algos import SteppingAlgo
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionPluginError,
    ExecutionUnfilled,
)
from vector_trading.services.execution.models import Finish, History, Wait
from vector_trading.services.execution.profile_journal import RunJournal, Started
from vector_trading.services.execution.profiles.model import ExecutionProfile
from vector_trading.services.execution.profiles.order_desk import Gone, OrderDesk, rejected
from vector_trading.services.execution.profiles.own_orders import (
    RETRY,
    UNKNOWN_AT_MOST,
    OwnOrder,
)
from vector_trading.services.execution.rules import (
    Work,
    WorkOrder,
    largest,
    smallest_order,
    usable_quote,
)
from vector_trading.services.execution.source import ProfileSource
from vector_trading.services.execution.step_check import (
    Place,
    RefusedStep,
    Step,
    StepView,
    TakeBack,
    ask,
    check_step,
    view_of,
)
from vector_trading.services.execution.trading_clock import (
    Schedule,
    as_decimal,
    look_back,
    times,
)

__all__ = ["Bounds", "ProfileRun", "RunStopped", "error_entry", "look_gap"]

State = Literal["DONE", "EXPIRED", "STOPPED"]
_SHORTEST: Final = timedelta(seconds=2)
_LONGEST: Final = timedelta(seconds=15)
#: The steps of one look: an order taken back, its result read, and the next one placed.
_TURNS: Final = 4
#: Caps of the account: the next slice may fit again.
_ACCOUNT_CAPS: Final = frozenset({"order_value", "max_orders_per_day", "max_notional_per_day"})
#: A guard that says no for now, and the rule of the profile that it stands for.
_FOR_NOW: Final[Mapping[str, tuple[str, str]]] = {
    RUN_CAP: ("EXEC_RULE_SLICE", "size.largest_slice"),
    SMALLEST_ORDER: ("EXEC_RULE_SLICE", "size.largest_slice"),
    "valuation": ("EXEC_RULE_DATA", "data.max_quote_age"),
}
_RULE_CODES: Final[Mapping[str, str]] = {
    "timing.hours": "EXEC_RULE_TIME",
    "timing.pauses": "EXEC_RULE_TIME",
    "timing.latest_end": "EXEC_RULE_TIME",
    "data.max_quote_age": "EXEC_RULE_DATA",
    "size.largest_slice": "EXEC_RULE_SLICE",
    "size.volume_share": "EXEC_RULE_VOLUME",
}


class RunStopped(ExecutionError):
    """A person stopped the run, and nothing of it is open any more."""

    code = "CANCELLED"
    exit_code = 4


def look_gap(pace: timedelta) -> timedelta:
    """The time between two looks: a tenth of the pace, at least every 15 s and at most every
    2 s."""
    return max(_SHORTEST, min(_LONGEST, pace / 10))


class Bounds(Protocol):
    """What a run over bars may not pass because of what else was sent (Spec 44 section 15)."""

    def earlier(self, side: Side) -> tuple[WorkOrder, ...]:
        """The orders of its earlier runs on ``side``, which count for the slice and the volume."""

    def fit(
        self, profile: ExecutionProfile, plan: Schedule, work: Work, step: Place
    ) -> Place | tuple[str, str]:
        """``step``, cut when these leave less; else the code and the rule that leave nothing."""

    def limits(self, limits: CallerLimits) -> CallerLimits:
        """``limits`` of one order, with the cap of the run."""


class _Desk(OrderDesk):
    """An order of a session is named by the id of the bar it goes out in (``prefix``), not by the
    one of the run, so the session finds its own orders and fills as before."""

    prefix: str | None = None

    async def place(
        self, step: Place, quote: Quote | None, limits: CallerLimits, gone: Gone, *, last: bool
    ) -> tuple[OwnOrder, ConnectorError | None]:
        if self.prefix is not None:
            self._started = replace(self._started, parent_id=self.prefix)
        return await super().place(step, quote, limits, gone, last=last)


class ProfileRun:
    """One run, from its first journal row to its end."""

    def __init__(
        self,
        service: ConnectorService,
        source: ProfileSource,
        clock: Callable[[], datetime],
        journal: RunJournal,
        started: Started,
        plan: Schedule,
        algo: SteppingAlgo | None,
        constraints: Constraints,
        notify: Callable[[Mapping[str, Any]], None] = lambda row: None,
        stopped: Callable[[], bool] = lambda: False,
        bounds: Bounds | None = None,
    ) -> None:
        self.started, self.plan, self.attempt = started, plan, journal.attempt
        self.account, self.qty = started.asked.account, started.asked.qty
        self.profile, self._bounds = started.chosen.profile, bounds
        self.desk = _Desk(service, clock, journal, started, notify)
        self.own = self.desk.own
        #: ``None`` while the run goes on.
        self.state: State | None = None
        self.halted = False
        self.errors: list[dict[str, Any]] = []
        self._service, self._source, self._clock = service, source, clock
        self._algo, self._constraints = algo, constraints
        self._asked_to_stop, self._stop = stopped, False
        #: Why the run takes its orders back and stops.
        self._leaving: VectorTradingError | None = None
        #: Since when it tries to end.
        self._ending: datetime | None = None
        self._waits: tuple[str, str] | None = None
        #: A cap of the account refused: nothing goes out before the next slice.
        self._not_before: datetime | None = None

    # ------------------------------------------------------------------ what a caller does

    def stop(self) -> None:
        """A person stops the run: nothing new goes out, and the next look takes its open orders
        back. ``stopped`` of the constructor says the same, and is read right before each send."""
        self._stop = True

    def _stopped(self) -> bool:
        self._stop = self._stop or self._asked_to_stop()
        return self._stop

    def leave(self, error: VectorTradingError) -> None:
        """Take the open orders back, wait for their results, and stop with ``error``. The first
        reason counts."""
        self._leaving = self._leaving or error

    def end(self, error: VectorTradingError) -> None:
        """Leave with ``error``, and end now when no order of the run is open any more."""
        self.leave(error)
        if self.state is None and not self.own.outstanding:
            self._finish(self._clock())

    def resize(self, qty: Decimal) -> None:
        """The order of the run is ``qty`` from now on: what it filled and what is still wanted. Its
        start, its slices and its latest end stay (``EXP-R13``)."""
        self.qty = qty

    def name_by(self, prefix: str) -> None:
        """The next orders are named by ``prefix``, the id of the bar they go out in."""
        self.desk.prefix = prefix

    @property
    def waits(self) -> str | None:
        """The rule or reason that holds the next order back, when one does."""
        return None if self._waits is None else self._waits[1]

    async def stand_down(self) -> bool:
        """Take back what is open and read it, as before a bar is decided (``LIV-R22``): whether
        every order of the run is final. A result that cannot be read leaves the order as it is,
        and nothing is written after a halt."""
        if not self.own.outstanding:
            return True
        if self._is_halted():
            if self.state is None:  # an ended run has its last row
                await self._halt(self._clock())
            return False
        if not await self._read(self._clock()):
            return False
        for one in [one for one in self.own.orders if one.state == "open"]:
            await self._take_back(one)
            if self.halted:
                return False
        if self.own.outstanding:
            await self._read(self._clock())
        return not self.own.outstanding

    async def look(self) -> datetime | None:
        """Do what is due now; when to look again, or ``None`` once the run has ended."""
        for _ in range(_TURNS):
            if self.state is not None:
                return None
            try:
                due = await self._turn()
            except VectorTradingError as error:
                self.leave(error)
                continue
            if due is not None:
                return due
        # The last turn may have sent an order, and 2 s later can be after the break (EXP-R7).
        if self.state is None and self._must_take_back(self._clock()):
            await self._take_back_all()
        return None if self.state is not None else self._clock() + _SHORTEST

    # ------------------------------------------------------------------ one turn of a look

    async def _turn(self) -> datetime | None:
        """One step. ``None``: the run has ended, or there is more to do at once."""
        at = self._clock()
        if self._is_halted():
            await self._halt(at)
            return None
        if self._stopped():
            self.leave(RunStopped("the run was stopped by a person."))
        if self._ending is None and (self._leaving is not None or at >= self.plan.end):
            self._ending = at
        # Its time is there: a read before the cancel could carry it past the break (EXP-R7). After
        # a confirmed one the next turn reads what became of the order.
        if self.own.outstanding and self._must_take_back(at):
            taken = await self._take_back_all()
            if taken or self.state is not None:
                return None
        readable = not self.own.outstanding or await self._read(at)
        if self.state is not None:
            return None
        if late := self._too_long(at):
            if not await self._take_back_all() and self.state is None:
                self._give_up(at, late)
            return None
        for one in self.own.orders:
            if one.refused is not None:
                self.leave(rejected(one, one.refused))
        leaving = self._leaving is not None
        if not self.own.outstanding and (leaving or self._is_over(at)):
            self._finish(at)
            return None
        # In the last second the quote is not read first: it takes time that is not left.
        back = leaving or (bool(self.own.outstanding) and self._must_take_back(self._clock()))
        if readable and not back and not self.own.unknown:
            return await self._next_step(at)
        taken = back and await self._take_back_all()
        again = self.state is not None or (taken and readable)
        return None if again else self._after(at, at + self._gap)

    @property
    def _gap(self) -> timedelta:
        return look_gap(self.plan.pace)

    async def _read(self, at: datetime) -> bool:
        """What became of the own orders; whether the venue could be read."""
        try:
            await self.own.read(at)
        except RETRY:
            return False
        except AccountHalted:
            await self._halt(at)
        except ConnectorError as error:
            self.leave(error)
            return False
        finally:
            # After the reads: a rerun takes what a row says is filled to be filled by its time.
            self.desk.tell(self._clock())
        return True

    def _too_long(self, at: datetime) -> list[OwnOrder]:
        """The orders whose result nobody could read for the longest time that a run waits, or that
        it could not take back in that time at its end."""
        if self._ending is not None and at - self._ending >= UNKNOWN_AT_MOST:
            return self.own.outstanding
        return self.own.too_long(at)

    def _must_take_back(self, at: datetime) -> bool:
        """Whether no order may rest now: the last second before a break, a pause or the end."""
        return self.plan.closed(at) is not None or at >= self.plan.take_back_at(at)

    def _is_over(self, at: datetime) -> bool:
        """Whether nothing more goes out: all is filled, the last order had its result, or the
        latest end is reached."""
        filled = self.own.filled >= self.qty
        return filled or at >= self.plan.end or any(one.last for one in self.own.orders)

    async def _take_back_all(self) -> bool:
        """One cancel for each open order; whether one of them was confirmed."""
        done = False
        for one in [one for one in self.own.orders if one.state == "open"]:
            done = await self._take_back(one) or done
            if self.state is not None:
                break
        return done

    async def _take_back(self, one: OwnOrder) -> bool:
        error = await self.desk.take_back(one, self._is_halted)
        if self._is_halted() or isinstance(error, AccountHalted):
            await self._halt(self._clock())
        elif error is not None and not isinstance(error, (*RETRY, UnknownOrderState)):
            self.leave(error)
        return error is None

    # ------------------------------------------------------------------ the next step

    async def _next_step(self, at: datetime) -> datetime | None:
        """Ask for the next step and do it."""
        closed = self.plan.closed(at)
        if closed is not None and not self.own.outstanding:
            self._wait_for(at, _RULE_CODES[closed], closed)
            return self._after(at, at + self._gap)
        work = await self._work(at)
        step, last = self._last_order(work)
        if step is None:
            if self._algo is None:
                raise RuntimeError("a run without its algorithm only takes its orders back")
            step = ask(self._algo, self.profile, self.plan, work)
        if isinstance(step, RefusedStep):
            self.leave(self._bad_step(step))
            return None
        if isinstance(step, TakeBack):
            taken = await self._take_back(self.own[step.client_order_id])
            return None if taken or self.state is not None else self._after(at, at + self._gap)
        if isinstance(step, Finish):
            self._finish(work.at)
            return None
        if isinstance(step, Place) and (self._not_before is None or work.at >= self._not_before):
            return await self._place(at, step, work, last=last)
        self._say_why(view_of(self.profile, self.plan, work))
        until = step.until if isinstance(step, Wait) else work.at + _LONGEST
        return self._after(at, min(until, work.at + self._gap))

    def _after(self, at: datetime, due: datetime) -> datetime:
        """When to look again after a look that began at ``at``: ``due``, not before 2 s are over,
        and at each second that the rules name, whatever that distance is. While a result is
        missing, and from the time of the last order on, after 2 s."""
        now, plan = self._clock(), self.plan
        last = plan.last_order_at
        if self.own.unknown or self._ending is not None or (last is not None and now >= last):
            due = now
        seconds = (plan.take_back_at(at), plan.wait_limit(at), last, plan.opens(at), plan.end)
        named = [moment for moment in seconds if moment is not None and moment > at]
        return max(now, min([max(due, now + _SHORTEST), *named]))

    async def _work(self, at: datetime) -> Work:
        """All that is known now. The quote is read last, and the time after it."""
        asked = self.started.asked
        bars, since = self._bars(at)
        quote: Quote | None = None
        with contextlib.suppress(*RETRY):  # no quote now: the rule of its age says no
            quote = await self._source.quote(self.account, asked.symbol, at)
        return Work(
            at=self._clock(),
            side=asked.side,
            qty=self.qty,
            limit_price=asked.limit_price,
            constraints=self._constraints,
            quote=quote,
            orders=tuple(one.work() for one in self.own.orders),
            earlier=() if self._bounds is None else self._bounds.earlier(asked.side),
            bars=bars,
            bars_since=since,
        )

    def _bars(self, at: datetime) -> tuple[History, datetime | None]:
        """The 1-minute bars that the volume share looks back on."""
        share, symbol = self.profile.size.volume_share, self.started.asked.symbol
        since = None if share is None else self._source.kept_since(symbol)
        if share is None or since is None:
            return (), None
        pieces = look_back(self.profile.timing, at, share.over, since)
        return (self._source.minutes(symbol, pieces[0][0], at) if pieces else ()), since

    def _last_order(self, work: Work) -> tuple[Step | RefusedStep | None, bool]:
        """The step from the time of the last order on, and whether it is that order; ``None``
        where the algorithm is asked. What is open is taken back first, so the last order has the
        size of what is left for sure. While the limit of the order forbids to cross, the
        algorithm goes on."""
        at = self.plan.last_order_at
        if at is None or work.at < at or self._must_take_back(work.at):
            return None, False
        view = view_of(self.profile, self.plan, work)
        price = view.cross_price
        if price is None:
            return (Wait(view.next_at), False) if view.quote is None else (None, False)
        if view.orders:
            return TakeBack(view.orders[0].client_order_id), False
        rest = Fraction(self.qty) - Fraction(self.own.filled)
        if rest < smallest_order(self._constraints, price):
            return Finish("the rest is below the smallest order"), False
        allowed = largest(self.profile, self.plan, work, price).qty
        if allowed <= 0:
            return Wait(view.next_at), False
        step = self._constraints.step_size
        qty = min(allowed, times(step, rest // Fraction(step)))
        return check_step(self.profile, self.plan, work, Place(qty, price, cross=True)), True

    def _bad_step(self, step: RefusedStep) -> ExecutionPluginError:
        name = self.profile.algorithm.name
        return ExecutionPluginError(
            f"the algorithm '{name}' gave no legal step: {step.message}",
            details={"algo": name, "reason": step.reason, "rule": step.rule},
        )

    def _say_why(self, view: StepView) -> None:
        """One row when a hard rule begins to hold the order back, or another one does."""
        if view.may_place > 0 or view.rule not in _RULE_CODES:
            return
        sent = Fraction(view.filled) + Fraction(view.open)
        behind = view.smallest is not None and Fraction(view.due) - sent >= view.smallest
        if behind or view.rule == "data.max_quote_age":
            self._wait_for(view.at, _RULE_CODES[view.rule], view.rule)

    def _wait_for(self, at: datetime, code: str, rule: str) -> None:
        if self._waits != (code, rule):
            self._waits = (code, rule)
            self.desk.write("profile_waits", at, code=code, rule=rule)

    # ------------------------------------------------------------------ an order

    async def _place(self, at: datetime, step: Place, work: Work, *, last: bool) -> datetime | None:
        """Hand one order to the service, and what its error means for the run."""
        limits = CallerLimits(self._value_left(work), self.profile.max_quote_age)
        if self._bounds is not None:
            fitted = self._bounds.fit(self.profile, self.plan, work, step)
            if isinstance(fitted, tuple):  # not even the smallest order fits
                self._wait_for(self._clock(), *fitted)
                return self._after(at, at + self._gap)
            step, limits = fitted, self._bounds.limits(limits)
        one, error = await self.desk.place(
            step, work.quote, limits, lambda: self._too_late(work, step), last=last
        )
        now = self._clock()
        if error is None:
            self._waits = None
            # The rest of an order that crossed in the last second may not rest either.
            return None if self._must_take_back(now) else self._after(at, now + self._gap)
        guard = str(error.details.get(REFUSED_BY) or "")
        if isinstance(error, AccountHalted):
            await self._halt(now)
            return None
        if one.state != "settled":
            self._wait_for(now, UnknownOrderState.code, "result")
        elif isinstance(error, CallerGone):
            if self._stopped():
                return None
        elif guard in _ACCOUNT_CAPS:
            self._not_before = self.plan.interval(work.at)[1]
            self._wait_for(now, error.code, guard)
        elif guard in _FOR_NOW:
            self._wait_for(now, *_FOR_NOW[guard])
        elif isinstance(error, RETRY):
            self._wait_for(now, error.code, "venue")
        else:
            self.leave(error)
            return None
        return self._after(at, now + self._gap)

    def _too_late(self, work: Work, step: Place) -> bool:
        """Read right before the order goes out: the time has passed on since the step."""
        now = self._clock()
        return (
            self._stopped()
            or self._is_halted()
            or self.plan.closed(now) is not None
            or (not step.cross and self._must_take_back(now))
            or usable_quote(self.profile, replace(work, at=now)) is None
        )

    def _value_left(self, work: Work) -> Decimal | None:
        """What the largest slice leaves in value for one more order in this interval."""
        cap = self.profile.size.value
        if cap is None:
            return None
        since = self.plan.interval(work.at)[0]
        used = sum(
            (one.counts_since(since) * Fraction(one.value_price or 0) for one in work.orders),
            Fraction(0),
        )
        return as_decimal(Fraction(cap) - used)

    # ------------------------------------------------------------------ the ends

    def _is_halted(self) -> bool:
        return self._service.halted(self.account)

    async def _halt(self, at: datetime) -> None:
        """Nothing is written at the venue any more. What can be read is read once, for the
        report."""
        if self.own.outstanding:
            with contextlib.suppress(ConnectorError, OSError):
                await self.own.read(at)
            self.desk.tell(self._clock())
        self.halted = True
        error = AccountHalted(
            f"account '{self.account}' is halted, so the run sent nothing any more, cancels "
            f"included. Look at its open orders: vth connectors orders {self.account}",
            reason="halt",
        )
        self._end("STOPPED", at, error)

    def _give_up(self, at: datetime, late: list[OwnOrder]) -> None:
        """The result of an order is still not known: its quantity is shown as unknown."""
        if self._leaving is not None:
            self.errors.append(error_entry(self._leaving))
        names = ", ".join(one.client_order_id for one in late)
        error = UnknownOrderState(
            f"the result of {names} is not known after {UNKNOWN_AT_MOST.seconds} s, so the run "
            f"stopped. Up to {self.own.rest} more may be filled. Look at the venue: vth connectors "
            f"orders {self.account}. The same command with --parent-id {self.started.parent_id} "
            "asks again and goes on while there is time.",
            client_order_id=late[0].client_order_id,
        )
        self._end("STOPPED", at, error)

    def _finish(self, at: datetime) -> None:
        """Nothing is open any more: the order is filled, the run stops, or a rest is left."""
        rest = self.rest
        if rest == 0:
            self._end("DONE", at, None)
        elif self._leaving is not None:
            self._end("STOPPED", at, self._leaving)
        elif self.profile.timing.at_end == "leave":
            self._end("DONE", at, None)
        else:
            error = ExecutionUnfilled(
                f"parent '{self.started.parent_id}' filled {self.own.filled} of {self.qty}; the "
                "run is over and the rest was not filled.",
                details={"filled_qty": str(self.own.filled), "unfilled_qty": str(rest)},
            )
            self._end("EXPIRED", at, error)

    @property
    def rest(self) -> Decimal:
        """What is not filled."""
        return as_decimal(max(Fraction(0), Fraction(self.qty) - Fraction(self.own.filled)))

    def _end(self, state: State, at: datetime, error: VectorTradingError | None) -> None:
        self.state = state
        if error is not None:
            self.errors.append(error_entry(error))
        self.desk.write(
            f"profile_{state.lower()}",
            at,
            filled_qty=str(self.own.filled),
            rest_qty=str(self.rest),
            unknown_qty=str(self.own.rest),
            code=None if error is None else self.errors[-1]["code"],
        )


def error_entry(error: VectorTradingError) -> dict[str, Any]:
    """An error as a row of the report."""
    return {
        "code": str(getattr(error, "code", "EXEC_ERROR")),
        "message": str(error),
        "details": dict(getattr(error, "details", {})),
        "exit_code": int(getattr(error, "exit_code", 1)),
    }
