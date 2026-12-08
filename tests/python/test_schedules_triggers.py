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
    repeat_cron,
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
        == "Once on 2026-12-01 at 09:00 (Asia/Ho_Chi_Minh)"
    )


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [
        (30, "Every 30 minutes"),
        (90, "Every 90 minutes"),
        (60, "Every hour"),
        (120, "Every 2 hours"),
        (1440, "Every day"),
        (2880, "Every 2 days"),
        (1500, "Every 25 hours"),
        (1501, "Every 1501 minutes"),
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
        == "Cron 0 9 * * 1-5 (Asia/Ho_Chi_Minh)"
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


def repeat(
    kind: str,
    *,
    time: str = "08:00",
    days: list[int] | None = None,
    month_day: int | None = None,
    zone: str = HANOI,
) -> dict[str, object]:
    return {
        "kind": "repeat",
        "repeat": kind,
        "time": time,
        "days": [] if days is None else days,
        "month_day": month_day,
        "timezone": zone,
    }


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        (TriggerInput(repeat="daily", time="8:05"), repeat("daily", time="08:05")),
        (TriggerInput(repeat="weekdays", time="23:59"), repeat("weekdays", time="23:59")),
        (
            TriggerInput(repeat="weekly", time="00:00", days="wed,MON,0"),
            repeat("weekly", time="00:00", days=[0, 1, 3]),
        ),
        (
            TriggerInput(repeat="weekly", time="08:00", days="sat,6"),
            None,
        ),
        (
            TriggerInput(repeat="monthly", time="08:00", month_day=31),
            repeat("monthly", month_day=31),
        ),
    ],
)
def test_build_trigger_repeat(spec: TriggerInput, expected: dict[str, object] | None) -> None:
    if expected is None:
        # ``sat`` and ``6`` are the same day: each is given once.
        with pytest.raises(ScheduleInvalid) as caught:
            build_trigger(spec, now=NOW, default_timezone=HANOI)
        assert caught.value.reason == "repeat"
        return
    assert build_trigger(spec, now=NOW, default_timezone=HANOI) == expected


def test_build_trigger_repeat_takes_tz() -> None:
    trigger = build_trigger(
        TriggerInput(repeat="daily", time="09:00", tz="America/New_York"),
        now=NOW,
        default_timezone="UTC",
    )
    assert trigger["timezone"] == "America/New_York"


@pytest.mark.parametrize(
    ("spec", "reason"),
    [
        (TriggerInput(repeat="daily"), "repeat"),
        (TriggerInput(repeat="hourly", time="08:00"), "repeat"),
        (TriggerInput(repeat="daily", time="24:00"), "time"),
        (TriggerInput(repeat="daily", time="08:60"), "time"),
        (TriggerInput(repeat="daily", time="8"), "time"),
        (TriggerInput(repeat="daily", time="08:00\n"), "time"),
        (TriggerInput(repeat="weekly", time="08:00"), "repeat"),
        (TriggerInput(repeat="weekly", time="08:00", days=""), "repeat"),
        (TriggerInput(repeat="weekly", time="08:00", days="mon,"), "repeat"),
        (TriggerInput(repeat="weekly", time="08:00", days="7"), "repeat"),
        (TriggerInput(repeat="weekly", time="08:00", days="monday"), "repeat"),
        (TriggerInput(repeat="weekly", time="08:00", days="mon,mon"), "repeat"),
        (TriggerInput(repeat="daily", time="08:00", days="mon"), "repeat"),
        (TriggerInput(repeat="monthly", time="08:00"), "repeat"),
        (TriggerInput(repeat="monthly", time="08:00", month_day=0), "repeat"),
        (TriggerInput(repeat="monthly", time="08:00", month_day=32), "repeat"),
        (TriggerInput(repeat="weekdays", time="08:00", month_day=1), "repeat"),
        (TriggerInput(repeat="daily", time="08:00", tz="Mars/Base"), "timezone"),
        (TriggerInput(repeat="daily", time="08:00", cron="0 9 * * *"), "trigger"),
        (TriggerInput(every="30m", time="08:00"), "options"),
        (TriggerInput(cron="0 9 * * *", days="mon"), "options"),
        (TriggerInput(at="2026-12-01 09:00", month_day=1), "options"),
        (TriggerInput(time="08:00"), "trigger"),
    ],
)
def test_build_trigger_repeat_refusals(spec: TriggerInput, reason: str) -> None:
    with pytest.raises(ScheduleInvalid) as caught:
        build_trigger(spec, now=NOW, default_timezone="UTC")
    assert caught.value.reason == reason


@pytest.mark.parametrize(
    ("trigger", "expected"),
    [
        (repeat("daily", time="08:05"), "5 8 * * *"),
        (repeat("weekdays"), "0 8 * * 1-5"),
        (repeat("weekly", days=[0, 1, 3]), "0 8 * * 0,1,3"),
        (repeat("monthly", time="23:59", month_day=15), "59 23 15 * *"),
    ],
)
def test_repeat_cron(trigger: dict[str, object], expected: str) -> None:
    assert repeat_cron(trigger) == expected


@pytest.mark.parametrize(
    ("trigger", "expected"),
    [
        (repeat("daily"), "Every day at 08:00"),
        (repeat("weekdays"), "Every weekday at 08:00"),
        (repeat("weekly", days=[1]), "Every Monday at 08:00"),
        (repeat("weekly", days=[1, 3]), "Every Monday and Wednesday at 08:00"),
        (repeat("weekly", days=[0, 1, 5]), "Every Monday, Friday and Sunday at 08:00"),
        (
            repeat("weekly", days=[0, 1, 2, 3, 4, 5, 6]),
            "Every Monday, Tuesday, Wednesday, Thursday, Friday, Saturday and Sunday at 08:00",
        ),
        (repeat("monthly", month_day=15), "Every month on day 15 at 08:00"),
    ],
)
def test_trigger_text_repeat(trigger: dict[str, object], expected: str) -> None:
    assert trigger_text(trigger) == f"{expected} ({HANOI})"


def test_repeat_fires_through_the_cron_engine() -> None:
    assert fires_per_day(repeat("weekly", days=[1])) == 1
    assert next_runs(repeat("weekdays", time="09:00"), datetime(2026, 11, 22, tzinfo=UTC), 2) == [
        "2026-11-23T02:00:00Z",
        "2026-11-24T02:00:00Z",
    ]


def test_a_monthly_repeat_on_day_31_skips_the_short_months() -> None:
    trigger = repeat("monthly", month_day=31, zone="UTC")
    assert next_runs(trigger, datetime(2027, 1, 1, tzinfo=UTC), 4) == [
        "2027-01-31T08:00:00Z",
        "2027-03-31T08:00:00Z",
        "2027-05-31T08:00:00Z",
        "2027-07-31T08:00:00Z",
    ]
