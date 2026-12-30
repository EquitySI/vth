"""``vth worker --stdio``: the desktop app's one long-lived worker (Spec 28 APP-08, D-120).

The unit tests run the protocol pieces in process. The functional tests start a real
``vth worker --stdio`` subprocess on a temporary home and a temporary ``HOME``, as the desktop app
does, and talk to it over its pipes; no test opens a socket. Every subprocess runs with the
environment of the test minus every ``VT_`` variable.
"""

import ctypes
import io
import json
import os
import queue
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli import runner
from vector_trading.cli.commands import worker
from vector_trading.cli.commands.worker import (
    Calls,
    Cancel,
    Refused,
    Request,
    parse,
    read_line,
)

ROOT = Path(__file__).resolve().parents[2]
VERSION = ["version"]
#: A grid of 60 combinations: a few seconds on the sample panel, and it stops when cancelled.
SLOW = ["optimize", "-a", "sample_momentum", "-d", "sample_panel", "-g", "lookback=5..64:1"]
#: Grids of 20 and 8 combinations.
MEDIUM = [*SLOW[:-1], "lookback=5..24:1"]
SHORT = [*SLOW[:-1], "lookback=5..12:1"]
BACKTEST = ["backtest", "-a", "sample_momentum", "-d", "sample_panel"]
CACHE_STATUS = ["data", "cache", "status"]
#: A query that counts a quadrillion rows: it would run until the timeout below, so only a
#: cancel or the end of the worker's input can stop it within a test. It holds no memory.
SQL_SLOW = ["data", "sql", "sample_panel", "SELECT count(*) FROM range(1000000000000000)"]
SQL_ENV = {"VT_SQL_TIMEOUT_S": "300"}
SQL_FAST = ["data", "sql", "sample_panel", "SELECT count(*) AS n FROM data"]
WAIT = 60.0


# -- the protocol in process ----------------------------------------------------------------------


def line(value: object) -> bytes:
    return json.dumps(value).encode()


def test_parse_a_request() -> None:
    raw = line({"id": "c_1", "argv": ["runs", "list"], "stdin": "x", "stream": True})
    assert parse(raw) == Request("c_1", ["runs", "list"], "x", True)


def test_parse_takes_stdin_and_stream_as_optional() -> None:
    assert parse(line({"id": "c_1", "argv": []})) == Request("c_1", [], None, False)
    assert parse(line({"id": "c_1", "argv": ["a"], "stdin": None})) == Request(
        "c_1", ["a"], None, False
    )


def test_parse_a_cancel() -> None:
    assert parse(line({"cancel": "c_1"})) == Cancel("c_1")


@pytest.mark.parametrize(
    ("raw", "call_id"),
    [
        (b"not json", None),
        (b"", None),
        (b"   ", None),
        (b'{"id": "c_1", "argv": [', None),
        (b"\xff\xfe\x00", None),
        (b"[1, 2]", None),
        (b'"text"', None),
        (b"7", None),
        (b"null", None),
        (line({"argv": ["version"]}), None),
        (line({"id": 7, "argv": ["version"]}), None),
        (line({"id": None, "argv": ["version"]}), None),
        (line({"id": "", "argv": ["version"]}), None),
        (line({"id": "x" * 129, "argv": ["version"]}), None),
        (line({"cancel": 7}), None),
        (line({"cancel": ""}), None),
        (line({"id": "c_1"}), "c_1"),
        (line({"id": "c_1", "argv": "version"}), "c_1"),
        (line({"id": "c_1", "argv": ["a", 7]}), "c_1"),
        (line({"id": "c_1", "argv": ["a"], "stdin": 7}), "c_1"),
        (line({"id": "c_1", "argv": ["a"], "stream": "yes"}), "c_1"),
        (b"[" * 200_000, None),
    ],
)
def test_parse_refuses_what_is_no_request(raw: bytes, call_id: str | None) -> None:
    parsed = parse(raw)
    assert isinstance(parsed, Refused)
    assert parsed.id == call_id
    assert parsed.message


def test_parse_keeps_an_id_of_the_longest_length() -> None:
    parsed = parse(line({"id": "x" * 128, "argv": []}))
    assert isinstance(parsed, Request)


class Counting(io.BytesIO):
    """A source that records the largest read it was asked for."""

    biggest = 0

    def readline(self, size: int | None = -1) -> bytes:
        self.biggest = max(self.biggest, size or 0)
        return super().readline(size)


def test_limit_of_a_line_is_the_upload_limit_as_base64_and_the_slack() -> None:
    assert worker.line_limit(0) == worker.LINE_SLACK_BYTES
    assert worker.line_limit(3) == 4_000_000 + worker.LINE_SLACK_BYTES
    assert worker.line_limit(500) == 666_666_667 + worker.LINE_SLACK_BYTES


def test_limit_read_line_never_holds_more_than_one_limit_of_a_long_line() -> None:
    source = Counting(b"ab\n" + b"x" * 1_000_000 + b"\nlast\nend")
    assert read_line(source, 10) == b"ab"
    assert read_line(source, 10) is worker.TOO_LONG
    assert read_line(source, 10) == b"last"
    assert read_line(source, 10) == b"end"  # the last line needs no newline
    assert read_line(source, 10) is None
    assert source.biggest <= max(11, worker._DISCARD_BYTES)


def test_limit_read_line_takes_a_line_of_exactly_the_limit() -> None:
    assert read_line(io.BytesIO(b"x" * 10 + b"\n"), 10) == b"x" * 10
    assert read_line(io.BytesIO(b"x" * 11 + b"\n"), 10) is worker.TOO_LONG
    assert read_line(io.BytesIO(b"x" * 11), 10) is worker.TOO_LONG
    assert read_line(io.BytesIO(b"x" * 10), 10) == b"x" * 10


class FakeToken:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class Harness:
    """``Calls`` over fake commands that block until released, and the lines it wrote."""

    def __init__(self, max_jobs: int, waiting_bytes: int = 1_000) -> None:
        self.lines: queue.Queue[dict[str, Any]] = queue.Queue()
        self.started: list[str] = []
        self.running = 0
        self.peak = 0
        self.lock = threading.Lock()
        self.release: dict[str, threading.Event] = {}
        self.calls = Calls(
            self.run,
            self.send,
            lambda: False,
            max_jobs=max_jobs,
            waiting_bytes=waiting_bytes,
            make_token=FakeToken,
        )

    def send(self, payload: dict[str, Any]) -> bool:
        self.lines.put(payload)
        return True

    def run(
        self,
        request: Request,
        emit: Callable[[dict[str, Any]], None] | None,
        token: FakeToken,
        gone: Callable[[], bool],
    ) -> dict[str, Any]:
        with self.lock:
            self.started.append(request.id)
            self.running += 1
            self.peak = max(self.peak, self.running)
        gate = self.release.setdefault(request.id, threading.Event())
        try:
            while not gate.wait(0.01):
                if token.cancelled:
                    return runner.error_envelope(
                        {"code": "CANCELLED", "message": "cancelled", "details": {}}
                    )
            return {"ok": True, "schema": "vt.test.v1", "data": {"id": request.id}}
        finally:
            with self.lock:
                self.running -= 1

    def submit(self, call_id: str, size: int = 1) -> None:
        self.release.setdefault(call_id, threading.Event())
        self.calls.submit(Request(call_id, ["version"], None, False), size)

    def answer(self) -> dict[str, Any]:
        return self.lines.get(timeout=10)

    def wait_started(self, count: int) -> None:
        deadline = time.monotonic() + 10
        while len(self.started) < count and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(self.started) >= count


def test_limit_max_jobs_queues_the_third_call_in_order() -> None:
    harness = Harness(max_jobs=2)
    for call_id in ("a", "b", "c", "d"):
        harness.submit(call_id)
    harness.wait_started(2)
    time.sleep(0.1)
    assert harness.started == ["a", "b"]  # the others wait
    harness.release["a"].set()
    assert harness.answer()["id"] == "a"
    harness.wait_started(3)
    assert harness.started == ["a", "b", "c"]  # in the order they came
    harness.release["b"].set()
    harness.release["c"].set()
    harness.release["d"].set()
    assert {harness.answer()["id"] for _ in range(3)} == {"b", "c", "d"}
    assert harness.calls.wait_idle(5)
    assert harness.peak == 2


def test_limit_a_flood_of_requests_is_refused_past_the_waiting_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker, "MAX_WAITING", 3)
    harness = Harness(max_jobs=1)
    harness.submit("run")
    harness.wait_started(1)
    for number in range(10):
        harness.submit(f"w{number}")
    refused = [harness.answer() for _ in range(7)]
    assert [r["id"] for r in refused] == [f"w{n}" for n in range(3, 10)]
    for answer in refused:
        error = answer["envelope"]["error"]
        assert error["code"] == "TOO_MANY_CALLS"
        assert error["details"] == {"limit": "3"}
    assert harness.started == ["run"]
    for gate in harness.release.values():
        gate.set()
    answered = {harness.answer()["id"] for _ in range(4)}
    assert answered == {"run", "w0", "w1", "w2"}
    assert harness.calls.wait_idle(5)


def test_limit_the_waiting_calls_hold_at_most_one_longest_line() -> None:
    harness = Harness(max_jobs=1, waiting_bytes=100)
    harness.submit("run", 90)
    harness.wait_started(1)
    harness.submit("first", 90)  # the first to wait is kept, whatever its size
    harness.submit("second", 20)  # 90 + 20 is past 100
    refused = harness.answer()
    assert refused["id"] == "second"
    assert refused["envelope"]["error"]["code"] == "TOO_MANY_CALLS"
    for gate in harness.release.values():
        gate.set()
    assert {harness.answer()["id"] for _ in range(2)} == {"run", "first"}


def test_limit_an_id_in_use_is_refused_with_no_id() -> None:
    harness = Harness(max_jobs=1)
    harness.submit("one")
    harness.wait_started(1)
    harness.submit("one")
    refused = harness.answer()
    assert refused["id"] is None
    assert refused["envelope"]["error"]["code"] == "USAGE"
    harness.release["one"].set()
    assert harness.answer()["id"] == "one"
    harness.submit("one")  # free again once it answered
    harness.release["one"].set()
    assert harness.answer()["id"] == "one"


def test_limit_a_cancelled_waiting_call_answers_cancelled_and_never_runs() -> None:
    harness = Harness(max_jobs=1)
    harness.submit("run")
    harness.wait_started(1)
    harness.submit("queued")
    harness.calls.cancel("queued")
    answer = harness.answer()
    assert answer["id"] == "queued"
    assert answer["envelope"]["error"]["code"] == "CANCELLED"
    harness.calls.cancel("nobody")  # a call that is gone is ignored
    harness.release["run"].set()
    assert harness.answer()["id"] == "run"
    assert harness.started == ["run"]


def test_limit_a_bug_in_a_command_still_answers_its_call() -> None:
    lines: list[dict[str, Any]] = []

    def boom(*args: Any) -> Any:
        raise RuntimeError("it broke")

    calls = Calls(
        boom,
        lambda payload: lines.append(payload) or True,
        lambda: False,
        max_jobs=1,
        waiting_bytes=10,
        make_token=FakeToken,
    )
    calls.submit(Request("x", ["version"], None, False), 1)
    assert calls.wait_idle(10)
    error = lines[0]["envelope"]["error"]
    assert lines[0]["id"] == "x"
    assert error["code"] == "INTERNAL"
    assert error["details"]["type"] == "RuntimeError"


def test_limit_a_signal_ends_the_session_after_the_grace_even_when_a_call_ignores_cancel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker, "CANCEL_GRACE_S", 0.5)
    inbound_read, inbound_write = os.pipe()
    outbound_read, outbound_write = os.pipe()
    stuck = threading.Event()
    release = threading.Event()

    def ignores_cancel(*args: Any) -> Any:
        stuck.set()
        release.wait(30)
        return {"ok": True, "schema": "vt.test.v1", "data": {}}

    with os.fdopen(inbound_read, "rb") as source, os.fdopen(outbound_write, "wb") as sink:
        session = worker.Session(
            source, sink, ignores_cancel, max_jobs=1, limit=1000, make_token=FakeToken
        )
        os.write(inbound_write, json.dumps({"id": "a", "argv": []}).encode() + b"\n")
        codes: list[int] = []
        thread = threading.Thread(target=lambda: codes.append(session.serve()), daemon=True)
        thread.start()
        assert stuck.wait(10)
        began = time.monotonic()
        session.interrupt()
        thread.join(10)
        assert codes == [runner.EXIT_CANCELLED]
        assert 0.4 < time.monotonic() - began < 5
        os.close(inbound_write)  # the reader thread ends, so that its source can be closed
        release.set()
    os.close(outbound_read)


# -- a real worker subprocess ---------------------------------------------------------------------


class Worker:
    """A ``vth worker --stdio`` subprocess started as the desktop app starts it: two pipes, no
    terminal, the home of the app. ``lines`` collects what it writes on stdout."""

    def __init__(self, home: Path, work: Path, env: dict[str, str], *, args: tuple[str, ...] = ()):
        self.home = home
        self.stderr_path = work / "worker.stderr"
        self.stderr = self.stderr_path.open("wb")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "vector_trading.cli.main", "worker", "--stdio", *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.stderr,
            cwd=work / "cwd",
            env=env,
        )
        self.lines: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.seen: list[dict[str, Any]] = []
        self.raw: list[bytes] = []
        self._thread = threading.Thread(target=self._pump, daemon=True)
        self._thread.start()

    @property
    def pid(self) -> int:
        return self.proc.pid

    def _pump(self) -> None:
        assert self.proc.stdout is not None
        try:
            for raw in self.proc.stdout:
                self.raw.append(raw)
                self.lines.put(json.loads(raw))
        except (OSError, ValueError):  # a test closed the pipe under this thread
            pass
        self.lines.put(None)

    def send(self, value: object) -> None:
        self.send_raw(json.dumps(value).encode() + b"\n")

    def send_raw(self, data: bytes) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(data)
        self.proc.stdin.flush()

    def call(self, call_id: str, argv: list[str], *, stream: bool = False, **fields: Any) -> None:
        self.send({"id": call_id, "argv": argv, "stdin": None, "stream": stream, **fields})

    def next(self, timeout: float = WAIT) -> dict[str, Any]:
        item = self.lines.get(timeout=timeout)
        assert item is not None, f"the worker closed its output: {self.errors()}"
        self.seen.append(item)
        return item

    def until(
        self, match: Callable[[dict[str, Any]], bool], timeout: float = WAIT
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            item = self.next(max(0.1, deadline - time.monotonic()))
            if match(item):
                return item

    def answer(self, call_id: str) -> dict[str, Any]:
        """The ``envelope`` answer of ``call_id`` (lines of other calls are kept in ``seen``)."""
        item = self.until(lambda i: i.get("id") == call_id and "envelope" in i)
        envelope: dict[str, Any] = item["envelope"]
        return envelope

    def ok(self, call_id: str, argv: list[str]) -> dict[str, Any]:
        self.call(call_id, argv)
        envelope = self.answer(call_id)
        assert envelope["ok"], envelope
        data: dict[str, Any] = envelope["data"]
        return data

    def errors(self) -> str:
        return self.stderr_path.read_text(errors="replace")

    def close_stdin(self) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.close()

    def finish(self, timeout: float = WAIT) -> int:
        """Close stdin and wait for the exit; every line left on stdout is read."""
        if self.proc.stdin is not None and not self.proc.stdin.closed:
            self.close_stdin()
        code = self.proc.wait(timeout)
        self._thread.join(10)
        while True:
            try:
                item = self.lines.get_nowait()
            except queue.Empty:
                break
            if item is not None:
                self.seen.append(item)
        self.stderr.close()
        return code

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)
        self.stderr.close()

    def children(self) -> list[int]:
        return children_of(self.pid)


def children_of(pid: int) -> list[int]:
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(")", 1)[1].split()
        except (OSError, IndexError):
            continue
        if fields[1] == str(pid) and fields[0] != "Z":
            found.append(int(entry.name))
    return found


def alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return False
    return state != "Z"


def wait_until(check: Callable[[], bool], timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return check()


def status_value(pid: int, field: str) -> int:
    for text in Path(f"/proc/{pid}/status").read_text().splitlines():
        if text.startswith(field + ":"):
            return int(text.split()[1])
    raise AssertionError(field)


def clean_env(base: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env.update(HOME=str(base), VT_HOME=str(base / "home"), NO_COLOR="1", **extra)
    return env


@pytest.fixture(scope="module")
def seeded(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A home with the sample panel and the sample alpha, built by the command line itself."""
    base = tmp_path_factory.mktemp("worker_seed")
    home = base / "home"
    (home / "alphas").mkdir(parents=True)
    (home / "alphas" / "sample_momentum.py").write_text(
        (ROOT / "alphas" / "sample_momentum.py").read_text()
    )
    out = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", "data", "sample", "--bars", "1200"],
        env=clean_env(base),
        cwd=base,
        capture_output=True,
        text=True,
        check=False,
        timeout=WAIT,
    )
    assert out.returncode == 0, out.stderr
    return base


@pytest.fixture
def start(
    seeded: Path, tmp_path: Path, request: pytest.FixtureRequest
) -> Iterator[Callable[..., Worker]]:
    """Starts a worker on its own copy of the seeded home and kills it at the end."""
    import shutil

    base = tmp_path / "base"
    shutil.copytree(seeded, base)
    (tmp_path / "cwd").mkdir()
    started: list[Worker] = []

    def make(*, env: dict[str, str] | None = None, args: tuple[str, ...] = ()) -> Worker:
        environ = clean_env(base, **(env or {}))
        found = Worker(base / "home", tmp_path, environ, args=args)
        started.append(found)
        return found

    make.base = base  # type: ignore[attr-defined]
    make.work = tmp_path  # type: ignore[attr-defined]
    yield make
    for found in started:
        found.kill()


def test_a_call_gets_an_answer_carrying_its_id(start: Callable[..., Worker]) -> None:
    w = start()
    w.call("c_1", VERSION)
    first = w.next()
    assert set(first) == {"id", "envelope"}
    assert first["id"] == "c_1"
    assert first["envelope"]["ok"] is True
    assert first["envelope"]["schema"] == "vt.version.v1"
    assert w.finish() == 0


def test_two_commands_answer_by_id_in_any_order(start: Callable[..., Worker]) -> None:
    w = start()
    w.call("slow", SLOW)
    w.call("quick", VERSION)
    quick = w.next()
    assert quick["id"] == "quick"  # the quick call does not wait for the slow one
    assert quick["envelope"]["ok"] is True
    slow = w.next()
    assert slow["id"] == "slow"
    assert slow["envelope"]["ok"] is True
    assert slow["envelope"]["schema"] == "vt.optimize.v1"
    assert w.finish() == 0


def test_a_streamed_call_sends_its_events_with_its_id_and_the_result_last(
    start: Callable[..., Worker],
) -> None:
    w = start()
    w.call("s_1", SLOW, stream=True)
    w.call("n_1", VERSION)
    events: list[dict[str, Any]] = []
    while True:
        item = w.until(lambda i: i["id"] == "s_1")
        assert set(item) == {"id", "event"}
        events.append(item["event"])
        if item["event"]["event"] in ("result", "error"):
            break
    names = [e["event"] for e in events]
    assert names[0] == "start"
    assert events[0]["call_id"] == "s_1"
    assert "progress" in names
    assert names[-1] == "result" and names.count("result") == 1
    assert events[-1]["ok"] is True and events[-1]["schema"] == "vt.optimize.v1"
    percents = [e["percent"] for e in events if e["event"] == "progress"]
    assert percents == sorted(percents)
    assert any(i.get("id") == "n_1" for i in w.seen)  # the other call answered meanwhile
    assert w.finish() == 0
    assert all(set(i) in ({"id", "envelope"}, {"id", "event"}) for i in w.seen)


def test_a_cancel_ends_that_call_as_cancelled_and_no_other(start: Callable[..., Worker]) -> None:
    w = start()
    w.call("keep", SLOW)
    w.call("stop", SLOW, stream=True)
    w.until(
        lambda i: i["id"] == "stop" and i["event"]["event"] == "start" if "event" in i else False
    )
    w.until(lambda i: i["id"] == "stop" and i.get("event", {}).get("event") == "progress")
    w.send({"cancel": "stop"})
    names: list[str] = []
    while True:
        item = w.until(lambda i: i["id"] == "stop")
        names.append(item["event"]["event"])
        if item["event"]["event"] in ("result", "error"):
            last = item["event"]
            break
    assert names[-2:] == ["cancelled", "error"]
    assert last["ok"] is False and last["error"]["code"] == "CANCELLED"
    kept = w.answer("keep")
    assert kept["ok"] is True  # the other call was not touched
    assert w.finish() == 0


def test_a_cancel_of_a_call_that_is_gone_or_unknown_is_ignored(
    start: Callable[..., Worker],
) -> None:
    w = start()
    w.ok("c_1", VERSION)
    w.send({"cancel": "c_1"})
    w.send({"cancel": "never-sent"})
    w.call("c_2", VERSION)
    assert w.answer("c_2")["ok"] is True
    assert w.finish() == 0
    assert [i["id"] for i in w.seen] == ["c_1", "c_2"]


def test_a_non_streamed_call_sends_no_event(start: Callable[..., Worker]) -> None:
    w = start()
    w.call("c_1", SHORT)
    assert w.answer("c_1")["ok"] is True
    assert w.finish() == 0
    assert all("event" not in i for i in w.seen)


BAD_LINES = [
    b"not json\n",
    b"\n",
    b"[1, 2, 3]\n",
    b'"just a string"\n',
    b'{"argv": ["version"]}\n',
    b'{"id": 7, "argv": ["version"]}\n',
    b'{"id": "x", "argv": "version"}\n',
    b'{"id": "x", "argv": ["version"], "stream": "yes"}\n',
    b'{"cancel": 7}\n',
    b"\xff\xfe\xfd\n",
    b"[" * 100_000 + b"\n",
]


def test_a_bad_line_gets_the_usage_envelope_and_the_worker_goes_on(
    start: Callable[..., Worker],
) -> None:
    w = start()
    for position, raw in enumerate(BAD_LINES):
        w.send_raw(raw)
        item = w.next()
        envelope = item["envelope"]
        assert envelope["ok"] is False and envelope["schema"] == "vt.error.v1", raw[:40]
        assert envelope["error"]["code"] == "USAGE", raw[:40]
        expected = "x" if raw.startswith(b'{"id": "x"') else None
        assert item["id"] == expected, raw[:40]
        w.call(f"after{position}", VERSION)
        assert w.answer(f"after{position}")["ok"] is True
    assert w.finish() == 0


def test_a_line_that_is_too_long_gets_the_usage_envelope_and_costs_no_memory(
    start: Callable[..., Worker],
) -> None:
    w = start(env={"VT_MAX_UPLOAD_MB": "1"})  # a line may be 1.33 MB + 1 MB of slack
    w.ok("warm", VERSION)
    before = status_value(w.pid, "VmHWM")
    limit = worker.line_limit(1)
    chunk = b"x" * (1 << 20)
    sent = 0
    w.send_raw(b'{"id": "big", "argv": ["version"], "stdin": "')
    while sent < 200 * (1 << 20):  # 200 MB of one line, 85 times the limit
        w.send_raw(chunk)
        sent += len(chunk)
    w.send_raw(b'"}\n')
    refused = w.next()
    assert refused["id"] is None
    assert refused["envelope"]["error"]["code"] == "USAGE"
    assert str(limit) in refused["envelope"]["error"]["message"]
    after = status_value(w.pid, "VmHWM")
    print("VmHWM of the worker, kB: before", before, "after 200 MB of one line", after)
    assert after - before < 20_000, (before, after)  # kB: the line was not kept
    w.call("next", VERSION)
    assert w.answer("next")["ok"] is True
    # A line within the limit is still served: its stdin reaches the command.
    w.send({"id": "fits", "argv": VERSION, "stdin": "y" * 1_000_000, "stream": False})
    assert w.answer("fits")["ok"] is True
    assert w.finish() == 0


def test_a_command_that_is_not_a_gateway_command_is_refused(start: Callable[..., Worker]) -> None:
    w = start()
    for position, argv in enumerate(
        (["worker", "--stdio"], ["serve"], ["ui"], ["profiles", "init", "-o", "x"], ["nope"], [])
    ):
        w.call(f"c{position}", argv)
        envelope = w.answer(f"c{position}")
        assert envelope["ok"] is False
        assert envelope["error"]["code"] == "USAGE", argv
    w.call("help", ["runs", "--help"])
    assert w.answer("help")["error"]["code"] == "USAGE"
    assert w.finish() == 0
    assert not w.children()


def test_max_jobs_run_at_once_and_the_others_wait_in_order(start: Callable[..., Worker]) -> None:
    w = start(env={"VT_MAX_JOBS": "2"})
    ids = ["a", "b", "c", "d"]
    for call_id in ids:
        w.call(call_id, MEDIUM, stream=True)
    deadline = time.monotonic() + WAIT
    done: list[str] = []
    started: list[str] = []
    while len(done) < len(ids) and time.monotonic() < deadline:
        item = w.next()
        kind = item.get("event", {}).get("event")
        if kind == "start":
            started.append(item["id"])
            assert len(started) - len(done) <= 2, (started, done)  # never more than max_jobs
        if kind in ("result", "error"):
            assert item["event"]["ok"] is True
            done.append(item["id"])
    assert sorted(done) == ids
    assert started == ids  # the waiting ones started in the order they came
    assert w.finish() == 0


def test_end_of_stdin_ends_the_worker_with_exit_0_after_its_calls_finish(
    start: Callable[..., Worker],
) -> None:
    w = start()
    w.call("one", MEDIUM)
    w.call("two", MEDIUM)
    w.call("three", VERSION)
    w.close_stdin()
    assert w.finish() == 0
    assert sorted(i["id"] for i in w.seen) == ["one", "three", "two"]
    assert all(i["envelope"]["ok"] for i in w.seen)
    assert "stopped (exit 0)" in w.errors()


def test_a_last_line_without_a_newline_is_still_a_request(start: Callable[..., Worker]) -> None:
    w = start()
    w.send_raw(json.dumps({"id": "tail", "argv": VERSION}).encode())
    w.close_stdin()
    assert w.answer("tail")["ok"] is True
    assert w.proc.wait(WAIT) == 0


def test_a_flood_of_requests_is_bounded_and_every_request_is_answered_once(
    start: Callable[..., Worker],
) -> None:
    # The held call must not grow while the requests are sent, or its memory is counted as theirs:
    # a query that holds none, after a first one has loaded the modules.
    w = start(env={"VT_MAX_JOBS": "1", **SQL_ENV})
    w.ok("warm", VERSION)
    w.ok("warm-sql", SQL_FAST)
    before = status_value(w.pid, "VmHWM")
    w.call("hold", SQL_SLOW, stream=True)
    w.until(lambda i: i["id"] == "hold" and i["event"]["event"] == "start")
    count = 3000
    for number in range(count):
        w.call(f"f{number}", VERSION)
    refused = 0
    for _ in range(count - worker.MAX_WAITING):  # these come back at once, the others wait
        item = w.until(lambda i: "envelope" in i)
        assert item["envelope"]["error"]["code"] == "TOO_MANY_CALLS"
        assert item["envelope"]["error"]["details"] == {"limit": str(worker.MAX_WAITING)}
        refused += 1
    assert refused == count - worker.MAX_WAITING
    after = status_value(w.pid, "VmHWM")  # while the 3000 requests were sent and 256 wait
    w.send({"cancel": "hold"})
    assert w.finish() == 0
    answers = [i["id"] for i in w.seen if "envelope" in i and i["id"].startswith("f")]
    assert len(answers) == count  # once each
    assert len(set(answers)) == count
    print("VmHWM of the worker, kB: before", before, "after 3000 requests", after)
    assert after - before < 20_000, (before, after)  # kB
    ok = [i for i in w.seen if i.get("envelope", {}).get("ok") and i["id"].startswith("f")]
    assert len(ok) == worker.MAX_WAITING


# -- what stdout carries --------------------------------------------------------------------------

#: An alpha may call ``print`` (its imports are fenced, so nothing else): in a terminal command
#: those lines would sit in the output of the command.
NOISY_ALPHA = """
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="noisy", description="prints but does not answer")
def noisy(df: DataFrame, lookback: int = 10) -> Series:
    print("a print of the alpha")
    return (df["close"].pct_change(lookback) > 0) * 1.0
"""

ISOLATE = r"""
import os, subprocess, sys, warnings
from vector_trading.cli.commands import worker

source, sink = worker._own_stdio()
print("a print")
sys.stdout.write("a write to sys.stdout\n")
sys.stdout.flush()
os.write(1, b"a write to descriptor 1\n")
warnings.warn("a warning")
subprocess.run(["sh", "-c", "echo a child; cat"], check=True)  # cat reads the replaced stdin
sink.write(b'{"id":"x"}\n')
sink.flush()
assert source.read() == b"request\n"  # the protocol still reads the app's input
assert os.read(0, 10) == b""  # and nothing else does
"""


def test_the_replaced_descriptors_keep_every_other_writer_off_stdout(tmp_path: Path) -> None:
    out = subprocess.run(
        [sys.executable, "-c", ISOLATE],
        input=b"request\n",
        capture_output=True,
        cwd=tmp_path,
        timeout=WAIT,
        check=False,
    )
    assert out.returncode == 0, out.stderr.decode()
    assert out.stdout == b'{"id":"x"}\n'
    errors = out.stderr.decode()
    for text in (
        "a print",
        "a write to sys.stdout",
        "a write to descriptor 1",
        "a child",
        "a warning",
    ):
        assert text in errors, text


def test_nothing_but_answers_reach_stdout_and_a_print_goes_to_stderr(
    start: Callable[..., Worker],
) -> None:
    w = start()
    (start.base / "home" / "alphas" / "noisy.py").write_text(NOISY_ALPHA)  # type: ignore[attr-defined]
    w.call("noisy", ["backtest", "-a", "noisy", "-d", "sample_panel"])
    envelope = w.answer("noisy")
    assert envelope["ok"] is True, envelope
    assert w.finish() == 0
    assert len(w.raw) == 1  # every line of stdout is an answer with an id
    assert json.loads(w.raw[0])["id"] == "noisy"
    assert "a print of the alpha" in w.errors()


def test_the_worker_opens_no_socket_and_no_port_and_no_file_the_app_did_not_pass(
    start: Callable[..., Worker],
) -> None:
    w = start()
    w.ok("a", BACKTEST)
    w.ok("b", CACHE_STATUS)
    w.ok("c", ["runs", "list"])
    targets = {entry.name: os.readlink(entry) for entry in Path(f"/proc/{w.pid}/fd").iterdir()}
    assert not [t for t in targets.values() if t.startswith("socket:")], targets
    for number in ("0", "1", "2"):
        assert targets[number] != "/dev/null" or number == "0"
    assert targets["0"] == "/dev/null"  # nothing reads the app's input but the protocol
    assert Path(f"/proc/{w.pid}/net/tcp").exists()
    listening = [
        row
        for row in Path(f"/proc/{w.pid}/net/tcp").read_text().splitlines()[1:]
        if row.split()[3] == "0A"
    ]
    inodes = {t[8:-1] for t in targets.values() if t.startswith("socket:")}
    assert not [row for row in listening if row.split()[9] in inodes]
    assert w.finish() == 0
    base: Path = start.base  # type: ignore[attr-defined]
    assert list((start.work / "cwd").iterdir()) == []  # type: ignore[attr-defined]
    assert {p.name for p in base.iterdir()} <= {"home"}, list(base.iterdir())


# -- one data cache for the process ---------------------------------------------------------------


def test_the_second_backtest_of_a_dataset_is_served_by_the_cache(
    start: Callable[..., Worker],
) -> None:
    w = start()
    first = w.ok("b1", BACKTEST)
    mine = [p for p in w.ok("s1", CACHE_STATUS)["processes"] if p["answering"]]
    assert len(mine) == 1 and mine[0]["kind"] == "worker" and mine[0]["pid"] == w.pid
    assert mine[0]["misses"] >= 1 and mine[0]["hits"] == 0
    assert [e["dataset"] for e in mine[0]["entries"]] == ["sample_panel"]
    second = w.ok("b2", BACKTEST)
    after = [p for p in w.ok("s2", CACHE_STATUS)["processes"] if p["answering"]][0]
    assert after["hits"] >= 1
    assert after["misses"] == mine[0]["misses"]  # the second load was not a miss
    assert after["entries"][0]["hits"] >= 1
    assert first["metrics"] == second["metrics"]  # the cache changes no result
    assert w.finish() == 0


# -- data sql through the worker ------------------------------------------------------------------


def pipe_inodes(pid: int) -> set[str]:
    found = set()
    for entry in Path(f"/proc/{pid}/fd").iterdir():
        try:
            target = os.readlink(entry)
        except OSError:
            continue
        if target.startswith("pipe:"):
            found.add(target)
    return found


def wait_for_child(w: Worker) -> int:
    assert wait_until(lambda: bool(w.children()), 30), "data sql started no child"
    return w.children()[0]


def test_data_sql_through_the_worker_runs_in_a_child_and_the_worker_stays_clean(
    start: Callable[..., Worker],
) -> None:
    w = start()
    limits = Path(f"/proc/{w.pid}/limits").read_text()
    page = w.ok("q", SQL_FAST)
    assert page["columns"][0]["name"] == "n" and page["rows"][0][0] > 0
    assert not any(
        "duckdb" in line for line in Path(f"/proc/{w.pid}/maps").read_text().splitlines()
    )
    assert Path(f"/proc/{w.pid}/limits").read_text() == limits  # no limit set on itself
    assert not w.children()
    assert w.finish() == 0


def test_the_data_sql_child_inherits_neither_stdin_nor_stdout_of_the_worker(
    start: Callable[..., Worker],
) -> None:
    w = start(env=SQL_ENV)
    assert w.proc.stdin is not None and w.proc.stdout is not None
    app_pipes = {
        f"pipe:[{os.fstat(w.proc.stdin.fileno()).st_ino}]",
        f"pipe:[{os.fstat(w.proc.stdout.fileno()).st_ino}]",
    }
    w.call("slow", SQL_SLOW)
    child = wait_for_child(w)
    mine = pipe_inodes(w.pid)
    assert app_pipes <= mine  # the worker holds them, on descriptors of its own
    assert not (pipe_inodes(child) & app_pipes)
    for number in ("0", "1"):
        assert os.readlink(f"/proc/{child}/fd/{number}") not in app_pipes
    w.send({"cancel": "slow"})
    assert w.answer("slow")["error"]["code"] == "CANCELLED"
    assert w.finish() == 0


def test_a_cancelled_data_sql_leaves_no_child_process(start: Callable[..., Worker]) -> None:
    w = start(env=SQL_ENV)
    w.call("slow", SQL_SLOW, stream=True)
    child = wait_for_child(w)
    w.send({"cancel": "slow"})
    last = w.until(lambda i: i.get("event", {}).get("event") in ("result", "error"))
    assert last["event"]["error"]["code"] == "CANCELLED"
    assert wait_until(lambda: not alive(child), 10), "the SQL child outlived its cancel"
    assert w.children() == []
    w.ok("after", VERSION)
    assert w.finish() == 0


def test_the_end_of_stdin_kills_a_running_data_sql(start: Callable[..., Worker]) -> None:
    w = start(env=SQL_ENV)
    w.call("slow", SQL_SLOW)
    child = wait_for_child(w)
    w.close_stdin()
    assert w.proc.wait(30) == 0
    assert not alive(child)
    w._thread.join(10)


PARENT = """
import json, subprocess, sys
worker = subprocess.Popen(
    [sys.executable, "-m", "vector_trading.cli.main", "worker", "--stdio"],
    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
)
request = {"id": "slow", "argv": json.loads(sys.argv[1]), "stdin": None, "stream": False}
worker.stdin.write(json.dumps(request).encode() + b"\\n")
worker.stdin.flush()
print(worker.pid, flush=True)
worker.wait()
"""


def test_killing_the_parent_while_data_sql_runs_leaves_no_orphan(
    start: Callable[..., Worker],
) -> None:
    start(env=SQL_ENV)  # a home and a working folder
    base: Path = start.base  # type: ignore[attr-defined]
    parent = subprocess.Popen(
        [sys.executable, "-c", PARENT, json.dumps(SQL_SLOW)],
        stdout=subprocess.PIPE,
        env=clean_env(base, **SQL_ENV),
        cwd=start.work / "cwd",  # type: ignore[attr-defined]
    )
    try:
        assert parent.stdout is not None
        pid = int(parent.stdout.readline())
        child = wait_for_child_pid(pid)
        parent.kill()
        parent.wait(10)
        assert wait_until(lambda: not alive(pid), 10), "the worker outlived its parent"
        assert wait_until(lambda: not alive(child), 5), "the SQL child outlived its worker"
    finally:
        parent.kill()
        parent.wait(10)


def wait_for_child_pid(pid: int) -> int:
    assert wait_until(lambda: bool(children_of(pid)), 30), "data sql started no child"
    return children_of(pid)[0]


# -- exit: signals, a closed output, half-written files ---------------------------------------------


def test_a_signal_cancels_the_calls_and_ends_the_worker_with_exit_4(
    start: Callable[..., Worker],
) -> None:
    w = start()
    w.call("slow", SLOW, stream=True)
    w.until(lambda i: i["id"] == "slow" and i["event"]["event"] == "progress")
    w.proc.send_signal(signal.SIGTERM)
    code = w.proc.wait(WAIT)
    assert code == runner.EXIT_CANCELLED
    w._thread.join(10)
    lines = [json.loads(raw) for raw in w.raw]
    last = [i for i in lines if i["id"] == "slow"][-1]["event"]
    assert last["event"] == "error" and last["error"]["code"] == "CANCELLED"
    db = start.base / "home"  # type: ignore[attr-defined]
    for path in db.rglob("*.sqlite*"):
        if path.suffix == ".sqlite3" or path.name.endswith(".sqlite"):
            with sqlite3.connect(path) as conn:
                assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert not [p for p in db.rglob("*") if p.suffix in (".tmp", ".part") or ".tmp" in p.name]


def signal_another_thread(pid: int, signum: int) -> None:
    """Send ``signum`` to a thread of ``pid`` that is not its main one, as the system may do with
    any signal of the process. A thread that blocks the signal is no choice of the system."""
    for task in sorted(Path(f"/proc/{pid}/task").iterdir(), key=lambda t: int(t.name)):
        if int(task.name) == pid:
            continue
        fields = dict(t.split(":", 1) for t in (task / "status").read_text().splitlines())
        if not int(fields["SigBlk"], 16) >> (signum - 1) & 1:
            assert ctypes.CDLL(None).tgkill(pid, int(task.name), signum) == 0
            return
    raise AssertionError("the process has no other thread that takes the signal")


@pytest.mark.parametrize("name", ["SIGTERM", "SIGINT", "SIGHUP"])
def test_a_signal_that_another_thread_gets_ends_the_worker_with_exit_4(
    start: Callable[..., Worker], name: str
) -> None:
    """Python runs a handler only in the main thread, and only when that thread wakes up."""
    w = start()
    w.call("slow", SLOW, stream=True)
    w.until(lambda i: i["id"] == "slow" and i["event"]["event"] == "progress")
    signal_another_thread(w.pid, getattr(signal, name))
    assert w.proc.wait(5) == runner.EXIT_CANCELLED
    w._thread.join(10)
    last = json.loads(w.raw[-1])
    assert last["id"] == "slow" and last["event"]["error"]["code"] == "CANCELLED"


def test_an_idle_worker_hears_the_signal_and_uses_no_measurable_processor_time(
    start: Callable[..., Worker],
) -> None:
    w = start()
    w.ok("ready", VERSION)
    time.sleep(1)  # what the start left to do is over

    def used() -> int:
        fields = Path(f"/proc/{w.pid}/stat").read_text().rsplit(")", 1)[1].split()
        return int(fields[11]) + int(fields[12])  # user and system time in ticks

    before = used()
    time.sleep(3)
    assert (used() - before) / os.sysconf("SC_CLK_TCK") <= 0.03
    signal_another_thread(w.pid, signal.SIGTERM)
    assert w.proc.wait(5) == runner.EXIT_CANCELLED


def test_a_closed_output_cancels_the_calls_and_ends_the_worker(
    start: Callable[..., Worker],
) -> None:
    w = start()
    w.call("slow", SLOW, stream=True)
    w.until(lambda i: i["id"] == "slow" and i["event"]["event"] == "progress")
    assert w.proc.stdout is not None
    w.proc.stdout.close()  # the app stopped reading
    assert w.proc.wait(WAIT) == 0
    assert "stopped" in w.errors()


def test_no_half_written_file_is_left_when_the_input_closes_during_calls(
    start: Callable[..., Worker],
) -> None:
    w = start()
    w.call("one", MEDIUM)
    w.call("two", BACKTEST)
    w.close_stdin()
    assert w.proc.wait(WAIT) == 0
    home: Path = start.base / "home"  # type: ignore[attr-defined]
    leftovers = [p.name for p in home.rglob("*") if ".tmp" in p.name or p.suffix == ".part"]
    assert leftovers == []
    for path in home.rglob("*.sqlite3"):
        with sqlite3.connect(path) as conn:
            assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)


# -- the command itself -----------------------------------------------------------------------------


def test_the_worker_without_stdio_is_a_usage_error_with_an_envelope(
    seeded: Path, tmp_path: Path
) -> None:
    out = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", "worker", "--json"],
        env=clean_env(seeded),
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=WAIT,
        check=False,
        stdin=subprocess.DEVNULL,
    )
    assert out.returncode == 1
    envelope = json.loads(out.stdout)
    assert envelope["ok"] is False and envelope["error"]["code"] == "CONFIG_ERROR"
    assert "--stdio" in envelope["error"]["message"]


def test_the_worker_is_registered_and_is_no_gateway_command() -> None:
    from vector_trading.cli.main import root_command

    root_command()
    spec = runner.REGISTRY["worker"]
    assert spec.gateway is False and spec.stream is False
    assert spec.schema == "vt.worker.v1"
