"""Two homes on one machine for the dispatch tests: a main and a worker over loopback (DIST-04).

The worker serves ``create_app(..., remote=..., node=True)`` with uvicorn on 127.0.0.1 and a free
port, in a thread of the test process; the main pairs with it over plain http (allowed to
loopback only) and reaches it through real sockets. ``fake_python`` writes a stand-in for the job
child: it reports progress, waits for SIGTERM or for its time, and writes ``result.json``.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from typer.testing import CliRunner

from tests.cli.conftest import Out
from vector_trading.cli.main import app as cli_app
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig
from vector_trading.services.remote import node_client, pairing, remote_dir
from vector_trading.services.remote.store import RemoteStore
from vector_trading.services.settings import load_settings

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"

FAKE_CHILD = """#!{python}
import json, os, signal, sys, time
folder = sys.argv[-1]
seconds = float(os.environ.get("FAKE_SECONDS", "60"))
with open(os.path.join(folder, "env.json"), "w") as out:
    json.dump(sorted(os.environ), out)
stop = []
signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
print(json.dumps({{"event": "progress", "percent": 40.0}}), flush=True)
end = time.monotonic() + seconds
while not stop and time.monotonic() < end:
    time.sleep(0.05)
if stop and os.environ.get("FAKE_IGNORE_TERM"):
    time.sleep(3600)
if stop:
    envelope = {{"ok": False, "error": {{"code": "CANCELLED", "message": "cancelled"}}}}
else:
    envelope = {{"ok": True, "schema": "vt.backtest.v1", "data": {{"saved": False}}}}
with open(os.path.join(folder, "result.json"), "w") as out:
    json.dump({{"envelope": envelope, "bundle": None}}, out)
"""


def fake_python(folder: Path) -> str:
    """An executable that stands in for ``python -m ...job_child``."""
    path = folder / "fake_python"
    path.write_text(FAKE_CHILD.format(python=sys.executable))
    path.chmod(0o755)
    return str(path)


def clean_env(monkeypatch: pytest.MonkeyPatch, home_root: Path) -> None:
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("HOME", str(home_root))
    monkeypatch.setenv("VT_NODE", "1")


def cli(home: Path) -> Callable[..., Out]:
    runner = CliRunner()

    def run(*args: str) -> Out:
        result = runner.invoke(cli_app, [*args, "--home", str(home)])
        return Out(result.exit_code, result.stdout, result.stderr)

    return run


def ok(out: Out) -> dict[str, Any]:
    assert out.code == 0, f"code {out.code}\nstdout: {out.stdout}\nstderr: {out.stderr}"
    data: dict[str, Any] = out.json()["data"]
    return data


class TwoHomes:
    """A main home with the sample alpha and dataset, and a worker serving over loopback."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        clean_env(monkeypatch, tmp_path)
        self.main_home = tmp_path / "main"
        self.worker_home = tmp_path / "worker"
        for home in (self.main_home, self.worker_home):
            (home / "alphas").mkdir(parents=True)
        shutil.copy(ALPHAS / "sample_momentum.py", self.main_home / "alphas")
        self.main = cli(self.main_home)
        self.worker = cli(self.worker_home)
        ok(self.main("data", "sample", "--bars", "300", "--json"))
        self.settings = load_settings({"VT_HOME": str(self.worker_home)}).ensure()
        self.main_settings = load_settings({"VT_HOME": str(self.main_home)}).ensure()
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.app = create_app(
            self.settings, remote=RemoteConfig("worker-box", "127.0.0.1", self.port), node=True
        )
        config = uvicorn.Config(self.app, log_level="warning", lifespan="on")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        self.thread.start()
        deadline = time.monotonic() + 30
        while not self.server.started:
            if time.monotonic() > deadline or not self.thread.is_alive():
                raise RuntimeError("the worker server did not start")
            time.sleep(0.05)
        code = RemoteStore(remote_dir(self.worker_home) / "remote.sqlite3").create_code(
            ttl_seconds=300, label="main", scope="worker"
        )
        self.node = node_client.add(self.main_home, self.url, pairing.format_code(code.code), None)

    @property
    def jobs(self) -> Any:
        return self.app.state.node_jobs

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=30)

    def spool(self) -> list[str]:
        folder = self.worker_home / "node" / "spool"
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    def worker_files(self) -> list[Path]:
        return [p for p in self.worker_home.rglob("*") if p.is_file()]


def job_rows(home: Path) -> list[dict[str, Any]]:
    from vector_trading.services.job_registry import JobRegistry

    settings = load_settings({"VT_HOME": str(home)}).ensure()
    return JobRegistry(settings.data_dir).list_jobs()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text())
