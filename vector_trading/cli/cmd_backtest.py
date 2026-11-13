"""CLI command group for backtest execution."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Run strategy backtests.")


@app.callback(invoke_without_command=True)
def backtest_cmd() -> None:
    """Execute a backtest run."""
    raise NotImplementedError("backtest CLI command is not yet implemented")
