"""CLI command group for dataset management and downloading."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Manage and download bar panel datasets.")


@app.callback(invoke_without_command=True)
def data_cmd() -> None:
    """Manage or fetch market data panels."""
    raise NotImplementedError("data CLI command is not yet implemented")
