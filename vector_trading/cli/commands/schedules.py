"""``bots schedules``: prompts that run as chat turns of a bot, or registered commands that run
with no agent, at set times (Spec 32 section 10).

``add`` and ``edit`` take ``--command NAME`` for a schedule of kind ``command``: the name of a
command the person registered for the bot (``bots commands add``); it takes no prompt and no
harness options. ``--on WORKER`` runs it on one worker that accepts commands (Spec 42 section 4.1).
:func:`add` also registers the ``bots commands`` and ``bots secrets`` groups.

The management commands read and change the schedule store and re-check their target under the
bots lock (section 5.8). A bot actor creating or changing a schedule that fires more than 24 times
a day needs the user's confirmation (section 10.6). Triggers are parsed by
``services/bots/triggers.py``; the math is Rust.

This module does not use ``from __future__ import annotations``: Typer reads the real annotation
objects, so an optional positional stays a positional.
"""

import json
import os
import re
import shlex
from collections.abc import Mapping, Sequence
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, cast

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.product import PROG

if TYPE_CHECKING:
    from vector_trading.services.bots.schedule_store import ScheduleStore
    from vector_trading.services.bots.triggers import TriggerInput

schedules_app = typer.Typer(
    help="Schedules: prompts that run as chat turns of a bot at set times.", no_args_is_help=True
)

__all__ = ["add", "schedules_app"]

#: The line shown when no scheduler holds the lock of this home (Spec 32 section 10.4).
_NO_SCHEDULER = (
    "No scheduler is running; schedules fire only while vth serve or "
    "vth bots schedules daemon runs."
)

_LIMIT_RE = re.compile(r"\A[0-9]+\Z", re.ASCII)


_Repeat = Annotated[
    str | None, typer.Option("--repeat", help="daily, weekdays, weekly or monthly.")
]
_Time = Annotated[str | None, typer.Option("--time", help="Time of day of --repeat, HH:MM.")]
_Days = Annotated[
    str | None, typer.Option("--days", help="Days of --repeat weekly, such as mon,wed.")
]
_MonthDay = Annotated[
    int | None, typer.Option("--month-day", help="Day of --repeat monthly, 1 to 31.")
]


def _clock() -> datetime:
    """The current time of the commands (UTC, aware)."""
    return datetime.now(UTC)


def _origin(env: Env) -> str:
    """Where the command comes from: ``local``, ``remote`` or ``schedule``."""
    from vector_trading.services.bots.authority import origin_of

    shared = env.shared
    if shared is not None:
        extra = getattr(shared, "extra", None) or {}
        origin = extra.get("origin")
        if origin:
            return str(origin)
    return origin_of(os.environ)


def _store(env: Env) -> "ScheduleStore":
    """The schedule store of the home of this call."""
    from vector_trading.services.bots.authority import actor_name
    from vector_trading.services.bots.schedule_store import ScheduleStore

    return ScheduleStore(
        env.settings.home,
        _clock,
        actor=actor_name(os.environ),
        origin=_origin(env),
    )


def _ensure_home(env: Env) -> "ScheduleStore":
    """Create the chief of staff when missing, then return the schedule store."""
    from vector_trading.services.bots.authority import actor_name
    from vector_trading.services.bots.store import BotStore

    home = env.settings.home
    BotStore(
        home,
        _clock,
        actor=actor_name(os.environ),
        origin=_origin(env),
    ).ensure_father()
    return _store(env)


def _require_bot(root: Path, bot_id: str) -> None:
    """Raise ``BOT_NOT_FOUND``/``BOT_INVALID`` unless the bot exists and is readable."""
    from vector_trading.services.bots.model import load_bot

    load_bot(root / bot_id)


def _utc_text(value: Any) -> str:
    """A UTC timestamp as ``YYYY-MM-DD HH:MM``; empty for a missing or short value."""
    if not isinstance(value, str) or not value:
        return ""
    return value[:16].replace("T", " ")


def _last_text(last: Mapping[str, Any] | None) -> str | None:
    """The ``ok 2026-11-22 02:02`` form of a last-run summary, or null."""
    if not last:
        return None
    started = _utc_text(last.get("started_at"))
    status = last.get("status")
    return f"{status} {started}".strip() if status else started


def _duration_text(minutes: Any) -> str:
    """A minute count as the compact duration the options accept (``6h``, ``30m``)."""
    if not isinstance(minutes, int) or isinstance(minutes, bool):
        return "-"
    if minutes % 1440 == 0:
        return f"{minutes // 1440}d"
    if minutes % 60 == 0:
        return f"{minutes // 60}h"
    return f"{minutes}m"


def _zone_of(trigger: Mapping[str, Any], fallback: str) -> str:
    """The display zone of a trigger: its own zone, or the home's default."""
    zone = trigger.get("timezone")
    return str(zone) if isinstance(zone, str) and zone else fallback


def _next_lines(detail: Mapping[str, Any], zone: str) -> list[str]:
    """The ``2026-11-23 09:00 (Asia/Ho_Chi_Minh)`` lines of a ScheduleDetail."""
    from vector_trading.services.bots.triggers import local_text

    return [f"{local_text(str(moment), zone)} ({zone})" for moment in detail["next_runs"]]


def _detail_text(detail: Mapping[str, Any], settings: Mapping[str, Any]) -> str:
    """The record and the next runs of one ScheduleDetail (Spec 32 section 10.5).

    An agent schedule ends with its prompt; a command schedule has no prompt and shows the kind
    and the command instead of the harness and the model.
    """
    from vector_trading.services.bots.triggers import local_text

    zone = _zone_of(detail["trigger"], str(settings["default_timezone"]))
    next_at = detail["next_run_at"]
    is_command = detail.get("kind") == "command"
    runs_with: list[tuple[str, Any]] = (
        [
            ("kind", "command"),
            ("command", detail.get("command")),
            ("runs on", detail.get("on") or "main"),
        ]
        if is_command
        else [("harness", detail["harness"]), ("model", detail["model"])]
    )
    record = render.record(
        [
            ("bot", detail["bot_id"]),
            ("id", detail["id"]),
            ("name", detail["name"]),
            ("trigger", detail["trigger_text"]),
            ("status", detail["status"]),
            *runs_with,
            ("misfire", detail["misfire"]),
            ("catchup", _duration_text(detail["catchup_minutes"])),
            ("timeout", _duration_text(detail["timeout_minutes"])),
            ("next run", f"{local_text(str(next_at), zone)} ({zone})" if next_at else None),
            ("last run", _last_text(detail["last_run"])),
            ("created by", detail["created_by"]),
        ]
    )
    lines = _next_lines(detail, zone)
    next_block = "Next runs:\n" + ("\n".join(lines) if lines else "(none)")
    if is_command:
        return render.join(record, next_block)
    return render.join(record, next_block, str(detail["prompt"]))


def _settings_text(settings: Mapping[str, Any]) -> str:
    """The settings record of ``config`` (Spec 32 section 10.11)."""
    return render.record(
        [
            ("enabled", settings["enabled"]),
            ("max concurrent runs", settings["max_concurrent_runs"]),
            ("default time zone", settings["default_timezone"]),
            ("updated at", settings["updated_at"]),
        ]
    )


def _prompt(
    env: Env,
    root: Path,
    bot_id: str,
    marker: str | None,
    prompt_file: str | None,
    *,
    required: bool,
) -> str | None:
    """The prompt from ``-`` or ``--prompt-file`` (Spec 32 sections 10.6 and 10.7)."""
    from vector_trading.services.bots.errors import ScheduleInvalid
    from vector_trading.services.bots.schedule_model import check_prompt, read_prompt_file

    if marker is not None and marker != "-":
        raise ScheduleInvalid(
            "the prompt is read from standard input ('-') or from --prompt-file",
            reason="prompt",
        )
    from_stdin = marker == "-"
    if from_stdin and prompt_file is not None:
        raise ScheduleInvalid(
            "give the prompt on standard input ('-') or with --prompt-file, not both",
            reason="prompt",
        )
    if not from_stdin and prompt_file is None:
        if required:
            raise ScheduleInvalid(
                "give the prompt on standard input ('-') or with --prompt-file",
                reason="prompt",
            )
        return None
    if prompt_file is not None:
        return check_prompt(read_prompt_file(root, bot_id, prompt_file))
    return check_prompt(env.stdin_text())


def _check_command_options(
    command: str | None,
    *,
    marker: str | None,
    prompt_file: str | None,
    harness: str | None,
    model: str | None,
    reasoning: str | None,
    clears: Sequence[bool] = (),
) -> None:
    """``--command`` runs a registered command: no prompt and no harness options (10.6, 10.7)."""
    from vector_trading.services.bots.errors import ScheduleInvalid

    if command is None:
        return
    given = [
        option
        for option, value in (
            ("-", marker),
            ("--prompt-file", prompt_file),
            ("--harness", harness),
            ("--model", model),
            ("--reasoning", reasoning),
        )
        if value is not None
    ]
    if any(clears):
        given.append("--clear-harness, --clear-model or --clear-reasoning")
    if given:
        raise ScheduleInvalid(
            f"--command runs a registered command with no agent, so it takes no prompt and no "
            f"harness options; drop {given[0]}",
            reason="kind",
        )


_Command = Annotated[
    str | None,
    typer.Option(
        "--command",
        help="Run this registered command (bots commands add) instead of a prompt.",
    ),
]


_On = Annotated[
    str | None,
    typer.Option(
        "--on",
        help="Where a --command schedule runs: main (default), or one worker by name or node id.",
    ),
]


def _gate(
    env: Env,
    command: str,
    argv: Sequence[str],
    trigger: Mapping[str, Any],
    *,
    dry_run: bool,
) -> None:
    """The bot-actor frequency gate (Spec 32 sections 10.6 and 10.7)."""
    from vector_trading.services.bots.errors import BotConfirmRequired
    from vector_trading.services.bots.triggers import fires_per_day

    if dry_run or not os.environ.get("VT_BOT_ID", "").strip():
        return
    per_day = fires_per_day(trigger)
    if per_day <= 24:
        return
    quoted = " ".join(shlex.quote(part) for part in [PROG, *argv])
    raise BotConfirmRequired(
        f"'{command}' fires {per_day} times a day and needs the user's confirmation; "
        f"ask the user to run: {quoted}",
        {"command": command},
        reason="frequency",
    )


def _trigger_options(spec: "TriggerInput") -> list[str]:
    """The trigger options of an argv, as the user typed them."""
    typed = (
        ("--at", spec.at),
        ("--every", spec.every),
        ("--repeat", spec.repeat),
        ("--time", spec.time),
        ("--days", spec.days),
        ("--month-day", None if spec.month_day is None else str(spec.month_day)),
        ("--cron", spec.cron),
        ("--tz", spec.tz),
    )
    return [part for option, value in typed if value is not None for part in (option, value)]


def _add_argv(
    bot_id: str,
    schedule_id: str | None,
    *,
    trigger: "TriggerInput",
    prompt_file: str | None,
    on_stdin: bool,
    name: str | None,
    harness: str | None,
    model: str | None,
    reasoning: str | None,
    misfire: str,
    catchup: str | None,
    timeout: str | None,
    paused: bool,
    command: str | None = None,
    on: str | None = None,
) -> list[str]:
    """The argv to suggest to the user for a schedule that needs confirmation."""
    ids = [bot_id] if schedule_id is None else [bot_id, schedule_id]
    argv = ["bots", "schedules", "add", *ids, *_trigger_options(trigger)]
    if command is not None:
        argv.extend(["--command", command])
    if on is not None:
        argv.extend(["--on", on])
    if prompt_file is not None:
        argv.extend(["--prompt-file", prompt_file])
    elif on_stdin:
        argv.append("-")
    if name is not None:
        argv.extend(["--name", name])
    if harness is not None:
        argv.extend(["--harness", harness])
    if model is not None:
        argv.extend(["--model", model])
    if reasoning is not None:
        argv.extend(["--reasoning", reasoning])
    if misfire != "run-once":
        argv.extend(["--misfire", misfire])
    if catchup is not None:
        argv.extend(["--catchup", catchup])
    if timeout is not None:
        argv.extend(["--timeout", timeout])
    if paused:
        argv.append("--paused")
    return argv


def _edit_argv(
    bot_id: str,
    schedule_id: str,
    *,
    trigger: "TriggerInput",
    prompt_file: str | None,
    on_stdin: bool,
    name: str | None,
    harness: str | None,
    model: str | None,
    reasoning: str | None,
    misfire: str | None,
    catchup: str | None,
    timeout: str | None,
    command: str | None = None,
    on: str | None = None,
) -> list[str]:
    """The argv to suggest to the user for an edit that needs confirmation."""
    argv = ["bots", "schedules", "edit", bot_id, schedule_id, *_trigger_options(trigger)]
    if command is not None:
        argv.extend(["--command", command])
    if on is not None:
        argv.extend(["--on", on])
    if prompt_file is not None:
        argv.extend(["--prompt-file", prompt_file])
    elif on_stdin:
        argv.append("-")
    if name is not None:
        argv.extend(["--name", name])
    if harness is not None:
        argv.extend(["--harness", harness])
    if model is not None:
        argv.extend(["--model", model])
    if reasoning is not None:
        argv.extend(["--reasoning", reasoning])
    if misfire is not None:
        argv.extend(["--misfire", misfire])
    if catchup is not None:
        argv.extend(["--catchup", catchup])
    if timeout is not None:
        argv.extend(["--timeout", timeout])
    return argv


def _parse_limit(text: str) -> int:
    """``--max-concurrent``: a whole number from 1 to 4 (Spec 32 section 10.11)."""
    from vector_trading.services.bots.errors import ScheduleInvalid

    if _LIMIT_RE.match(text) is None or not 1 <= int(text) <= 4:
        raise ScheduleInvalid(
            "the maximum number of concurrent runs must be 1 to 4", reason="limit"
        )
    return int(text)


def _run_lines(path: Path) -> list[str]:
    """The lines of a runs file; empty when it is missing or unreadable."""
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []


def _active_runs(root: Path) -> list[dict[str, Any]]:
    """Runs whose last line is ``running`` while the bot's run lock is held (10.11)."""
    from vector_trading.services.bots._lock import is_locked
    from vector_trading.services.bots.paths import list_bot_ids, lock_path, runs_file
    from vector_trading.services.bots.schedule_model import merge_run_lines

    active: list[dict[str, Any]] = []
    for bot_id in list_bot_ids(root):
        if not is_locked(lock_path(root, f"run-{bot_id}")):
            continue
        for run in merge_run_lines(_run_lines(runs_file(root, bot_id))):
            if run.get("status") != "running":
                continue
            active.append(
                {
                    "bot_id": bot_id,
                    "schedule_id": run.get("schedule_id"),
                    "run_id": run.get("run_id"),
                    "started_at": run.get("started_at"),
                }
            )
    active.sort(key=lambda item: (item["bot_id"], item["started_at"] or "", item["run_id"] or ""))
    return active


def _holder(root: Path) -> dict[str, Any] | None:
    """The heartbeat of the running scheduler, or null when it cannot be read."""
    from vector_trading.services.bots.paths import scheduler_file

    try:
        payload = json.loads(scheduler_file(root).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    return {
        "pid": payload.get("pid"),
        "host": payload.get("host"),
        "started_at": payload.get("started_at"),
        "heartbeat_at": payload.get("heartbeat_at"),
        "version": payload.get("version"),
    }


def add(app: typer.Typer) -> None:
    """Register the ``bots schedules``, ``bots commands`` and ``bots secrets`` groups below the
    ``bots`` commands."""
    from vector_trading.cli.commands import bot_commands, bot_secrets

    app.add_typer(schedules_app, name="schedules")
    bot_commands.add(app)
    bot_secrets.add(app)

    # -- list ---------------------------------------------------------------------------------

    @cmd(schedules_app, "list", "vt.bots.schedules.list.v1", group="bots schedules")
    def schedules_list(
        env: Env,
        bot_id: Annotated[
            str | None, typer.Argument(help="Only the schedules of this bot.")
        ] = None,
        department: Annotated[
            str | None, typer.Option("--department", help="Only the schedules of this department.")
        ] = None,
        status: Annotated[
            str | None,
            typer.Option(
                "--status",
                help="all (default), active, paused, done, bot-disabled or scheduler-paused.",
            ),
        ] = None,
    ) -> Result:
        """List the schedules of the home."""
        from vector_trading.services.bots._lock import is_locked
        from vector_trading.services.bots.paths import lock_path

        store = _store(env)
        items = store.list(bot_id=bot_id, department=department, status=status)
        settings = store.settings()
        scheduler = {
            "enabled": bool(settings["enabled"]),
            "running": is_locked(lock_path(store.root, "scheduler")),
        }
        rows = [
            {
                "bot_id": item["bot_id"],
                "id": item["id"],
                "name": item["name"],
                "trigger_text": item["trigger_text"],
                "status": item["status"],
                "next_run": _utc_text(item["next_run_at"]) or None,
                "last_run": _last_text(item["last_run"]),
            }
            for item in items
        ]
        text = render.table(
            rows,
            [
                ("bot_id", "Bot", "l"),
                ("id", "Schedule", "l"),
                ("name", "Name", "l"),
                ("trigger_text", "Trigger", "l"),
                ("status", "Status", "l"),
                ("next_run", "Next run (UTC)", "l"),
                ("last_run", "Last run", "l"),
            ],
        )
        warnings = [] if scheduler["running"] else [_NO_SCHEDULER]
        return Result(
            "vt.bots.schedules.list.v1",
            {"items": items, "total": len(items), "scheduler": scheduler},
            text,
            warnings=warnings,
        )

    # -- show ---------------------------------------------------------------------------------

    @cmd(schedules_app, "show", "vt.bots.schedules.show.v1", group="bots schedules")
    def schedules_show(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        schedule_id: Annotated[str, typer.Argument(help="Schedule id.")],
    ) -> Result:
        """Show one schedule, its next runs and its prompt."""
        store = _store(env)
        detail = store.detail(bot_id, schedule_id)
        text = _detail_text(detail, store.settings())
        return Result("vt.bots.schedules.show.v1", detail, text)

    # -- add ----------------------------------------------------------------------------------

    @cmd(schedules_app, "add", "vt.bots.schedules.add.v1", group="bots schedules")
    def schedules_add(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        schedule_id: Annotated[
            str | None,
            typer.Argument(help="Schedule id; made from --name when left out."),
        ] = None,
        marker: Annotated[
            str | None,
            typer.Argument(help="'-' reads the prompt from standard input."),
        ] = None,
        prompt_file: Annotated[
            str | None,
            typer.Option("--prompt-file", help="Prompt file below the bot's files/."),
        ] = None,
        name: Annotated[
            str | None, typer.Option("--name", help="Display name (default: from the id).")
        ] = None,
        at: Annotated[
            str | None, typer.Option("--at", help="One time, YYYY-MM-DD HH:MM[(:SS|Z|+HH:MM)].")
        ] = None,
        every: Annotated[
            str | None, typer.Option("--every", help="Interval such as 30m, 2h or 1d.")
        ] = None,
        repeat: _Repeat = None,
        time: _Time = None,
        days: _Days = None,
        month_day: _MonthDay = None,
        cron: Annotated[
            str | None, typer.Option("--cron", help="Five-field cron expression.")
        ] = None,
        tz: Annotated[
            str | None, typer.Option("--tz", help="IANA time zone of --at, --repeat or --cron.")
        ] = None,
        harness: Annotated[
            str | None, typer.Option("--harness", help="Harness of the runs.")
        ] = None,
        model: Annotated[str | None, typer.Option("--model", help="Model of the runs.")] = None,
        reasoning: Annotated[
            str | None, typer.Option("--reasoning", help="Reasoning effort of the runs.")
        ] = None,
        misfire: Annotated[
            str, typer.Option("--misfire", help="run-once (default) or skip.")
        ] = "run-once",
        catchup: Annotated[
            str | None, typer.Option("--catchup", help="Catch-up window, default 6h.")
        ] = None,
        timeout: Annotated[
            str | None, typer.Option("--timeout", help="Run timeout, default 30m.")
        ] = None,
        paused: Annotated[
            bool, typer.Option("--paused", help="Create the schedule paused.")
        ] = False,
        dry_run: Annotated[
            bool, typer.Option("--dry-run", help="Show the result without saving it.")
        ] = False,
        command: _Command = None,
        on: _On = None,
    ) -> Result:
        """Create a schedule of one bot: a prompt, or a registered command with --command."""
        from vector_trading.services.bots.authority import authorized
        from vector_trading.services.bots.errors import ScheduleInvalid
        from vector_trading.services.bots.ids import check_schedule_id
        from vector_trading.services.bots.schedule_model import (
            DEFAULT_CATCHUP_MINUTES,
            DEFAULT_TIMEOUT_MINUTES,
            check_harness,
            check_misfire,
            check_model,
            check_reasoning,
        )
        from vector_trading.services.bots.triggers import (
            TriggerInput,
            build_trigger,
            local_text,
            parse_minutes,
        )

        # With the id left out, the second positional is the standard-input marker.
        if schedule_id == "-" and marker is None:
            schedule_id, marker = None, "-"
        store = _ensure_home(env)
        root = store.root
        _require_bot(root, bot_id)
        if schedule_id is not None:
            check_schedule_id(schedule_id)
        elif name is None:
            raise ScheduleInvalid("give the schedule a name or an id", reason="name")
        _check_command_options(
            command,
            marker=marker,
            prompt_file=prompt_file,
            harness=harness,
            model=model,
            reasoning=reasoning,
        )
        prompt = (
            None
            if command is not None
            else cast(str, _prompt(env, root, bot_id, marker, prompt_file, required=True))
        )
        harness_value = check_harness(harness)
        model_value = check_model(model)
        reasoning_value = check_reasoning(reasoning)
        misfire_value = check_misfire(misfire)
        catchup_value = (
            DEFAULT_CATCHUP_MINUTES
            if catchup is None
            else parse_minutes(catchup, minimum=5, maximum=10_080, reason="duration")
        )
        timeout_value = (
            DEFAULT_TIMEOUT_MINUTES
            if timeout is None
            else parse_minutes(timeout, minimum=1, maximum=240, reason="duration")
        )
        trigger = TriggerInput(
            at=at,
            every=every,
            cron=cron,
            tz=tz,
            repeat=repeat,
            time=time,
            days=days,
            month_day=month_day,
        )
        settings = store.settings()
        trigger_object = build_trigger(
            trigger, now=_clock(), default_timezone=str(settings["default_timezone"])
        )
        _gate(
            env,
            "bots schedules add",
            _add_argv(
                bot_id,
                schedule_id,
                trigger=trigger,
                prompt_file=prompt_file,
                on_stdin=marker == "-",
                name=name,
                harness=harness_value,
                model=model_value,
                reasoning=reasoning_value,
                misfire=misfire_value,
                catchup=catchup,
                timeout=timeout,
                paused=paused,
                command=command,
                on=on,
            ),
            trigger_object,
            dry_run=dry_run,
        )
        guard = (
            nullcontext()
            if dry_run
            else authorized(env.settings.home, "bots schedules add", bot_id, "self-or-member")
        )
        with guard:
            detail = store.add(
                bot_id,
                schedule_id,
                prompt=prompt,
                trigger=trigger,
                kind="agent" if command is None else "command",
                command=command,
                on="main" if on is None else on,
                name=name,
                harness=harness_value,
                model=model_value,
                reasoning=reasoning_value,
                misfire=misfire_value,
                catchup_minutes=catchup_value,
                timeout_minutes=timeout_value,
                paused=paused,
                dry_run=dry_run,
            )
        zone = _zone_of(trigger_object, str(settings["default_timezone"]))
        schedule_id = detail["id"]
        if dry_run:
            lines = _next_lines(detail, zone)
            text = f"Dry run: schedule {schedule_id} of {bot_id} would run at:\n" + (
                "\n".join(lines) if lines else "(none)"
            )
        elif paused:
            text = f"Added schedule {schedule_id} to {bot_id} (paused)"
        else:
            next_at = detail["next_run_at"]
            text = (
                f"Added schedule {schedule_id} to {bot_id}; next run "
                f"{local_text(str(next_at), zone)} ({zone})"
            )
        return Result("vt.bots.schedules.add.v1", detail, text)

    # -- edit ---------------------------------------------------------------------------------

    @cmd(schedules_app, "edit", "vt.bots.schedules.edit.v1", group="bots schedules")
    def schedules_edit(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        schedule_id: Annotated[str, typer.Argument(help="Schedule id.")],
        marker: Annotated[
            str | None,
            typer.Argument(help="'-' replaces the prompt from standard input."),
        ] = None,
        prompt_file: Annotated[
            str | None,
            typer.Option("--prompt-file", help="Prompt file below the bot's files/."),
        ] = None,
        name: Annotated[str | None, typer.Option("--name", help="New display name.")] = None,
        at: Annotated[str | None, typer.Option("--at", help="A new one-time trigger.")] = None,
        every: Annotated[
            str | None, typer.Option("--every", help="A new interval trigger.")
        ] = None,
        repeat: _Repeat = None,
        time: _Time = None,
        days: _Days = None,
        month_day: _MonthDay = None,
        cron: Annotated[str | None, typer.Option("--cron", help="A new cron trigger.")] = None,
        tz: Annotated[
            str | None, typer.Option("--tz", help="IANA time zone of --at, --repeat or --cron.")
        ] = None,
        harness: Annotated[str | None, typer.Option("--harness", help="New harness.")] = None,
        clear_harness: Annotated[
            bool, typer.Option("--clear-harness", help="Use the bot's harness.")
        ] = False,
        model: Annotated[str | None, typer.Option("--model", help="New model.")] = None,
        clear_model: Annotated[
            bool, typer.Option("--clear-model", help="Use the harness's model.")
        ] = False,
        reasoning: Annotated[
            str | None, typer.Option("--reasoning", help="New reasoning effort.")
        ] = None,
        clear_reasoning: Annotated[
            bool, typer.Option("--clear-reasoning", help="Use the harness's reasoning effort.")
        ] = False,
        misfire: Annotated[str | None, typer.Option("--misfire", help="run-once or skip.")] = None,
        catchup: Annotated[
            str | None, typer.Option("--catchup", help="New catch-up window.")
        ] = None,
        timeout: Annotated[str | None, typer.Option("--timeout", help="New run timeout.")] = None,
        dry_run: Annotated[
            bool, typer.Option("--dry-run", help="Show the result without saving it.")
        ] = False,
        command: _Command = None,
        on: _On = None,
    ) -> Result:
        """Change a schedule; --command changes the command of a command schedule."""
        from vector_trading.services.bots.authority import authorized
        from vector_trading.services.bots.errors import ScheduleInvalid
        from vector_trading.services.bots.ids import check_schedule_id
        from vector_trading.services.bots.schedule_model import (
            UNSET,
            Unset,
            check_harness,
            check_misfire,
            check_model,
            check_reasoning,
        )
        from vector_trading.services.bots.triggers import TriggerInput, build_trigger, parse_minutes

        store = _store(env)
        root = store.root
        _require_bot(root, bot_id)
        check_schedule_id(schedule_id)
        if harness is not None and clear_harness:
            raise ScheduleInvalid(
                "--harness and --clear-harness cannot be combined", reason="options"
            )
        if model is not None and clear_model:
            raise ScheduleInvalid("--model and --clear-model cannot be combined", reason="options")
        if reasoning is not None and clear_reasoning:
            raise ScheduleInvalid(
                "--reasoning and --clear-reasoning cannot be combined", reason="options"
            )
        _check_command_options(
            command,
            marker=marker,
            prompt_file=prompt_file,
            harness=harness,
            model=model,
            reasoning=reasoning,
            clears=(clear_harness, clear_model, clear_reasoning),
        )
        prompt = _prompt(env, root, bot_id, marker, prompt_file, required=False)
        harness_value = check_harness(harness)
        model_value = check_model(model)
        reasoning_value = check_reasoning(reasoning)
        misfire_value = check_misfire(misfire) if misfire is not None else None
        catchup_value = (
            parse_minutes(catchup, minimum=5, maximum=10_080, reason="duration")
            if catchup is not None
            else None
        )
        timeout_value = (
            parse_minutes(timeout, minimum=1, maximum=240, reason="duration")
            if timeout is not None
            else None
        )
        trigger = TriggerInput(
            at=at,
            every=every,
            cron=cron,
            tz=tz,
            repeat=repeat,
            time=time,
            days=days,
            month_day=month_day,
        )
        trigger_given = trigger != TriggerInput()
        settings = store.settings()
        trigger_object = (
            build_trigger(trigger, now=_clock(), default_timezone=str(settings["default_timezone"]))
            if trigger_given
            else None
        )
        if trigger_object is not None:
            _gate(
                env,
                "bots schedules edit",
                _edit_argv(
                    bot_id,
                    schedule_id,
                    trigger=trigger,
                    prompt_file=prompt_file,
                    on_stdin=marker == "-",
                    name=name,
                    harness=harness_value,
                    model=model_value,
                    reasoning=reasoning_value,
                    misfire=misfire_value,
                    catchup=catchup,
                    timeout=timeout,
                    command=command,
                    on=on,
                ),
                trigger_object,
                dry_run=dry_run,
            )
        harness_arg: str | Unset | None = UNSET if harness is None else harness_value
        model_arg: str | Unset | None = UNSET if model is None else model_value
        reasoning_arg: str | Unset | None = UNSET if reasoning is None else reasoning_value
        guard = (
            nullcontext()
            if dry_run
            else authorized(env.settings.home, "bots schedules edit", bot_id, "self-or-member")
        )
        with guard:
            detail = store.edit(
                bot_id,
                schedule_id,
                prompt=prompt,
                name=name,
                trigger=trigger if trigger_given else None,
                harness=harness_arg,
                model=model_arg,
                reasoning=reasoning_arg,
                clear_harness=clear_harness,
                clear_model=clear_model,
                clear_reasoning=clear_reasoning,
                misfire=misfire_value,
                catchup_minutes=catchup_value,
                timeout_minutes=timeout_value,
                command=command,
                on=on,
                dry_run=dry_run,
            )
        if dry_run:
            zone = _zone_of(detail["trigger"], str(settings["default_timezone"]))
            lines = _next_lines(detail, zone)
            text = f"Dry run: schedule {schedule_id} of {bot_id} would run at:\n" + (
                "\n".join(lines) if lines else "(none)"
            )
        else:
            text = f"Saved schedule {schedule_id} of {bot_id}"
        return Result("vt.bots.schedules.edit.v1", detail, text)

    # -- pause and resume ---------------------------------------------------------------------

    @cmd(schedules_app, "pause", "vt.bots.schedules.state.v1", group="bots schedules")
    def schedules_pause(
        env: Env,
        bot_id: Annotated[str | None, typer.Argument(help="Bot id.")] = None,
        schedule_id: Annotated[str | None, typer.Argument(help="Schedule id.")] = None,
        all_schedules: Annotated[
            bool, typer.Option("--all", help="Pause every schedule of the home.")
        ] = False,
    ) -> Result:
        """Pause one schedule, or every schedule."""
        from vector_trading.services.bots.authority import authorized
        from vector_trading.services.bots.errors import ScheduleInvalid

        if all_schedules:
            if bot_id is not None or schedule_id is not None:
                raise ScheduleInvalid("--all takes no bot or schedule id", reason="options")
            store = _store(env)
            settings = store.set_settings(enabled=False, command="bots schedules pause")
            data: dict[str, Any] = {
                "scope": "all",
                "schedule": None,
                "scheduler_enabled": bool(settings["enabled"]),
            }
            return Result("vt.bots.schedules.state.v1", data, "Paused all schedules")
        if bot_id is None or schedule_id is None:
            raise ScheduleInvalid("give a bot and a schedule id, or --all", reason="options")
        store = _store(env)
        with authorized(env.settings.home, "bots schedules pause", bot_id, "self-or-member"):
            detail = store.pause(bot_id, schedule_id)
        settings = store.settings()
        data = {
            "scope": "one",
            "schedule": detail,
            "scheduler_enabled": bool(settings["enabled"]),
        }
        return Result(
            "vt.bots.schedules.state.v1", data, f"Paused schedule {schedule_id} of {bot_id}"
        )

    @cmd(schedules_app, "resume", "vt.bots.schedules.state.v1", group="bots schedules")
    def schedules_resume(
        env: Env,
        bot_id: Annotated[str | None, typer.Argument(help="Bot id.")] = None,
        schedule_id: Annotated[str | None, typer.Argument(help="Schedule id.")] = None,
        all_schedules: Annotated[
            bool, typer.Option("--all", help="Resume every schedule of the home.")
        ] = False,
    ) -> Result:
        """Resume one schedule, or every schedule."""
        from vector_trading.services.bots.authority import authorized
        from vector_trading.services.bots.errors import ScheduleInvalid
        from vector_trading.services.bots.triggers import local_text

        if all_schedules:
            if bot_id is not None or schedule_id is not None:
                raise ScheduleInvalid("--all takes no bot or schedule id", reason="options")
            store = _store(env)
            settings = store.set_settings(enabled=True, command="bots schedules resume")
            data: dict[str, Any] = {
                "scope": "all",
                "schedule": None,
                "scheduler_enabled": bool(settings["enabled"]),
            }
            return Result("vt.bots.schedules.state.v1", data, "Resumed all schedules")
        if bot_id is None or schedule_id is None:
            raise ScheduleInvalid("give a bot and a schedule id, or --all", reason="options")
        store = _store(env)
        with authorized(env.settings.home, "bots schedules resume", bot_id, "self-or-member"):
            detail = store.resume(bot_id, schedule_id)
        settings = store.settings()
        zone = _zone_of(detail["trigger"], str(settings["default_timezone"]))
        next_at = detail["next_run_at"]
        text = (
            f"Resumed schedule {schedule_id} of {bot_id}; next run "
            f"{local_text(str(next_at), zone)} ({zone})"
        )
        data = {
            "scope": "one",
            "schedule": detail,
            "scheduler_enabled": bool(settings["enabled"]),
        }
        return Result("vt.bots.schedules.state.v1", data, text)

    # -- delete -------------------------------------------------------------------------------

    @cmd(schedules_app, "delete", "vt.bots.schedules.delete.v1", group="bots schedules")
    def schedules_delete(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        schedule_id: Annotated[str, typer.Argument(help="Schedule id.")],
    ) -> Result:
        """Delete one schedule; its run history stays."""
        from vector_trading.services.bots.authority import authorized

        store = _store(env)
        with authorized(env.settings.home, "bots schedules delete", bot_id, "self-or-member"):
            outcome = store.delete(bot_id, schedule_id)
        return Result(
            "vt.bots.schedules.delete.v1",
            outcome,
            f"Deleted schedule {schedule_id} of {bot_id}",
        )

    # -- preview ------------------------------------------------------------------------------

    @cmd(schedules_app, "preview", "vt.bots.schedules.preview.v1", group="bots schedules")
    def schedules_preview(
        env: Env,
        at: Annotated[
            str | None, typer.Option("--at", help="One time, YYYY-MM-DD HH:MM[(:SS|Z|+HH:MM)].")
        ] = None,
        every: Annotated[
            str | None, typer.Option("--every", help="Interval such as 30m, 2h or 1d.")
        ] = None,
        repeat: _Repeat = None,
        time: _Time = None,
        days: _Days = None,
        month_day: _MonthDay = None,
        cron: Annotated[
            str | None, typer.Option("--cron", help="Five-field cron expression.")
        ] = None,
        tz: Annotated[
            str | None, typer.Option("--tz", help="IANA time zone of --at, --repeat or --cron.")
        ] = None,
        count: Annotated[
            str | None, typer.Option("--count", help="Number of fire times, default 5.")
        ] = None,
    ) -> Result:
        """Preview the fire times of a trigger without saving anything."""
        from vector_trading.services.bots.triggers import (
            TriggerInput,
            build_trigger,
            fires_per_day,
            local_text,
            next_runs,
            parse_count,
            trigger_text,
        )

        store = _store(env)
        settings = store.settings()
        chosen = 5 if count is None else parse_count(count)
        trigger = TriggerInput(
            at=at,
            every=every,
            cron=cron,
            tz=tz,
            repeat=repeat,
            time=time,
            days=days,
            month_day=month_day,
        )
        now = _clock()
        trigger_object = build_trigger(
            trigger, now=now, default_timezone=str(settings["default_timezone"])
        )
        zone = _zone_of(trigger_object, str(settings["default_timezone"]))
        times = next_runs(trigger_object, now, chosen)
        data = {
            "trigger": trigger_object,
            "trigger_text": trigger_text(trigger_object),
            "fires_per_day": fires_per_day(trigger_object),
            "next_runs": times,
        }
        lines = [f"{local_text(moment, zone)} ({zone})" for moment in times]
        text = "\n".join([trigger_text(trigger_object), *lines])
        return Result("vt.bots.schedules.preview.v1", data, text)

    # -- status -------------------------------------------------------------------------------

    @cmd(schedules_app, "status", "vt.bots.schedules.status.v1", group="bots schedules")
    def schedules_status(env: Env) -> Result:
        """Show the scheduler, its heartbeat and the schedules of the home."""
        from vector_trading.services.bots._lock import is_locked
        from vector_trading.services.bots.paths import lock_path

        store = _store(env)
        root = store.root
        settings = store.settings()
        running = is_locked(lock_path(root, "scheduler"))
        holder = _holder(root) if running else None
        items = store.list()
        counts = {
            "schedules": len(items),
            "active": sum(1 for item in items if item["status"] == "active"),
            "paused": sum(1 for item in items if item["status"] == "paused"),
            "done": sum(1 for item in items if item["status"] == "done"),
        }
        active_runs = _active_runs(root)
        data = {
            "enabled": bool(settings["enabled"]),
            "running": running,
            "holder": holder,
            "max_concurrent_runs": settings["max_concurrent_runs"],
            "default_timezone": settings["default_timezone"],
            "active_runs": active_runs,
            "counts": counts,
        }
        pairs: list[tuple[str, Any]] = [("enabled", data["enabled"]), ("running", running)]
        if holder is not None:
            pairs.extend(
                [
                    ("pid", holder["pid"]),
                    ("host", holder["host"]),
                    ("started_at", holder["started_at"]),
                    ("heartbeat_at", holder["heartbeat_at"]),
                    ("version", holder["version"]),
                ]
            )
        pairs.extend(
            [
                ("max concurrent runs", settings["max_concurrent_runs"]),
                ("default time zone", settings["default_timezone"]),
                ("active runs", len(active_runs)),
                ("schedules", counts["schedules"]),
                ("active", counts["active"]),
                ("paused", counts["paused"]),
                ("done", counts["done"]),
            ]
        )
        return Result("vt.bots.schedules.status.v1", data, render.record(pairs))

    # -- config -------------------------------------------------------------------------------

    @cmd(schedules_app, "config", "vt.bots.schedules.config.v1", group="bots schedules")
    def schedules_config(
        env: Env,
        max_concurrent: Annotated[
            str | None, typer.Option("--max-concurrent", help="Concurrent runs, 1 to 4.")
        ] = None,
        timezone: Annotated[
            str | None, typer.Option("--timezone", help="Default IANA time zone.")
        ] = None,
    ) -> Result:
        """Show or change the scheduler settings of the home."""
        store = _store(env)
        maximum = None if max_concurrent is None else _parse_limit(max_concurrent)
        settings = store.set_settings(
            max_concurrent_runs=maximum,
            default_timezone=timezone,
        )
        return Result("vt.bots.schedules.config.v1", settings, _settings_text(settings))
