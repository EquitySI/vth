"""CLI command group for strategy causality checks and lookback tests."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Check alpha strategies for causality violations.")


@app.callback(invoke_without_command=True)
def check_cmd() -> None:
    """Run prefix test and lookback measurement on an alpha."""
    raise NotImplementedError("check CLI command is not yet implemented")
