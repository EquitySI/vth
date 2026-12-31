"""The process of a live session, and how one is started and stopped (Spec 33 section 14.9).

``vth live start`` makes every check of a start, writes the standing request (``live_want``) and
starts ``python -m vector_trading.services.live_process <account>``. That process reads what it
runs from the request, so no value of a session is in the process list, and it goes on when the
chat turn, the terminal or the server that started it is gone.

- LIV-R6: a signal, a crash or a reboot never changes the standing request. Only ``live start``,
  ``live stop`` and a final end do.
- LIV-R16: one account has one runner, however it was started, and the runner outlives the process
  that started it.
- LIV-R20: each wait, return and stop of a session tells the person once (``live_alerts``).

``live_supervisor`` starts the same process again when it is gone (:func:`come_back`): it then goes
on with the standing request as it is.

A runner asks before every bar and every send whether its own request still says ``running``, so
a stop also holds for a runner that is only just starting.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Final

from vector_trading import _core
from vector_trading.connectors import account_files
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.service import AccountRef, utc_now
from vector_trading.errors import CancelledError, ConfigError, VectorTradingError
from vector_trading.services import follows, live_session
from vector_trading.services.alerts import AlertStore
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.commands import ALLOWED_ENV
from vector_trading.services.live_alerts import LiveAlerts
from vector_trading.services.live_session_base import (
    ERROR,
    RUNNING,
    STOPPED,
    TIMEOUT,
    Files,
    Options,
    Plan,
    SessionRefused,
)
from vector_trading.services.live_want import OPTIONS, Want
from vector_trading.services.settings import Settings, load_settings

__all__ = ["child_env", "come_back", "foreground", "main", "no_feed", "run", "start", "stop"]

#: How long ``live start`` waits until the process runs the session, in seconds.
START_WAIT: Final = 15.0
#: The packaged app has no ``python -m``: it runs ``live start`` itself, with this name set.
MARK: Final = "VT_LIVE_PROCESS"
#: The value of that name when the process goes on with a session whose process is gone.
COMEBACK: Final = "comeback"
#: The exit code of a process that found another runner of the account.
_EXIT_RUNNING: Final = 3
_LOCK_WAIT: Final = 1.0
_LOG_BYTES: Final = 1 << 20
_KEPT_NAMES: Final = re.compile(r"VT_([A-Z0-9_]+_DIR|DB_PATH|DEMO_ONLY|CONNECTORS_[A-Z0-9_]+)")


# -- the process -----------------------------------------------------------------------------------


def child_env(settings: Settings, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The whole environment of the process: the short list of a bot's command, and the names
    that say where the home is, that restrict the venues and that hold a connector's fields."""
    source = os.environ if environ is None else environ
    kept = {
        name: value
        for name, value in source.items()
        if name in ALLOWED_ENV or _KEPT_NAMES.fullmatch(name)
    }
    return {
        **kept,
        "VT_HOME": str(settings.home),
        "VT_DATA_DIR": str(settings.data_dir),
        "VT_ALPHAS_DIR": str(settings.alphas_dir),
        "VT_PROFILES_DIR": str(settings.profiles_dir),
        "VT_DB_PATH": str(settings.db_path),
        **({MARK: "1"} if getattr(sys, "frozen", False) else {}),
    }


def child_command(key: str) -> list[str]:
    """How the process starts. ``-P`` keeps its working directory off the import path."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "live", "start", key, "--foreground"]
    return [sys.executable, "-P", "-m", "vector_trading.services.live_process", key]


def _spawn(
    command: Sequence[str], settings: Settings, more: Mapping[str, str] | None = None
) -> subprocess.Popen[bytes]:
    """Start the process in a session of its own, without a terminal."""
    options: dict[str, Any] = {}
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        options["creationflags"] = flags
    else:
        options["start_new_session"] = True
    return subprocess.Popen(  # noqa: S603 - our own interpreter, fixed arguments
        list(command),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env={**child_env(settings), **(more or {})},
        cwd=settings.home,
        close_fds=True,
        **options,
    )


def _reap(child: subprocess.Popen[bytes]) -> None:
    """A server that started it lives on: somebody must take the exit code of the process."""
    threading.Thread(target=child.wait, name="vt-live-reap", daemon=True).start()


def come_back(settings: Settings, key: str) -> int:
    """Start the process of a session whose process is gone; its process id.

    It checks everything again, runs exactly what the request holds and sends no order again. It
    leaves when the request does not say ``running`` once it holds the runner lock (LIV-R18).
    """
    child = _spawn(child_command(key), settings, {MARK: COMEBACK})
    _reap(child)
    return child.pid


class _LogFile(RotatingFileHandler):
    """``<stem>.live.log``: 1 MiB, one older file, readable by its owner only."""

    def _open(self) -> Any:
        def opener(path: str, flags: int) -> int:
            return os.open(path, flags, 0o600)

        return open(self.baseFilename, self.mode, encoding="utf-8", opener=opener)


def log_path(home: Path, ref: AccountRef) -> Path:
    return account_files.account_file(
        Path(home) / "connectors", ref.connector, ref.account, ".live.log"
    )


@contextmanager
def _log(home: Path, ref: AccountRef) -> Iterator[logging.Logger]:
    """The log of the process. Other loggers do not reach it: they may name a value."""
    handler = _LogFile(log_path(home, ref), maxBytes=_LOG_BYTES, backupCount=1, delay=True)
    formatter = logging.Formatter("%(asctime)sZ %(message)s", "%Y-%m-%dT%H:%M:%S")
    formatter.converter = time.gmtime
    handler.setFormatter(formatter)
    log = logging.Logger(f"live.{ref.key}", logging.INFO)  # outside the tree: nothing propagates
    log.addHandler(handler)
    try:
        yield log
    finally:
        handler.close()


def _wanted(want: Want, rev: int) -> bool:
    """Whether ``rev`` is the current request and says ``running``. One that cannot be read
    counts as a stop, as a stop file that cannot be looked for does."""
    for last in (False, False, True):
        try:
            found = want.read()
        except SessionRefused:
            if not last:
                time.sleep(0.05)
            continue
        return found is not None and found["rev"] == rev and found["wanted"] == "running"
    return False


def _stop_wanted(want: Want, files: Files, rev: int) -> bool:
    """Whether a person or a bot asked for the end of the session of ``rev``: by ``live stop``, or
    by a newer start. A signal asks for nothing, and neither does a file that cannot be read."""
    if os.path.lexists(files.stop):
        return True
    try:
        found = want.read()
    except SessionRefused:
        return False
    return found is not None and (found["rev"] != rev or found["wanted"] == "stopped")


def _alerts(
    settings: Settings, ref: AccountRef, clock: Callable[[], datetime], asked: Callable[[], bool]
) -> LiveAlerts:
    """What tells the person that the session waits, is back or stopped (LIV-R20)."""

    def document() -> AccountDocument | None:
        root = Path(settings.home) / "connectors"
        return FileStore(root, env=os.environ).load(ref.connector, ref.account)

    store = AlertStore(settings.db_path, clock)
    return LiveAlerts(store, settings.home, ref, clock, asked=asked, document=document)


def run(
    settings: Settings,
    key: str,
    connect: live_session.Connect,
    *,
    cancel: Any,
    clock: Callable[[], datetime] = utc_now,
    comeback: bool = False,
) -> int:
    """Run the session of the standing request until it ends; return the exit code.

    ``cancel`` is what a signal sets. It ends the runner and leaves the request (LIV-R6).
    ``comeback``: its process is gone, and this one goes on with it.
    """
    ref = AccountRef.parse(key)
    want, files = Want(settings.home, ref, clock=clock), Files(settings.home, ref)
    with _log(settings.home, ref) as log:
        request = want.read()
        if request is None or request["wanted"] != "running":
            log.info("nothing to run: the request does not say running")
            return 1
        rev = request["rev"]
        left: list[Mapping[str, Any]] = []

        def end(stop: Mapping[str, Any]) -> None:
            """A final end clears the request; one that cannot be written is tried again."""
            left.clear()
            if stop["code"] == STOPPED and not files.stop_asked():
                log.info("a signal ended the process; the request stays")
                return
            try:
                want.end(rev, stop)
            except Exception as exc:
                left.append(stop)
                log.error("the request could not be cleared: %s", type(exc).__name__)

        def emit(name: str, payload: dict[str, Any]) -> None:
            bar, stop = payload["bar"], payload["stop"]
            if name == "stopped":
                log.info("%s stopped: %s (%s)", payload["session"], stop["code"], stop["cause"])
                end(stop)  # still under the runner lock, so no other session is in between
            elif name == "unseen":
                log.info("%s", payload["unseen"])
            elif name == "bar":
                log.info("bar %s %s %s", bar["at"], bar["state"], bar["reason"] or "")
            else:
                log.info("%s runs, request %d", payload["session"], rev)

        options = Options(target=ref.key, **{name: request["options"][name] for name in OPTIONS})
        try:
            live_session.start(
                settings,
                options,
                connect,
                cancel=cancel,
                emit=emit,
                actor=request["by"],
                gone=lambda: not _wanted(want, rev),
                clock=clock,
                comeback=comeback,
                on_change=_alerts(settings, ref, clock, lambda: _stop_wanted(want, files, rev)),
            )
        except VectorTradingError as exc:
            code = getattr(exc, "code", None) or ERROR
            log.info("refused: %s", code)
            if code == RUNNING:  # the request belongs to the runner that lives
                return _EXIT_RUNNING
            end({"code": code, "message": str(exc)})
            return 1
        except BaseException as exc:
            where = "".join(traceback.format_tb(exc.__traceback__))
            log.error("%s ended the process; the request stays\n%s", type(exc).__name__, where)
            raise
        if left:
            end(left[0])
        return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    connect: live_session.Connect | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> int:
    """The entry point of the process: ``python -m vector_trading.services.live_process KEY``."""
    (key,) = sys.argv[1:] if argv is None else argv
    cancel = _core.CancelToken()
    for name in ("SIGTERM", "SIGINT", "SIGHUP", "SIGBREAK"):
        if (number := getattr(signal, name, None)) is not None:
            signal.signal(number, lambda *_: cancel.cancel())
    settings = load_settings().ensure()
    if connect is None:
        from vector_trading.cli.commands.live import demo_service  # it reads VT_CONNECTORS_*

        connect = demo_service(settings)
    comeback = os.environ.get(MARK) == COMEBACK
    return run(settings, key, connect, cancel=cancel, clock=clock, comeback=comeback)


# -- the start -------------------------------------------------------------------------------------


class _NoWrite(Files):
    def write(self, state: Mapping[str, Any]) -> None:
        """The state belongs to the process that holds the lock."""


class _Check(live_session._Runner):
    """Every check of a start, by the code of the runner itself. It writes and decides nothing."""

    def plan(self) -> Plan:
        self._account()
        deadline = time.monotonic() + _LOCK_WAIT
        while self.files.locked():
            if time.monotonic() >= deadline:
                raise _running(self.ref)
            time.sleep(0.05)
        self.files = _NoWrite(self.settings.home, self.ref)
        return self._prepare()[1]


class _Valid(Exception):
    """The options passed the checks of ``live_session.start``."""


def _check_options(settings: Settings, options: Options, cancel: Any) -> None:
    """``live_session.start`` checks its options before it builds a service: that is all it does
    here, so that no limit is checked in two places."""

    def no_service(abandoned: Callable[[], bool]) -> Any:
        raise _Valid

    with contextlib.suppress(_Valid):
        live_session.start(settings, options, no_service, cancel=cancel)


def _running(ref: AccountRef) -> SessionRefused:
    return SessionRefused(
        RUNNING,
        f"a live session of '{ref.key}' is running or starting. One account has one session: see "
        f"'vth live status {ref.key}'.",
        account=ref.key,
    )


class _Request:
    """The request of one start, from its checks until the session runs or is refused.

    ``lock`` is held for that time, so of two starts at once one is refused: the runner lock is
    free while the process of the first one is still coming up.
    """

    def __init__(
        self,
        settings: Settings,
        options: Options,
        connect: live_session.Connect,
        actor: str,
        cancel: Any,
        clock: Callable[[], datetime],
        foreground: bool = False,
    ) -> None:
        self.settings, self.options, self.actor, self.clock = settings, options, actor, clock
        _check_options(settings, options, cancel)
        self.ref = ref = AccountRef.parse(options.target)
        root = Path(settings.home) / "connectors"
        self.want, self.files = Want(settings.home, ref, clock=clock), Files(settings.home, ref)
        check = _Check(
            settings, options, connect, cancel, lambda *_: None, actor, None, clock, time.monotonic
        )
        check._account()  # an account that is refused leaves no lock file
        self.lock = FileLock(
            account_files.lock_file(root, ref.connector, ref.account, ".live.start.lock")
        )
        deadline = time.monotonic() + _LOCK_WAIT
        while not self.lock.try_acquire():
            if time.monotonic() >= deadline:
                raise _running(ref)
            time.sleep(0.05)
        try:
            before = self.want.read()
            plan = check.plan()
            self.session = (self.files.read() or {}).get("session")
            asked = self.want.ask_running(options, plan, actor, foreground=foreground)
            self.rev = asked["rev"]
            if self.rev != (0 if before is None else before["rev"]) + 1:
                # Somebody asked for a stop while the checks ran, and a stop wins.
                self.want.ask_stopped(self.rev, actor)
                raise SessionRefused(STOPPED, _STOP_WON)
        except BaseException:
            self.lock.release()
            raise

    def withdraw(self, code: str, message: str) -> SessionRefused:
        """Clear the request of a start that failed; the refusal to raise. It changes nothing
        when the request is cleared already."""
        self.want.end(self.rev, {"code": code, "message": message})
        return SessionRefused(code, message, account=self.ref.key)


_BROKEN_OFF: Final = "the start was broken off. Nothing was sent."
_STOP_WON: Final = "a stop was asked for while the session was starting. Nothing was sent."


def start(
    settings: Settings,
    options: Options,
    connect: live_session.Connect,
    *,
    cancel: Any,
    actor: str = "user",
    clock: Callable[[], datetime] = utc_now,
    wait: float = START_WAIT,
    command: Callable[[str], Sequence[str]] = child_command,
) -> dict[str, Any]:
    """Check the start, ask for the session and start its process; the status once it runs."""
    request = _Request(settings, options, connect, actor, cancel, clock)
    try:
        try:
            child = _spawn(command(request.ref.key), settings)
        except OSError as exc:
            raise request.withdraw(
                ERROR, f"the process of the session could not be started ({type(exc).__name__})."
            ) from exc
        try:
            _until_it_runs(request, child, cancel, wait)
        finally:
            _reap(child)
    except BaseException:
        request.withdraw(ERROR, _BROKEN_OFF)
        raise
    finally:
        request.lock.release()
    return live_session.status(settings, request.ref.key, clock=clock)


def _until_it_runs(
    request: _Request, child: subprocess.Popen[bytes], cancel: Any, wait: float
) -> None:
    """Return once the process runs the session; else clear the request and say why."""
    deadline = time.monotonic() + wait
    while True:
        exit_code = child.poll()  # before the files are read: it writes them, then it exits
        now, stored = request.want.read(), request.files.read()
        if now is None or now["rev"] != request.rev or now["wanted"] != "running":
            ended = now["ended"] if now is not None and now["rev"] == request.rev else None
            if ended is None:
                raise SessionRefused(STOPPED, _STOP_WON, account=request.ref.key)
            raise SessionRefused(ended["code"], ended["message"], account=request.ref.key)
        if (
            stored is not None
            and stored["state"] == "running"
            and stored["session"] != request.session
            and request.files.locked()
        ):
            return
        if exit_code == _EXIT_RUNNING:
            refused = _running(request.ref)
            raise request.withdraw(refused.code, str(refused))
        if exit_code is not None:
            raise request.withdraw(
                ERROR,
                f"the process of the session ended with exit code {exit_code} before it ran. "
                f"{log_path(request.settings.home, request.ref).name} in the connectors folder "
                "of the vth home may say why. Nothing was sent.",
            )
        if cancel.cancelled:
            request.withdraw(STOPPED, _STOP_WON)
            raise CancelledError("the start was cancelled. Nothing was sent.")
        if time.monotonic() >= deadline:
            refused = request.withdraw(
                TIMEOUT,
                f"the process of the session did not run within {wait:g} s, so it was stopped. "
                "Nothing was sent. Try again when the PC is less busy.",
            )
            if sys.platform != "win32":
                child.terminate()  # without its request it decides nothing in any case
            raise refused
        time.sleep(0.1)


def foreground(
    settings: Settings,
    options: Options,
    connect: live_session.Connect,
    *,
    cancel: Any,
    emit: live_session.Emit,
    actor: str = "user",
    gone: Callable[[], bool] | None = None,
    clock: Callable[[], datetime] = utc_now,
) -> dict[str, Any]:
    """Run the session in this process. Its end is the end of the command a person looks at, so
    each end that the process lives to see clears the request, also ``Ctrl-C``. The request says
    that it runs in front: a session whose terminal is gone does not come back by itself."""
    request = _Request(settings, options, connect, actor, cancel, clock, foreground=True)

    def told(name: str, payload: dict[str, Any]) -> None:
        if name == "session":
            request.lock.release()
        elif name == "stopped":
            with contextlib.suppress(Exception):  # then the status reads as interrupted
                request.want.end(request.rev, payload["stop"])
        emit(name, payload)

    def asked() -> bool:
        """Also after ``Ctrl-C``: ``told`` cleared the request before the end is an alert."""
        return _stop_wanted(request.want, request.files, request.rev)

    try:
        return live_session.start(
            settings,
            options,
            connect,
            cancel=cancel,
            emit=told,
            actor=actor,
            gone=lambda: (gone is not None and gone()) or not _wanted(request.want, request.rev),
            clock=clock,
            on_change=_alerts(settings, request.ref, clock, asked),
        )
    except VectorTradingError as exc:
        request.withdraw(getattr(exc, "code", None) or ERROR, str(exc))
        raise
    except BaseException:
        request.withdraw(ERROR, _BROKEN_OFF)
        raise
    finally:
        request.lock.release()


def no_feed(settings: Settings, dataset: str) -> str | None:
    """What to say when nothing on the follow list keeps ``dataset`` current."""
    try:
        if any(item.dataset == dataset for item in follows.followed(settings)):
            return None
    except ConfigError as exc:
        return str(exc)
    return f"No feed keeps '{dataset}' current. Run: vth data follow {dataset}"


# -- the stop --------------------------------------------------------------------------------------


def stop(
    settings: Settings,
    target: str,
    *,
    actor: str = "user",
    wait: float = 10.0,
    clock: Callable[[], datetime] = utc_now,
) -> dict[str, Any]:
    """Clear the request, then ask the runner to stop and wait for it; the answer is the status.

    A request that cannot be written does not keep the runner from being stopped.
    """
    ref = AccountRef.parse(target)
    want = Want(settings.home, ref, clock=clock)
    failed: Exception | None = None
    try:
        before = want.read()
        want.ask_stopped(0 if before is None else before["rev"], actor)
    except Exception as exc:
        failed = exc
    data = live_session.stop(settings, ref.key, wait=wait, clock=clock)
    if failed is not None:
        raise failed
    return data


if __name__ == "__main__":
    sys.exit(main())
