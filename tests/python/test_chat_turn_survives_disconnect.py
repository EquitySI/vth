"""A chat turn belongs to the server, not to the request that started it (#727).

Every test runs a real ``uvicorn`` server on ``127.0.0.1`` over a temporary home and a fake ``agy``
program, and the disconnect is a real one: the client closes its socket. A reload, a closed tab or
a dropped connection never ends the turn: the reply is stored when the program ends. A turn that
fails stores a message that says it failed, in words a stop does not use. The Stop button (the
cancel route) and a server shutdown still end the program, and no program is left running.

The waits are on events (a stored message, a process that ended), each with a deadline that only
fails a test; no test sleeps to make a race come out one way.
"""

from __future__ import annotations

import contextlib
import json
import os
import socket
import stat
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn

from tests.cli.test_harness_program_caller import stand_in_harnesses
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.server.app import create_app
from vector_trading.services.chat import (
    ChatStore,
    Message,
    get_config_path,
    get_db_path,
    update_harness_config,
)
from vector_trading.services.settings import load_settings

__all__ = ["made_harnesses"]

pytestmark = [
    pytest.mark.skipif(sys.platform == "win32", reason="the fake agy is a script"),
    pytest.mark.usefixtures("made_harnesses"),
]

DEADLINE = 20.0
REPLY = "the reply of a long turn"
STOPPED_WORDS = "Stopped before the reply was finished"

#: The fake agy: ``[[slow:N]]`` in the prompt makes the turn last N seconds, ``[[hang]]`` makes it
#: last until it is stopped, ``[[fail]]`` ends it with exit code 1. Each turn writes its pid.
FAKE_AGY = """#!{python}
import json, os, re, sys, time

argv = sys.argv[1:]
if argv[:1] == ["--version"]:
    print("1.5.29")
    sys.exit(0)
if argv[:1] == ["models"]:
    print("fake-model-low\\tFake Model (Low)")
    sys.exit(0)
prompt = argv[argv.index("-p") + 1]
with open({pids!r}, "a", encoding="utf-8") as pids:
    pids.write(str(os.getpid()) + "\\n")
slow = re.search(r"\\[\\[slow:([0-9.]+)\\]\\]", prompt)
if "[[hang]]" in prompt:
    time.sleep(120)
if slow:
    time.sleep(float(slow.group(1)))
if "[[fail]]" in prompt:
    sys.stderr.write("the model is not available\\n")
    sys.exit(1)
result = {{"type": "result", "session_id": "c-1", "result": {reply!r}}}
print(json.dumps(result))
"""


def wait_until(check: Callable[[], bool], timeout: float = DEADLINE) -> bool:
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.01)
    return True


def running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A process that ended but is not reaped yet is a zombie; it runs nothing.
    with contextlib.suppress(OSError):
        status = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        return status.rsplit(")", 1)[1].split()[0] != "Z"
    return True


class Fake:
    """The home of one test: the fake agy, its pid log and the chat store."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.pids_file = home / "agy.pids"
        script = home / "fake-agy"
        script.write_text(
            FAKE_AGY.format(python=sys.executable, pids=str(self.pids_file), reply=REPLY),
            encoding="utf-8",
        )
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        update_harness_config(get_config_path(home), "agy", path=str(script))
        self.store = ChatStore(get_db_path(home))

    def pids(self) -> list[int]:
        if not self.pids_file.exists():
            return []
        return [int(x) for x in self.pids_file.read_text(encoding="utf-8").split()]

    def messages(self) -> list[Message]:
        return [m for s in self.store.list_sessions() for m in self.store.get_messages(s.id)]

    def roles(self) -> list[str]:
        return [m.role for m in self.messages()]


class Server:
    def __init__(self, server: uvicorn.Server, port: int) -> None:
        self.server = server
        self.port = port

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"


@contextlib.contextmanager
def serve(home: Path) -> Iterator[Server]:
    app = create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "none")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False, lifespan="on"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        assert wait_until(lambda: server.started), "the server did not start"
        yield Server(server, port)
    finally:
        server.should_exit = True
        thread.join(timeout=DEADLINE)
        sock.close()


def turn_body(prompt: str) -> dict[str, Any]:
    argv = ["chat", "send", "--new", "--harness", "agy", "--", "new", prompt]
    return {"argv": argv}


class Stream:
    """One ``POST /api/v1/cli/stream`` on a socket of its own, so the test can drop it."""

    def __init__(self, port: int, body: dict[str, Any]) -> None:
        raw = json.dumps(body).encode()
        head = (
            "POST /api/v1/cli/stream HTTP/1.1\r\nHost: localhost\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(raw)}\r\n\r\n"
        ).encode()
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=DEADLINE)
        self.sock.sendall(head + raw)
        self.seen = b""

    def read_until(self, needle: bytes) -> None:
        while needle not in self.seen:
            chunk = self.sock.recv(4096)
            assert chunk, f"the stream ended before {needle!r}: {self.seen!r}"
            self.seen += chunk

    def events(self) -> list[dict[str, Any]]:
        found = []
        for line in self.seen.decode(errors="replace").splitlines():
            if line.startswith("{"):
                with contextlib.suppress(ValueError):
                    found.append(json.loads(line))
        return found

    def call_id(self) -> str:
        self.read_until(b'"call_id"')
        return str(next(e["call_id"] for e in self.events() if e.get("event") == "start"))

    def read_to_end(self) -> None:
        """Read the whole chunked response (it ends with the empty chunk), then close."""
        while not self.seen.endswith(b"\r\n0\r\n\r\n"):
            chunk = self.sock.recv(4096)
            assert chunk, f"the response ended without its last chunk: {self.seen!r}"
            self.seen += chunk
        self.sock.close()

    def drop(self) -> None:
        self.sock.close()


@pytest.fixture
def home(tmp_path: Path) -> Path:
    path = tmp_path / "home"
    (path / "alphas").mkdir(parents=True)
    return path


@pytest.fixture(autouse=True)
def _no_disk_model_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("VT_HOME", str(tmp_path / "vt-home"))


@pytest.fixture(autouse=True)
def _agy_is_found(monkeypatch: pytest.MonkeyPatch) -> None:
    """The product gives a harness 2 s to say its version, which a busy machine can miss, and then
    the turn never starts. The turn itself runs the fake."""
    stand_in_harnesses(monkeypatch, agy="1.5.29")


@pytest.mark.parametrize("drop_after", ["start", "at once"])
def test_a_dropped_stream_does_not_end_the_turn(home: Path, drop_after: str) -> None:
    """Reload during a reply: the program runs on and the reply is stored when it ends."""
    fake = Fake(home)
    with serve(home) as server:
        stream = Stream(server.port, turn_body("[[slow:1]] hello"))
        if drop_after == "start":
            stream.read_until(b'"event":"start"')
        stream.drop()

        assert wait_until(lambda: "assistant" in fake.roles()), fake.roles()

    messages = fake.messages()
    assert [m.role for m in messages] == ["user", "assistant"]
    assert messages[1].content == REPLY
    assert len(fake.pids()) == 1
    assert not running(fake.pids()[0])


def test_the_reply_is_stored_once_when_the_client_stays(home: Path) -> None:
    fake = Fake(home)
    with serve(home) as server:
        stream = Stream(server.port, turn_body("[[slow:0.2]] hello"))
        stream.read_to_end()

    assert [m.role for m in fake.messages()] == ["user", "assistant"]
    assert stream.events()[-1]["event"] == "result"


@pytest.mark.parametrize("drop", [False, True])
def test_a_failed_turn_stores_a_message_that_says_it_failed(home: Path, drop: bool) -> None:
    fake = Fake(home)
    with serve(home) as server:
        stream = Stream(server.port, turn_body("[[slow:0.3]] [[fail]] hello"))
        if drop:
            stream.read_until(b'"event":"start"')
            stream.drop()
        else:
            stream.read_to_end()

        assert wait_until(lambda: "assistant" in fake.roles()), fake.roles()

    messages = fake.messages()
    assert [m.role for m in messages] == ["user", "assistant"]
    failure = messages[1].content
    assert failure.startswith("The reply failed")
    assert "exited with code 1" in failure
    assert STOPPED_WORDS not in failure
    assert "not available" not in failure  # the program's own text is never stored


def test_the_stop_button_still_stops_the_program(home: Path) -> None:
    fake = Fake(home)
    with serve(home) as server:
        stream = Stream(server.port, turn_body("[[hang]] hello"))
        call_id = stream.call_id()
        assert wait_until(lambda: len(fake.pids()) == 1), "the program did not start"
        pid = fake.pids()[0]

        stopped = httpx.post(server.url(f"/api/v1/cli/{call_id}/cancel"), json={}, timeout=DEADLINE)
        stream.read_to_end()

        assert stopped.json() == {"call_id": call_id, "cancelled": True}
        assert wait_until(lambda: not running(pid)), "the program is still running"

    kinds = [e["event"] for e in stream.events()]
    assert "cancelled" in kinds
    assert fake.roles() == ["user"]


def test_a_stop_after_the_stream_was_dropped_still_stops_the_program(home: Path) -> None:
    """The page reloaded and Stop was pressed on a call it still knows by its id."""
    fake = Fake(home)
    with serve(home) as server:
        stream = Stream(server.port, turn_body("[[hang]] hello"))
        call_id = stream.call_id()
        assert wait_until(lambda: len(fake.pids()) == 1), "the program did not start"
        pid = fake.pids()[0]
        stream.drop()

        assert wait_until(lambda: running(pid))
        stopped = httpx.post(server.url(f"/api/v1/cli/{call_id}/cancel"), json={}, timeout=DEADLINE)

        assert stopped.json() == {"call_id": call_id, "cancelled": True}
        assert wait_until(lambda: not running(pid)), "the program is still running"


def test_a_server_shutdown_ends_a_turn_nobody_is_reading(home: Path) -> None:
    """No program is left behind when the server stops while a dropped turn still runs."""
    fake = Fake(home)
    with serve(home) as server:
        stream = Stream(server.port, turn_body("[[hang]] hello"))
        stream.read_until(b'"event":"start"')
        assert wait_until(lambda: len(fake.pids()) == 1), "the program did not start"
        pid = fake.pids()[0]
        stream.drop()
        assert wait_until(lambda: running(pid))

    assert not running(pid), "the program outlived the server"
