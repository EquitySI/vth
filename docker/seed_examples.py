#!/usr/bin/env python3
"""Builds the example in the home of the server, once, on the first start of the stack.

It runs the ``vth`` commands a person would run: it downloads a simulated dataset, copies the demo
alphas, backtests each of them, compares one with its risk controls, runs two optimizations and
creates a department with three bots, then writes ``EXAMPLES.md`` in the home. Everything is
generated offline. It never overwrites a file of the home, and a failed step is logged to
``examples.log`` and never stops the rest or the server.

    vth-seed-examples [--force] [--home DIR] [--seed-alphas DIR] [--vth COMMAND]

``VT_EXAMPLES=0`` turns it off. The marker ``.examples-seeded`` makes the start run it only once;
``--force`` runs it again (the same inputs reuse the stored runs).
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

DATASET = "example_sim"
SYMBOLS = "ALPHA,BRAVO,CHARLIE,DELTA,ECHO,FOXTROT,GOLF,HOTEL"
PROFILE = "binance_perp"
DEMOS = ("demo_momentum", "demo_reversion", "demo_trend", "demo_blend")
DEPARTMENT = "research"
BOTS = (
    ("demo-researcher", "Demo researcher", "quant-researcher"),
    ("demo-backtester", "Demo backtester", "backtester"),
    ("demo-risk", "Demo risk officer", "risk-officer"),
)
EXISTS = {"DEPARTMENT_EXISTS", "BOT_EXISTS"}  # a repeat of a step that is already done
MARKER = ".examples-seeded"
LOG = "examples.log"
GUIDE = "EXAMPLES.md"


@dataclass(frozen=True)
class Step:
    label: str
    args: tuple[str, ...]


def steps() -> list[Step]:
    run = ("-d", DATASET, "-p", PROFILE)
    out = [
        Step(
            f"download the simulated dataset {DATASET}",
            ("data", "download", "--id", DATASET, "-s", "synthetic", "-m", "factor-sim",
             "--symbols", SYMBOLS, "--interval", "1d", "--start", "2021-01-01",
             "--end", "2024-12-31"),
        ),
    ]  # fmt: skip
    out += [Step(f"backtest {name}", ("backtest", "-a", name, *run)) for name in DEMOS]
    out += [
        Step("compare demo_trend with its risk controls", ("compare", "-a", "demo_trend", *run)),
        Step(
            "optimize demo_momentum (train and test)",
            ("optimize", "-a", "demo_momentum", *run, "-g", "lookback=[10,20,40,60]"),
        ),
        Step(
            "optimize demo_reversion (walk-forward)",
            ("optimize", "-a", "demo_reversion", *run, "-g", "window=[2,3,5,10]",
             "--walk-forward", "rolling", "--window-bars", "500", "--step-bars", "250"),
        ),
        Step(
            f"create the department {DEPARTMENT}",
            ("departments", "create", DEPARTMENT, "--name", "Research",
             "--description", "Alphas, backtests and optimizations"),
        ),
    ]  # fmt: skip
    for bot_id, name, template in BOTS:
        out.append(
            Step(
                f"create the bot {bot_id} from the template {template}",
                ("bots", "create", bot_id, "--name", name, "--department", DEPARTMENT,
                 "--template", template),
            )
        )  # fmt: skip
    return out


def vth_command(option: str | None) -> list[str]:
    if option:
        return shlex.split(option)
    found = shutil.which("vth")
    if found:
        return [found]
    return [sys.executable, "-c", "from vector_trading.cli.main import main; main()"]


def error_code(stdout: str) -> str:
    try:
        return str(json.loads(stdout).get("error", {}).get("code", ""))
    except (ValueError, AttributeError):
        return ""


def copy_demo_alphas(seed: Path, home: Path) -> list[str]:
    """The demo alphas missing from the home's alphas folder; an existing file stays as it is."""
    target = home / "alphas"
    target.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in DEMOS:
        source, dest = seed / f"{name}.py", target / f"{name}.py"
        if source.is_file() and not dest.exists():
            shutil.copy2(source, dest)
            copied.append(name)
    return copied


def run_step(command: list[str], home: Path, step: Step, log: list[str]) -> bool:
    started = time.monotonic()
    done = subprocess.run(  # noqa: S603 - the command is the vth program and fixed arguments
        [*command, *step.args, "--home", str(home), "--json", "--quiet"],
        capture_output=True,
        text=True,
        check=False,
    )
    seconds = time.monotonic() - started
    if done.returncode == 0:
        log.append(f"ok       {step.label} ({seconds:.1f}s)")
        return True
    code = error_code(done.stdout)
    if code in EXISTS:
        log.append(f"skipped  {step.label}: already there ({code})")
        return True
    tail = (done.stderr.strip() or done.stdout.strip()).splitlines()[-3:]
    log.append(f"FAILED   {step.label} (exit {done.returncode}): {' | '.join(tail)}")
    return False


def guide(home: Path, results: dict[str, bool]) -> str:
    def mark(prefix: str) -> str:
        found = [ok for label, ok in results.items() if label.startswith(prefix)]
        return "" if all(found) else " (this step failed: see examples.log)"

    return f"""# The example

Built on {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by the first start of the stack. Everything in it
is simulated and generated offline: it is **not market data**. Delete it any time.

## What was created

- **Dataset `{DATASET}`**{mark("download")}: 8 symbols, daily bars 2021-01-01 to 2024-12-31, from
  the `factor-sim` market of the `synthetic` source. One shared market factor; every symbol has a
  slow trend and a fast gap that reverts (Spec 27).
- **Alphas** in `alphas/`: `demo_momentum`, `demo_reversion`, `demo_trend`, `demo_blend`. Open them
  in the site (Alphas) to read the code and the parameters.
- **Runs**{mark("backtest")}: one backtest per demo alpha on profile `{PROFILE}`. A comparison of
  `demo_trend` with its risk controls{mark("compare")}. An optimization of `demo_momentum` over
  `lookback` with a train and test split{mark("optimize demo_momentum")}: a short lookback fails and
  a long one earns. A walk-forward optimization of `demo_reversion` over
  `window`{mark("optimize demo_reversion")}. They are on the Runs page.
- **Bots** in the `{DEPARTMENT}` department{mark("create the bot")}: `demo-researcher`,
  `demo-backtester` and `demo-risk`, made from the shipped templates. They have no harness:
  choose one in the bot's settings to chat with them.

## Read it

Open the site: Alphas, Runs, Bots, Data. Or on the command line, inside the container:

```bash
docker exec vth vth runs list
docker exec vth vth alphas show demo_momentum
docker exec vth vth bots list
```

## Run it again

```bash
docker exec vth vth-seed-examples --force     # the same inputs reuse the stored runs
```

`VT_EXAMPLES=0` in the environment of the container turns the first-start example off. A failed step
is written to `examples.log` in this folder.
"""


def seed(home: Path, seed_alphas: Path, command: list[str]) -> int:
    log: list[str] = [f"examples {datetime.now(UTC):%Y-%m-%d %H:%M:%S} UTC"]
    for name in copy_demo_alphas(seed_alphas, home):
        log.append(f"ok       copy the alpha {name}")
    results: dict[str, bool] = {}
    for step in steps():
        results[step.label] = run_step(command, home, step, log)
    (home / GUIDE).write_text(guide(home, results), encoding="utf-8")
    (home / MARKER).write_text(f"{datetime.now(UTC).isoformat()}\n", encoding="utf-8")
    with (home / LOG).open("a", encoding="utf-8") as handle:
        handle.write("\n".join(log) + "\n")
    failed = [label for label, ok in results.items() if not ok]
    done = len(results) - len(failed)
    sys.stdout.write(f"examples: {done} of {len(results)} steps done; see {home / GUIDE}\n")
    for label in failed:
        sys.stderr.write(f"examples: FAILED {label} (see {home / LOG})\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the example in the home of the server.")
    parser.add_argument("--force", action="store_true", help="run again even if it already ran")
    parser.add_argument("--home", default=os.environ.get("VT_HOME", "/vth"), help="the home folder")
    parser.add_argument(
        "--seed-alphas",
        default=os.environ.get("VT_SEED_ALPHAS", "/app/seed-alphas"),
        help="the folder that holds the demo alpha files",
    )
    parser.add_argument("--vth", default=os.environ.get("VT_EXAMPLES_VTH"), help="the vth command")
    args = parser.parse_args(argv)
    if os.environ.get("VT_EXAMPLES", "1").strip() == "0":
        return 0
    home = Path(args.home)
    home.mkdir(parents=True, exist_ok=True)
    if (home / MARKER).exists() and not args.force:
        return 0
    return seed(home, Path(args.seed_alphas), vth_command(args.vth))


if __name__ == "__main__":
    sys.exit(main())
