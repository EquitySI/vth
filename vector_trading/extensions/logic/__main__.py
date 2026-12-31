"""``python -m vector_trading.extensions.logic``: exit 0 every rule holds, 1 a rule is broken, 2 a
rule is not proved or the arguments are wrong (Spec 43 section 5.4)."""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from vector_trading.extensions.logic import connector, execution, harness, profile
from vector_trading.extensions.logic.report import Report

__all__ = ["main"]

#: The kinds of package that have rules.
KINDS: dict[str, Callable[..., Report]] = {
    "connector": connector.check,
    "execution": execution.check,
    "harness": harness.check,
    "profile": profile.check,
}
CASES = 1_000


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m vector_trading.extensions.logic")
    parser.add_argument("--type", required=True, choices=sorted(KINDS), help="the kind of package")
    parser.add_argument("--entry", required=True, type=Path, help="the package's folder")
    parser.add_argument("--static", action="store_true", help="run no code: nothing is proved")
    parser.add_argument(
        "--cases", type=_positive, help=f"parents, or submits, to ask about (default {CASES})"
    )
    parser.add_argument("--seed", type=int, help="repeat an earlier run (default: a fresh one)")
    values = parser.parse_args(argv)
    count = values.cases or max(CASES, int(os.environ.get("LOGIC_CASES", CASES)))
    seed = secrets.randbelow(2**31) if values.seed is None else values.seed
    report = KINDS[values.type](values.entry, count=count, seed=seed, static=values.static)
    sys.stdout.write(report.text())
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())
