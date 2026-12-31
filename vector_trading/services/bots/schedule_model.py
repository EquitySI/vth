"""The schedule data model: closed schemas, validation, serialisation, run records and redaction
(Spec 32 sections 7.2, 7.3, 7.6, 8.6, 10.3 and 13.3).

Schedules are stored as plain JSON objects with the exact key order of section 7.2. Every object is
closed: an unknown key is refused with ``SCHEDULE_INVALID`` reason ``file`` and ``details.field``.
The file is written as ``vt.schedules.v2``, where a schedule has a ``kind`` (``agent`` runs a
prompt as a chat turn, ``command`` runs a registered command); a ``vt.schedules.v1`` file is read
as agent schedules and written back as v2 on its next change. ``on`` says where a command schedule
runs: ``main``, or the node id of one worker; it is written only for a worker, and a schedule
without it runs on the main.
The functions here never touch disk except :func:`read_prompt_file`, which confines a
``--prompt-file`` path through :func:`vector_trading.services.bots.paths.confine`.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

from vector_trading import _core
from vector_trading.errors import ConfigError
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.errors import ScheduleInvalid
from vector_trading.services.bots.ids import check_schedule_id, default_name
from vector_trading.services.bots.model import _looks_like_secret
from vector_trading.services.bots.paths import Area, confine
from vector_trading.services.bots.triggers import (
    TriggerInput,
    build_trigger,
    fires_per_day,
    next_runs,
    trigger_text,
)
from vector_trading.services.chat.harness_contract import is_harness_name
from vector_trading.services.chat.harness_registry import choosable, is_choosable

#: The schema of ``bots/<bot_id>.json`` this build writes (Spec 32 section 7.2).
SCHEMA: Final = "vt.schedules.v2"
#: The schema of a file written before the command kind; read as agent schedules.
SCHEMA_V1: Final = "vt.schedules.v1"
READ_SCHEMAS: Final = (SCHEMA_V1, SCHEMA)

#: The schema of ``settings.json`` (Spec 32 section 7.6).
SETTINGS_SCHEMA: Final = "vt.schedules.settings.v1"

#: The schema of one line of ``runs/<bot_id>.jsonl`` this build writes (Spec 32 section 8.6).
RUN_SCHEMA: Final = "vt.schedules.run.v2"
#: The run line schema before the command kind; read with ``kind`` agent.
RUN_SCHEMA_V1: Final = "vt.schedules.run.v1"

#: Limits of section 7.2 and 13.2.
MAX_SCHEDULES_PER_BOT: Final = 20
MAX_SCHEDULES_TOTAL: Final = 200
MAX_FILE_BYTES: Final = 1024 * 1024
MAX_PROMPT_LENGTH: Final = 8_000
MAX_PROMPT_FILE_BYTES: Final = 64 * 1024

#: Defaults of sections 7.2 and 7.6.
DEFAULT_MAX_CONCURRENT_RUNS: Final = 2
DEFAULT_TIMEZONE: Final = "UTC"
DEFAULT_CATCHUP_MINUTES: Final = 360
DEFAULT_TIMEOUT_MINUTES: Final = 30
MIN_CATCHUP_MINUTES: Final = 5
MAX_CATCHUP_MINUTES: Final = 10_080
MIN_TIMEOUT_MINUTES: Final = 1
MAX_TIMEOUT_MINUTES: Final = 240
MIN_SCHEDULES_PER_INTERVAL: Final = 5
MAX_SCHEDULES_PER_INTERVAL: Final = 43_200

#: Run history bounds of section 8.6.
MAX_RUN_LINES: Final = 1_000
KEEP_RUN_LINES: Final = 500

#: Valid values of the schedule fields.
KINDS: Final = ("agent", "command")
MISFIRES: Final = ("run-once", "skip")
STATUSES: Final = ("all", "active", "paused", "done", "bot-disabled", "scheduler-paused")
RUN_STATUSES: Final = ("running", "ok", "failed", "timeout", "skipped")
RUN_TRIGGERS: Final = ("schedule", "manual")
RUN_REASONS: Final = ("missed", "overlap", "placement")

#: Where a schedule runs when it names no worker.
ON_MAIN: Final = "main"

#: The closed key sets and their order (Spec 32 sections 7.2 and 8.6).
SCHEDULE_FIELDS: Final = (
    "id",
    "name",
    "kind",
    "prompt",
    "command",
    "on",
    "trigger",
    "enabled",
    "harness",
    "model",
    "reasoning",
    "misfire",
    "catchup_minutes",
    "timeout_minutes",
    "created_at",
    "updated_at",
    "created_by",
    "state",
)
STATE_FIELDS: Final = (
    "next_run_at",
    "done",
    "last_run_id",
    "last_status",
    "last_started_at",
    "last_finished_at",
)
RUN_FIELDS: Final = (
    "run_id",
    "bot_id",
    "schedule_id",
    "trigger",
    "actor",
    "due_at",
    "started_at",
    "finished_at",
    "status",
    "reason",
    "late_seconds",
    "missed_count",
    "session_id",
    "message_id",
    "error",
    "duration_ms",
    "kind",
    "exit_code",
    "log",
    "node_id",
    "job_id",
    "harness",
)

_TIMESTAMP_RE: Final = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", re.ASCII)
_ACTOR_RE: Final = re.compile(r"\A(?:user|father|bot:[a-z][a-z0-9-]{0,30}[a-z0-9])\Z", re.ASCII)
_RUN_ID_RE: Final = re.compile(
    r"\A[a-z][a-z0-9-]{0,62}\.[0-9]{8}T[0-9]{6}Z(?:\.[0-9]+)?\Z", re.ASCII
)
_LOG_RE: Final = re.compile(
    r"\Alogs/[a-z][a-z0-9-]{0,30}[a-z0-9]/[a-z][a-z0-9-]{0,62}\.[0-9]{8}T[0-9]{6}Z"
    r"(?:\.[0-9]+)?\.log\Z",
    re.ASCII,
)
_NODE_ID_RE: Final = re.compile(r"\An_[0-9a-f]{16}\Z", re.ASCII)
_JOB_ID_RE: Final = re.compile(r"\Ajb_[0-9a-f]{12}\Z", re.ASCII)
_SECRET_ASSIGNMENT_RE: Final = re.compile(
    r"(?i)(api[_-]?key|secret|password|passwd|token)\s*[=:]\s*\S+"
)
_SECRET_PREFIX_RE: Final = re.compile(r"(?<!\S)(?:sk-|xoxb-|xoxp-|ghp_|github_pat_|AKIA)\S*")
_MAX_ERROR_CHARS: Final = 500


class Unset:
    """Type of the sentinel for an edit option that was not given."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "UNSET"


#: Sentinel for the nullable ``harness``, ``model`` and ``reasoning`` edit options.
UNSET: Final = Unset()


@dataclass(frozen=True)
class RunRequest:
    """One run a scheduler or a user asked for (Spec 32 sections 8.4 and 8.7)."""

    home: Path
    bot_id: str
    schedule_id: str
    trigger: Literal["schedule", "manual"]
    actor: str
    due_at: str | None
    late_seconds: int = 0
    missed_count: int = 0


class RunBusy(Exception):
    """A run cannot start because the bot or every slot is busy (Spec 32 section 8.5)."""

    def __init__(self, reason: Literal["overlap", "capacity"]) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class Claim:
    """The file locks one running schedule holds (Spec 32 sections 8.5 and 8.7)."""

    bot_lock: FileLock
    slot_lock: FileLock


def redact(text: str) -> str:
    """Redact secrets in a stored error message and cut it to 500 characters (section 13.3)."""
    redacted = _SECRET_ASSIGNMENT_RE.sub("[redacted]", text)
    redacted = _SECRET_PREFIX_RE.sub("[redacted]", redacted)
    return redacted[:_MAX_ERROR_CHARS]


def _details(field: str | None) -> dict[str, str] | None:
    return None if field is None else {"field": field}


def _file_error(message: str, field: str | None = None) -> ScheduleInvalid:
    return ScheduleInvalid(message, _details(field), reason="file")


def _file_field_error(field: str, message: str) -> ScheduleInvalid:
    return _file_error(f"field '{field}': {message}", field)


def _checked(field: str, function: Any, value: Any, **kwargs: Any) -> Any:
    """Run a field check and turn its refusal into a closed-file refusal."""
    try:
        return function(value, **kwargs)
    except ScheduleInvalid as exc:
        raise _file_field_error(field, str(exc)) from None


def _is_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or _TIMESTAMP_RE.match(value) is None:
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return False
    return True


def _check_timestamp(value: Any, field: str) -> str:
    if not _is_timestamp(value):
        raise _file_field_error(field, "use a UTC timestamp YYYY-MM-DDTHH:MM:SSZ")
    return str(value)


def _check_optional_timestamp(value: Any, field: str) -> str | None:
    if value is None:
        return None
    return _check_timestamp(value, field)


def _check_keys(value: Mapping[str, Any], expected: tuple[str, ...], field: str) -> None:
    unknown = sorted(set(value) - set(expected))
    if unknown:
        raise _file_field_error(unknown[0], f"unknown key in '{field}'")
    for key in expected:
        if key not in value:
            raise _file_field_error(key, f"missing key in '{field}'")


def _check_int(value: Any, minimum: int, maximum: int, reason: str, label: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= maximum:
        raise ScheduleInvalid(
            f"the {label} must be a whole number from {minimum} to {maximum}",
            reason=reason,
        )
    return value


def check_name(value: Any, *, reason: str = "name") -> str:
    """Validate a schedule display name (Spec 31 section 2.2, Spec 32 section 7.2)."""
    if not isinstance(value, str):
        raise ScheduleInvalid("a schedule name must be text", reason=reason)
    name = value.strip()
    if not 1 <= len(name) <= 64:
        raise ScheduleInvalid(
            "a schedule name must be 1 to 64 characters after trimming", reason=reason
        )
    if any(unicodedata.category(char) == "Cc" for char in name):
        raise ScheduleInvalid("a schedule name must not contain control characters", reason=reason)
    return name


def check_prompt(value: Any, *, reason: str = "prompt") -> str:
    """Validate and trim a schedule prompt (Spec 32 sections 7.2, 12.2 and 13.3)."""
    if not isinstance(value, str):
        raise ScheduleInvalid("a schedule prompt must be text", reason=reason)
    prompt = value.strip()
    if not 1 <= len(prompt) <= MAX_PROMPT_LENGTH:
        raise ScheduleInvalid(
            f"a schedule prompt must be 1 to {MAX_PROMPT_LENGTH} characters after trimming",
            reason=reason,
        )
    if "\x00" in prompt:
        raise ScheduleInvalid("a schedule prompt must not contain NUL", reason=reason)
    for line in prompt.splitlines():
        if _looks_like_secret(line):
            raise ScheduleInvalid(
                "a schedule prompt must not contain secrets; move keys to the harness settings",
                reason="secret",
            )
    return prompt


def check_kind(value: Any, *, reason: str = "kind") -> str:
    """Validate a schedule ``kind``: ``agent`` or ``command``."""
    if isinstance(value, str) and value in KINDS:
        return value
    raise ScheduleInvalid("the schedule kind must be 'agent' or 'command'", reason=reason)


def check_command(value: Any, *, reason: str = "command") -> str:
    """Validate the command name of a command schedule (the registry's name rule)."""
    from vector_trading.services.bots.commands import check_command_name

    try:
        return check_command_name(value)
    except ConfigError as exc:
        raise ScheduleInvalid(str(exc), reason=reason) from None


def check_on(value: Any, *, reason: str = "on") -> str:
    """Validate a stored ``on``: ``main`` or the node id of a worker."""
    if value == ON_MAIN or (isinstance(value, str) and _NODE_ID_RE.match(value) is not None):
        return str(value)
    raise ScheduleInvalid(
        "a schedule runs on 'main' or on one named worker, never on 'auto'", reason=reason
    )


def check_misfire(value: Any, *, reason: str = "misfire") -> str:
    """Validate ``misfire``: ``run-once`` or ``skip``."""
    if isinstance(value, str) and value in MISFIRES:
        return value
    raise ScheduleInvalid("the misfire rule must be 'run-once' or 'skip'", reason=reason)


def check_harness(value: Any, *, reason: str = "harness") -> str | None:
    """Validate a new schedule harness: an installed one or one of the list of the core."""
    if value is None:
        return None
    if isinstance(value, str) and is_choosable(value):
        return value
    available = ", ".join(choosable())
    raise ScheduleInvalid(f"unknown harness {value!r}; use one of {available}", reason=reason)


def _stored_harness(value: Any) -> str | None:
    """The harness of a stored schedule. One whose plugin is not installed is read and kept."""
    if value is None or is_harness_name(value):
        return value  # type: ignore[no-any-return]
    raise ScheduleInvalid(
        "the harness name must be lower-case letters, digits and '-'", reason="harness"
    )


def check_model(value: Any, *, reason: str = "options") -> str | None:
    """Validate ``model`` with the rule of Spec 31 section 2.3."""
    if value is None:
        return None
    if isinstance(value, str) and 1 <= len(value) <= 200 and not value.startswith("-"):
        return value
    raise ScheduleInvalid(
        "the model must be 1 to 200 characters not starting with '-'", reason=reason
    )


def check_reasoning(value: Any, *, reason: str = "options") -> str | None:
    """Validate ``reasoning`` with the rule of Spec 31 section 2.3."""
    if value is None:
        return None
    if isinstance(value, str) and 1 <= len(value) <= 32 and not value.startswith("-"):
        return value
    raise ScheduleInvalid(
        "the reasoning value must be 1 to 32 characters not starting with '-'", reason=reason
    )


def check_catchup_minutes(value: Any, *, reason: str = "duration") -> int:
    """Validate ``catchup_minutes``: 5 to 10 080 (7 days)."""
    return _check_int(value, MIN_CATCHUP_MINUTES, MAX_CATCHUP_MINUTES, reason, "catch-up time")


def check_timeout_minutes(value: Any, *, reason: str = "duration") -> int:
    """Validate ``timeout_minutes``: 1 to 240."""
    return _check_int(value, MIN_TIMEOUT_MINUTES, MAX_TIMEOUT_MINUTES, reason, "timeout")


def check_timezone(value: Any, *, reason: str = "timezone") -> str:
    """Validate an IANA zone through the Rust core."""
    if not isinstance(value, str) or value == "":
        raise ScheduleInvalid("the time zone must be an IANA name", reason=reason)
    try:
        _core.schedule_check("once", "2000-01-01T00:00:00Z", value)
    except ConfigError as exc:
        text = str(exc)
        _mapped, separator, message = text.partition(": ")
        raise ScheduleInvalid(message if separator else text, reason=reason) from None
    return value


#: The fields of a ``repeat`` trigger in their order (Spec 32 section 7.3).
_REPEAT_FIELDS: Final = ("kind", "repeat", "time", "days", "month_day", "timezone")


def _check_repeat_file(value: dict[str, Any]) -> dict[str, Any]:
    """Validate a stored ``repeat`` trigger: what the options build, and nothing else."""
    _check_keys(value, _REPEAT_FIELDS, "trigger")
    days = value["days"]
    month_day = value["month_day"]
    texts = (value["repeat"], value["time"], value["timezone"])
    if not (
        all(isinstance(text, str) and text for text in texts)
        and isinstance(days, list)
        and all(type(day) is int for day in days)
        and (month_day is None or type(month_day) is int)
    ):
        raise _file_field_error("trigger", "the fields of a repeat have the wrong types")
    spec = TriggerInput(
        repeat=value["repeat"],
        time=value["time"],
        days=",".join(str(day) for day in days) or None,
        month_day=month_day,
        tz=value["timezone"],
    )
    try:
        built = build_trigger(
            spec, now=datetime(2000, 1, 1, tzinfo=UTC), default_timezone=value["timezone"]
        )
    except ScheduleInvalid as exc:
        raise _file_field_error("trigger", str(exc)) from None
    # The days are stored in ascending order and the time as HH:MM.
    if built != value:
        raise _file_field_error("trigger", "the repeat is not written as it is stored")
    return built


def check_trigger_file(value: Any) -> dict[str, Any]:
    """Validate one trigger object of a schedule file, returning it in canonical order."""
    if not isinstance(value, dict):
        raise _file_field_error("trigger", "must be an object")
    kind = value.get("kind")
    if kind == "once":
        _check_keys(value, ("kind", "at", "timezone"), "trigger")
        at = _check_timestamp(value["at"], "trigger.at")
        zone = value["timezone"]
        if not isinstance(zone, str) or zone == "":
            raise _file_field_error("trigger.timezone", "must be an IANA name")
        try:
            _core.schedule_check("once", at, zone)
        except ConfigError as exc:
            raise _file_field_error("trigger", str(exc)) from None
        return {"kind": "once", "at": at, "timezone": zone}
    if kind == "interval":
        _check_keys(value, ("kind", "minutes", "anchor"), "trigger")
        minutes = _check_int(
            value["minutes"],
            MIN_SCHEDULES_PER_INTERVAL,
            MAX_SCHEDULES_PER_INTERVAL,
            "file",
            "interval",
        )
        anchor = _check_timestamp(value["anchor"], "trigger.anchor")
        return {"kind": "interval", "minutes": minutes, "anchor": anchor}
    if kind == "repeat":
        return _check_repeat_file(value)
    if kind == "cron":
        _check_keys(value, ("kind", "cron", "timezone"), "trigger")
        expression = value["cron"]
        zone = value["timezone"]
        if not isinstance(expression, str) or not isinstance(zone, str):
            raise _file_field_error("trigger", "the cron expression and time zone must be text")
        try:
            _core.schedule_check("cron", expression, zone)
        except ConfigError as exc:
            raise _file_field_error("trigger", str(exc)) from None
        return {"kind": "cron", "cron": expression, "timezone": zone}
    raise _file_field_error("trigger", f"unknown trigger kind {kind!r}")


def _without(value: Mapping[str, Any], key: str) -> dict[str, Any]:
    """The object without a key of a file written before D-129 (section 7.2)."""
    return {name: item for name, item in value.items() if name != key}


def _check_state_file(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _file_field_error("state", "must be an object")
    value = _without(value, "session_id")
    _check_keys(value, STATE_FIELDS, "state")
    if _check_optional_timestamp(value["next_run_at"], "state.next_run_at") is None:
        next_run_at = None
    else:
        next_run_at = str(value["next_run_at"])
    done = value["done"]
    if not isinstance(done, bool):
        raise _file_field_error("state.done", "must be true or false")
    last_run_id = _check_optional_text(value["last_run_id"], "state.last_run_id")
    last_status = value["last_status"]
    if last_status is not None and not (
        isinstance(last_status, str) and last_status in RUN_STATUSES
    ):
        raise _file_field_error("state.last_status", "is not a run status")
    last_started_at = _check_optional_timestamp(value["last_started_at"], "state.last_started_at")
    last_finished_at = _check_optional_timestamp(
        value["last_finished_at"], "state.last_finished_at"
    )
    return {
        "next_run_at": next_run_at,
        "done": done,
        "last_run_id": last_run_id,
        "last_status": last_status,
        "last_started_at": last_started_at,
        "last_finished_at": last_finished_at,
    }


def _check_optional_text(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value == "":
        raise _file_field_error(field, "must be text or null")
    return value


def _check_kind_fields(value: Mapping[str, Any]) -> tuple[str, str | None, str | None]:
    """The ``kind``, ``prompt`` and ``command`` of a v2 schedule, checked against each other."""
    kind = _checked("kind", check_kind, value["kind"])
    if kind == "agent":
        if value["command"] is not None:
            raise _file_field_error("command", "an agent schedule names no command")
        return kind, _checked("prompt", check_prompt, value["prompt"]), None
    if value["prompt"] is not None:
        raise _file_field_error("prompt", "a command schedule has no prompt")
    for key in ("harness", "model", "reasoning"):
        if value[key] is not None:
            raise _file_field_error(key, "a command schedule has no harness options")
    return kind, None, _checked("command", check_command, value["command"])


def validate_schedule(value: Any, *, schema: str = SCHEMA) -> dict[str, Any]:
    """Validate one schedule object of a stored file (closed schema, section 7.2).

    ``schema`` is the file's: a ``vt.schedules.v1`` schedule has no ``kind`` and no ``command``
    and is returned as an agent schedule.
    """
    if not isinstance(value, dict):
        raise _file_error("a schedule must be an object")
    value = _without(value, "session")
    if schema == SCHEMA_V1:
        _check_keys(
            value,
            tuple(k for k in SCHEDULE_FIELDS if k not in ("kind", "command", "on")),
            "schedule",
        )
        value = {**value, "kind": "agent", "command": None}
    value = {"on": ON_MAIN, **value}
    _check_keys(value, SCHEDULE_FIELDS, "schedule")
    schedule_id = _checked("id", check_schedule_id, value["id"])
    name = _checked("name", check_name, value["name"])
    kind, prompt, command = _check_kind_fields(value)
    on = _checked("on", check_on, value["on"])
    if kind == "agent" and on != ON_MAIN:
        raise _file_field_error("on", "an agent schedule runs on the main")
    trigger = check_trigger_file(value["trigger"])
    enabled = value["enabled"]
    if not isinstance(enabled, bool):
        raise _file_field_error("enabled", "must be true or false")
    harness = _checked("harness", _stored_harness, value["harness"])
    model = _checked("model", check_model, value["model"])
    reasoning = _checked("reasoning", check_reasoning, value["reasoning"])
    misfire = _checked("misfire", check_misfire, value["misfire"])
    catchup = _checked("catchup_minutes", check_catchup_minutes, value["catchup_minutes"])
    timeout = _checked("timeout_minutes", check_timeout_minutes, value["timeout_minutes"])
    created_at = _check_timestamp(value["created_at"], "created_at")
    updated_at = _check_timestamp(value["updated_at"], "updated_at")
    created_by = value["created_by"]
    if not isinstance(created_by, str) or _ACTOR_RE.match(created_by) is None:
        raise _file_field_error("created_by", "is not an actor")
    state = _check_state_file(value["state"])
    return {
        "id": schedule_id,
        "name": name,
        "kind": kind,
        "prompt": prompt,
        "command": command,
        "on": on,
        "trigger": trigger,
        "enabled": enabled,
        "harness": harness,
        "model": model,
        "reasoning": reasoning,
        "misfire": misfire,
        "catchup_minutes": catchup,
        "timeout_minutes": timeout,
        "created_at": created_at,
        "updated_at": updated_at,
        "created_by": created_by,
        "state": state,
    }


def load_schedules_file(raw: bytes, *, bot_id: str) -> list[dict[str, Any]]:
    """Parse and validate the schedules file of one bot (section 7.2)."""
    if len(raw) > MAX_FILE_BYTES:
        raise _file_error(f"the schedules file is larger than {MAX_FILE_BYTES} bytes")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _file_error(f"the schedules file is not valid JSON: {exc}") from None
    if not isinstance(payload, dict):
        raise _file_error("the schedules file must hold an object")
    schema = payload.get("schema")
    if schema not in READ_SCHEMAS:
        raise ScheduleInvalid(
            f"the schedules file has schema {schema!r}; expected {SCHEMA!r}",
            reason="version",
        )
    _check_keys(payload, ("schema", "bot_id", "schedules"), "file")
    if payload["bot_id"] != bot_id:
        raise _file_error(f"the schedules file names bot {payload['bot_id']!r}, not '{bot_id}'")
    schedules = payload["schedules"]
    if not isinstance(schedules, list):
        raise _file_error("the schedules file must hold a 'schedules' list")
    if len(schedules) > MAX_SCHEDULES_PER_BOT:
        raise _file_error(f"the schedules file holds more than {MAX_SCHEDULES_PER_BOT} schedules")
    seen: set[str] = set()
    checked: list[dict[str, Any]] = []
    for item in schedules:
        schedule = validate_schedule(item, schema=str(schema))
        if schedule["id"] in seen:
            raise _file_error(f"the schedules file repeats the id '{schedule['id']}'")
        seen.add(schedule["id"])
        checked.append(schedule)
    return checked


def _canonical_trigger(value: Mapping[str, Any]) -> dict[str, Any]:
    kind = value["kind"]
    if kind == "once":
        return {"kind": "once", "at": value["at"], "timezone": value["timezone"]}
    if kind == "interval":
        return {"kind": "interval", "minutes": value["minutes"], "anchor": value["anchor"]}
    if kind == "repeat":
        return {key: value[key] for key in _REPEAT_FIELDS}
    return {"kind": "cron", "cron": value["cron"], "timezone": value["timezone"]}


def _canonical_schedule(value: Mapping[str, Any]) -> dict[str, Any]:
    state = value["state"]
    on = value.get("on", ON_MAIN)
    return {
        "id": value["id"],
        "name": value["name"],
        "kind": value["kind"],
        "prompt": value["prompt"],
        "command": value["command"],
        **({} if on == ON_MAIN else {"on": on}),
        "trigger": _canonical_trigger(value["trigger"]),
        "enabled": value["enabled"],
        "harness": value["harness"],
        "model": value["model"],
        "reasoning": value["reasoning"],
        "misfire": value["misfire"],
        "catchup_minutes": value["catchup_minutes"],
        "timeout_minutes": value["timeout_minutes"],
        "created_at": value["created_at"],
        "updated_at": value["updated_at"],
        "created_by": value["created_by"],
        "state": {key: state[key] for key in STATE_FIELDS},
    }


def dump_schedules_file(bot_id: str, schedules: Iterable[Mapping[str, Any]]) -> bytes:
    """Serialise one schedules file with the key order of section 7.2."""
    payload = {
        "schema": SCHEMA,
        "bot_id": bot_id,
        "schedules": [_canonical_schedule(item) for item in schedules],
    }
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def default_settings() -> dict[str, Any]:
    """The settings of a home without ``settings.json`` (section 7.6)."""
    return {
        "schema": SETTINGS_SCHEMA,
        "enabled": True,
        "max_concurrent_runs": DEFAULT_MAX_CONCURRENT_RUNS,
        "default_timezone": DEFAULT_TIMEZONE,
        "updated_at": None,
    }


def load_settings_file(raw: bytes) -> dict[str, Any]:
    """Parse and validate ``settings.json`` (section 7.6)."""
    if len(raw) > MAX_FILE_BYTES:
        raise _file_error(f"the settings file is larger than {MAX_FILE_BYTES} bytes")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _file_error(f"the settings file is not valid JSON: {exc}") from None
    if not isinstance(payload, dict):
        raise _file_error("the settings file must hold an object")
    if payload.get("schema") != SETTINGS_SCHEMA:
        raise ScheduleInvalid(
            f"the settings file has schema {payload.get('schema')!r}; expected {SETTINGS_SCHEMA!r}",
            reason="version",
        )
    _check_keys(
        payload,
        ("schema", "enabled", "max_concurrent_runs", "default_timezone", "updated_at"),
        "settings",
    )
    enabled = payload["enabled"]
    if not isinstance(enabled, bool):
        raise _file_field_error("enabled", "must be true or false")
    maximum = _check_int(
        payload["max_concurrent_runs"],
        1,
        4,
        "file",
        "maximum number of concurrent runs",
    )
    _checked("default_timezone", check_timezone, payload["default_timezone"])
    updated_at = _check_optional_timestamp(payload["updated_at"], "updated_at")
    return {
        "schema": SETTINGS_SCHEMA,
        "enabled": enabled,
        "max_concurrent_runs": maximum,
        "default_timezone": payload["default_timezone"],
        "updated_at": updated_at,
    }


def dump_settings_file(settings: Mapping[str, Any]) -> bytes:
    """Serialise ``settings.json`` with the key order of section 7.6."""
    payload = {
        key: settings[key]
        for key in (
            "schema",
            "enabled",
            "max_concurrent_runs",
            "default_timezone",
            "updated_at",
        )
    }
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def empty_state() -> dict[str, Any]:
    """The initial ``state`` object of a new schedule (section 7.2)."""
    return {
        "next_run_at": None,
        "done": False,
        "last_run_id": None,
        "last_status": None,
        "last_started_at": None,
        "last_finished_at": None,
    }


def status_of(schedule: Mapping[str, Any], *, bot_enabled: bool, scheduler_enabled: bool) -> str:
    """The status of a schedule, first rule that applies (Spec 32 section 10.3)."""
    if schedule["state"]["done"]:
        return "done"
    if not schedule["enabled"]:
        return "paused"
    if not bot_enabled:
        return "bot-disabled"
    if not scheduler_enabled:
        return "scheduler-paused"
    return "active"


def last_run_of(schedule: Mapping[str, Any]) -> dict[str, Any] | None:
    """The ``last_run`` summary of a schedule, or null before its first run."""
    state = schedule["state"]
    if state["last_run_id"] is None:
        return None
    return {
        "run_id": state["last_run_id"],
        "status": state["last_status"],
        "started_at": state["last_started_at"],
        "finished_at": state["last_finished_at"],
    }


def schedule_info(
    bot_id: str,
    schedule: Mapping[str, Any],
    *,
    status: str,
    recent_runs: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build the ScheduleInfo object of Spec 32 section 10.3.

    A command schedule adds ``kind``, ``command`` and ``on``; an agent schedule's object is
    unchanged.
    """
    state = schedule["state"]
    trigger = schedule["trigger"]
    info = {
        "bot_id": bot_id,
        "id": schedule["id"],
        "name": schedule["name"],
        "prompt": schedule["prompt"],
        "trigger": _canonical_trigger(trigger),
        "trigger_text": trigger_text(trigger),
        "enabled": schedule["enabled"],
        "status": status,
        "harness": schedule["harness"],
        "model": schedule["model"],
        "reasoning": schedule["reasoning"],
        "misfire": schedule["misfire"],
        "catchup_minutes": schedule["catchup_minutes"],
        "timeout_minutes": schedule["timeout_minutes"],
        "fires_per_day": fires_per_day(trigger),
        "next_run_at": state["next_run_at"],
        "last_run": last_run_of(schedule),
        "recent_runs": [dict(run) for run in recent_runs],
        "created_at": schedule["created_at"],
        "updated_at": schedule["updated_at"],
        "created_by": schedule["created_by"],
    }
    if schedule.get("kind", "agent") == "command":
        info["kind"] = "command"
        info["command"] = schedule["command"]
        info["on"] = schedule.get("on", ON_MAIN)
    return info


def schedule_detail(
    bot_id: str,
    schedule: Mapping[str, Any],
    *,
    status: str,
    now: datetime,
    recent_runs: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """ScheduleDetail: ScheduleInfo plus the next five fire times (section 10.3)."""
    detail = schedule_info(bot_id, schedule, status=status, recent_runs=recent_runs)
    if schedule["state"]["done"] and schedule["trigger"]["kind"] == "once":
        detail["next_runs"] = []
    else:
        detail["next_runs"] = next_runs(schedule["trigger"], now, 5)
    return detail


def validate_state_update(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a ``set_state`` change; unknown keys and bad values are refused."""
    unknown = sorted(set(fields) - set(STATE_FIELDS))
    if unknown:
        raise _file_error(f"unknown state field '{unknown[0]}'", unknown[0])
    checked: dict[str, Any] = {}
    for key, value in fields.items():
        if key == "done":
            if not isinstance(value, bool):
                raise _file_error("field 'done': must be true or false", "done")
            checked[key] = value
        elif key in ("next_run_at", "last_started_at", "last_finished_at"):
            checked[key] = _check_optional_timestamp(value, key)
        elif key == "last_run_id":
            checked[key] = _check_optional_text(value, key)
        else:  # last_status
            if value is not None and not (isinstance(value, str) and value in RUN_STATUSES):
                raise _file_error("field 'last_status': is not a run status", "last_status")
            checked[key] = value
    return checked


def _check_error(value: Any) -> dict[str, str] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"code", "message"}:
        raise _file_error("an error must be null or an object with 'code' and 'message'")
    code = value["code"]
    message = value["message"]
    if not isinstance(code, str) or not isinstance(message, str):
        raise _file_error("an error code and message must be text")
    return {"code": code, "message": redact(message)}


def validate_run_record(record: Mapping[str, Any]) -> dict[str, Any]:
    """Validate one run record before it is appended (section 8.6)."""
    unknown = sorted(set(record) - set(RUN_FIELDS) - {"schema"})
    if unknown:
        raise _file_error(f"the run record has an unknown field '{unknown[0]}'", unknown[0])
    for key in ("run_id", "bot_id", "schedule_id", "trigger", "actor", "started_at", "status"):
        if key not in record or record[key] is None:
            raise _file_error(f"the run record is missing the field '{key}'", key)
    if "schema" in record and record["schema"] not in (RUN_SCHEMA_V1, RUN_SCHEMA):
        raise ScheduleInvalid(
            f"the run record has schema {record['schema']!r}; expected {RUN_SCHEMA!r}",
            reason="version",
        )
    kind = record.get("kind") or "agent"
    if kind not in KINDS:
        raise _file_error("field 'kind': must be 'agent' or 'command'", "kind")
    exit_code = record.get("exit_code")
    if exit_code is not None and (not isinstance(exit_code, int) or isinstance(exit_code, bool)):
        raise _file_error("field 'exit_code': must be a whole number or null", "exit_code")
    log = record.get("log")
    if log is not None and (not isinstance(log, str) or _LOG_RE.match(log) is None):
        raise _file_error("field 'log': must be logs/<bot_id>/<run_id>.log or null", "log")
    run_id = record["run_id"]
    if not isinstance(run_id, str) or _RUN_ID_RE.match(run_id) is None:
        raise _file_error("field 'run_id': is not a run id", "run_id")
    trigger = record["trigger"]
    if not (isinstance(trigger, str) and trigger in RUN_TRIGGERS):
        raise _file_error("field 'trigger': must be 'schedule' or 'manual'", "trigger")
    actor = record["actor"]
    if not isinstance(actor, str) or actor == "":
        raise _file_error("field 'actor': must be text", "actor")
    started_at = _check_timestamp(record["started_at"], "started_at")
    finished_at = _check_optional_timestamp(record.get("finished_at"), "finished_at")
    status = record["status"]
    if not (isinstance(status, str) and status in RUN_STATUSES):
        raise _file_error("field 'status': is not a run status", "status")
    reason = record.get("reason")
    if reason is not None and reason not in RUN_REASONS:
        raise _file_error(
            "field 'reason': must be 'missed', 'overlap', 'placement' or null", "reason"
        )
    node_id, job_id = record.get("node_id"), record.get("job_id")
    for key, item, pattern in (("node_id", node_id, _NODE_ID_RE), ("job_id", job_id, _JOB_ID_RE)):
        if item is not None and (not isinstance(item, str) or pattern.match(item) is None):
            raise _file_error(f"field '{key}': is not an id of a worker's run", key)
    late_seconds = _check_int(record.get("late_seconds", 0), 0, 10**9, "file", "late seconds")
    missed_count = _check_int(record.get("missed_count", 0), 0, 10**9, "file", "missed count")
    duration_ms = _check_int(record.get("duration_ms", 0), 0, 10**12, "file", "duration")
    return {
        "run_id": run_id,
        "bot_id": record["bot_id"],
        "schedule_id": record["schedule_id"],
        "trigger": trigger,
        "actor": actor,
        "due_at": _check_optional_timestamp(record.get("due_at"), "due_at"),
        "started_at": started_at,
        "finished_at": finished_at,
        "status": status,
        "reason": reason,
        "late_seconds": late_seconds,
        "missed_count": missed_count,
        "session_id": _check_optional_text(record.get("session_id"), "session_id"),
        "message_id": _check_optional_text(record.get("message_id"), "message_id"),
        "error": _check_error(record.get("error")),
        "duration_ms": duration_ms,
        "kind": kind,
        "exit_code": exit_code,
        "log": log,
        "node_id": node_id,
        "job_id": job_id,
        "harness": _check_optional_text(record.get("harness"), "harness"),
    }


def dump_run_record(record: Mapping[str, Any]) -> str:
    """Serialise one run line with the key order of section 8.6."""
    payload: dict[str, Any] = {"schema": RUN_SCHEMA}
    for key in RUN_FIELDS:
        payload[key] = record[key]
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"


def run_info(record: Mapping[str, Any]) -> dict[str, Any]:
    """RunInfo: a stored run line without its ``schema`` field (a v1 line has ``kind`` agent)."""
    info = {key: record.get(key) for key in RUN_FIELDS}
    if info["kind"] is None:
        info["kind"] = "agent"
    return info


def merge_run_lines(lines: Iterable[str]) -> list[dict[str, Any]]:
    """Keep the last line per ``run_id`` (section 8.6), in first-appearance order."""
    merged: dict[str, dict[str, Any]] = {}
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(record, dict) or not isinstance(record.get("run_id"), str):
            continue
        merged[record["run_id"]] = run_info(record)
    return list(merged.values())


def read_prompt_file(root: Path, bot_id: str, rel: str) -> str:
    """Read a ``--prompt-file`` below the bot's ``files/`` (Spec 32 section 10.6)."""
    path = confine(root, bot_id, Area.FILES, rel, for_write=False)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise ScheduleInvalid(
            f"prompt file '{rel}' of bot '{bot_id}' not found", reason="prompt"
        ) from None
    except OSError as exc:
        raise ScheduleInvalid(
            f"prompt file '{rel}' of bot '{bot_id}' cannot be read: {exc.strerror}",
            reason="prompt",
        ) from exc
    if len(raw) > MAX_PROMPT_FILE_BYTES:
        raise ScheduleInvalid(
            f"prompt file '{rel}' is larger than {MAX_PROMPT_FILE_BYTES} bytes",
            reason="prompt",
        )
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ScheduleInvalid(f"prompt file '{rel}' is not valid UTF-8", reason="prompt") from None


__all__ = [
    "DEFAULT_CATCHUP_MINUTES",
    "DEFAULT_MAX_CONCURRENT_RUNS",
    "DEFAULT_TIMEOUT_MINUTES",
    "DEFAULT_TIMEZONE",
    "KEEP_RUN_LINES",
    "KINDS",
    "MAX_FILE_BYTES",
    "MAX_PROMPT_FILE_BYTES",
    "MAX_PROMPT_LENGTH",
    "MAX_RUN_LINES",
    "MAX_SCHEDULES_PER_BOT",
    "MAX_SCHEDULES_TOTAL",
    "MISFIRES",
    "ON_MAIN",
    "READ_SCHEMAS",
    "RUN_FIELDS",
    "RUN_SCHEMA",
    "RUN_SCHEMA_V1",
    "RUN_STATUSES",
    "SCHEDULE_FIELDS",
    "SCHEMA",
    "SCHEMA_V1",
    "SETTINGS_SCHEMA",
    "STATE_FIELDS",
    "STATUSES",
    "UNSET",
    "Claim",
    "RunBusy",
    "RunRequest",
    "Unset",
    "check_catchup_minutes",
    "check_command",
    "check_harness",
    "check_kind",
    "check_misfire",
    "check_model",
    "check_name",
    "check_on",
    "check_prompt",
    "check_reasoning",
    "check_timeout_minutes",
    "check_timezone",
    "default_name",
    "default_settings",
    "dump_run_record",
    "dump_schedules_file",
    "dump_settings_file",
    "empty_state",
    "last_run_of",
    "load_schedules_file",
    "load_settings_file",
    "merge_run_lines",
    "read_prompt_file",
    "redact",
    "run_info",
    "schedule_detail",
    "schedule_info",
    "status_of",
    "validate_run_record",
    "validate_schedule",
    "validate_state_update",
]
