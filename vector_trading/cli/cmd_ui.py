"""CLI command group for launching the web user interface (M4)."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Launch the Web UI dashboard.")


@app.callback(invoke_without_command=True)
def ui_cmd() -> None:
    """Start the web interface development or production server."""
    raise NotImplementedError("ui CLI command is not yet implemented")
