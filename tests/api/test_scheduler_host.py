"""The scheduler host of ``pbt serve`` (Spec 32 section 8.2).

``create_app`` starts one :class:`SchedulerThread` in its lifespan when asked to (the argument or
``VT_SCHEDULER=1``), and stops it on shutdown, so the lock and the heartbeat follow the server
process. Tests that build the app without asking get no scheduler.

The spool replay, the worker check and the sign-in check start with ``vth serve`` whether or not
the scheduler runs: ``--no-scheduler`` writes ``VT_SCHEDULER=0``, which starts them alone.
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import Counter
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
#: The thread names of the spool replay, the worker check and the sign-in check.
CHECK_THREADS = ("vt-dispatch-replay", "vt-node-watch", "vt-alert-check")


def _wait_for(path: Path, timeout: float = LOCK_MIN_WAIT) -> None:
    """Wait until ``path`` exists, then return; fail after ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while not path.exists():
        if time.monotonic() >= deadline:
            raise AssertionError(f"{path} was not written within {timeout} seconds")
        time.sleep(0.01)


def _settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)})


def _checks() -> Counter[str]:
    """How many threads of each check run in this process now."""
    return Counter(t.name for t in threading.enumerate() if t.name in CHECK_THREADS)


def _wait_for_checks(before: Counter[str], timeout: float = LOCK_MIN_WAIT) -> None:
    """Wait until one more thread of every check runs than ``before``."""
    deadline = time.monotonic() + timeout
    while any(_checks()[name] <= before[name] for name in CHECK_THREADS):
        if time.monotonic() >= deadline:
            raise AssertionError(f"checks not started within {timeout} s: {_checks()}")
        time.sleep(0.01)


def _wait_for_no_more(before: Counter[str], timeout: float = LOCK_MIN_WAIT) -> None:
    """Wait until no more check threads run than ``before`` (their join can take a moment)."""
    deadline = time.monotonic() + timeout
    while any(_checks()[name] > before[name] for name in CHECK_THREADS):
        if time.monotonic() >= deadline:
            raise AssertionError(f"checks still running after {timeout} s: {_checks()}")
        time.sleep(0.01)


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
    """``pbt serve`` exports ``VT_SCHEDULER=1``; ``--no-scheduler`` writes ``0`` over an inherited
    ``1``."""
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
        assert os.environ.get("VT_SCHEDULER") == "0"
    finally:
        if saved is None:
            os.environ.pop("VT_SCHEDULER", None)
        else:
            os.environ["VT_SCHEDULER"] = saved


def test_no_scheduler_still_starts_the_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``VT_SCHEDULER=0`` (``serve --no-scheduler``) starts the three checks and no scheduler;
    shutdown stops them."""
    monkeypatch.setenv("VT_SCHEDULER", "0")
    root = bots_root(tmp_path)
    before = _checks()

    server = create_app(_settings(tmp_path), web_dist=tmp_path / "no_ui")
    with TestClient(server) as client:
        _wait_for_checks(before)
        assert client.get("/healthz").status_code == 200
        assert not scheduler_file(root).exists()
        assert is_locked(lock_path(root, "scheduler")) is False

    _wait_for_no_more(before)


def test_the_scheduler_still_brings_the_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``scheduler=True`` starts the checks beside the loop, as before."""
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    before = _checks()

    server = create_app(_settings(tmp_path), web_dist=tmp_path / "no_ui", scheduler=True)
    with TestClient(server):
        _wait_for(scheduler_file(bots_root(tmp_path)))
        _wait_for_checks(before)

    _wait_for_no_more(before)


@pytest.mark.parametrize(("variable", "checks"), [(None, None), ("1", False), ("", None)])
def test_the_checks_stay_off_unless_serve_asks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, variable: str | None, checks: bool | None
) -> None:
    """No ``VT_SCHEDULER`` (a test's app) or ``checks=False`` starts none of the three."""
    if variable is None:
        monkeypatch.delenv("VT_SCHEDULER", raising=False)
    else:
        monkeypatch.setenv("VT_SCHEDULER", variable)
    before = _checks()

    server = create_app(
        _settings(tmp_path), web_dist=tmp_path / "no_ui", scheduler=False, checks=checks
    )
    with TestClient(server):
        time.sleep(0.2)
        assert _checks() == before


def test_a_worker_runs_only_the_sign_in_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker (``--node``) has no workers of its own: it replays and watches nothing."""
    from vector_trading.server.remote import RemoteConfig

    monkeypatch.setenv("VT_SCHEDULER", "0")
    before = _checks()

    remote = RemoteConfig(name="w1", host="127.0.0.1", port=8765)
    server = create_app(_settings(tmp_path), web_dist=tmp_path / "no_ui", remote=remote, node=True)
    with TestClient(server):
        deadline = time.monotonic() + LOCK_MIN_WAIT
        while _checks()["vt-alert-check"] <= before["vt-alert-check"]:
            assert time.monotonic() < deadline, _checks()
            time.sleep(0.01)
        now = _checks()
        assert now["vt-dispatch-replay"] == before["vt-dispatch-replay"]
        assert now["vt-node-watch"] == before["vt-node-watch"]

    _wait_for_no_more(before)
