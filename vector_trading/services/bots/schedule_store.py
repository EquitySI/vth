"""The schedule store: one home's schedule files, run history and settings (Spec 32 sections 7, 8.6
and 10.3).

Every write happens under the bots lock and uses an atomic write; run lines are appended under the
same lock. Reads take no lock. The store performs no authorization: the CLI resolves the caller's
role and calls it (Spec 32 section 10).
"""

from __future__ import annotations

import builtins
import contextlib
import copy
import json
import os
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import (
    BotInvalid,
    BotNotFound,
    DepartmentNotFound,
    ScheduleExists,
    ScheduleInvalid,
    ScheduleLimit,
    ScheduleNotFound,
)
from vector_trading.services.bots.ids import (
    check_bot_id,
    check_schedule_id,
    default_name,
    id_from_name,
)
from vector_trading.services.bots.model import load_bot
from vector_trading.services.bots.paths import (
    bots_root,
    list_bot_ids,
    runs_file,
    schedule_file,
    schedules_root,
    settings_file,
)
from vector_trading.services.bots.schedule_model import (
    DEFAULT_CATCHUP_MINUTES,
    DEFAULT_TIMEOUT_MINUTES,
    KEEP_RUN_LINES,
    MAX_RUN_LINES,
    MAX_SCHEDULES_PER_BOT,
    MAX_SCHEDULES_TOTAL,
    ON_MAIN,
    RUN_STATUSES,
    STATUSES,
    UNSET,
    Unset,
    check_catchup_minutes,
    check_command,
    check_harness,
    check_kind,
    check_misfire,
    check_model,
    check_name,
    check_prompt,
    check_reasoning,
    check_timeout_minutes,
    check_timezone,
    default_settings,
    dump_run_record,
    dump_schedules_file,
    dump_settings_file,
    empty_state,
    load_schedules_file,
    load_settings_file,
    merge_run_lines,
    schedule_detail,
    schedule_info,
    status_of,
    validate_run_record,
    validate_state_update,
)
from vector_trading.services.bots.triggers import (
    TriggerInput,
    build_trigger,
    local_text,
    next_runs,
    trigger_text,
)

_TIMESTAMP_FORMAT: Final = "%Y-%m-%dT%H:%M:%SZ"

#: The runs a ScheduleInfo lists (Spec 32 section 10.3).
_RECENT_RUNS: Final = 8
_RECENT_FIELDS: Final = ("run_id", "status", "started_at", "finished_at")

#: The windows of the runs board and its bounds (Spec 32 section 10.15).
_BOARD_RANGES: Final = {"24h": timedelta(hours=24), "7d": timedelta(days=7)}
MAX_BOARD_RUNS: Final = 1_000
_MAX_UPCOMING: Final = 100


def _format_utc(value: datetime) -> str:
    return value.astimezone(UTC).strftime(_TIMESTAMP_FORMAT)


def _parse_utc(text: str) -> datetime:
    return datetime.strptime(text, _TIMESTAMP_FORMAT).replace(tzinfo=UTC)


def _minute(value: datetime) -> datetime:
    return value.astimezone(UTC).replace(second=0, microsecond=0)


def _started_order(run: Mapping[str, Any]) -> tuple[str, str]:
    return (run.get("started_at") or "", run.get("run_id") or "")


def _ensure_dir(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            path.chmod(0o700)


class ScheduleStore:
    """The schedules of one home: reads, mutations, settings and run records."""

    def __init__(
        self,
        home: Path,
        clock: Callable[[], datetime],
        *,
        departments: Departments | None = None,
        actor: str = "user",
        origin: str = "local",
    ) -> None:
        self.home = home
        self.root = bots_root(home)
        self._clock = clock
        self._departments = (
            departments if departments is not None else Departments(self.root, clock)
        )
        self.actor = actor
        self.origin = origin
        self.audit = BotAudit(self.root, clock)

    # -- helpers -------------------------------------------------------------------------------

    def _now(self) -> datetime:
        return self._clock().astimezone(UTC)

    def _now_ts(self) -> str:
        return _format_utc(self._now())

    def _require_bot(self, bot_id: str) -> None:
        check_bot_id(bot_id, creating=False)
        directory = self.root / bot_id
        if not directory.is_dir() or not (directory / "bot.json").is_file():
            raise BotNotFound(f"bot '{bot_id}' not found")

    def _bot_enabled(self, bot_id: str) -> bool:
        return load_bot(self.root / bot_id).enabled

    def _audit(self, command: str, target: str | None) -> None:
        self.audit.write(
            kind="mutation",
            actor=self.actor,
            origin=self.origin,
            command=command,
            target=target,
            ok=True,
            code=None,
            exit=None,
            duration_ms=0,
        )

    def _read_schedules(self, bot_id: str) -> builtins.list[dict[str, Any]]:
        path = schedule_file(self.root, bot_id)
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise ScheduleInvalid(
                f"the schedules of bot '{bot_id}' cannot be read: {exc.strerror}",
                reason="file",
            ) from exc
        return load_schedules_file(raw, bot_id=bot_id)

    def _write_schedules(self, bot_id: str, schedules: Sequence[Mapping[str, Any]]) -> None:
        path = schedule_file(self.root, bot_id)
        _ensure_dir(schedules_root(self.root))
        _ensure_dir(path.parent)
        atomic_write(path, dump_schedules_file(bot_id, schedules))

    @staticmethod
    def _find_index(schedules: Sequence[Mapping[str, Any]], schedule_id: str) -> int | None:
        for index, schedule in enumerate(schedules):
            if schedule["id"] == schedule_id:
                return index
        return None

    def _require_schedule(
        self, schedules: Sequence[Mapping[str, Any]], bot_id: str, schedule_id: str
    ) -> int:
        index = self._find_index(schedules, schedule_id)
        if index is None:
            raise ScheduleNotFound(schedule_id, bot_id)
        return index

    def _total_schedules(self) -> int:
        total = 0
        for bot_id in list_bot_ids(self.root):
            try:
                total += len(self._read_schedules(bot_id))
            except ScheduleInvalid:
                continue
        return total

    def _detail_of(
        self, bot_id: str, schedule: Mapping[str, Any], *, saved: bool | None = None
    ) -> dict[str, Any]:
        settings = self.settings()
        status = status_of(
            schedule,
            bot_enabled=self._bot_enabled(bot_id),
            scheduler_enabled=settings["enabled"],
        )
        detail = schedule_detail(
            bot_id,
            schedule,
            status=status,
            now=self._now(),
            recent_runs=self._recent_runs(bot_id).get(schedule["id"], []),
        )
        if saved is not None:
            detail["saved"] = saved
        return detail

    def _recent_runs(self, bot_id: str) -> dict[str, builtins.list[dict[str, Any]]]:
        """Per schedule id, its newest runs, oldest first, skipped ones included."""
        by_schedule: dict[str, builtins.list[dict[str, Any]]] = {}
        merged = merge_run_lines(self._run_lines(runs_file(self.root, bot_id)))
        for run in sorted(merged, key=_started_order):
            by_schedule.setdefault(str(run["schedule_id"]), []).append(
                {key: run[key] for key in _RECENT_FIELDS}
            )
        return {key: runs[-_RECENT_RUNS:] for key, runs in by_schedule.items()}

    def _ordered_bot_ids(self) -> builtins.list[str]:
        existing = list_bot_ids(self.root)
        try:
            loaded = self._departments.load()
        except BotInvalid:
            return existing
        ordered: builtins.list[str] = []
        for bot_id in existing:
            if bot_id == "father":
                ordered.append(bot_id)
                break
        for department in loaded.departments:
            for member in department.members:
                if member in existing and member not in ordered:
                    ordered.append(member)
        ordered.extend(bot_id for bot_id in existing if bot_id not in ordered)
        return ordered

    # -- settings ------------------------------------------------------------------------------

    def settings(self) -> dict[str, Any]:
        """The settings of this home, or the defaults when ``settings.json`` is missing."""
        path = settings_file(self.root)
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return default_settings()
        except OSError as exc:
            raise ScheduleInvalid(
                f"the settings file cannot be read: {exc.strerror}", reason="file"
            ) from exc
        return load_settings_file(raw)

    def set_settings(
        self,
        *,
        enabled: bool | None = None,
        max_concurrent_runs: int | None = None,
        default_timezone: str | None = None,
        command: str = "bots schedules config",
    ) -> dict[str, Any]:
        """Change the settings and write an audit line; no option returns the current settings."""
        if enabled is None and max_concurrent_runs is None and default_timezone is None:
            return self.settings()
        if enabled is not None and not isinstance(enabled, bool):
            raise ScheduleInvalid("enabled must be true or false", reason="options")
        if max_concurrent_runs is not None and (
            not isinstance(max_concurrent_runs, int)
            or isinstance(max_concurrent_runs, bool)
            or not 1 <= max_concurrent_runs <= 4
        ):
            raise ScheduleInvalid(
                "the maximum number of concurrent runs must be 1 to 4", reason="limit"
            )
        if default_timezone is not None:
            check_timezone(default_timezone)
        with bots_lock(self.root):
            current = self.settings()
            if enabled is not None:
                current["enabled"] = enabled
            if max_concurrent_runs is not None:
                current["max_concurrent_runs"] = max_concurrent_runs
            if default_timezone is not None:
                current["default_timezone"] = default_timezone
            current["updated_at"] = self._now_ts()
            path = settings_file(self.root)
            _ensure_dir(path.parent)
            atomic_write(path, dump_settings_file(current))
            self._audit(command, None)
        return current

    # -- reads ---------------------------------------------------------------------------------

    def list(
        self,
        *,
        bot_id: str | None = None,
        department: str | None = None,
        status: str | None = None,
    ) -> builtins.list[dict[str, Any]]:
        """The ScheduleInfo items of section 10.4, ordered by bot then schedule id."""
        if bot_id is not None and department is not None:
            raise ScheduleInvalid("a bot and a department cannot be combined", reason="options")
        chosen = "all" if status is None else status
        if chosen not in STATUSES:
            raise ScheduleInvalid(f"unknown status '{chosen}'", reason="status")
        if department is not None and not self._departments.exists(department):
            raise DepartmentNotFound(f"department '{department}' not found")
        if bot_id is not None:
            self._require_bot(bot_id)
        members: set[str] | None = None
        if department is not None:
            members = set(self._departments.get(department).members)
        settings = self.settings()
        items: builtins.list[dict[str, Any]] = []
        for candidate in self._ordered_bot_ids():
            if bot_id is not None and candidate != bot_id:
                continue
            if members is not None and candidate not in members:
                continue
            try:
                bot_enabled = self._bot_enabled(candidate)
            except (BotInvalid, BotNotFound):
                continue
            recent = self._recent_runs(candidate)
            for schedule in sorted(self._read_schedules(candidate), key=lambda item: item["id"]):
                schedule_status = status_of(
                    schedule,
                    bot_enabled=bot_enabled,
                    scheduler_enabled=settings["enabled"],
                )
                if chosen != "all" and schedule_status != chosen:
                    continue
                items.append(
                    schedule_info(
                        candidate,
                        schedule,
                        status=schedule_status,
                        recent_runs=recent.get(schedule["id"], []),
                    )
                )
        return items

    def board(
        self,
        *,
        range_name: str = "24h",
        bot_id: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """The RunsBoard of section 10.15: it reads, takes no lock and changes nothing."""
        span = _BOARD_RANGES.get(range_name)
        if span is None:
            raise ScheduleInvalid(f"unknown range '{range_name}': use 24h or 7d", reason="range")
        if status is not None and status not in RUN_STATUSES:
            raise ScheduleInvalid(f"unknown run status '{status}'", reason="status")
        if bot_id is not None:
            self._require_bot(bot_id)
        now = self._now().replace(microsecond=0)
        first = _format_utc(now - span)
        last = _format_utc(now + span / 4)
        scheduler_enabled = self.settings()["enabled"]
        schedules: builtins.list[dict[str, Any]] = []
        runs: builtins.list[dict[str, Any]] = []
        upcoming: builtins.list[dict[str, str]] = []
        for candidate in self._ordered_bot_ids() if bot_id is None else [bot_id]:
            try:
                bot = load_bot(self.root / candidate)
            except (BotInvalid, BotNotFound):
                continue
            names: dict[str, str] = {}
            for schedule in sorted(self._read_schedules(candidate), key=lambda item: item["id"]):
                names[schedule["id"]] = schedule["name"]
                schedule_status = status_of(
                    schedule, bot_enabled=bot.enabled, scheduler_enabled=scheduler_enabled
                )
                schedules.append(
                    {
                        "bot_id": candidate,
                        "bot_name": bot.name,
                        "id": schedule["id"],
                        "name": schedule["name"],
                        "status": schedule_status,
                        "trigger_text": trigger_text(schedule["trigger"]),
                        "next_run_at": schedule["state"]["next_run_at"],
                    }
                )
                if schedule_status != "active":
                    continue
                upcoming.extend(
                    {"bot_id": candidate, "schedule_id": schedule["id"], "due_at": due_at}
                    for due_at in next_runs(schedule["trigger"], now, _MAX_UPCOMING)
                    if due_at <= last
                )
            for run in merge_run_lines(self._run_lines(runs_file(self.root, candidate))):
                if (run["started_at"] or "") < first or status not in (None, run["status"]):
                    continue
                schedule_name = names.get(run["schedule_id"], run["schedule_id"])
                runs.append({**run, "bot_name": bot.name, "schedule_name": schedule_name})
        runs.sort(key=_started_order, reverse=True)
        upcoming.sort(key=lambda item: (item["due_at"], item["bot_id"], item["schedule_id"]))
        return {
            "range": range_name,
            "from": first,
            "to": last,
            "now": _format_utc(now),
            "schedules": schedules,
            "runs": runs[:MAX_BOARD_RUNS],
            "upcoming": upcoming,
            "more": len(runs) > MAX_BOARD_RUNS,
        }

    def get(self, bot_id: str, schedule_id: str) -> dict[str, Any]:
        """One schedule object as stored, or :class:`ScheduleNotFound`."""
        check_schedule_id(schedule_id)
        self._require_bot(bot_id)
        schedules = self._read_schedules(bot_id)
        index = self._require_schedule(schedules, bot_id, schedule_id)
        return copy.deepcopy(schedules[index])

    def detail(self, bot_id: str, schedule_id: str) -> dict[str, Any]:
        """ScheduleDetail of one schedule (section 10.3)."""
        check_schedule_id(schedule_id)
        self._require_bot(bot_id)
        schedules = self._read_schedules(bot_id)
        index = self._require_schedule(schedules, bot_id, schedule_id)
        return self._detail_of(bot_id, schedules[index])

    # -- mutations -----------------------------------------------------------------------------

    def _check_kind_options(
        self,
        bot_id: str,
        kind: str,
        *,
        prompt: str | None,
        command: str | None,
        harness: str | None,
        model: str | None,
        reasoning: str | None,
    ) -> tuple[str, str | None, str | None]:
        """The checked ``kind``, prompt and command of a new schedule (section 7.2)."""
        chosen = check_kind(kind)
        if chosen == "agent":
            if command is not None:
                raise ScheduleInvalid(
                    "an agent schedule runs a prompt, not a command", reason="kind"
                )
            if prompt is None:
                raise ScheduleInvalid("an agent schedule needs a prompt", reason="prompt")
            return chosen, check_prompt(prompt), None
        if prompt is not None or harness is not None or model is not None or reasoning is not None:
            raise ScheduleInvalid(
                "a command schedule takes no prompt, harness, model or reasoning", reason="kind"
            )
        if command is None:
            raise ScheduleInvalid("a command schedule needs a registered command", reason="command")
        name = check_command(command)
        from vector_trading.services.bots.commands import CommandRegistry

        CommandRegistry(self.home, self._clock).get(bot_id, name)
        return chosen, None, name

    def _check_on(self, bot_id: str, kind: str, command: str | None, on: str) -> str:
        """Where a schedule runs (section 7.2): ``main``, or the node id of the worker ``on``
        names. Only a command that may leave the main is placed on a worker, and ``auto`` is not a
        place: a schedule never moves."""
        if on == ON_MAIN:
            return ON_MAIN
        if kind != "command" or command is None:
            raise ScheduleInvalid("only a command schedule runs on a worker", reason="on")
        if on == "auto":
            raise ScheduleInvalid(
                "a schedule names its worker; it does not run on 'auto'", reason="on"
            )
        from vector_trading.errors import ConfigError
        from vector_trading.services.bots.commands import CommandRegistry
        from vector_trading.services.dispatch import command_spec, placement
        from vector_trading.services.remote.nodes import node_store

        record = CommandRegistry(self.home, self._clock).get(bot_id, command)
        why = command_spec.stays_on_main(record)
        if why is not None:
            raise ScheduleInvalid(why, reason="on")
        try:
            node = placement.find(node_store(self.home).list_nodes(), on)
        except ConfigError as exc:
            raise ScheduleInvalid(str(exc), reason="on") from None
        if node["revoked"]:
            raise ScheduleInvalid(f"worker {node['id']} is revoked", reason="on")
        return str(node["id"])

    def add(
        self,
        bot_id: str,
        schedule_id: str | None,
        *,
        prompt: str | None = None,
        trigger: TriggerInput,
        kind: str = "agent",
        command: str | None = None,
        on: str = ON_MAIN,
        name: str | None = None,
        harness: str | None = None,
        model: str | None = None,
        reasoning: str | None = None,
        misfire: str = "run-once",
        catchup_minutes: int = DEFAULT_CATCHUP_MINUTES,
        timeout_minutes: int = DEFAULT_TIMEOUT_MINUTES,
        paused: bool = False,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Create one schedule and return its ScheduleDetail plus ``saved`` (section 10.6).

        Without ``schedule_id`` the id is made from ``name``, under the lock of the write
        (section 5.9). An agent schedule takes ``prompt``; a command schedule (``kind`` command)
        takes the name of a command registered for the bot and no prompt or harness options, and
        ``on``: ``main`` or the name or node id of the worker it runs on.
        """
        self._require_bot(bot_id)
        if schedule_id is not None:
            check_schedule_id(schedule_id)
            display_name = default_name(schedule_id) if name is None else check_name(name)
        elif name is None:
            raise ScheduleInvalid("give the schedule a name or an id", reason="name")
        else:
            display_name = check_name(name)
        kind_value, prompt_text, command_name = self._check_kind_options(
            bot_id,
            kind,
            prompt=prompt,
            command=command,
            harness=harness,
            model=model,
            reasoning=reasoning,
        )
        on_value = self._check_on(bot_id, kind_value, command_name, on)
        harness_value = check_harness(harness)
        model_value = check_model(model)
        reasoning_value = check_reasoning(reasoning)
        misfire_value = check_misfire(misfire)
        catchup = check_catchup_minutes(catchup_minutes)
        timeout = check_timeout_minutes(timeout_minutes)
        if dry_run:
            settings = self.settings()
            now = self._now()
            if schedule_id is None:
                schedule_id = self._free_id(display_name, self._read_schedules(bot_id))
            record = self._new_record(
                schedule_id,
                name=display_name,
                kind=kind_value,
                prompt=prompt_text,
                command=command_name,
                on=on_value,
                trigger=build_trigger(
                    trigger, now=now, default_timezone=settings["default_timezone"]
                ),
                harness=harness_value,
                model=model_value,
                reasoning=reasoning_value,
                misfire=misfire_value,
                catchup_minutes=catchup,
                timeout_minutes=timeout,
                paused=paused,
                now=now,
            )
            return self._detail_of(bot_id, record, saved=False)
        with bots_lock(self.root):
            self._require_bot(bot_id)
            schedules = self._read_schedules(bot_id)
            if schedule_id is None:
                schedule_id = self._free_id(display_name, schedules)
            elif self._find_index(schedules, schedule_id) is not None:
                raise ScheduleExists(schedule_id, bot_id)
            if len(schedules) >= MAX_SCHEDULES_PER_BOT:
                raise ScheduleLimit(
                    f"bot '{bot_id}' already has {MAX_SCHEDULES_PER_BOT} schedules",
                    {"limit": "per-bot"},
                )
            if self._total_schedules() >= MAX_SCHEDULES_TOTAL:
                raise ScheduleLimit(
                    f"the home already has {MAX_SCHEDULES_TOTAL} schedules",
                    {"limit": "total"},
                )
            settings = self.settings()
            now = self._now()
            record = self._new_record(
                schedule_id,
                name=display_name,
                kind=kind_value,
                prompt=prompt_text,
                command=command_name,
                on=on_value,
                trigger=build_trigger(
                    trigger, now=now, default_timezone=settings["default_timezone"]
                ),
                harness=harness_value,
                model=model_value,
                reasoning=reasoning_value,
                misfire=misfire_value,
                catchup_minutes=catchup,
                timeout_minutes=timeout,
                paused=paused,
                now=now,
            )
            schedules.append(record)
            self._write_schedules(bot_id, schedules)
            self._audit("bots schedules add", bot_id)
        return self._detail_of(bot_id, record, saved=True)

    @staticmethod
    def _free_id(name: str, schedules: Sequence[Mapping[str, Any]]) -> str:
        """The id made from ``name`` among the schedules of one bot (D-130)."""
        return id_from_name(name, {schedule["id"] for schedule in schedules})

    def _new_record(
        self,
        schedule_id: str,
        *,
        name: str,
        kind: str,
        prompt: str | None,
        command: str | None,
        on: str,
        trigger: Mapping[str, Any],
        harness: str | None,
        model: str | None,
        reasoning: str | None,
        misfire: str,
        catchup_minutes: int,
        timeout_minutes: int,
        paused: bool,
        now: datetime,
    ) -> dict[str, Any]:
        state = empty_state()
        if not paused:
            state["next_run_at"] = next_runs(trigger, now, 1)[0]
        stamp = _format_utc(now)
        return {
            "id": schedule_id,
            "name": name,
            "kind": kind,
            "prompt": prompt,
            "command": command,
            "on": on,
            "trigger": dict(trigger),
            "enabled": not paused,
            "harness": harness,
            "model": model,
            "reasoning": reasoning,
            "misfire": misfire,
            "catchup_minutes": catchup_minutes,
            "timeout_minutes": timeout_minutes,
            "created_at": stamp,
            "updated_at": stamp,
            "created_by": self.actor,
            "state": state,
        }

    def edit(
        self,
        bot_id: str,
        schedule_id: str,
        *,
        prompt: str | None = None,
        name: str | None = None,
        trigger: TriggerInput | None = None,
        harness: str | Unset | None = UNSET,
        model: str | Unset | None = UNSET,
        reasoning: str | Unset | None = UNSET,
        clear_harness: bool = False,
        clear_model: bool = False,
        clear_reasoning: bool = False,
        misfire: str | None = None,
        catchup_minutes: int | None = None,
        timeout_minutes: int | None = None,
        command: str | None = None,
        on: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Change one schedule and return its ScheduleDetail plus ``saved`` (section 10.7).

        ``command`` changes the command of a command schedule and ``on`` where it runs (the two are
        checked together: a command that uses secrets stays on the main); a prompt or harness
        option of a command schedule, and a command of an agent schedule, are refused with reason
        ``kind``.
        """
        self._require_bot(bot_id)
        check_schedule_id(schedule_id)
        if harness is not UNSET and clear_harness:
            raise ScheduleInvalid(
                "--harness and --clear-harness cannot be combined", reason="options"
            )
        if model is not UNSET and clear_model:
            raise ScheduleInvalid("--model and --clear-model cannot be combined", reason="options")
        if reasoning is not UNSET and clear_reasoning:
            raise ScheduleInvalid(
                "--reasoning and --clear-reasoning cannot be combined", reason="options"
            )
        if not (
            prompt is not None
            or name is not None
            or trigger is not None
            or harness is not UNSET
            or model is not UNSET
            or reasoning is not UNSET
            or clear_harness
            or clear_model
            or clear_reasoning
            or misfire is not None
            or catchup_minutes is not None
            or timeout_minutes is not None
            or command is not None
            or on is not None
        ):
            raise ScheduleInvalid("give at least one change", reason="nothing")
        if command is not None:
            command = check_command(command)
            from vector_trading.services.bots.commands import CommandRegistry

            CommandRegistry(self.home, self._clock).get(bot_id, command)
        if dry_run:
            schedules = self._read_schedules(bot_id)
            index = self._require_schedule(schedules, bot_id, schedule_id)
            settings = self.settings()
            updated = self._apply_edit(
                bot_id,
                schedules[index],
                now=self._now(),
                default_timezone=settings["default_timezone"],
                prompt=prompt,
                name=name,
                trigger=trigger,
                harness=harness,
                model=model,
                reasoning=reasoning,
                clear_harness=clear_harness,
                clear_model=clear_model,
                clear_reasoning=clear_reasoning,
                misfire=misfire,
                catchup_minutes=catchup_minutes,
                timeout_minutes=timeout_minutes,
                command=command,
                on=on,
            )
            return self._detail_of(bot_id, updated, saved=False)
        with bots_lock(self.root):
            self._require_bot(bot_id)
            schedules = self._read_schedules(bot_id)
            index = self._require_schedule(schedules, bot_id, schedule_id)
            settings = self.settings()
            updated = self._apply_edit(
                bot_id,
                schedules[index],
                now=self._now(),
                default_timezone=settings["default_timezone"],
                prompt=prompt,
                name=name,
                trigger=trigger,
                harness=harness,
                model=model,
                reasoning=reasoning,
                clear_harness=clear_harness,
                clear_model=clear_model,
                clear_reasoning=clear_reasoning,
                misfire=misfire,
                catchup_minutes=catchup_minutes,
                timeout_minutes=timeout_minutes,
                command=command,
                on=on,
            )
            schedules[index] = updated
            self._write_schedules(bot_id, schedules)
            self._audit("bots schedules edit", bot_id)
        return self._detail_of(bot_id, updated, saved=True)

    def _apply_edit(
        self,
        bot_id: str,
        schedule: dict[str, Any],
        *,
        now: datetime,
        default_timezone: str,
        prompt: str | None,
        name: str | None,
        trigger: TriggerInput | None,
        harness: str | Unset | None,
        model: str | Unset | None,
        reasoning: str | Unset | None,
        clear_harness: bool,
        clear_model: bool,
        clear_reasoning: bool,
        misfire: str | None,
        catchup_minutes: int | None,
        timeout_minutes: int | None,
        command: str | None = None,
        on: str | None = None,
    ) -> dict[str, Any]:
        updated = copy.deepcopy(schedule)
        if updated["kind"] == "command":
            if (
                prompt is not None
                or harness not in (UNSET, None)
                or model not in (UNSET, None)
                or reasoning not in (UNSET, None)
            ):
                raise ScheduleInvalid(
                    "a command schedule takes no prompt, harness, model or reasoning",
                    reason="kind",
                )
            if command is not None:
                updated["command"] = command
        elif command is not None:
            raise ScheduleInvalid("an agent schedule runs a prompt, not a command", reason="kind")
        if on is not None or (command is not None and updated["on"] != ON_MAIN):
            updated["on"] = self._check_on(
                bot_id, updated["kind"], updated["command"], updated["on"] if on is None else on
            )
        if prompt is not None:
            updated["prompt"] = check_prompt(prompt)
        if name is not None:
            updated["name"] = check_name(name)
        if clear_harness:
            updated["harness"] = None
        elif harness is not UNSET:
            updated["harness"] = check_harness(harness)
        if clear_model:
            updated["model"] = None
        elif model is not UNSET:
            updated["model"] = check_model(model)
        if clear_reasoning:
            updated["reasoning"] = None
        elif reasoning is not UNSET:
            updated["reasoning"] = check_reasoning(reasoning)
        if misfire is not None:
            updated["misfire"] = check_misfire(misfire)
        if catchup_minutes is not None:
            updated["catchup_minutes"] = check_catchup_minutes(catchup_minutes)
        if timeout_minutes is not None:
            updated["timeout_minutes"] = check_timeout_minutes(timeout_minutes)
        if trigger is not None:
            updated["trigger"] = build_trigger(trigger, now=now, default_timezone=default_timezone)
            updated["state"]["done"] = False
            updated["state"]["next_run_at"] = (
                next_runs(updated["trigger"], now, 1)[0] if updated["enabled"] else None
            )
        updated["updated_at"] = _format_utc(now)
        return updated

    def pause(self, bot_id: str, schedule_id: str) -> dict[str, Any]:
        """Pause one schedule; an already paused schedule is unchanged (section 10.8)."""
        self._require_bot(bot_id)
        check_schedule_id(schedule_id)
        with bots_lock(self.root):
            schedules = self._read_schedules(bot_id)
            index = self._require_schedule(schedules, bot_id, schedule_id)
            schedule = schedules[index]
            if schedule["enabled"]:
                schedule["enabled"] = False
                schedule["state"]["next_run_at"] = None
                schedule["updated_at"] = self._now_ts()
                self._write_schedules(bot_id, schedules)
                self._audit("bots schedules pause", bot_id)
            paused = copy.deepcopy(schedule)
        return self._detail_of(bot_id, paused)

    def resume(self, bot_id: str, schedule_id: str) -> dict[str, Any]:
        """Resume one schedule; a past or done one-time schedule is refused (section 10.8)."""
        self._require_bot(bot_id)
        check_schedule_id(schedule_id)
        with bots_lock(self.root):
            schedules = self._read_schedules(bot_id)
            index = self._require_schedule(schedules, bot_id, schedule_id)
            schedule = schedules[index]
            if not schedule["enabled"]:
                now = self._now()
                trigger = schedule["trigger"]
                if trigger["kind"] == "once":
                    if schedule["state"]["done"]:
                        raise ScheduleInvalid(
                            "this one-time schedule has already run; set a new time with: "
                            f'vth bots schedules edit {bot_id} {schedule_id} --at "<time>"',
                            reason="done",
                        )
                    zone = str(trigger["timezone"])
                    at = _parse_utc(str(trigger["at"]))
                    if at <= _minute(now):
                        shown = local_text(str(trigger["at"]), zone)
                        raise ScheduleInvalid(
                            "the time of this one-time schedule has passed; set a new one with: "
                            f'vth bots schedules edit {bot_id} {schedule_id} --at "{shown}"',
                            reason="past",
                        )
                elif trigger["kind"] == "interval":
                    trigger["anchor"] = _format_utc(_minute(now))
                schedule["enabled"] = True
                schedule["state"]["next_run_at"] = next_runs(trigger, now, 1)[0]
                schedule["updated_at"] = _format_utc(now)
                self._write_schedules(bot_id, schedules)
                self._audit("bots schedules resume", bot_id)
            resumed = copy.deepcopy(schedule)
        return self._detail_of(bot_id, resumed)

    def delete(self, bot_id: str, schedule_id: str) -> dict[str, Any]:
        """Remove one schedule; its run lines stay (section 10.9)."""
        self._require_bot(bot_id)
        check_schedule_id(schedule_id)
        with bots_lock(self.root):
            schedules = self._read_schedules(bot_id)
            index = self._require_schedule(schedules, bot_id, schedule_id)
            del schedules[index]
            self._write_schedules(bot_id, schedules)
            self._audit("bots schedules delete", bot_id)
        return {"bot_id": bot_id, "id": schedule_id, "deleted": True}

    def set_state(self, bot_id: str, schedule_id: str, **fields: Any) -> dict[str, Any] | None:
        """Update the ``state`` of one schedule under the lock; ``None`` when it is gone."""
        checked = validate_state_update(fields)
        with bots_lock(self.root):
            schedules = self._read_schedules(bot_id)
            index = self._find_index(schedules, schedule_id)
            if index is None:
                return None
            schedules[index]["state"].update(checked)
            self._write_schedules(bot_id, schedules)
            return copy.deepcopy(schedules[index])

    # -- run records ---------------------------------------------------------------------------

    def append_run(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """Append one validated run line and trim the history (section 8.6)."""
        checked = validate_run_record(record)
        path = runs_file(self.root, str(checked["bot_id"]))
        line = dump_run_record(checked)
        with bots_lock(self.root):
            _ensure_dir(schedules_root(self.root))
            _ensure_dir(path.parent)
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(line)
            if os.name == "posix":
                with contextlib.suppress(OSError):
                    path.chmod(0o600)
            self._trim_runs(path)
        return checked

    @staticmethod
    def _run_lines(path: Path) -> builtins.list[str]:
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except OSError:
            return []
        return text.splitlines()

    def _trim_runs(self, path: Path) -> None:
        lines = self._run_lines(path)
        if len(lines) <= MAX_RUN_LINES:
            return
        order: builtins.list[str] = []
        pairs: builtins.list[tuple[str, str]] = []
        for raw in lines:
            stripped = raw.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict) or not isinstance(record.get("run_id"), str):
                continue
            run_id = record["run_id"]
            if run_id not in order:
                order.append(run_id)
            pairs.append((stripped, run_id))
        keep = set(order[-KEEP_RUN_LINES:])
        kept = [line for line, run_id in pairs if run_id in keep]
        atomic_write(path, ("\n".join(kept) + "\n").encode("utf-8"))

    def runs(
        self,
        bot_id: str,
        schedule_id: str | None = None,
        *,
        limit: int = 50,
        status: str | None = None,
    ) -> builtins.list[dict[str, Any]]:
        """RunInfo items newest first, keeping the last line per run id (section 10.10)."""
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500:
            raise ScheduleInvalid("the limit must be 1 to 500", reason="limit")
        if status is not None and status not in RUN_STATUSES:
            raise ScheduleInvalid(f"unknown run status '{status}'", reason="status")
        merged = merge_run_lines(self._run_lines(runs_file(self.root, bot_id)))
        if schedule_id is not None:
            merged = [item for item in merged if item["schedule_id"] == schedule_id]
        if status is not None:
            merged = [item for item in merged if item["status"] == status]
        merged.sort(key=_started_order, reverse=True)
        return merged[:limit]

    def new_run_id(self, bot_id: str, schedule_id: str, started_at: str) -> str:
        """A run id of section 8.6, with ``.2``, ``.3``, ... when it already exists."""
        check_schedule_id(schedule_id)
        try:
            _parse_utc(started_at)
        except ValueError:
            raise ScheduleInvalid(
                f"invalid started time '{started_at}': use YYYY-MM-DDTHH:MM:SSZ",
                reason="time",
            ) from None
        compact = started_at.replace("-", "").replace(":", "")
        base = f"{schedule_id}.{compact}"
        with bots_lock(self.root):
            existing: set[str] = set()
            for raw in self._run_lines(runs_file(self.root, bot_id)):
                try:
                    record = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(record, dict) and isinstance(record.get("run_id"), str):
                    existing.add(record["run_id"])
            candidate = base
            suffix = 2
            while candidate in existing:
                candidate = f"{base}.{suffix}"
                suffix += 1
        return candidate


__all__ = ["MAX_BOARD_RUNS", "ScheduleStore"]
