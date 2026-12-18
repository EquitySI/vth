"""The lines of pip for the log panel of a click change (Spec 41 section 16, CCR-41-13).

A change job sets a sink for its own thread with :func:`lines_to`; while it is set,
``plugin_manager._run`` runs pip through :func:`run_streamed`, which hands each line of stdout and
stderr to the sink as pip writes it and still returns the whole output, as ``subprocess.run`` does,
for the error text. With no sink (a change typed on a terminal) nothing changes: pip's output is
captured. The sink only keeps lines in memory; nothing is sent anywhere.
"""

from __future__ import annotations

import contextlib
import subprocess
import threading
from collections.abc import Callable, Iterator, Mapping
from contextvars import ContextVar
from pathlib import Path
from typing import IO

__all__ = ["lines_to", "run_streamed", "sink"]

Sink = Callable[[str], None]

_SINK: ContextVar[Sink | None] = ContextVar("vt_plugin_lines", default=None)
#: How long the readers may take to drain after pip ended or was killed.
_DRAIN_SECONDS = 5.0


@contextlib.contextmanager
def lines_to(line: Sink) -> Iterator[None]:
    """Send the lines of every pip process of this thread to ``line`` inside the block."""
    token = _SINK.set(line)
    try:
        yield
    finally:
        _SINK.reset(token)


def sink() -> Sink | None:
    """The sink of this thread, or ``None``."""
    return _SINK.get()


def _read(stream: IO[str], kept: list[str], line: Sink) -> None:
    for text in stream:
        kept.append(text)
        stripped = text.rstrip()
        if stripped:
            line(stripped)


def run_streamed(
    argv: list[str],
    *,
    timeout: float,
    cwd: Path | None,
    env: Mapping[str, str],
    line: Sink,
) -> subprocess.CompletedProcess[str]:
    """``subprocess.run`` with ``capture_output``, but each line also goes to ``line``. A process
    that runs past ``timeout`` is killed and ``TimeoutExpired`` raised."""
    process = subprocess.Popen(  # noqa: S603 (an argv list, never a shell)
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        text=True,
        errors="replace",
        cwd=cwd,
        env=dict(env),
    )
    out: list[str] = []
    err: list[str] = []
    readers = [
        threading.Thread(target=_read, args=(stream, kept, line), daemon=True)
        for stream, kept in ((process.stdout, out), (process.stderr, err))
        if stream is not None
    ]
    for reader in readers:
        reader.start()
    try:
        code = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        raise
    finally:
        for reader in readers:
            reader.join(_DRAIN_SECONDS)
        for stream in (process.stdout, process.stderr):
            if stream is not None:
                with contextlib.suppress(OSError):
                    stream.close()
    return subprocess.CompletedProcess(argv, code, "".join(out), "".join(err))
