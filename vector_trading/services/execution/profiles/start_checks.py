"""What would refuse a run by an execution profile now (Spec 44 section 12): the order itself, the
algorithm with this order, and the rules that the market or this computer cannot meet.

A live run is refused with the first problem, before anything is written or sent. A dry run shows
them all.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Final

from vector_trading.connectors.models import Constraints, OrderType, TimeInForce
from vector_trading.connectors.valuation import touch_problem
from vector_trading.services.execution.algos import SteppingAlgo
from vector_trading.services.execution.algos.common import check_parent
from vector_trading.services.execution.errors import (
    ExecutionError,
    ExecutionParam,
    ExecutionProfileAlgo,
    ExecutionRuleData,
    ExecutionRuleSlice,
    ExecutionRuleTime,
    ExecutionRuleVolume,
)
from vector_trading.services.execution.models import ParentOrder, Window, iso_z
from vector_trading.services.execution.profile_choice import Chosen, options_of
from vector_trading.services.execution.rules import Work, usable_quote
from vector_trading.services.execution.step_check import view_of
from vector_trading.services.execution.trading_clock import Schedule
from vector_trading.services.execution.venue_forms import VenueForms

__all__ = ["check_algo", "check_order", "no_time", "parent_of", "problems"]

#: An age that no quote has: the time of a quote does not matter for its price.
_ANY: Final = timedelta(days=36_500)


def check_order(parent: ParentOrder, constraints: Constraints, forms: VenueForms) -> None:
    """``EXEC_PARAM`` for an order that no execution profile can work on this venue."""
    check_parent(parent, constraints)
    if OrderType.LIMIT not in forms.order_types or forms.tif(TimeInForce.GTC) is None:
        raise ExecutionParam(
            "an execution profile works with LIMIT orders that rest until they are taken back, "
            "and this venue takes none.",
            details={"field": "account", "value": parent.account},
        )


def parent_of(
    chosen: Chosen, plan: Schedule, parent_id: str, account: str, work: Work
) -> ParentOrder:
    """The order as the methods of contract revision 1 know it: its window is the plan by the
    clock, for a check of the options."""
    return ParentOrder(
        parent_id=parent_id,
        account=account,
        symbol=work.constraints.symbol,
        side=work.side,
        qty=work.qty,
        limit_price=work.limit_price,
        window=Window(plan.start, plan.start + plan.pace * plan.slices, plan.pace),
        algo=chosen.profile.algorithm.name,
        options=options_of(chosen.profile),
    )


def check_algo(
    chosen: Chosen, algo: SteppingAlgo, parent: ParentOrder, constraints: Constraints
) -> None:
    """``EXEC_PROFILE_ALGO`` when the algorithm refuses the options for this order."""
    try:
        algo.validate(parent, constraints)
    except Exception as error:
        told = str(error) if isinstance(error, ExecutionError) else type(error).__name__
        details = dict(error.details) if isinstance(error, ExecutionError) else {}
        raise ExecutionProfileAlgo(
            f"the execution profile {chosen} cannot be followed: its algorithm refuses the order: "
            f"{told.rstrip('.')}.",
            details={**details, "execution_profile": chosen.id, "version": chosen.version},
        ) from None


def no_time(chosen: Chosen) -> ExecutionRuleTime:
    return ExecutionRuleTime(
        f"the execution profile {chosen} leaves no trading time today: its hours are over, or its "
        "latest end is reached. Send the order again on the next trading day.",
        details={"execution_profile": chosen.id, "rule": "timing.hours"},
    )


def problems(
    chosen: Chosen, plan: Schedule, work: Work, *, kept: bool, quoted: bool
) -> list[ExecutionError]:
    """The rules that refuse the order now. ``work`` is the order with the quote of now, ``kept``
    whether 1-minute bars of the symbol are here, and ``quoted`` whether the venue gives quotes."""
    found: list[ExecutionError | None] = [
        _slice(chosen, plan, work),
        _volume(chosen, work) if not kept else None,
        _data(chosen, plan, work, quoted),
    ]
    return [problem for problem in found if problem is not None]


def _slice(chosen: Chosen, plan: Schedule, work: Work) -> ExecutionRuleSlice | None:
    """The largest slice at the start of the run, with nothing sent before it. The prices are those
    of the quote of now, however old it is; without one only the quantity is compared."""
    profile = chosen.profile
    free = replace(profile, size=replace(profile.size, volume_share=None))
    rules, quote = work.constraints, work.quote
    if touch_problem(quote, symbol=rules.symbol, now=plan.start, max_age=_ANY) is not None:
        quote = None
    if quote is None:
        share = Fraction(profile.size.share_of_order) * Fraction(work.qty)
        if share // Fraction(rules.step_size) * Fraction(rules.step_size) >= rules.min_qty:
            return None
        smallest: Decimal | None = rules.min_qty
    else:
        first = replace(work, at=plan.start, quote=replace(quote, at=plan.start), orders=())
        view = view_of(free, plan, first)
        smallest = view.smallest
        if view.may_place > 0 or view.quote is None:
            return None
    size = profile.size
    value = "" if size.value is None else f" and {size.value} in value"
    return ExecutionRuleSlice(
        f"the largest slice of {chosen} is {size.share_of_order} of the order{value}, which is "
        f"below {smallest}, the smallest order of {rules.symbol} at this venue. Send a larger "
        "order, or follow a profile with larger slices.",
        details={"execution_profile": chosen.id, "rule": "size.largest_slice",
                 "smallest_order": None if smallest is None else str(smallest)},
    )  # fmt: skip


def _volume(chosen: Chosen, work: Work) -> ExecutionRuleVolume | None:
    if chosen.profile.size.volume_share is None:
        return None
    symbol = work.constraints.symbol
    return ExecutionRuleVolume(
        f"{chosen} limits an order to a share of the volume of the market, and no 1-minute bars of "
        f"{symbol} are kept here. Download a dataset with them and keep it current: "
        "vth data follow DATASET",
        details={"execution_profile": chosen.id, "rule": "size.volume_share", "symbol": symbol},
    )


def _data(chosen: Chosen, plan: Schedule, work: Work, quoted: bool) -> ExecutionRuleData | None:
    """Before the opening a venue may have no fresh quote yet; then only one that gives none at
    all is a problem."""
    if quoted and plan.closed(work.at) is not None:
        return None
    if usable_quote(chosen.profile, work) is not None:
        return None
    symbol, quote = work.constraints.symbol, work.quote
    seconds = f"{chosen.profile.max_quote_age.total_seconds():g}"
    why = (
        f"the venue gives no quote for {symbol}"
        if quote is None
        else f"the quote of {symbol} is from {iso_z(quote.at)} and cannot be used"
    )
    return ExecutionRuleData(
        f"{chosen} sends an order only on a quote that is at most {seconds} s old, and {why}.",
        details={"execution_profile": chosen.id, "rule": "data.max_quote_age", "symbol": symbol},
    )
