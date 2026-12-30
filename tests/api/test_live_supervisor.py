"""A live session comes back by itself (Spec 33 section 14.9), with real processes.

The server is the real application in a process of its own, without a socket; the sessions are the
real process of a session. Only two things are stand-ins: the clock of the sessions, a file of the
home, and the venue. The stand-in of the venue writes down each request when it arrives, before it
answers, so an order counts also when nobody heard the answer; and it keeps its orders in a file, so
the next process finds them. No test reaches a real venue.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import psutil
import pytest
from fastapi.testclient import TestClient

from tests.cli.test_live_process import (  # noqa: F401 - _clean is a fixture of this module too
    KEY,
    ROOT,
    Shared,
    _clean,
    in_front,
    launch,
    processes,
    until,
    want_of,
)
from vector_trading.connectors.service import ConnectorService, utc_now
from vector_trading.server.app import create_app
from vector_trading.services import live_process, live_supervisor
from vector_trading.services.alerts import AlertStore
from vector_trading.services.bots._lock import is_locked
from vector_trading.services.live_session_base import SUPERVISOR_LOCK
from vector_trading.services.settings import load_settings

pytestmark = pytest.mark.skipif(os.name != "posix", reason="SIGKILL")

#: The files that tell a session to die, and a comeback to make the mistake that the tests look for.
UNANSWERED, ANSWERED, REPEATS = "dies unanswered", "dies answered", "repeats"


class Desk(Shared):
    """The world of the process tests, with a venue that several processes share and a clock that
    goes on from the time in its file."""

    def clock(self) -> datetime:
        written = (self.home / "clock.txt").stat().st_mtime
        return super().clock() + timedelta(seconds=max(0.0, time.time() - written))

    def handler(self, request: httpx.Request) -> httpx.Response:
        kept = self.home / "venue.json"
        if request.method == "POST":  # on its arrival: whoever dies now has sent it
            order = json.loads(request.content)["client_order_id"]
            with (self.home / "arrived.txt").open("a") as file:
                file.write(f"{request.url.path} {order}\n")
            last = {"url": str(request.url), "headers": dict(request.headers)}
            text = json.dumps({**last, "content": request.content.decode()})
            (self.home / "last.json").write_text(text)
        if kept.exists():
            self.mock.load(kept)
        answer = super().handler(request)
        part = self.home / "venue.part"
        self.mock.save(part)
        part.replace(kept)
        if request.method == "POST":
            self.die_if(UNANSWERED)
        return answer

    def die_if(self, moment: str) -> None:
        mark = self.home / moment
        if mark.exists():
            mark.unlink()
            # Nobody asks for an order in the first 90 s after its send: that time goes by now.
            self.now = self.clock() + timedelta(minutes=2)
            self.tick()
            os.kill(os.getpid(), signal.SIGKILL)

    def arrivals(self) -> Counter[str]:
        """How often each order id arrived at the venue."""
        path = self.home / "arrived.txt"
        lines = path.read_text().splitlines() if path.exists() else []
        return Counter(line.partition(" ")[2] for line in lines)


def program(name: str, *args: str) -> list[str]:
    code = (
        f"import sys; sys.path.insert(0, {str(ROOT)!r}); "
        f"from tests.python import venue_double; venue_double.serve_all(); "
        f"from tests.api import test_live_supervisor as t; sys.exit(t.{name}(*sys.argv[1:]))"
    )
    return [sys.executable, "-c", code, *args]


def runner(key: str) -> int:
    """The process of a session. It can kill itself once its order is answered and written down."""
    desk = Desk(Path(os.environ["VT_HOME"]))
    submit = ConnectorService.submit

    async def submitted(self: ConnectorService, *args: Any, **kwargs: Any) -> Any:
        done = await submit(self, *args, **kwargs)
        desk.die_if(ANSWERED)
        return done

    ConnectorService.submit = submitted  # type: ignore[method-assign]
    comeback = os.environ.get(live_process.MARK) == live_process.COMEBACK
    if comeback and (desk.home / REPEATS).exists():  # the planted mistake
        desk.handler(httpx.Request("POST", **json.loads((desk.home / "last.json").read_text())))
    return live_process.main([key], connect=desk.service, clock=desk.clock)


def broken(key: str) -> int:
    return 1


def server(home: str, pause: str, process: str) -> int:
    """The application of ``vth serve`` until its input ends."""
    if float(pause):
        live_supervisor.TICK = 0.1  # type: ignore[misc]
        live_supervisor.PAUSES = (float(pause),) * 4  # type: ignore[misc]
    live_process.child_command = lambda key: program(process, key)
    with TestClient(application(Path(home))):
        print("up", flush=True)
        sys.stdin.read()
    return 0


def application(home: Path, checks: bool = True) -> Any:
    settings = load_settings({"VT_HOME": str(home)})
    return create_app(settings, web_dist=home / "no_ui", scheduler=False, checks=checks)


class Server:
    def __init__(self, home: Path, pause: float = 0.2, process: str = "runner") -> None:
        self.child = subprocess.Popen(
            program("server", str(home), str(pause), process),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=(home / "server.log").open("ab"),
            cwd=ROOT,
        )
        assert self.child.stdout is not None
        assert self.child.stdout.readline() == b"up\n", (home / "server.log").read_text()
        until(lambda: is_locked(home / "connectors" / SUPERVISOR_LOCK))

    def kill(self) -> None:
        self.child.kill()
        self.end()

    def end(self) -> None:
        for pipe in (self.child.stdin, self.child.stdout):
            if pipe is not None:
                pipe.close()
        self.child.wait(30)


@pytest.fixture
def desk(tmp_path: Path) -> Iterator[Desk]:
    made = Desk(tmp_path / "home")
    made.tick()
    servers: list[Server] = []
    made.serve = lambda **how: servers.append(Server(made.home, **how)) or servers[-1]  # type: ignore
    yield made
    for one in servers:
        if one.child.poll() is None:
            one.kill()
    for process in processes(made.home):  # none, unless the test failed
        with suppress(psutil.NoSuchProcess):  # it ended by itself since the list was made
            process.kill()


def started(desk: Desk) -> Any:
    """``live start``; its process."""
    launch(desk, command=lambda key: program("runner", key))
    (process,) = processes(desk.home)
    return process


def ended(process: psutil.Process) -> bool:
    """Also when it is gone between the two questions: the second one then raises."""
    try:
        return not process.is_running() or process.status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


def back(desk: Desk, gone: int, seconds: float = 60.0) -> Any:
    """Wait until another process than ``gone`` runs the session, with every order settled."""

    def ready() -> bool:
        shown = desk.status()
        return shown["state"] == "running" and shown["back"]["count"] > 0

    until(ready, seconds)
    (process,) = processes(desk.home)
    assert process.pid != gone
    return process


def decides(desk: Desk) -> None:
    """One more bar closes and is decided."""
    desk.tick(1)
    name = desk.bars[-1].strftime("%Y-%m-%dT%H:%M:%SZ")
    until(lambda: desk.status()["bar"] == {"at": name, "state": "done", "reason": None})


def ends(desk: Desk) -> None:
    """``live stop``, and no process of the session is left."""
    done = live_process.stop(desk.settings, KEY, clock=desk.clock)
    assert (done["state"], done["wanted"]) == ("stopped", False)
    until(lambda: not processes(desk.home))


def dead(desk: Desk) -> None:
    """No process of the session is left, and the lock of its runner is free. A killed process looks
    dead a few milliseconds before its last thread lets go of the lock, and so long the session is
    still told as ``running``."""
    until(lambda: not processes(desk.home) and not desk.files.locked())


def alerts(desk: Desk) -> list[tuple[str, str | None]]:
    found = AlertStore(desk.settings.db_path, utc_now).list()["items"]
    return sorted((item["kind"], item["details"].get("code")) for item in found)


# -- the acceptance of FINAL-5706 ------------------------------------------------------------------


def test_a_killed_runner_is_back_within_30_s_and_decides_the_next_bar_once(desk: Any) -> None:
    """With the pauses of the product."""
    desk.serve(pause=0)
    first = started(desk)
    decides(desk)
    session = desk.status()["session"]
    began = time.monotonic()
    first.kill()
    second = back(desk, first.pid, 30.0)
    assert time.monotonic() - began >= live_supervisor.PAUSES[0] - 1
    assert second.pid != first.pid and len(want_of(desk)["crashes"]) == 1
    assert (desk.status()["session"], desk.status()["back"]["count"]) == (session, 1)
    decides(desk)
    assert sorted(desk.arrivals().values()) == [1, 1]
    ends(desk)


def test_a_new_server_brings_a_session_back_whose_server_died_with_it(desk: Any) -> None:
    server = desk.serve()
    first = started(desk)
    server.kill()
    first.kill()
    dead(desk)
    gone = desk.status()
    assert (gone["state"], (gone["wait"] or {}).get("reason")) == ("waiting", "RESTART"), gone
    assert gone["needs_restart"] and "Start vth serve" in gone["wait"]["message"], gone
    desk.tick(1)  # a bar closes while nobody is there: it is not traded
    desk.serve()
    back(desk, first.pid)
    decides(desk)
    assert list(desk.arrivals().values()) == [1]
    ends(desk)


@pytest.mark.parametrize("repeats", [False, True], ids=["as it is", "with a planted repeat"])
@pytest.mark.parametrize("moment", [UNANSWERED, ANSWERED])
def test_a_runner_killed_right_after_a_send_sends_that_id_once(
    desk: Any, moment: str, repeats: bool
) -> None:
    """The order arrived at the venue and the process is gone, before or after it heard the answer.
    The next one settles it by reading. A comeback that sends it again is counted: so the count of
    1 says something."""
    desk.serve()
    first = started(desk)
    (desk.home / moment).touch()
    if repeats:
        (desk.home / REPEATS).touch()
    desk.tick(1)
    until(lambda: ended(first))
    assert not (desk.home / moment).exists()
    (order,) = desk.arrivals()
    back(desk, first.pid)
    (desk.home / REPEATS).unlink(missing_ok=True)
    decides(desk)
    counts = desk.arrivals()
    assert counts.pop(order) == (2 if repeats else 1)
    assert list(counts.values()) == [1]
    ends(desk)


def test_a_new_server_starts_nothing_after_a_stop(desk: Any) -> None:
    server = desk.serve()
    started(desk)
    ends(desk)
    before = want_of(desk)
    server.kill()
    desk.serve()
    desk.tick(1)
    time.sleep(1.0)  # ten looks of the supervisor
    assert processes(desk.home) == [] and want_of(desk) == before
    assert desk.arrivals() == {} and alerts(desk) == []


# -- the rest of what comes back and what does not -------------------------------------------------


def test_a_server_that_stops_leaves_the_runner_alone(desk: Any) -> None:
    server = desk.serve()
    first = started(desk)
    server.end()
    assert server.child.returncode == 0
    assert not is_locked(desk.home / "connectors" / SUPERVISOR_LOCK)
    decides(desk)
    desk.serve()
    time.sleep(0.5)
    (still,) = processes(desk.home)
    assert still.pid == first.pid and want_of(desk)["crashes"] == []
    ends(desk)


def test_a_session_that_dies_at_every_start_is_over_after_five_crashes(desk: Any) -> None:
    """With one alert, and ``live status`` says why."""
    first = started(desk)
    first.kill()
    desk.serve(process="broken")
    until(lambda: want_of(desk)["wanted"] == "stopped")
    want = want_of(desk)
    assert (len(want["crashes"]), want["ended"]["code"]) == (5, "LIVE_SESSION_CRASHING")
    shown = desk.status()
    assert (shown["state"], shown["stop"]["code"]) == ("stopped", "LIVE_SESSION_CRASHING")
    assert "does not come back by itself" in shown["stop"]["message"]
    assert alerts(desk) == [("live_session_stopped", "LIVE_SESSION_CRASHING")]
    time.sleep(0.5)
    assert processes(desk.home) == [] and alerts(desk) == [
        ("live_session_stopped", "LIVE_SESSION_CRASHING")
    ]


def front(home: str) -> int:
    in_front(Desk(Path(home)))
    return 0


def test_a_session_in_front_does_not_come_back(desk: Any) -> None:
    """Its terminal is gone. The supervisor clears its request and tells the person."""
    child = subprocess.Popen(program("front", str(desk.home)), cwd=ROOT)
    try:
        until(lambda: desk.status()["state"] == "running")
        desk.serve()
        time.sleep(0.5)
        assert want_of(desk)["wanted"] == "running"
    finally:
        child.kill()
        child.wait(30)
    until(lambda: want_of(desk)["wanted"] == "stopped")
    assert want_of(desk)["ended"]["code"] == "LIVE_SESSION_INTERRUPTED"
    assert processes(desk.home) == []
    assert alerts(desk) == [("live_session_stopped", "LIVE_SESSION_INTERRUPTED")]


@pytest.mark.parametrize("checks", [True, False])
def test_the_supervisor_runs_with_the_other_loops_of_the_server(
    tmp_path: Path, checks: bool
) -> None:
    lock = tmp_path / "connectors" / SUPERVISOR_LOCK
    with TestClient(application(tmp_path, checks)):
        if checks:
            until(lambda: is_locked(lock), 10)
        else:
            time.sleep(0.2)
            assert not lock.exists()
    assert not is_locked(lock)
