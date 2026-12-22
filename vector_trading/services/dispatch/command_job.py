"""The program of a ``bots command`` job at a worker, run by the job's own process (FINAL-09,
Spec 42 section 4.1).

The program is found by its file name on this worker's ``PATH`` and started with its arguments and
no shell, in the folder that holds the job's files, in its own process group, with standard input
closed. Its environment is built from nothing: the names of ``commands.ALLOWED_ENV`` this worker
has, the names the job carries, ``VT_BOT_ID`` and ``VT_RUN_ID``. The memory limit was set by the
job's process and cannot be raised again; the time limit is the job's ``timeout_s``.

The program and its group are stopped (SIGTERM, a second, SIGKILL) when the time passes, when the
job is cancelled (SIGTERM to the job's process) and when the worker that started the job is gone.
What is left of its group is killed when it ends by itself. Its last output (1 MiB) travels back.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import tarfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from vector_trading.services.bots.command_runner import (
    _Capture,
    _exited,
    _popen_options,
    _signal_group,
    build_environment,
    stop_group,
)
from vector_trading.services.dispatch import importer

_POLL_SECONDS: Final = 0.05
#: Beside ``work``: the process group of the running program, for a worker that must kill it.
GROUP_FILE: Final = "group"


def _outcome(
    status: str,
    code: str | None = None,
    message: str = "",
    *,
    exit_code: int | None = None,
    log: str = "",
    cut: bool = False,
    duration_ms: int = 0,
) -> dict[str, Any]:
    return {
        "status": status,
        "exit_code": exit_code,
        "error": None if code is None else {"code": code, "message": message},
        "log": log,
        "cut": cut,
        "duration_ms": duration_ms,
    }


def run(
    spec: Mapping[str, Any], work: Path, *, environ: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """Run the checked ``spec`` in ``work``; returns what ``command.json`` holds."""
    stop = threading.Event()
    parent = os.getppid()
    if threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
    env = build_environment(
        os.environ if environ is None else environ,
        {"env": []},
        spec["env"],
        bot_id=spec["bot_id"],
        run_id=spec["run_id"],
        secret_out_path=None,
    )
    name = spec["command_id"]
    program = shutil.which(spec["program"], path=env.get("PATH", os.defpath))
    if program is None or not os.path.isabs(program):
        text = f"program '{spec['program']}' of command '{name}' is not on the worker's PATH"
        return _outcome("failed", "SCHEDULE_FAILED", text)
    started = time.monotonic()
    try:
        proc = subprocess.Popen(  # noqa: S603 - the paired main's checked command; no shell
            [program, *spec["args"]],
            cwd=work,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            shell=False,
            **_popen_options(),
        )
    except OSError as exc:
        text = f"command '{name}' could not start: {exc.strerror or exc}"
        return _outcome("failed", "SCHEDULE_FAILED", text)
    group = work.parent / GROUP_FILE
    group.write_text(str(proc.pid), encoding="ascii")
    capture = _Capture(proc.stdout)
    ended = "exit"
    while not _exited(proc):
        if stop.is_set() or os.getppid() != parent:
            ended = "cancel"
            break
        if time.monotonic() - started >= spec["timeout_s"]:
            ended = "timeout"
            break
        time.sleep(_POLL_SECONDS)
    if ended != "exit":
        stop_group(proc)
    elif os.name != "nt":
        _signal_group(proc, signal.SIGKILL)
    exit_code = proc.wait()
    with contextlib.suppress(OSError):
        group.unlink()
    log = capture.result().decode("utf-8", "replace")
    seen: dict[str, Any] = {
        "log": log,
        "cut": capture.cut,
        "duration_ms": int((time.monotonic() - started) * 1000),
    }
    if ended == "timeout":
        text = f"command '{name}' took longer than {spec['timeout_s']} seconds and was stopped"
        return _outcome("timeout", "SCHEDULE_TIMEOUT", text, **seen)
    if ended == "cancel":
        return _outcome("failed", "CANCELLED", "the run was cancelled", **seen)
    if exit_code != 0:
        text = f"command '{name}' exited with code {exit_code}; see its run log"
        return _outcome("failed", "SCHEDULE_FAILED", text, exit_code=exit_code, **seen)
    return _outcome("ok", exit_code=0, **seen)


def export(spec: Mapping[str, Any], outcome: Mapping[str, Any], out: Path) -> None:
    """Write the result bundle: ``manifest.json`` (kind ``command``) and ``command.json``."""
    named = {key: spec[key] for key in ("bot_id", "command_id", "run_id")}
    with tarfile.open(out, "w", format=tarfile.PAX_FORMAT) as tar:
        importer._add(tar, "manifest.json", importer._manifest("command", **named))
        importer._add(tar, "command.json", json.dumps(outcome).encode())


def kill_left(spool: Path) -> None:
    """Kill the program's process group of a job whose own process ended without stopping it
    (it was killed): the group file is there only while the program runs."""
    try:
        group = int((spool / GROUP_FILE).read_text(encoding="ascii"))
    except (OSError, ValueError):
        return
    if group > 1 and os.name != "nt":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(group, signal.SIGKILL)
    with contextlib.suppress(OSError):
        (spool / GROUP_FILE).unlink()


__all__ = ["GROUP_FILE", "export", "kill_left", "run"]
