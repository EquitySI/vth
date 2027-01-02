"""A live session and ``vth live run`` work the order of a bar by the execution profile in force
(Spec 44 section 15): which profile counts at a bar, what a dry run shows, and ``vth live run``.

Each order that a bar decides is one run (``services.execution.profile_run``).
``services.live_profile_runs`` holds the runs of one account, and
``services.live_profile_session`` works them between the bars of a live session. Every run sends
through a :class:`~vector_trading.services.live_orders.Gate`.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any, Final, Protocol, cast

from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import OrderStatus
from vector_trading.connectors.service import AccountRef, ConnectorService, utc_now
from vector_trading.errors import ConfigError
from vector_trading.services import live, live_choice, live_orders, profiles
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.errors import ExecutionError, ExecutionSuperseded
from vector_trading.services.execution.journal import ExecJournal, journal_path
from vector_trading.services.execution.models import iso_z
from vector_trading.services.execution.profile_choice import Pick
from vector_trading.services.execution.profile_journal import began_by_bars, past_runs
from vector_trading.services.execution.profile_report import slices_of
from vector_trading.services.execution.profiles.own_orders import (
    UNKNOWN_AT_MOST,
    OwnOrder,
    status_of,
)
from vector_trading.services.execution.profiles.starting import Ground
from vector_trading.services.execution.source import CoreSource
from vector_trading.services.live_journal import Journal, of_a_session
from vector_trading.services.live_profile_runs import (
    BROKEN,
    Accepted,
    Holdings,
    Item,
    Row,
    Runs,
    Wanted,
    ready_for,
    wants_of,
)
from vector_trading.services.live_session_base import (
    ERROR,
    UNSETTLED,
    Files,
    SessionRefused,
    require_sign_in,
    write_synced,
)
from vector_trading.services.live_wait import Connect, open_orders, stored, take_lock
from vector_trading.services.paper import _iso
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db as strategy_db
from vector_trading.services.strategies.choice import Choice

__all__ = [
    "Execution",
    "Foreseen",
    "followed",
    "follows",
    "foresee",
    "left_by_runs",
    "live_run",
    "may_trade",
    "refuse_left",
    "require_bars",
    "shown",
    "unsettled",
]

#: The connector service of ``live run``, on its one event loop.
_SERVICE: Final[contextvars.ContextVar[ConnectorService | None]] = contextvars.ContextVar(
    "live_run_service", default=None
)


# -- which profile counts --------------------------------------------------------------------------


class Execution(Protocol):
    """Works the orders of one bar by the execution profile ``pick``."""

    pick: Pick

    def check_bars(self, run: Any, market: str | None, interval: str, now: datetime) -> None:
        """Refuse a run whose bars never close while trading time of the profile is left."""

    async def work(
        self, service: ConnectorService, accepted: Accepted, holdings: Holdings, *, dry_run: bool
    ) -> tuple[list[Row], list[Row], list[Row]]:
        """The order rows, the errors and the rejected rows of the report of the bar."""


def follows(settings: Settings, key: str, at: datetime) -> Pick | None:
    """The execution profile that counts for the orders of the account at ``at``."""
    return profile_choice.for_bars(settings, key, strategy_db.in_force(settings, key, at))


def require_bars(
    settings: Settings, pick: Pick, run: Any, market: str | None, interval: str, now: datetime
) -> None:
    """``EXEC_PROFILE_BAR`` when no bar of ``interval`` closes while trading time of the profile
    is left, by the market profile of the version ``run``, else ``market`` (Spec 44 section 15)."""
    chosen = profile_choice.take(settings, pick)
    if run is not None:
        found = run.profile.to_dict()
    else:
        kinds = ("spot", "future")
        found = profiles.get_profile(settings, market or "binance_spot", kinds=kinds).to_dict()
    if (problem := profile_choice.bar_problem(chosen, found, interval, now)) is not None:
        raise problem


def shown(pick: Pick) -> Row:
    """A chosen profile as a report and ``live status`` show it."""
    return {"id": pick.id, "version": pick.version, "sha256": pick.sha256, "from": pick.origin}


def followed(
    settings: Settings, key: str, bar: datetime, execution: Execution | None
) -> Row | None:
    """The profile that counts for the orders of ``bar`` as the report shows it, or ``None``. A run
    that would not work them by it refuses before anything is sent (``EXP-R17``)."""
    pick = follows(settings, key, bar)
    asked = None if execution is None else execution.pick
    if pick is None and asked is None:
        return None
    if live_choice.identity(pick) != live_choice.identity(asked):
        raise ConfigError(
            f"the execution profile of '{key}' at the bar {_iso(bar)} is {pick or 'none'}, and "
            f"this run works by {asked or 'none'}: the choice changed after that bar. Nothing was "
            "sent."
        )
    assert pick is not None  # noqa: S101 - one of the two is there, so both are
    return shown(pick)


# -- orders that a run by a profile left -----------------------------------------------------------


def left_by_runs(settings: Settings, ref: AccountRef, desk: ConnectorService) -> list[OwnOrder]:
    """The orders of runs by a profile, of a session or of ``live run``, that the files do not say
    to be over. An account that never had such a run has none, and no venue is asked for it."""
    journal = ExecJournal(journal_path(settings.home, ref.connector, ref.account))
    if not began_by_bars(journal):
        return []
    sent = desk.send_journal(ref.key).read()  # an order that is not there never left
    words = Journal(settings.home, ref).settled()
    return [
        one
        for run in past_runs(journal)
        for one in run.orders
        if one.handed
        and one.state != "settled"
        and one.client_order_id in sent
        and words.get(one.client_order_id, {}).get("result", "at_venue") == "at_venue"
    ]


async def may_trade(
    settings: Settings,
    service: ConnectorService,
    ref: AccountRef,
    left: Sequence[OwnOrder],
    at: datetime,
) -> list[str]:
    """The ids of ``left`` that may still trade, by reading only: listed as open, or not found to
    be over. An order that the venue had taken, lists no more and cannot look up is over once it
    had ``UNKNOWN_AT_MOST`` to show it, as for a run. A read that fails is raised."""
    key, journal = ref.key, Journal(settings.home, ref)
    unknown = set(open_orders(service, key, journal))  # without a known result
    sent = {one.client_order_id: one.sent_at for one in left}
    numbers = live_orders.numbers_of(service, key, journal.settled())
    found = live_orders.resting(await service.open_orders(key), sent, *numbers, at)
    if found.doubt:  # the venue lists an order that can be one of these
        return sorted(sent)
    rests = set(found.ours)
    for one in left:
        name = one.client_order_id
        if name in rests:
            continue
        if service.finds_orders(key, unanswered=name in unknown):
            state = await service.find_order(key, name)
            status = None if state is None else status_of(state.get("status"))
            if status is not None and status is not OrderStatus.UNKNOWN:
                if status not in live_orders.FINAL:
                    rests.add(name)
                continue
        if name in unknown or at - (one.earlier or one.sent_at) < UNKNOWN_AT_MOST:
            rests.add(name)
    return sorted(rests)


def unsettled(key: str, whose: str, ids: Sequence[str], why: str = "") -> SessionRefused:
    """``LIVE_SESSION_UNSETTLED``: orders of ``whose`` may still trade, and how to clear them."""
    more = f" and {len(ids) - 3} more" if len(ids) > 3 else ""
    return SessionRefused(
        UNSETTLED,
        f"{whose} left orders that may still trade: {', '.join(ids[:3])}{more}. {why}Nothing was "
        f"decided or sent. Take an open one back with 'vth connectors cancel {key} "
        "--client-order-id ID'. For one without a known result, look at the venue, then run "
        f"'vth live start {key}' with its options and --orders-checked.",
        account=key,
        orders=list(ids),
    )


def _of_a_profile(key: str) -> str:
    return f"a run by an execution profile of '{key}'"


async def refuse_left(
    settings: Settings, service: ConnectorService, key: str, clock: Callable[[], datetime]
) -> None:
    """``vth live run`` without a profile: ``LIVE_SESSION_UNSETTLED`` while an order that a run by a
    profile left may still trade (``EXP-R17``). Paper sends nothing, so it is not asked."""
    ref = AccountRef.parse(key)
    if Choice.of(strategy_db.in_force(settings, ref.key, clock())).paper:
        return
    if not (left := left_by_runs(settings, ref, service)):
        return
    try:
        ids = await may_trade(settings, service, ref, left, clock())
    except ConnectorError as error:
        ids = [one.client_order_id for one in left]
        why = f"The venue could not be asked about them ({error.code}). "
        raise unsettled(ref.key, _of_a_profile(ref.key), ids, why) from error
    if ids:
        raise unsettled(ref.key, _of_a_profile(ref.key), ids)


# -- a dry run -------------------------------------------------------------------------------------


async def foresee(
    ground: Ground, account: str, pick: Pick, wants: Sequence[Wanted]
) -> tuple[list[Row], list[Row]]:
    """The order rows with their schedules and the rejected rows, as a dry run and paper show them;
    nothing is written or sent."""
    orders: list[Row] = []
    rejected: list[Row] = []
    for want in sorted(wants, key=lambda one: not one.reducing):
        try:
            ready = await ready_for(ground, account, want, pick)
        except ExecutionError as error:
            if isinstance(error, BROKEN):
                raise
            rejected.append(want.rejected(error))
            continue
        assert ready.plan is not None  # noqa: S101 - ready_for raises without one
        rules = ready.work.constraints
        planned = slices_of(ready.started.chosen, ready.plan, want.qty, rules, want.price)
        orders.append(
            {
                "client_order_id": want.order_id,
                "symbol": want.symbol,
                "side": want.side.value,
                "type": "LIMIT",
                "qty": str(want.qty),
                "reference_price": str(want.price),
                "dry_run": True,
                "would_submit": True,
                "problems": [],
                "duplicate": None,
                "schedule": [{"due_at": iso_z(s.due_at), "qty": str(s.qty)} for s in planned],
            }
        )
    return orders, rejected


class Foreseen:
    """The :class:`Execution` of a dry run: each order with its schedule."""

    def __init__(
        self, settings: Settings, account: str, pick: Pick, clock: Callable[[], datetime] = utc_now
    ) -> None:
        self.settings, self.account, self.pick, self.clock = settings, account, pick, clock

    def check_bars(self, run: Any, market: str | None, interval: str, now: datetime) -> None:
        require_bars(self.settings, self.pick, run, market, interval, now)

    async def work(
        self, service: ConnectorService, accepted: Accepted, holdings: Holdings, *, dry_run: bool
    ) -> tuple[list[Row], list[Row], list[Row]]:
        if not dry_run:
            raise ConfigError("this run only shows the schedules. Nothing was sent.")
        ground = Ground(service, CoreSource(service, self.settings), self.settings, self.clock)
        wants = wants_of(accepted, holdings)
        orders, rejected = await foresee(ground, self.account, self.pick, wants)
        return orders, [], rejected


# -- live run --------------------------------------------------------------------------------------


class _Foreground:
    """``vth live run`` by a profile: one bar, and its runs to their end."""

    def __init__(
        self,
        settings: Settings,
        connect: Connect,
        ref: AccountRef,
        pick: Pick,
        token: Any,
        clock: Callable[[], datetime],
        sleep: Callable[[float], Awaitable[None]],
        gone: Callable[[], bool] | None,
        asked: dict[str, Any],
    ) -> None:
        self.settings, self.connect, self.ref, self.pick = settings, connect, ref, pick
        self.token, self.clock, self.sleep, self.asked = token, clock, sleep, asked
        self.gone = gone or (lambda: False)
        self.files = Files(settings.home, ref)
        self.lock = FileLock(self.files.lock)
        self.desk = connect(lambda: True)
        self._marks: set[str] = set()
        self.gate = live_orders.Gate(
            lambda: _SERVICE.get() or self.desk,
            self._send_refused,
            self._cancel_refused,
            self._mark,
            self._marks.discard,
            self._cancel_lock,
        )

    def check_bars(self, run: Any, market: str | None, interval: str, now: datetime) -> None:
        require_bars(self.settings, self.pick, run, market, interval, now)

    def run(self) -> Row:
        take_lock(self.lock, self.ref.key)
        told = FileLock(self.files.run_lock)
        try:
            with contextlib.suppress(FileNotFoundError):
                self.files.stop.unlink()
            self._forget()  # what a run that died left
            take_lock(told, self.ref.key)
            return asyncio.run(self._once())
        finally:
            self._forget()
            told.release()
            self.lock.release()

    async def _once(self) -> Row:
        async with self.connect(self.gate.refused) as service:
            _SERVICE.set(service)
            stored(self.desk, self.ref)  # a demo account, or nothing is decided
            await self._refuse_leftovers(service)
            return await live.run_live(
                self.settings,
                service=service,
                target=self.ref.key,
                dry_run=False,
                clock=self.clock,
                execution=self,
                **self.asked,
            )

    async def _refuse_leftovers(self, service: ConnectorService) -> None:
        """Nothing is decided while an order of an earlier session or ``live run`` may still rest or
        has no known result."""
        key = self.ref.key
        journal = Journal(self.settings.home, self.ref, self.lock)
        listed = [str(row.get("client_order_id")) for row in await service.open_orders(key)]
        left = {*open_orders(service, key, journal)}
        left.update(one for one in listed if of_a_session(self.ref, one))
        if left:
            raise unsettled(key, f"an earlier session or live run of '{key}'", sorted(left))

    async def work(
        self, service: ConnectorService, accepted: Accepted, holdings: Holdings, *, dry_run: bool
    ) -> tuple[list[Row], list[Row], list[Row]]:
        settings, key = self.settings, self.ref.key
        wants = wants_of(accepted, holdings)
        if dry_run:  # the account is on paper
            ground = Ground(service, CoreSource(service, settings), settings, self.clock)
            orders, rejected = await foresee(ground, key, self.pick, wants)
            return orders, [], rejected
        gate = cast(ConnectorService, self.gate)
        ground = Ground(gate, CoreSource(gate, settings), settings, self.clock)
        cap = Decimal(str(self.asked["max_order_value"]))
        runs = Runs(ground, key, self.pick, cap, "live_run", None, self._stopped)
        await runs.recover(Journal(settings.home, self.ref, self.lock).settled())
        runs.follow(wants)
        await self._to_the_end(runs, service)
        errors, _ = runs.take()
        errors = [
            {name: value for name, value in error.items() if name != "exit_code"}
            for error in errors
            if error["code"] != ExecutionSuperseded.code
        ]
        return runs.order_rows(), errors, runs.rejected

    async def _to_the_end(self, runs: Runs, service: ConnectorService) -> None:
        """Work the runs until each has ended, the smaller ones first."""
        told: list[Row] | None = None
        while True:
            for step in runs.due(self.clock()):
                await step()
            tried: set[Item] = set()
            while (found := runs.startable(tried)) is not None:
                await found()
            if self._stopped() or service.halted(self.ref.key):
                runs.stop_all()
            runs.drop_stuck()
            if (rows := runs.rows()) != told:
                told = rows
                self._tell(rows)
            if not runs.working():
                return
            due = runs.next_due()
            wait = 1.0 if due is None else (due - self.clock()).total_seconds()
            await self.sleep(min(1.0, max(0.05, wait)))

    # -- what live status reads --

    def _tell(self, rows: list[Row]) -> None:
        """Say what the runs do. It is only read, so a write that fails stops nothing."""
        said = {"execution_profile": shown(self.pick), "runs": rows}
        with contextlib.suppress(OSError):
            write_synced(self.files.run, (json.dumps(said, sort_keys=True) + "\n").encode())

    def _forget(self) -> None:
        with contextlib.suppress(OSError):
            self.files.run.unlink()

    # -- the writes --

    def _stopped(self) -> bool:
        left = bool(self.token.cancelled) or self.gone()
        return not self.lock.held or left or self.files.stop_asked()

    def _send_refused(self) -> bool:
        if self._stopped() or self.desk.halted(self.ref.key):
            return True
        require_sign_in(stored(self.desk, self.ref), self.clock())
        row = strategy_db.in_force(self.settings, self.ref.key, self.clock())
        if Choice.of(row).paper:
            said = f"account '{self.ref.key}' is on paper now. Nothing was sent."
            raise SessionRefused(ERROR, said)
        return False

    def _cancel_refused(self) -> bool:
        """A stop still takes an open order back, but no cancel goes out after a Halt, a failed demo
        check, an ended sign-in or the answer of ``live stop``."""
        if not self.lock.held or live_orders.answered(self.files) or self.desk.halted(self.ref.key):
            return True
        try:
            require_sign_in(stored(self.desk, self.ref), self.clock())
        except SessionRefused:
            return True
        return False

    def _mark(self, order_id: str) -> bool:
        new = order_id not in self._marks
        self._marks.add(order_id)
        return new

    def _cancel_lock(self) -> Any:
        return live_orders.cancel_lock(self.settings.home, self.ref) if self._stopped() else None


def live_run(
    settings: Settings,
    connect: Connect,
    token: Any,
    *,
    target: str,
    clock: Callable[[], datetime] = utc_now,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    gone: Callable[[], bool] | None = None,
    **asked: Any,
) -> Row:
    """``vth live run --live`` of an account with an execution profile: decide one bar and work its
    runs to their end, smaller first. ``token``, ``gone`` (the caller left) and ``live stop`` end
    them sooner. ``asked`` are the options of ``run_live``. It holds the lock of the session of the
    account while it works."""
    ref = AccountRef.parse(target)
    if (pick := follows(settings, ref.key, clock())) is None:
        raise ConfigError(f"'{ref.key}' has no execution profile.")
    profile_choice.algo_of(profile_choice.take(settings, pick))  # refused before anything
    return _Foreground(settings, connect, ref, pick, token, clock, sleep, gone, asked).run()
