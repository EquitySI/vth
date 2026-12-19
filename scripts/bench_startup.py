"""Time the start-up of ``vth`` commands: the median, min and max wall time per command.

Usage: python scripts/bench_startup.py [--runs N] [--root PATH ...] [--home PATH] [COMMAND ...]

Each run is a new interpreter that imports ``vector_trading.cli.main`` and calls ``main()``, as
the ``vth`` script does. ``--root`` names a checkout to time (it goes first on ``PYTHONPATH``);
give it twice to time two checkouts in the same rounds. Commands run round-robin after one
untimed warm-up each, in a temporary home with the repository's ``alphas/`` unless ``--home``
names one. A command that exits with a code other than 0 is reported.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_COMMANDS = (
    "version",
    "runs list",
    "jobs list",
    "alerts list",
    "alphas list",
    "profiles list",
    "data list",
    "connectors list",
)
LAUNCHER = "import sys; sys.argv[0] = 'vth'; from vector_trading.cli.main import main; main()"


def run_once(root: Path, words: list[str], env: dict[str, str], cwd: Path) -> tuple[float, int]:
    started = time.perf_counter()
    done = subprocess.run(  # noqa: S603 - the interpreter and argv of this benchmark
        [sys.executable, "-c", LAUNCHER, *words],
        env={**env, "PYTHONPATH": str(root)},
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    return (time.perf_counter() - started) * 1000.0, done.returncode


def child_env(home: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env["HOME"] = str(home)
    env["VT_HOME"] = str(home)
    return env


def bench(roots: list[Path], commands: list[str], runs: int, home: Path) -> list[str]:
    env = child_env(home)
    cases = [(root, command) for command in commands for root in roots]
    times: dict[tuple[Path, str], list[float]] = {case: [] for case in cases}
    codes: dict[tuple[Path, str], set[int]] = {case: set() for case in cases}
    for root, command in cases:  # warm-up: bytecode and the page cache
        run_once(root, shlex.split(command), env, home)
    for _ in range(runs):
        for case in cases:
            ms, code = run_once(case[0], shlex.split(case[1]), env, home)
            times[case].append(ms)
            codes[case].add(code)
    label = len(roots) > 1
    lines = [f"{'command':<20} {'root' if label else '':<12} median      min      max  exit"]
    for root, command in cases:
        values = times[(root, command)]
        exits = ",".join(str(c) for c in sorted(codes[(root, command)]))
        name = root.name[:12] if label else ""
        lines.append(
            f"{command:<20} {name:<12} {statistics.median(values):6.1f} "
            f"{min(values):8.1f} {max(values):8.1f}  {exits}"
        )
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("commands", nargs="*", default=list(DEFAULT_COMMANDS))
    parser.add_argument("--runs", type=int, default=20, help="timed runs per command")
    parser.add_argument("--root", type=Path, action="append", help="a checkout to time")
    parser.add_argument("--home", type=Path, help="VT_HOME (default: a temporary home)")
    args = parser.parse_args()
    roots = [r.resolve() for r in (args.root or [REPO])]
    with tempfile.TemporaryDirectory(prefix="vth-bench-") as scratch:
        home = args.home
        if home is None:
            home = Path(scratch)
            shutil.copytree(REPO / "alphas", home / "alphas")
        load = os.getloadavg()[0] if hasattr(os, "getloadavg") else float("nan")
        print(f"runs={args.runs} load={load:.1f} python={sys.version.split()[0]} (ms)")
        for line in bench(roots, args.commands, args.runs, home):
            print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
