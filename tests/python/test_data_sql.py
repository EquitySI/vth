"""``data sql``: one read-only query over one dataset (Spec 27 section 13).

The box is checked from outside: every way out of the one dataset is tried against the pinned
DuckDB. A test that can grow in memory runs its query below a hard data limit of its own, so a
broken bound cannot take the machine with it.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.errors import CancelledError, ConfigError, DataError
from vector_trading.services import data_sql, ohlcv
from vector_trading.services.settings import Settings

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="data sql is Linux only")

PACKAGE = Path(data_sql.__file__).resolve().parents[1]
START = datetime(2026, 1, 1, 0, 1, tzinfo=UTC)
#: Rows of another dataset and of another venue: no answer and no message may hold them.
FOREIGN = "FOREIGNSYM"
#: The hard data limit of the process that runs a query that can grow.
OUTER_CAP = 2 << 30
SLOW = "SELECT sum(sin(a.range + b.range)) FROM range(1000000) a, range(1000000) b"


def _bars(symbols: tuple[str, ...] = ("AAA", "BBB"), bars: int = 5, price: float = 100.0) -> Any:
    rows = [
        {
            "datetime": START + timedelta(minutes=i),
            "symbol": symbol,
            "open": price + i,
            "high": price + i + 1,
            "low": price + i - 1,
            "close": price + i,
            "volume": 1000.0,
        }
        for symbol in symbols
        for i in range(bars)
    ]
    return pl.DataFrame(rows)


def _settings(home: Path) -> Settings:
    for name in ("data", "alphas", "profiles"):
        (home / name).mkdir(parents=True, exist_ok=True)
    return Settings(
        home=home, data_dir=home / "data", alphas_dir=home / "alphas",
        profiles_dir=home / "profiles", db_path=home / "data" / "vt.sqlite", max_jobs=1, max_upload_mb=500,
    ).ensure()  # fmt: skip


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.delenv("VT_SQL_TIMEOUT_S", raising=False)
    monkeypatch.delenv("VT_SQL_MEMORY_MB", raising=False)
    found = _settings(tmp_path / "home")
    _bars().write_parquet(found.data_dir / "bars.parquet")
    _bars().write_csv(found.data_dir / "text.csv")
    _bars((FOREIGN,)).write_parquet(found.data_dir / "other.parquet")
    _bars((FOREIGN,)).write_csv(found.data_dir / "othercsv.csv")
    (tmp_path / "outside.txt").write_text(FOREIGN)
    return found


def _rows(settings: Settings, sql: str, dataset: str = "bars", **options: Any) -> list[list[Any]]:
    rows: list[list[Any]] = data_sql.query(settings, dataset, sql, **options)["rows"]
    return rows


def _reason(settings: Settings, sql: str, dataset: str = "bars") -> str:
    with pytest.raises(data_sql.SqlError) as raised:
        data_sql.query(settings, dataset, sql)
    message = str(raised.value)
    assert str(settings.home) not in message and FOREIGN not in message
    assert raised.value.details["dataset"] == dataset
    return str(raised.value.details["reason"])


# ---- the answer ------------------------------------------------------------------------------


@linux
@pytest.mark.parametrize("dataset", ["bars", "text"])
def test_a_page_has_the_envelope_of_the_spec(settings: Settings, dataset: str) -> None:
    page = data_sql.query(
        settings, dataset, "SELECT datetime, symbol, close FROM data ORDER BY 2, 1", limit=2
    )
    assert page["columns"] == [
        {"name": "datetime", "type": "TIMESTAMP WITH TIME ZONE"},
        {"name": "symbol", "type": "VARCHAR"},
        {"name": "close", "type": "DOUBLE"},
    ]
    assert page["rows"] == [
        ["2026-01-01T00:01:00Z", "AAA", 100.0],
        ["2026-01-01T00:02:00Z", "AAA", 101.0],
    ]
    assert page["more"] is True and page["offset"] == 0 and page["limit"] == 2
    assert page["dataset"] == dataset and page["truncated_cells"] == 0
    assert page["elapsed_ms"] >= 0
    assert page["limits"] == {"timeout_s": 10, "memory_mb": 256, "max_rows": 1000}


@linux
def test_offset_pages_and_the_last_page_says_so(settings: Settings) -> None:
    sql = "SELECT close FROM data WHERE symbol = 'AAA' ORDER BY datetime"
    page = data_sql.query(settings, "bars", sql, offset=4, limit=2)
    assert page["rows"] == [[104.0]] and page["more"] is False
    empty = data_sql.query(settings, "bars", "SELECT * FROM data WHERE symbol = 'no'")
    assert empty["rows"] == [] and len(empty["columns"]) == 7 and empty["more"] is False


@linux
@pytest.mark.parametrize(
    "sql",
    [
        "WITH a AS (SELECT * FROM data) SELECT count(*) FROM a",
        "DESCRIBE data",
        "SUMMARIZE data",
        "FROM data",
        "SELECT count(*) FROM data -- ; DROP VIEW data",
        "SELECT '; DROP VIEW data', count(*) FROM data /* ; ATTACH 'x' */",
        "SELECT count(*) FROM data;",
    ],
)
def test_one_select_in_any_form_runs(settings: Settings, sql: str) -> None:
    assert _rows(settings, sql)


@linux
def test_values_become_json_values_and_long_cells_are_cut(settings: Settings) -> None:
    page = data_sql.query(
        settings,
        "bars",
        "SELECT 'nan'::DOUBLE AS a, 'inf'::FLOAT AS a, 1.50::DECIMAL(5,2), NULL, true, "
        "170141183460469231731687303715884105727::HUGEINT, DATE '2026-01-02', [1, 2], "
        "repeat('x', 1001), repeat('y', 1000), TIMESTAMP '2026-01-02 03:04:05.5'",
    )
    row = page["rows"][0]
    assert row[:6] == [None, None, 1.5, None, True, 170141183460469231731687303715884105727]
    assert row[6:8] == ["2026-01-02", "[1, 2]"]
    assert row[8] == "x" * 1000 and row[9] == "y" * 1000 and page["truncated_cells"] == 1
    assert row[10] == "2026-01-02T03:04:05.5Z"
    assert [column["name"] for column in page["columns"]][:2] == ["a", "a"]


@linux
def test_a_dataset_under_a_folder_with_pattern_characters_is_read(tmp_path: Path) -> None:
    settings = _settings(tmp_path / "it's [a] *?{home}")
    _bars().write_parquet(settings.data_dir / "bars.parquet")
    assert _rows(settings, "SELECT count(*) FROM data") == [[10]]


# ---- the box ---------------------------------------------------------------------------------

#: Ways to reach something else; ``{data}`` and ``{outside}`` are the data folder and a file.
FORBIDDEN = [
    "SELECT * FROM read_parquet('{data}/other.parquet')",
    "SELECT * FROM read_parquet('other.parquet')",
    "SELECT * FROM read_parquet('./other.parquet')",
    "SELECT * FROM read_parquet('*.parquet')",
    "SELECT * FROM read_parquet(['bars.parquet', 'other.parquet'])",
    "SELECT * FROM read_parquet('bars.parquet/../other.parquet')",
    "SELECT * FROM '{data}/other.parquet'",
    'SELECT * FROM "other.parquet"',
    "SELECT * FROM 'othercsv.csv'",
    "SELECT * FROM read_csv('othercsv.csv')",
    "SELECT * FROM read_csv_auto('{outside}')",
    "SELECT * FROM read_text('{outside}')",
    "SELECT * FROM read_blob('{outside}')",
    "SELECT * FROM read_json('{outside}')",
    "SELECT * FROM read_text('/proc/self/environ')",
    "SELECT * FROM read_text('/etc/passwd')",
    "SELECT * FROM glob('*')",
    "SELECT * FROM parquet_schema('other.parquet')",
    "SELECT * FROM parquet_metadata('other.parquet')",
    "SELECT * FROM sniff_csv('othercsv.csv')",
    "SELECT * FROM read_parquet('https://example.invalid/x.parquet')",
    "SELECT * FROM query_table('other.parquet')",
    "SELECT * FROM query('SELECT * FROM read_text(''{outside}'')')",
    "SELECT * FROM duckdb_extensions()",
]


@linux
@pytest.mark.parametrize("sql", FORBIDDEN)
def test_nothing_outside_the_dataset_can_be_read(settings: Settings, sql: str) -> None:
    sql = sql.format(data=settings.data_dir, outside=settings.home.parent / "outside.txt")
    assert _reason(settings, sql) == "forbidden"
    assert _reason(settings, sql, "text") == "forbidden"


NOT_SELECT = [
    "ATTACH 'x.db'",
    "COPY data TO 'out.csv'",
    "COPY (SELECT 1) TO 'bars.parquet'",
    "EXPORT DATABASE 'out'",
    "INSTALL httpfs",
    "LOAD httpfs",
    "FORCE INSTALL httpfs",
    "SET enable_external_access = true",
    "SET memory_limit = '100GB'",
    "RESET lock_configuration",
    "SET VARIABLE x = 1",
    "PRAGMA enable_logging",
    "CALL enable_logging()",
    "EXPLAIN SELECT 1",
    "CREATE TABLE t (a INT)",
    "CREATE VIEW v AS SELECT 1",
    "DROP VIEW data",
    "INSERT INTO data SELECT * FROM data",
    "UPDATE data SET close = 0",
    "DELETE FROM data",
    "PIVOT data ON symbol USING sum(close)",
    "SELECT 1; SELECT 2",
    "SELECT 1; DROP VIEW data",
    "SELECT 1; SET lock_configuration = false",
    "-- only a comment",
    "",
    "SELECT * FROM query('DROP VIEW data')",
]


@linux
@pytest.mark.parametrize("sql", NOT_SELECT)
def test_only_one_select_runs(settings: Settings, sql: str) -> None:
    before = sorted(p.name for p in settings.data_dir.iterdir())
    assert _reason(settings, sql) == "not_select"
    after = sorted(p.name for p in settings.data_dir.iterdir() if p.name in before)
    assert after == before
    assert not (settings.data_dir / "out.csv").exists()


@linux
@pytest.mark.parametrize(
    "sql", ["SELEC 1", "SELECT * FROM nowhere", "SELECT getenv('HOME')", "SELECT nothing FROM data"]
)
def test_a_text_duckdb_cannot_run_is_syntax(settings: Settings, sql: str) -> None:
    assert _reason(settings, sql) == "syntax"


@linux
def test_an_error_message_never_names_the_data_folder(settings: Settings) -> None:
    sql = "SELECT CAST(current_setting('allowed_paths')[1] AS INTEGER)"
    assert _reason(settings, sql) == "syntax"


@linux
def test_the_query_sees_no_variable_of_the_environment(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_CONNECTORS_KEY", FOREIGN)
    monkeypatch.setenv("HOME", str(settings.home))
    seen = _rows(settings, "SELECT name, value FROM duckdb_settings()", limit=1000)
    assert FOREIGN not in json.dumps(seen)
    command, _ = data_sql._command()
    assert command[1] == "-I"


def test_only_data_sql_imports_duckdb() -> None:
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
            if isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            if any(name.split(".")[0] == "duckdb" for name in names):
                found.append(path.relative_to(PACKAGE).as_posix())
    assert found == ["services/data_sql.py"]


@linux
def test_the_caller_never_loads_duckdb(settings: Settings) -> None:
    probe = (
        "import sys\n"
        "from vector_trading.cli.main import main\n"
        f"sys.argv = ['vth', 'data', 'sql', 'bars', 'SELECT 1', '--home', {str(settings.home)!r}]\n"
        "try:\n"
        "    main()\n"
        "except SystemExit as stop:\n"
        "    assert not stop.code, stop.code\n"
        "assert 'duckdb' not in sys.modules\n"
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    done = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, env=env, timeout=120
    )
    assert done.returncode == 0, done.stdout + done.stderr


@linux
def test_the_packaged_app_starts_the_child_by_its_switch(settings: Settings) -> None:
    request = {
        "sql": "SELECT count(*) FROM data", "offset": 0, "limit": 1, "memory_mb": 64,
        "timeout_s": 10, "data": {"folder": str(settings.data_dir), "file": "bars.parquet"},
    }  # fmt: skip
    code = "from vector_trading.cli.main import main; main()"
    done = subprocess.run(
        [sys.executable, "-c", code, data_sql.FROZEN_SWITCH],
        input=json.dumps(request) + "\n", capture_output=True, text=True, timeout=120,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("ready\n")
    assert json.loads(done.stdout.removeprefix("ready\n"))["rows"] == [[10]]


# ---- what is refused before a child starts ---------------------------------------------------


@pytest.fixture
def no_child(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a child was started")

    monkeypatch.setattr(subprocess, "Popen", refuse)


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_other_systems_are_refused_before_any_child(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, no_child: None, platform: str
) -> None:
    monkeypatch.setattr(data_sql.sys, "platform", platform)
    with pytest.raises(data_sql.SqlError) as raised:
        data_sql.query(settings, "bars", "SELECT 1")
    assert raised.value.details == {"reason": "unsupported", "dataset": "bars"}
    assert str(raised.value) == "SQL is not available on this system yet."


@linux
def test_a_long_text_is_refused_before_any_child(settings: Settings, no_child: None) -> None:
    sql = "SELECT 1 --" + "x" * 1990
    assert len(sql) == 2001
    assert _reason(settings, sql) == "too_long"
    assert _reason(settings, sql, "no_such_dataset") == "too_long"


@linux
@pytest.mark.parametrize("options", [{"limit": 0}, {"limit": 1001}, {"offset": -1}])
def test_a_bad_page_is_refused(settings: Settings, no_child: None, options: dict[str, int]) -> None:
    with pytest.raises(ConfigError):
        data_sql.query(settings, "bars", "SELECT 1", **options)


@linux
@pytest.mark.parametrize("dataset", ["nothing", "../outside", "/etc/passwd"])
def test_a_missing_dataset_names_no_path_of_the_home(
    settings: Settings, no_child: None, dataset: str
) -> None:
    with pytest.raises((DataError, ConfigError)) as raised:
        data_sql.query(settings, dataset, "SELECT 1")
    assert str(settings.home) not in str(raised.value)


@linux
def test_a_file_that_is_no_dataset_is_not_read(settings: Settings) -> None:
    (settings.data_dir / "link.csv").symlink_to(settings.home.parent / "outside.txt")
    (settings.data_dir / "broken.parquet").write_bytes(b"junk")
    for dataset in ("link", "broken"):
        with pytest.raises(DataError) as raised:
            data_sql.query(settings, dataset, "SELECT * FROM data")
        assert FOREIGN not in str(raised.value) and str(settings.home) not in str(raised.value)


# ---- the timer, Cancel, the slots and what is left behind ------------------------------------


def _children() -> list[int]:
    """The processes this one has started and not yet collected."""
    mine = []
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                fields = (entry / "stat").read_text().rpartition(")")[2].split()
            except OSError:
                continue
            if int(fields[1]) == os.getpid():
                mine.append(int(entry.name))
    return mine


def _free_slots() -> int:
    held = 0
    while data_sql.SLOTS.acquire(blocking=False):
        held += 1
    for _ in range(held):
        data_sql.SLOTS.release()
    return held


def _tree(*roots: Path) -> set[str]:
    return {str(p) for root in roots for p in root.rglob("*")}


@linux
def test_the_timer_stops_a_query(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VT_SQL_TIMEOUT_S", "1")
    before = _children()
    started = time.monotonic()
    assert _reason(settings, SLOW) == "timeout"
    assert time.monotonic() - started < 30
    assert _children() == before and _free_slots() == 2


@linux
def test_cancel_stops_a_query(settings: Settings) -> None:
    before = _children()
    stop = threading.Event()
    timer = threading.Timer(1.0, stop.set)
    timer.start()
    with pytest.raises(CancelledError):
        data_sql.query(settings, "bars", SLOW, stopped=stop.is_set)
    timer.cancel()
    assert _children() == before and _free_slots() == 2


@linux
def test_a_query_leaves_no_file(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temporary = tmp_path / "tmp"
    temporary.mkdir()
    monkeypatch.setenv("TMPDIR", str(temporary))
    monkeypatch.setattr(tempfile, "tempdir", str(temporary))
    data_sql.query(settings, "bars", "SELECT 1")  # what a first use of the home writes
    before = _tree(settings.home, temporary)
    _rows(settings, "SELECT * FROM data ORDER BY close")
    _reason(settings, "SELECT * FROM read_text('x')")
    assert _tree(settings.home, temporary) == before


@linux
def test_a_third_query_waits_while_two_run(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_SQL_TIMEOUT_S", "60")
    stop = threading.Event()
    outcomes: list[str] = []

    def run() -> None:
        try:
            data_sql.query(settings, "bars", SLOW, stopped=stop.is_set)
        except CancelledError:
            outcomes.append("cancelled")

    slow = [threading.Thread(target=run) for _ in range(2)]
    for thread in slow:
        thread.start()
    third = threading.Thread(target=lambda: outcomes.append(str(_rows(settings, "SELECT 7"))))
    try:
        deadline = time.monotonic() + 30
        while _free_slots() and time.monotonic() < deadline:
            time.sleep(0.01)
        third.start()
        third.join(2.0)
        assert third.is_alive() and not outcomes
    finally:
        stop.set()
        for thread in (*slow, third):
            if thread.ident:
                thread.join(60)
    assert sorted(outcomes) == ["[[7]]", "cancelled", "cancelled"]
    assert _free_slots() == 2


@linux
def test_a_waiting_query_can_be_cancelled(settings: Settings) -> None:
    data_sql.SLOTS.acquire()
    data_sql.SLOTS.acquire()
    try:
        with pytest.raises(CancelledError):
            data_sql.query(settings, "bars", "SELECT 1", stopped=lambda: True)
    finally:
        data_sql.SLOTS.release()
        data_sql.SLOTS.release()


# ---- memory ----------------------------------------------------------------------------------

# Runs the queries of argv[2] below a hard data limit that the SQL child inherits, then says what
# each gave and the largest resident size any child reached.
CAPPED = """\
import json, resource, sys
cap = int(sys.argv[1])
resource.setrlimit(resource.RLIMIT_DATA, (cap, cap))
from pathlib import Path
from vector_trading.services import data_sql
from vector_trading.services.settings import load_settings
settings = load_settings({"VT_HOME": sys.argv[3]}).ensure()
outcomes = []
for sql in json.loads(sys.argv[2]):
    try:
        data_sql.query(settings, "bars", sql)
        outcomes.append("ran")
    except data_sql.SqlError as exc:
        outcomes.append(exc.details["reason"])
peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024
print(json.dumps({"outcomes": outcomes, "peak": peak}))
"""

#: Shapes that DuckDB's own ``memory_limit`` stops, and shapes that it does not: each would
#: take 0.5 to 1.5 GB if nothing stopped it.
HUNGRY = [
    "SELECT length(repeat('x', 600000000))",
    "SELECT length(replace(repeat('x', 50000000), 'x', repeat('y', 40)))",
    "SELECT length(repeat(symbol, 30000000)) FROM data",
    "SELECT len(range(100000000))",
    "SELECT len(list(range)) FROM range(100000000)",
]


def _capped(settings: Settings, queries: list[str]) -> dict[str, Any]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env["VT_SQL_MEMORY_MB"] = "64"
    done = subprocess.run(
        [sys.executable, "-c", CAPPED, str(OUTER_CAP), json.dumps(queries), str(settings.home)],
        capture_output=True, text=True, env=env, timeout=600,
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    out: dict[str, Any] = json.loads(done.stdout)
    return out


@linux
def test_the_memory_limit_stops_a_query(settings: Settings) -> None:
    out = _capped(settings, HUNGRY)
    assert out["outcomes"] == ["memory"] * len(HUNGRY)
    # 64 MB for the query, 256 MB beside it, and Python with DuckDB loaded
    assert out["peak"] < 600 << 20


@linux
def test_an_answer_over_the_output_cap_is_memory(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(data_sql, "MAX_OUTPUT", 1000)
    before = _children()
    assert _reason(settings, "SELECT repeat('x', 900) FROM range(10)") == "memory"
    assert _children() == before and _free_slots() == 2


@linux
def test_a_huge_answer_is_one_page(settings: Settings) -> None:
    page = data_sql.query(settings, "bars", "SELECT range FROM range(1000000000000)", limit=1000)
    assert len(page["rows"]) == 1000 and page["more"] is True


@linux
def test_no_query_runs_without_the_limit() -> None:
    probe = (
        "import resource\n"
        "from vector_trading.services import data_sql\n"
        "resource.setrlimit = lambda *a: None\n"
        "try:\n"
        "    data_sql._limit_memory(1 << 30)\n"
        "except RuntimeError:\n"
        "    raise SystemExit(0)\n"
        "raise SystemExit(1)\n"
    )
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, timeout=120)
    assert done.returncode == 0, done.stderr


#: What DuckDB writes to the child's stdout while its progress bar is on, as it did in a full
#: check on a loaded machine.
_PROGRESS_BAR = (
    "\r 88% ▕█████████████████████████████████▍    ▏ (<1 second remaining)     \r100% ▕███▏"
)
#: A child that prints the progress bar as its query starts, then goes on as the real child.
_BAR_CHILD_CODE = (
    "import json, os, sys\n"
    "sys.path[:] = json.loads(sys.stdin.buffer.readline())\n"
    "from vector_trading.services import data_sql\n"
    "answer = data_sql._answer\n"
    "def noisy(duckdb, con, request):\n"
    f"    os.write(1, {_PROGRESS_BAR!r}.encode())\n"
    "    return answer(duckdb, con, request)\n"
    "data_sql._answer = noisy\n"
    "data_sql.child_main()\n"
)


@linux
def test_a_progress_bar_on_the_child_stdout_is_no_part_of_the_reply(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    ohlcv.ingest(settings, _bars(), source="here", market="spot", interval="1m")
    sql = "SELECT * FROM data ORDER BY symbol, datetime"
    quiet_file = data_sql.query(settings, "bars", sql)
    quiet_store = data_sql.query_store(settings, "here", "spot", "1m", sql)
    monkeypatch.setattr(data_sql, "_CHILD_CODE", _BAR_CHILD_CODE)

    filed = data_sql.query(settings, "bars", sql)
    stored = data_sql.query_store(settings, "here", "spot", "1m", sql)

    assert filed["rows"] == quiet_file["rows"] and filed["columns"] == quiet_file["columns"]
    assert stored["rows"] == quiet_store["rows"] and stored["columns"] == quiet_store["columns"]


# ---- a store dataset -------------------------------------------------------------------------


@linux
def test_a_store_box_holds_only_its_venue_and_matches_the_file(settings: Settings) -> None:
    ohlcv.ingest(settings, _bars(), source="here", market="spot", interval="1m")
    ohlcv.ingest(settings, _bars((FOREIGN,)), source="there", market="spot", interval="1m")
    ohlcv.ingest(settings, _bars((FOREIGN,)), source="here", market="swap", interval="1m")
    sql = "SELECT * FROM data ORDER BY symbol, datetime"
    stored = data_sql.query_store(settings, "here", "spot", "1m", sql)
    filed = data_sql.query(settings, "bars", sql)
    assert stored["rows"] == filed["rows"] and stored["columns"] == filed["columns"]
    assert FOREIGN not in json.dumps(stored)


@linux
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM read_parquet('*.parquet')",
        "SELECT * FROM read_parquet('2026-01.parquet')",
        "SELECT * FROM glob('*')",
        "SELECT current_setting('allowed_paths'), * FROM read_text('2026-01.parquet')",
    ],
)
def test_a_store_box_allows_no_path(settings: Settings, sql: str) -> None:
    ohlcv.ingest(settings, _bars((FOREIGN,)), source="there", market="spot", interval="1m")
    with pytest.raises(data_sql.SqlError) as raised:
        data_sql.query_store(settings, "there", "spot", "1m", sql)
    assert raised.value.details["reason"] == "forbidden"


# ---- the command -----------------------------------------------------------------------------


def _gateway(settings: Settings, *argv: str) -> dict[str, Any]:
    return runner.run_in_process(root_command(), [*argv, "--json"], shared=runner.Shared(settings))


@linux
def test_the_gateway_runs_it_and_gives_sql_errors(settings: Settings) -> None:
    done = _gateway(settings, "data", "sql", "bars", "SELECT count(*) AS n FROM data")
    assert done["ok"] and done["schema"] == "vt.data.sql.v1", done
    assert done["data"]["rows"] == [[10]]
    refused = _gateway(settings, "data", "sql", "bars", "DROP VIEW data")
    assert refused["error"] == {
        "code": "SQL_ERROR",
        "message": "Only one SELECT statement can run here.",
        "details": {"reason": "not_select", "dataset": "bars"},
    }


# ---- a store dataset from the command (--store) ----------------------------------------------


def _store_bars(settings: Settings) -> None:
    ohlcv.ingest(settings, _bars(), source="binance", market="spot-usdt", interval="1m")
    ohlcv.ingest(settings, _bars((FOREIGN,)), source="binance", market="perp-usdt", interval="1m")
    ohlcv.ingest(settings, _bars((FOREIGN,)), source="dnse", market="hose", interval="1m")


@linux
@pytest.mark.parametrize("store", ["binance_spot:1m", "binance/spot-usdt:1m"])
def test_store_runs_query_store_over_one_venue(settings: Settings, store: str) -> None:
    _store_bars(settings)
    sql = "SELECT symbol, count(*) AS n FROM data GROUP BY symbol ORDER BY symbol"
    done = _gateway(settings, "data", "sql", "--store", store, sql)
    assert done["ok"] and done["schema"] == "vt.data.sql.v1", done
    direct = data_sql.query_store(settings, "binance", "spot-usdt", "1m", sql)
    assert done["data"]["rows"] == direct["rows"] == [["AAA", 5], ["BBB", 5]]
    assert done["data"]["dataset"] == "binance/spot-usdt/1m"
    assert FOREIGN not in json.dumps(done)


@linux
def test_store_pages_with_offset_and_limit(settings: Settings) -> None:
    _store_bars(settings)
    sql = "SELECT symbol, close FROM data ORDER BY symbol, close"
    page = _gateway(
        settings, "data", "sql", "--store", "binance_spot:1m", sql, "--offset", "4", "--limit", "2"
    )
    assert page["data"]["rows"] == [["AAA", 104.0], ["BBB", 100.0]]
    assert page["data"]["offset"] == 4 and page["data"]["more"] is True


@linux
def test_store_names_one_source_market_of_a_market_that_spans_several(
    settings: Settings,
) -> None:
    _store_bars(settings)
    refused = _gateway(settings, "data", "sql", "--store", "dnse_stock:1m", "SELECT 1")
    assert refused["error"]["code"] == "CONFIG_ERROR"
    assert "dnse/hose:1m, dnse/hnx:1m, dnse/upcom:1m" in refused["error"]["message"]
    done = _gateway(settings, "data", "sql", "--store", "dnse/hose:1m", "SELECT count(*) FROM data")
    assert done["data"]["rows"] == [[5]]


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--store", "binance_spot", "SELECT 1"], "--store must be MARKET:INTERVAL"),
        (["--store", "Binance/spot:1m", "SELECT 1"], "--store must be MARKET:INTERVAL"),
        (["--store", "binance/../x:1m", "SELECT 1"], "--store must be MARKET:INTERVAL"),
        (["--store", "nowhere:1m", "SELECT 1"], "'nowhere' is not a broker market"),
        (["--store", "binance_spot:1h", "SELECT 1"], "the store holds 1m and 1d bars"),
        (["--store", "binance_spot:1m", "bars", "SELECT 1"], "with --store give only the SQL"),
        (["--store", "binance_spot:1m"], "with --store give only the SQL"),
        (["SELECT 1"], "give the dataset and the SQL"),
    ],
)
def test_store_and_its_arguments_are_checked_before_any_child(
    settings: Settings, argv: list[str], message: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(data_sql, "_run", lambda *args: pytest.fail("a child started"))
    refused = _gateway(settings, "data", "sql", *argv)
    assert refused["ok"] is False and refused["error"]["code"] == "CONFIG_ERROR", refused
    assert message in refused["error"]["message"]


def test_store_is_refused_to_the_phone_and_to_every_bot() -> None:
    from vector_trading.services.bots.errors import BotForbidden
    from vector_trading.services.bots.scopes import check_bot, check_father, check_head
    from vector_trading.services.remote.errors import CommandForbidden
    from vector_trading.services.remote.scopes import check

    root_command()
    argv = ["data", "sql", "--store", "binance_spot:1d", "SELECT 1"]
    with pytest.raises(CommandForbidden) as phone:
        check(argv)
    assert phone.value.reason == "command"
    for origin in ("local", "remote", "schedule"):
        with pytest.raises(BotForbidden):
            check_father(argv, origin)
        with pytest.raises(BotForbidden):
            check_head(argv, "lead", "research", ["analyst"], origin)
        for access in ("none", "read"):
            with pytest.raises(BotForbidden):
                check_bot(argv, "analyst", platform_access=access, origin=origin)
