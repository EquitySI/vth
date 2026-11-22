"""``bots`` commands: named agents that work in their own directory (Spec 31 section 7.3).

The group is registered here; the commands themselves arrive with the package that owns
them. Until then the group has no subcommand.
"""

import typer

bots_app = typer.Typer(
    help="Bots: named agents that work in their own directory.", no_args_is_help=True
)

__all__ = ["add"]


def add(app: typer.Typer) -> None:
    """Register the ``bots`` command group."""
    app.add_typer(bots_app, name="bots")
