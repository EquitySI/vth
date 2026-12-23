"""The package's own process (Spec 43 section 5.3): started fresh with its own hash seed, asked one
JSON line at a time, given a time limit for each answer and killed with its children at the end."""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import tempfile
import threading
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Any

__all__ = ["ANSWER_LIMIT", "START_LIMIT", "Ended", "Process", "Silent", "Source"]

#: Seconds an answer may take, and the import of the package.
ANSWER_LIMIT = 10.0
START_LIMIT = 60.0

_CORE_ROOT = Path(__file__).resolve().parents[3]

Document = dict[str, Any]


class Silent(Exception):
    """No answer within the time limit."""


class Ended(Exception):
    """The process ended, or wrote something that is no answer."""


@dataclass(frozen=True)
class Source:
    """One entry point of one package folder."""

    folder: Path
    name: str
    value: str

    @property
    def code(self) -> Path:
        source = self.folder / "src"
        return source if source.is_dir() else self.folder


class Process:
    """The package in a fresh process with its own hash seed, an empty home and no settings."""

    def __init__(self, source: Source, hash_seed: int) -> None:
        self._home = tempfile.TemporaryDirectory(prefix="vth-logic-")
        home = self._home.name
        self._process = subprocess.Popen(  # noqa: S603 - our own interpreter and module
            [
                sys.executable,
                "-m",
                "vector_trading.extensions.logic.child",
                str(source.code.resolve()),
                source.name,
                source.value,
            ],
            cwd=home,
            env={
                "HOME": home,
                "TMPDIR": home,
                "PATH": os.defpath,
                "LC_ALL": "C.UTF-8",
                "PYTHONPATH": str(_CORE_ROOT),
                "PYTHONHASHSEED": str(hash_seed),
                "PYTHONDONTWRITEBYTECODE": "1",
            },
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
        self._lines: queue.SimpleQueue[str] = queue.SimpleQueue()
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        assert self._process.stdout is not None  # noqa: S101 - PIPE above
        for line in self._process.stdout:
            self._lines.put(line)
        self._lines.put("")

    def __enter__(self) -> Process:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(self._process.pid, signal.SIGKILL)
        self._process.wait()
        self._reader.join(timeout=5)
        for pipe in (self._process.stdin, self._process.stdout):
            if pipe is not None:
                with suppress(OSError):
                    pipe.close()
        self._home.cleanup()

    def answer(self, limit: float) -> Document:
        """The next line, or ``Silent`` after ``limit`` seconds."""
        try:
            line = self._lines.get(timeout=limit)
        except queue.Empty:
            raise Silent from None
        try:
            document = json.loads(line)
        except ValueError:
            raise Ended from None
        if not isinstance(document, dict):
            raise Ended
        return document

    def ask(self, request: str) -> Document:
        """The answer to one request line."""
        assert self._process.stdin is not None  # noqa: S101 - PIPE above
        try:
            self._process.stdin.write(request + "\n")
            self._process.stdin.flush()
        except OSError:
            raise Ended from None
        return self.answer(ANSWER_LIMIT)
