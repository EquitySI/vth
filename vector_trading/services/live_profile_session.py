"""The runs of a live session by an execution profile (Spec 44 section 15).

:func:`runs_of` gives the session its runs, or :class:`NoRuns` for one without a profile, which
does what a session did before (``EXP-R17``), except that it does not start beside an order that a
run by a profile left. The session calls them at each bar and between the bars. Each step of a run
is done in a thread of its own, with a connector service of its own, as the decision of a bar is;
every write goes through a :class:`~vector_trading.services.live_orders.Gate`.
"""

from __future__ import annotations

import contextvars
import functools
import logging
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Final, cast

from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.service import ConnectorService
from vector_trading.services import live_choice, live_orders
from vector_trading.services.execution.profile_choice import Pick
from vector_trading.services.execution.profile_run import error_entry
from vector_trading.services.execution.profiles.starting import Ground
from vector_trading.services.execution.source import CoreSource
from vector_trading.services.live_errors import NOT_PLACED
from vector_trading.services.live_profile import (
    Execution,
    foresee,
    left_by_runs,
    may_trade,
    shown,
    unsettled,
)
from vector_trading.services.live_profile_runs import (
    Accepted,
    Holdings,
    Item,
    Row,
    Runs,
    Step,
    Wanted,
    wants_of,
)
from vector_trading.services.live_session_base import (
    DEMO_ONLY,
    ERROR,
    FAILING,
    SIGN_IN,
    TIMEOUT,
    Plan,
    SessionRefused,
)
from vector_trading.services.live_settle import READ_SECONDS
from vector_trading.services.live_wait import Call, Ended, meaning, open_orders
from vector_trading.services.paper import load_priced, newest_bar

if TYPE_CHECKING:
    from vector_trading.services.live_session import _Runner

__all__ = ["NoRuns", "SessionRuns", "runs_of"]

log = logging.getLogger(__name__)

#: What a run can end with that is no fault of a bar: a rest, a newer decision and a stop.
_QUIET: Final = frozenset({"EXEC_UNFILLED", "EXEC_SUPERSEDED", "CANCELLED"})
#: The call and the connector service of the step that runs in this thread.
_CALL: Final[contextvars.ContextVar[Call | None]] = contextvars.ContextVar(
    "live_runs_call", default=None
)
_SERVICE: Final[contextvars.ContextVar[ConnectorService | None]] = contextvars.ContextVar(
    "live_runs_service", default=None
)


def runs_of(runner: _Runner, plan: Plan, failures: int) -> SessionRuns | NoRuns:
    """The runs of the session of ``plan``; ``failures`` bars in a row end it."""
    pick = live_choice.profile_of(plan)
    return NoRuns(runner, plan) if pick is None else SessionRuns(runner, plan, pick, failures)


class NoRuns:
    """A session without an execution profile: what it sends is what it sent before (``EXP-R17``).
    It does not start while an order that a run by a profile left may still trade."""

    def __init__(self, runner: _Runner, plan: Plan) -> None:
        self.runner = runner
        #: Whether such an order is not ruled out yet. Paper sends nothing, so it does not look.
        self._unsure = live_choice.sends(plan)

    def begin(self) -> None:
        """Before the session starts: ``LIVE_SESSION_UNSETTLED`` while such an order may still
        trade, or the venue cannot say. A session that comes back asks before its first bar, and
        waits for a venue that does not answer."""
        if self.runner.comeback:
            return
        try:
            self._look_for_left(wait=False)
        except Ended as end:  # a stop that was asked for meanwhile
            raise SessionRefused(end.stop["code"], end.stop["message"]) from end

    def _look_for_left(self, wait: bool) -> None:
        runner = self.runner
        if not self._unsure:
            return
        ref, settings = runner.ref, runner.settings
        if left := left_by_runs(settings, ref, runner.desk):

            async def work(call: Call) -> list[str]:
                async with runner.connect(lambda: True) as service:
                    return await may_trade(settings, service, ref, left, runner.clock())

            whose = f"a run by an execution profile of '{ref.key}'"
            while True:
                document = runner.ready(account=False) if wait else None
                kind, value = runner._read(work, READ_SECONDS)
                if kind == "report":
                    break
                if document is not None:
                    runner._failed_read([value], document, [])
                    continue
                if not isinstance(value, ConnectorError):
                    raise value
                names = [one.client_order_id for one in left]
                why = f"The venue could not be asked about them ({value.code}). "
                raise unsettled(ref.key, whose, names, why) from value
            if value:
                raise unsettled(ref.key, whose, value)
        self._unsure = False

    def seen_bar(self, bar: datetime) -> None:
        return None

    def before_bar(self) -> bool:
        self._look_for_left(wait=True)
        return self.runner.style != "limit_at_close" or live_orders.clear(self.runner)

    def decision(self) -> None:
        return None

    def after_bar(self, bar: datetime) -> None:
        return None

    def failed_since_bar(self) -> bool:
        return False

    def between(self, seconds: float) -> None:
        self.runner._pause(seconds)

    def wind_down(self, stop: dict[str, Any]) -> dict[str, Any]:
        return stop


class _Decision:
    """The orders of one bar of a session: what it wants, or on paper their schedules."""

    def __init__(self, runner: _Runner, pick: Pick) -> None:
        self.pick, self._runner = pick, runner
        self.wants: list[Wanted] = []
        self.foreseen: list[Row] | None = None

    def check_bars(self, run: Any, market: str | None, interval: str, now: datetime) -> None:
        """A session checked this at its start (``live_choice.check_profile``)."""

    async def work(
        self, service: ConnectorService, accepted: Accepted, holdings: Holdings, *, dry_run: bool
    ) -> tuple[list[Row], list[Row], list[Row]]:
        wants = wants_of(accepted, holdings)
        if not dry_run:
            self.wants = wants
            return [], [], []
        settings, clock = self._runner.settings, self._runner.clock
        ground = Ground(service, CoreSource(service, settings), settings, clock)
        orders, rejected = await foresee(ground, self._runner.ref.key, self.pick, wants)
        kept = ("symbol", "side", "schedule")
        self.foreseen = [{name: row[name] for name in kept} for row in orders]
        return orders, [], rejected


class SessionRuns:
    """The runs of a live session with an execution profile."""

    def __init__(self, runner: _Runner, plan: Plan, pick: Pick, failures: int) -> None:
        self.runner, self.plan, self._failures = runner, plan, failures
        self.paper = not live_choice.sends(plan)
        #: The newest decided bar, and the newest bar that the feed brought.
        self.decided: datetime | None = None
        self.seen: datetime | None = None
        self.winding = self.failed = self._recovered = False
        self._decision: _Decision | None = None
        self._shown: tuple[list[Row], int] = ([], 0)
        self.gate = live_orders.Gate(
            self._service,
            self._send_refused,
            self._cancel_refused,
            self._mark,
            self._unmark,
            self._cancel_lock,
        )
        service, settings = cast(ConnectorService, self.gate), runner.settings
        ground = Ground(service, CoreSource(service, settings), settings, runner.clock)
        cap = Decimal(str(runner.options.max_order_value))
        runner.state["execution_profile"] = shown(pick)
        session = str(runner.state["session"])
        self.runs = Runs(
            ground, runner.ref.key, pick, cap, "session", session, self._stopped, self._holds
        )

    # -- the writes --

    def _service(self) -> ConnectorService:
        return _SERVICE.get() or self.runner.desk

    def _stopped(self) -> bool:
        """Nothing of any run goes out any more."""
        call = _CALL.get()
        left = call is not None and call.left.is_set()
        return left or not self.runner.lock.held or self.runner._stop_asked()

    def _holds(self) -> bool:
        """Nothing goes out now: the newest decided bar is more than two bars old, or a newer bar is
        there."""
        bar, runner = self.decided, self.runner
        if bar is None or (self.seen is not None and self.seen > bar):
            return True
        if runner.clock() - bar > 2 * runner.interval:
            return True
        newest = newest_bar(*load_priced(runner.settings, self.plan.dataset))
        return newest is not None and newest > bar

    def _send_refused(self) -> bool:
        """Right before an order is written down, and again when it leaves: ``True`` or an error,
        and nothing is sent. An ended sign-in and a newer bar hold the run; a changed choice, a
        failed demo check and a Halt end the session."""
        call, runner = _CALL.get(), self.runner
        if call is None or call.left.is_set():
            return True
        try:
            if runner._before_send(None, call.left) or self._holds():
                return True
            other = live_choice.changed(runner.settings, runner.ref.key, self.plan, runner.clock())
        except SessionRefused as error:
            if error.code != SIGN_IN:
                raise
            return True
        except Exception as error:
            raise SessionRefused(ERROR, "the check before the send failed.") from error
        if other is not None:
            raise SessionRefused(ERROR, other)
        return False

    def _cancel_refused(self) -> bool:
        """Before a cancel leaves. While the session goes on, as before every write. At its end a
        cancel still goes out after a stop (``LIV-R2``), but never after a Halt, a failed demo
        check, an ended sign-in or the answer of ``live stop``."""
        call, runner = _CALL.get(), self.runner
        if call is None or call.left.is_set():
            return True
        if not self.winding:
            return runner._before_send(None, call.left)
        try:
            if not runner.lock.held or live_orders.answered(runner.files):
                return True
            if runner.desk.halted(runner.ref.key):
                return True
            runner._account()
        except Exception:
            return True
        return False

    def _mark(self, order_id: str) -> bool:
        """Note on disk the one cancel of ``order_id`` before it leaves (``LIV-R22``)."""
        call = _CALL.get()
        if call is None:
            return False
        with call.guard:
            marks = self.runner.state["cancels"]
            if call.left.is_set() or order_id in marks:
                return False
            self.runner.state["cancels"] = [*marks, order_id]
            self.runner.files.write(self.runner.state)
        return True

    def _unmark(self, order_id: str) -> None:
        call = _CALL.get()
        if call is None:
            return
        with call.guard:
            if not call.left.is_set():
                marks = [one for one in self.runner.state["cancels"] if one != order_id]
                self.runner.state["cancels"] = marks
                self.runner.files.write(self.runner.state)

    def _cancel_lock(self) -> Any:
        runner = self.runner
        return live_orders.cancel_lock(runner.settings.home, runner.ref) if self.winding else None

    # -- one step --

    def _run(self, step: Step, seconds: float) -> None:
        """Do ``step`` in a thread of its own, for at most ``seconds``; a stop is waited for at
        most ``stop_grace``."""
        runner = self.runner

        async def work(call: Call) -> None:
            _CALL.set(call)
            async with runner.connect(lambda: call.left.is_set() or self.gate.refused()) as service:
                runner._proved(service)
                _SERVICE.set(service)
                await step()

        deadline = runner.monotonic() + seconds
        call = Call(work, "live-run")
        asked = False
        while not call.done.wait(0.05):
            now = runner.monotonic()
            if not asked and runner._stop_asked():
                asked, deadline = True, min(deadline, now + runner.options.stop_grace)
            if now >= deadline:
                call.leave()
                call.done.wait(2.0)
                said = "a step of a run by the execution profile did not finish in time."
                raise SessionRefused(TIMEOUT, said)
        kind, value = call.outcome
        if kind == "error":
            raise value

    def _act(self, step: Step) -> bool:
        """Do one step of a run, handle what it ran into and look as between two bars; ``False``
        when it did not finish in time."""
        done = True
        try:
            self._run(step, self.runner.options.bar_timeout)
        except SessionRefused as error:
            if error.code != TIMEOUT:
                raise
            self._handle(error_entry(error))
            done = False
        self._told()
        self.runner.look()
        return done

    def _step(self) -> None:
        """Do what is due now, and begin what may begin."""
        for step in self.runs.due(self.runner.clock()):
            self._act(step)
        tried: set[Item] = set()
        while not self.runner._stop_asked() and (found := self.runs.startable(tried)) is not None:
            self._act(found)

    def _told(self) -> None:
        errors, sent = self.runs.take()
        self.runner.state["counts"]["orders"] += len(sent)
        for error in errors:
            if error["code"] not in _QUIET:
                self._handle(error)

    def _handle(self, error: Mapping[str, Any]) -> None:
        """What an error of a run means for the session, as for a bar (``LIV-R8``)."""
        runner = self.runner
        code, said, details = str(error["code"]), str(error["message"]), error["details"]
        runner.state["counts"]["errors"] += 1
        unknown = bool(open_orders(runner.desk, runner.ref.key, runner.journal))
        what = meaning(code, unknown)
        sent = None if self.decided is None else runner._sent(self.decided)
        if what.kind == "end":
            raise runner._classified(code, details, said, sent)
        if (code in NOT_PLACED or code == TIMEOUT) and not self.failed:
            self.failed = True  # bars count, not orders
            runner.failures += 1
            if runner.failures >= self._failures:
                raise Ended(FAILING, f"{runner.failures} bars in a row failed with {code}.", code)
        if what.reason == "SIGN_IN":
            runner.refuse(runner.signed)
        elif what.reason == "VENUE":
            runner.lost(code, said, details, "VENUE")
        if what.kind != "go_on" or unknown:
            runner.ready(account=what.reason == "VENUE")

    def _publish(self) -> None:
        """What ``live status`` says of the runs, and what a rule refused at the bar."""
        runner = self.runner
        rows = self.runs.rows()
        told = (rows, runner.state["counts"]["orders"])
        if told != self._shown:
            self._shown, runner.state["runs"] = told, rows
            runner.files.write(runner.state)
        if refused := self.runs.rejected:
            self.runs.rejected = []
            bar = runner.state["bar"]
            if bar is not None and bar["state"] == "done" and self.decided is not None:
                named = "; ".join(f"{row['symbol']} {row['code']}" for row in refused[:3])
                said = "; ".join(filter(None, [bar["reason"], f"rejected: {named}"]))
                runner._note(self.decided, "done", said)

    # -- the bars --

    def begin(self) -> None:
        return None  # its own orders are taken back and read before its first bar

    def seen_bar(self, bar: datetime) -> None:
        self.seen = bar

    def decision(self) -> Execution:
        """What the decision of the next bar is handed to."""
        self._decision = _Decision(self.runner, self.runs.pick)
        return self._decision

    def failed_since_bar(self) -> bool:
        return self.failed

    def before_bar(self) -> bool:
        """Before a bar is decided: nothing of a run is open any more (``LIV-R22``); ``False`` when
        that cannot be told. Runs take back their own orders. :func:`~live_orders.clear` then takes
        back what an earlier run or process left, and after a restart the runs of that process are
        read and ended."""
        if self.paper:
            return True
        runner = self.runner
        if self.runs.open_ids() and not self._stand_down():
            return False
        if not live_orders.clear(runner):
            return False
        if not self._recovered:
            runner.ready(account=False)
            if not self._act(functools.partial(self.runs.recover, runner.journal.settled())):
                return False
            self._recovered = True
        elif self.runs.open_ids() and not self._stand_down():
            return False
        return not self.runs.open_ids()

    def _stand_down(self) -> bool:
        runner = self.runner
        runner.ready(account=False)  # what has no answer is settled first (LIV-R10)
        return self._act(functools.partial(self.runs.stand_down, runner.journal.settled()))

    def after_bar(self, bar: datetime) -> None:
        """The bar is decided: the runs follow it."""
        runner, decision = self.runner, self._decision
        assert decision is not None  # noqa: S101 - a decided bar was handed one
        self.decided, self.failed = bar, False
        if decision.foreseen is not None:
            runner.state["bar"]["schedule"] = decision.foreseen
            runner.files.write(runner.state)
        if self.paper:
            return
        self.runs.follow(decision.wants)
        self._step()
        self._publish()

    def between(self, seconds: float) -> None:
        """The time between two looks for a new bar: the runs work meanwhile, and a stop, a Halt,
        the account and a changed choice are looked for as between two bars."""
        runner = self.runner
        until = runner.monotonic() + seconds
        while True:
            if self.paper or not self.runs.working():
                return runner._pause(max(0.0, until - runner.monotonic()))
            if runner._signed_in(runner.look()):
                live_choice.require_same(runner.settings, runner.ref.key, self.plan, runner.clock())
                self._step()
                self._publish()
            left = until - runner.monotonic()
            if left <= 0 or runner._stop_asked():
                return None
            due = self.runs.next_due()
            wait = left if due is None else (due - runner.clock()).total_seconds()
            runner._pause(min(left, max(0.05, wait)))

    def wind_down(self, stop: dict[str, Any]) -> dict[str, Any]:
        """The session ends: each run takes back its open order with one cancel, and nothing new
        goes out (``EXP-R13``, ``LIV-R2``). No cancel after a Halt, a failed demo check or an ended
        sign-in. The end says what may still rest."""
        runner = self.runner
        if self.paper or not runner.lock.held:
            return stop
        if not (self.runs.working() or self.runs.open_ids()):
            return stop
        if stop["code"] not in (DEMO_ONLY, SIGN_IN):  # a Halt reads once and writes nothing
            self.winding = True
            try:
                step = functools.partial(self.runs.end_all, runner.journal.settled())
                self._run(step, runner.options.stop_grace)
            except Exception as error:  # the end is written whatever happens here
                log.warning("the orders of the runs were not taken back: %s", type(error).__name__)
        if not (ids := self.runs.open_ids()):
            return stop
        more = f" and {len(ids) - 3} more" if len(ids) > 3 else ""
        rest = f"Orders of its runs may still rest at the venue: {', '.join(ids[:3])}{more}."
        look = f"Look: vth connectors orders {runner.ref.key}"
        return {**stop, "message": f"{stop['message']} {rest} {look}"}
