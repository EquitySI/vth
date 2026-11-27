"""``vth``: the command line of Vector Trading Harness and the only interface of the core.

Text is the default output; ``--json`` prints one envelope and ``--ndjson`` prints events
(Spec 28). This module builds the command tree and imports nothing heavy: the compiled engine
and the services load when a command runs.
"""

import sys
from typing import Any

import typer

from vector_trading.cli import runner
from vector_trading.cli.commands import (
    alphas,
    backtests,
    bots,
    chat,
    connectors,
    core,
    data,
    departments,
    export,
    live,
    paper,
    profiles,
    remote,
    runs,
    schedule_runs,
    schedules,
    serve,
)
from vector_trading.cli.commands import exec as exec_
from vector_trading.product import ALIAS_UNTIL, LEGACY_PROG, PRODUCT, PROG

app = typer.Typer(
    name=PROG,
    help=f"{PRODUCT}: backtest alphas, manage data and run paper trading.",
    no_args_is_help=True,
    add_completion=False,
)

core.add(app)
backtests.add(app)
alphas.add(app)
profiles.add(app)
runs.add(app)
data.add(app)
serve.add(app)
paper.add(app)
chat.add(app)
remote.add(app)
bots.add(app)
schedules.add(bots.bots_app)
schedule_runs.add(schedules.schedules_app)
departments.add(app)
connectors.add(app)
live.add(app)
exec_.add(app)
export.add(app)


def root_command() -> Any:
    """The command object of the whole tree (the gateway runs commands through it)."""
    return typer.main.get_command(app)


def main() -> None:
    """Console entry point: install the cancel handlers, then run."""
    import os
    import signal
    import time

    from vector_trading.services.bots import guard

    # Names and messages are not always ASCII (Vietnamese symbols); the default console encoding
    # on Windows would fail on them.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    def on_signal(signum: int, _frame: object) -> None:
        runner.cancel_current()
        if signum == signal.SIGINT and getattr(on_signal, "hit", False):
            raise SystemExit(runner.EXIT_CANCELLED)
        on_signal.hit = True  # type: ignore[attr-defined]

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    argv = sys.argv[1:]
    started_at = time.perf_counter()
    guard.enforce(argv, os.environ)
    exit_code = 0
    try:
        app(prog_name=PROG)
    except SystemExit as exc:
        if exc.code is None:
            exit_code = 0
        elif isinstance(exc.code, int):
            exit_code = exc.code
        else:
            exit_code = 1
        raise
    except BaseException:
        exit_code = 1
        raise
    finally:
        guard.record_command(argv, os.environ, exit_code, started_at)


def legacy_main() -> None:
    """The old command name: one notice on a terminal, then :func:`main` (Spec 36 section 3.1)."""
    args = sys.argv[1:]
    if sys.stderr.isatty() and "--json" not in args and "--ndjson" not in args:
        notice = f"{LEGACY_PROG} is now {PROG}; the {LEGACY_PROG} command stops working in"
        typer.echo(f"{notice} {ALIAS_UNTIL}.", err=True)
    main()


if __name__ == "__main__":
    main()
