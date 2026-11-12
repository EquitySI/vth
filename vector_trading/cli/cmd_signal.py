"""CLI command group for one-shot signal generation (M5)."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Compute single-bar target weights and signals.")


@app.callback(invoke_without_command=True)
def signal_cmd() -> None:
    """Emit current position target weights without simulating execution."""
    raise NotImplementedError("signal CLI command is not yet implemented")
