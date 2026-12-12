"""Every driver starts its CLI with a closed standard input.

Some CLIs (oh-my-pi, Codex) wait for end-of-file on a piped standard input before they run, so a
child that inherits the parent's stdin hangs under the gateway, the desktop app or a test runner.
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path
from typing import Any

import pytest

from vector_trading.services.chat.drivers import base
from vector_trading.services.chat.drivers.agy import AntigravityDriver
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


@pytest.fixture
def fake_cli(tmp_path: Path) -> str:
    """A CLI that blocks until stdin is closed, then prints one empty JSON line."""
    script = tmp_path / "fake-cli"
    script.write_text("#!/bin/sh\ncat >/dev/null\necho '{}'\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


@pytest.mark.parametrize("driver_class", DRIVERS)
def test_every_subprocess_call_closes_stdin(
    driver_class: type[base.Driver], fake_cli: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = __import__(driver_class.__module__, fromlist=["subprocess"])
    calls: list[dict[str, Any]] = []
    real_run, real_popen = subprocess.run, subprocess.Popen

    def run(*args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        kwargs.setdefault("timeout", 5)
        return real_run(*args, **kwargs)

    class Popen(real_popen):  # type: ignore[type-arg, misc]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            calls.append(kwargs)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(module.subprocess, "run", run)
    monkeypatch.setattr(module.subprocess, "Popen", Popen)

    driver = driver_class()
    # A parent whose stdin is an open pipe that never closes: only DEVNULL lets the child finish.
    read_end, write_end = os.pipe()
    saved = os.dup(0)
    os.dup2(read_end, 0)
    try:
        driver.detect(fake_cli)
        driver.models(fake_cli)
        request = base.SendRequest(prompt="hi", session_id="s_1")
        try:
            for _ in driver.send(fake_cli, request):
                pass
        except Exception:  # noqa: S110  (the fake CLI's output is not a real reply)
            pass
    finally:
        os.dup2(saved, 0)
        for fd in (read_end, write_end, saved):
            os.close(fd)

    assert calls, "the driver started no process"
    assert all(call.get("stdin") is subprocess.DEVNULL for call in calls), calls
