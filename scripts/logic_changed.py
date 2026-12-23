#!/usr/bin/env python3
"""Tell whether the branch changed a proved file, and only then run the logic gate (Spec 43 section 4).

    python3 scripts/logic_changed.py           # say it, and stop: exit 0 no, 3 yes, 1 cannot be told
    python3 scripts/logic_changed.py --quick   # no: say so, exit 0. yes: run the quick set of the gate
    python3 scripts/logic_changed.py --full    # the same with the full set

A proved file is the manifest ``logic.json``, a proof, a logic test or a file its ``covered`` names;
changed means against the merge base with ``origin/main``, uncommitted files included. When nothing
changed no tool is needed. Else the environment variable ``LOGIC_GATE`` names ``logic_gate.py``, and a
missing gate or tool fails. Only the standard library is used.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "logic.json"
ALWAYS = (MANIFEST, "proofs/**", "tests/logic/**")
BASE = "origin/main"
SOURCE = "https://github.com/kimnt93/swe-skills"
TESTED = "1b163771d9d0903e85860123438af613049c46b8"
NO_GATE = f"""\
error: a proved file changed, so the logic gate has to run, and LOGIC_GATE does not name it.
  {{changed}}
Get it once per machine (tested with commit {TESTED}):
  git clone {SOURCE} && cd swe-skills && git checkout {TESTED} && make build
  export LOGIC_GATE="$PWD/dist/swe/skills/logic-proof/scripts/logic_gate.py"
  python3 "$LOGIC_GATE" setup    # Lean and the other checkers, 3.4 GB
"""


class CannotTell(Exception):
    """There is nothing to compare with."""


def git(root: Path, *arguments: str) -> str:
    executable = shutil.which("git")
    if executable is None:
        raise CannotTell("git is not installed")
    done = subprocess.run(  # noqa: S603 - argv is built here
        [executable, "-C", str(root), *arguments], capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise CannotTell(done.stderr.strip() or f"git {arguments[0]} failed")
    return done.stdout


def matches(name: str, glob: str) -> bool:
    """``*`` stays in one folder, ``**`` is any depth, as in the gate."""
    parts = re.split(r"(\*\*/|\*\*|\*)", glob)
    words = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
    return (
        re.fullmatch("".join(words.get(part, re.escape(part)) for part in parts), name) is not None
    )


def proved(names: Iterable[str], covered: Iterable[str]) -> list[str]:
    """Those of ``names`` that are proved files."""
    globs = (*ALWAYS, *covered)
    return sorted({name for name in names if any(matches(name, glob) for glob in globs)})


def changed(root: Path) -> tuple[str, list[str]]:
    """The commit compared with, and the proved files that differ from it. A branch that takes a file
    out of ``covered`` changes the manifest, so the gate runs for it too."""
    base = git(root, "merge-base", "HEAD", BASE).strip()
    names = git(root, "diff", "--name-only", "-z", "--no-renames", base).split("\0")
    names += git(root, "ls-files", "-z", "-o", "--exclude-standard").split("\0")
    try:
        covered = json.loads((root / MANIFEST).read_text(encoding="utf-8"))["covered"]
    except (OSError, ValueError, KeyError) as error:
        raise CannotTell(f"{MANIFEST} cannot be read ({type(error).__name__}: {error})") from None
    return base, proved(names, covered)


def missing_tools(gate: str) -> list[str]:
    """What the gate says it lacks, Lean or a checker. Java is no reason to stop here: without it the
    full set itself says which rules it could not show."""
    command = [sys.executable, gate, "setup", "--check"]
    done = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    lines = [line for line in done.stdout.splitlines() if line.startswith("missing: ")]
    if done.returncode not in (0, 2):
        lines.append(f"`logic_gate.py setup --check` failed: {done.stderr.strip()[-300:]}")
    return [line for line in lines if not line.endswith("only `run --full` uses it")]


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Run the logic gate when a proved file changed.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--quick", action="store_true", help="run the quick set when one changed")
    group.add_argument("--full", action="store_true", help="run the full set when one changed")
    values = parser.parse_args(argv)
    try:
        base, files = changed(ROOT)
    except CannotTell as error:
        print(
            f"error: cannot tell whether a proved file changed since {BASE}: {error}",
            file=sys.stderr,
        )
        return 1
    if not files:
        print(f"logic: not run, no proved file changed since {base}")
        return 0
    some = ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
    print(f"logic: changed since {base}: {some}", flush=True)
    if not (values.quick or values.full):
        return 3
    gate = os.environ.get("LOGIC_GATE", "").strip()
    if not gate or not Path(gate).is_file():
        print(NO_GATE.format(changed=some), end="", file=sys.stderr)
        return 1
    missing = missing_tools(gate)
    if missing:
        print(
            "error: a proved file changed, and the logic gate lacks a tool:",
            *missing,
            sep="\n  ",
            file=sys.stderr,
        )
        print('Install it once per machine: python3 "$LOGIC_GATE" setup', file=sys.stderr)
        return 1
    # The gate starts `python3`: it has to be this one, which has the project's packages.
    path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}"
    command = [sys.executable, gate, "run", *(["--full"] if values.full else [])]
    done = subprocess.run(command, cwd=ROOT, env={**os.environ, "PATH": path}, check=False)  # noqa: S603
    return done.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
