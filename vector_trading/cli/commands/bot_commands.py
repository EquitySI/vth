"""``bots commands``: the programs a ``command`` schedule of a bot runs (Spec 32 7.8, 10.16).

A command is registered once per bot by the person on their own terminal: ``add`` checks that the
person typed it (``runner._typed_local``), so the gateway (the web and desktop apps), the server,
a bot and every program that starts vth are refused with the command to type. ``list`` shows each
command with whether its pinned files still match; ``remove`` deletes a command no schedule runs.

This module does not use ``from __future__ import annotations``: Typer reads the real annotation
objects.
"""

import os
import shlex
from datetime import UTC, datetime
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.product import PROG

commands_app = typer.Typer(
    help="Commands: programs a bot's command schedules run, registered on your own terminal.",
    no_args_is_help=True,
)

__all__ = ["add", "commands_app", "terminal_refusal"]


def _clock() -> datetime:
    """The current time of the commands (UTC, aware)."""
    return datetime.now(UTC)


def terminal_refusal(path: str, argv: list[str]) -> Exception:
    """The ``BOT_FORBIDDEN`` (reason ``terminal``) of a registration off the person's terminal.

    The message names the command to type; it never holds a secret value (none is in ``argv``).
    """
    from vector_trading.services.bots.errors import BotForbidden

    typed = " ".join(shlex.quote(word) for word in [PROG, *argv])
    return BotForbidden(
        f"'{path}' works only on a command the person types on their own terminal; the "
        f"gateway, the web and desktop apps, the server, bots and the phone cannot run it. "
        f"Type it there: {typed}",
        {"command": path},
        reason="terminal",
    )


def typed_here(*words: str) -> bool:
    """True when a person typed every one of ``words`` on this terminal (#459)."""
    from vector_trading.cli import runner

    return all(runner._typed_local((word,)) for word in words)


def _add_argv(
    bot_id: str,
    name: str,
    *,
    program: str,
    args: list[str],
    cwd: str | None,
    files: list[str],
    timeout_seconds: int | None,
    env_names: list[str],
    secret_env: list[str],
    secret_out: list[str],
    replace: bool,
) -> list[str]:
    """The argv of ``bots commands add`` to type on the terminal."""
    argv = ["bots", "commands", "add", bot_id, name, "--program", program]
    argv.extend(f"--arg={value}" for value in args)
    if cwd is not None:
        argv.extend(["--cwd", cwd])
    for path in files:
        argv.extend(["--file", path])
    if timeout_seconds is not None:
        argv.extend(["--timeout-seconds", str(timeout_seconds)])
    for option, values in (
        ("--env", env_names),
        ("--secret-env", secret_env),
        ("--secret-out", secret_out),
    ):
        for value in values:
            argv.extend([option, value])
    if replace:
        argv.append("--replace")
    return argv


def _with_state(registry: Any, bot_id: str, record: dict[str, Any]) -> dict[str, Any]:
    """A command as clients show it plus ``state`` (``ok`` or ``changed``) and ``problem``."""
    from vector_trading.services.bots.commands import command_info
    from vector_trading.services.bots.errors import CommandChanged

    info = command_info(record)
    info["bot_id"] = bot_id
    try:
        registry.verify(bot_id, record["name"])
    except CommandChanged as exc:
        info["state"] = "changed"
        info["problem"] = str(exc)
    else:
        info["state"] = "ok"
        info["problem"] = None
    return info


def _names_text(values: Any) -> str:
    return ",".join(str(value) for value in values) if values else "-"


def add(app: typer.Typer) -> None:
    """Register the ``bots commands`` group below the ``bots`` commands."""
    app.add_typer(commands_app, name="commands")

    @cmd(commands_app, "add", "vt.bots.commands.add.v1", group="bots commands")
    def commands_add(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        name: Annotated[str, typer.Argument(help="Command name, such as broker-login.")],
        program: Annotated[
            str,
            typer.Option("--program", help="Program to run: an absolute path or a name on PATH."),
        ],
        args: Annotated[
            list[str] | None,
            typer.Option("--arg", help="One argument of the program (repeat it); no secrets."),
        ] = None,
        cwd: Annotated[
            str | None,
            typer.Option("--cwd", help="Working directory (default: the bot's directory)."),
        ] = None,
        files: Annotated[
            list[str] | None,
            typer.Option("--file", help="Another file to pin, such as the script (repeat it)."),
        ] = None,
        timeout_seconds: Annotated[
            int | None,
            typer.Option("--timeout-seconds", help="Run time limit, 1 to 14400 (default 300)."),
        ] = None,
        env_names: Annotated[
            list[str] | None,
            typer.Option("--env", help="An environment variable the program reads (repeat it)."),
        ] = None,
        secret_env: Annotated[
            list[str] | None,
            typer.Option("--secret-env", help="A bot secret put in its environment (repeat it)."),
        ] = None,
        secret_out: Annotated[
            list[str] | None,
            typer.Option("--secret-out", help="A bot secret the program may store (repeat it)."),
        ] = None,
        replace: Annotated[
            bool, typer.Option("--replace", help="Register again and pin the files again.")
        ] = False,
    ) -> Result:
        """Register a program a command schedule of the bot runs (your own terminal only)."""
        from vector_trading.services.bots.authority import actor_name
        from vector_trading.services.bots.commands import (
            DEFAULT_TIMEOUT_SECONDS,
            CommandRegistry,
            command_info,
        )

        arg_list = list(args or [])
        file_list = list(files or [])
        env_list = list(env_names or [])
        secret_env_list = list(secret_env or [])
        secret_out_list = list(secret_out or [])
        argv = _add_argv(
            bot_id,
            name,
            program=program,
            args=arg_list,
            cwd=cwd,
            files=file_list,
            timeout_seconds=timeout_seconds,
            env_names=env_list,
            secret_env=secret_env_list,
            secret_out=secret_out_list,
            replace=replace,
        )
        if not typed_here(bot_id, name):
            raise terminal_refusal("bots commands add", argv)
        registry = CommandRegistry(env.settings.home, _clock, actor=actor_name(os.environ))
        record = registry.register(
            bot_id,
            name,
            program=program,
            args=arg_list,
            cwd=cwd,
            files=file_list,
            timeout_seconds=(
                DEFAULT_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
            ),
            env=env_list,
            secret_env=secret_env_list,
            secret_out=secret_out_list,
            replace=replace,
        )
        data = command_info(record)
        data["bot_id"] = bot_id
        shown = " ".join(shlex.quote(word) for word in [record["program"], *record["args"]])
        return Result(
            "vt.bots.commands.add.v1",
            data,
            f"Registered command {record['name']} of {bot_id}: {shown}",
        )

    @cmd(commands_app, "list", "vt.bots.commands.list.v1", group="bots commands")
    def commands_list(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
    ) -> Result:
        """List the registered commands of a bot and whether their pinned files still match."""
        from vector_trading.services.bots.commands import CommandRegistry

        registry = CommandRegistry(env.settings.home, _clock)
        items = [_with_state(registry, bot_id, record) for record in registry.list(bot_id)]
        rows = [
            {
                "name": item["name"],
                "program": " ".join([item["program"], *item["args"]]),
                "timeout": item["timeout_seconds"],
                "secret_env": _names_text(item["secret_env"]),
                "secret_out": _names_text(item["secret_out"]),
                "state": item["state"],
            }
            for item in items
        ]
        text = render.table(
            rows,
            [
                ("name", "Name", "l"),
                ("program", "Program", "l"),
                ("timeout", "Timeout (s)", "r"),
                ("secret_env", "Secrets in", "l"),
                ("secret_out", "Secrets out", "l"),
                ("state", "Pins", "l"),
            ],
        )
        return Result(
            "vt.bots.commands.list.v1",
            {"bot_id": bot_id, "items": items, "total": len(items)},
            text,
        )

    @cmd(commands_app, "remove", "vt.bots.commands.remove.v1", group="bots commands")
    def commands_remove(
        env: Env,
        bot_id: Annotated[str, typer.Argument(help="Bot id.")],
        name: Annotated[str, typer.Argument(help="Command name.")],
    ) -> Result:
        """Remove a registered command that no schedule of the bot runs."""
        from vector_trading.services.bots.authority import actor_name, origin_of
        from vector_trading.services.bots.commands import CommandRegistry

        registry = CommandRegistry(
            env.settings.home,
            _clock,
            actor=actor_name(os.environ),
            origin=origin_of(os.environ),
        )
        outcome = registry.remove(bot_id, name)
        return Result("vt.bots.commands.remove.v1", outcome, f"Removed command {name} of {bot_id}")
