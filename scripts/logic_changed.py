#!/usr/bin/env python3
"""Tell whether the branch changed a proved file, and only then run the logic gate (Spec 43 section 4).

    python3 scripts/logic_changed.py           # say it, and stop: exit 0 no, 3 yes, 1 cannot be told
    python3 scripts/logic_changed.py --quick   # no: say so, exit 0. yes: run the quick set of the gate
    python3 scripts/logic_changed.py --full    # the same with the full set

There are two manifests, ``logic.json`` for the Python code and ``crates/vt-core/logic.json`` for the
Rust core, and each one runs only for its own files. A proved file is a manifest, a proof, a logic
test or a file that ``covered`` names; changed means against the merge base with ``origin/main``,
uncommitted files included. When nothing changed no tool is needed. Else the environment variable
``LOGIC_GATE`` names ``logic_gate.py``, and a missing gate or tool fails. Only the standard library is
used.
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
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
MAIN = "logic.json"
# Each manifest with the proved files beside it that its `covered` does not name, from the root.
MANIFESTS = {
    MAIN: ("proofs/**", "tests/logic/**"),
    "crates/vt-core/logic.json": (
        "crates/vt-core/tests/logic_*.rs",
        "vector_trading/extensions/logic/ranges.json",
    ),
}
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


def globs_of(manifest: str, covered: Iterable[str]) -> list[str]:
    """The proved files of a manifest, from the root. ``covered`` is relative to its folder."""
    folder = Path(manifest).parent
    return [manifest, *MANIFESTS[manifest], *((folder / glob).as_posix() for glob in covered)]


class Changed(NamedTuple):
    """A manifest, its proved files that differ, and whether it has proofs beside its tests."""

    manifest: str
    files: list[str]
    proofs: bool


def changed(root: Path) -> tuple[str, list[Changed]]:
    """The commit compared with, and what differs from it for each manifest. A branch that takes a
    file out of ``covered`` changes the manifest, so the gate runs for it too."""
    base = git(root, "merge-base", "HEAD", BASE).strip()
    names = git(root, "diff", "--name-only", "-z", "--no-renames", base).split("\0")
    names += git(root, "ls-files", "-z", "-o", "--exclude-standard").split("\0")
    found = []
    for manifest in MANIFESTS:
        try:
            data = json.loads((root / manifest).read_text(encoding="utf-8"))
            globs = globs_of(manifest, data["covered"])
        except (OSError, ValueError, KeyError) as error:
            reason = f"{type(error).__name__}: {error}"
            raise CannotTell(f"{manifest} cannot be read ({reason})") from None
        files = {name for name in names if any(matches(name, glob) for glob in globs)}
        found.append(Changed(manifest, sorted(files), "lean" in data or "tla" in data))
    return base, found


def missing_tools(gate: str) -> list[str]:
    """What the gate says it lacks, Lean or a checker. Java is no reason to stop here: without it the
    full set itself says which rules it could not show."""
    command = [sys.executable, gate, "setup", "--check"]
    done = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    lines = [line for line in done.stdout.splitlines() if line.startswith("missing: ")]
    if done.returncode not in (0, 2):
        lines.append(f"`logic_gate.py setup --check` failed: {done.stderr.strip()[-300:]}")
    return [line for line in lines if not line.endswith("only `run --full` uses it")]


def some(files: list[str]) -> str:
    return ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")


def run(gate: str, manifest: str, full: bool) -> int:
    """The gate for one manifest. It starts `python3`, which has to be this one, with the project's
    packages, and `cargo`, which rustup installs into a folder that need not be on `PATH`."""
    places = [Path(sys.executable).parent, os.environ.get("PATH", ""), Path.home() / ".cargo/bin"]
    env = {**os.environ, "PATH": os.pathsep.join(str(place) for place in places if str(place))}
    command = [sys.executable, gate, "run", *(["--full"] if full else [])]
    command += [] if manifest == MAIN else ["--manifest", manifest]
    return subprocess.run(command, cwd=ROOT, env=env, check=False).returncode  # noqa: S603


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Run the logic gate when a proved file changed.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--quick", action="store_true", help="run the quick set when one changed")
    group.add_argument("--full", action="store_true", help="run the full set when one changed")
    values = parser.parse_args(argv)
    try:
        base, found = changed(ROOT)
    except CannotTell as error:
        print(
            f"error: cannot tell whether a proved file changed since {BASE}: {error}",
            file=sys.stderr,
        )
        return 1
    due = [each for each in found if each.files]
    if not due:
        print(f"logic: not run, no proved file changed since {base}")
        return 0
    for each in found:
        if each.files:
            print(f"logic: {each.manifest}: changed since {base}: {some(each.files)}")
        else:
            print(f"logic: {each.manifest} not run, none of its proved files changed")
    sys.stdout.flush()
    if not (values.quick or values.full):
        return 3
    gate = os.environ.get("LOGIC_GATE", "").strip()
    if not gate or not Path(gate).is_file():
        names = "; ".join(some(each.files) for each in due)
        print(NO_GATE.format(changed=names), end="", file=sys.stderr)
        return 1
    missing = missing_tools(gate) if any(each.proofs for each in due) else []
    if missing:
        print(
            "error: a proved file changed, and the logic gate lacks a tool:",
            *missing,
            sep="\n  ",
            file=sys.stderr,
        )
        print('Install it once per machine: python3 "$LOGIC_GATE" setup', file=sys.stderr)
        return 1
    statuses = [run(gate, each.manifest, values.full) for each in due]
    # A broken rule (1) says more than one that was not shown (2).
    return 1 if 1 in statuses else next((status for status in statuses if status), 0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
