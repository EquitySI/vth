"""The scheduler tick, its misfire rules and the single-instance lock (Spec 32 sections 8.2 to
8.5, 8.9 and 8.10).

Every case runs with a fake clock and a fake ``RunExecutor``; the real executor and the child
processes are the concern of other modules. The cases are the list of section 14.1: on-time fire,
late fire, both misfire rules, overlap, capacity, the kill switch, a disabled bot, the daylight
saving days of section 7.5, the heartbeat, and an idle home.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from concurrent.futures import Future
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.bots._lock import FileLock, is_locked
from vector_trading.services.bots.paths import (
    bots_root,
    lock_path,
    schedule_file,
    scheduler_file,
    settings_file,
)
from vector_trading.services.bots.schedule_model import Claim, RunBusy, RunRequest
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.scheduler import (
    GRACE_SECONDS,
    TICK_SECONDS,
    Scheduler,
    TickReport,
    run_due,
)
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.version import __version__

BASE = datetime(2026, 11, 22, 5, 0, tzinfo=UTC)
DUE = "2026-11-22T05:30:00Z"
LOG = "vector_trading.schedules"


class Clock:
    """A clock the test moves without touching the wall clock."""

    def __init__(self, value: datetime = BASE) -> None:
        self.value = value
        self.calls = 0

    def __call__(self) -> datetime:
        self.calls += 1
        return self.value

    def set(self, value: datetime) -> None:
        self.value = value

    def advance(self, seconds: float) -> None:
        self.value = self.value + timedelta(seconds=seconds)


class SyncPool:
    """A pool that runs every submission in the calling thread, as the tests need."""

    def submit(self, function: Callable[..., Any], *args: Any, **kwargs: Any) -> Future[Any]:
        future: Future[Any] = Future()
        try:
            future.set_result(function(*args, **kwargs))
        except BaseException as exc:
            future.set_exception(exc)
        return future


def make_bot(root: Path, bot_id: str, *, enabled: bool = True) -> None:
    directory = root / bot_id
    directory.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "vt.bot.v1",
        "id": bot_id,
        "name": bot_id.capitalize(),
        "description": "",
        "kind": "bot",
        "enabled": enabled,
        "harness": {"name": None, "model": None, "reasoning": None, "extra_args": []},
        "platform_access": "read",
        "created_at": "2026-11-22T05:00:00Z",
        "updated_at": "2026-11-22T05:00:00Z",
    }
    (directory / "bot.json").write_text(json.dumps(payload), encoding="utf-8")


class FakeExecutor:
    """Records every executor call and hands out real file locks for a claim."""

    def __init__(self, lock_dir: Path, *, repair_count: int = 0) -> None:
        self.lock_dir = lock_dir
        self.repair_count = repair_count
        self.repair_calls = 0
        self.claims: list[tuple[str, int]] = []
        self.requests: list[RunRequest] = []
        self.skips: list[tuple[RunRequest, str]] = []
        self.finished: list[tuple[RunRequest, dict[str, Any]]] = []
        self.busy_reason: str | None = None
        self.capacity_refusals = 0

    def repair(self) -> int:
        self.repair_calls += 1
        return self.repair_count

    def claim(self, bot_id: str, max_slots: int) -> Claim:
        self.claims.append((bot_id, max_slots))
        if self.capacity_refusals > 0:
            self.capacity_refusals -= 1
            raise RunBusy("capacity")
        if self.busy_reason is not None:
            raise RunBusy(self.busy_reason)  # type: ignore[arg-type]
        bot_lock = FileLock(self.lock_dir / f"run-{bot_id}.lock")
        if not bot_lock.try_acquire():
            raise RunBusy("overlap")
        slot_lock = FileLock(self.lock_dir / "slot-0.lock")
        if not slot_lock.try_acquire():
            bot_lock.release()
            raise RunBusy("capacity")
        return Claim(bot_lock=bot_lock, slot_lock=slot_lock)

    def start(self, request: RunRequest, claim: Claim) -> dict[str, Any]:
        self.requests.append(request)
        return self._info(request, "running")

    def finish(self, request: RunRequest, claim: Claim, started: dict[str, Any]) -> dict[str, Any]:
        self.finished.append((request, started))
        claim.bot_lock.release()
        claim.slot_lock.release()
        return self._info(request, "ok")

    def skip(self, request: RunRequest, reason: str) -> dict[str, Any]:
        self.skips.append((request, reason))
        return self._info(request, "skipped", reason=reason)

    @staticmethod
    def _info(request: RunRequest, status: str, *, reason: str | None = None) -> dict[str, Any]:
        return {
            "run_id": f"{request.schedule_id}.20261122T053000Z",
            "bot_id": request.bot_id,
            "schedule_id": request.schedule_id,
            "status": status,
            "reason": reason,
            "due_at": request.due_at,
            "late_seconds": request.late_seconds,
            "missed_count": request.missed_count,
        }


def make_home(tmp_path: Path, *, enabled: bool = True) -> Path:
    make_bot(bots_root(tmp_path), "analyst", enabled=enabled)
    return tmp_path


def seed(
    home: Path,
    clock: Clock,
    *,
    trigger: TriggerInput | None = None,
    misfire: str = "run-once",
    catchup_minutes: int = 360,
) -> ScheduleStore:
    store = ScheduleStore(home, clock)
    store.add(
        "analyst",
        "daily",
        prompt="Write the report.",
        trigger=trigger or TriggerInput(every="30m"),
        misfire=misfire,
        catchup_minutes=catchup_minutes,
    )
    return store


def scheduler_for(home: Path, clock: Clock, executor: FakeExecutor) -> Scheduler:
    return Scheduler(home, clock, executor, host="serve", pool=SyncPool())


def state_of(home: Path, clock: Clock) -> dict[str, Any]:
    return ScheduleStore(home, clock).get("analyst", "daily")["state"]


def heartbeat(home: Path) -> dict[str, Any]:
    payload = json.loads(scheduler_file(bots_root(home)).read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


# -- the tick ----------------------------------------------------------------------------------


@pytest.mark.parametrize("late", [0, GRACE_SECONDS])
def test_a_fire_within_the_grace_window_starts_one_run_and_advances_the_state(
    tmp_path: Path, late: int
) -> None:
    home = make_home(tmp_path)
    clock = Clock()
    seed(home, clock)
    clock.set(BASE + timedelta(minutes=30, seconds=late))
    executor = FakeExecutor(tmp_path / "locks", repair_count=2)

    scheduler = scheduler_for(home, clock, executor)
    assert scheduler.try_acquire() is True
    clock.calls = 0
    try:
        report = scheduler.tick()
    finally:
        scheduler.release()

    assert clock.calls == 1
    assert report.status == "done"
    assert report.waiting == 0
    assert len(report.started) == 1
    assert report.skipped == []
    assert executor.repair_calls == 1
    assert scheduler.repaired == 2
    assert executor.claims == [("analyst", 2)]
    request = executor.requests[0]
    assert (request.home, request.bot_id, request.schedule_id) == (home, "analyst", "daily")
    assert (request.trigger, request.actor) == ("schedule", "scheduler")
    assert (request.due_at, request.late_seconds, request.missed_count) == (DUE, late, 0)
    assert executor.finished[0][0] is request
    assert executor.finished[0][1] is report.started[0]
    assert state_of(home, clock)["next_run_at"] == "2026-11-22T06:00:00Z"


def test_run_once_inside_the_catchup_window_fires_once_with_the_missed_count(
    tmp_path: Path,
) -> None:
    home = make_home(tmp_path)
    clock = Clock()
    seed(home, clock)
    clock.set(BASE + timedelta(minutes=150))
    executor = FakeExecutor(tmp_path / "locks")

    report = scheduler_for(home, clock, executor).tick()

    assert len(report.started) == 1
    assert report.skipped == []
    assert executor.requests[0].late_seconds == 120 * 60
    assert executor.requests[0].missed_count == 4
    assert state_of(home, clock)["next_run_at"] == "2026-11-22T08:00:00Z"


@pytest.mark.parametrize(
    ("misfire", "catchup_minutes", "now_minutes", "late", "missed", "next_run"),
    [
        ("run-once", 5, 40, 600, 1, "2026-11-22T06:00:00Z"),
        ("skip", 360, 60, 1_800, 2, "2026-11-22T06:30:00Z"),
    ],
)
def test_a_misfire_past_its_window_writes_one_missed_line(
    tmp_path: Path,
    misfire: str,
    catchup_minutes: int,
    now_minutes: int,
    late: int,
    missed: int,
    next_run: str,
) -> None:
    home = make_home(tmp_path)
    clock = Clock()
    seed(home, clock, misfire=misfire, catchup_minutes=catchup_minutes)
    clock.set(BASE + timedelta(minutes=now_minutes))
    executor = FakeExecutor(tmp_path / "locks")

    report = scheduler_for(home, clock, executor).tick()

    assert report.started == []
    assert len(report.skipped) == 1
    request, reason = executor.skips[0]
    assert reason == "missed"
    assert request.missed_count == missed
    assert request.late_seconds == late
    assert executor.claims == []
    assert state_of(home, clock)["next_run_at"] == next_run


@pytest.mark.parametrize(
    ("misfire", "at", "started"),
    [
        ("run-once", "2026-11-22 06:00", 1),
        ("skip", "2026-11-22 05:30", 0),
    ],
)
def test_a_once_schedule_is_done_after_firing_or_a_missed_skip(
    tmp_path: Path, misfire: str, at: str, started: int
) -> None:
    home = make_home(tmp_path)
    clock = Clock()
    seed(home, clock, trigger=TriggerInput(at=at), misfire=misfire)
    clock.set(BASE + timedelta(hours=1))
    executor = FakeExecutor(tmp_path / "locks")

    scheduler = scheduler_for(home, clock, executor)
    first = scheduler.tick()
    second = scheduler.tick()

    assert len(first.started) == started
    assert len(executor.skips) == 1 - started
    assert second.started == [] and second.skipped == []
    state = state_of(home, clock)
    assert state["done"] is True
    assert state["next_run_at"] is None


def test_an_overlapping_fire_is_skipped_and_advances(tmp_path: Path) -> None:
    home = make_home(tmp_path)
    clock = Clock()
    seed(home, clock)
    clock.set(BASE + timedelta(minutes=30))
    executor = FakeExecutor(tmp_path / "locks")
    executor.busy_reason = "overlap"

    report = scheduler_for(home, clock, executor).tick()

    assert report.started == []
    assert len(report.skipped) == 1
    request, reason = executor.skips[0]
    assert reason == "overlap"
    assert request.due_at == DUE
    assert executor.requests == []
    assert state_of(home, clock)["next_run_at"] == "2026-11-22T06:00:00Z"


@pytest.mark.parametrize(
    ("misfire", "refusals", "second_minutes", "fires"),
    [
        ("run-once", 1, 31, True),
        ("skip", 5, 36, False),
    ],
)
def test_a_capacity_wait_leaves_the_schedule_due_then_fires_or_misfires(
    tmp_path: Path, misfire: str, refusals: int, second_minutes: int, fires: bool
) -> None:
    home = make_home(tmp_path)
    clock = Clock()
    seed(home, clock, misfire=misfire)
    clock.set(BASE + timedelta(minutes=30))
    executor = FakeExecutor(tmp_path / "locks")
    executor.capacity_refusals = refusals

    scheduler = scheduler_for(home, clock, executor)
    first = scheduler.tick()
    clock.set(BASE + timedelta(minutes=second_minutes))
    second = scheduler.tick()

    assert first.status == "done"
    assert first.waiting == 1
    assert first.started == [] and first.skipped == []
    assert state_of(home, clock)["next_run_at"] == "2026-11-22T06:00:00Z"
    if fires:
        assert len(second.started) == 1
        assert executor.requests[0].late_seconds == 60
    else:
        assert second.started == []
        request, reason = executor.skips[0]
        assert reason == "missed"
        assert request.missed_count == 1
        assert executor.capacity_refusals == refusals - 1


@pytest.mark.parametrize("kind", ["kill-switch", "disabled-bot"])
def test_a_paused_scheduler_or_bot_changes_nothing_then_catches_up(
    tmp_path: Path, kind: str
) -> None:
    home = make_home(tmp_path, enabled=kind == "kill-switch")
    clock = Clock()
    store = seed(home, clock)
    if kind == "kill-switch":
        store.set_settings(enabled=False)
    clock.set(BASE + timedelta(minutes=30))
    executor = FakeExecutor(tmp_path / "locks")

    scheduler = scheduler_for(home, clock, executor)
    paused = scheduler.tick()
    assert paused.started == [] and paused.skipped == [] and paused.waiting == 0
    assert executor.claims == []
    assert state_of(home, clock)["next_run_at"] == DUE
    if kind == "kill-switch":
        assert paused.status == "paused"
        assert heartbeat(home)["host"] == "serve"
        store.set_settings(enabled=True)
        catch_up = 90
        expected_next = "2026-11-22T07:00:00Z"
    else:
        assert paused.status == "done"
        make_bot(bots_root(home), "analyst", enabled=True)
        catch_up = 60
        expected_next = "2026-11-22T06:30:00Z"

    clock.set(BASE + timedelta(minutes=catch_up))
    resumed = scheduler.tick()
    assert len(resumed.started) == 1
    assert executor.requests[0].missed_count == (catch_up - 30) // 30
    assert state_of(home, clock)["next_run_at"] == expected_next


# -- daylight saving (section 7.5) --------------------------------------------------------------


def _run_windows(
    home: Path,
    clock: Clock,
    executor: FakeExecutor,
    windows: list[tuple[datetime, int]],
) -> list[str]:
    scheduler = scheduler_for(home, clock, executor)
    fired: list[str] = []
    for start, ticks in windows:
        clock.set(start)
        for _ in range(ticks):
            report = scheduler.tick()
            fired.extend(str(item["due_at"]) for item in report.started)
            clock.advance(TICK_SECONDS)
    return fired


@pytest.mark.parametrize(
    ("cron", "first", "windows", "expected", "last"),
    [
        (
            "30 2 * * *",
            "2027-03-14T07:30:00Z",
            [
                (datetime(2027, 3, 14, 7, 28, tzinfo=UTC), 9),
                (datetime(2027, 3, 15, 6, 28, tzinfo=UTC), 9),
            ],
            ["2027-03-14T07:30:00Z", "2027-03-15T06:30:00Z"],
            "2027-03-16T06:30:00Z",
        ),
        (
            "30 1 * * *",
            "2027-11-07T05:30:00Z",
            [
                (datetime(2027, 11, 7, 5, 28, tzinfo=UTC), 129),
                (datetime(2027, 11, 8, 6, 28, tzinfo=UTC), 9),
            ],
            ["2027-11-07T05:30:00Z", "2027-11-08T06:30:00Z"],
            "2027-11-09T06:30:00Z",
        ),
    ],
)
def test_the_daylight_saving_days_fire_the_times_of_the_vector(
    tmp_path: Path,
    cron: str,
    first: str,
    windows: list[tuple[datetime, int]],
    expected: list[str],
    last: str,
) -> None:
    home = make_home(tmp_path)
    clock = Clock()
    store = seed(home, clock, trigger=TriggerInput(cron=cron, tz="America/New_York"))
    store.set_state("analyst", "daily", next_run_at=first)
    executor = FakeExecutor(tmp_path / "locks")

    fired = _run_windows(home, clock, executor, windows)

    assert fired == expected
    assert state_of(home, clock)["next_run_at"] == last


# -- heartbeat, idle, clock ---------------------------------------------------------------------


def test_the_heartbeat_is_written_on_acquisition_updated_and_removed(tmp_path: Path) -> None:
    home = make_home(tmp_path)
    clock = Clock()
    executor = FakeExecutor(tmp_path / "locks")
    scheduler = scheduler_for(home, clock, executor)

    assert scheduler.try_acquire() is True
    path = scheduler_file(bots_root(home))
    first = heartbeat(home)
    assert first == {
        "schema": "vt.scheduler.v1",
        "pid": os.getpid(),
        "host": "serve",
        "started_at": "2026-11-22T05:00:00Z",
        "heartbeat_at": "2026-11-22T05:00:00Z",
        "version": __version__,
    }
    assert is_locked(lock_path(bots_root(home), "scheduler")) is True

    clock.set(BASE + timedelta(minutes=10))
    scheduler.tick()
    second = heartbeat(home)
    assert second["started_at"] == "2026-11-22T05:00:00Z"
    assert second["heartbeat_at"] == "2026-11-22T05:10:00Z"

    scheduler.release()
    assert not path.exists()
    assert is_locked(lock_path(bots_root(home), "scheduler")) is False


def test_an_idle_home_without_bots_creates_nothing(tmp_path: Path) -> None:
    clock = Clock()
    executor = FakeExecutor(tmp_path / "locks")

    report = Scheduler(tmp_path, clock, executor, host="run-due").tick()

    assert report == TickReport("idle", "2026-11-22T05:00:00Z")
    assert not bots_root(tmp_path).exists()
    assert not settings_file(bots_root(tmp_path)).exists()


# -- unreadable files (section 8.10) ------------------------------------------------------------


@pytest.mark.parametrize("broken", ["schedules", "bot"])
def test_an_unreadable_file_is_skipped_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, broken: str
) -> None:
    home = make_home(tmp_path)
    clock = Clock()
    if broken == "schedules":
        seed(home, clock)
        schedule_file(bots_root(home), "analyst").write_text("{not json", encoding="utf-8")
    else:
        (bots_root(home) / "analyst" / "bot.json").write_text("{not json", encoding="utf-8")
    clock.set(BASE + timedelta(minutes=30))
    executor = FakeExecutor(tmp_path / "locks")

    with caplog.at_level(logging.WARNING, logger=LOG):
        report = scheduler_for(home, clock, executor).tick()

    assert report.started == [] and report.skipped == []
    assert executor.claims == []
    assert "cannot be read:" in caplog.text
    assert "'analyst'" in caplog.text


# -- run_due and the single-instance lock -------------------------------------------------------


def test_run_due_returns_the_final_run_info_and_the_repaired_count(tmp_path: Path) -> None:
    home = make_home(tmp_path)
    clock = Clock()
    seed(home, clock)
    clock.set(BASE + timedelta(minutes=30))
    executor = FakeExecutor(tmp_path / "locks", repair_count=2)

    result = run_due(home, clock, executor)

    assert result["status"] == "done"
    assert result["now"] == DUE
    assert [item["status"] for item in result["started"]] == ["ok"]
    assert result["skipped"] == []
    assert result["waiting"] == 0
    assert result["repaired"] == 2
    assert not scheduler_file(bots_root(home)).exists()
    assert is_locked(lock_path(bots_root(home), "scheduler")) is False


@pytest.mark.parametrize("holder", [False, True])
def test_run_due_reports_idle_and_busy_without_firing(tmp_path: Path, holder: bool) -> None:
    home = make_home(tmp_path) if holder else tmp_path
    clock = Clock()
    executor = FakeExecutor(tmp_path / "locks")
    lock: FileLock | None = None
    if holder:
        seed(home, clock)
        clock.set(BASE + timedelta(minutes=30))
        lock = FileLock(lock_path(bots_root(home), "scheduler"))
        assert lock.try_acquire() is True
    clock.calls = 0
    try:
        result = run_due(home, clock, executor)
    finally:
        if lock is not None:
            lock.release()

    assert result == {
        "status": "busy" if holder else "idle",
        "now": "2026-11-22T05:30:00Z" if holder else "2026-11-22T05:00:00Z",
        "started": [],
        "skipped": [],
        "waiting": 0,
        "repaired": 0,
    }
    assert executor.claims == []
    assert clock.calls == 1
    assert bots_root(tmp_path).exists() is holder


# -- command schedules (section 8.11) ------------------------------------------------------------


def test_a_due_command_schedule_fires_through_the_real_runner(tmp_path: Path) -> None:
    import sys

    from vector_trading.services.bots.commands import CommandRegistry
    from vector_trading.services.bots.schedule_runner import Runner

    home = make_home(tmp_path)
    clock = Clock()
    marker = tmp_path / "marker"
    script = tmp_path / "mark.py"
    script.write_text("import sys\nopen(sys.argv[1], 'w').write('ran')\n", encoding="utf-8")
    CommandRegistry(home, clock).register(
        "analyst",
        "mark",
        program=sys.executable,
        args=[str(script), str(marker)],
        files=[str(script)],
    )
    store = ScheduleStore(home, clock)
    store.add("analyst", "daily", kind="command", command="mark", trigger=TriggerInput(every="30m"))
    clock.set(datetime.fromisoformat(DUE.replace("Z", "+00:00")))
    scheduler = Scheduler(home, clock, Runner(home, clock), host="serve", pool=SyncPool())
    assert scheduler.try_acquire()
    try:
        report = scheduler.tick()
    finally:
        scheduler.release()
    assert report.status == "done" and len(report.started) == 1
    assert report.started[0]["kind"] == "command"
    assert marker.read_text(encoding="utf-8") == "ran"
    state = state_of(home, clock)
    assert state["last_status"] == "ok"
    assert state["next_run_at"] == "2026-11-22T06:00:00Z"
