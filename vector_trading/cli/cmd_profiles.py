"""CLI command group for listing and validating market profiles."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Manage and validate market profiles.")


@app.callback(invoke_without_command=True)
def profiles_cmd() -> None:
    """List or validate available market profiles."""
    raise NotImplementedError("profiles CLI command is not yet implemented")
