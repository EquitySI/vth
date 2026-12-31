"""The mode and the symbols of a live session (Spec 33 section 14.13, Spec 40 section 10.6).

A session runs the version, the mode and the symbols that were in force when it was started, and
no other ones: at the first bar whose assignment differs it ends and sends nothing (LIV-R30). So a
session that was started on paper never sends (LIV-R25), also when the slot goes to live meanwhile.

What a session was started with is in its plan, and so in its standing request: ``params`` holds it
under :data:`SLOT`. The parameters of a version are pinned, so its plan had none there before. A
version that runs live on all its symbols, as every one of before the choice, still has none.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.services.live_session_base import NO_EVIDENCE, Options, Plan, SessionRefused
from vector_trading.services.paper import _iso
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db, evidence
from vector_trading.services.strategies.choice import PAPER, Choice

#: Where the plan of a version keeps the mode and the symbols it was started with.
SLOT: Final = "slot"

MakePlan = Callable[[Settings, str, Options, datetime], Plan]


def started_with(plan: Plan) -> Choice:
    """The mode and the symbols that the session of ``plan`` was started with."""
    return Choice.of(plan.params.get(SLOT)) if plan.strategy is not None else Choice()


def _with(plan: Plan, choice: Choice) -> Plan:
    if choice.same(Choice()):
        return plan
    return replace(plan, params={SLOT: {**choice.document(), "run_mode": choice.mode}})


def sends(plan: Plan) -> bool:
    """Whether the session of ``plan`` may send an order at all."""
    return not started_with(plan).paper


# -- the start -------------------------------------------------------------------------------------


def plan_of(
    settings: Settings, key: str, options: Options, now: datetime, make_plan: MakePlan
) -> Plan:
    """What a session of ``key`` runs from ``now`` on. A slot on paper needs a version that is
    reproduced, and no paper stage: it sends nothing. Every other one is ``make_plan``'s."""
    row = db.in_force(settings, key, now)
    choice = Choice.of(row)
    if row is None or row["strategy"] is None or not choice.paper:
        return _with(make_plan(settings, key, options, now), choice)
    ref = f"{row['strategy']}@{row['version']}"
    if options.alpha or options.dataset:
        raise ConfigError(f"{key} runs {ref}, which pins its data; take out --alpha/--dataset.")
    return _with(_paper_plan(settings, key, ref), choice)


def _paper_plan(settings: Settings, key: str, ref: str) -> Plan:
    name, _, number = ref.partition("@")
    with db.connect(settings) as conn:
        ok, words = evidence.reproducible(conn, ref)
        if not ok:
            raise SessionRefused(NO_EVIDENCE, f"{words} Nothing was started.", account=key)
        pins = db.version(conn, name, int(number))["pins"]
    said = f"Paper: no order is sent. {words}"
    return Plan(dataset=str(pins["data"]["dataset"]), evidence=said, strategy=ref)


def _other(key: str) -> str:
    return (
        f"account '{key}' does not run what its session was started with any more. Start it again."
    )


def going_on(asked: Plan | None, proved: Plan, key: str) -> Plan:
    """The plan of the session: ``asked``, that of the standing request when it comes back, as long
    as it is still what the account runs."""
    if asked is None:
        return proved
    before, now = ((p.strategy, p.alpha, p.dataset) for p in (asked, proved))
    if before != now or not started_with(asked).same(started_with(proved)):
        raise ConfigError(f"{_other(key)} Nothing was started.")
    return asked


# -- one bar ---------------------------------------------------------------------------------------


def changed(settings: Settings, key: str, plan: Plan, bar: datetime) -> str | None:
    """Why the session of ``plan`` does not run ``bar``: its account runs something else there.

    An alpha has no assignment. ``run_live`` refuses it on an account that has a version, so only a
    slot on paper is looked for here, for the order that is about to leave."""
    row = db.in_force(settings, key, bar)
    choice = Choice.of(row)
    if plan.strategy is None:
        return _other(key) if choice.paper else None
    runs = None if row is None or row["strategy"] is None else f"{row['strategy']}@{row['version']}"
    if runs == plan.strategy and choice.same(started_with(plan)):
        return None
    return _other(key)


def require_same(settings: Settings, key: str, plan: Plan, bar: datetime) -> None:
    """End the session of a version at a bar that its account does not run any more."""
    if plan.strategy is not None and (said := changed(settings, key, plan, bar)) is not None:
        raise ConfigError(said)


def is_report(report: Mapping[str, Any], key: str, plan: Plan, bar: datetime) -> bool:
    """Whether ``report`` is the one of ``bar`` in the mode of the session. On paper no order was
    sent, so none has a status."""
    paper = not sends(plan)
    return (
        report["bar"] == _iso(bar)
        and report["account"] == key
        and report["dry_run"] is paper
        and (not paper or report["run_mode"] == PAPER)
        and all(order["dry_run"] is True for order in report["orders"] if paper)
    )


__all__ = [
    "SLOT",
    "changed",
    "going_on",
    "is_report",
    "plan_of",
    "require_same",
    "sends",
    "started_with",
]
