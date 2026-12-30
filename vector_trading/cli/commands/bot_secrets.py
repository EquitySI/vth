"""``bots secrets``: the encrypted secrets a bot's registered commands use (Spec 32 sections 7.9,
10.16).

``set`` stores one value read from standard input (a hidden prompt on a terminal), never from the
command line, and works only on a command the person types on their own terminal: the gateway,
the server, a bot and every program that starts vth are refused with the command to type.
``list`` shows the names, never a value; ``delete`` removes one secret.

This module does not use ``from __future__ import annotations``: Typer reads the real annotation
objects.
"""

import os
import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd

if TYPE_CHECKING:
    from vector_trading.services.bots.secrets import BotSecrets

secrets_app = typer.Typer(
    help="Secrets: encrypted values a bot's commands read or store; set on your own terminal.",
    no_args_is_help=True,
)

__all__ = ["add", "secrets_app"]


def _clock() -> datetime:
    """The current time of the commands (UTC, aware)."""
    return datetime.now(UTC)


def _store(env: Env) -> "BotSecrets":
    """The secret store of the home of this call."""
    from vector_trading.services.bots.authority import actor_name, origin_of
    from vector_trading.services.bots.secrets import BotSecrets

    return BotSecrets(
        env.settings.home,
        _clock,
        env=os.environ,
        actor=actor_name(os.environ),
        origin=origin_of(os.environ),
    )


def _require_bot(env: Env, bot_id: str) -> None:
    """Raise ``BOT_NOT_FOUND``/``BOT_INVALID`` unless the bot exists and is readable."""
    from vector_trading.services.bots.ids import check_bot_id
    from vector_trading.services.bots.model import load_bot
    from vector_trading.services.bots.paths import bots_root

    load_bot(bots_root(env.settings.home) / check_bot_id(bot_id, creating=False))


def _read_value(env: Env, name: str) -> str:
    """The value from standard input, or from a hidden prompt when that is a terminal."""
    if env.call.stdin is None and sys.stdin is not None and sys.stdin.isatty():
        from vector_trading.cli.commands import plugins_cancel

        with plugins_cancel.asking(env):
            value: str = typer.prompt(f"Value of {name}", hide_input=True, err=True)
        return value
    text = env.stdin_text()
    if text.endswith("\r\n"):
        return text[:-2]
    if text.endswith("\n"):
        return text[:-1]
    return text


def add(app: typer.Typer) -> None:
    """Register the ``bots secrets`` group below the ``bots`` commands."""
    app.add_typer(secrets_app, name="secrets")

    @cmd(secrets_app, "set", "vt.bots.secrets.set.v1", group="bots secrets")
    def secrets_set(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        name: Annotated[str, typer.Argument(help="Secret name, such as BROKER_API_KEY.")],
    ) -> Result:
        """Store one secret of a bot from standard input (your own terminal only)."""
        from vector_trading.cli.commands.bot_commands import terminal_refusal, typed_here
        from vector_trading.services.bots.secrets import check_secret_name

        if not typed_here(bot_id, name):
            raise terminal_refusal("bots secrets set", ["bots", "secrets", "set", bot_id, name])
        check_secret_name(name)
        _require_bot(env, bot_id)
        _store(env).set(bot_id, name, _read_value(env, name))
        return Result(
            "vt.bots.secrets.set.v1",
            {"bot_id": bot_id, "name": name, "stored": True},
            f"Stored secret {name} of {bot_id}",
        )

    @cmd(secrets_app, "list", "vt.bots.secrets.list.v1", group="bots secrets")
    def secrets_list(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
    ) -> Result:
        """List the names of a bot's secrets; values are never shown."""
        _require_bot(env, bot_id)
        names = _store(env).names(bot_id)
        text = render.table([{"name": name} for name in names], [("name", "Name", "l")])
        return Result(
            "vt.bots.secrets.list.v1",
            {"bot_id": bot_id, "names": names, "total": len(names)},
            text,
        )

    @cmd(secrets_app, "delete", "vt.bots.secrets.delete.v1", group="bots secrets")
    def secrets_delete(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        name: Annotated[str, typer.Argument(help="Secret name.")],
    ) -> Result:
        """Delete one secret of a bot."""
        deleted = _store(env).delete(bot_id, name)
        text = f"Deleted secret {name} of {bot_id}" if deleted else f"No secret {name} of {bot_id}"
        return Result(
            "vt.bots.secrets.delete.v1",
            {"bot_id": bot_id, "name": name, "deleted": deleted},
            text,
        )
