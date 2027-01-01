"""The report of an order that follows an execution profile (Spec 44 section 13).

It is ``vt.exec.run.v1`` with the key ``execution_profile``, which is null for an order without a
profile. A live run reports its orders; a dry run reports the slices that it would send, what would
refuse the order now, and whether the slices fit the daily caps of the account. A dry run writes no
journal row, sends nothing and waits for nothing.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any

from vector_trading.connectors.caller_limits import CallerLimits
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.models import (
    Constraints,
    OrderRequest,
    OrderType,
    Side,
    TimeInForce,
)
from vector_trading.services.execution.journal import journal_path
from vector_trading.services.execution.models import iso_z
from vector_trading.services.execution.profile_choice import Chosen, Pick
from vector_trading.services.execution.profile_journal import (
    Asked,
    RunJournal,
    Started,
    derived_id,
    find_started,
)
from vector_trading.services.execution.profile_run import ProfileRun, error_entry
from vector_trading.services.execution.profiles import words
from vector_trading.services.execution.profiles.own_orders import OwnOrder
from vector_trading.services.execution.profiles.starting import Ground, Ready, prepare
from vector_trading.services.execution.rules import smallest_order
from vector_trading.services.execution.step_check import Place, ask
from vector_trading.services.execution.trading_clock import (
    Schedule,
    as_decimal,
    due_qty,
    schedule,
    times,
)
from vector_trading.services.execution.venue_forms import VenueForms

__all__ = ["day_sentences", "dry_run", "of_run", "orders_per_day", "slices_of", "value_per_day"]


@dataclass(frozen=True)
class Planned:
    """One slice: when it is due by the clock of the run, and its quantity."""

    due_at: datetime
    qty: Decimal


def slices_of(
    chosen: Chosen,
    plan: Schedule,
    qty: Decimal,
    constraints: Constraints,
    price: Decimal | None,
    *,
    done: Decimal = Decimal(0),
    now: datetime | None = None,
) -> list[Planned]:
    """What an even pace sends at the start of each slice from ``now`` on, when every slice fills
    at once: what is due less what was sent, inside the largest slice. What is too small for the
    venue goes along with the next one. An algorithm may shape the slices in another way, and the
    volume of the market is not known before."""
    step = Fraction(constraints.step_size)
    size = chosen.profile.size
    most = Fraction(size.share_of_order) * Fraction(qty)
    if size.value is not None and price is not None:
        most = min(most, Fraction(size.value) / Fraction(price))
    if constraints.max_qty:
        most = min(most, Fraction(constraints.max_qty))
    smallest = constraints.min_qty if price is None else smallest_order(constraints, price)
    first = 1 if now is None else plan.slice_at(now)
    sent, found = Fraction(done), []
    for index in range(first, plan.slices + 1):
        due = Fraction(due_qty(qty, index, plan.slices, constraints.step_size))
        part = times(constraints.step_size, max(Fraction(0), min(due - sent, most)) // step)
        if part < smallest or part <= 0:
            continue
        at = plan.moment((index - 1) * plan.pace)
        found.append(Planned(_opens(plan, at if now is None else max(at, now)), part))
        sent += Fraction(part)
    return found


def _opens(plan: Schedule, at: datetime) -> datetime:
    """The same moment of trading time where an order may go out: after a break, not before it."""
    return plan.opens(at) or at


def _days(slices: Sequence[Planned]) -> dict[str, list[Planned]]:
    """The slices by their UTC day, the day of the daily caps."""
    days: dict[str, list[Planned]] = {}
    for item in slices:
        days.setdefault(item.due_at.astimezone(UTC).date().isoformat(), []).append(item)
    return days


def orders_per_day(
    slices: Sequence[Planned], today: str, sent: int, cap: int | None
) -> list[dict[str, Any]] | None:
    """One row for each UTC day of the schedule; ``None`` without a cap. ``sent`` is what the guard
    has counted today (``CAP-R1``), and a later day begins with 0."""
    if cap is None:
        return None
    rows = []
    for day, items in _days(slices).items():
        before = sent if day == today else 0
        fits = before + len(items) <= cap
        rows.append({"day": day, "planned": len(items), "sent": before, "cap": cap, "fits": fits})
    return rows


def value_per_day(
    slices: Sequence[Planned],
    today: str,
    sent: Decimal | None,
    cap: Decimal | None,
    price: Decimal | None,
    currency: str | None,
) -> list[dict[str, Any]] | None:
    """The same for the value, at the price of the decision. What is not known is null, and then
    nobody knows whether it fits."""
    if cap is None:
        return None
    rows: list[dict[str, Any]] = []
    for day, items in _days(slices).items():
        before = sent if day == today else Decimal(0)
        planned = None if price is None else _value(items, price)
        known = before is not None and planned is not None
        fits = Fraction(before or 0) + Fraction(planned or 0) <= Fraction(cap) if known else None
        rows.append({"day": day, "planned": _text(planned), "sent": _text(before),
                     "cap": str(cap), "currency": currency, "fits": fits})  # fmt: skip
    return rows


def _value(items: Sequence[Planned], price: Decimal) -> Decimal:
    total = sum((Fraction(item.qty) * Fraction(price) for item in items), Fraction(0))
    return as_decimal(total)


def day_sentences(data: Mapping[str, Any]) -> list[str]:
    """One sentence for each day on which the schedule does not fit a daily cap."""
    told = data.get("execution_profile") or {}
    end = "The run waits at the cap and can end with a rest."
    found = [
        f"On {row['day']} (UTC) the plan is {row['planned']} orders, {row['sent']} were sent, and "
        f"the account allows {row['cap']} orders per day. {end}"
        for row in told.get("orders_per_day") or ()
        if row["fits"] is False
    ]
    return found + [
        f"On {row['day']} (UTC) the plan is worth {row['planned']} {row['currency'] or ''}".rstrip()
        + f", orders worth {row['sent']} were sent, and the account allows {row['cap']} per day. "
        + end
        for row in told.get("value_per_day") or ()
        if row["fits"] is False
    ]


# ---------------------------------------------------------------------- the two reports


def of_run(ground: Ground, run: ProfileRun) -> dict[str, Any]:
    """The report of a live run that has ended."""
    rows = [_sent_row(one, run.started) for one in run.own.orders]
    handed = sum(one.handed for one in run.own.orders)
    data = _report(ground, run.started, run.plan, run.attempt, rows)
    data["state"] = run.state
    data["halted"] = run.halted
    data["filled_qty"], data["unfilled_qty"] = str(run.own.filled), str(run.rest)
    data["totals"] |= {"planned": run.plan.slices, "sent": handed, "not_sent": len(rows) - handed}
    data["errors"] = run.errors
    data["execution_profile"] |= {"rest_qty": str(run.rest), "unknown_qty": str(run.own.rest)}
    return data


async def dry_run(
    ground: Ground, asked: Asked, pick: Pick, parent_id: str | None
) -> dict[str, Any]:
    """The schedule of an order and what would refuse it now. An order that cannot be worked at all
    (its profile, its algorithm, its own values) is raised, as it is live."""
    now = ground.clock()
    journal = ground.journal(asked.account)
    known = find_started(journal, asked, pick, parent_id)
    name = known.parent_id if known is not None else parent_id
    name = name or derived_id(asked, pick, now.replace(microsecond=0))
    ready = await prepare(ground, asked, known_pick(known, pick), name)
    attempt, orders = 1, list[OwnOrder]()
    if known is not None:
        plan = schedule(known.chosen.profile.timing, known.decided)
        ready = replace(ready, started=known, plan=plan)
        rows = RunJournal(journal, name)
        attempt, orders = rows.attempt, rows.orders()
    return await _foreseen(ground, ready, attempt, orders, now)


def known_pick(known: Started | None, pick: Pick) -> Pick:
    """The profile of the run that goes on, with its version and its hash."""
    if known is None:
        return pick
    chosen = known.chosen
    return Pick(chosen.id, chosen.version, chosen.sha256, chosen.origin)


async def _foreseen(
    ground: Ground, ready: Ready, attempt: int, orders: list[OwnOrder], now: datetime
) -> dict[str, Any]:
    started, plan, work = ready.started, ready.plan, ready.work
    asked, constraints = started.asked, work.constraints
    # What may still be filled counts as done: the run sends nothing for it twice.
    taken = sum((Fraction(one.filled) + Fraction(one.rest) for one in orders), Fraction(0))
    slices: list[Planned] = []
    if plan is not None:
        since = now.replace(microsecond=0) if orders else None
        slices = slices_of(started.chosen, plan, asked.qty, constraints, started.price,
                           done=as_decimal(taken), now=since)  # fmt: skip
    rows = [_planned_row(index, item, started) for index, item in enumerate(slices, len(orders))]
    errors = [error_entry(error) for error in ready.refused]
    if ground.service.halted(asked.account):
        errors.append(_halted(asked.account))
    elif plan is not None and rows:
        errors += await _guards(ground, ready, plan, orders, rows[0])
    data = _report(ground, started, plan, attempt, rows)
    filled = as_decimal(sum((Fraction(one.filled) for one in orders), Fraction(0)))
    data["filled_qty"] = str(filled)
    data["unfilled_qty"] = str(as_decimal(Fraction(asked.qty) - Fraction(filled)))
    data["dry_run"], data["errors"] = True, errors
    would = sum(row["would_submit"] is True for row in rows)
    data["totals"] |= {"planned": len(rows), "not_sent": len(rows), "would_submit": would}
    account = ground.service.get_account(asked.account)
    count, value = ground.service.sent_today(asked.account)
    today = now.astimezone(UTC).date().isoformat()
    caps = (account.get("max_orders_per_day"), account.get("max_notional_per_day"))
    data["execution_profile"] |= {
        "orders_per_day": orders_per_day(
            slices, today, count, None if caps[0] is None else int(caps[0])
        ),
        "value_per_day": value_per_day(
            slices, today, value, None if caps[1] is None else Decimal(str(caps[1])),
            started.price, account.get("caps_currency"),
        ),
    }  # fmt: skip
    return data


async def _guards(
    ground: Ground, ready: Ready, plan: Schedule, orders: list[OwnOrder], row: dict[str, Any]
) -> list[dict[str, Any]]:
    """What the guard of the service says to the order that the algorithm would send now."""
    work, started, asked = ready.work, ready.started, ready.started.asked
    profile = started.chosen.profile
    work = replace(work, orders=tuple(one.work() for one in orders))
    step = ask(ready.algo, profile, plan, work)
    if not isinstance(step, Place):
        return []
    tif = VenueForms(*ground.service.order_forms(asked.account)).tif(TimeInForce.GTC)
    request = OrderRequest(
        client_order_id=row["client_order_id"],
        symbol=asked.symbol,
        side=Side(asked.side),
        type=OrderType.LIMIT,
        qty=step.qty,
        limit_price=step.price,
        tif=tif or TimeInForce.DAY,
        note=f"exec:{started.parent_id}",
    )
    limits = CallerLimits(profile.size.value, profile.max_quote_age)
    try:
        answer = await ground.service.submit(asked.account, request, dry_run=True, limits=limits)
    except ConnectorError as error:
        row["would_submit"], row["error"] = False, error.code
        return [error_entry(error)]
    row["price"], row["would_submit"] = str(step.price), bool(answer["would_submit"])
    row["plan_status"] = "would_submit" if row["would_submit"] else "planned"
    if row["would_submit"]:
        return []
    return [_guard_entry(check) for check in answer["risk"]["checks"] if not check["ok"]]


def _guard_entry(check: Mapping[str, Any]) -> dict[str, Any]:
    """A check of the guard that would refuse the order now."""
    return {
        "code": "EXEC_WOULD_REFUSE",
        "message": str(check["detail"]),
        "details": {"refused_by": str(check["name"])},
        "exit_code": 1,
    }


def _halted(account: str) -> dict[str, Any]:
    return {
        "code": "CONNECTOR_HALTED",
        "message": f"account '{account}' is halted, so a run would send nothing. To go on: "
        f"vth connectors resume {account}",
        "details": {"account": account},
        "exit_code": 1,
    }


# ---------------------------------------------------------------------- the document


def _report(
    ground: Ground,
    started: Started,
    plan: Schedule | None,
    attempt: int,
    rows: list[dict[str, Any]],
) -> dict[str, Any]:
    chosen, asked = started.chosen, started.asked
    connector, _, account = asked.account.partition(":")
    start = started.decided if plan is None else plan.start
    end = started.decided if plan is None else plan.end
    path = journal_path(ground.settings.home, connector, account)
    return {
        "schema": "vt.exec.run.v1",
        "parent_id": started.parent_id,
        "attempt": attempt,
        "state": "PLANNED",
        "algo": chosen.profile.algorithm.name,
        "profile": "uniform",
        "connector": connector,
        "account": account,
        "symbol": asked.symbol,
        "side": asked.side.value,
        "qty": str(asked.qty),
        "window": {
            "start": iso_z(start),
            "end": iso_z(end),
            "interval": int(chosen.profile.timing.pace / timedelta(seconds=1)),
        },
        "filled_qty": "0",
        "unfilled_qty": str(asked.qty),
        "reference_price": _text(started.price),
        "halted": ground.service.halted(asked.account),
        "dry_run": False,
        "slices": rows,
        "totals": {
            "planned": 0,
            "sent": 0,
            "would_submit": 0,
            "duplicate": 0,
            "skipped": 0,
            "failed": 0,
            "not_sent": 0,
        },
        "errors": [],
        "journal": {"path": str(path), "plan_hash": started.content_hash},
        "execution_profile": {
            "id": chosen.id,
            "version": chosen.version,
            "sha256": chosen.sha256,
            "from": chosen.origin,
            "rules": words.rules(chosen.profile),
            "decided_at": iso_z(started.decided),
            "price_unit": started.price_unit,
            "latest_end": None if plan is None else iso_z(plan.end),
            "last_order_at": (
                None if plan is None or plan.last_order_at is None else iso_z(plan.last_order_at)
            ),
            "rest_qty": None,
            "unknown_qty": None,
            "orders_per_day": None,
            "value_per_day": None,
        },
    }


def _row(index: int, started: Started, due_at: datetime, qty: Decimal) -> dict[str, Any]:
    return {
        "index": index,
        "client_order_id": f"{started.parent_id}-{index:04d}",
        "due_at": iso_z(due_at),
        "qty": str(qty),
        "price_rule": "limit",
        "price": None,
        "reference_price": None,
        "plan_status": "planned",
        "order_status": None,
        "filled_qty": "0",
        "duplicate": False,
        "would_submit": None,
        "error": None,
    }


def _planned_row(index: int, item: Planned, started: Started) -> dict[str, Any]:
    return _row(index, started, item.due_at, item.qty)


def _sent_row(one: OwnOrder, started: Started) -> dict[str, Any]:
    """An order as it went out."""
    return _row(one.index, started, one.sent_at, one.qty) | {
        "client_order_id": one.client_order_id,
        "price": str(one.price),
        "plan_status": "sent" if one.handed else "not_sent",
        "order_status": one.status,
        "filled_qty": str(one.filled),
    }


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)
