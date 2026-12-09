"""``data sql`` (Spec 27 section 13) and ``data export`` (section 11.7).

Importing this module adds both commands to the ``data`` group.
"""

from pathlib import Path
from typing import Annotated, Any

import typer

from vector_trading.cli import render
from vector_trading.cli.commands import common as c
from vector_trading.cli.commands.data import data_app
from vector_trading.cli.runner import Env, Result, cmd
from vector_trading.errors import ConfigError

__all__: list[str] = []

_NUMBERS = ("INT", "FLOAT", "DOUBLE", "DECIMAL")


def _table(page: dict[str, Any]) -> str:
    """A page of a query as an aligned table; columns may share a name."""
    columns = [
        (str(i), column["name"], "r" if any(n in column["type"] for n in _NUMBERS) else "l")
        for i, column in enumerate(page["columns"])
    ]
    rows = [{str(i): value for i, value in enumerate(row)} for row in page["rows"]]
    footer = f"{len(rows)} rows"
    if page["more"]:
        footer += f", more from --offset {page['offset'] + len(rows)}"
    return render.join(render.table(rows, columns), footer)


@cmd(data_app, "sql", "vt.data.sql.v1", group="data")
def data_sql_command(
    env: Env,
    dataset_id: Annotated[str, typer.Argument(help="The dataset: the table 'data' of the query.")],
    sql: Annotated[str, typer.Argument(help="One SELECT statement, up to 2,000 characters.")],
    offset: Annotated[int, typer.Option(help="Rows to skip.")] = 0,
    limit: Annotated[int, typer.Option(help="Rows of a page, up to 1,000.")] = 100,
) -> Result:
    """Run one read-only SQL query over one dataset."""
    from vector_trading.services import data_settings, data_sql

    notice = data_settings.load(env.settings.data_dir).notice
    if notice:
        env.notice(notice)
    token, gone = env.cancel, env.gone
    page = data_sql.query(
        env.settings,
        dataset_id,
        sql,
        offset=offset,
        limit=limit,
        stopped=lambda: bool(token.cancelled) or (gone is not None and gone()),
    )
    return Result("vt.data.sql.v1", page, _table(page))


@cmd(data_app, "export", "vt.data.export.v1", group="data")
def data_export_command(
    env: Env,
    dataset_id: str,
    to: Annotated[
        str | None,
        typer.Option("--to", help="Folder to write into (on your own terminal only)."),
    ] = None,
    stdout: Annotated[
        bool, typer.Option("--stdout", help="Give the data file on standard output.")
    ] = False,
    base64_output: Annotated[
        bool, typer.Option("--base64", help="Standard output is base64 text (browsers).")
    ] = False,
    fmt: Annotated[
        str | None,
        typer.Option("--format", help="parquet or csv (default: as the dataset is stored)."),
    ] = None,
    force: Annotated[bool, typer.Option(help="Replace files that are already there.")] = False,
) -> Result:
    """Take a dataset out of the home: the data file and, with --to, its sidecar."""
    from vector_trading.services import data_export

    if (to is None) == (not stdout):
        raise ConfigError("give one of --to FOLDER and --stdout --base64.")
    if stdout != base64_output:
        raise ConfigError("--stdout and --base64 go together: standard output carries base64.")
    if to is None:
        if force:
            raise ConfigError("--force goes with --to.")
        out = data_export.as_base64(env.settings, dataset_id, fmt)
        return Result("vt.data.export.v1", out, out["content"])
    c.local_file(to, "--to", "FOLDER", "Use --stdout --base64 instead.")
    out = data_export.to_folder(env.settings, dataset_id, Path(to), fmt, force)
    files = [(f["name"], f"{f['bytes']} bytes") for f in out["files"]]
    head = f"Exported {out['id']} to {to}"
    return Result("vt.data.export.v1", out, render.join(head, render.record(files)))
