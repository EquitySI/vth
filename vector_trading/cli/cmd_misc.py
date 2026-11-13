"""CLI command group for miscellaneous commands (version, ta, metrics)."""

import typer

__all__ = ["app"]

app = typer.Typer(help="Version and utility inspect commands.")


@app.command("version")
def version_cmd() -> None:
    """Print package version."""
    raise NotImplementedError("version CLI command is not yet implemented")


@app.command("ta")
def ta_cmd() -> None:
    """List available technical analysis operators."""
    raise NotImplementedError("ta CLI command is not yet implemented")


@app.command("metrics")
def metrics_cmd() -> None:
    """List available performance and risk metrics."""
    raise NotImplementedError("metrics CLI command is not yet implemented")
