"""``data cache status``, ``set`` and ``clear`` (Spec 27 section 12.7).

Importing this module adds the ``cache`` group under ``data`` and sends the data cache's
notices to the running command.
"""

import sys
from typing import Annotated, Any

import typer

from vector_trading.cli import render, runner
from vector_trading.cli.commands.data import data_app
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError
from vector_trading.services import data_cache, data_settings

cache_app = typer.Typer(
    help="The data cache: its budget, its entries and emptying it.", no_args_is_help=True
)
data_app.add_typer(cache_app, name="cache")


def _notice(message: str) -> None:
    """A notice of the data cache as ``Env.notice`` shows one. The cache has no ``Env``: it
    works below the command, also in the threads of a run."""
    call = runner._CALL.get()
    event = {"event": "notice", "message": message}
    if call is not None and call.emit is not None:
        call.emit(event)
    elif call is None and "--ndjson" in sys.argv:
        runner._write_line(event)
    elif "--quiet" not in sys.argv:
        typer.echo(message, err=True)


data_cache.set_notice_sink(_notice)


def _mb(size: int) -> str:
    return f"{size / 1_000_000:.1f} MB"


def _status_result(env: Env) -> Result:
    folder = env.settings.data_dir
    data = data_cache.status(folder)
    notice = data_settings.load(folder).notice

    def text() -> str:
        machine = data["machine_bytes"]
        head = render.record(
            [
                ("budget", f"{_mb(data['budget_bytes'])} ({data['budget_from']})"),
                ("machine", "unknown" if machine is None else _mb(machine)),
                ("held", _mb(data["total_bytes"])),
            ]
        )
        processes: list[dict[str, Any]] = [
            {**p, "used": _mb(p["used_bytes"]), "this": "yes" if p["answering"] else ""}
            for p in data["processes"]
        ]
        table = render.table(
            processes,
            [
                ("pid", "Process", "r"),
                ("kind", "Kind", "l"),
                ("this", "This", "l"),
                ("used", "Held", "r"),
                ("hits", "Hits", "r"),
                ("misses", "Misses", "r"),
                ("evictions", "Evicted", "r"),
                ("too_large", "Too large", "r"),
            ],
        )
        entries = [
            {**e, "pid": p["pid"], "size": _mb(e["bytes"])}
            for p in data["processes"]
            for e in p["entries"]
        ]
        if not entries:
            return render.join(head, table, "No dataset is held in memory.")
        held = render.table(
            entries,
            [
                ("pid", "Process", "r"),
                ("dataset", "Dataset", "l"),
                ("symbols", "Symbols", "r"),
                ("rows", "Rows", "r"),
                ("size", "Memory", "r"),
                ("first", "First", "l"),
                ("last", "Last", "l"),
                ("hits", "Hits", "r"),
            ],
        )
        return render.join(head, table, held)

    warnings = [notice] if notice else []
    return Result("vt.data.cache.status.v1", data, text, warnings=warnings)


@cmd(cache_app, "status", "vt.data.cache.status.v1", group="data cache")
def cache_status(env: Env) -> Result:
    """Show what the data cache holds, in this process and the other live ones."""
    return _status_result(env)


@cmd(cache_app, "set", "vt.data.settings.v1", group="data cache")
def cache_set(
    env: Env,
    budget_mb: Annotated[
        int | None,
        typer.Option("--budget-mb", help="Memory for the data cache, 0 to 65536 MB; 0: off."),
    ] = None,
    sql_memory_mb: Annotated[
        int | None,
        typer.Option("--sql-memory-mb", help="Memory for one dataset query, 64 to 4096 MB."),
    ] = None,
    sql_timeout_s: Annotated[
        int | None,
        typer.Option("--sql-timeout-s", help="Seconds one dataset query may take, 1 to 300."),
    ] = None,
) -> Result:
    """Set the memory budget of the data cache and the limits of dataset queries."""
    given = {
        "cache_budget_mb": budget_mb,
        "sql_memory_mb": sql_memory_mb,
        "sql_timeout_s": sql_timeout_s,
    }
    changes = {key: value for key, value in given.items() if value is not None}
    if not changes:
        raise ConfigError("Give --budget-mb, --sql-memory-mb or --sql-timeout-s.")
    folder = env.settings.data_dir
    notice = data_settings.load(folder).notice
    written = data_settings.save(changes, folder)
    data_cache.apply_settings(folder)

    warnings = [notice] if notice else []
    sources = data_settings.load(folder).sources
    warnings += [
        f"{limit.variable} is set and wins over the file."
        for limit in data_settings.LIMITS
        if limit.key in changes and sources[limit.key] == "env"
    ]
    machine = data_cache.machine_bytes()
    if budget_mb is not None and machine is not None and budget_mb * data_cache.MB > machine // 2:
        warnings.append(
            f"--budget-mb {budget_mb} is more than half of this machine's memory "
            f"({machine // data_cache.MB} MB). It is kept."
        )
    rows = [(key, value) for key, value in written.items() if key != "schema"]
    return Result("vt.data.settings.v1", written, render.record(rows), warnings=warnings)


@cmd(cache_app, "clear", "vt.data.cache.status.v1", group="data cache")
def cache_clear(env: Env) -> Result:
    """Empty the data cache of the process that runs this command."""
    data_cache.clear()
    return _status_result(env)
