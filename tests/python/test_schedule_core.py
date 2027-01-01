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
        _core.schedule_next("once", "2026-12-01T02:00:00Z", "", "", "2026-11-22T05:00:00Z", count)
    assert str(caught.value).startswith("count: "), str(caught.value)


TIME_REFUSALS = [
    lambda: _core.schedule_next("once", "2026-12-01 02:00:00", "", "", "2026-11-22T05:00:00Z", 1),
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


# -- schedules file v2 (Spec 32 section 7.2) -----------------------------------------------------

#: The last commit whose ``schedule_model.py`` reads only ``vt.schedules.v1``.
V1_COMMIT = "ef2e43a934cd2d90965f2cb62fbeba1c084cf507"

V1_FILE = {
    "schema": "vt.schedules.v1",
    "bot_id": "analyst",
    "schedules": [
        {
            "id": "morning-report",
            "name": "Morning report",
            "prompt": "Write the morning report of yesterday's runs into files/reports/.",
            "trigger": {
                "kind": "repeat",
                "repeat": "weekdays",
                "time": "09:00",
                "days": [],
                "month_day": None,
                "timezone": HANOI,
            },
            "enabled": True,
            "harness": "claude",
            "model": "sonnet",
            "reasoning": None,
            "misfire": "run-once",
            "catchup_minutes": 360,
            "timeout_minutes": 30,
            "created_at": "2026-11-22T05:00:00Z",
            "updated_at": "2026-11-22T05:00:00Z",
            "created_by": "user",
            "state": {
                "next_run_at": "2026-11-23T02:00:00Z",
                "done": False,
                "last_run_id": None,
                "last_status": None,
                "last_started_at": None,
                "last_finished_at": None,
            },
        }
    ],
}


def _v1_loader(monkeypatch: pytest.MonkeyPatch) -> Callable[..., object]:
    """The ``load_schedules_file`` of the v1 build, taken from the history of this repository."""
    import shutil
    import subprocess
    import sys
    import types
    from pathlib import Path

    git = shutil.which("git")
    root = Path(__file__).resolve().parents[2]
    if git is None:
        pytest.skip("git is not installed")
    shown = subprocess.run(
        [git, "show", f"{V1_COMMIT}:vector_trading/services/bots/schedule_model.py"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if shown.returncode != 0:
        pytest.skip("the v1 commit is not in this checkout's history")
    module = types.ModuleType("schedule_model_v1")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    # That build had the harnesses in the core, and it asks this name for them.
    from vector_trading.services.chat import harness_registry, harnesses

    names = dict.fromkeys(harness_registry.listed_names())
    monkeypatch.setattr(harnesses, "KNOWN_DRIVERS", names, raising=False)
    exec(compile(shown.stdout, "schedule_model_v1.py", "exec"), module.__dict__)  # noqa: S102
    loader = module.__dict__["load_schedules_file"]
    assert callable(loader)
    return loader  # type: ignore[no-any-return]


def test_a_v1_file_reads_and_is_written_back_as_v2_with_identical_agent_fields() -> None:
    import json

    from vector_trading.services.bots.schedule_model import (
        SCHEDULE_FIELDS,
        dump_schedules_file,
        load_schedules_file,
    )

    raw = json.dumps(V1_FILE).encode("utf-8")
    schedules = load_schedules_file(raw, bot_id="analyst")
    assert schedules[0]["kind"] == "agent" and schedules[0]["command"] is None
    written = json.loads(dump_schedules_file("analyst", schedules))
    assert written["schema"] == "vt.schedules.v2"
    stored = written["schedules"][0]
    assert list(stored) == [k for k in SCHEDULE_FIELDS if k != "on"]  # absent: main
    original = V1_FILE["schedules"][0]
    assert isinstance(original, dict)
    assert {key: stored[key] for key in original} == original
    assert set(stored) - set(original) == {"kind", "command"}
    again = load_schedules_file(dump_schedules_file("analyst", schedules), bot_id="analyst")
    assert again == schedules


def test_the_v1_loader_refuses_a_v2_file_with_version(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from vector_trading.services.bots.errors import ScheduleInvalid
    from vector_trading.services.bots.schedule_model import dump_schedules_file, load_schedules_file

    loader = _v1_loader(monkeypatch)
    v1_raw = json.dumps(V1_FILE).encode("utf-8")
    assert loader(v1_raw, bot_id="analyst")
    v2_raw = dump_schedules_file("analyst", load_schedules_file(v1_raw, bot_id="analyst"))
    with pytest.raises(ScheduleInvalid) as caught:
        loader(v2_raw, bot_id="analyst")
    assert caught.value.reason == "version"
    future = json.loads(v2_raw)
    future["schema"] = "vt.schedules.v3"
    with pytest.raises(ScheduleInvalid) as caught:
        load_schedules_file(json.dumps(future).encode("utf-8"), bot_id="analyst")
    assert caught.value.reason == "version"


def _command_schedule(**changes: object) -> dict[str, object]:
    schedule = dict(V1_FILE["schedules"][0])  # type: ignore[index]
    schedule.update(
        {"kind": "command", "prompt": None, "command": "dnse-login", "harness": None, "model": None}
    )
    schedule.update(changes)
    return schedule


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({}, None),
        ({"prompt": "Do it."}, "prompt"),
        ({"harness": "claude"}, "harness"),
        ({"command": None}, "command"),
        ({"command": "Bad Name"}, "command"),
        ({"kind": "shell"}, "kind"),
        ({"kind": "agent"}, "command"),
    ],
)
def test_a_v2_schedule_checks_kind_prompt_and_command(
    changes: dict[str, object], field: str | None
) -> None:
    from vector_trading.services.bots.errors import ScheduleInvalid
    from vector_trading.services.bots.schedule_model import validate_schedule

    if field is None:
        checked = validate_schedule(_command_schedule())
        assert (checked["kind"], checked["command"], checked["prompt"]) == (
            "command",
            "dnse-login",
            None,
        )
        return
    with pytest.raises(ScheduleInvalid) as caught:
        validate_schedule(_command_schedule(**changes))
    assert caught.value.reason == "file"
    assert caught.value.details["field"] == field


def test_a_v1_schedule_with_v2_keys_is_refused() -> None:
    from vector_trading.services.bots.errors import ScheduleInvalid
    from vector_trading.services.bots.schedule_model import validate_schedule

    with pytest.raises(ScheduleInvalid) as caught:
        validate_schedule(_command_schedule(), schema="vt.schedules.v1")
    assert caught.value.details["field"] == "command"


def test_run_lines_of_v1_read_as_agent_runs_and_v2_lines_carry_the_command_fields() -> None:
    from vector_trading.services.bots.schedule_model import (
        dump_run_record,
        merge_run_lines,
        validate_run_record,
    )

    v1 = (
        '{"schema":"vt.schedules.run.v1","run_id":"daily.20261122T050000Z","bot_id":"analyst",'
        '"schedule_id":"daily","trigger":"manual","actor":"user","started_at":'
        '"2026-11-22T05:00:00Z","status":"ok"}'
    )
    assert merge_run_lines([v1])[0]["kind"] == "agent"
    record = validate_run_record(
        {
            "run_id": "login.20261122T050000Z",
            "bot_id": "ops",
            "schedule_id": "login",
            "trigger": "schedule",
            "actor": "scheduler",
            "started_at": "2026-11-22T05:00:00Z",
            "status": "ok",
            "kind": "command",
            "exit_code": 0,
            "log": "logs/ops/login.20261122T050000Z.log",
        }
    )
    line = dump_run_record(record)
    assert line.startswith('{"schema":"vt.schedules.run.v2"')
    assert merge_run_lines([line])[0]["exit_code"] == 0
    for bad in ({"kind": "shell"}, {"exit_code": "0"}, {"log": "../../etc/passwd"}):
        with pytest.raises(Exception, match="field"):
            validate_run_record({**record, **bad})
