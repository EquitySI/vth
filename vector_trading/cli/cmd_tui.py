"""CLI command group for launching the terminal user interface (M6)."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Launch the terminal monitor UI.")


@app.callback(invoke_without_command=True)
def tui_cmd() -> None:
    """Launch terminal monitor interface."""
    raise NotImplementedError("tui CLI command is not yet implemented")
