"""CLI command group for parameter optimization and sweeps."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Run parameter grid sweeps and optimization.")


@app.callback(invoke_without_command=True)
def optimize_cmd() -> None:
    """Execute a parameter optimization sweep."""
    raise NotImplementedError("optimize CLI command is not yet implemented")
