"""User input parsing for schedule triggers and durations (Spec 32 sections 7.3 and 10.2).

The trigger math itself is the Rust core (``vector_trading._core``); this module turns the text a
user typed into the trigger objects of section 7.3, maps every core refusal to a
:class:`ScheduleInvalid` with the core's reason, and renders the trigger texts every client shows.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, Final, TypeVar

from vector_trading import _core
from vector_trading.errors import ConfigError
from vector_trading.services.bots.errors import ScheduleInvalid

_T = TypeVar("_T")

#: ``--every``, ``--catchup`` and ``--timeout``: a whole number and ``m``, ``h`` or ``d``.
_DURATION_RE: Final = re.compile(r"\A([1-9][0-9]{0,5})([mhd])\Z", re.ASCII)

#: ``--at``: a date, a space or ``T``, a time with optional seconds, and an optional offset.
_AT_RE: Final = re.compile(
    r"\A(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})(?::(\d{2}))?(Z|[+-]\d{2}:\d{2})?\Z",
    re.ASCII,
)

#: ``--now``: a UTC timestamp with seconds.
_UTC_RE: Final = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", re.ASCII)

#: ``--count``: a small whole number.
_COUNT_RE: Final = re.compile(r"\A[0-9]+\Z", re.ASCII)


@dataclass(frozen=True)
class TriggerInput:
    """The trigger options as the user typed them (Spec 32 section 10.2)."""

    at: str | None = None
    every: str | None = None
    cron: str | None = None
    tz: str | None = None


def _call_core(function: Callable[..., _T], *args: Any) -> _T:
    """Call a Rust function and map its ``ConfigError`` to :class:`ScheduleInvalid`."""
    try:
        return function(*args)
    except ConfigError as exc:
        text = str(exc)
        reason, separator, message = text.partition(": ")
        if separator:
            raise ScheduleInvalid(message, reason=reason) from None
        raise ScheduleInvalid(text, reason="time") from None


def _format_utc(value: datetime) -> str:
    """Format an aware datetime as UTC ``YYYY-MM-DDTHH:MM:SSZ``."""
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc(text: str) -> datetime:
    """Parse a UTC timestamp with seconds, or raise ``ScheduleInvalid`` reason ``time``."""
    if not isinstance(text, str) or _UTC_RE.match(text) is None:
        raise ScheduleInvalid(
            f"invalid time '{text}': use YYYY-MM-DDTHH:MM:SSZ",
            reason="time",
        )
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        raise ScheduleInvalid(
            f"invalid time '{text}': use YYYY-MM-DDTHH:MM:SSZ",
            reason="time",
        ) from None


def _minute(value: datetime) -> datetime:
    """Truncate an aware datetime to its whole minute."""
    return value.astimezone(UTC).replace(second=0, microsecond=0)


def _check_timezone(name: str) -> None:
    """Validate an IANA zone through the Rust core."""
    if not isinstance(name, str) or name == "":
        raise ScheduleInvalid(
            "the time zone must be a name such as Asia/Ho_Chi_Minh", reason="timezone"
        )
    _call_core(_core.schedule_check, "once", "2000-01-01T00:00:00Z", name)


def parse_minutes(text: str, *, minimum: int, maximum: int, reason: str) -> int:
    """Parse a duration such as ``30m``, ``6h`` or ``1d`` into minutes (Spec 32 section 10.2)."""
    match = _DURATION_RE.match(text) if isinstance(text, str) else None
    if match is None:
        raise ScheduleInvalid(
            f"invalid duration '{text}': use a number followed by m, h or d (for example 30m)",
            reason=reason,
        )
    factor = {"m": 1, "h": 60, "d": 1440}[match.group(2)]
    minutes = int(match.group(1)) * factor
    if not minimum <= minutes <= maximum:
        raise ScheduleInvalid(
            f"the duration '{text}' is outside {minimum} to {maximum} minutes",
            reason=reason,
        )
    return minutes


def parse_count(text: str) -> int:
    """Parse ``--count``: 1 to 20 (Spec 32 section 10.2)."""
    if not isinstance(text, str) or _COUNT_RE.match(text) is None or not 1 <= int(text) <= 20:
        raise ScheduleInvalid(f"invalid count '{text}': use 1 to 20", reason="count")
    return int(text)


def parse_now(text: str) -> datetime:
    """Parse ``--now``: a UTC timestamp with seconds (Spec 32 section 10.2)."""
    return _parse_utc(text)


def _parse_at(text: str, zone: str) -> datetime:
    """Parse ``--at`` into an aware UTC datetime with seconds zero."""
    match = _AT_RE.match(text) if isinstance(text, str) else None
    if match is None:
        raise ScheduleInvalid(
            f"invalid time '{text}': use YYYY-MM-DD HH:MM with an optional time zone offset",
            reason="time",
        )
    year, month, day, hour, minute, second, offset = match.groups()
    seconds = 0 if second is None else int(second)
    if seconds > 59:
        raise ScheduleInvalid(f"invalid time '{text}': the seconds are out of range", reason="time")
    try:
        base = datetime(int(year), int(month), int(day), int(hour), int(minute), tzinfo=UTC)
    except ValueError:
        raise ScheduleInvalid(
            f"invalid time '{text}': the date or time is out of range", reason="time"
        ) from None
    if offset is None:
        local = f"{year}-{month}-{day}T{hour}:{minute}:00"
        utc_text = _call_core(_core.schedule_local_to_utc, local, zone)
        return _parse_utc(utc_text)
    _check_timezone(zone)
    if offset == "Z":
        absolute = base
    else:
        sign = 1 if offset[0] == "+" else -1
        offset_hour = int(offset[1:3])
        offset_minute = int(offset[4:6])
        if offset_hour > 23 or offset_minute > 59:
            raise ScheduleInvalid(
                f"invalid time '{text}': the offset is out of range", reason="time"
            )
        absolute = base.replace(
            tzinfo=timezone(sign * timedelta(hours=offset_hour, minutes=offset_minute))
        )
    return _minute(absolute)


def build_trigger(spec: TriggerInput, *, now: datetime, default_timezone: str) -> dict[str, Any]:
    """Turn ``--at``, ``--every`` or ``--cron`` into the trigger object of section 7.3."""
    given = sum(value is not None for value in (spec.at, spec.every, spec.cron))
    if given != 1:
        raise ScheduleInvalid(
            "give exactly one of --at, --every or --cron",
            reason="trigger",
        )
    if spec.tz is not None and spec.at is None and spec.cron is None:
        raise ScheduleInvalid("--tz is allowed only with --at or --cron", reason="options")
    zone = default_timezone if spec.tz is None else spec.tz
    if spec.every is not None:
        minutes = parse_minutes(spec.every, minimum=5, maximum=43_200, reason="interval")
        return {
            "kind": "interval",
            "minutes": minutes,
            "anchor": _format_utc(_minute(now)),
        }
    if spec.cron is not None:
        _call_core(_core.schedule_check, "cron", spec.cron, zone)
        return {"kind": "cron", "cron": spec.cron, "timezone": zone}
    if spec.at is None:
        raise ScheduleInvalid("give exactly one of --at, --every or --cron", reason="trigger")
    at = _parse_at(spec.at, zone)
    if at <= _minute(now):
        raise ScheduleInvalid(
            f"the time {local_text(_format_utc(at), zone)} has passed; set a future time",
            reason="past",
        )
    return {"kind": "once", "at": _format_utc(at), "timezone": zone}


def _trigger_spec(trigger: Mapping[str, Any]) -> tuple[str, str, str, str]:
    """Return ``(kind, spec, timezone, anchor)`` for the Rust core."""
    kind = trigger["kind"]
    if kind == "once":
        return "once", str(trigger["at"]), str(trigger.get("timezone", "")), ""
    if kind == "interval":
        return "interval", str(trigger["minutes"]), "", str(trigger["anchor"])
    return "cron", str(trigger["cron"]), str(trigger["timezone"]), ""


def next_runs(trigger: Mapping[str, Any], after: datetime, count: int) -> list[str]:
    """The next ``count`` fire times strictly after ``after`` (Spec 32 section 10.2)."""
    if count <= 0:
        return []
    kind, spec, zone, anchor = _trigger_spec(trigger)
    return _call_core(
        _core.schedule_next,
        kind,
        spec,
        zone,
        anchor,
        _format_utc(after),
        count,
    )


def fires_per_day(trigger: Mapping[str, Any]) -> int:
    """Fire times per day of a trigger (Spec 32 section 10.2)."""
    kind, spec, zone, _anchor = _trigger_spec(trigger)
    return _call_core(_core.schedule_check, kind, spec, zone)


def local_text(utc: str, timezone: str) -> str:
    """Render a UTC time as ``YYYY-MM-DD HH:MM`` in ``timezone`` (Spec 32 section 10.2)."""
    converted = _call_core(_core.schedule_utc_to_local, utc, timezone)
    return converted[:16].replace("T", " ")


def trigger_text(trigger: Mapping[str, Any]) -> str:
    """The trigger text every client shows (Spec 32 section 7.3)."""
    kind = trigger["kind"]
    if kind == "once":
        zone = str(trigger["timezone"])
        return f"once at {local_text(str(trigger['at']), zone)} ({zone})"
    if kind == "interval":
        minutes = int(trigger["minutes"])
        if minutes % 1440 == 0:
            return f"every {minutes // 1440}d"
        if minutes % 60 == 0:
            return f"every {minutes // 60}h"
        return f"every {minutes}m"
    return f"cron {trigger['cron']} ({trigger['timezone']})"


__all__ = [
    "TriggerInput",
    "build_trigger",
    "fires_per_day",
    "local_text",
    "next_runs",
    "parse_count",
    "parse_minutes",
    "parse_now",
    "trigger_text",
]
