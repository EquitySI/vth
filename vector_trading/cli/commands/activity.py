"""``activity`` commands: the alerts and what agents did or ask, in one list (Spec 30 §14.14)."""

from datetime import UTC, datetime
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.runner import Env, Result, cmd

activity_app = typer.Typer(
    help="Read what happened: the alerts, and what agents finished, failed or ask.",
    no_args_is_help=True,
)

runner.ERROR_CODES["ActivityNotFound"] = ("ACTIVITY_NOT_FOUND", runner.EXIT_USER)

__all__ = ["add"]

_COLUMNS: list[render.Column] = [
    ("id", "ID", "l"),
    ("at", "TIME", "l"),
    ("kind", "KIND", "l"),
    ("agent_id", "AGENT", "l"),
    ("read", "READ", "l"),
    ("title", "TITLE", "l"),
]


def _events(env: Env) -> Any:
    from vector_trading.services.agent_events import AgentEvents

    return AgentEvents(env.settings.home, env.settings.db_path, lambda: datetime.now(UTC))


def _line(data: dict[str, Any], keys: tuple[str, ...]) -> str:
    return "  ".join(f"{key}  {render.cell(data[key])}" for key in keys)


def add(app: typer.Typer) -> None:
    app.add_typer(activity_app, name="activity")

    @cmd(activity_app, "list", "vt.activity.list.v1", group="activity")
    def list_cmd(
        env: Env,
        unread: Annotated[bool, typer.Option("--unread", help="Only unread items.")] = False,
        limit: Annotated[
            int, typer.Option(help="Items to show, 0 to 200; 0 gives the counts only.")
        ] = 50,
        agent: Annotated[str | None, typer.Option(help="Only what names this agent.")] = None,
    ) -> Result:
        """List alerts and agent events, newest first."""
        data = _events(env).list(unread=unread, limit=limit, agent=agent)
        rows = render.table(data["items"], _COLUMNS) if limit else ""
        counts = _line(data, ("unread", "total"))
        return Result("vt.activity.list.v1", data, "\n".join(b for b in (rows, counts) if b))

    @cmd(activity_app, "read", "vt.activity.read.v1", group="activity")
    def read_cmd(
        env: Env,
        ids: Annotated[
            list[str],
            typer.Argument(help="One id, or an al_ id and an ev_ id: al_12 ev_31.", metavar="ID"),
        ],
        through: Annotated[
            bool, typer.Option("--through", help="Also mark every older unread item of the series.")
        ] = False,
    ) -> Result:
        """Mark an alert or an agent event read."""
        data = _events(env).mark_read(ids, through=through)
        return Result("vt.activity.read.v1", data, _line(data, ("marked", "unread")))
