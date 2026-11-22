"""The user-input grammar of schedules (Spec 32 section 10.2).

Every valid and invalid row of the grammar table, the trigger texts of section 7.3, the wrapper
that maps a Rust core refusal to ``ScheduleInvalid``, and the preview helpers.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from vector_trading.services.bots.errors import ScheduleInvalid
from vector_trading.services.bots.triggers import (
    TriggerInput,
    build_trigger,
    fires_per_day,
    local_text,
    next_runs,
    parse_count,
    parse_minutes,
    parse_now,
    trigger_text,
)

HANOI = "Asia/Ho_Chi_Minh"
NOW = datetime(2026, 11, 22, 5, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "minimum", "maximum", "reason", "expected"),
    [
        ("5m", 5, 43_200, "interval", 5),
        ("30m", 5, 43_200, "interval", 30),
        ("2h", 5, 43_200, "interval", 120),
        ("1d", 5, 43_200, "interval", 1440),
        ("43200m", 5, 43_200, "interval", 43_200),
        ("6h", 5, 10_080, "duration", 360),
        ("7d", 5, 10_080, "duration", 10_080),
        ("30m", 1, 240, "duration", 30),
        ("240m", 1, 240, "duration", 240),
    ],
)
def test_parse_minutes_valid(
    text: str, minimum: int, maximum: int, reason: str, expected: int
) -> None:
    assert parse_minutes(text, minimum=minimum, maximum=maximum, reason=reason) == expected


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("", "interval"),
        ("0m", "interval"),
        ("5", "interval"),
        ("1w", "interval"),
        ("30 m", "interval"),
        ("30M", "interval"),
        ("-5m", "interval"),
        ("1234567m", "interval"),
        ("4m", "interval"),
        ("43201m", "interval"),
        ("4m", "duration"),
        ("10081m", "duration"),
        ("0m", "duration"),
        ("241m", "duration"),
    ],
)
def test_parse_minutes_invalid(text: str, reason: str) -> None:
    if reason == "duration":
        minimum, maximum = (
            (5, 10_080) if text.endswith("d") or text in ("4m", "10081m") else (1, 240)
        )
    else:
        minimum, maximum = 5, 43_200
    with pytest.raises(ScheduleInvalid) as caught:
        parse_minutes(text, minimum=minimum, maximum=maximum, reason=reason)
    assert caught.value.reason == reason


def test_build_trigger_local_time_uses_the_zone() -> None:
    trigger = build_trigger(
        TriggerInput(at="2026-12-01 09:00", tz=HANOI),
        now=NOW,
        default_timezone="UTC",
    )
    assert trigger == {
        "kind": "once",
        "at": "2026-12-01T02:00:00Z",
        "timezone": HANOI,
    }


def test_build_trigger_accepts_t_and_drops_seconds() -> None:
    trigger = build_trigger(
        TriggerInput(at="2026-12-01T09:00:45", tz=HANOI),
        now=NOW,
        default_timezone="UTC",
    )
    assert trigger["at"] == "2026-12-01T02:00:00Z"


@pytest.mark.parametrize(
    ("text", "tz", "expected"),
    [
        ("2026-12-01T02:00:00Z", None, "2026-12-01T02:00:00Z"),
        ("2026-12-01T09:00:00+07:00", HANOI, "2026-12-01T02:00:00Z"),
        ("2026-12-01T02:00-05:00", "UTC", "2026-12-01T07:00:00Z"),
        ("2026-12-01 02:00", "UTC", "2026-12-01T02:00:00Z"),
    ],
)
def test_build_trigger_absolute_times(text: str, tz: str | None, expected: str) -> None:
    trigger = build_trigger(TriggerInput(at=text, tz=tz), now=NOW, default_timezone="UTC")
    assert trigger["kind"] == "once"
    assert trigger["at"] == expected
    assert trigger["timezone"] == ("UTC" if tz is None else tz)


def test_build_trigger_interval_anchors_at_the_minute() -> None:
    trigger = build_trigger(
        TriggerInput(every="2h"), now=NOW.replace(second=37, microsecond=12), default_timezone="UTC"
    )
    assert trigger == {"kind": "interval", "minutes": 120, "anchor": "2026-11-22T05:00:00Z"}


def test_build_trigger_cron_uses_the_default_zone() -> None:
    trigger = build_trigger(TriggerInput(cron="0 9 * * 1-5"), now=NOW, default_timezone=HANOI)
    assert trigger == {"kind": "cron", "cron": "0 9 * * 1-5", "timezone": HANOI}


@pytest.mark.parametrize(
    ("spec", "reason"),
    [
        (TriggerInput(), "trigger"),
        (TriggerInput(at="2026-12-01 09:00", every="1h"), "trigger"),
        (TriggerInput(every="30m", tz=HANOI), "options"),
        (TriggerInput(tz=HANOI), "trigger"),
        (TriggerInput(at="tomorrow"), "time"),
        (TriggerInput(at="2026-13-01 09:00"), "time"),
        (TriggerInput(at="2026-12-01 09:00", tz="Mars/Base"), "timezone"),
        (TriggerInput(cron="0 9 * * *", tz=""), "timezone"),
        (TriggerInput(cron="* * * *", tz="UTC"), "cron-syntax"),
        (TriggerInput(cron="*/2 * * * *", tz="UTC"), "cron-frequency"),
        (TriggerInput(cron="60 * * * *", tz="UTC"), "cron-field"),
        (TriggerInput(cron="0 0 31 2 *", tz="UTC"), "cron-never"),
        (TriggerInput(every="4m"), "interval"),
    ],
)
def test_build_trigger_refusals(spec: TriggerInput, reason: str) -> None:
    with pytest.raises(ScheduleInvalid) as caught:
        build_trigger(spec, now=NOW, default_timezone="UTC")
    assert caught.value.reason == reason


@pytest.mark.parametrize(
    ("text", "tz"),
    [
        ("2026-11-22 12:00", HANOI),
        ("2026-11-22T05:00Z", None),
        ("2026-11-22T05:00:00Z", None),
        ("2020-01-01 00:00", "UTC"),
    ],
)
def test_build_trigger_refuses_a_past_once(text: str, tz: str | None) -> None:
    with pytest.raises(ScheduleInvalid) as caught:
        build_trigger(TriggerInput(at=text, tz=tz), now=NOW, default_timezone="UTC")
    assert caught.value.reason == "past"


def test_trigger_text_once() -> None:
    assert (
        trigger_text({"kind": "once", "at": "2026-12-01T02:00:00Z", "timezone": HANOI})
        == "once at 2026-12-01 09:00 (Asia/Ho_Chi_Minh)"
    )


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [
        (30, "every 30m"),
        (90, "every 90m"),
        (120, "every 2h"),
        (1440, "every 1d"),
        (1500, "every 25h"),
        (1501, "every 1501m"),
    ],
)
def test_trigger_text_interval(minutes: int, expected: str) -> None:
    assert (
        trigger_text({"kind": "interval", "minutes": minutes, "anchor": "2026-11-22T05:00:00Z"})
        == expected
    )


def test_trigger_text_cron() -> None:
    assert (
        trigger_text({"kind": "cron", "cron": "0 9 * * 1-5", "timezone": HANOI})
        == "cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)"
    )


@pytest.mark.parametrize(
    ("trigger", "expected"),
    [
        ({"kind": "once", "at": "2026-12-01T02:00:00Z", "timezone": HANOI}, 1),
        ({"kind": "interval", "minutes": 30, "anchor": "2026-11-22T05:00:00Z"}, 48),
        ({"kind": "interval", "minutes": 1440, "anchor": "2026-11-22T05:00:00Z"}, 1),
        ({"kind": "cron", "cron": "0 9 * * 1-5", "timezone": "UTC"}, 1),
        ({"kind": "cron", "cron": "*/5 * * * *", "timezone": "UTC"}, 288),
    ],
)
def test_fires_per_day(trigger: dict[str, object], expected: int) -> None:
    assert fires_per_day(trigger) == expected


def test_next_runs_are_strictly_after_the_input() -> None:
    trigger = {"kind": "interval", "minutes": 30, "anchor": "2026-11-22T05:00:00Z"}
    assert next_runs(trigger, datetime(2026, 11, 22, 6, 0, tzinfo=UTC), 2) == [
        "2026-11-22T06:30:00Z",
        "2026-11-22T07:00:00Z",
    ]
    assert next_runs(trigger, datetime(2026, 11, 22, 5, 45, tzinfo=UTC), 2) == [
        "2026-11-22T06:00:00Z",
        "2026-11-22T06:30:00Z",
    ]


def test_next_runs_cron_vector() -> None:
    trigger = {"kind": "cron", "cron": "0 9 * * 1-5", "timezone": HANOI}
    assert next_runs(trigger, datetime(2026, 11, 22, tzinfo=UTC), 2) == [
        "2026-11-23T02:00:00Z",
        "2026-11-24T02:00:00Z",
    ]


def test_next_runs_once() -> None:
    trigger = {"kind": "once", "at": "2026-12-01T02:00:00Z", "timezone": HANOI}
    assert next_runs(trigger, NOW, 5) == ["2026-12-01T02:00:00Z"]
    assert next_runs(trigger, datetime(2026, 12, 1, 2, tzinfo=UTC), 5) == []
    assert next_runs(trigger, NOW, 0) == []


def test_local_text() -> None:
    assert local_text("2026-11-23T02:00:00Z", HANOI) == "2026-11-23 09:00"
    assert local_text("2026-11-23T02:00:00Z", "UTC") == "2026-11-23 02:00"


def test_core_refusal_becomes_a_schedule_refusal() -> None:
    with pytest.raises(ScheduleInvalid) as caught:
        fires_per_day({"kind": "cron", "cron": "0 9 * * MON", "timezone": "UTC"})
    assert caught.value.reason == "cron-syntax"
    assert not str(caught.value).startswith("cron-syntax: ")


def test_parse_now() -> None:
    assert parse_now("2026-11-22T05:00:00Z") == NOW
    with pytest.raises(ScheduleInvalid) as caught:
        parse_now("2026-11-22 05:00")
    assert caught.value.reason == "time"


@pytest.mark.parametrize(("text", "expected"), [("1", 1), ("5", 5), ("20", 20)])
def test_parse_count_valid(text: str, expected: int) -> None:
    assert parse_count(text) == expected


@pytest.mark.parametrize("text", ["0", "21", "-1", "five", ""])
def test_parse_count_invalid(text: str) -> None:
    with pytest.raises(ScheduleInvalid) as caught:
        parse_count(text)
    assert caught.value.reason == "count"
