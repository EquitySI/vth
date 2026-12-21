"""Run one registered command of a bot (Spec 32 section 8.11).

The runner checks the command's pin (:meth:`CommandRegistry.verify`) and its secrets, then starts
the program with its arguments and no shell, in its own process group (session on POSIX), with
standard input closed and standard output and error merged into one pipe. The environment holds
only :data:`commands.ALLOWED_ENV`, the names the command declared in ``env`` (from the vth
process), its ``secret_env`` values, ``VT_BOT_ID``, ``VT_RUN_ID`` and, when it declared
``secret_out``, ``VT_SECRET_OUT``: the path of a private file where it writes ``NAME=value`` lines
to store. A secret value is refused in the argv and replaced by ``[secret]`` in the run log.

When the timeout passes or the caller cancels, the whole process group is stopped (SIGTERM, then
SIGKILL after a second); when the program ends by itself, what is left of its group is killed too,
so no descendant outlives the run in its group.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

from vector_trading.services.bots.commands import ALLOWED_ENV, CommandRegistry
from vector_trading.services.bots.errors import BotError, CommandInvalid
from vector_trading.services.bots.paths import bots_root
from vector_trading.services.bots.run_logs import MAX_LOG_BYTES, write_log
from vector_trading.services.bots.secrets import NAME_RE, BotSecrets, check_secret_value

_LOG = logging.getLogger("vector_trading.schedules")

_POLL_SECONDS: Final = 0.05
_TERM_GRACE_SECONDS: Final = 1.0
_READER_GRACE_SECONDS: Final = 2.0
_MAX_OUT_BYTES: Final = 64 * 1024
_TIMESTAMP_FORMAT: Final = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class CommandOutcome:
    """The end of one command run: what the run record and the run log hold."""

    status: Literal["ok", "failed", "timeout"]
    exit_code: int | None
    error: dict[str, str] | None
    log: str | None


def build_environment(
    environ: Mapping[str, str],
    record: Mapping[str, Any],
    secret_values: Mapping[str, str],
    *,
    bot_id: str,
    run_id: str,
    secret_out_path: str | None,
) -> dict[str, str]:
    """The child environment: the allow list, the declared names, the secrets, the run names."""
    env: dict[str, str] = {}
    for name in (*ALLOWED_ENV, *record["env"]):
        value = environ.get(name)
        if value is not None:
            env[name] = value
    env.update(secret_values)
    env["VT_BOT_ID"] = bot_id
    env["VT_RUN_ID"] = run_id
    if secret_out_path is not None:
        env["VT_SECRET_OUT"] = secret_out_path
    return env


def parse_secret_out(raw: bytes, allowed: list[str]) -> dict[str, str]:
    """The ``NAME=value`` lines a command wrote to ``VT_SECRET_OUT``; any other name is refused."""
    if len(raw) > _MAX_OUT_BYTES:
        raise CommandInvalid(
            f"the command wrote more than {_MAX_OUT_BYTES} bytes of secrets", reason="secret_out"
        )
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise CommandInvalid(
            "the secrets the command wrote are not UTF-8", reason="secret_out"
        ) from None
    values: dict[str, str] = {}
    for line in text.splitlines():
        if line.strip() == "":
            continue
        name, separator, value = line.partition("=")
        name = name.strip()
        if not separator or name not in allowed:
            shown = name if separator and NAME_RE.match(name) else "?"
            raise CommandInvalid(
                f"the command wrote secret '{shown}' that it does not declare in secret_out",
                reason="secret_out",
            )
        values[name] = check_secret_value(value)
    return values


class _Capture:
    """Drains the merged output pipe, keeping its last :data:`MAX_LOG_BYTES`."""

    def __init__(self, stream: Any) -> None:
        self._stream = stream
        self._buffer = bytearray()
        self._lock = threading.Lock()
        self.cut = False
        self._thread = threading.Thread(target=self._drain, name="vt-command-output", daemon=True)
        self._thread.start()

    def _drain(self) -> None:
        while True:
            try:
                chunk = self._stream.read1(65536)
            except (OSError, ValueError):
                return
            if not chunk:
                return
            with self._lock:
                self._buffer.extend(chunk)
                if len(self._buffer) > MAX_LOG_BYTES:
                    del self._buffer[: len(self._buffer) - MAX_LOG_BYTES]
                    self.cut = True

    def result(self) -> bytes:
        self._thread.join(timeout=_READER_GRACE_SECONDS)
        with self._lock:
            return bytes(self._buffer)


def _popen_options() -> dict[str, Any]:
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def _exited(proc: subprocess.Popen[bytes]) -> bool:
    """True once the child ended; on POSIX it is left unreaped so its group id stays its own."""
    if os.name == "nt" or not hasattr(os, "waitid"):
        return proc.poll() is not None
    try:
        found = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
    except ChildProcessError:
        return True
    return found is not None


def _signal_group(proc: subprocess.Popen[bytes], number: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, number)


def stop_group(proc: subprocess.Popen[bytes]) -> None:
    """Stop the child and every process of its group: SIGTERM, a second, then SIGKILL."""
    if os.name == "nt":
        from vector_trading.services.chat.drivers.base import terminate_process_tree

        terminate_process_tree(proc)
        return
    _signal_group(proc, signal.SIGTERM)
    deadline = time.monotonic() + _TERM_GRACE_SECONDS
    while time.monotonic() < deadline and not _exited(proc):
        time.sleep(_POLL_SECONDS)
    _signal_group(proc, signal.SIGKILL)


class CommandRunner:
    """Run registered commands of the bots of one home."""

    def __init__(
        self,
        home: Path,
        clock: Callable[[], datetime],
        *,
        environ: Mapping[str, str] | None = None,
        cancel: Any = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.home = Path(home)
        self.root = bots_root(self.home)
        self._clock = clock
        self._environ = environ
        self.cancel = cancel
        self._monotonic = monotonic
        self.registry = CommandRegistry(self.home, clock)

    def _now(self) -> str:
        return self._clock().astimezone(UTC).strftime(_TIMESTAMP_FORMAT)

    def _secrets(self, environ: Mapping[str, str]) -> BotSecrets:
        return BotSecrets(self.home, self._clock, env=environ, actor="scheduler", origin="schedule")

    def run(self, bot_id: str, name: str, run_id: str) -> CommandOutcome:
        """Run command ``name`` of ``bot_id`` as run ``run_id`` and return its outcome."""
        environ = dict(os.environ if self._environ is None else self._environ)
        secrets = self._secrets(environ)
        try:
            record = self.registry.verify(bot_id, name)
            secret_values = secrets.values(bot_id, record["secret_env"])
            argv = [record["program"], *record["args"]]
            if any(value in part for value in secret_values.values() for part in argv):
                raise CommandInvalid(
                    f"a secret of command '{name}' appears in its arguments", reason="secret"
                )
        except BotError as exc:
            return CommandOutcome("failed", None, {"code": exc.code, "message": str(exc)}, None)
        stored_before: list[str] = []
        for out_name in record["secret_out"]:
            with contextlib.suppress(BotError):
                stored_before.append(secrets.get(bot_id, out_name))
        out_dir = tempfile.mkdtemp(prefix="vt-command-") if record["secret_out"] else None
        try:
            return self._run(
                bot_id,
                record,
                run_id,
                argv,
                environ,
                secrets,
                secret_values,
                stored_before,
                out_dir,
            )
        finally:
            if out_dir is not None:
                shutil.rmtree(out_dir, ignore_errors=True)

    def _run(
        self,
        bot_id: str,
        record: Mapping[str, Any],
        run_id: str,
        argv: list[str],
        environ: Mapping[str, str],
        secrets: BotSecrets,
        secret_values: Mapping[str, str],
        stored_before: list[str],
        out_dir: str | None,
    ) -> CommandOutcome:
        name = str(record["name"])
        out_path: str | None = None
        if out_dir is not None:
            out_path = os.path.join(out_dir, "secrets")
            os.close(os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        env = build_environment(
            environ, record, secret_values, bot_id=bot_id, run_id=run_id, secret_out_path=out_path
        )
        cwd = record["cwd"] or str(self.root / bot_id)
        started_at = self._now()
        header = f"# run {run_id}: bot {bot_id}, command {name}, started {started_at}"
        try:
            proc = subprocess.Popen(  # noqa: S603 - a registered, pinned program; no shell
                argv,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                shell=False,
                **_popen_options(),
            )
        except OSError as exc:
            message = f"command '{name}' could not start: {exc.strerror or exc}"
            return CommandOutcome(
                "failed", None, {"code": "SCHEDULE_FAILED", "message": message}, None
            )
        _LOG.info("command started: %s %s %s", bot_id, name, run_id)
        capture = _Capture(proc.stdout)
        deadline = self._monotonic() + int(record["timeout_seconds"])
        ended: Literal["exit", "timeout", "cancel"] = "exit"
        while not _exited(proc):
            if bool(getattr(self.cancel, "cancelled", False)):
                ended = "cancel"
                break
            if self._monotonic() >= deadline:
                ended = "timeout"
                break
            time.sleep(_POLL_SECONDS)
        if ended == "exit":
            if os.name != "nt":
                _signal_group(proc, signal.SIGKILL)
        else:
            stop_group(proc)
        exit_code = proc.wait()
        output = capture.result()
        if proc.stdout is not None:
            with contextlib.suppress(OSError):
                proc.stdout.close()

        status: Literal["ok", "failed", "timeout"]
        error: dict[str, str] | None = None
        written: dict[str, str] = {}
        rejected: list[str] = []
        if ended == "timeout":
            status = "timeout"
            error = {
                "code": "SCHEDULE_TIMEOUT",
                "message": (
                    f"command '{name}' took longer than {record['timeout_seconds']} seconds "
                    "and was stopped"
                ),
            }
        elif ended == "cancel":
            status = "failed"
            error = {"code": "CANCELLED", "message": "the run was cancelled"}
        elif exit_code != 0:
            status = "failed"
            error = {
                "code": "SCHEDULE_FAILED",
                "message": f"command '{name}' exited with code {exit_code}; see its run log",
            }
        else:
            status = "ok"
            if out_path is not None:
                status, error, written, rejected = self._store(bot_id, record, out_path, secrets)
        finished_at = self._now()
        shown_exit = "none" if ended != "exit" else str(exit_code)
        footer = f"# exit {shown_exit}, status {status}, finished {finished_at}"
        hidden = [*secret_values.values(), *written.values(), *rejected, *stored_before]
        log = write_log(
            self.root,
            bot_id,
            run_id,
            header=header,
            output=output,
            footer=footer,
            secrets=hidden,
            cut=capture.cut,
        )
        return CommandOutcome(status, exit_code if ended == "exit" else None, error, log)

    def _store(
        self,
        bot_id: str,
        record: Mapping[str, Any],
        out_path: str,
        secrets: BotSecrets,
    ) -> tuple[Literal["ok", "failed"], dict[str, str] | None, dict[str, str], list[str]]:
        """Store the secrets the command wrote; return the status, the error and the values."""
        try:
            raw = Path(out_path).read_bytes()
        except OSError:
            raw = b""
        rejected: list[str] = []
        for line in raw.decode("utf-8", "replace").splitlines():
            rejected.extend((line, line.partition("=")[2]))
        try:
            values = parse_secret_out(raw, list(record["secret_out"]))
            secrets.set_many(bot_id, values)
        except BotError as exc:
            return "failed", {"code": exc.code, "message": str(exc)}, {}, rejected
        return "ok", None, values, rejected


__all__ = [
    "CommandOutcome",
    "CommandRunner",
    "build_environment",
    "parse_secret_out",
    "stop_group",
]
