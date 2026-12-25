"""A scripted stand-in for a harness CLI, for the driver tests of Spec 29.

``fake_harness(folder, turns)`` writes a program that plays one turn of ``turns`` for each time it
is started for a turn, the last one again when there are no more, and logs how it was started. A
turn is a list of steps: a dict is printed as one JSON record, a string as the raw line, bytes as
they are, and ``pause``, ``stderr`` and ``leave`` are the other steps. No test that uses it needs
a network, a model, a key or the real program.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path
from typing import Any

__all__ = ["fake_harness", "leave", "pause", "started", "stderr"]

_PROGRAM = """#!{python} -IS
import json, os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
if "--version" in sys.argv[1:]:
    print("1.0.0")
    sys.exit(0)
log = os.path.join(here, "starts.jsonl")
number = len(open(log).readlines()) if os.path.exists(log) else 0
with open(log, "a") as out:
    out.write(json.dumps({{"argv": sys.argv[1:], "pid": os.getpid()}}) + "\\n")
turns = json.load(open(os.path.join(here, "turns.json")))
for kind, value in turns[min(number, len(turns) - 1)] if turns else []:
    if kind == "bytes":
        sys.stdout.buffer.write(value.encode("latin-1"))
        sys.stdout.buffer.flush()
    elif kind == "pause":
        time.sleep(value)
    elif kind == "stderr":
        sys.stderr.write(value + "\\n")
        sys.stderr.flush()
    elif kind == "leave":
        sys.exit(value)
"""


def pause(seconds: float) -> tuple[str, float]:
    """Print nothing for a while, as a CLI that waits does."""
    return ("pause", seconds)


def stderr(text: str) -> tuple[str, str]:
    """One line on standard error."""
    return ("stderr", text)


def leave(code: int) -> tuple[str, int]:
    """End the program with this exit code."""
    return ("leave", code)


def _step(step: Any) -> tuple[str, Any]:
    if isinstance(step, tuple):
        return step
    if isinstance(step, bytes):
        return ("bytes", step.decode("latin-1"))
    line = step if isinstance(step, str) else json.dumps(step)
    return ("bytes", (line + "\n").encode("utf-8").decode("latin-1"))


def fake_harness(folder: Path, *turns: list[Any], name: str = "fake") -> Path:
    """Write the program and the turns it plays; returns its path."""
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / name
    program.write_text(_PROGRAM.format(python=sys.executable), encoding="utf-8")
    program.chmod(program.stat().st_mode | stat.S_IEXEC)
    (folder / "turns.json").write_text(
        json.dumps([[_step(step) for step in turn] for turn in turns]), encoding="utf-8"
    )
    return program


def started(program: Path) -> list[dict[str, Any]]:
    """``{argv, pid}`` of every start of the program, ``--version`` left out."""
    log = program.parent / "starts.jsonl"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
