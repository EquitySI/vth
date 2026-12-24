"""An idle connection to a running ``vth serve`` (Spec 30 section 5.1, Spec 42).

Real servers on loopback, one in each way ``vth serve`` starts: local, remote and node. The phone
app and a main keep their connection between two calls, so the server must not close it first.
"""

from __future__ import annotations

import http.client
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

MODES = {
    "local": ["--no-scheduler"],
    "remote": ["--remote", "--host", "127.0.0.1", "--no-scheduler"],
    "node": ["--node", "--host", "127.0.0.1"],
}
#: Longer than uvicorn's own idle time of 5 s.
SILENCE = 7.0
#: A stop closes idle connections at once: far below the 75 s they may stay open.
STOP = 20.0


def _free_ports(count: int) -> list[int]:
    held = [socket.create_server(("127.0.0.1", 0)) for _ in range(count)]
    ports = [int(item.getsockname()[1]) for item in held]
    for item in held:
        item.close()
    return ports


def _connected(
    process: subprocess.Popen[bytes], port: int, log: Path
) -> http.client.HTTPConnection:
    deadline = time.monotonic() + 60.0
    while True:
        assert process.poll() is None, log.read_text()
        assert time.monotonic() < deadline, log.read_text()
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        try:
            connection.connect()
        except OSError:
            time.sleep(0.1)
            continue
        connection.auto_open = 0  # a closed connection is an error, never opened again
        return connection


def _healthy(connection: http.client.HTTPConnection) -> None:
    connection.request("GET", "/healthz")
    answer = connection.getresponse()
    assert answer.status == 200, answer.read()
    answer.read()


@pytest.mark.skipif(os.name != "posix", reason="stops the server with SIGINT")
def test_a_connection_answers_again_after_seven_idle_seconds(tmp_path: Path) -> None:
    vth = str(Path(sys.executable).parent / "vth")
    environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    servers: dict[str, subprocess.Popen[bytes]] = {}
    open_: dict[str, http.client.HTTPConnection] = {}
    try:
        for (mode, words), port in zip(MODES.items(), _free_ports(len(MODES)), strict=True):
            home = tmp_path / mode
            home.mkdir()
            with (tmp_path / f"{mode}.log").open("wb") as log:
                servers[mode] = subprocess.Popen(
                    [vth, "serve", *words, "--port", str(port), "--home", str(home)],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=environ, cwd=home,
                )  # fmt: skip
            open_[mode] = http.client.HTTPConnection("127.0.0.1", port)
        for mode, process in servers.items():
            open_[mode] = _connected(process, open_[mode].port, tmp_path / f"{mode}.log")
            _healthy(open_[mode])
        time.sleep(SILENCE)
        closed = []
        for mode, connection in open_.items():
            try:
                _healthy(connection)
            except (OSError, http.client.HTTPException) as exc:
                closed.append(f"{mode}: {type(exc).__name__}")
        assert closed == []

        started = time.monotonic()
        for process in servers.values():
            process.send_signal(signal.SIGINT)
        for process in servers.values():
            process.wait(timeout=STOP)
        assert time.monotonic() - started < STOP
    finally:
        for connection in open_.values():
            connection.close()
        for process in servers.values():
            if process.poll() is None:
                process.kill()
                process.wait()
