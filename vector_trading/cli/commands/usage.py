"""``usage summary``: the tokens and the cost of the stored chat turns (Spec 41 section 8.6).

The sums are those of ``services/usage_summary.py``. The command adds ``unknown_turns``: the
answers of the same time whose harness reported no use at all, so a client can say what the sums
leave out. It asks no harness for a limit or a balance.
"""

import contextlib
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

usage_app = typer.Typer(help="Tokens and cost of the chat turns.", no_args_is_help=True)

__all__ = ["add"]

_COLUMNS: list[render.Column] = [
    ("key", "KEY", "l"),
    ("turns", "TURNS", "r"),
    ("input_tokens", "INPUT", "r"),
    ("output_tokens", "OUTPUT", "r"),
    ("cache_tokens", "CACHE", "r"),
    ("cost_usd", "COST USD", "r"),
    ("cost_known", "COST KNOWN", "l"),
]


def _unknown_turns(db_path: Path, since: datetime | None, until: datetime | None) -> int:
    """How many stored answers from ``since`` (included) to ``until`` (excluded) have no usage.

    Only their number is read, never a text or an id.
    """
    if not db_path.is_file():
        return 0
    query = "SELECT COUNT(*) FROM messages WHERE role = 'assistant' AND usage IS NULL"
    bounds: list[str] = []
    for bound, compared in ((since, ">="), (until, "<")):
        if bound is not None:
            query += f" AND julianday(created_at) {compared} julianday(?)"
            bounds.append(bound.isoformat())
    with contextlib.closing(
        sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    ) as conn:
        try:
            return int(conn.execute(query, bounds).fetchone()[0])
        except sqlite3.DatabaseError:
            return 0


def add(app: typer.Typer) -> None:
    app.add_typer(usage_app, name="usage")

    @cmd(usage_app, "summary", "vt.usage.summary.v1", group="usage")
    def summary_cmd(
        env: Env,
        by: Annotated[str, typer.Option("--by", help="One row per harness, model or day.")],
        since: Annotated[
            str | None, typer.Option(help="From this UTC time, such as 2026-01-31T00:00:00Z.")
        ] = None,
        until: Annotated[str | None, typer.Option(help="Before this UTC time.")] = None,
    ) -> Result:
        """Sum the turns, tokens and cost of the stored chats."""
        from vector_trading.services import usage_summary
        from vector_trading.services.chat import get_db_path

        db_path = get_db_path(env.settings.home)
        try:
            first = usage_summary.parse_time(since, "--since") if since else None
            last = usage_summary.parse_time(until, "--until") if until else None
            found = usage_summary.summary(db_path, by, first, last)
        except usage_summary.Invalid as exc:
            message = str(exc).replace("group_by", "--by")
            raise ConfigError(f"{message}.") from None
        unknown = _unknown_turns(db_path, first, last)
        data = {"by": by, "since": since, "until": until, "rows": found["rows"]}
        text = render.table(data["rows"], _COLUMNS)
        return Result(
            "vt.usage.summary.v1",
            {**data, "unknown_turns": unknown},
            "\n".join(part for part in (text, f"turns with unknown use  {unknown}") if part),
        )
