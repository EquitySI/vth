"""``exec run`` by an execution profile (Spec 44 sections 12 and 13): which profile is in force for
the order, the run with its progress rows, and what the text output adds.

``exec.py`` reads the flags and owns the clock and the market source; the rules of the run are in
``services/execution/profile_run.py``. An interrupt or a terminate signal stops the run as a person
does: it takes its open orders back and waits for their results.
"""

import contextlib
from collections.abc import Callable, Mapping
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result
from vector_trading.errors import ConfigError

if TYPE_CHECKING:
    from vector_trading.services.execution.profile_choice import Pick

#: The journal rows that are progress for a page: what happened, never what is about to.
_PROGRESS = {
    "profile_started": "started",
    "profile_sent": "sent",
    "profile_not_sent": "not_sent",
    "profile_filled": "filled",
    "profile_taken_back": "taken_back",
    "profile_settled": "settled",
    "profile_waits": "waits",
    "profile_done": "done",
    "profile_expired": "expired",
    "profile_stopped": "stopped",
}


def in_force(env: Env, account: str, option: str | None, flags: Mapping[str, Any]) -> "Pick | None":
    """The profile that the order follows, or ``None``. A flag that the profile decides is refused
    beside it, so no order runs by half of each."""
    from vector_trading.services.execution.errors import ExecutionParam
    from vector_trading.services.execution.profile_choice import wanted

    pick = wanted(env.settings, account, option)
    given = [name for name, value in flags.items() if value is not None]
    if pick is None or not given:
        return pick
    where = "the order" if pick.origin == "order" else f"the account {account}"
    raise ExecutionParam(
        f"{where} follows the execution profile {pick}, which decides what {', '.join(given)} "
        "would say. Leave them out, or give --execution-profile none.",
        details={"field": given[0].lstrip("-").replace("-", "_"), "execution_profile": str(pick)},
    )


def needed(flag: str, value: str | None) -> str:
    """A flag that only an execution profile makes needless."""
    if value is None:
        raise typer.BadParameter(
            "it is needed for an order without an execution profile.", param_hint=f"'{flag}'"
        )
    return value


def run(
    env: Env,
    pick: "Pick",
    order: tuple[str, str, Any, Decimal, Decimal | None],
    parent_id: str | None,
    *,
    dry_run: bool,
) -> Result:
    """Plan the order, or work it to its end; the report is ``vt.exec.run.v1``."""
    import asyncio  # not at the top: ``--help`` imports this module

    from vector_trading.cli.commands import connectors
    from vector_trading.cli.commands import exec as command
    from vector_trading.services.execution import profile_report
    from vector_trading.services.execution.errors import ExecutionUnfilled
    from vector_trading.services.execution.profile_journal import Asked
    from vector_trading.services.execution.profiles.starting import Ground, work_to_the_end

    asked = Asked(*order)
    if asked.qty <= 0 or (asked.limit_price is not None and asked.limit_price <= 0):
        raise ConfigError("invalid parent order: --qty and --limit-price must be greater than 0.")
    token, caller_left = env.cancel, env.gone

    def stopped() -> bool:
        return bool(token.cancelled) or (caller_left is not None and caller_left())

    def progress(row: Mapping[str, Any]) -> None:
        change = _PROGRESS.get(str(row["row"]))
        if change is not None:
            shown = {key: value for key, value in row.items() if key not in ("schema", "row")}
            env.event("exec", change=change, **shown)

    async def work() -> dict[str, Any]:
        async with connectors._service(env, command._clock) as service:
            source = command._market_source(service, env.settings, 5)
            ground = Ground(service, source, env.settings, command._clock)
            if dry_run:
                return await profile_report.dry_run(ground, asked, pick, parent_id)
            sleep = _sleeper(stopped)
            done = await work_to_the_end(ground, asked, pick, parent_id, sleep, stopped, progress)
            return profile_report.of_run(ground, done)

    data = asyncio.run(work())
    if data["state"] == "EXPIRED":  # as every run with a rest: the report is in the error
        raise ExecutionUnfilled(data["errors"][-1]["message"], details=data)
    return Result("vt.exec.run.v1", data, command._text(data), exit_code=command._exit_code(data))


def _sleeper(stopped: Callable[[], bool]) -> Callable[[datetime], Any]:
    """Sleep until a moment, or until somebody stops the run."""
    import asyncio

    from vector_trading.cli.commands import connectors
    from vector_trading.cli.commands import exec as command

    async def sleep(at: datetime) -> None:
        task = asyncio.ensure_future(command._sleep_until(at))
        while not stopped():
            done, _ = await asyncio.wait({task}, timeout=connectors._CANCEL_POLL)
            if done:
                return task.result()
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        return None

    return sleep


# ---------------------------------------------------------------------- for a person


def head_rows(data: Mapping[str, Any]) -> list[tuple[str, Any]]:
    """What the head of the report says about the profile; nothing for an order without one."""
    told = data.get("execution_profile")
    if told is None:
        return []
    rows = [("execution profile", f"{told['id']}@{told['version']} (of the {told['from']})")]
    if told["latest_end"] is not None:
        rows.append(("latest end", told["latest_end"]))
    if told["unknown_qty"] not in (None, "0"):
        rows.append(("result not known", told["unknown_qty"]))
    return rows


def blocks(data: Mapping[str, Any]) -> list[str]:
    """What a dry run adds: each rule, and the days that do not fit the caps of the account."""
    from vector_trading.services.execution.profile_report import day_sentences

    told = data.get("execution_profile")
    if told is None or not data["dry_run"]:
        return []
    columns = [("field", "Field", "l"), ("kind", "Kind", "l"), ("text", "Rule", "l")]
    return ["Rules\n" + render.table(told["rules"], columns), *day_sentences(data)]
