"""The start of a run by an execution profile, its rerun, and the loop that works it (Spec 44
section 13).

Everything that can refuse the order is asked before the first journal row is written and before
anything is sent. A rerun of a run that had begun goes by its first row: what is open is settled
first, and only then it goes on (``EXP-R16``).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from vector_trading.connectors.models import Constraints, Quote
from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.services.execution.algos import SteppingAlgo
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionParentConflict,
    ExecutionProfileAlgo,
)
from vector_trading.services.execution.journal import ExecJournal, journal_path
from vector_trading.services.execution.plan import quantize_tick
from vector_trading.services.execution.profile_choice import Chosen, Pick, algo_of, take
from vector_trading.services.execution.profile_journal import (
    Asked,
    RunJournal,
    Started,
    derived_id,
    find_started,
    held_by_one,
    held_order,
    held_start,
    refuse_an_ended_run,
)
from vector_trading.services.execution.profile_run import ProfileRun
from vector_trading.services.execution.profiles.own_orders import RETRY
from vector_trading.services.execution.profiles.start_checks import (
    check_algo,
    check_order,
    no_time,
    parent_of,
    problems,
)
from vector_trading.services.execution.rules import Work, usable_quote
from vector_trading.services.execution.source import ProfileSource
from vector_trading.services.execution.trading_clock import Schedule, schedule
from vector_trading.services.execution.venue_forms import VenueForms
from vector_trading.services.settings import Settings

__all__ = ["Ground", "Ready", "prepare", "work_to_the_end"]

Notify = Callable[[Mapping[str, Any]], None]


@dataclass(frozen=True)
class Ground:
    """What a run stands on: the service, the market, the home and the clock."""

    service: ConnectorService
    source: ProfileSource
    settings: Settings
    clock: Callable[[], datetime]

    def journal(self, account: str) -> ExecJournal:
        ref = AccountRef.parse(account)
        return ExecJournal(journal_path(Path(self.settings.home), ref.connector, ref.account))


@dataclass(frozen=True)
class Ready:
    """A new order that was looked at: what it would start with, and what refuses it now. ``plan``
    is ``None`` when no trading time is left, which is then the first of ``refused``."""

    started: Started
    plan: Schedule | None
    algo: SteppingAlgo
    work: Work
    refused: tuple[ExecutionError, ...]


async def prepare(ground: Ground, asked: Asked, pick: Pick, parent_id: str) -> Ready:
    """Look at a new order without writing or sending anything. A profile, an algorithm or an order
    that cannot be used is raised; what the market or the clock refuses now is in ``refused``."""
    now = ground.clock()
    decided = now.replace(microsecond=0)
    chosen = take(ground.settings, pick)
    algo = algo_of(chosen)
    constraints, unit = await ground.source.instrument(asked.account, asked.symbol)
    plan = schedule(chosen.profile.timing, decided)
    quoted = ground.service.supports_quote(asked.account)
    quote: Quote | None = None
    if quoted:
        try:
            quote = await ground.source.quote(asked.account, asked.symbol, now)
        except RETRY:
            quote = None  # no quote now: EXEC_RULE_DATA says so
    work = Work(
        ground.clock(), asked.side, asked.qty, asked.limit_price, constraints, quote,
    )  # fmt: skip
    forms = VenueForms(*ground.service.order_forms(asked.account))
    pace = chosen.profile.timing.pace
    some = plan or Schedule(((decided, decided + pace),), (), pace, pace, 1, None)
    parent = parent_of(chosen, some, parent_id, asked.account, work)
    check_order(parent, constraints, forms)
    check_algo(chosen, algo, parent, constraints)
    refused: list[ExecutionError] = [no_time(chosen)] if plan is None else []
    if plan is not None:
        share = chosen.profile.size.volume_share
        kept = share is None or ground.source.kept_since(asked.symbol) is not None
        refused += problems(chosen, plan, work, kept=kept, quoted=quoted)
    touch = usable_quote(chosen.profile, work)
    started = Started(
        parent_id=parent_id,
        asked=asked,
        chosen=chosen,
        algo_version=str(algo.version),
        decided=decided,
        bid=None if touch is None else touch.bid,
        ask=None if touch is None else touch.ask,
        price=None if touch is None else _middle(touch, constraints),
        price_unit=unit,
    )
    return Ready(started, plan, algo, work, tuple(refused))


def _middle(quote: Quote, constraints: Constraints) -> Decimal:
    return quantize_tick((quote.bid + quote.ask) / 2, constraints.tick_size)


async def _begin(
    ground: Ground,
    asked: Asked,
    pick: Pick,
    parent_id: str,
    journal: ExecJournal,
    notify: Notify,
    stopped: Callable[[], bool],
    written: Callable[[], None],
) -> ProfileRun:
    """A new run: nothing is written before every check has passed. ``written`` is told once the
    first row is on the disk."""
    ready = await prepare(ground, asked, pick, parent_id)
    if ready.refused or ready.plan is None:
        raise ready.refused[0]
    used = ground.service.send_journal(asked.account).read()
    if any(one.startswith(f"{parent_id}-") for one in used):
        raise ExecutionParentConflict(
            f"parent '{parent_id}' cannot be used: orders with its id were sent before, and the "
            "execution journal does not know them. Nothing was sent. Use a new --parent-id.",
            details={"parent_id": parent_id, "reason": "content_mismatch"},
        )
    rows = RunJournal(journal, parent_id)
    started = ready.started
    notify(rows.write("profile_plan", started.decided, **started.row()))
    written()  # from here on a command without an id finds this run
    notify(rows.write("profile_started", ground.clock()))
    return ProfileRun(
        ground.service, ground.source, ground.clock, rows, started, ready.plan, ready.algo,
        ready.work.constraints, notify, stopped,
    )  # fmt: skip


async def _again(
    ground: Ground,
    started: Started,
    journal: ExecJournal,
    notify: Notify,
    stopped: Callable[[], bool],
) -> ProfileRun:
    """A run that had begun: with what it started with, whatever is installed by now. Its first row
    has the whole profile, so it can take its open orders back also when the profile is gone."""
    chosen, asked = started.chosen, started.asked
    plan = schedule(chosen.profile.timing, started.decided)
    if plan is None:
        raise no_time(chosen)
    algo, gone = _still_here(ground, started)
    constraints, _ = await ground.source.instrument(asked.account, asked.symbol)
    rows = RunJournal(journal, started.parent_id)
    rows.orders()  # a row that cannot be read refuses before anything is written
    notify(rows.write("profile_started", ground.clock()))
    run = ProfileRun(
        ground.service, ground.source, ground.clock, rows, started, plan, algo, constraints,
        notify, stopped,
    )  # fmt: skip
    run.desk.resume()
    if gone is not None:
        run.leave(gone)
    return run


def _still_here(
    ground: Ground, started: Started
) -> tuple[SteppingAlgo | None, ExecutionError | None]:
    """The algorithm of the run, or why the run cannot go on: its profile is gone or was changed, or
    its algorithm is. Then it still settles what it has at the venue, sends nothing new and stops
    with that reason."""
    chosen: Chosen = started.chosen
    try:
        take(ground.settings, Pick(chosen.id, chosen.version, chosen.sha256, chosen.origin))
        algo = algo_of(chosen)
    except ExecutionError as error:
        return None, error
    version = str(algo.version)
    if version == started.algo_version:
        return algo, None
    return None, ExecutionProfileAlgo(
        f"the run began with version {started.algo_version} of the algorithm "
        f"'{chosen.profile.algorithm.name}', and version {version} is installed. Its open orders "
        "were taken back. Send the rest as a new order.",
        details={"execution_profile": chosen.id, "version": chosen.version, "installed": version},
    )


async def work_to_the_end(
    ground: Ground,
    asked: Asked,
    pick: Pick,
    parent_id: str | None,
    sleep_until: Callable[[datetime], Awaitable[None]],
    stopped: Callable[[], bool],
    notify: Notify = lambda row: None,
) -> ProfileRun:
    """Start the order, or go on with the run that this command began before, and work it to its
    end. ``sleep_until`` may come back early: ``stopped`` is asked at
    every look and right before each send. Without a parent id one command at a time works an
    order, it is turned away while one with an id starts that order, and it never goes on with a run
    that has ended."""
    journal = ground.journal(asked.account)
    home = Path(ground.settings.home)
    with (
        held_order(home, asked, pick, parent_id),
        held_start(home, asked, pick, parent_id) as written,
    ):
        known = find_started(journal, asked, pick, parent_id)
        now = ground.clock().replace(microsecond=0)
        name = parent_id or (derived_id(asked, pick, now) if known is None else known.parent_id)
        with held_by_one(home, asked.account, name):
            if parent_id is None:
                refuse_an_ended_run(journal, name)
            known = find_started(journal, asked, pick, name)
            if known is None:
                run = await _begin(ground, asked, pick, name, journal, notify, stopped, written)
            else:
                run = await _again(ground, known, journal, notify, stopped)
                written()
            while True:
                due = await run.look()
                if due is None:
                    return run
                if due > ground.clock():
                    await sleep_until(due)
