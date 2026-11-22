"""The schedule trigger math of the Rust core (Spec 32, sections 7.3 to 7.5 and 8.1).

Every required vector and refusal of section 7.5, the frequency and never rules, the daylight-saving
rules, and the `count`, `time`, `interval` and `kind` refusals of the binding.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core, errors

HANOI = "Asia/Ho_Chi_Minh"
NEW_YORK = "America/New_York"

VECTORS = [
    (
        "cron",
        "0 9 * * 1-5",
        HANOI,
        "",
        "2026-11-22T00:00:00Z",
        5,
        [
            "2026-11-23T02:00:00Z",
            "2026-11-24T02:00:00Z",
            "2026-11-25T02:00:00Z",
            "2026-11-26T02:00:00Z",
            "2026-11-27T02:00:00Z",
        ],
    ),
    (
        "cron",
        "30 2 * * *",
        NEW_YORK,
        "",
        "2027-03-13T12:00:00Z",
        2,
        ["2027-03-14T07:30:00Z", "2027-03-15T06:30:00Z"],
    ),
    (
        "cron",
        "30 1 * * *",
        NEW_YORK,
        "",
        "2027-11-06T12:00:00Z",
        2,
        ["2027-11-07T05:30:00Z", "2027-11-08T06:30:00Z"],
    ),
    (
        "cron",
        "0 9 13 * 5",
        "UTC",
        "",
        "2026-11-12T00:00:00Z",
        6,
        [
            "2026-11-13T09:00:00Z",
            "2026-11-20T09:00:00Z",
            "2026-11-27T09:00:00Z",
            "2026-12-04T09:00:00Z",
            "2026-12-11T09:00:00Z",
            "2026-12-13T09:00:00Z",
        ],
    ),
    (
        "cron",
        "0 0 29 2 *",
        "UTC",
        "",
        "2026-01-01T00:00:00Z",
        1,
        ["2028-02-29T00:00:00Z"],
    ),
    (
        "interval",
        "30",
        "",
        "2026-11-22T05:00:00Z",
        "2026-11-22T05:45:00Z",
        2,
        ["2026-11-22T06:00:00Z", "2026-11-22T06:30:00Z"],
    ),
    (
        "interval",
        "30",
        "",
        "2026-11-22T05:00:00Z",
        "2026-11-22T06:00:00Z",
        1,
        ["2026-11-22T06:30:00Z"],
    ),
    (
        "once",
        "2026-12-01T02:00:00Z",
        "",
        "",
        "2026-11-22T05:00:00Z",
        1,
        ["2026-12-01T02:00:00Z"],
    ),
    (
        "once",
        "2026-12-01T02:00:00Z",
        "",
        "",
        "2026-12-01T02:00:00Z",
        1,
        [],
    ),
]

CRON_REFUSALS = [
    ("*/2 * * * *", "cron-frequency"),
    ("0,2 9 * * *", "cron-frequency"),
    ("58,1 9,10 * * *", "cron-frequency"),
    ("0 0 31 2 *", "cron-never"),
    ("60 * * * *", "cron-field"),
    ("5-1 * * * *", "cron-field"),
    ("*/0 * * * *", "cron-field"),
    ("* * * *", "cron-syntax"),
    ("0 9 * * MON", "cron-syntax"),
]


@pytest.mark.parametrize(
    ("kind", "spec", "timezone", "anchor", "after", "count", "expected"), VECTORS
)
def test_spec_vectors(
    kind: str, spec: str, timezone: str, anchor: str, after: str, count: int, expected: list[str]
) -> None:
    assert _core.schedule_next(kind, spec, timezone, anchor, after, count) == expected


def test_horizon_returns_fewer_results() -> None:
    assert _core.schedule_next(
        "cron", "0 0 29 2 *", "UTC", "", "2026-01-01T00:00:00Z", 3
    ) == ["2028-02-29T00:00:00Z", "2032-02-29T00:00:00Z"]


def test_once_returns_at_most_one_time() -> None:
    assert _core.schedule_next(
        "once", "2026-12-01T02:00:00Z", "", "", "2026-11-22T05:00:00Z", 10
    ) == ["2026-12-01T02:00:00Z"]


@pytest.mark.parametrize(("expression", "reason"), CRON_REFUSALS)
def test_cron_refusals_start_with_the_reason(expression: str, reason: str) -> None:
    with pytest.raises(errors.ConfigError) as caught:
        _core.schedule_check("cron", expression, "UTC")
    assert str(caught.value).startswith(f"{reason}: "), str(caught.value)
    with pytest.raises(errors.ConfigError) as caught:
        _core.schedule_next("cron", expression, "UTC", "", "2026-11-22T00:00:00Z", 1)
    assert str(caught.value).startswith(f"{reason}: "), str(caught.value)


def test_single_minute_in_two_hours_is_accepted() -> None:
    assert _core.schedule_check("cron", "55 9,10 * * *", "UTC") == 2


def test_unknown_time_zone_is_refused() -> None:
    with pytest.raises(errors.ConfigError) as caught:
        _core.schedule_check("cron", "0 9 * * *", "Mars/Base")
    assert str(caught.value).startswith("timezone: "), str(caught.value)


@pytest.mark.parametrize(
    ("kind", "spec", "timezone", "expected"),
    [
        ("once", "2026-12-01T02:00:00Z", "", 1),
        ("interval", "5", "", 288),
        ("interval", "30", "", 48),
        ("interval", "1440", "", 1),
        ("cron", "0 9 * * 1-5", "UTC", 1),
        ("cron", "*/5 * * * *", "UTC", 288),
        ("cron", "0 0-23/2 * * *", "UTC", 12),
    ],
)
def test_schedule_check_returns_fires_per_day(
    kind: str, spec: str, timezone: str, expected: int
) -> None:
    assert _core.schedule_check(kind, spec, timezone) == expected


@pytest.mark.parametrize(
    ("local", "timezone", "expected"),
    [
        ("2026-11-22T09:00:00", HANOI, "2026-11-22T02:00:00Z"),
        # Spring-forward gap: 02:30 does not exist and uses the offset before the transition.
        ("2027-03-14T02:30:00", NEW_YORK, "2027-03-14T07:30:00Z"),
        # Fall-back fold: 01:30 happens twice and the earlier instant wins.
        ("2027-11-07T01:30:00", NEW_YORK, "2027-11-07T05:30:00Z"),
    ],
)
def test_local_to_utc(local: str, timezone: str, expected: str) -> None:
    assert _core.schedule_local_to_utc(local, timezone) == expected


@pytest.mark.parametrize(
    ("utc", "timezone", "expected"),
    [
        ("2026-11-22T02:00:00Z", HANOI, "2026-11-22T09:00:00"),
        ("2027-03-14T07:30:00Z", NEW_YORK, "2027-03-14T03:30:00"),
        ("2027-11-07T05:30:00Z", NEW_YORK, "2027-11-07T01:30:00"),
        ("2027-11-07T06:30:00Z", NEW_YORK, "2027-11-07T01:30:00"),
        ("2027-11-08T06:30:00Z", NEW_YORK, "2027-11-08T01:30:00"),
    ],
)
def test_utc_to_local(utc: str, timezone: str, expected: str) -> None:
    assert _core.schedule_utc_to_local(utc, timezone) == expected


@pytest.mark.parametrize("count", [0, -1, 1001])
def test_count_refusal(count: int) -> None:
    with pytest.raises(errors.ConfigError) as caught:
        _core.schedule_next(
            "once", "2026-12-01T02:00:00Z", "", "", "2026-11-22T05:00:00Z", count
        )
    assert str(caught.value).startswith("count: "), str(caught.value)


TIME_REFUSALS = [
    lambda: _core.schedule_next(
        "once", "2026-12-01 02:00:00", "", "", "2026-11-22T05:00:00Z", 1
    ),
    lambda: _core.schedule_next("once", "2026-12-01T02:00:00Z", "", "", "tomorrow", 1),
    lambda: _core.schedule_next(
        "interval", "30", "", "2026-11-22T05:00:00", "2026-11-22T05:45:00Z", 1
    ),
    lambda: _core.schedule_local_to_utc("2026-11-22 09:00:00", HANOI),
    lambda: _core.schedule_local_to_utc("2026-11-22T09:00:00Z", HANOI),
    lambda: _core.schedule_utc_to_local("2026-11-22T09:00:00", HANOI),
]


@pytest.mark.parametrize("call", TIME_REFUSALS)
def test_time_refusal(call: Callable[[], object]) -> None:
    with pytest.raises(errors.ConfigError) as caught:
        call()
    assert str(caught.value).startswith("time: "), str(caught.value)


@pytest.mark.parametrize("spec", ["3", "0", "43201", "abc", "30.5", ""])
def test_interval_refusal(spec: str) -> None:
    with pytest.raises(errors.ConfigError) as caught:
        _core.schedule_check("interval", spec, "")
    assert str(caught.value).startswith("interval: "), str(caught.value)


def test_kind_refusal() -> None:
    with pytest.raises(errors.ConfigError) as caught:
        _core.schedule_check("weekly", "x", "")
    assert str(caught.value).startswith("kind: "), str(caught.value)


def test_timezone_is_validated_when_given_for_once_and_interval() -> None:
    assert _core.schedule_check("once", "2026-12-01T02:00:00Z", HANOI) == 1
    with pytest.raises(errors.ConfigError) as caught:
        _core.schedule_check("interval", "30", "Mars/Base")
    assert str(caught.value).startswith("timezone: "), str(caught.value)
