"""What a live session was started with: its mode, its symbols and its execution profile (Spec 33
section 14.13, Spec 40 sections 10.6 and 10.7, Spec 44 section 15). The paper evidence of a start is
read here too.

A session runs the version, the mode, the symbols and the execution profile that were in force when
it was started, and no other ones: at the first bar whose choice differs it ends and sends nothing
(LIV-R30, EXP-R17). So a session that was started on paper never sends (LIV-R25), also when the
slot goes to live meanwhile.

What a session was started with is in its plan, and so in its standing request: ``params`` holds the
mode and the symbols under :data:`SLOT` and the profile under :data:`PROFILE`. The parameters of a
version are pinned, so its plan had none there before. A version that runs live on all its symbols,
as every one of before the choice, still has none of the first, and an account without a profile
none of the second.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import asdict, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.services.execution import profile_choice
from vector_trading.services.execution.profile_choice import Pick
from vector_trading.services.live_session_base import NO_EVIDENCE, Options, Plan, SessionRefused
from vector_trading.services.paper import _iso
from vector_trading.services.settings import Settings
from vector_trading.services.strategies import db, evidence
from vector_trading.services.strategies.choice import PAPER, Choice
from vector_trading.services.strategies.versions import parse_ref

#: Where the plan of a version keeps the mode and the symbols it was started with.
SLOT: Final = "slot"
#: Where a plan keeps the execution profile its session follows, with its version and hash. No
#: parameter of an alpha can have this name.
PROFILE: Final = "@execution_profile"

MakePlan = Callable[[Settings, str, Options, datetime], Plan]


def started_with(plan: Plan) -> Choice:
    """The mode and the symbols that the session of ``plan`` was started with."""
    return Choice.of(plan.params.get(SLOT)) if plan.strategy is not None else Choice()


def profile_of(plan: Plan) -> Pick | None:
    """The execution profile that the session of ``plan`` was started with, or ``None``."""
    told = plan.params.get(PROFILE)
    return None if told is None else Pick(**told)


def alpha_params(plan: Plan) -> dict[str, Any]:
    """The parameters of the alpha of ``plan``: without what the session keeps for itself."""
    return {name: value for name, value in plan.params.items() if name != PROFILE}


def identity(pick: Pick | None) -> tuple[str, str | None, str | None] | None:
    """What makes one chosen profile another one: where the choice came from does not."""
    return None if pick is None else (pick.id, pick.version, pick.sha256)


def _with(plan: Plan, choice: Choice, pick: Pick | None) -> Plan:
    if not choice.same(Choice()):
        plan = replace(plan, params={SLOT: {**choice.document(), "run_mode": choice.mode}})
    if pick is not None:
        plan = replace(plan, params={**plan.params, PROFILE: asdict(pick)})
    return plan


def sends(plan: Plan) -> bool:
    """Whether the session of ``plan`` may send an order at all."""
    return not started_with(plan).paper


# -- the start -------------------------------------------------------------------------------------


def plan_of(
    settings: Settings, key: str, options: Options, now: datetime, make_plan: MakePlan
) -> Plan:
    """What a session of ``key`` runs from ``now`` on. A slot on paper needs a version that is
    reproduced, and no paper stage: it sends nothing. Every other one is ``make_plan``'s. A chosen
    execution profile that cannot be followed refuses the start with its code."""
    row = db.in_force(settings, key, now)
    choice = Choice.of(row)
    if row is None or row["strategy"] is None or not choice.paper:
        plan = make_plan(settings, key, options, now)
    else:
        ref = f"{row['strategy']}@{row['version']}"
        if options.alpha or options.dataset:
            raise ConfigError(f"{key} runs {ref}, which pins its data; take out --alpha/--dataset.")
        plan = _paper_plan(settings, key, ref)
    pick = profile_choice.for_bars(settings, key, row)
    if pick is not None:
        check_profile(settings, plan, pick, now)
    return _with(plan, choice, pick)


def check_profile(settings: Settings, plan: Plan, pick: Pick, now: datetime) -> None:
    """The chosen profile can be read, its algorithm is here and its hours fit the bars of the
    plan (``EXEC_PROFILE_BAR``). It raises the error of the first of these that is not so."""
    chosen = profile_choice.take(settings, pick)
    profile_choice.algo_of(chosen)
    market, interval = _bars_of(settings, plan)
    if (problem := profile_choice.bar_problem(chosen, market, interval, now)) is not None:
        raise problem


def _bars_of(settings: Settings, plan: Plan) -> tuple[Mapping[str, Any], str]:
    """The market profile and the bar interval of what ``plan`` decides."""
    if plan.strategy is not None:
        name, number = parse_ref(plan.strategy)
        with db.connect(settings) as conn:
            pins = db.version(conn, name, number)["pins"]
        return pins["profile"]["content"], str(pins["data"]["interval"])
    from vector_trading.services import data_read, profiles

    market = profiles.get_profile(
        settings, plan.profile or "binance_spot", kinds=("spot", "future")
    )
    return market.to_dict(), str(data_read.dataset_info(settings, plan.dataset)["interval"])


# -- the paper evidence ----------------------------------------------------------------------------


def evidenced_plan(settings: Settings, key: str, options: Options, now: datetime) -> Plan:
    """The version of the account, or the alpha, with its paper evidence; or a refusal."""
    with db.connect(settings) as conn:
        active = db.assigned(conn, key, db.stamp(now))["active"]
        if active is None or active["strategy"] is None:
            if not options.alpha:
                raise ConfigError(
                    f"{key} runs no strategy version. Assign one with 'vth strategies assign', "
                    "or name an alpha with --alpha and --dataset."
                )
            return _alpha_plan(settings, options)
        ref = f"{active['strategy']}@{active['version']}"
        if options.alpha or options.dataset:
            raise ConfigError(f"{key} runs {ref}, which pins its data; take out --alpha/--dataset.")
        name, number = parse_ref(ref)
        ctx = evidence.Context(settings, now, [], lambda _: [])
        # The gate leaves out a database it cannot read, so it is asked before and after it.
        unread = _unread(settings)
        ok, words = evidence.paper_stage(ctx, conn, name, number, False)
        if not ok:
            if unread := unread or _unread(settings):
                raise _not_read(ref, unread)
            raise SessionRefused(NO_EVIDENCE, f"{words} Nothing was started.", account=key)
        pins = db.version(conn, name, number)["pins"]
    return Plan(dataset=str(pins["data"]["dataset"]), evidence=words, strategy=ref)


def _alpha_plan(settings: Settings, options: Options) -> Plan:
    """The alpha with the parameters, profile and risk settings of its own paper session.

    Section 14.4 rule 4: the newest paper session of the alpha that followed this dataset for
    ``paper_bars`` decided bars gives them, so a session cannot run with other ones.
    """
    if not options.dataset:
        raise ConfigError("--alpha needs --dataset: the dataset its paper session followed.")
    need = int(evidence.numbers(settings)["paper_bars"])
    feed = f"dataset:{options.dataset}:follow"
    best = 0
    unread: list[str] = []
    found: list[tuple[str, Plan]] = []
    for path in evidence._archives(settings):
        try:
            with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)) as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute("SELECT * FROM sessions").fetchall()
                bars = conn.execute("SELECT COUNT(*) FROM equity WHERE decided = 1").fetchone()[0]
            if len(rows) != 1:
                continue  # the bars of a state file belong to its one session
            row = dict(rows[0])
            if (row.get("alpha"), row.get("feed")) != (options.alpha, feed) or row.get("strategy"):
                continue
            best = max(best, bars)
            if bars < need:
                continue
            params, risk = json.loads(row["params"] or "{}"), json.loads(row["risk"] or "{}")
            words = f"{bars} decided bars of {options.alpha} on a live feed (session {row['id']})"
            plan = Plan(
                options.dataset, words, str(options.alpha), None, row["profile"], params, risk
            )
            found.append((str(row["started_at"]), plan))
        except (sqlite3.Error, ValueError, KeyError) as exc:
            if not _older(exc):
                unread.append(_problem(path, exc))
    if not found and unread:
        raise _not_read(str(options.alpha), unread)
    if not found:
        raise SessionRefused(
            NO_EVIDENCE,
            f"Paper stage: {best} of {need} decided bars of {options.alpha} on a live feed of "
            f"'{options.dataset}'. Run 'vth paper start --alpha {options.alpha} --feed {feed}' "
            "until it has them. Nothing was started.",
            bars=best,
            need_bars=need,
        )
    return max(found, key=lambda item: item[0])[1]


def _older(exc: Exception) -> bool:
    """Whether the file is readable and lacks a table or a column: it is from an older vth."""
    code = getattr(exc, "sqlite_errorcode", None)
    return code is not None and code & 0xFF == sqlite3.SQLITE_ERROR


def _problem(path: Path, exc: Exception) -> str:
    code = getattr(exc, "sqlite_errorcode", None) or 0
    locked = code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
    return f"{path.name} {'is locked by another program' if locked else 'is damaged or unreadable'}"


def _unread(settings: Settings) -> list[str]:
    """The paper databases that cannot be read now, each with what is wrong."""
    found = []
    for path in evidence._archives(settings):
        for table in ("sessions", "member_targets", "decisions"):
            try:
                with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)) as conn:
                    conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()  # noqa: S608
            except sqlite3.Error as exc:
                if not _older(exc):
                    found.append(_problem(path, exc))
                    break
    return found


def _not_read(what: str, unread: list[str]) -> SessionRefused:
    """The refusal of a start whose paper evidence is not known. It names no number of bars."""
    return SessionRefused(
        NO_EVIDENCE,
        f"the paper stage of {what} could not be read: {'; '.join(unread)}. This does not mean "
        "that bars are missing. Nothing was started. Try again.",
        reason="unreadable",
    )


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
    if identity(profile_of(asked)) != identity(profile_of(proved)):
        raise ConfigError(f"{_other(key)} Nothing was started.")
    return asked


# -- one bar ---------------------------------------------------------------------------------------


def changed(settings: Settings, key: str, plan: Plan, bar: datetime) -> str | None:
    """Why the session of ``plan`` does not run ``bar``: its account runs something else there,
    or by another execution profile (``EXP-R17``).

    An alpha has no assignment. ``run_live`` refuses it on an account that has a version, so only a
    slot on paper and the profile of the account are looked for here, for the order that is about
    to leave."""
    row = db.in_force(settings, key, bar)
    choice = Choice.of(row)
    if plan.strategy is None:
        return _other(key) if choice.paper or _another(settings, key, plan, row) else None
    runs = None if row is None or row["strategy"] is None else f"{row['strategy']}@{row['version']}"
    if runs == plan.strategy and choice.same(started_with(plan)):
        return _other(key) if _another(settings, key, plan, row) else None
    return _other(key)


def _another(settings: Settings, key: str, plan: Plan, row: Mapping[str, Any] | None) -> bool:
    """Whether the profile that counts now is not the one the session was started with."""
    now = profile_choice.for_bars(settings, key, row)
    return identity(now) != identity(profile_of(plan))


def require_same(settings: Settings, key: str, plan: Plan, bar: datetime) -> None:
    """End a session at a bar that its account does not run any more: that of a version whose
    assignment changed, and any whose execution profile did."""
    if plan.strategy is None:
        if _another(settings, key, plan, db.in_force(settings, key, bar)):
            raise ConfigError(_other(key))
    elif (said := changed(settings, key, plan, bar)) is not None:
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
    "PROFILE",
    "SLOT",
    "alpha_params",
    "changed",
    "check_profile",
    "evidenced_plan",
    "going_on",
    "identity",
    "is_report",
    "plan_of",
    "profile_of",
    "require_same",
    "sends",
    "started_with",
]
