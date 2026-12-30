"""``alphas duplicate``, ``alphas archive`` and ``alphas unarchive`` (Spec 28 section 4.2): a copy
of an alpha's file under a new name, and its file moved to ``alphas/.archive/`` and back
(``services/library.py``).

This module does not use ``from __future__ import annotations``: Typer reads the real
annotation objects.
"""

from typing import Annotated

import typer

from vector_trading.cli.runner import Env, Result, cmd

__all__ = ["add"]

_NAME = Annotated[str, typer.Argument(help="The alpha.")]


def add(alphas_app: typer.Typer) -> None:
    @cmd(alphas_app, "duplicate", "vt.alphas.duplicate.v1", group="alphas")
    def alphas_duplicate(
        env: Env,
        name: _NAME,
        to: Annotated[str, typer.Option("--to", help="The name of the copy.")],
    ) -> Result:
        """Copy an alpha under a new name (the copy is registered as that name)."""
        from vector_trading.services import library

        data = library.duplicate(env.settings, name, to, env.actor)
        error = f" It does not import: {data['import_error']}" if data["import_error"] else ""
        return Result(
            "vt.alphas.duplicate.v1", data, f"Copied {name} to {to} ({data['file']}).{error}"
        )

    @cmd(alphas_app, "archive", "vt.alphas.archive.v1", group="alphas")
    def alphas_archive(env: Env, name: _NAME) -> Result:
        """Archive an alpha: it leaves the lists; its runs and kept sources stay."""
        from vector_trading.services import library

        data = library.archive(env.settings, name)
        return Result("vt.alphas.archive.v1", data, f"Archived {name} ({data['file']})")

    @cmd(alphas_app, "unarchive", "vt.alphas.unarchive.v1", group="alphas")
    def alphas_unarchive(env: Env, name: _NAME) -> Result:
        """Bring an archived alpha back to the lists."""
        from vector_trading.services import library

        data = library.unarchive(env.settings, name)
        return Result("vt.alphas.unarchive.v1", data, f"Unarchived {name} ({data['file']})")
