"""The execution runtime: the only object with a service, a clock and a sleeper (Spec 35 section 5).

It plans once, persists the plan, walks it through ``ExecutionAlgo.decide`` and sends every child
through ``ConnectorService.submit``; an algorithm never sees the service. Terminal states follow
section 6: ``DONE``, ``EXPIRED`` (with ``EXEC_UNFILLED``) or ``STOPPED``.

A child is in the journal as it was priced before it is handed over, so a rerun repeats exactly
that order. What a run reports and cancels are the children of the parent, whichever attempt sent
them (sections 6 and 11).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from vector_trading.connectors.errors import (
    AccountHalted,
    ConnectorError,
    ConstraintViolation,
    UnknownOrderState,
)
from vector_trading.connectors.models import (
    Constraints,
    OrderRequest,
    OrderStatus,
    OrderType,
    Side,
    TimeInForce,
)
from vector_trading.connectors.service import AccountRef, ConnectorService
from vector_trading.services.execution.algos import (
    ExecutionAlgo,
    HistoryPlanner,
    get_algo,
    history_planner,
)
from vector_trading.services.execution.algos.common import check_parent
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionParam,
    ExecutionPluginError,
    ExecutionUnfilled,
)
from vector_trading.services.execution.journal import (
    JOURNAL_SCHEMA,
    ExecJournal,
    journal_path,
    plan_document,
)
from vector_trading.services.execution.models import (
    Child,
    ChildState,
    Decision,
    Finish,
    History,
    ParentOrder,
    ParentState,
    PriceRule,
    Refuse,
    Send,
    Slice,
    Snapshot,
    Wait,
    iso_z,
)
from vector_trading.services.execution.plan import (
    content_hash,
    largest_workable_n,
    validate_plan,
)
from vector_trading.services.execution.plugins import (
    BUILTIN_PACKAGE,
    algo_package,
    check_external_plan,
    check_touch,
)
from vector_trading.services.execution.source import (
    MarketSource,
    max_quote_age,
    quote_error_reason,
)
from vector_trading.services.execution.venue_forms import (
    NoForm,
    VenueForms,
    day_orders_text,
    runs_as_limit_text,
)

__all__ = ["ExecutionRuntime"]

logger = logging.getLogger(__name__)

_MAX_PAGES = 1000
_DECISIONS = frozenset({Send, Wait, Finish, Refuse})
_OPEN = frozenset(
    {
        OrderStatus.PENDING,
        OrderStatus.NEW,
        OrderStatus.PARTIALLY_FILLED,
        OrderStatus.UNKNOWN,
    }
)


def _status(value: Any) -> OrderStatus:
    """The ack's status word as an ``OrderStatus``; an unknown word is ``UNKNOWN``."""
    try:
        return OrderStatus(str(value))
    except ValueError:
        return OrderStatus.UNKNOWN


@dataclass
class _Family:
    """The children of one parent, whichever attempt sent them."""

    slices: tuple[Slice, ...]
    touch: bool  # the algorithm declares ``needs_touch``
    #: What earlier attempts priced, and so may have handed over, by index.
    priced: Mapping[int, Child]
    #: The last known status of each child that is known to be sent, by id. A reconcile adds to it.
    sent: dict[str, OrderStatus]
    forms: VenueForms  # what the venue takes
    #: The children that go out as DAY in place of GTC or IOC, by id: none rests under a new slice.
    day_orders: set[str] = field(default_factory=set)
    #: What this attempt handed over.
    children: list[ChildState] = field(default_factory=list)


class ExecutionRuntime:
    """Plan, persist, decide, submit and reconcile one parent order."""

    def __init__(
        self,
        service: ConnectorService,
        source: MarketSource,
        clock: Callable[[], datetime],
        sleep_until: Callable[[datetime], Awaitable[None]],
        home: Path,
        *,
        max_quote_age_seconds: int | timedelta = 5,
        notify: Callable[[str], None] = lambda text: None,
    ) -> None:
        self.service = service
        self.source = source
        self._clock = clock
        self._sleep_until = sleep_until
        self.home = Path(home)
        self.max_quote_age = max_quote_age(max_quote_age_seconds)
        self._notify = notify  # a line for the person, at the moment when it matters

    # ------------------------------------------------------------------ entry

    async def run(self, parent: ParentOrder, *, dry_run: bool = True) -> dict[str, Any]:
        """Advance one parent and return its ``vt.exec.run.v1`` report.

        An ``EXPIRED`` run raises :class:`ExecutionUnfilled` with that same report under
        ``error.details`` (Spec 35 section 10).
        """
        ref = AccountRef.parse(parent.account)
        algo = get_algo(parent.algo)
        constraints = await self.source.constraints(parent.account, parent.symbol)
        forms = VenueForms(*self.service.order_forms(parent.account))
        if (runs := forms.parent(parent)) is not parent:
            self._notify(runs_as_limit_text(parent))
            parent, algo = runs, get_algo(runs.algo)
        # A quantity off the step is refused here, whatever the algorithm's own ``validate`` does.
        # The limit price stays the algorithm's to check: a touch-priced child may never use it.
        check_parent(replace(parent, limit_price=None), constraints)
        planner = history_planner(algo)
        history: History = ()
        if planner is not None:
            history = await self.source.history(
                parent.account, parent.symbol, before=parent.window.start
            )
        algo.validate(parent, constraints)
        slices = self._plan(algo, planner, parent, constraints, history)
        package = algo_package(parent.algo)
        if package == BUILTIN_PACKAGE:
            validate_plan(parent, slices, algo.name)
        else:
            slices = check_external_plan(package, parent, slices, validate_plan)
        touch = check_touch(package, algo, parent, slices)
        forms.check_plan(slices)
        digest = content_hash(parent, slices)
        journal = ExecJournal(journal_path(self.home, ref.connector, ref.account))
        rows = journal.read(parent.parent_id)
        attempt = journal.next_attempt(rows, parent.parent_id)
        profile = "touch" if touch else self._profile(algo, parent, history)
        persisted = journal.plan(rows, parent.parent_id, digest)
        family = _Family(
            slices=slices,
            touch=touch,
            priced=journal.priced(rows, parent.parent_id, slices),
            sent={
                client_order_id: _status(word)
                for client_order_id, word in journal.sent(rows, parent.parent_id).items()
            },
            forms=forms,
        )
        if persisted is None:
            journal.append(
                plan_document(
                    parent=parent,
                    slices=slices,
                    attempt=attempt,
                    at=self._clock(),
                    profile=profile,
                )
            )
        if dry_run:
            return await self._dry_run(
                parent, algo, family, journal, attempt, digest, profile, history
            )
        return await self._live(parent, algo, family, journal, attempt, digest, profile, history)

    # ------------------------------------------------------------------ planning

    def _plan(
        self,
        algo: ExecutionAlgo,
        planner: HistoryPlanner | None,
        parent: ParentOrder,
        constraints: Constraints,
        history: History,
    ) -> tuple[Slice, ...]:
        if planner is not None:
            return planner(parent, constraints, history)
        return algo.plan(parent, constraints)

    def _profile(self, algo: ExecutionAlgo, parent: ParentOrder, history: History) -> str:
        profile = getattr(algo, "profile", None)
        named: str = profile(parent, history) if callable(profile) else "uniform"
        return named

    # ------------------------------------------------------------------ dry run

    async def _dry_run(
        self,
        parent: ParentOrder,
        algo: ExecutionAlgo,
        family: _Family,
        journal: ExecJournal,
        attempt: int,
        digest: str,
        profile: str,
        history: History,
    ) -> dict[str, Any]:
        slices = family.slices
        read_at = self._clock()
        journal.append(
            self._row("run_started", parent, attempt, read_at, dry_run=True, profile=profile)
        )
        snapshot = await self._snapshot(parent, read_at, history)
        if snapshot.at < parent.window.start:
            snapshot = Snapshot(
                at=parent.window.start,
                constraints=snapshot.constraints,
                quote=snapshot.quote,
                history=history,
                reference_price=snapshot.reference_price,
            )
        report = self._report(parent, attempt, slices, digest, journal, profile, dry_run=True)
        report["reference_price"] = _money(snapshot.reference_price)
        statuses = ["not_sent"] * len(slices)
        totals = {
            "planned": len(slices),
            "sent": 0,
            "would_submit": 0,
            "duplicate": 0,
            "skipped": 0,
            "failed": 0,
            "not_sent": 0,
        }
        stopped = False
        for index, slice_ in enumerate(slices):
            if stopped:
                break
            step_snapshot = snapshot
            if slice_.due_at > snapshot.at:
                step_snapshot = replace(snapshot, at=slice_.due_at)
            state = ParentState(
                parent=parent,
                attempt=attempt,
                children=(),
                filled_qty=Decimal("0"),
                remaining_qty=parent.qty,
                next_index=index,
            )
            decision = self._decided(parent, algo.decide(step_snapshot, state))
            if isinstance(decision, Wait):
                decision = self._decided(
                    parent, algo.decide(replace(snapshot, at=decision.until), state)
                )
            if isinstance(decision, Send):
                decision = self._formed(parent, decision.child, family, index)
            if isinstance(decision, Refuse):
                self._skip_remaining(
                    report,
                    statuses,
                    index,
                    decision.code,
                    decision.message,
                    self._refuse_details(decision, parent, algo, snapshot, slices, index),
                )
                stopped = True
                continue
            if isinstance(decision, Finish):
                self._skip_remaining(report, statuses, index, "EXEC_PARAM", decision.reason)
                stopped = True
                continue
            if not isinstance(decision, Send):
                continue  # pragma: no cover - the union is exhaustive
            request = self._request(parent, decision.child)
            try:
                result = await self.service.submit(
                    parent.account,
                    request,
                    dry_run=True,
                    reference_price=snapshot.reference_price,
                )
            except ConnectorError as error:
                report["errors"].append(self._error_entry(error, index))
                statuses[index] = "failed"
                stopped = True
                continue
            would = bool(result.get("would_submit"))
            row = report["slices"][index]
            row["client_order_id"] = request.client_order_id
            row["price"] = _money(decision.child.price)
            row["reference_price"] = _money(snapshot.reference_price)
            row["would_submit"] = would
            used = _only_the_id_is_used(result)
            row["duplicate"] = used
            statuses[index] = "would_submit" if would else "duplicate" if used else "skipped"
            row["plan_status"] = statuses[index]
            if not would and not used:
                problems = result.get("problems") or []
                report["errors"].append(
                    {
                        "code": "ORDER_CONSTRAINT",
                        "message": (
                            f"slice {index} would be refused by the service guard; "
                            "run with --live only after fixing it."
                        ),
                        "details": {
                            "slice": index,
                            "problems": problems,
                            "risk": result.get("risk"),
                        },
                        "exit_code": 1,
                    }
                )
                row["error"] = report["errors"][-1]["message"]
        report["totals"] = _totals(statuses, totals)
        return report

    # ------------------------------------------------------------------ live run

    async def _live(
        self,
        parent: ParentOrder,
        algo: ExecutionAlgo,
        family: _Family,
        journal: ExecJournal,
        attempt: int,
        digest: str,
        profile: str,
        history: History,
    ) -> dict[str, Any]:
        slices, children = family.slices, family.children
        started_at = self._clock()
        journal.append(
            self._row("run_started", parent, attempt, started_at, dry_run=False, profile=profile)
        )
        report = self._report(parent, attempt, slices, digest, journal, profile, dry_run=False)
        statuses = ["not_sent"] * len(slices)
        own_ids: dict[str, bool] = {}
        first_reference: str | None = None
        filled = Decimal("0")
        done = False
        if attempt > 1:
            filled, _per_child, _open = await self._reconcile(parent, family)
            done = filled == parent.qty
        index = 0
        steps = 0
        while not done:  # a parent that is filled already has nothing left to send
            steps += 1
            if steps > len(slices) * 8 + 64:
                raise ExecutionParam(
                    f"algorithm '{algo.name}' did not terminate after {steps} decisions.",
                    details={"field": "algo", "value": algo.name},
                )
            at = self._clock()
            if at >= parent.window.end:
                break
            try:
                snapshot = await self._snapshot(parent, at, history)
            except ExecutionError:
                raise
            except ConnectorError as error:
                return await self._stop(
                    parent,
                    journal,
                    attempt,
                    at,
                    report,
                    statuses,
                    error,
                    index,
                    halted=isinstance(error, AccountHalted),
                    family=family,
                )
            if first_reference is None:
                first_reference = _money(snapshot.reference_price)
            if family.touch:
                reason = quote_error_reason(snapshot.quote, at, self.max_quote_age)
                if reason is not None:
                    if self._clock() >= parent.window.end:
                        break  # nothing is to be priced any more, only orders to cancel (EXE-R11)
                    unsupported = reason == "missing" and not self.service.supports_quote(
                        parent.account
                    )
                    code = "EXEC_NO_QUOTE"
                    detail = "unsupported" if unsupported else reason
                    message = (
                        f"algorithm '{algo.name}' has no usable touch for {parent.symbol} "
                        f"({detail}); nothing was submitted."
                    )
                    journal.append(
                        self._row(
                            "run_stopped",
                            parent,
                            attempt,
                            at,
                            code=code,
                            message=message,
                            reason=detail,
                            halted=False,
                        )
                    )
                    filled = await self._report_fills(parent, family, report, statuses)
                    report["state"] = "STOPPED"
                    report["reference_price"] = first_reference
                    report["errors"].append(
                        {
                            "code": code,
                            "message": message,
                            "details": {"symbol": parent.symbol, "reason": detail},
                            "exit_code": 1,
                        }
                    )
                    return self._finish_totals(report, statuses, filled)
            state = ParentState(
                parent=parent,
                attempt=attempt,
                children=tuple(children),
                filled_qty=filled,
                remaining_qty=parent.qty - filled,
                next_index=index,
            )
            decision = self._decided(parent, algo.decide(snapshot, state))
            if isinstance(decision, Wait):
                if decision.until <= snapshot.at:
                    raise ExecutionParam(
                        f"algorithm '{algo.name}' waited until {iso_z(decision.until)}, which is "
                        f"not after the reading {iso_z(snapshot.at)}.",
                        details={"field": "wait", "value": iso_z(decision.until)},
                    )
                await self._sleep_until(decision.until)
                continue
            if isinstance(decision, Send):
                decision = self._formed(
                    parent, decision.child, family, index, family.priced.get(index)
                )
            if isinstance(decision, Finish):
                break
            if isinstance(decision, Refuse):
                if self._clock() >= parent.window.end:
                    break  # as above
                journal.append(
                    self._row(
                        "run_stopped",
                        parent,
                        attempt,
                        at,
                        code=decision.code,
                        message=decision.message,
                        reason=decision.message,
                        halted=False,
                    )
                )
                filled = await self._report_fills(parent, family, report, statuses)
                report["state"] = "STOPPED"
                report["reference_price"] = first_reference
                report["errors"].append(
                    {
                        "code": decision.code,
                        "message": decision.message,
                        "details": self._refuse_details(
                            decision, parent, algo, snapshot, slices, index
                        ),
                        "exit_code": 1,
                    }
                )
                return self._finish_totals(report, statuses, filled)
            if not isinstance(decision, Send):
                continue  # pragma: no cover - the union is exhaustive
            # An earlier attempt may have handed this child over: it is repeated as it was priced
            # then, or the service would see another order under the same id (EXE-R1).
            repeated = family.priced.get(index)
            child = decision.child if repeated is None else repeated
            self._check_child(parent, child, slices, index)
            client_order_id = _child_id(parent.parent_id, index)
            own_ids |= self._earlier_day_orders(parent, family, client_order_id)
            try:
                unknown = await self._cancel_own(
                    parent, journal, attempt, at, own_ids, before_slice=True
                )
                await self._no_day_order_rests(parent, family, own_ids, unknown)
                request = self._request(parent, child)
                if repeated is None:
                    if self._clock() >= parent.window.end:
                        break  # held back: it is not even written down
                    journal.append(
                        self._row(
                            "slice_priced",
                            parent,
                            attempt,
                            at,
                            index=index,
                            client_order_id=client_order_id,
                            qty=str(child.qty),
                            price=_money(child.price),
                            order_type=child.order_type.value,
                            tif=child.tif.value,
                        )
                    )
                elif client_order_id in family.day_orders:
                    own_ids[client_order_id] = True  # it may be open, also when it is skipped now
                # The market data, the algorithm, the cancels and the journal took their time since
                # `at`. Nothing may wait between this reading and the submit (EXE-R10).
                if self._clock() >= parent.window.end:
                    break
                result = await self.service.submit(
                    parent.account,
                    request,
                    dry_run=False,
                    reference_price=snapshot.reference_price,
                )
            except ConstraintViolation as error:
                statuses[index] = "skipped"
                report["slices"][index]["plan_status"] = "skipped"
                report["slices"][index]["client_order_id"] = client_order_id
                report["slices"][index]["price"] = _money(child.price)
                report["slices"][index]["reference_price"] = _money(snapshot.reference_price)
                report["errors"].append(self._error_entry(error, index))
                report["slices"][index]["error"] = str(error)
                journal.append(
                    self._row(
                        "slice_skipped",
                        parent,
                        attempt,
                        at,
                        index=index,
                        client_order_id=client_order_id,
                        qty=str(child.qty),
                        code=error.code,
                        field=_first_field(error),
                        message=str(error),
                    )
                )
                children.append(
                    ChildState(index, client_order_id, child.qty, child.price, OrderStatus.REJECTED)
                )
                index += 1
                continue
            except AccountHalted as error:
                return await self._stop(
                    parent,
                    journal,
                    attempt,
                    at,
                    report,
                    statuses,
                    error,
                    index,
                    halted=True,
                    family=family,
                )
            except ConnectorError as error:
                return await self._stop(
                    parent,
                    journal,
                    attempt,
                    at,
                    report,
                    statuses,
                    error,
                    index,
                    halted=isinstance(error, AccountHalted),
                    family=family,
                )
            ack = result.get("ack") or {}
            status = _status(ack.get("status"))
            duplicate = bool(ack.get("duplicate"))
            children.append(ChildState(index, client_order_id, child.qty, child.price, status))
            own_ids[client_order_id] = (
                child.tif is TimeInForce.GTC or client_order_id in family.day_orders
            )
            statuses[index] = "duplicate" if duplicate else "sent"
            slice_row = report["slices"][index]
            slice_row["client_order_id"] = client_order_id
            slice_row["price"] = _money(child.price)
            slice_row["reference_price"] = _money(snapshot.reference_price)
            slice_row["plan_status"] = statuses[index]
            slice_row["order_status"] = status.value
            slice_row["duplicate"] = duplicate
            journal.append(
                self._row(
                    "slice_duplicate" if duplicate else "slice_sent",
                    parent,
                    attempt,
                    at,
                    index=index,
                    client_order_id=client_order_id,
                    qty=str(child.qty),
                    price=_money(child.price),
                    reference_price=_money(snapshot.reference_price),
                    order_status=status.value,
                    duplicate=duplicate,
                )
            )
            index += 1

        # The sending phase is over: wait out resting children, cancel our own, reconcile.
        at = self._clock()
        filled, per_child, open_status = await self._reconcile(parent, family)
        if open_status:
            if at < parent.window.end:
                await self._sleep_until(parent.window.end)
                at = self._clock()
            whole = {_child_id(parent.parent_id, item.index): True for item in slices}
            stopped: ConnectorError | None = None
            try:
                unknown = await self._cancel_own(
                    parent, journal, attempt, at, whole, before_slice=False
                )
            except ConnectorError as error:
                stopped = error
            else:
                filled, per_child, open_status = await self._reconcile(parent, family)
                # The venue does not know an order that it still lists: nobody can say that it
                # was cancelled, so this is a venue error and not the end of the order.
                still_open = sorted(unknown.keys() & open_status.keys())
                stopped = unknown[still_open[0]] if still_open else None
            if stopped is not None:
                return await self._stop(
                    parent,
                    journal,
                    attempt,
                    at,
                    report,
                    statuses,
                    stopped,
                    len(slices),
                    halted=isinstance(stopped, AccountHalted),
                    family=family,
                )
        self._fill_report(report, statuses, family, per_child, open_status)
        report["reference_price"] = first_reference
        report["filled_qty"] = str(filled)
        report["unfilled_qty"] = str(max(Decimal("0"), parent.qty - filled))
        if filled == parent.qty and not open_status:
            state_name = "DONE"
            journal.append(
                self._row(
                    "run_done",
                    parent,
                    attempt,
                    at,
                    filled_qty=str(filled),
                    unfilled_qty="0",
                )
            )
        else:
            state_name = "EXPIRED"
            journal.append(
                self._row(
                    "run_expired",
                    parent,
                    attempt,
                    at,
                    filled_qty=str(filled),
                    unfilled_qty=str(max(Decimal("0"), parent.qty - filled)),
                )
            )
            unfilled_message = (
                f"parent '{parent.parent_id}' filled {filled} of {parent.qty}; "
                "the window ended (or the plan finished) short."
            )
            report["errors"].append(
                {
                    "code": "EXEC_UNFILLED",
                    "message": unfilled_message,
                    "details": {
                        "filled_qty": str(filled),
                        "unfilled_qty": str(max(Decimal("0"), parent.qty - filled)),
                    },
                    "exit_code": 1,
                }
            )
        report["state"] = state_name
        final = self._finish_totals(report, statuses, filled)
        if state_name == "EXPIRED":
            # The report is assembled here, so the error carries it: Spec 35 §10 says
            # ``error.details`` is the full ``vt.exec.run.v1`` document.
            raise ExecutionUnfilled(unfilled_message, details=final)
        return final

    # ------------------------------------------------------------------ helpers

    async def _snapshot(self, parent: ParentOrder, at: datetime, history: History) -> Snapshot:
        try:
            snapshot = await self.source.snapshot(parent.account, parent.symbol, at)
        except (TypeError, ValueError) as exc:
            raise ExecutionParam(
                f"the market source returned an invalid snapshot ({exc}).",
                details={"field": "snapshot", "value": iso_z(at)},
            ) from None
        if history and at >= parent.window.start:
            snapshot = replace(snapshot, history=history)
        return snapshot

    @staticmethod
    def _request(parent: ParentOrder, child: Child) -> OrderRequest:
        return OrderRequest(
            client_order_id=_child_id(parent.parent_id, child.index),
            symbol=parent.symbol,
            side=parent.side,
            type=child.order_type,
            qty=child.qty,
            limit_price=child.price if child.order_type is OrderType.LIMIT else None,
            tif=child.tif,
            reduce_only=False,
            note=f"exec:{parent.parent_id}",
        )

    def _decided(self, parent: ParentOrder, decision: object) -> Decision:
        """The algorithm's decision, refused with ``EXEC_PLUGIN`` unless it is one of the four."""
        if type(decision) not in _DECISIONS:
            raise ExecutionPluginError(
                f"algorithm '{parent.algo}' returned a {type(decision).__name__}, not Send, "
                "Wait, Finish or Refuse; nothing was submitted.",
                details={
                    "algo": parent.algo,
                    "package": algo_package(parent.algo),
                    "reason": "decision",
                },
            )
        return decision  # type: ignore[return-value]

    def _formed(
        self,
        parent: ParentOrder,
        child: Child,
        family: _Family,
        index: int,
        repeated: Child | None = None,
    ) -> Send | NoForm:
        """The algorithm's child, checked against the plan, as the venue takes it (EXE-R23)."""
        self._check_child(parent, child, family.slices, index)
        formed = family.forms.send(child, repeated)
        if isinstance(formed, NoForm):
            return formed
        if (repeated or formed.child).tif is not child.tif:
            if not family.day_orders:
                self._notify(day_orders_text(child.tif))
            family.day_orders.add(_child_id(parent.parent_id, index))
        return formed

    def _check_child(
        self, parent: ParentOrder, child: Child, slices: tuple[Slice, ...], index: int
    ) -> None:
        details = {"algo": parent.algo, "package": algo_package(parent.algo)}
        if type(child) is not Child or type(child.qty) is not Decimal:
            raise ExecutionPluginError(
                f"algorithm '{parent.algo}' sent a {type(child).__name__} that is not a plain "
                "Child.",
                details={**details, "reason": "plan deviation"},
            )
        if child.price is not None and type(child.price) is not Decimal:
            raise ExecutionPluginError(
                f"algorithm '{parent.algo}' priced child {child.index} with a "
                f"{type(child.price).__name__}.",
                details={**details, "reason": "price rule"},
            )
        if index >= len(slices):
            raise ExecutionPluginError(
                f"algorithm '{parent.algo}' sent a child after its plan.",
                details={**details, "reason": "extra slice"},
            )
        slice_ = slices[index]
        if child.index != index or child.qty != slice_.qty:
            raise ExecutionPluginError(
                f"algorithm '{parent.algo}' sent child {child.index} qty {child.qty}, "
                f"but the plan says slice {index} qty {slice_.qty}.",
                details={**details, "reason": "plan deviation"},
            )
        wants_market = slice_.price_rule is PriceRule.MARKET
        if (child.order_type is OrderType.MARKET) != wants_market:
            raise ExecutionPluginError(
                f"algorithm '{parent.algo}' sent {child.order_type.value} for a "
                f"{slice_.price_rule.value} slice.",
                details={**details, "reason": "price rule"},
            )
        if wants_market and child.price is not None:
            raise ExecutionPluginError(
                f"algorithm '{parent.algo}' priced a MARKET child.",
                details={**details, "reason": "price rule"},
            )
        if child.price is None:
            return
        if slice_.price is not None and child.price != slice_.price:
            raise ExecutionPluginError(
                f"algorithm '{parent.algo}' priced child {index} at {child.price}, but the plan "
                f"says {slice_.price}.",
                details={**details, "reason": "price rule"},
            )
        limit = parent.limit_price
        worse = limit is not None and (
            child.price > limit if parent.side is Side.BUY else child.price < limit
        )
        if worse:
            raise ExecutionPluginError(
                f"algorithm '{parent.algo}' priced child {index} at {child.price}, worse than "
                f"the parent limit {limit}.",
                details={**details, "reason": "price rule"},
            )

    async def _cancel_own(
        self,
        parent: ParentOrder,
        journal: ExecJournal,
        attempt: int,
        at: datetime,
        own: dict[str, bool],
        *,
        before_slice: bool,
    ) -> dict[str, UnknownOrderState]:
        """Cancel the parent's own open children through the service; every cancel is audited.

        Before a slice only the prior GTC children are cancelled (``limit`` and the join side of
        ``best-bid-ask``) and the DAY children that stand in for GTC or IOC; at the window end every
        own open child is, whichever attempt sent it, because a resting DAY order is also a write
        that must not outlive the parent. Returns the ``ORDER_UNKNOWN`` answers by id: mostly the
        child was filled a moment before.
        """
        unknown: dict[str, UnknownOrderState] = {}
        if not own:
            return unknown
        if self.service.halted(parent.account):
            # A halt stops every venue write, and a cancel is a write; the next submit raises
            # CONNECTOR_HALTED and the report lists the resting children instead.
            return unknown
        if before_slice and not any(own.values()):
            return unknown
        open_rows = await self.service.open_orders(parent.account)
        open_ids = {str(row.get("client_order_id")) for row in open_rows}
        for client_order_id in sorted(own):
            if before_slice and not own[client_order_id]:
                continue
            if client_order_id not in open_ids:
                continue
            try:
                await self.service.cancel(parent.account, client_order_id)
            except UnknownOrderState as error:
                unknown[client_order_id] = error
                own.pop(client_order_id, None)
                continue
            journal.append(
                self._row(
                    "cancel_sent",
                    parent,
                    attempt,
                    at,
                    client_order_id=client_order_id,
                    before_slice=before_slice,
                )
            )
            own.pop(client_order_id, None)
        return unknown

    @staticmethod
    def _earlier_day_orders(
        parent: ParentOrder, family: _Family, client_order_id: str
    ) -> dict[str, bool]:
        """The day orders of earlier attempts, for a child that is not known to be sent: an earlier
        attempt may have skipped it and sent a later slice, which can still be open."""
        if client_order_id in family.sent:
            return {}
        priced = family.priced.items()
        ids = {
            _child_id(parent.parent_id, n) for n, child in priced if family.forms.stands_in(child)
        }
        ids.discard(client_order_id)
        family.day_orders |= ids
        return dict.fromkeys(ids, True)

    async def _no_day_order_rests(
        self,
        parent: ParentOrder,
        family: _Family,
        own: Mapping[str, bool],
        unknown: Mapping[str, UnknownOrderState],
    ) -> None:
        """Stop when the venue still lists a day order of an earlier slice, because the account was
        halted or the venue did not confirm the cancel: the next slice never goes out over it
        (EXE-R24). Mostly the order was filled a moment before."""
        asked = family.day_orders & (own.keys() | unknown.keys())
        if not asked:
            return
        open_rows = await self.service.open_orders(parent.account)
        still_open = sorted(asked & {str(row.get("client_order_id")) for row in open_rows})
        if not still_open:
            return
        first = still_open[0]
        text = f"day order '{first}' is still open, so the next slice was not sent"
        if self.service.halted(parent.account):
            raise AccountHalted(f"account '{parent.account}' is halted: {text}.")
        raise unknown.get(first) or UnknownOrderState(f"{text}.", client_order_id=first)

    async def _reconcile(
        self, parent: ParentOrder, family: _Family
    ) -> tuple[Decimal, dict[str, Decimal], dict[str, OrderStatus]]:
        """The service's own fills and open orders of every child of the plan, whichever attempt
        sent it; never an estimate."""
        own = [_child_id(parent.parent_id, item.index) for item in family.slices]
        open_rows = await self.service.open_orders(parent.account)
        open_status = {
            str(row.get("client_order_id")): _status(row.get("status"))
            for row in open_rows
            if str(row.get("client_order_id")) in own
        }
        per_child: dict[str, Decimal] = {key: Decimal("0") for key in own}
        seen: set[str] = set()
        cursor: str | None = None
        for _ in range(_MAX_PAGES):
            page = await self.service.fills(parent.account, cursor)
            rows = page.get("fills") or []
            for fill in rows:
                fill_id = str(fill.get("fill_id"))
                client_order_id = str(fill.get("client_order_id"))
                if fill_id in seen or client_order_id not in own:
                    continue
                seen.add(fill_id)
                per_child[client_order_id] += Decimal(str(fill["qty"]))
            next_cursor = page.get("cursor")
            if not rows or next_cursor == cursor:
                break
            cursor = None if next_cursor is None else str(next_cursor)
        for key in own:
            if key in open_status or per_child[key] > 0:
                family.sent.setdefault(key, open_status.get(key, OrderStatus.UNKNOWN))
        return sum(per_child.values(), Decimal("0")), per_child, open_status

    def _fill_report(
        self,
        report: dict[str, Any],
        statuses: list[str],
        family: _Family,
        per_child: dict[str, Decimal],
        open_status: dict[str, OrderStatus],
    ) -> None:
        children = {child.index: child for child in family.children}
        for item in family.slices:
            row = report["slices"][item.index]
            client_order_id = row["client_order_id"]
            filled_qty = per_child.get(client_order_id, Decimal("0"))
            row["filled_qty"] = str(filled_qty)
            child = children.get(item.index)
            status = child.status if child is not None else family.sent.get(client_order_id)
            if statuses[item.index] == "not_sent":
                repeated = family.priced.get(item.index)
                if status is not None:
                    statuses[item.index] = row["plan_status"] = "duplicate"
                    row["duplicate"] = True
                elif repeated is not None:
                    row["error"] = (
                        "an earlier attempt may have sent this child; the venue lists no open "
                        "order and no fill of it."
                    )
                if repeated is not None:
                    row["price"] = _money(repeated.price)
            if status is None:
                continue  # as far as anybody knows it was never sent
            if row["order_status"] is None:
                row["order_status"] = status.value
            if client_order_id in open_status:
                row["order_status"] = open_status[client_order_id].value
            elif filled_qty == item.qty:
                row["order_status"] = OrderStatus.FILLED.value
            elif filled_qty > 0:
                row["order_status"] = OrderStatus.PARTIALLY_FILLED.value
            elif row["order_status"] in {word.value for word in _OPEN}:
                # The child left the open book because the runtime cancelled it (or the venue
                # expired it); the reconciled fill is zero, so it was not filled.
                row["order_status"] = OrderStatus.CANCELED.value

    async def _report_fills(
        self,
        parent: ParentOrder,
        family: _Family,
        report: dict[str, Any],
        statuses: list[str],
    ) -> Decimal:
        """Reconcile for the report of a stopped run, keeping the stop cause even when a read also
        fails. The report then says so, because its zeros are not what was filled."""
        try:
            filled, per_child, open_status = await self._reconcile(parent, family)
        except ConnectorError as error:
            logger.warning("parent %s: reconcile after stop failed", parent.parent_id)
            report["errors"].append(
                {
                    "code": error.code,
                    "message": (
                        f"the fills and open orders of parent '{parent.parent_id}' could not be "
                        f"read, so its filled quantity is not known: {error}"
                    ),
                    "details": {**error.details, "field": "filled_qty"},
                    "exit_code": error.exit_code,
                }
            )
            return Decimal("0")
        self._fill_report(report, statuses, family, per_child, open_status)
        return filled

    async def _stop(
        self,
        parent: ParentOrder,
        journal: ExecJournal,
        attempt: int,
        at: datetime,
        report: dict[str, Any],
        statuses: list[str],
        error: ConnectorError,
        index: int,
        *,
        halted: bool,
        family: _Family,
    ) -> dict[str, Any]:
        report["state"] = "STOPPED"
        report["halted"] = halted
        in_plan = 0 <= index < len(statuses)
        if in_plan:
            statuses[index] = "failed"
            report["slices"][index]["plan_status"] = "failed"
            report["slices"][index]["error"] = str(error)
        # A halt has no failed send (no venue write) and a duplicate conflict is its own row;
        # the journal table of section 10 lists only ``run_stopped`` for both.
        if in_plan and not halted and error.code != "ORDER_DUPLICATE":
            journal.append(
                self._row(
                    "slice_failed",
                    parent,
                    attempt,
                    at,
                    index=index,
                    client_order_id=_child_id(parent.parent_id, index),
                    code=error.code,
                    message=str(error),
                    details=error.details,
                )
            )
        journal.append(
            self._row(
                "run_stopped",
                parent,
                attempt,
                at,
                code=error.code,
                message=str(error),
                reason=str(error),
                halted=halted,
            )
        )
        filled = await self._report_fills(parent, family, report, statuses)
        entry = self._error_entry(error, index)
        if not in_plan:
            del entry["slice"]  # a cancel at the end of the run is no slice's
        report["errors"].append(entry)
        return self._finish_totals(report, statuses, filled)

    def _finish_totals(
        self,
        report: dict[str, Any],
        statuses: list[str],
        filled: Decimal,
    ) -> dict[str, Any]:
        report["totals"] = _totals(statuses, report.get("totals") or {})
        report["filled_qty"] = str(filled)
        report["unfilled_qty"] = str(max(Decimal("0"), Decimal(str(report["qty"])) - filled))
        return report

    def _skip_remaining(
        self,
        report: dict[str, Any],
        statuses: list[str],
        index: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Mark the refused slice; later slices stay ``not_sent`` because nothing resolved them."""
        if statuses[index] == "not_sent":
            statuses[index] = "skipped"
            report["slices"][index]["plan_status"] = "skipped"
            report["slices"][index]["error"] = message
        report["errors"].append(
            {
                "code": code,
                "message": message,
                "details": {"slice": index, **(details or {})},
                "exit_code": 1,
            }
        )

    def _refuse_details(
        self,
        decision: Refuse,
        parent: ParentOrder,
        algo: ExecutionAlgo,
        snapshot: Snapshot,
        slices: tuple[Slice, ...],
        index: int,
    ) -> dict[str, Any]:
        if isinstance(decision, NoForm):
            return dict(decision.details)
        code = decision.code
        if code == "EXEC_NO_PROFILE":
            provider = getattr(algo, "profile_error_details", None)
            if callable(provider):
                details: dict[str, Any] = provider(parent, snapshot)
                return details
        if code == "EXEC_SLICE_TOO_SMALL":
            planned = slices[index].qty if index < len(slices) else parent.qty
            max_n = largest_workable_n(
                qty=parent.qty,
                step=snapshot.constraints.step_size,
                min_qty=snapshot.constraints.min_qty,
                min_notional=snapshot.constraints.min_notional,
                reference_price=snapshot.reference_price,
                n=len(slices),
            )
            return {
                "qty": str(planned),
                "n": len(slices),
                "max_n": max_n,
                "min_qty": str(snapshot.constraints.min_qty),
                "min_notional": str(snapshot.constraints.min_notional),
            }
        if code == "EXEC_NO_QUOTE":
            reason = quote_error_reason(snapshot.quote, snapshot.at, self.max_quote_age)
            if reason == "missing" and not self.service.supports_quote(parent.account):
                reason = "unsupported"
            return {"symbol": parent.symbol, "reason": reason or "missing"}
        if code == "EXEC_PARAM" and parent.limit_price is None and snapshot.reference_price is None:
            return {"field": "reference_price", "value": None}
        return {}

    def _report(
        self,
        parent: ParentOrder,
        attempt: int,
        slices: tuple[Slice, ...],
        digest: str,
        journal: ExecJournal,
        profile: str,
        *,
        dry_run: bool,
    ) -> dict[str, Any]:
        connector, _, account = parent.account.partition(":")
        return {
            "schema": "vt.exec.run.v1",
            "parent_id": parent.parent_id,
            "attempt": attempt,
            "state": "PLANNED",
            "algo": parent.algo,
            "profile": profile,
            "connector": connector,
            "account": account,
            "symbol": parent.symbol,
            "side": parent.side.value,
            "qty": str(parent.qty),
            "window": parent.window.to_dict(),
            "filled_qty": "0",
            "unfilled_qty": str(parent.qty),
            "reference_price": None,
            "halted": False,
            "dry_run": dry_run,
            "slices": [
                {
                    "index": item.index,
                    "client_order_id": _child_id(parent.parent_id, item.index),
                    "due_at": iso_z(item.due_at),
                    "qty": str(item.qty),
                    "price_rule": item.price_rule.value,
                    "price": None if item.price is None else str(item.price),
                    "reference_price": None,
                    "plan_status": "not_sent",
                    "order_status": None,
                    "filled_qty": "0",
                    "duplicate": False,
                    "would_submit": None,
                    "error": None,
                }
                for item in slices
            ],
            "totals": {
                "planned": len(slices),
                "sent": 0,
                "would_submit": 0,
                "duplicate": 0,
                "skipped": 0,
                "failed": 0,
                "not_sent": len(slices),
            },
            "errors": [],
            "execution_profile": None,
            "journal": {"path": str(journal.path), "plan_hash": digest},
        }

    @staticmethod
    def _row(
        kind: str, parent: ParentOrder, attempt: int, at: datetime, **fields: Any
    ) -> dict[str, Any]:
        return {
            "schema": JOURNAL_SCHEMA,
            "row": kind,
            "at": iso_z(at),
            "parent_id": parent.parent_id,
            "attempt": attempt,
            **fields,
        }

    @staticmethod
    def _error_entry(error: ConnectorError, index: int) -> dict[str, Any]:
        return {
            "code": error.code,
            "message": str(error),
            "details": error.details,
            "exit_code": error.exit_code,
            "slice": index,
        }


def _child_id(parent_id: str, index: int) -> str:
    """``<parent_id>-<index:04d>`` (Spec 35 section 7)."""
    return f"{parent_id}-{index:04d}"


def _money(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _first_field(error: ConstraintViolation) -> str | None:
    problems = error.details.get("problems") or []
    if problems and isinstance(problems[0], dict):
        field = problems[0].get("field")
        return None if field is None else str(field)
    return None


def _only_the_id_is_used(result: dict[str, Any]) -> bool:
    """Whether a dry run of a child found nothing wrong but that its id was sent before."""
    failed = [check["name"] for check in result["risk"]["checks"] if not check["ok"]]
    return failed == ["order_id"]


def _totals(statuses: Sequence[str], seed: dict[str, Any]) -> dict[str, int]:
    totals = {
        "planned": int(seed.get("planned", len(statuses))),
        "sent": sum(1 for item in statuses if item == "sent"),
        "would_submit": sum(1 for item in statuses if item == "would_submit"),
        "duplicate": sum(1 for item in statuses if item == "duplicate"),
        "skipped": sum(1 for item in statuses if item == "skipped"),
        "failed": sum(1 for item in statuses if item == "failed"),
        "not_sent": sum(1 for item in statuses if item == "not_sent"),
    }
    return totals
