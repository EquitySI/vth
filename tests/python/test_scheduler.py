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
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.alerts import AlertStore
from vector_trading.services.bots import schedule_runner, schedule_store
from vector_trading.services.bots import scheduler as scheduler_module
from vector_trading.services.bots._lock import FileLock, bots_lock, is_locked
from vector_trading.services.bots.paths import (
    bots_root,
    lock_path,
    runs_file,
    schedule_file,
    scheduler_file,
    settings_file,
)
from vector_trading.services.bots.schedule_model import Claim, RunBusy, RunRequest
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.scheduler import (
    GRACE_SECONDS,
    TICK_SECONDS,
    Scheduler,
    TickReport,
    run_due,
)
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.services.settings import load_settings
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


# -- a turn that cannot start (FINAL-60) ---------------------------------------------------------


class Answered:
    """The child of a turn that began and ended well."""

    def lines(self) -> Iterator[str]:
        yield json.dumps({"event": "result", "ok": True, "data": {}})

    def wait(self, timeout: float) -> int:
        return 0

    def stderr_tail(self) -> str:
        return ""

    def kill_tree(self) -> None: ...


class Office(Runner):
    """The real executor. It counts the turns, and another holder of the bots lock comes right after
    the running line was written: just when the scheduler moves the due time on."""

    def __init__(self, home: Path, clock: Clock) -> None:
        self.turns: list[str] = []
        super().__init__(home, clock, spawn=self._child)
        self.holder = FileLock(bots_root(home) / ".lock")
        #: How often the holder still comes, and whether it leaves before the end is written.
        self.comes, self.leaves = 0, False

    def _child(self, *_: Any) -> Answered:
        self.turns.append("a turn")
        return Answered()

    def start(self, request: RunRequest, claim: Claim) -> dict[str, Any]:
        started = super().start(request, claim)
        if self.comes:
            self.comes -= 1
            assert self.holder.try_acquire()
        return started

    def fail(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        if self.leaves:
            self.holder.release()
        return super().fail(*args, **kwargs)

    def free(self) -> bool:
        names = ("run-analyst", "slot-0", "slot-1")
        return not any(is_locked(lock_path(self.root, name)) for name in names)

    def lines(self) -> list[tuple[str, str | None]]:
        """The run lines as they were written: the status, and the reason or the error code."""
        path = runs_file(self.root, "analyst")
        found = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        return [(run["status"], run["reason"] or (run["error"] or {}).get("code")) for run in found]

    def alerts(self) -> list[dict[str, Any]]:
        store = AlertStore(load_settings({"VT_HOME": str(self.home)}).db_path, self._clock)
        items: list[dict[str, Any]] = store.list()["items"]
        return items


BUSY_RUN = [("running", None), ("failed", "BOT_BUSY")]
GOOD_RUN = [("running", None), ("ok", None)]


@pytest.fixture
def office(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Office]:
    monkeypatch.delenv("VT_DB_PATH", raising=False)
    # The same lock with the same answer, without its wait of 5 s.
    for module in (schedule_store, schedule_runner, scheduler_module):
        monkeypatch.setattr(module, "bots_lock", partial(bots_lock, timeout=0.05), raising=False)
    office = Office(make_home(tmp_path), Clock())
    yield office
    office.holder.release()


def due_office(office: Office, **options: Any) -> Scheduler:
    """A schedule that is due now, and its scheduler."""
    clock = office._clock
    assert isinstance(clock, Clock)
    seed(office.home, clock, **options)
    clock.set(BASE + timedelta(minutes=30))
    return Scheduler(office.home, clock, office, host="serve", pool=SyncPool())


def later(office: Office, seconds: float) -> None:
    clock = office._clock
    assert isinstance(clock, Clock)
    clock.advance(seconds)


TRIGGERS = (TriggerInput(every="30m"), TriggerInput(at="2026-11-22 05:30"))


@pytest.mark.parametrize("trigger", TRIGGERS, ids=["interval", "once"])
@pytest.mark.parametrize("leaves", [True, False], ids=["one-write", "whole-tick"])
def test_a_lock_held_while_the_due_time_is_written_starts_the_turn_at_the_next_tick(
    office: Office, trigger: TriggerInput, leaves: bool
) -> None:
    scheduler = due_office(office, trigger=trigger)
    office.comes, office.leaves = 1, leaves

    report = scheduler.tick()

    assert (report.started, report.skipped, report.waiting) == ([], [], 1)
    assert office.free(), "the claim is still held"
    assert office.turns == []
    assert state_of(office.home, Clock())["next_run_at"] == DUE
    # The line of the end needs the lock too: held longer, it is written by the next tick.
    assert office.lines() == BUSY_RUN[: 2 if leaves else 1]

    office.holder.release()
    later(office, TICK_SECONDS)
    report = scheduler.tick()

    assert [run["due_at"] for run in report.started] == [DUE]
    assert office.lines() == BUSY_RUN + GOOD_RUN
    later(office, TICK_SECONDS)
    assert scheduler.tick().started == []
    assert office.turns == ["a turn"]
    assert office.free()
    assert office.alerts() == [], "the due time was not lost"
    state = state_of(office.home, Clock())
    assert state["done"] is (trigger.at is not None)
    assert state["last_status"] == "ok"


def test_a_bot_whose_last_run_has_no_end_yet_starts_no_other(office: Office) -> None:
    scheduler = due_office(office)
    office.comes = 1
    scheduler.tick()
    later(office, TICK_SECONDS)
    assert scheduler.tick().waiting == 1  # the holder is still there
    assert office.lines() == BUSY_RUN[:1] and office.turns == []
    office.holder.release()
    later(office, TICK_SECONDS)
    assert len(scheduler.tick().started) == 1
    assert office.lines() == BUSY_RUN + GOOD_RUN


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("reason", ["missed", "overlap"])
def test_a_due_time_given_up_in_the_end_raises_one_alert(
    office: Office, reason: str, restart: bool
) -> None:
    scheduler = due_office(office, misfire="skip")
    office.comes, office.leaves = 2, True
    for _ in range(2):
        scheduler.tick()
        later(office, TICK_SECONDS)
    assert office.alerts() == []
    if restart:
        scheduler = Scheduler(office.home, office._clock, office, host="serve", pool=SyncPool())
    other = FileLock(lock_path(office.root, "run-analyst"))
    if reason == "missed":
        later(office, GRACE_SECONDS)
    else:
        assert other.try_acquire()

    (skipped,) = scheduler.tick().skipped
    other.release()
    later(office, TICK_SECONDS)
    scheduler.tick()

    assert office.lines() == [*BUSY_RUN, *BUSY_RUN, ("skipped", reason)]
    assert office.turns == []
    (alert,) = office.alerts()
    assert (alert["kind"], alert["ref"], alert["count"]) == ("run_failed", skipped["run_id"], 1)
    assert alert["subject"] == "analyst: a scheduled turn did not start"
    assert alert["details"]["code"] == "BOT_BUSY"


def test_a_lock_that_is_busy_before_the_run_has_a_line_leaves_none_and_is_not_forgotten(
    office: Office,
) -> None:
    scheduler = due_office(office, misfire="skip")
    assert office.holder.try_acquire()
    report = scheduler.tick()
    assert (report.status, report.waiting, office.free()) == ("done", 1, True)
    assert not runs_file(office.root, "analyst").exists()

    later(office, GRACE_SECONDS + 1)
    assert scheduler.tick().waiting == 1  # not even the skip can be written
    office.holder.release()
    assert len(scheduler.tick().skipped) == 1
    assert office.lines() == [("skipped", "missed")]
    assert [alert["details"]["code"] for alert in office.alerts()] == ["BOT_BUSY"]


def test_a_due_time_that_nobody_tried_is_missed_without_an_alert(office: Office) -> None:
    scheduler = due_office(office, misfire="skip")
    later(office, GRACE_SECONDS + 1)
    assert len(scheduler.tick().skipped) == 1
    assert office.alerts() == []


def test_another_error_while_the_due_time_is_written_releases_the_claim_too(
    office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    scheduler = due_office(office)
    write, full = ScheduleStore.set_state, [True]

    def set_state(store: ScheduleStore, *args: Any, **fields: Any) -> Any:
        if "next_run_at" in fields and full:
            full.clear()
            raise OSError("no space left on device")
        return write(store, *args, **fields)

    monkeypatch.setattr(ScheduleStore, "set_state", set_state)
    assert scheduler.tick().waiting == 1
    assert office.free() and office.turns == []
    assert office.lines() == [("running", None), ("failed", "SCHEDULE_FAILED")]
    later(office, TICK_SECONDS)
    assert len(scheduler.tick().started) == 1
    assert office.turns == ["a turn"] and office.alerts() == []


class ClosedPool:
    """A pool that reports an error, and may keep the task all the same."""

    def __init__(self) -> None:
        self.kept: list[Callable[[], Any]] = []

    def submit(self, function: Callable[..., Any], *args: Any) -> Future[Any]:
        self.kept.append(lambda: function(*args))
        raise RuntimeError("can't start new thread")


def test_a_pool_that_takes_no_turn_releases_the_claim_and_the_turn_never_runs(
    office: Office,
) -> None:
    scheduler = due_office(office)
    pool = ClosedPool()
    scheduler._pool = pool  # type: ignore[assignment]

    assert scheduler.tick().started == []
    assert office.free()
    assert office.lines() == [("running", None), ("failed", "SCHEDULE_FAILED")]
    pool.kept[0]()
    assert office.turns == []
    # The due time was moved on, so no tick starts it again and the person is told.
    assert state_of(office.home, Clock())["next_run_at"] == "2026-11-22T06:00:00Z"
    assert [alert["count"] for alert in office.alerts()] == [1]


@pytest.mark.parametrize("change", ["pause", "delete"])
def test_a_schedule_changed_before_its_turn_starts_gets_no_turn(
    office: Office, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    scheduler = due_office(office)
    start = office.start

    def then_changed(request: RunRequest, claim: Claim) -> dict[str, Any]:
        started = start(request, claim)
        getattr(ScheduleStore(office.home, office._clock), change)("analyst", "daily")
        return started

    monkeypatch.setattr(office, "start", then_changed)
    assert scheduler.tick().started == []
    assert office.turns == [] and office.free()
    assert office.lines() == [("running", None), ("failed", "SCHEDULE_FAILED")]
    if change == "pause":
        assert state_of(office.home, Clock())["next_run_at"] is None


def test_a_shutdown_releases_the_claims_of_the_runs_that_still_wait_in_the_pool(
    office: Office,
) -> None:
    scheduler = due_office(office)
    go = threading.Event()
    pool = ThreadPoolExecutor(max_workers=1)
    scheduler._pool, scheduler._owns_pool = pool, True
    pool.submit(go.wait)
    try:
        assert len(scheduler.tick().started) == 1
        assert not office.free()
        scheduler.shutdown()
        assert office.free() and office.turns == []
    finally:
        go.set()


def test_one_schedule_that_cannot_start_keeps_no_other_back(office: Office) -> None:
    scheduler = due_office(office)
    make_bot(office.root, "junior")
    ScheduleStore(office.home, Clock()).add(
        "junior", "daily", prompt="Read.", trigger=TriggerInput(every="30m")
    )
    office.comes, office.leaves = 1, True
    report = scheduler.tick()
    assert report.waiting == 1
    assert [run["bot_id"] for run in report.started] == ["junior"]
