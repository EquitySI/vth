"""Read-only SQL over one dataset (Spec 27 section 13).

:func:`query` (a dataset file) and :func:`query_store` (the stored bars of one venue) run in the
caller's process, which never imports DuckDB. They start a fresh interpreter, :func:`child_main`,
that lowers its own data limit, opens a locked in-memory database over the one dataset and runs the
text there. DuckDB's own ``memory_limit`` does not bound its string and list functions, so the
operating system's limit is the bound; it is known to hold on Linux only, and ``data sql`` is
refused elsewhere.
"""

from __future__ import annotations

import json
import math
import os
import re
import select
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import IO, Any

from vector_trading.errors import CancelledError, ConfigError, DataError, InternalError
from vector_trading.services import data as data_service
from vector_trading.services import data_settings
from vector_trading.services.settings import Settings

__all__ = [
    "FROZEN_SWITCH",
    "MAX_CHARS",
    "MAX_ROWS",
    "SqlError",
    "child_main",
    "query",
    "query_store",
]

#: How the packaged app, which has no ``python -c``, is asked to be the child.
FROZEN_SWITCH = "--vt-sql-child"
#: The longest query text, in characters.
MAX_CHARS = 2000
#: The most rows of one page.
MAX_ROWS = 1000
#: A text cell is cut to this many characters.
MAX_CELL = 1000
#: The most a child may write back, in bytes.
MAX_OUTPUT = 32 << 20
#: What the child may use beside DuckDB's own limit, in MB: Python, the result and the buffers.
HEADROOM_MB = 256
#: The longest a child may take to start and lower its limit, in seconds.
START_TIMEOUT = 60.0
#: Queries that run at once in one process; a third waits.
SLOTS = threading.BoundedSemaphore(2)

_POLL = 0.05
_READY = b"ready\n"
_OUT_OF_MEMORY = 3
_ENV = ("LANG", "LC_ALL", "LC_CTYPE", "TMPDIR")
_CHILD_CODE = (
    "import json, sys\n"
    "sys.path[:] = json.loads(sys.stdin.buffer.readline())\n"
    "from vector_trading.services.data_sql import child_main\n"
    "child_main()\n"
)
_MESSAGES = {
    "not_select": "Only one SELECT statement can run here.",
    "forbidden": "This query reaches outside the dataset. Only the table data can be read.",
    "timeout": "The query ran longer than {timeout_s} s. Narrow it, or raise the limit in the "
    "data settings.",
    "memory": "The query needed more than {memory_mb} MB. Narrow it, or raise the limit in the "
    "data settings.",
    "too_long": "The query is longer than 2,000 characters.",
    "unsupported": "SQL is not available on this system yet.",
}


class SqlError(ConfigError):  # type: ignore[misc]
    """A query that was refused or stopped; ``details.reason`` says why."""

    def __init__(
        self,
        reason: str,
        dataset: str,
        message: str | None = None,
        *,
        timeout_s: int = 0,
        memory_mb: int = 0,
    ) -> None:
        text = message or _MESSAGES[reason].format(timeout_s=timeout_s, memory_mb=memory_mb)
        super().__init__(text)
        self.details = {"reason": reason, "dataset": dataset}


# ---- the caller's side ------------------------------------------------------------------------


def query(
    settings: Settings,
    dataset_id: str,
    sql: str,
    *,
    offset: int = 0,
    limit: int = 100,
    stopped: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """One page of ``sql`` over the dataset file ``dataset_id`` (``vt.data.sql.v1``)."""
    _check_text(dataset_id, sql, offset, limit)
    try:
        path = data_service._path(settings, dataset_id)
    except DataError:
        # The lookup's own message names the data folder.
        raise DataError(f"dataset '{dataset_id}' was not found.") from None
    data = {"folder": str(path.parent.resolve()), "file": path.name}
    return _run(settings, dataset_id, sql, offset, limit, stopped, data)


def query_store(
    settings: Settings,
    source: str,
    market: str,
    interval: str,
    sql: str,
    *,
    offset: int = 0,
    limit: int = 100,
    stopped: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """The same over the stored bars of one source, market and bar size (``1m`` or ``1d``)."""
    from vector_trading.services import ohlcv

    name = f"{source}/{market}/{interval}"
    _check_text(name, sql, offset, limit)
    if interval not in ("1m", "1d"):
        raise ConfigError(f"the store holds 1m and 1d bars, not '{interval}'.")
    ohlcv.store_for(settings)
    folder = (settings.data_dir / ohlcv.STORE / interval).resolve()
    if not any(folder.glob("*.parquet")):
        raise DataError(f"the store holds no {interval} bars.")
    data = {"folder": str(folder), "source": source, "market": market}
    return _run(settings, name, sql, offset, limit, stopped, data)


def _check_text(dataset: str, sql: str, offset: int, limit: int) -> None:
    """Everything that is refused before the dataset is looked up or a child starts."""
    if not sys.platform.startswith("linux"):
        raise SqlError("unsupported", dataset)
    if len(sql) > MAX_CHARS:
        raise SqlError("too_long", dataset)
    try:
        sql.encode()
    except UnicodeEncodeError:
        raise SqlError("syntax", dataset, "The query is not valid text.") from None
    if not 1 <= limit <= MAX_ROWS:
        raise ConfigError(f"--limit must be 1 to {MAX_ROWS}, got {limit}.")
    if not 0 <= offset < 2**62:
        raise ConfigError(f"--offset must be 0 or more, got {offset}.")


def _command() -> tuple[list[str], bytes]:
    """How the child starts, and what it reads before its request."""
    if getattr(sys, "frozen", False):
        return [sys.executable, FROZEN_SWITCH], b""
    # ``-I`` drops ``PYTHONPATH`` and the current directory: the child gets the same folders.
    path = [os.path.abspath(entry) if entry else os.getcwd() for entry in sys.path]
    return [sys.executable, "-I", "-c", _CHILD_CODE], json.dumps(path).encode() + b"\n"


def _run(
    settings: Settings,
    dataset: str,
    sql: str,
    offset: int,
    limit: int,
    stopped: Callable[[], bool] | None,
    data: dict[str, str],
) -> dict[str, Any]:
    limits = data_settings.load(settings.data_dir)
    memory_mb, timeout_s = limits.sql_memory_mb, limits.sql_timeout_s
    request = {
        "sql": sql,
        "offset": offset,
        "limit": limit,
        "memory_mb": memory_mb,
        "timeout_s": timeout_s,
        "data": data,
    }
    stop = stopped or (lambda: False)
    while not SLOTS.acquire(timeout=_POLL):
        if stop():
            raise CancelledError("the query was cancelled.")
    try:
        reply = _child(request, stop)
    finally:
        SLOTS.release()
    if "error" in reply:
        reason = reply["error"]
        if reason == "data":
            raise DataError(f"dataset '{dataset}' cannot be read. Check that its file is valid.")
        raise SqlError(
            reason, dataset, reply.get("message"), timeout_s=timeout_s, memory_mb=memory_mb
        )
    return {
        "dataset": dataset,
        "sql": sql,
        "columns": reply["columns"],
        "rows": reply["rows"],
        "offset": offset,
        "limit": limit,
        "more": reply["more"],
        "elapsed_ms": reply["elapsed_ms"],
        "truncated_cells": reply["truncated_cells"],
        "limits": {"timeout_s": timeout_s, "memory_mb": memory_mb, "max_rows": MAX_ROWS},
    }


def _child(request: dict[str, Any], stopped: Callable[[], bool]) -> dict[str, Any]:
    """Run ``request`` in a new child and give its reply; the child is gone on return."""
    command, preamble = _command()
    child = subprocess.Popen(  # noqa: S603 (our own argument list, no shell)
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={name: os.environ[name] for name in _ENV if name in os.environ},
        cwd="/",
        start_new_session=True,
    )
    try:
        if child.stdin is None or child.stdout is None:
            raise InternalError("the SQL process has no pipes.")
        try:
            child.stdin.write(preamble + json.dumps(request).encode() + b"\n")
            child.stdin.close()
        except BrokenPipeError:
            pass  # it ended already; its exit code says why
        return _watch(child, child.stdout, request["timeout_s"], stopped)
    finally:
        child.kill()
        child.wait()
        if child.stdout is not None:
            child.stdout.close()


def _watch(
    child: subprocess.Popen[bytes], stdout: IO[bytes], timeout_s: int, stopped: Callable[[], bool]
) -> dict[str, Any]:
    """Read the child's output until it ends, stopping it on the timer, Cancel or the cap."""
    output = select.poll()  # select() fails past 1024 open files, which a server can have
    output.register(stdout, select.POLLIN)
    out = bytearray()
    ready = False
    deadline = time.monotonic() + START_TIMEOUT
    while True:
        if stopped():
            raise CancelledError("the query was cancelled.")
        if time.monotonic() > deadline:
            if ready:
                return {"error": "timeout"}
            raise InternalError("the SQL process did not start.")
        if not output.poll(_POLL * 1000):
            continue
        chunk = os.read(stdout.fileno(), 1 << 16)
        if not chunk:
            break
        out += chunk
        if not ready and out.startswith(_READY):
            ready = True
            deadline = time.monotonic() + timeout_s
        if len(out) > MAX_OUTPUT:
            return {"error": "memory"}
    code = child.wait()
    if code < 0 or code == _OUT_OF_MEMORY:
        return {"error": "memory"}
    if code != 0 or not ready:
        raise InternalError(f"the SQL process failed (exit {code}).")
    reply: dict[str, Any] = json.loads(out[len(_READY) :])
    return reply


# ---- the child --------------------------------------------------------------------------------


def child_main() -> None:
    """The child: read one request from stdin, bound this process, run the query, write the
    reply to stdout.

    The reply goes through a copy of the stdout pipe made first, and the child's own stdout is
    then pointed at nothing: whatever DuckDB or a library prints there (a progress bar, for one)
    can never mix with the reply.
    """
    try:
        reply_fd = os.dup(1)
        quiet = os.open(os.devnull, os.O_WRONLY)
        os.dup2(quiet, 1)
        os.close(quiet)
        request = json.loads(sys.stdin.buffer.readline())
        import duckdb

        con = _connect(duckdb, request["memory_mb"])
        # DuckDB's threads and their stacks are in the process now: the limit is set above them
        _limit_memory((request["memory_mb"] + HEADROOM_MB) << 20)
        os.write(reply_fd, _READY)
        signal.alarm(request["timeout_s"] + 30)  # ends a child whose parent died
        reply = _answer(duckdb, con, request)
        payload = memoryview(json.dumps(reply, allow_nan=False).encode())
        while payload:
            payload = payload[os.write(reply_fd, payload) :]
    except MemoryError:
        os._exit(_OUT_OF_MEMORY)
    except BaseException:
        os._exit(1)
    os._exit(0)  # nothing left to flush, and DuckDB's threads need no teardown


def _limit_memory(extra: int) -> None:
    """Let this process's data grow by ``extra`` bytes and no more, and check that the limit is
    set: without it no query runs."""
    if sys.platform == "win32":
        raise RuntimeError("no data limit on this system")
    import resource

    with open("/proc/self/status", encoding="ascii") as status:
        used = next(int(line.split()[1]) * 1024 for line in status if line.startswith("VmData:"))
    wanted = used + extra
    hard = resource.getrlimit(resource.RLIMIT_DATA)[1]
    if hard != resource.RLIM_INFINITY:
        wanted = min(wanted, hard)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_DATA, (wanted, wanted))
    if resource.getrlimit(resource.RLIMIT_DATA) != (wanted, wanted):
        raise RuntimeError("the data limit was not set")


def _answer(duckdb: Any, con: Any, request: dict[str, Any]) -> dict[str, Any]:
    """The reply to ``request``: the page, or ``{"error": reason}``."""
    try:
        _open_box(con, request["data"])
    except (duckdb.OutOfMemoryException, MemoryError):
        return {"error": "memory"}
    except (duckdb.Error, OSError, ValueError):
        return {"error": "data"}
    try:
        return _page(duckdb, con, request)
    except (duckdb.OutOfMemoryException, MemoryError):
        return {"error": "memory"}
    except duckdb.Error as exc:
        return _refusal(duckdb, exc, request["data"])


def _shown_paths(data: dict[str, str]) -> list[tuple[str, str]]:
    """What a message shows for the paths of the dataset: names without a folder."""
    shown = [(data["folder"] + os.sep, "")]
    if "opened" in data:
        folder = os.path.dirname(data["real"]) + os.sep
        shown += [(folder, ""), (data["opened"], data["file"])]
    return shown


def _refusal(duckdb: Any, exc: BaseException, data: dict[str, str]) -> dict[str, Any]:
    """The reason of an error DuckDB raised for the query's text."""
    text = str(exc)
    if "Expected a single SELECT statement" in text:
        return {"error": "not_select"}
    if (
        isinstance(exc, duckdb.PermissionException)
        or "configuration has been locked" in text
        or (isinstance(exc, duckdb.CatalogException) and "extension" in text)
    ):
        return {"error": "forbidden"}
    # a query can put its own dataset's path into a message
    first = (text.splitlines() or [""])[0]
    for path, shown in _shown_paths(data):
        first = first.replace(path, shown)
    return {"error": "syntax", "message": first[:500]}


def _quoted(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _connect(duckdb: Any, memory_mb: int) -> Any:
    """A new database in memory (Spec 27 section 13.2, step 1)."""
    con = duckdb.connect(
        ":memory:",
        config={
            "threads": 2,
            "memory_limit": f"{memory_mb}MiB",
            "max_temp_directory_size": "0B",
            "temp_directory": "",
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            "python_enable_replacements": False,
            "allow_persistent_secrets": False,
            "allow_community_extensions": False,
        },
    )
    con.execute("SET TimeZone = 'UTC'")
    con.execute("SET enable_progress_bar = false")
    con.execute("SELECT 1").fetchall()  # starts its threads
    return con


def _open_box(con: Any, data: dict[str, str]) -> None:
    """Make the one dataset the table ``data``, then shut every way out (steps 2 and 3)."""
    # Paths are relative to the dataset's folder, so no character of the home is read as a
    # pattern.
    os.chdir(data["folder"])
    if "file" in data:
        _view_of_file(con, data)
    else:
        _table_of_venue(con, data["source"], data["market"])
    con.execute("SET enable_external_access = false")
    con.execute("SET lock_configuration = true")


def _view_of_file(con: Any, data: dict[str, str]) -> None:
    """The view ``data`` of the dataset's file. DuckDB opens a path for the columns and again for
    the rows, and a live feed or a download may replace the file in between. So this process opens
    the file once, for as long as it lives, and DuckDB gets the path Linux gives an open file.

    DuckDB compares ``allowed_paths`` with the real path of what it opens. That is the dataset's,
    and Linux adds `` (deleted)`` to it once the file was replaced."""
    opened = f"/proc/self/fd/{os.open(data['file'], os.O_RDONLY)}"
    gone = " (deleted)"
    real = os.readlink(opened).removesuffix(gone)
    data.update(opened=opened, real=real)
    allowed = ", ".join(_quoted(path) for path in (opened, real, real + gone))
    con.execute(f"SET allowed_paths = [{allowed}]")
    if data["file"].endswith(".parquet"):
        read = f"read_parquet({_quoted(opened)}, hive_partitioning = false)"
    else:
        with open(opened, "rb") as handle:
            header = handle.readline(1 << 16).decode("utf-8-sig", "replace")
        options = "header = true, sample_size = -1, hive_partitioning = false"
        if "symbol" in (column.strip().strip('"') for column in header.split(",")):
            options += ", types = {'symbol': 'VARCHAR'}"
        read = f"read_csv({_quoted(opened)}, {options})"
    shape = con.sql(f"SELECT * FROM {read}")  # noqa: S608 (the path is quoted; it is a dataset's)
    kinds = dict(zip(shape.columns, (str(kind) for kind in shape.types), strict=True))
    if not set(data_service.REQUIRED) <= set(kinds):
        raise ValueError("not a dataset")
    replace = ""
    if kinds["datetime"].startswith("TIMESTAMP"):
        replace = ' REPLACE (CAST("datetime" AS TIMESTAMPTZ) AS "datetime")'
    con.execute(f"CREATE VIEW data AS SELECT *{replace} FROM {read}")  # noqa: S608 (as above)


def _table_of_venue(con: Any, source: str, market: str) -> None:
    """Copy one venue's bars into the table ``data``; no path stays allowed."""
    con.execute(
        'CREATE TABLE data AS SELECT CAST("datetime" AS TIMESTAMPTZ) AS "datetime", '
        "instrument AS symbol, open, high, low, close, volume "
        "FROM read_parquet('*.parquet', hive_partitioning = false) "
        "WHERE source = ? AND market = ? ORDER BY symbol, datetime",
        [source, market],
    )


def _page(duckdb: Any, con: Any, request: dict[str, Any]) -> dict[str, Any]:
    offset, limit = request["offset"], request["limit"]
    started = time.monotonic()
    statements = con.extract_statements(request["sql"])
    if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
        return {"error": "not_select"}
    result = con.sql(statements[0])
    names = list(result.columns)
    kinds = [str(kind) for kind in result.types]
    shown = ", ".join(_projection(i, kind) for i, kind in enumerate(kinds, start=1))
    # Fetched once: every call on a relation runs the query again.
    fetched = result.project(shown).limit(limit + 1, offset).fetchall()
    cut = 0
    rows = []
    for record in fetched[:limit]:
        row = []
        for value in record:
            if isinstance(value, str) and len(value) > MAX_CELL:
                value, cut = value[:MAX_CELL], cut + 1
            elif isinstance(value, float) and not math.isfinite(value):
                value = None
            row.append(value)
        rows.append(row)
    return {
        "columns": [{"name": n, "type": k} for n, k in zip(names, kinds, strict=True)],
        "rows": rows,
        "more": len(fetched) > limit,
        "elapsed_ms": round((time.monotonic() - started) * 1000),
        "truncated_cells": cut,
    }


_PLAIN = re.compile(r"^(BOOLEAN|U?(TINYINT|SMALLINT|INTEGER|BIGINT|HUGEINT)|FLOAT|DOUBLE)$")
#: ``2024-01-01 05:00:00+00`` as ``2024-01-01T05:00:00Z``.
_TIME_PARTS = r"'^(\d+-\d\d-\d\d) (\d\d:\d\d:\d\d(\.\d+)?)(\+00)?$'"


def _projection(position: int, kind: str) -> str:
    """Column ``position`` as a JSON value. By position, because names may repeat."""
    column = f"#{position}"
    if _PLAIN.match(kind):
        return column
    if kind.startswith("DECIMAL"):
        return f"CAST({column} AS DOUBLE)"
    if kind.startswith("TIMESTAMP") and not kind.endswith("]"):
        return rf"regexp_replace(CAST({column} AS VARCHAR), {_TIME_PARTS}, '\1T\2Z')"
    # One character more than is shown, to tell that a cell was cut.
    return f"left(CAST({column} AS VARCHAR), {MAX_CELL + 1})"
