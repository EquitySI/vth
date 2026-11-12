"""CLI command group for paper trading execution (M5)."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Run paper trading execution loops.")


@app.callback(invoke_without_command=True)
def paper_cmd() -> None:
    """Start real-time paper trading engine."""
    raise NotImplementedError("paper CLI command is not yet implemented")
