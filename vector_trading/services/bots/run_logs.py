"""The run logs of command runs (Spec 32 section 8.11).

A command run's standard output and standard error, merged in the order they came, are kept in
``<home>/bots/.schedules/logs/<bot_id>/<run_id>.log`` (mode 0600): a header line, the output
lines, and a footer line with the exit code and the status. The text is written once, when the run
ends, after every secret value the run used or stored was replaced by ``[secret]``; nothing is
written while the child runs, so a value a script prints before it is stored never reaches disk.

The output kept is the last :data:`MAX_LOG_BYTES` of the run; a cut is marked on its own line.
Each bot keeps the logs of its newest :data:`KEEP_LOGS` runs.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterable
from pathlib import Path
from typing import Final

from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.paths import logs_dir, run_log_file, schedules_root

MAX_LOG_BYTES: Final = 1024 * 1024
KEEP_LOGS: Final = 200
SECRET_MARK: Final = "[secret]"  # noqa: S105 - the mark that replaces a value
CUT_MARK: Final = "[earlier output cut]"
MAX_TAIL_LINES: Final = 2_000


def redact_values(text: str, values: Iterable[str]) -> str:
    """Replace every non-empty value in ``text`` with ``[secret]``, longest first."""
    for value in sorted({item for item in values if item}, key=len, reverse=True):
        text = text.replace(value, SECRET_MARK)
    return text


def relative_log(bot_id: str, run_id: str) -> str:
    """The ``log`` field of a run record: the path below ``.schedules``."""
    return f"logs/{bot_id}/{run_id}.log"


def write_log(
    root: Path,
    bot_id: str,
    run_id: str,
    *,
    header: str,
    output: bytes,
    footer: str,
    secrets: Iterable[str] = (),
    cut: bool = False,
) -> str:
    """Write one run log (redacted) and prune the bot's old logs; return its ``log`` field."""
    path = run_log_file(root, bot_id, run_id)
    body = output.decode("utf-8", "replace")
    lines = [header]
    if cut:
        lines.append(CUT_MARK)
    if body:
        lines.append(body.rstrip("\n"))
    lines.append(footer)
    text = redact_values("\n".join(lines) + "\n", secrets)
    for directory in (schedules_root(root), path.parent.parent, path.parent):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                directory.chmod(0o700)
    atomic_write(path, text.encode("utf-8"))
    prune(root, bot_id)
    return relative_log(bot_id, run_id)


def prune(root: Path, bot_id: str, keep: int = KEEP_LOGS) -> int:
    """Remove all but the newest ``keep`` logs of one bot; return how many were removed."""
    directory = logs_dir(root, bot_id)
    try:
        entries = [path for path in directory.iterdir() if path.suffix == ".log"]
    except OSError:
        return 0
    if len(entries) <= keep:
        return 0
    stamped: list[tuple[float, str, Path]] = []
    for path in entries:
        try:
            stamped.append((path.stat().st_mtime, path.name, path))
        except OSError:
            continue
    stamped.sort()
    removed = 0
    for _mtime, _name, path in stamped[: max(0, len(stamped) - keep)]:
        with contextlib.suppress(OSError):
            path.unlink()
            removed += 1
    return removed


def read_log(root: Path, bot_id: str, run_id: str, *, tail: int | None = None) -> list[str] | None:
    """The lines of one run log, or the last ``tail`` of them; ``None`` when there is none."""
    path = run_log_file(root, bot_id, run_id)
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None
    lines = text.splitlines()
    if tail is not None:
        count = max(1, min(int(tail), MAX_TAIL_LINES))
        return lines[-count:]
    return lines


__all__ = [
    "CUT_MARK",
    "KEEP_LOGS",
    "MAX_LOG_BYTES",
    "SECRET_MARK",
    "prune",
    "read_log",
    "redact_values",
    "relative_log",
    "write_log",
]
