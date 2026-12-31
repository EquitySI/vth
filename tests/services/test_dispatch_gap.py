"""Recovery leaves a dispatched job alone while the call that placed it is alive (FINAL-7508).

``vth serve`` checks each open job of a worker that no process follows, every 15 s. These tests run
that check at each point of a real ``backtest --on`` over loopback, from the placement to the end
of the job's row, and look at what is left when the call ends in each way or is killed. The worker
is ``two_homes.TwoHomes``: nothing leaves 127.0.0.1. The only process killed is the call a test
started itself, by its own pid.
"""

from __future__ import annotations

import importlib.util
import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from tests.services.two_homes import TwoHomes, fake_python, job_rows
from vector_trading.errors import ConfigError
from vector_trading.services.dispatch import client, dispatcher, readiness, recovery
from vector_trading.services.dispatch.facts import Facts
from vector_trading.services.job_log import JobLog
from vector_trading.services.job_registry import JobRegistry
from vector_trading.services.remote import node_client
from vector_trading.services.store import Store

ROOT = Path(__file__).resolve().parents[2]
RUN = ("backtest", "-a", "sample_momentum", "-d", "sample_panel")


@pytest.fixture
def homes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TwoHomes]:
    # The worker is a thread of this process: how soon it answers is a matter of the machine.
    monkeypatch.setattr(node_client, "TIMEOUT_SECONDS", 60.0)
    made = TwoHomes(tmp_path, monkeypatch)
    try:
        yield made
    finally:
        made.stop()


class Serve:
    """The recovery of the main's ``vth serve``, run when a test says so."""

    def __init__(self, homes: TwoHomes) -> None:
        self.homes = homes
        #: What the one check of :meth:`once` found: open jobs, the replay's answers, a direct one.
        self.found: tuple[list[str], list[str], str] | None = None
        self.follower: int | None = None

    def look(self) -> tuple[list[str], list[str], str]:
        settings = self.homes.main_settings
        store = Store(settings.db_path)
        try:
            main = recovery.Main(
                self.homes.main_home, settings, store, JobRegistry(settings.data_dir)
            )
            job_id = job_rows(self.homes.main_home)[0]["id"]
            self.follower = main.facts.follower(job_id)
            waiting = [job["id"] for job in recovery.open_jobs(main)]
            answers = [answer.answer for answer in recovery.replay(main)]
            return waiting, answers, recovery.check(main, job_id).answer
        finally:
            store.close()

    def once(self) -> None:
        if self.found is None:
            self.found = ([], [], "looking")  # what the check calls itself is not a second point
            self.found = self.look()


def _row(homes: TwoHomes) -> dict[str, Any]:
    (row,) = job_rows(homes.main_home)
    return row


def _follower(homes: TwoHomes, job_id: str) -> int | None:
    return Facts(homes.main_settings.data_dir).follower(job_id)


def _runs(homes: TwoHomes) -> list[str]:
    store = Store(homes.main_settings.db_path)
    try:
        return [run["id"] for run in store.list_runs()[1]]
    finally:
        store.close()


def _until(what: Callable[[], Any], seconds: float = 120.0) -> Any:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = what()
        if found:
            return found
        time.sleep(0.05)
    raise AssertionError("timed out")


def _worker_state(homes: TwoHomes, job_id: str) -> str:
    return str(client.status(homes.main_home, homes.node, job_id)["state"])


def _stop_there(homes: TwoHomes, job_id: str) -> None:
    """End a stand-in job before its worker's folder goes away with the test."""
    client.cancel(homes.main_home, homes.node, job_id)
    _until(lambda: _worker_state(homes, job_id) == "cancelled")


def _before(real: Callable[..., Any], serve: Serve) -> Callable[..., Any]:
    def checked(*args: Any, **kwargs: Any) -> Any:
        serve.once()
        return real(*args, **kwargs)

    return checked


def _after(real: Callable[..., Any], serve: Serve) -> Callable[..., Any]:
    def checked(*args: Any, **kwargs: Any) -> Any:
        answer = real(*args, **kwargs)
        serve.once()
        return answer

    return checked


# -- a check while the call is alive ---------------------------------------------------------------


def test_a_check_while_the_job_is_sent_leaves_it_open(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve = Serve(homes)
    monkeypatch.setattr(client, "submit", _before(client.submit, serve))
    out = homes.main(*RUN, "--on", "worker-box", "--json")
    row = _row(homes)
    assert (out.code, row["state"], row["error"]) == (0, "succeeded", None), out.stdout
    assert serve.found == ([], [], "followed")
    assert serve.follower == os.getpid()
    data = out.json()["data"]
    assert data["dispatch"]["imported"] == {"run_id": data["run_id"], "imported": True}


def _placed(patch: pytest.MonkeyPatch, serve: Serve) -> None:
    patch.setattr(JobRegistry, "place", _after(JobRegistry.place, serve))


def _dataset(patch: pytest.MonkeyPatch, serve: Serve) -> None:
    send = readiness.send_dataset

    def checked(*args: Any) -> Any:
        *given, progress = args
        return send(*given, lambda have, total: (serve.once(), progress(have, total)))

    patch.setattr(readiness, "send_dataset", checked)


def _between_starts(patch: pytest.MonkeyPatch, serve: Serve) -> None:
    submit = client.submit
    starts: list[str] = []

    def busy_once(home: Path, node: dict[str, Any], job_id: str, spec: dict[str, Any]) -> Any:
        starts.append(job_id)
        if len(starts) == 1:
            raise client.WorkerRefused("BUSY", "the worker runs another job", 409)
        serve.once()
        return submit(home, node, job_id, spec)

    patch.setattr(dispatcher.Hooks, "start_wait", 0.0)
    patch.setattr(client, "submit", busy_once)


def _run_ended(patch: pytest.MonkeyPatch, serve: Serve) -> None:
    patch.setattr(dispatcher, "take_result", _before(dispatcher.take_result, serve))


def _worker_freed(patch: pytest.MonkeyPatch, serve: Serve) -> None:
    patch.setattr(dispatcher, "take_result", _after(dispatcher.take_result, serve))


def _row_ends(patch: pytest.MonkeyPatch, serve: Serve) -> None:
    patch.setattr(JobRegistry, "finish", _before(JobRegistry.finish, serve))


@pytest.mark.parametrize(
    "point", [_placed, _dataset, _between_starts, _run_ended, _worker_freed, _row_ends]
)
def test_a_check_at_any_point_of_the_call_changes_nothing(
    homes: TwoHomes,
    monkeypatch: pytest.MonkeyPatch,
    point: Callable[[pytest.MonkeyPatch, Serve], None],
) -> None:
    serve = Serve(homes)
    point(monkeypatch, serve)
    out = homes.main(*RUN, "--on", "worker-box", "--json")
    row = _row(homes)
    assert (out.code, row["state"], row["error"]) == (0, "succeeded", None), out.stdout
    assert serve.found == ([], [], "followed")
    data = out.json()["data"]
    assert data["dispatch"]["imported"] == {"run_id": data["run_id"], "imported": True}
    assert _runs(homes) == [data["run_id"]]
    assert homes.spool() == []
    assert _follower(homes, row["id"]) is None


# -- every way out removes the follower ------------------------------------------------------------


def _no_answer(*_args: Any, **_kwargs: Any) -> Any:
    raise node_client.NodeUnreachable("worker did not answer (ConnectError)")


def _start_fails(patch: pytest.MonkeyPatch, homes: TwoHomes, folder: Path) -> None:
    patch.setattr(dispatcher.Hooks, "start_wait", 0.0)
    patch.setattr(client, "submit", _no_answer)


def _dataset_fails(patch: pytest.MonkeyPatch, homes: TwoHomes, folder: Path) -> None:
    def changed(*_args: Any) -> Any:
        raise ConfigError("dataset 'sample_panel' changed while it was sent")

    patch.setattr(readiness, "send_dataset", changed)


def _cancelled(patch: pytest.MonkeyPatch, homes: TwoHomes, folder: Path) -> None:
    homes.jobs.python = fake_python(folder)
    status = client.status

    def cancel(home: Path, node: dict[str, Any], job_id: str) -> Any:
        view = status(home, node, job_id)
        JobRegistry(homes.main_settings.data_dir).request_cancel(job_id)
        return view

    patch.setattr(client, "status", cancel)


def _wrong_hash(patch: pytest.MonkeyPatch, homes: TwoHomes, folder: Path) -> None:
    fetch = client.fetch_result

    def other(home: Path, node: dict[str, Any], job_id: str, part: Path, *rest: Any) -> None:
        fetch(home, node, job_id, part, *rest)
        part.write_bytes(b"not what the worker announced")

    patch.setattr(client, "fetch_result", other)


@pytest.mark.parametrize(
    ("way", "state", "code"),
    [
        (_start_fails, "failed", "START_FAILED"),
        (_dataset_fails, "failed", "ConfigError"),
        (_cancelled, "cancelled", "CANCELLED"),
        (_wrong_hash, "failed", "IMPORT_FAILED"),
    ],
)
def test_a_call_that_ends_without_a_result_leaves_no_follower(
    homes: TwoHomes,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    way: Callable[[pytest.MonkeyPatch, TwoHomes, Path], None],
    state: str,
    code: str,
) -> None:
    serve = Serve(homes)
    _placed(monkeypatch, serve)
    way(monkeypatch, homes, tmp_path)
    out = homes.main(*RUN, "--on", "worker-box", "--json")
    row = _row(homes)
    assert out.code == (4 if state == "cancelled" else 1), out.stdout
    assert (row["state"], row["error"]["code"]) == (state, code)
    assert serve.follower == os.getpid()
    assert _follower(homes, row["id"]) is None


def test_a_result_that_waits_is_left_to_recovery(
    homes: TwoHomes, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as cut:
        cut.setattr(client, "fetch_result", _no_answer)
        out = homes.main(*RUN, "--on", "worker-box", "--json")
    assert (out.code, out.json()["error"]["code"]) == (1, "RESULT_WAITING")
    row = _row(homes)
    assert row["state"] == "running" and _runs(homes) == []
    assert _follower(homes, row["id"]) is None
    assert Serve(homes).look() == ([row["id"]], ["imported"], "ended")
    row = _row(homes)
    assert row["state"] == "succeeded" and _runs(homes) == [row["result_ref"]]


# -- a call that is killed -------------------------------------------------------------------------


@contextmanager
def _call(homes: TwoHomes) -> Iterator[subprocess.Popen[bytes]]:
    """A real ``backtest --on`` in its own process, the only one a test here kills."""
    argv = [sys.executable, "-m", "vector_trading.cli.main", *RUN, "--on", "worker-box", "--json"]
    proc = subprocess.Popen(
        [*argv, "--home", str(homes.main_home)],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield proc
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=30)


def _kill(proc: subprocess.Popen[bytes]) -> None:
    assert proc.poll() is None, "the call ended before it was killed"
    proc.send_signal(signal.SIGKILL)
    assert proc.wait(timeout=30) == -signal.SIGKILL


def test_a_call_killed_before_the_start_leaves_a_job_the_next_check_settles_lost(
    homes: TwoHomes, tmp_path: Path
) -> None:
    # The worker runs a job of its own time, so the call waits between its starts: the real gap.
    homes.jobs.python = fake_python(tmp_path)
    other = "jb_0123456789ab"
    spec = {"kind": "backtest", "argv": ["backtest", "--alpha", "x"], "files": {}}
    client.submit(homes.main_home, homes.node, other, spec)
    log = JobLog(homes.main_settings.data_dir)
    with _call(homes) as call:

        def refused() -> bool:
            rows = job_rows(homes.main_home)
            return bool(rows) and bool(
                (log.many([rows[0]["id"]]).get(rows[0]["id"]) or {}).get("failed_starts")
            )

        _until(refused)
        alive = Serve(homes)
        assert alive.look() == ([], [], "followed")
        assert alive.follower == call.pid
        assert _row(homes)["state"] == "placed"
        _kill(call)
    job_id = _row(homes)["id"]
    assert Serve(homes).look() == ([job_id], ["lost"], "ended")
    row = _row(homes)
    assert (row["state"], row["error"]["code"]) == ("lost", "LOST")
    assert "has no record of job" in row["error"]["message"]
    _stop_there(homes, other)


def test_a_call_killed_after_the_start_leaves_a_job_whose_result_recovery_takes(
    homes: TwoHomes, tmp_path: Path
) -> None:
    # The job's process waits for the file `go` (60 s at most), then does the real backtest.
    go = tmp_path / "go"
    held = tmp_path / "held_python"
    held.write_text(
        f"#!/bin/sh\nn=0\nwhile [ ! -e '{go}' ] && [ $n -lt 1200 ]; do sleep 0.05; n=$((n+1)); done\n"
        f"exec '{sys.executable}' \"$@\"\n"
    )
    held.chmod(0o755)
    homes.jobs.python = str(held)
    with _call(homes) as call:
        _until(lambda: [r for r in job_rows(homes.main_home) if r["state"] == "running"])
        job_id = _row(homes)["id"]
        assert _follower(homes, job_id) == call.pid
        _kill(call)
    assert Serve(homes).look() == ([job_id], ["running"], "running")
    assert _row(homes)["state"] == "running"
    go.touch()
    _until(lambda: _worker_state(homes, job_id) == "succeeded")
    assert _runs(homes) == []
    assert Serve(homes).look() == ([job_id], ["imported"], "ended")
    row = _row(homes)
    assert row["state"] == "succeeded" and _runs(homes) == [row["result_ref"]]
    assert homes.spool() == []


# -- the helper of the browser test ----------------------------------------------------------------


@pytest.mark.parametrize("point", ["place", "submit"])
def test_the_helper_of_the_browser_test_follows_the_job_it_sends(
    homes: TwoHomes,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    point: str,
) -> None:
    """``submit`` of ``web/e2e/workers_offline.py``: a job that a main sent and then left."""
    path = ROOT / "web" / "e2e" / "workers_offline.py"
    found = importlib.util.spec_from_file_location("workers_offline", path)
    assert found is not None and found.loader is not None
    helper = importlib.util.module_from_spec(found)
    monkeypatch.setattr(sys, "path", list(sys.path))  # the helper adds the repository to it
    found.loader.exec_module(helper)

    homes.jobs.python = fake_python(tmp_path)
    serve = Serve(homes)
    if point == "place":
        _placed(monkeypatch, serve)
    else:
        monkeypatch.setattr(client, "submit", _before(client.submit, serve))
    helper.submit(homes.main_home, homes.node["id"])
    row = _row(homes)
    assert (row["state"], row["error"]) == ("running", None)
    assert serve.found == ([], [], "followed")
    assert capsys.readouterr().out.strip() == row["id"]
    # nobody follows it now, as after a main that went away: the next check asks its worker
    assert _follower(homes, row["id"]) is None
    assert Serve(homes).look() == ([row["id"]], ["running"], "running")
    _stop_there(homes, row["id"])
