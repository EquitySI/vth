"""The scheduler host of ``pbt serve`` (Spec 32 section 8.2).

``create_app`` starts one :class:`SchedulerThread` in its lifespan when asked to (the argument or
``VT_SCHEDULER=1``), and stops it on shutdown, so the lock and the heartbeat follow the server
process. Tests that build the app without asking get no scheduler.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vector_trading.cli.main import app as cli_app
from vector_trading.server.app import create_app
from vector_trading.services.bots._lock import is_locked
from vector_trading.services.bots.paths import bots_root, lock_path, scheduler_file
from vector_trading.services.settings import Settings, load_settings

LOCK_MIN_WAIT = 10.0


def _wait_for(path: Path, timeout: float = LOCK_MIN_WAIT) -> None:
    """Wait until ``path`` exists, then return; fail after ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() >= deadline:
            raise AssertionError(f"{path} was not written within {timeout} seconds")
        time.sleep(0.01)


def _settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)})


def test_create_app_starts_and_stops_the_scheduler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``scheduler=True`` takes the lock and writes the heartbeat; shutdown removes both."""
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    root = bots_root(tmp_path)
    heartbeat = scheduler_file(root)

    server = create_app(_settings(tmp_path), web_dist=tmp_path / "no_ui", scheduler=True)
    with TestClient(server):
        _wait_for(heartbeat)
        assert is_locked(lock_path(root, "scheduler")) is True
        payload = json.loads(heartbeat.read_text(encoding="utf-8"))
        assert payload["schema"] == "vt.scheduler.v1"
        assert payload["pid"] == os.getpid()
        assert payload["host"] == "serve"
        assert payload["started_at"] and payload["heartbeat_at"]
        assert payload["version"]

    assert not heartbeat.exists()
    assert is_locked(lock_path(root, "scheduler")) is False


def test_create_app_without_a_scheduler_starts_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``scheduler=None`` without ``VT_SCHEDULER`` leaves the lock and the heartbeat alone."""
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    root = bots_root(tmp_path)

    server = create_app(_settings(tmp_path), web_dist=tmp_path / "no_ui")
    with TestClient(server):
        time.sleep(0.2)
        assert not scheduler_file(root).exists()
        assert is_locked(lock_path(root, "scheduler")) is False

    assert not scheduler_file(root).exists()


def test_the_environment_starts_the_scheduler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``VT_SCHEDULER=1`` starts the loop when the argument is ``None``."""
    monkeypatch.setenv("VT_SCHEDULER", "1")
    root = bots_root(tmp_path)
    heartbeat = scheduler_file(root)

    server = create_app(_settings(tmp_path), web_dist=tmp_path / "no_ui", scheduler=None)
    with TestClient(server):
        _wait_for(heartbeat)
        assert is_locked(lock_path(root, "scheduler")) is True

    assert not heartbeat.exists()


def test_scheduler_false_wins_over_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An explicit ``scheduler=False`` never starts the loop, whatever the environment says."""
    monkeypatch.setenv("VT_SCHEDULER", "1")
    root = bots_root(tmp_path)

    server = create_app(_settings(tmp_path), web_dist=tmp_path / "no_ui", scheduler=False)
    with TestClient(server):
        time.sleep(0.2)
        assert not scheduler_file(root).exists()
        assert is_locked(lock_path(root, "scheduler")) is False


def test_serve_sets_and_clears_the_scheduler_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``pbt serve`` exports ``VT_SCHEDULER=1``; ``--no-scheduler`` clears an inherited value."""
    from vector_trading.cli.commands import serve as serve_module

    started: list[tuple[str, int]] = []
    monkeypatch.setattr(
        serve_module,
        "_run_server",
        lambda env, host, port, reload: started.append((host, port)),
    )
    saved = os.environ.get("VT_SCHEDULER")
    try:
        os.environ.pop("VT_SCHEDULER", None)
        result = CliRunner().invoke(cli_app, ["serve", "--home", str(tmp_path)])
        assert result.exit_code == 0, result.output
        assert os.environ.get("VT_SCHEDULER") == "1"
        assert started == [("127.0.0.1", 8000)]

        result = CliRunner().invoke(cli_app, ["serve", "--no-scheduler", "--home", str(tmp_path)])
        assert result.exit_code == 0, result.output
        assert "VT_SCHEDULER" not in os.environ
    finally:
        if saved is None:
            os.environ.pop("VT_SCHEDULER", None)
        else:
            os.environ["VT_SCHEDULER"] = saved
