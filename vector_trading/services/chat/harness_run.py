"""The runner: the only code that starts the program of a harness plugin (Spec 29 section 10).

No shell, a closed standard input, a process group of its own, and the folder and environment the
caller gives. The output is read as bytes and cut at the line feed only. The error output is read
to its end all the time, so a full pipe never stalls the program, and its last part is kept.

``Run`` ends the whole group, not only the program: on Stop, when its reader stops reading, when
the program could not connect for the time of its clock, and when a child of an ended program still
holds the output. No process it started is left as a zombie.

``KeyGuard`` finds the key of a custom provider in what the program prints, also when it comes in
pieces.
"""

from __future__ import annotations

import contextlib
import os
import queue
import re
import selectors
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.drivers.base import terminate_process_tree
from vector_trading.services.chat.drivers.connection import ConnectionClock
from vector_trading.services.chat.redact import REDACTED

__all__ = [
    "ERRORS_KEPT",
    "LINE_LIMIT",
    "Asked",
    "KeyGuard",
    "Run",
    "ask",
    "cut_lines",
    "error_text",
]

#: The bytes of the error output that are kept: its end.
ERRORS_KEPT = 64 * 1024
#: The longest line that is read. The rest of a longer one is dropped with it.
LINE_LIMIT = 32 * 1024 * 1024
#: How long a child may hold the output, without a word, after the program itself ended.
_HELD_SECONDS = 2.0
#: How long to wait for the end of the error output of an ended program: a child may hold it.
_ERRORS_SECONDS = 0.5
_TICK = 0.05
_CHUNK = 65536
#: Pieces that may wait for the reader. Then the program waits, as with any full pipe.
_WAITING = 64


# ---- the key -----------------------------------------------------------------------------------

_ANSI = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[@-Z\\-_]",
)
_ESCAPES = {"\\n": "\n", "\\t": "\t", "\\r": "\r", "\\b": "\b", "\\f": "\f"}


class KeyGuard:
    """Finds one key in text, and keeps it from getting out.

    The key counts as found also with white space, a control character or a colour code between its
    characters (a program that wraps its lines, a terminal), and with a character written as a JSON
    escape. ``feed`` takes a text that comes in pieces: it holds back the end of a piece while that
    may still be the start of the key."""

    def __init__(self, key: str | None) -> None:
        self._key = "".join(self._plain(ch) for ch in key or "")
        self._first = re.compile(f"[{re.escape(self._key[:1])}\\\\]") if self._key else None
        self._held = ""

    def _unit(self, text: str, at: int) -> tuple[str, int] | None:
        """The character written at ``at`` and where the next one starts; ``""`` for one that is
        skipped; ``None`` when the text ends inside it."""
        ch = text[at]
        if ch == "\x1b":
            found = _ANSI.match(text, at)
            if found is not None:
                return "", found.end()
            return ("", at + 1) if len(text) - at > 64 else None
        if ch == "\\":
            if at + 1 == len(text):
                return None
            if text[at + 1] == "u":
                digits = text[at + 2 : at + 6]
                if len(digits) < 4:
                    return None
                with contextlib.suppress(ValueError):
                    return self._plain(chr(int(digits, 16))), at + 6
                return "u", at + 2
            follow = text[at : at + 2]
            return self._plain(_ESCAPES.get(follow, follow[1])), at + 2
        return self._plain(ch), at + 1

    @staticmethod
    def _plain(ch: str) -> str:
        return "" if ch.isspace() or ch < " " or ch == "\x7f" else ch

    def _match(self, text: str, start: int) -> int | None:
        """The end of the key that starts at ``start``; -1 when the text ends inside it; ``None``
        when it is not there."""
        # A key may itself hold a backslash, so both readings of one are tried.
        waiting, cut = [(start, 0)], False
        seen: set[tuple[int, int]] = set()
        while waiting:
            at, done = waiting.pop()
            if done == len(self._key):
                return at
            if (at, done) in seen:
                continue
            seen.add((at, done))
            if at == len(text):
                cut = cut or done > 0
                continue
            unit = self._unit(text, at)
            if unit is None:
                cut = True
            elif unit[0] == "":
                if done:
                    waiting.append((unit[1], done))
            elif unit[0] == self._key[done]:
                waiting.append((unit[1], done + 1))
            if text[at] == self._key[done] and unit != (text[at], at + 1):
                waiting.append((at + 1, done + 1))
        return -1 if cut else None

    def _scan(self, text: str, whole: bool) -> tuple[str, str]:
        """``(clean text, end that may be the start of the key)``."""
        if self._first is None:
            return text, ""
        out: list[str] = []
        at = kept = 0
        while (found := self._first.search(text, at)) is not None:
            at = found.start()
            end = self._match(text, at)
            if end == -1 and not whole:
                out.append(text[kept:at])
                return "".join(out), text[at:]
            if end is None or end == -1:
                at += 1
                continue
            out.append(text[kept:at] + REDACTED)
            at = kept = end
        out.append(text[kept:])
        return "".join(out), ""

    def clean(self, text: str) -> str:
        """``text`` with the key replaced by ``[redacted]``."""
        return self._scan(text, whole=True)[0]

    def holds(self, text: str) -> bool:
        """Whether the key is in ``text``."""
        return bool(self._key) and self.clean(text) != text

    def deep(self, value: Any) -> Any:
        """``value`` with ``clean`` over every text in it, the names of a table too."""
        if isinstance(value, str):
            return self.clean(value)
        if isinstance(value, Mapping):
            return {self.deep(key): self.deep(item) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.deep(item) for item in value]
        return value

    def feed(self, text: str) -> str:
        """The next piece of a text, as far as it surely does not hold the key."""
        shown, self._held = self._scan(self._held + text, whole=False)
        return shown

    def flush(self) -> str:
        """What ``feed`` held back: the text ended, so it was not the key."""
        held, self._held = self._held, ""
        return self.clean(held)


# ---- the process -------------------------------------------------------------------------------


def cut_lines(chunks: Iterator[bytes], limit: int = LINE_LIMIT) -> Iterator[bytes]:
    """The lines of ``chunks``: cut at the line feed only, and the last one also without it.

    A line longer than ``limit`` is left out: no part of it is a record."""
    waiting: list[bytes] = []
    size = 0
    for chunk in chunks:
        *ends, rest = chunk.split(b"\n")
        for end in ends:
            if size + len(end) <= limit:
                yield b"".join([*waiting, end])
            waiting, size = [], 0
        size += len(rest)
        if size <= limit:
            waiting.append(rest)
        else:
            waiting = []
    if 0 < size <= limit:
        yield b"".join(waiting)


class _Pipe:
    """One pipe of the program, read in a thread of its own until it ends or ``over`` is set."""

    def __init__(self, pipe: IO[bytes], take: Callable[[bytes], None], over: threading.Event):
        self._pipe, self._take, self._over = pipe, take, over
        #: Since when it waits for the program; ``None`` while the reader of the text is slower.
        self.waits_since: float | None = None
        self._thread = threading.Thread(target=self._read, name="harness-pipe", daemon=True)
        self._thread.start()

    def _chunk(self) -> bytes:
        self.waits_since = time.monotonic()
        try:
            if sys.platform == "win32":
                return os.read(self._pipe.fileno(), _CHUNK)
            with selectors.DefaultSelector() as ready:
                ready.register(self._pipe, selectors.EVENT_READ)
                while not self._over.is_set():
                    if ready.select(_TICK):
                        return os.read(self._pipe.fileno(), _CHUNK)
            return b""
        finally:
            self.waits_since = None

    def _read(self) -> None:
        try:
            while data := self._chunk():
                self._take(data)
        except (OSError, ValueError):
            pass
        finally:
            self._take(b"")
            with contextlib.suppress(OSError):
                self._pipe.close()

    def join(self, seconds: float) -> None:
        self._thread.join(seconds)


def error_text(raw: bytes) -> str:
    """The error output as text. A carriage return, alone or before a line feed, ends a line: so a
    program writes its progress over and over."""
    text = raw.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


class Run:
    """One start of a program. ``with Run(...) as run`` starts it, ``run.lines()`` reads it, and
    leaving the block ends whatever is left of its group."""

    def __init__(
        self,
        words: Sequence[str],
        *,
        folder: Path | None = None,
        environment: Mapping[str, str] | None = None,
        stopped: Callable[[], bool] = lambda: False,
        clock: ConnectionClock | None = None,
        limit: float | None = None,
    ) -> None:
        self._words = list(words)
        self._folder, self._environment = folder, environment
        self._stopped, self._clock, self._limit = stopped, clock, limit
        self._over = threading.Event()
        #: Nobody reads any more: a thread that waits for room gives up.
        self._left = threading.Event()
        self._chunks: queue.Queue[bytes] = queue.Queue(_WAITING)
        self._errors = b""
        self._code: int | None = None
        self._ending = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        #: Why the core ended it: ``stop``, ``connection``, ``time``, or ``None``.
        self.ended: str | None = None

    # -- start and end

    def __enter__(self) -> Run:
        try:
            self._proc = subprocess.Popen(  # noqa: S603
                self._words,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(self._folder) if self._folder is not None else None,
                env=dict(self._environment) if self._environment is not None else None,
                start_new_session=(sys.platform != "win32"),
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            raise ConfigError(f"Failed to start harness '{self._words[0]}': {exc}") from None
        assert self._proc.stdout is not None  # noqa: S101 - PIPE above
        assert self._proc.stderr is not None  # noqa: S101 - PIPE above
        self._out = _Pipe(self._proc.stdout, self._put, self._over)
        self._err = _Pipe(self._proc.stderr, self._keep, self._over)
        self._watcher = threading.Thread(target=self._watch, name="harness-watch", daemon=True)
        self._watcher.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._left.set()
        if self._code is None or self.ended is not None:
            self._terminate()
        self._over.set()
        self._watcher.join(5.0)
        self._out.join(1.0)
        self._err.join(1.0)
        self._reap()

    def _terminate(self) -> None:
        with self._ending:
            if self._proc is not None:
                terminate_process_tree(self._proc)

    def _reap(self) -> int:
        """The exit code. The program is dead or about to be; it is never left as a zombie."""
        assert self._proc is not None  # noqa: S101
        try:
            return self._proc.wait(5.0)
        except subprocess.TimeoutExpired:
            self._terminate()
            return self._proc.wait()

    # -- the threads

    def _put(self, data: bytes) -> None:
        while not self._left.is_set():
            with contextlib.suppress(queue.Full):
                self._chunks.put(data, timeout=_TICK)
                return

    def _keep(self, data: bytes) -> None:
        self._errors = (self._errors + data)[-ERRORS_KEPT:]

    def _exited(self) -> bool:
        """Whether the program itself ended. Its exit is not read here: while it is not, the number
        of its group belongs to nobody else."""
        assert self._proc is not None  # noqa: S101
        if sys.platform == "win32":
            return self._proc.poll() is not None
        try:
            flags = os.WEXITED | os.WNOHANG | os.WNOWAIT
            return os.waitid(os.P_PID, self._proc.pid, flags) is not None
        except ChildProcessError:
            return True

    def _why(self, started: float) -> str | None:
        if self._stopped():
            return "stop"
        if self._clock is not None and self._clock.ran_out():
            return "connection"
        if self._limit is not None and time.monotonic() - started > self._limit:
            return "time"
        return None

    def _watch(self) -> None:
        started = time.monotonic()
        while not self._over.wait(_TICK):
            why = self._why(started)
            if why is not None:
                self.ended = why
                self._terminate()
                self._over.set()
                return
            since = self._out.waits_since
            held = since is not None and time.monotonic() - since > _HELD_SECONDS
            if held and self._exited():
                self._terminate()  # a child of the ended program holds the output
                self._over.set()
                return

    # -- what the caller reads

    def _pieces(self) -> Iterator[bytes]:
        while data := self._chunks.get():
            if self.ended is not None:
                return
            yield data

    def lines(self) -> Iterator[bytes]:
        """The lines of the output, without their line feed."""
        for line in cut_lines(self._pieces()):
            if self.ended is not None:
                return
            yield line

    def end(self) -> tuple[int, str]:
        """``(exit code, end of the error output)`` after ``lines`` ended."""
        if self.ended is None and self._stopped():
            self.ended = "stop"
        if self.ended is None:
            self._wait_exit()
        else:
            self._terminate()
        code = self._reap()
        self._over.set()
        self._err.join(1.0)
        self._code = code
        return code, error_text(self._errors)

    def _wait_exit(self) -> None:
        """Wait for a program that closed its output and still runs; Stop and the clock count."""
        while not self._exited() and self.ended is None:
            time.sleep(_TICK / 5)
        self._err.join(_ERRORS_SECONDS if self.ended is None else 0.0)


@dataclass(frozen=True)
class Asked:
    """What a program printed when it was asked one thing, such as its version."""

    code: int
    output: str
    errors: str


def ask(
    words: Sequence[str],
    seconds: float,
    *,
    environment: Mapping[str, str] | None = None,
    stopped: Callable[[], bool] = lambda: False,
    start: Callable[..., Any] = Run,
) -> Asked | None:
    """Run a program that answers and ends; ``None`` when it does not start or takes longer than
    ``seconds``. A Stop ends it at once and is ``CancelledError``."""
    try:
        with start(words, environment=environment, stopped=stopped, limit=seconds) as run:
            output = b"\n".join(run.lines())
            code, errors = run.end()
            ended = run.ended
    except ConfigError:
        return None
    if ended == "stop":
        raise CancelledError("Chat send was cancelled")
    if ended is not None:
        return None
    return Asked(code, output.decode("utf-8", errors="replace"), errors)
