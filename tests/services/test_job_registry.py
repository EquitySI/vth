"""The job registry of the main and its event files (Spec 28 section 3.1, DIST-01)."""

from __future__ import annotations

import gc
import json
import sqlite3
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli.runner import dumps
from vector_trading.errors import ConfigError
from vector_trading.services import job_log
from vector_trading.services.dispatch.facts import Facts
from vector_trading.services.job_events import EventFile, follow, wait
from vector_trading.services.job_registry import (
    JOB_ID_RE,
    JobRegistry,
    check_job_id,
    check_request_id,
    kept_result,
    public,
)

OK = {"ok": True, "schema": "vt.backtest.v1", "data": {"run_id": "0123456789abcdef"}}
FAILED = {"ok": False, "schema": "vt.error.v1", "error": {"code": "CONFIG_ERROR", "message": "bad"}}
CANCELLED = {"ok": False, "schema": "vt.error.v1", "error": {"code": "CANCELLED", "message": "x"}}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class Token:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


def _open(registry: JobRegistry, **kw: Any) -> str:
    args: dict[str, Any] = {
        "command": "backtest",
        "argv": ["backtest", "-a", "x"],
        "stdin": None,
        "kind": "stream",
        "caller": "local",
    }
    args.update(kw)
    job_id, existing = registry.open(**args)
    assert existing is None
    return job_id


def test_a_job_goes_from_queued_to_its_end(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry)
    assert JOB_ID_RE.fullmatch(job_id)
    assert registry.get(job_id)["state"] == "queued"  # type: ignore[index]
    registry.start(job_id, Token())
    job = registry.get(job_id)
    assert job is not None
    assert job["state"] == "running"
    assert job["health"] == "ok"
    assert job["target"] == "main"
    assert job["placement"] == "main: gateway call"
    assert registry.finish(job_id, OK, events=3) == "succeeded"
    done = registry.get(job_id)
    assert done is not None
    assert done["state"] == "succeeded"
    assert done["result_ref"] == "0123456789abcdef"
    assert done["events"] == 3
    assert done["health"] is None
    assert kept_result(done) == OK
    assert "_result" not in public(done)
    assert (tmp_path / "jobs.sqlite3").is_file()


@pytest.mark.parametrize(("envelope", "state"), [(FAILED, "failed"), (CANCELLED, "cancelled")])
def test_the_state_comes_from_the_envelope(tmp_path: Path, envelope: Any, state: str) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry)
    registry.start(job_id)
    assert registry.finish(job_id, envelope) == state
    job = registry.get(job_id)
    assert job is not None
    assert job["error"]["code"] == envelope["error"]["code"]
    assert job["result_ref"] is None


def test_a_request_id_returns_the_first_job_of_its_caller(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    first = _open(registry, request_id="req-0001")
    again, existing = registry.open(
        command="backtest", argv=["backtest"], stdin=None, kind="call", caller="local",
        request_id="req-0001",
    )  # fmt: skip
    assert again == first
    assert existing is not None and existing["id"] == first
    # Another caller may use the same request id: it is its own job.
    other = _open(registry, request_id="req-0001", caller="device:d_0123456789")
    assert other != first
    assert len(registry.list_jobs()) == 2


def test_a_remote_job_keeps_no_argv_stdin_envelope_or_message(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(
        registry, caller="device:d_0123456789", argv=["runs", "list", "--alpha", "secret"],
        stdin="secret stdin", command="runs list",
    )  # fmt: skip
    registry.start(job_id)
    registry.finish(job_id, {**FAILED, "error": {"code": "X", "message": "secret message"}})
    job = registry.get(job_id)
    assert job is not None
    assert job["origin"] == "remote"
    assert job["argv"] is None
    assert job["error"] == {"code": "X", "message": None}
    raw = (tmp_path / "jobs.sqlite3").read_bytes()
    for wal in tmp_path.glob("jobs.sqlite3-*"):
        raw += wal.read_bytes()
    assert b"secret" not in raw
    # Its envelope is kept in memory only, for a replay of its request id.
    assert registry.remembered(job_id) is not None
    assert JobRegistry(tmp_path).remembered(job_id) is None


def test_a_stale_job_of_a_gone_process_is_lost(tmp_path: Path) -> None:
    clock = Clock()
    owner = JobRegistry(tmp_path, clock=clock, pid=4242)
    job_id = _open(owner)
    owner.start(job_id)
    clock.now += timedelta(seconds=31)
    alive = JobRegistry(tmp_path, clock=clock, alive=lambda pid: True)
    job = alive.get(job_id)
    assert job is not None
    assert (job["state"], job["health"]) == ("running", "unverifiable")
    gone = JobRegistry(tmp_path, clock=clock, alive=lambda pid: False)
    lost = gone.get(job_id)
    assert lost is not None
    assert lost["state"] == "lost"
    assert lost["error"]["code"] == "LOST"
    # Settled once: the row now says lost to every reader.
    assert alive.get(job_id)["state"] == "lost"  # type: ignore[index]


def test_a_fresh_heartbeat_keeps_the_job_running(tmp_path: Path) -> None:
    clock = Clock()
    owner = JobRegistry(tmp_path, clock=clock)
    job_id = _open(owner)
    owner.start(job_id, Token())
    clock.now += timedelta(seconds=25)
    owner.beat()
    clock.now += timedelta(seconds=25)
    job = JobRegistry(tmp_path, clock=clock, alive=lambda pid: False).get(job_id)
    assert job is not None
    assert (job["state"], job["health"]) == ("running", "ok")


def test_a_cancel_from_another_process_reaches_the_owner(tmp_path: Path) -> None:
    owner = JobRegistry(tmp_path)
    token = Token()
    job_id = _open(owner)
    owner.start(job_id, token)
    other = JobRegistry(tmp_path)
    assert other.request_cancel(job_id) == {
        "job_id": job_id,
        "cancel_requested": True,
        "state": "running",
    }
    assert not token.cancelled
    assert owner.beat() == [job_id]
    assert token.cancelled


def test_a_cancel_in_the_owner_stops_it_at_once(tmp_path: Path) -> None:
    owner = JobRegistry(tmp_path)
    token = Token()
    job_id = _open(owner)
    owner.start(job_id, token)
    owner.request_cancel(job_id)
    assert token.cancelled
    owner.finish(job_id, CANCELLED)
    assert owner.request_cancel(job_id)["cancel_requested"] is False
    with pytest.raises(ConfigError, match="not found"):
        owner.request_cancel("jb_000000000000")


def test_jobs_placed_on_a_revoked_worker_are_cancelled(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry)
    with sqlite3.connect(tmp_path / "jobs.sqlite3") as conn:
        conn.execute("UPDATE jobs SET worker_id = 'n_0123456789abcdef', state = 'placed'")
    assert registry.cancel_placed("n_0123456789abcdef") == 1
    job = registry.get(job_id)
    assert job is not None
    assert (job["state"], job["error"]["code"]) == ("cancelled", "WORKER_REVOKED")


def test_list_filters_and_prune_keeps_the_newest(tmp_path: Path) -> None:
    clock = Clock()
    registry = JobRegistry(tmp_path, clock=clock)
    ids = []
    for n in range(5):
        clock.now += timedelta(seconds=1)
        job_id = _open(registry, command="optimize" if n % 2 else "backtest")
        registry.start(job_id)
        registry.finish(job_id, OK)
        registry.event_path(job_id).parent.mkdir(exist_ok=True)
        registry.event_path(job_id).write_text("")
        ids.append(job_id)
    assert [j["id"] for j in registry.list_jobs()] == ids[::-1]
    assert [j["id"] for j in registry.list_jobs(command="optimize")] == [ids[3], ids[1]]
    assert registry.list_jobs(state="failed") == []
    assert len(registry.list_jobs(limit=2)) == 2
    with pytest.raises(ConfigError, match="--state"):
        registry.list_jobs(state="nope")
    assert registry.prune(keep=2) == 3
    assert [j["id"] for j in registry.list_jobs()] == ids[:2:-1]
    assert not registry.event_path(ids[0]).exists()


def test_only_a_retryable_job_keeps_its_standard_input(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    secret = _open(
        registry, command="connectors add", argv=["connectors", "add", "--fields-file", "-"],
        stdin='{"api_secret": "secret-key"}', kind="call",
    )  # fmt: skip
    kept = _open(registry, stdin="spec text")
    assert registry.get(secret)["_stdin"] is None  # type: ignore[index]
    assert registry.get(kept)["_stdin"] == "spec text"  # type: ignore[index]
    raw = (tmp_path / "jobs.sqlite3").read_bytes()
    for wal in tmp_path.glob("jobs.sqlite3-*"):
        raw += wal.read_bytes()
    assert b"secret-key" not in raw


def test_a_large_envelope_or_stdin_is_not_kept(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry, stdin="x" * (2 << 20))
    registry.start(job_id)
    registry.finish(job_id, {**OK, "data": {"blob": "y" * (2 << 20)}})
    job = registry.get(job_id)
    assert job is not None
    assert job["result_kept"] is False
    assert job["_stdin"] is None


def test_ids_are_checked() -> None:
    assert check_job_id("jb_0123456789ab") == "jb_0123456789ab"
    with pytest.raises(ConfigError):
        check_job_id("j_01234567")
    assert check_request_id("web:1734512345-1") == "web:1734512345-1"
    for bad in ("short", "has space in it", "x" * 129):
        with pytest.raises(ConfigError):
            check_request_id(bad)


# -- event files and attach ----------------------------------------------------------------------


def test_events_are_numbered_and_the_final_one_is_always_kept(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry, durable=True)
    events = EventFile(registry.event_path(job_id), dumps, max_events=3)
    registry.start(job_id)
    numbered = [events.append({"event": "progress", "n": n}) for n in range(6)]
    assert [e["seq"] for e in numbered] == [1, 2, 3, 4, 5, 6]
    events.append({"event": "result", **OK})
    events.close()
    registry.finish(job_id, OK, events=events.seq)
    lines = [json.loads(x) for x in registry.event_path(job_id).read_text().splitlines()]
    assert [e["seq"] for e in lines] == [1, 2, 3, 7]
    replay = list(follow(registry, job_id, 0))
    assert replay[0] == {
        "event": "attached",
        "job_id": job_id,
        "command": "backtest",
        "running": False,
    }
    assert replay[1:4] == lines[:3]
    assert replay[4] == {"event": "gap", "from": 4, "to": 6}
    assert replay[5]["event"] == "result" and replay[5]["seq"] == 7
    after = list(follow(registry, job_id, 2))
    assert [e.get("seq") for e in after[1:]] == [3, None, 7]


def test_follow_ends_a_job_without_events_with_its_envelope(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry)
    registry.start(job_id)
    registry.finish(job_id, OK)
    assert list(follow(registry, job_id))[-1] == {"event": "result", **OK}
    assert wait(registry, job_id) == OK


def test_follow_of_a_lost_job_ends_with_lost(tmp_path: Path) -> None:
    clock = Clock()
    registry = JobRegistry(tmp_path, clock=clock, alive=lambda pid: False)
    job_id = _open(registry)
    registry.start(job_id)
    clock.now += timedelta(minutes=5)
    end = list(follow(registry, job_id))[-1]
    assert end["event"] == "error"
    assert end["error"]["code"] == "LOST"


def test_follow_waits_for_a_running_job_and_stops_when_the_reader_goes(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry, durable=True)
    events = EventFile(registry.event_path(job_id), dumps)
    registry.start(job_id, Token())
    events.append({"event": "start", "command": "backtest"})
    reads = iter([False, True])
    seen = list(follow(registry, job_id, gone=lambda: next(reads), poll=0.01))
    assert [e["event"] for e in seen] == ["attached", "start"]
    assert seen[0]["running"] is True
    assert wait(registry, job_id, gone=lambda: True) is None
    events.close()


def test_progress_is_written_with_the_heartbeat_and_ends_at_100(tmp_path: Path) -> None:
    registry = JobRegistry(tmp_path)
    job_id = _open(registry)
    registry.start(job_id, Token())
    registry.note_progress(job_id, 37.5)
    registry.note_progress(job_id, "not a number")
    assert registry.get(job_id)["progress"] == 0  # type: ignore[index]
    registry.beat()
    assert registry.get(job_id)["progress"] == 37.5  # type: ignore[index]
    registry.finish(job_id, OK)
    assert registry.get(job_id)["progress"] == 100  # type: ignore[index]


# -- the log tail, starts and the imported result (UX11-03) ---------------------------------------


def test_the_job_log_keeps_starts_the_last_200_lines_and_the_import(tmp_path: Path) -> None:
    clock = Clock()
    log = job_log.JobLog(tmp_path, clock=clock)
    registry = JobRegistry(tmp_path, clock=clock)
    job_id = _open(registry)
    job = registry.get(job_id)
    assert job is not None
    assert job_log.facts(job, None) == {
        "starts": 0,
        "failed_starts": 0,
        "start_error": None,
        "result_sha256": None,
        "imported_at": None,
    }
    for _ in range(2):
        log.started(job_id)
    log.start_failed(job_id, "UNREACHABLE", "worker n_1 did not answer")
    lines = [{"at": f"t{i}", "text": f"line {i}" + " " * 3, "error": i == 249} for i in range(250)]
    lines.append("not a line")
    log.keep(job_id, lines)
    log.keep(job_id, None)  # a worker of an older vth sends no log: the kept one stays
    clock.now += timedelta(minutes=2)
    log.imported(job_id, "ab" * 32)
    kept = log.log(job_id)
    assert len(kept) == job_log.MAX_LINES
    assert kept[0] == {"at": "t50", "text": "line 50", "error": False}
    assert kept[-1] == {"at": "t249", "text": "line 249", "error": True}
    facts = job_log.facts(job, log.many([job_id])[job_id])
    assert facts == {
        "starts": 2,
        "failed_starts": 1,
        "start_error": {
            "code": "UNREACHABLE",
            "message": "worker n_1 did not answer",
            "at": "2026-12-18T09:00:00Z",
        },
        "result_sha256": "ab" * 32,
        "imported_at": "2026-12-18T09:02:00Z",
    }
    assert log.log("jb_000000000000") == []
    with sqlite3.connect(tmp_path / "jobs.sqlite3") as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"jobs", "job_log"} <= tables


def test_events_make_log_lines(tmp_path: Path) -> None:
    events = [
        {"event": "start", "command": "backtest"},
        {"event": "notice", "message": "sending dataset sample_panel"},
        {"event": "progress", "stage": "load", "label": "bars", "percent": 5.0},
        {"event": "progress", "stage": "load", "label": "bars", "percent": 9.0},
        {"event": "progress", "stage": "simulate", "label": "", "percent": 40.0},
        {"event": "cancelled", "message": "cancelled"},
        {"event": "error", "error": {"code": "X", "message": "it broke"}},
        "not an event",
    ]
    path = tmp_path / "jb.ndjson"
    path.write_text("\n".join(json.dumps(e) for e in events) + "\n{broken\n")
    assert job_log.events_log(path, "T") == [
        {"at": "T", "text": "sending dataset sample_panel", "error": False},
        {"at": "T", "text": "load: bars", "error": False},
        {"at": "T", "text": "simulate", "error": False},
        {"at": "T", "text": "cancelled", "error": True},
        {"at": "T", "text": "it broke", "error": True},
    ]
    assert job_log.events_log(tmp_path / "none.ndjson", "T") == []
    assert job_log.line("x" * 900, "T")["text"] == "x" * job_log.MAX_LINE_CHARS


def test_jobs_are_listed_by_worker_and_kind(tmp_path: Path) -> None:
    clock = Clock()
    registry = JobRegistry(tmp_path, clock=clock)
    here = _open(registry)
    clock.now += timedelta(seconds=1)
    there = _open(registry, command="optimize")
    registry.place(there, "n_0000000000000001", "named by you: box")
    clock.now += timedelta(seconds=1)
    other = _open(registry)
    registry.place(other, "n_0000000000000002", "named by you: gpu")

    def ids(**kw: Any) -> list[str]:
        return [j["id"] for j in job_log.list_jobs(registry, **kw)]

    assert ids() == [other, there, here]
    assert ids(worker="main") == [here]
    assert ids(worker="n_0000000000000001") == [there]
    assert ids(worker="n_0000000000000002", command="optimize") == []
    assert ids(worker="n_0000000000000001", state="placed") == [there]
    assert ids(worker="main", limit=1, command="backtest") == [here]
    with pytest.raises(ConfigError, match="--state must be one of"):
        ids(worker="main", state="nope")
    assert job_log.kind_command("data_download") == "data download"
    assert job_log.kind_command("alpha_check") == "check"
    assert job_log.kind_command("optimize") == "optimize"
    assert job_log.kind_command("schedule") == "bots command"
    with pytest.raises(ConfigError, match="--kind must be one of"):
        job_log.kind_command("live")


# -- every connection is closed (FINAL-7401) ------------------------------------------------------


class Opened:
    """The connections to a database, each kept here, so that only ``close`` can close one. The
    first statement from now on that starts with ``fails`` raises an error."""

    def __init__(self) -> None:
        self.all: list[sqlite3.Connection] = []
        self.fails: str | None = None

    def fail(self, sql: str) -> None:
        if self.fails is not None and sql.startswith(self.fails):
            raise sqlite3.OperationalError("disk I/O error")

    def still(self) -> int:
        """How many are open: SQLite itself refuses a statement on a closed one."""
        self.fails = None
        return sum(not _closed(conn) for conn in self.all)


def _closed(conn: sqlite3.Connection) -> bool:
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError as error:
        return "closed" in str(error)
    return False


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> Iterator[Opened]:
    """Counts the connections, with the garbage collector off and no heartbeat thread."""
    found = Opened()

    class Counted(sqlite3.Connection):
        def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:
            found.fail(sql)
            return super().execute(sql, *args)

        def executemany(self, sql: str, *args: Any) -> sqlite3.Cursor:
            found.fail(sql)
            return super().executemany(sql, *args)

        def executescript(self, sql: str) -> sqlite3.Cursor:
            found.fail(sql.lstrip())
            return super().executescript(sql)

    connect = sqlite3.connect

    def counted(*args: Any, **kw: Any) -> sqlite3.Connection:
        conn = connect(*args, factory=Counted, **kw)
        sqlite3.Connection.execute(conn, "PRAGMA synchronous=OFF")  # no test here is about a crash
        found.all.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", counted)
    monkeypatch.setattr(JobRegistry, "_ensure_beat", lambda self: None)
    was = gc.isenabled()
    gc.disable()
    try:
        yield found
    finally:
        if was:
            gc.enable()


class Jobs:
    """The three stores of one ``jobs.sqlite3``, with a job in each state that a method needs."""

    def __init__(self, data: Path) -> None:
        self.data = data
        clock = Clock()
        self.registry = JobRegistry(data, clock=clock, alive=lambda pid: False)
        self.log, self.facts = job_log.JobLog(data), Facts(data)
        self.lost, self.running, self.failed, self.ended = (_open(self.registry) for _ in range(4))
        self.registry.start(self.lost)
        clock.now += timedelta(hours=1)  # the heartbeat of ``lost`` is an hour old now
        self.queued = _open(self.registry, request_id="request-1")
        self.registry.start(self.running, Token())
        self.registry.note_progress(self.running, 5)
        self.registry.finish(self.failed, FAILED)
        self.registry.finish(self.ended, OK)


#: Each method that opens the database, and the start of the statement that fails in it.
REGISTRY: dict[str, tuple[str, Callable[[Jobs], Any]]] = {
    "__init__": ("CREATE", lambda jobs: JobRegistry(jobs.data)),
    "open": ("INSERT", lambda jobs: _open(jobs.registry)),
    "open again": (
        "SELECT",
        lambda jobs: jobs.registry.open(
            command="check",
            argv=[],
            stdin=None,
            kind="call",
            caller="local",
            request_id="request-1",
        ),
    ),
    "start": ("UPDATE", lambda jobs: jobs.registry.start(jobs.queued)),
    "finish": ("UPDATE", lambda jobs: jobs.registry.finish(jobs.running, OK)),
    "finish no job": ("SELECT", lambda jobs: jobs.registry.finish("jb_000000000000", OK)),
    "request_cancel": ("UPDATE", lambda jobs: jobs.registry.request_cancel(jobs.running)),
    "cancel_placed": ("UPDATE", lambda jobs: jobs.registry.cancel_placed("n_1")),
    "place": ("UPDATE", lambda jobs: jobs.registry.place(jobs.queued, "n_1", "named by you")),
    "remote_beat": ("UPDATE", lambda jobs: jobs.registry.remote_beat(jobs.running, True, 7)),
    "settle": ("UPDATE", lambda jobs: jobs.registry.settle(jobs.queued, "lost", "LOST", "gone")),
    "reopen": ("UPDATE", lambda jobs: jobs.registry.reopen(jobs.failed, "CONFIG_ERROR")),
    "prune": ("DELETE", lambda jobs: jobs.registry.prune(0)),
    "beat": ("UPDATE", lambda jobs: jobs.registry.beat()),
    "_pass_cancels": ("SELECT", lambda jobs: jobs.registry._pass_cancels()),
    "get": ("SELECT", lambda jobs: jobs.registry.get(jobs.queued)),
    "get a lost job": ("UPDATE", lambda jobs: jobs.registry.get(jobs.lost)),
    "list_jobs": ("SELECT", lambda jobs: jobs.registry.list_jobs()),
    "list_jobs of a worker": (
        "SELECT",
        lambda jobs: job_log.list_jobs(jobs.registry, worker="n_1"),
    ),
}
#: These open nothing.
NO_DATABASE = {"now", "event_path", "note_progress", "remembered"}
LOG: dict[str, tuple[str, Callable[[Jobs], Any]]] = {
    "__init__": ("CREATE", lambda jobs: job_log.JobLog(jobs.data)),
    "started": ("UPDATE", lambda jobs: jobs.log.started(jobs.queued)),
    "start_failed": ("INSERT", lambda jobs: jobs.log.start_failed(jobs.queued, "X", "no answer")),
    "keep": ("UPDATE", lambda jobs: jobs.log.keep(jobs.queued, [])),
    "imported": ("UPDATE", lambda jobs: jobs.log.imported(jobs.queued, None)),
    "many": ("SELECT", lambda jobs: jobs.log.many([jobs.queued])),
    "log": ("SELECT", lambda jobs: jobs.log.log(jobs.queued)),
}
FACTS: dict[str, tuple[str, Callable[[Jobs], Any]]] = {
    "__init__": ("CREATE", lambda jobs: Facts(jobs.data)),
    "follow": ("INSERT", lambda jobs: jobs.facts.follow(jobs.queued, 1)),
    "unfollow": ("UPDATE", lambda jobs: jobs.facts.unfollow(jobs.queued)),
    "expect": ("UPDATE", lambda jobs: jobs.facts.expect(jobs.queued, None)),
    "missed": ("UPDATE", lambda jobs: jobs.facts.missed(jobs.queued)),
    "answered": ("UPDATE", lambda jobs: jobs.facts.answered(jobs.queued)),
    "stop": ("UPDATE", lambda jobs: jobs.facts.stop(jobs.queued, True)),
    "waiting": ("UPDATE", lambda jobs: jobs.facts.waiting(jobs.queued, None, 1)),
    "import_failed": ("UPDATE", lambda jobs: jobs.facts.import_failed(jobs.queued, "a", "b", 1)),
    "imported": ("UPDATE", lambda jobs: jobs.facts.imported(jobs.queued)),
    "get": ("SELECT", lambda jobs: jobs.facts.get(jobs.queued)),
    "many": ("SELECT", lambda jobs: jobs.facts.many([jobs.queued])),
    "follower": ("SELECT", lambda jobs: jobs.facts.follower(jobs.queued)),
    "expected": ("SELECT", lambda jobs: jobs.facts.expected(jobs.queued)),
}
METHODS = [
    pytest.param(*method, id=f"{store.__name__}-{name}")
    for store, methods in ((JobRegistry, REGISTRY), (job_log.JobLog, LOG), (Facts, FACTS))
    for name, method in methods.items()
]


def test_the_list_of_methods_is_complete() -> None:
    for store, names in (
        (JobRegistry, {*REGISTRY, *NO_DATABASE}),
        (job_log.JobLog, {*LOG, "now"}),
        (Facts, {*FACTS, "now"}),
    ):
        public = {name for name in vars(store) if not name.startswith("_")}
        assert public <= names, store.__name__


@pytest.mark.parametrize(("sql", "method"), METHODS)
def test_a_method_closes_its_connection(
    tmp_path: Path, opened: Opened, sql: str, method: Callable[[Jobs], Any]
) -> None:
    jobs = Jobs(tmp_path)
    before = len(opened.all)
    method(jobs)
    assert len(opened.all) > before
    assert opened.still() == 0
    assert [path.name for path in tmp_path.iterdir()] == ["jobs.sqlite3"]


@pytest.mark.parametrize(("sql", "method"), METHODS)
def test_a_method_that_fails_closes_its_connection(
    tmp_path: Path, opened: Opened, sql: str, method: Callable[[Jobs], Any]
) -> None:
    jobs = Jobs(tmp_path)
    opened.fails = sql
    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        method(jobs)
    assert opened.still() == 0
    assert [path.name for path in tmp_path.iterdir()] == ["jobs.sqlite3"]


def test_a_connection_that_cannot_be_prepared_is_closed(tmp_path: Path, opened: Opened) -> None:
    jobs = Jobs(tmp_path)
    opened.fails = "PRAGMA"
    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        jobs.registry.get(jobs.queued)
    assert opened.still() == 0


def test_a_method_that_fails_writes_nothing(tmp_path: Path, opened: Opened) -> None:
    """The heartbeat is written first; the error of the statement after it takes it back."""
    jobs = Jobs(tmp_path)
    jobs.registry._clock.now += timedelta(seconds=10)  # type: ignore[attr-defined]
    before = jobs.registry.get(jobs.running)
    opened.fails = "UPDATE jobs SET progress"
    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        jobs.registry.beat()
    opened.fails = None
    assert jobs.registry.get(jobs.running) == before
    jobs.registry.beat()
    assert jobs.registry.get(jobs.running) != before
