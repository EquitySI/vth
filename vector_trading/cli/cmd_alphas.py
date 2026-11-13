"""CLI command group for listing and discovering registered alphas."""

import typer

__all__ = ["app"]

app = typer.Typer(help="List and inspect registered alpha strategies.")


@app.callback(invoke_without_command=True)
def alphas_cmd() -> None:
    """List registered alphas and strategy metadata."""
    raise NotImplementedError("alphas CLI command is not yet implemented")
