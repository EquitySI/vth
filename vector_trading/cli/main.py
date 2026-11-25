"""``pbt``: the command line of VectorTrading and the only interface of the core.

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

app = typer.Typer(
    name="pbt",
    help="VectorTrading: backtest alphas, manage data and run paper trading.",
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
        app()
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


if __name__ == "__main__":
    main()
