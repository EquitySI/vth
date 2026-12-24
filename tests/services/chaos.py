"""Chaos helpers of the failure tests (DIST-08): a link that can be dropped and a worker in its
own process that can be killed.

``Link`` forwards a loopback port to the worker's: ``drop()`` closes every open connection and
refuses new ones until ``restore()``, as a cut cable or a sleeping laptop would. ``WorkerProcess``
serves a worker home in a separate Python process (uvicorn on 127.0.0.1), with the job child
replaced by ``two_homes.fake_python``; ``kill()`` sends SIGKILL to that process only. Run these
tests under a hard memory cap: ``systemd-run --user --scope -p MemoryMax=2G -p MemorySwapMax=0``.
"""

from __future__ import annotations

import contextlib
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

LAUNCHER = """
import sys, uvicorn
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig
from vector_trading.services.settings import load_settings

home, port, python, name = sys.argv[1], int(sys.argv[2]), sys.argv[3], sys.argv[4]
settings = load_settings({"VT_HOME": home}).ensure()
app = create_app(settings, remote=RemoteConfig(name, "127.0.0.1", port), node=True)
if python:
    app.state.node_jobs.python = python
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
"""


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def wait_port(port: int, proc: subprocess.Popen[bytes], seconds: float = 120.0) -> None:
    """Wait until ``proc`` listens on ``port``. A worker needs 2 s of processor time to start,
    which took up to 23 s on a busy machine, so the limit is wide and an early end is told."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"the worker ended with exit code {proc.returncode} at its start")
        with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 0.5):
            return
        time.sleep(0.05)
    raise RuntimeError(f"nothing listens on 127.0.0.1:{port}")


class Link:
    """A loopback TCP forwarder to ``target`` that can be dropped and restored."""

    def __init__(self, target: int) -> None:
        self.target = target
        self._server = socket.socket()
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(16)
        self.port: int = self._server.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._open: list[socket.socket] = []
        self._lock = threading.Lock()
        self._down = False
        self._closed = False
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while not self._closed:
            try:
                inside, _ = self._server.accept()
            except OSError:
                return
            if self._down:
                inside.close()
                continue
            try:
                outside = socket.create_connection(("127.0.0.1", self.target), 5)
                outside.settimeout(None)  # the 5 s are for the connect: a slow answer is no cut
            except OSError:
                inside.close()
                continue
            with self._lock:
                self._open += [inside, outside]
            for one, other in ((inside, outside), (outside, inside)):
                threading.Thread(target=self._pipe, args=(one, other), daemon=True).start()

    def _pipe(self, source: socket.socket, sink: socket.socket) -> None:
        try:
            while data := source.recv(65536):
                sink.sendall(data)
        except OSError:
            pass
        finally:
            for one in (source, sink):
                with contextlib.suppress(OSError):
                    one.shutdown(socket.SHUT_RDWR)

    def drop(self) -> None:
        """Cut every connection now and refuse new ones."""
        self._down = True
        with self._lock:
            sockets, self._open = self._open, []
        for one in sockets:
            with contextlib.suppress(OSError):
                one.shutdown(socket.SHUT_RDWR)
            one.close()

    def restore(self) -> None:
        self._down = False

    def close(self) -> None:
        self._closed = True
        self.drop()
        self._server.close()


class WorkerProcess:
    """A worker home served by its own process; only this process is ever signalled."""

    def __init__(
        self,
        home: Path,
        port: int,
        name: str,
        python: str = "",
        env: dict[str, str] | None = None,
    ) -> None:
        self.home = home
        self.port = port
        self.name = name
        self.python = python
        self.env = env or {}
        self.proc: subprocess.Popen[bytes] | None = None

    def start(self) -> None:
        env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        env.update(self.env, VT_NODE="1", PYTHONPATH=str(Path(__file__).resolve().parents[2]))
        argv = [sys.executable, "-c", LAUNCHER, str(self.home), str(self.port), self.python]
        self.proc = subprocess.Popen(
            [*argv, self.name],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        wait_port(self.port, self.proc)

    def children(self) -> list[int]:
        """The job children of this worker process (Linux)."""
        if self.proc is None:
            return []
        found: list[int] = []
        for task in Path(f"/proc/{self.proc.pid}/task").glob("*/children"):
            with contextlib.suppress(OSError, ValueError):
                found += [int(pid) for pid in task.read_text().split()]
        return found

    def kill(self) -> None:
        """SIGKILL: the worker stops at once, with no word to the main. Its job children are
        this test's own processes too: they are killed with it, as a power cut would."""
        if self.proc is not None and self.proc.poll() is None:
            children = self.children()
            self.proc.send_signal(signal.SIGKILL)
            self.proc.wait(timeout=30)
            for pid in children:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            children = self.children()
            self.proc.terminate()
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.kill()
            for pid in children:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
