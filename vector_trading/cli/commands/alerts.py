"""``alerts`` commands: list the alerts the PC recorded and mark them read (Spec 30 §14.7)."""

from datetime import UTC, datetime
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.runner import Env, Result, cmd

alerts_app = typer.Typer(
    help="Read the alerts the PC recorded: runs, paper trading, live accounts.",
    no_args_is_help=True,
)

runner.ERROR_CODES["AlertNotFound"] = ("ALERT_NOT_FOUND", runner.EXIT_USER)

__all__ = ["add"]

_COLUMNS: list[render.Column] = [
    ("id", "ID", "l"),
    ("time", "TIME", "l"),
    ("severity", "SEVERITY", "l"),
    ("kind", "KIND", "l"),
    ("read", "READ", "l"),
    ("subject", "SUBJECT", "l"),
]


def _store(env: Env) -> Any:
    """The alerts of this home. Not ``env.store``: opening it ends every ``running`` run."""
    from vector_trading.services.alerts import AlertStore

    return AlertStore(env.settings.db_path, lambda: datetime.now(UTC))


def _line(data: dict[str, Any], keys: tuple[str, ...]) -> str:
    return "  ".join(f"{key}  {render.cell(data[key])}" for key in keys)


def add(app: typer.Typer) -> None:
    app.add_typer(alerts_app, name="alerts")

    @cmd(alerts_app, "list", "vt.alerts.list.v1", group="alerts")
    def list_cmd(
        env: Env,
        unread: Annotated[bool, typer.Option("--unread", help="Only unread alerts.")] = False,
        limit: Annotated[
            int, typer.Option(help="Alerts to show, 0 to 200; 0 gives the counts only.")
        ] = 50,
        before: Annotated[
            str | None, typer.Option(help="Show the alerts older than this id.")
        ] = None,
    ) -> Result:
        """List alerts, newest first."""
        data = _store(env).list(unread=unread, limit=limit, before=before)
        counts = _line(data, ("unread", "total", "next"))
        rows = render.table(data["items"], _COLUMNS) if limit else ""
        return Result("vt.alerts.list.v1", data, "\n".join(b for b in (rows, counts) if b))

    @cmd(alerts_app, "read", "vt.alerts.read.v1", group="alerts")
    def read_cmd(
        env: Env,
        alert_id: Annotated[str, typer.Argument(help="Alert id, such as al_12.")],
        through: Annotated[
            bool, typer.Option("--through", help="Also mark every older unread alert.")
        ] = False,
    ) -> Result:
        """Mark an alert read."""
        data = _store(env).mark_read(alert_id, through=through)
        return Result("vt.alerts.read.v1", data, _line(data, ("marked", "unread")))
