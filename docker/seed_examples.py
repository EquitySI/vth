#!/usr/bin/env python3
"""Runs ``vth examples generate`` once, on the first start of the stack.

The command makes everything (Spec 18 section 8), offline: the demo alphas, a simulated dataset,
the runs and optimizations, a department with three bots and ``EXAMPLES.md``. It also keeps the
marker ``.examples-seeded`` and the log ``examples.log`` in the home. A failed step is logged and
never stops the rest or the server.

    vth-seed-examples [--force] [--home DIR] [--vth COMMAND]

``VT_EXAMPLES=0`` turns it off. The marker makes the start run it only once; ``--force`` runs it
again (the same inputs reuse the stored runs).
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

MARKER = ".examples-seeded"
LOG = "examples.log"
GUIDE = "EXAMPLES.md"


def vth_command(option: str | None) -> list[str]:
    if option:
        return shlex.split(option)
    found = shutil.which("vth")
    if found:
        return [found]
    return [sys.executable, "-c", "from vector_trading.cli.main import main; main()"]


def answer(stdout: str) -> dict[str, object]:
    try:
        envelope = json.loads(stdout)
    except ValueError:
        return {}
    return envelope if isinstance(envelope, dict) else {}


def not_started(home: Path, done: subprocess.CompletedProcess[str]) -> int:
    """The command could not run: say why on stderr and in the log; the next start tries again."""
    error = answer(done.stdout).get("error")
    if isinstance(error, dict):
        why = f"{error.get('code')}: {error.get('message')}"
    else:
        tail = (done.stderr.strip() or done.stdout.strip()).splitlines()[-3:]
        why = " | ".join(tail)
    line = f"FAILED   vth examples generate (exit {done.returncode}): {why}"
    sys.stderr.write(f"examples: {line}\n")
    with (home / LOG).open("a", encoding="utf-8") as handle:
        handle.write(f"examples {datetime.now(UTC):%Y-%m-%d %H:%M:%S} UTC\n{line}\n")
    return 1


def seed(home: Path, command: list[str], force: bool) -> int:
    args = ["examples", "generate", "--home", str(home), "--json", "--quiet"]
    if force:
        args.append("--force")
    done = subprocess.run(  # noqa: S603 - the command is the vth program and fixed arguments
        [*command, *args], capture_output=True, text=True, check=False
    )
    data = answer(done.stdout).get("data")
    if done.returncode != 0 or not isinstance(data, dict):
        return not_started(home, done)
    if data["already"]:
        return 0
    total = len(data["steps"])
    sys.stdout.write(f"examples: {data['done']} of {total} steps done; see {home / GUIDE}\n")
    for step in data["steps"]:
        if step["state"] == "failed":
            sys.stderr.write(f"examples: FAILED {step['label']} (see {home / LOG})\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the example in the home of the server.")
    parser.add_argument("--force", action="store_true", help="run again even if it already ran")
    parser.add_argument("--home", default=os.environ.get("VT_HOME", "/vth"), help="the home folder")
    parser.add_argument("--vth", default=os.environ.get("VT_EXAMPLES_VTH"), help="the vth command")
    args = parser.parse_args(argv)
    if os.environ.get("VT_EXAMPLES", "1").strip() == "0":
        return 0
    home = Path(args.home)
    home.mkdir(parents=True, exist_ok=True)
    if (home / MARKER).exists() and not args.force:
        return 0
    return seed(home, vth_command(args.vth), args.force)


if __name__ == "__main__":
    sys.exit(main())
