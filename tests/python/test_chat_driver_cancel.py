"""A cancelled send never cancels a later send of the same driver (issue #679).

Every harness driver is one instance shared by all calls of the server. Its cancel flag belongs to
one ``send``: the cancel watcher of a cancelled call may react late, after the next call began, and
must stop only its own process.
"""

from __future__ import annotations

import os
import stat
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from vector_trading.errors import CancelledError
from vector_trading.services.chat.drivers import SendRequest
from vector_trading.services.chat.drivers.agy import AntigravityDriver
from vector_trading.services.chat.drivers.base import Driver
from vector_trading.services.chat.drivers.claude import ClaudeDriver
from vector_trading.services.chat.drivers.codex import CodexDriver
from vector_trading.services.chat.drivers.devin import DevinDriver
from vector_trading.services.chat.drivers.grok import GrokDriver
from vector_trading.services.chat.drivers.omp import OmpDriver
from vector_trading.services.chat.drivers.opencode import OpencodeDriver
from vector_trading.services.chat.drivers.pi import PiDriver
from vector_trading.services.chat.drivers.qwen import QwenDriver

DRIVERS = [
    AntigravityDriver,
    ClaudeDriver,
    CodexDriver,
    DevinDriver,
    GrokDriver,
    OmpDriver,
    OpencodeDriver,
    PiDriver,
    QwenDriver,
]
WAIT = 10.0


class Gate:
    """A cancel token that reads as cancelled only once the test opens it."""

    def __init__(self) -> None:
        self.opened = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self.opened.is_set()


class Call:
    """One ``send`` in its own thread, on a harness that writes its pid and then sleeps."""

    def __init__(self, driver: Driver, directory: Path, name: str, token: Gate) -> None:
        self.pid_file = directory / f"{name}.pid"
        binary = directory / f"harness_{name}.sh"
        binary.write_text(f'#!/bin/sh\necho $$ > "{self.pid_file}"\nexec sleep 60\n')
        binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
        self.outcome: list[BaseException | None] = []
        request = SendRequest(prompt="hello", session_id=name, cancel_token=token)

        def run() -> None:
            try:
                list(driver.send(str(binary), request))
                self.outcome.append(None)
            except BaseException as exc:
                self.outcome.append(exc)

        self.thread = threading.Thread(target=run, name=f"send-{name}", daemon=True)
        self.thread.start()

    def pid(self) -> int:
        deadline = time.monotonic() + WAIT
        while time.monotonic() < deadline:
            text = self.pid_file.read_text() if self.pid_file.exists() else ""
            if text.strip():
                return int(text)
            time.sleep(0.01)
        raise AssertionError("the harness did not start")

    def ended(self) -> BaseException | None:
        self.thread.join(WAIT)
        assert not self.thread.is_alive(), "the send did not end"
        return self.outcome[0]


def _running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.fixture(autouse=True)
def _no_cancel_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VT_CANCEL_FILE", raising=False)


@pytest.mark.parametrize("driver_class", DRIVERS, ids=lambda cls: cls.__name__)
def test_a_late_cancel_of_one_send_leaves_the_next_send_running(
    driver_class: type[Driver], tmp_path: Path
) -> None:
    driver = driver_class()
    first_token, second_token = Gate(), Gate()
    first = Call(driver, tmp_path, "first", first_token)
    first.pid()
    second = Call(driver, tmp_path, "second", second_token)
    second_pid = second.pid()

    # The first call is cancelled only now, after the second one began.
    first_token.opened.set()
    assert isinstance(first.ended(), CancelledError)
    time.sleep(0.5)  # ten polls of a cancel watcher
    assert second.thread.is_alive(), "the cancel of the first send ended the second send"
    assert _running(second_pid)

    second_token.opened.set()
    assert isinstance(second.ended(), CancelledError)


@pytest.mark.parametrize("driver_class", DRIVERS, ids=lambda cls: cls.__name__)
def test_the_driver_cancel_reaches_the_newest_send_after_an_older_one_ended(
    driver_class: type[Driver], tmp_path: Path
) -> None:
    driver = driver_class()
    first_token = Gate()
    first = Call(driver, tmp_path, "first", first_token)
    first.pid()
    second = Call(driver, tmp_path, "second", Gate())
    second.pid()
    first_token.opened.set()
    assert isinstance(first.ended(), CancelledError)

    driver.cancel()

    assert isinstance(second.ended(), CancelledError)


@pytest.mark.parametrize("driver_class", DRIVERS, ids=lambda cls: cls.__name__)
def test_a_driver_cancel_right_after_the_process_started_ends_the_send(
    driver_class: type[Driver], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sending thread is held between the start of the process and the driver's next step."""
    started, release = threading.Event(), threading.Event()
    popen = subprocess.Popen

    def held(argv: list[str], **options: Any) -> Any:
        proc = popen(argv, **options)
        if argv[1:] != ["models"]:  # the model list is asked before the send starts
            started.set()
            release.wait()
        return proc

    monkeypatch.setattr(subprocess, "Popen", held)
    monkeypatch.setattr(driver_class, "live_model_ids", lambda *_args, **_options: None)
    driver = driver_class()
    call = Call(driver, tmp_path, "held", Gate())
    try:
        assert started.wait(WAIT), "the harness did not start"
        driver.cancel()
    finally:
        release.set()

    assert isinstance(call.ended(), CancelledError)


@pytest.mark.parametrize("driver_class", DRIVERS, ids=lambda cls: cls.__name__)
def test_an_older_send_that_starts_slowly_does_not_take_the_cancel_of_a_newer_one(
    driver_class: type[Driver], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first send is held right after the start of its process, until the second one runs."""
    first_started, release = threading.Event(), threading.Event()
    popen = subprocess.Popen

    def held(argv: list[str], **options: Any) -> Any:
        proc = popen(argv, **options)
        if "harness_first" in str(argv[0]):
            first_started.set()
            release.wait()
        return proc

    def watchers() -> int:
        return sum(thread.name.endswith("-cancel-watch") for thread in threading.enumerate())

    monkeypatch.setattr(subprocess, "Popen", held)
    monkeypatch.setattr(driver_class, "live_model_ids", lambda *_args, **_options: None)
    before = watchers()
    driver = driver_class()
    first_token = Gate()
    first = Call(driver, tmp_path, "first", first_token)
    try:
        assert first_started.wait(WAIT), "the first harness did not start"
        second = Call(driver, tmp_path, "second", Gate())
        second.pid()
    finally:
        release.set()
    deadline = time.monotonic() + WAIT
    while watchers() < before + 2:  # the held send went on past its own store
        assert time.monotonic() < deadline, "the first send did not go on"
        time.sleep(0.01)

    driver.cancel()

    assert isinstance(second.ended(), CancelledError)
    assert first.thread.is_alive(), "the cancel of the second send ended the first send"
    first_token.opened.set()
    assert isinstance(first.ended(), CancelledError)
