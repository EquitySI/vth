"""Detached chat calls through a real server (Spec 30 section 11).

A real uvicorn server on loopback serves the remote app, so a test can drop a streaming response
half way and attach again. The only chat harness that can run is a fake `claude` written by the
test; every other harness is disabled.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.cli.test_harness_program_caller import seed_harness
from vector_trading.cli.main import app as cli_app
from vector_trading.cli.runner import dumps
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.services.chat.harnesses import KNOWN_DRIVERS
from vector_trading.services.remote.calls import DetachedCalls
from vector_trading.services.settings import load_settings

CONFIG = RemoteConfig(name="workstation", host="127.0.0.1", port=8765)
CHAT_TEXT = "detached secret words"

FAKE_CLAUDE = """#!@PYTHON@
import json, os, sys, time
args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (fake)")
    raise SystemExit(0)
prompt = args[args.index("-p") + 1] if "-p" in args else ""
def say(text):
    print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta",
        "delta": {"type": "text_delta", "text": text}}}), flush=True)
print(json.dumps({"type": "system", "subtype": "init", "session_id": "sess-1"}), flush=True)
say("first ")
if "gate" in prompt:
    deadline = time.time() + 60
    while not os.path.exists(@GATE@) and time.time() < deadline:
        time.sleep(0.02)
say("second")
print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
    "result": "first second", "session_id": "sess-1"}), flush=True)
"""


@pytest.fixture
def home(tmp_path: Path) -> Path:
    gate = tmp_path / "gate"
    fake = tmp_path / "fake_claude.py"
    body = FAKE_CLAUDE.replace("@PYTHON@", sys.executable).replace("@GATE@", repr(str(gate)))
    fake.write_text(body, encoding="utf-8")
    fake.chmod(0o755)
    runner = CliRunner()
    for name in sorted(KNOWN_DRIVERS):
        if name == "claude":
            seed_harness(tmp_path, name, fake)
            continue
        argv = ["chat", "harnesses", "set", name, "--home", str(tmp_path), "--json"]
        assert runner.invoke(cli_app, [*argv, "--disable"]).exit_code == 0
    return tmp_path


def _app(home: Path) -> Any:
    return create_app(load_settings({"VT_HOME": str(home)}).ensure(), remote=CONFIG)


def _state(app: Any) -> RemoteState:
    state = app.state.remote
    assert isinstance(state, RemoteState)
    return state


@contextlib.contextmanager
def _serve(app: Any) -> Iterator[int]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    port = int(sock.getsockname()[1])
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="on"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 15.0
        while not server.started:
            assert thread.is_alive(), "the server stopped before it started"
            assert time.monotonic() < deadline, "the server did not start within 15 s"
            time.sleep(0.05)
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=15.0)
        sock.close()


class Stream:
    """One streaming POST read line by line; ``close`` drops the connection."""

    def __init__(self, port: int, token: str, body: dict[str, Any]) -> None:
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        self.conn.request(
            "POST",
            "/api/v1/cli/stream",
            body=json.dumps(body),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        self.resp = self.conn.getresponse()
        self.status = self.resp.status

    def body(self) -> dict[str, Any]:
        return dict(json.loads(self.resp.read()))

    def next(self) -> dict[str, Any] | None:
        while True:
            line = self.resp.readline()
            if not line:
                return None
            event = dict(json.loads(line))
            if event.get("event") != "ping":
                return event

    def until(self, pred: Callable[[dict[str, Any]], bool]) -> list[dict[str, Any]]:
        seen: list[dict[str, Any]] = []
        while True:
            event = self.next()
            assert event is not None, seen
            seen.append(event)
            if pred(event):
                return seen

    def rest(self) -> list[dict[str, Any]]:
        seen: list[dict[str, Any]] = []
        while (event := self.next()) is not None:
            seen.append(event)
        return seen

    def close(self) -> None:
        if self.conn.sock is not None:
            self.conn.sock.shutdown(socket.SHUT_RDWR)
        self.conn.close()


def _post(port: int, path: str, token: str, body: dict[str, Any] | None = None) -> Any:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.request(
            "POST",
            path,
            body=json.dumps(body or {}),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        resp = conn.getresponse()
        return resp.status, json.loads(resp.read())
    finally:
        conn.close()


def _pair(port: int, app: Any, name: str) -> tuple[str, str]:
    code = _state(app).store.create_code(ttl_seconds=300).code
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    conn.request(
        "POST",
        "/api/v1/remote/pair",
        body=json.dumps({"code": code, "device_name": name, "platform": "ios"}),
        headers={"Content-Type": "application/json"},
    )
    data = json.loads(conn.getresponse().read())
    conn.close()
    return str(data["device_id"]), str(data["token"])


def _send(text: str) -> dict[str, Any]:
    argv = ["chat", "send", "--ndjson", "--new", "--harness", "claude", "--", "new", text]
    return {"argv": argv, "detach": True}


def _wait(pred: Callable[[], bool], timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < deadline, "the condition did not hold in time"
        time.sleep(0.02)


def _audit(home: Path) -> list[dict[str, Any]]:
    path = home / "remote" / "audit.log"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _stream_lines(home: Path) -> list[dict[str, Any]]:
    return [line for line in _audit(home) if line["route"] == "stream" and line["status"] == 200]


def test_a_detached_call_survives_a_dropped_connection_and_replays(home: Path) -> None:
    app = _app(home)
    with _serve(app) as port:
        device, token = _pair(port, app, "Phone")
        first = Stream(port, token, _send(f"gate {CHAT_TEXT}"))
        assert first.status == 200
        head = first.until(lambda e: e.get("event") == "delta")
        assert head[0]["event"] == "start"
        assert head[0]["detached"] is True
        call_id = head[0]["call_id"]
        assert [e["seq"] for e in head] == list(range(1, len(head) + 1))
        last = head[-1]["seq"]
        first.close()

        # The turn keeps running on the PC with nobody attached.
        time.sleep(0.3)
        assert call_id in _state(app).call_tokens
        assert not _state(app).call_tokens[call_id].cancelled

        again = Stream(port, token, {"attach": call_id, "after": last})
        assert again.status == 200
        attached = again.next()
        assert attached == {
            "event": "attached",
            "call_id": call_id,
            "first": 1,
            "last": last,
            "running": True,
        }
        (home / "gate").touch()
        rest = again.rest()
        assert [e["seq"] for e in rest] == list(range(last + 1, last + 1 + len(rest)))
        assert rest[-1]["event"] == "result"
        assert rest[-1]["ok"] is True
        text = "".join(e["text"] for e in head + rest if e["event"] == "delta")
        assert text == rest[-1]["data"]["message"]["content"]

        # A finished call is replayed whole, then the response ends.
        whole = Stream(port, token, {"attach": call_id, "after": 0})
        events = whole.rest()
        assert events[0]["running"] is False
        assert [e["seq"] for e in events[1:]] == list(range(1, len(events)))

    stream = [line for line in _audit(home) if line["route"] == "stream"]
    assert stream[-1]["ok"] is True
    assert stream[-1]["reason"] is None
    attaches = [line for line in _audit(home) if line["route"] == "attach"]
    assert len(attaches) == 2
    assert all(line["command"] == "chat send" and line["device_id"] == device for line in attaches)
    raw = (home / "remote" / "audit.log").read_text(encoding="utf-8")
    assert CHAT_TEXT not in raw
    assert call_id not in raw
    assert token not in raw


def test_another_device_gets_the_same_404_as_an_unknown_call(home: Path) -> None:
    app = _app(home)
    with _serve(app) as port:
        _, token = _pair(port, app, "Phone")
        _, other = _pair(port, app, "Other")
        stream = Stream(port, token, _send("quick"))
        call_id = stream.rest()[0]["call_id"]

        status, body = _post(port, "/api/v1/cli/stream", other, {"attach": call_id})
        assert status == 404
        assert body["error"]["kind"] == "CALL_NOT_FOUND"
        assert body["error"]["message"] == "this reply is no longer on the PC; reload the chat"
        assert body["error"]["details"] == {}
        status2, body2 = _post(port, "/api/v1/cli/stream", other, {"attach": "c_0000000000"})
        assert status2 == 404
        body["error"].pop("request_id")
        body2["error"].pop("request_id")
        assert body == body2
    codes = [line["code"] for line in _audit(home) if line["route"] == "attach"]
    assert codes == ["CALL_NOT_FOUND", "CALL_NOT_FOUND"]


def test_bad_attach_bodies_are_refused(home: Path) -> None:
    app = _app(home)
    with _serve(app) as port:
        _, token = _pair(port, app, "Phone")
        call_id = Stream(port, token, _send("quick")).rest()[0]["call_id"]
        path = "/api/v1/cli/stream"
        status, body = _post(port, path, token, {"attach": call_id, "after": 10_000})
        assert (status, body["error"]["kind"]) == (422, "ConfigError")
        for bad in (
            {"attach": "c_nothex0000"},
            {"attach": call_id, "after": -1},
            {"attach": call_id, "argv": ["chat", "send"]},
            {"attach": call_id, "detach": True},
            {"argv": ["runs", "list"], "after": 1},
            {},
        ):
            status, body = _post(port, path, token, bad)
            assert (status, body["error"]["kind"]) == (422, "ConfigError"), bad


def test_only_chat_send_may_detach(home: Path) -> None:
    app = _app(home)
    with TestClient(app) as client:
        state = _state(app)
        code = state.store.create_code(ttl_seconds=300).code
        resp = client.post(
            "/api/v1/remote/pair",
            json={"code": code, "device_name": "Phone", "platform": "ios"},
        )
        headers = {"Authorization": f"Bearer {resp.json()['token']}"}
        resp = client.post(
            "/api/v1/cli/stream",
            headers=headers,
            json={"argv": ["runs", "list"], "detach": True},
        )
        assert resp.status_code == 403
        error = resp.json()["error"]
        assert error["kind"] == "FORBIDDEN_COMMAND"
        assert error["details"] == {"command": "runs list", "reason": "detach"}
        assert error["message"] == "'runs list' is not allowed from a phone (detach)"
        # The scope still answers first: a refused command is refused for its own reason.
        resp = client.post(
            "/api/v1/cli/stream",
            headers=headers,
            json={"argv": ["backtest", "--alpha", "x"], "detach": True},
        )
        assert resp.json()["error"]["details"]["reason"] == "command"
    refused = [line for line in _audit(home) if line.get("reason") == "detach"]
    assert refused[0]["status"] == 403
    assert refused[0]["command"] == "runs list"


def test_normal_mode_has_no_detached_calls(home: Path) -> None:
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    with TestClient(create_app(settings)) as client:
        for body in (
            {"argv": ["version"], "detach": True},
            {"attach": "c_0123456789"},
        ):
            resp = client.post("/api/v1/cli/stream", json=body)
            assert resp.status_code == 422
            assert resp.json()["error"]["kind"] == "ConfigError"
            assert resp.json()["error"]["message"] == "detached calls exist only in remote mode"
        # A stream without the new fields is unchanged.
        resp = client.post("/api/v1/cli/stream", json={"argv": ["version"]})
        assert resp.status_code == 200
        assert '"seq"' not in resp.text


def test_a_revoke_cancels_a_detached_call_and_drops_it(home: Path) -> None:
    app = _app(home)
    state = _state(app)
    state.watch_interval = 0.05
    with _serve(app) as port:
        device, token = _pair(port, app, "Phone")
        stream = Stream(port, token, _send("gate revoke"))
        call_id = stream.until(lambda e: e.get("event") == "delta")[0]["call_id"]
        stream.close()
        state.store.revoke(device)  # as `vth remote revoke` from another process does
        _wait(lambda: call_id not in state.detached and call_id not in state.call_tokens)
        status, _ = _post(port, "/api/v1/cli/stream", token, {"attach": call_id})
        assert status == 401
    line = _stream_lines(home)[-1]
    assert (line["ok"], line["code"], line["reason"]) == (False, "CANCELLED", "revoked")


def test_unpair_cancels_the_device_calls_at_once(home: Path) -> None:
    app = _app(home)
    state = _state(app)
    state.watch_interval = 3600.0  # the watcher cannot be the one that cancels
    with _serve(app) as port:
        _, token = _pair(port, app, "Phone")
        stream = Stream(port, token, _send("gate unpair"))
        call_id = stream.until(lambda e: e.get("event") == "delta")[0]["call_id"]
        stream.close()
        tok = state.call_tokens[call_id]
        status, body = _post(port, "/api/v1/remote/unpair", token)
        assert (status, body["revoked"]) == (200, True)
        assert tok.cancelled
        _wait(lambda: call_id not in state.call_tokens)
        assert call_id not in state.detached
    assert _stream_lines(home)[-1]["reason"] == "revoked"


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_a_call_nobody_attaches_to_is_cancelled_after_the_unattended_time(home: Path) -> None:
    app = _app(home)
    state = _state(app)
    clock = FakeClock()
    state.detached = DetachedCalls(clock, encode=dumps, unattended=600.0, ping=0.05)
    state.watch_interval = 0.05
    with _serve(app) as port:
        _, token = _pair(port, app, "Phone")
        stream = Stream(port, token, _send("gate unattended"))
        call_id = stream.until(lambda e: e.get("event") == "delta")[0]["call_id"]
        stream.close()
        _wait(lambda: not state.detached.is_attached(call_id))
        time.sleep(0.2)
        assert not state.call_tokens[call_id].cancelled
        clock.now = 600.0
        _wait(lambda: call_id not in state.call_tokens)
        events = Stream(port, token, {"attach": call_id}).rest()
        assert [e["event"] for e in events[-2:]] == ["cancelled", "error"]
        assert events[-1]["error"]["code"] == "CANCELLED"
    assert _stream_lines(home)[-1]["reason"] == "unattended"


def test_the_server_limit_refuses_a_new_detached_call(home: Path) -> None:
    app = _app(home)
    state = _state(app)
    state.detached = DetachedCalls(time.monotonic, encode=dumps, server_limit=1, ping=0.05)
    with _serve(app) as port:
        _, token = _pair(port, app, "Phone")
        running = Stream(port, token, _send("gate limit"))
        running.until(lambda e: e.get("event") == "delta")
        status, body = _post(port, "/api/v1/cli/stream", token, _send("quick"))
        assert status == 429
        assert body["error"]["kind"] == "TOO_MANY_CALLS"
        assert body["error"]["details"] == {"limit": "1"}
        assert body["error"]["message"] == (
            "the PC already keeps 1 detached calls; wait for one to finish"
        )
        (home / "gate").touch()
        assert running.rest()[-1]["event"] == "result"


def test_a_restarted_server_knows_no_detached_call(home: Path) -> None:
    app = _app(home)
    with _serve(app) as port:
        _, token = _pair(port, app, "Phone")
        call_id = Stream(port, token, _send("quick")).rest()[0]["call_id"]
        assert Stream(port, token, {"attach": call_id}).status == 200
    restarted = _app(home)
    with _serve(restarted) as port:
        status, body = _post(port, "/api/v1/cli/stream", token, {"attach": call_id})
        assert status == 404
        assert body["error"]["kind"] == "CALL_NOT_FOUND"
