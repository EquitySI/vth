"""CLI command group for inspecting and exporting simulation runs."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Manage and inspect stored simulation runs.")


@app.callback(invoke_without_command=True)
def runs_cmd() -> None:
    """List or inspect saved simulation runs."""
    raise NotImplementedError("runs CLI command is not yet implemented")
