"""``data validate`` lists every problem with its rule, symbol and datetime (Spec 14 section 4).

One small CSV per rule goes through ``vth data validate --json``; each output also validates
against ``vt.data.validate.v1.json``. ``data import`` of a valid file with warnings prints one
stderr line per warning rule.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import moved_profiles
import pytest
from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).parents[2] / "vector_trading/cli/schemas/vt.data.validate.v1.json"
COLUMNS = ["datetime", "symbol", "open", "high", "low", "close", "volume"]
START = datetime(2024, 1, 1, 1, tzinfo=UTC)  # a Monday
HOUR = timedelta(hours=1)


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it, so
# it is a person's own local call (issues 456, 458 and 459). Its standard output and error stay this
# process's pipes, apart from each other.
TERMINAL = """\
import os, pty, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


@pytest.fixture
def local(home: Path) -> Callable[..., Any]:
    """``pbt``, but typed by a person on a real terminal (the same ``Out`` result)."""
    vth = str(Path(sys.executable).parent / "vth")

    from tests.cli.conftest import Out

    def run(*args: str) -> Out:
        environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        done = subprocess.run(
            [sys.executable, "-c", TERMINAL, vth, *args, "--home", str(home)],
            capture_output=True,
            text=True,
            env=environ,
            stdin=subprocess.DEVNULL,
            timeout=600,
        )
        return Out(done.returncode, done.stdout, done.stderr)

    return run


def iso(when: datetime) -> str:
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def bars(symbol: str = "AAA", n: int = 60, step: timedelta = HOUR) -> list[dict[str, Any]]:
    """``n`` clean bars of ``symbol``, ``step`` apart from ``START``."""
    return [
        {
            "datetime": iso(START + i * step),
            "symbol": symbol,
            "open": 10.0,
            "high": 11.0,
            "low": 9.0,
            "close": 10.0,
            "volume": 1.0,
        }
        for i in range(n)
    ]


def write(home: Path, rows: list[dict[str, Any]], columns: list[str] | None = None) -> Path:
    names = columns or (list(rows[0]) if rows else COLUMNS)
    lines = [",".join(names)]
    lines += [",".join("" if r.get(c) is None else str(r[c]) for c in names) for r in rows]
    path = home / "panel.csv"
    path.write_text("\n".join(lines) + "\n")
    return path


def validate(local: Callable[..., Any], path: Path, *extra: str) -> tuple[int, dict[str, Any]]:
    out = local("data", "validate", str(path), *extra, "--json")
    envelope = json.loads(out.stdout)
    errors = list(Draft202012Validator(json.loads(SCHEMA.read_text())).iter_errors(envelope))
    assert not errors, errors
    return out.code, envelope["data"]


def found(data: dict[str, Any], rule: str) -> list[tuple[str | None, str | None]]:
    return [(p["symbol"], p["datetime"]) for p in data["problems"] if p["rule"] == rule]


def bar(i: int, symbol: str = "AAA", step: timedelta = HOUR) -> tuple[str, str]:
    return (symbol, iso(START + i * step))


# -- errors ---------------------------------------------------------------------------------------


def test_missing_column(local: Callable[..., Any], home: Path) -> None:
    code, data = validate(local, write(home, bars(), COLUMNS[:-1]))
    assert code == 1 and data["valid"] is False
    assert found(data, "missing_column") == [(None, None)]
    assert "'volume'" in data["problems"][0]["message"]


def test_wrong_type(local: Callable[..., Any], home: Path) -> None:
    rows = bars()
    rows[1]["close"] = "ten"
    code, data = validate(local, write(home, rows))
    assert code == 1
    assert found(data, "wrong_type") == [bar(1)]


def test_null_value(local: Callable[..., Any], home: Path) -> None:
    rows = bars()
    rows[3]["close"] = None
    code, data = validate(local, write(home, rows))
    assert code == 1
    assert found(data, "null_value") == [bar(3)]


def test_duplicate_key(local: Callable[..., Any], home: Path) -> None:
    rows = bars()
    rows[1]["datetime"] = rows[0]["datetime"]
    code, data = validate(local, write(home, rows))
    assert code == 1
    assert found(data, "duplicate_key") == [bar(0)]


def test_every_error_is_listed_not_only_the_first(local: Callable[..., Any], home: Path) -> None:
    rows = bars()
    rows[1]["datetime"] = rows[0]["datetime"]
    rows[2]["low"] = -1.0
    rows[4]["volume"] = -5.0
    code, data = validate(local, write(home, rows))
    assert code == 1 and data["valid"] is False
    assert [p["rule"] for p in data["problems"] if p["severity"] == "error"] == [
        "duplicate_key",
        "non_positive_price",
        "negative_volume",
    ]
    assert data["error_count"] == 3


def test_non_positive_price(local: Callable[..., Any], home: Path) -> None:
    rows = bars()
    rows[2]["low"] = 0
    code, data = validate(local, write(home, rows))
    assert code == 1
    assert found(data, "non_positive_price") == [bar(2)]


def test_high_low_order(local: Callable[..., Any], home: Path) -> None:
    rows = bars()
    rows[4]["high"] = 9.5
    code, data = validate(local, write(home, rows))
    assert code == 1
    assert found(data, "high_low_order") == [bar(4)]


def test_negative_volume(local: Callable[..., Any], home: Path) -> None:
    rows = bars()
    rows[5]["volume"] = -1
    code, data = validate(local, write(home, rows))
    assert code == 1
    assert found(data, "negative_volume") == [bar(5)]


def test_unsupported_adj_factor(local: Callable[..., Any], home: Path) -> None:
    rows = bars()
    for row in rows:
        row["adj_factor"] = 1.0
    rows[7]["adj_factor"] = 0.5
    code, data = validate(local, write(home, rows))
    assert code == 1
    assert found(data, "unsupported_adj_factor") == [bar(7)]


def test_empty_panel(local: Callable[..., Any], home: Path) -> None:
    code, data = validate(local, write(home, [], COLUMNS))
    assert code == 1
    assert found(data, "empty_panel") == [(None, None)]


def test_only_the_first_100_problems_are_listed(local: Callable[..., Any], home: Path) -> None:
    rows = bars(n=150)
    for row in rows:
        row["volume"] = -1
    code, data = validate(local, write(home, rows))
    assert code == 1
    assert len(data["problems"]) == 100
    assert data["problem_count"] == 150 and data["error_count"] == 150


# -- warnings -------------------------------------------------------------------------------------


def test_mixed_interval(local: Callable[..., Any], home: Path) -> None:
    rows = bars()
    for i, row in enumerate(rows[50:], start=50):
        row["datetime"] = iso(START + (i + min(i, 55) - 49) * HOUR)
    code, data = validate(local, write(home, rows))
    assert code == 0 and data["valid"] is True
    assert found(data, "mixed_interval") == [("AAA", rows[50]["datetime"])]


def test_price_jump(local: Callable[..., Any], home: Path) -> None:
    rows = bars()
    rows[10]["close"] = rows[10]["high"] = 16.0
    code, data = validate(local, write(home, rows))
    assert code == 0
    assert found(data, "price_jump") == [bar(10)]


def test_stale_symbol(local: Callable[..., Any], home: Path) -> None:
    code, data = validate(local, write(home, bars("AAA", 81) + bars("BBB", 60)))
    assert code == 0
    assert found(data, "stale_symbol") == [bar(59, "BBB")]


def test_short_history(local: Callable[..., Any], home: Path) -> None:
    code, data = validate(local, write(home, bars("AAA", 59) + bars("BBB", 60)))
    assert code == 0
    assert found(data, "short_history") == [bar(0)]


def test_outside_session_runs_only_with_a_profile(local: Callable[..., Any], home: Path) -> None:
    # vn_stock_hose trades 09:00-11:30 and 13:00-14:45 in UTC+7: 02:00-04:30 and 06:00-07:45 UTC
    rows = bars(n=60)
    path = write(home, rows)
    _, plain = validate(local, path)
    assert found(plain, "outside_session") == []
    moved_profiles.put(home / "profiles", "vn_stock_hose")
    code, data = validate(local, path, "--profile", "vn_stock_hose")
    assert code == 0
    # START is 01:00 UTC, so the first bar (00:00-01:00 UTC) is before the morning session
    assert found(data, "outside_session")[0] == bar(0)
    assert bar(2) not in found(data, "outside_session")  # 02:00-03:00 UTC is open


def test_non_trading_day_runs_only_with_a_profile(local: Callable[..., Any], home: Path) -> None:
    rows = bars(n=7, step=timedelta(days=1))  # Monday to Sunday, at 01:00 UTC
    path = write(home, rows)
    _, plain = validate(local, path)
    assert found(plain, "non_trading_day") == []
    moved_profiles.put(home / "profiles", "vn_stock_hose")
    code, data = validate(local, path, "--profile", "vn_stock_hose")
    assert code == 0
    day = timedelta(days=1)
    assert found(data, "non_trading_day") == [bar(5, step=day), bar(6, step=day)]


# -- a valid file with warnings -------------------------------------------------------------------


def warned(home: Path) -> Path:
    rows = bars(n=59)
    rows[10]["close"] = rows[10]["high"] = 16.0
    return write(home, rows)


def test_a_valid_file_with_warnings_is_valid_and_lists_them(
    local: Callable[..., Any], home: Path
) -> None:
    code, data = validate(local, warned(home))
    assert code == 0 and data["valid"] is True
    assert {p["rule"] for p in data["problems"]} == {"price_jump", "short_history"}
    assert all(p["severity"] == "warning" for p in data["problems"])
    assert data["warning_count"] == 2 and data["error_count"] == 0


def test_import_prints_one_stderr_line_per_warning_rule(
    local: Callable[..., Any], home: Path
) -> None:
    out = local("data", "import", str(warned(home)), "--id", "warned")
    assert out.code == 0, out.stderr
    lines = [line for line in out.stderr.splitlines() if line.startswith("Warning:")]
    assert len(lines) == 2
    assert lines[0].startswith("Warning: price_jump:") and "AAA" in lines[0]
    assert lines[1].startswith("Warning: short_history:")
    assert "Warning:" not in out.stdout


@pytest.mark.parametrize("mode", [(), ("--json",)])
def test_import_of_an_invalid_file_still_fails_fast(
    local: Callable[..., Any], home: Path, mode: tuple[str, ...]
) -> None:
    rows = bars()
    rows[5]["volume"] = -1
    out = local("data", "import", str(write(home, rows)), "--id", "bad", *mode)
    assert out.code != 0
    assert not (home / "data" / "bad.csv").exists()


def test_the_sample_panel_has_no_error(pbt: Callable[..., Any], home: Path) -> None:
    assert pbt("data", "sample", "--bars", "1200").code == 0
    out = pbt("data", "validate", "sample_panel", "--json")
    assert out.code == 0, out.stdout
    assert json.loads(out.stdout)["data"]["error_count"] == 0


# -- BACK-11: inspect reads the footer; preview pages; bars say what a bucket holds ---------------

SCHEMAS = SCHEMA.parent


def schema_errors(name: str, envelope: dict[str, Any]) -> list[Any]:
    return list(
        Draft202012Validator(json.loads((SCHEMAS / name).read_text())).iter_errors(envelope)
    )


def full_read_inspect(file: Path) -> dict[str, Any]:
    """``data inspect`` as it was before it read the footer: the whole file."""
    import polars as pl

    from vector_trading.services import data

    frame = pl.read_parquet(file) if file.suffix == ".parquet" else pl.read_csv(file)
    out: dict[str, Any] = {
        "path": str(file),
        "rows": frame.height,
        "columns": [
            {"name": n, "dtype": str(t), "nulls": frame[n].null_count()}
            for n, t in frame.schema.items()
        ],
    }
    if "symbol" in frame.columns:
        out["symbols"] = frame["symbol"].n_unique()
    if "datetime" in frame.columns:
        out["start"], out["end"] = data.iso_range(frame["datetime"])
    return out


def shapes() -> dict[str, Any]:
    import polars as pl

    times = [
        datetime(2024, 1, 1, 1, tzinfo=UTC),
        datetime(2024, 1, 1, 2, tzinfo=UTC),
        None,
        datetime(2023, 5, 1, 7, 30, 15, tzinfo=UTC),
    ]
    base = pl.DataFrame(
        {"datetime": times, "symbol": ["A", None, "B", "A"], "x": [1.0, None, None, 2.0],
         "s": [{"a": 1}, None, {"a": 2}, {"a": 3}], "l": [[1], [2, 3], None, []]}
    ).with_columns(pl.col("datetime").dt.replace_time_zone(None))  # fmt: skip
    when = pl.col("datetime")
    return {
        "naive_ns": base.with_columns(when.cast(pl.Datetime("ns"))),
        "utc_us": base.with_columns(when.cast(pl.Datetime("us")).dt.replace_time_zone("UTC")),
        "other_zone_ms": base.with_columns(
            when.cast(pl.Datetime("ms")).dt.replace_time_zone("Asia/Ho_Chi_Minh")
        ),
        "nanoseconds": base.with_columns(when.cast(pl.Datetime("ns")).dt.epoch("ns")),
        "int32": base.with_columns(pl.Series("datetime", [1, 2, None, 3], dtype=pl.Int32)),
        "text": base.with_columns(when.dt.strftime("%Y-%m-%dT%H:%M:%SZ")),
        "date": base.with_columns(when.cast(pl.Date)),
        "all_null": base.with_columns(
            pl.lit(None, dtype=pl.Datetime("ns", "UTC")).alias("datetime")
        ),
        "no_rows": base.clear(),
        "no_datetime": base.drop("datetime"),
        "categorical": base.with_columns(pl.col("symbol").cast(pl.Categorical)),
    }


@pytest.mark.parametrize("name", list(shapes()))
@pytest.mark.parametrize("how", ["stats", "no_stats", "row_groups"])
def test_inspect_from_the_footer_answers_as_a_full_read(
    tmp_path: Path, name: str, how: str
) -> None:
    from vector_trading.services import data_read

    path = tmp_path / f"{name}.parquet"
    options = {"stats": {}, "no_stats": {"statistics": False}, "row_groups": {"row_group_size": 1}}
    shapes()[name].write_parquet(path, **options[how])
    assert data_read.inspect_file(path) == full_read_inspect(path)


def damaged(home: Path, rows: int = 5000) -> tuple[Path, dict[str, Any]]:
    """A panel whose price pages are overwritten (its footer is whole) and what a full read of
    it answered before the damage."""
    import duckdb
    import polars as pl

    path = home / "damaged.parquet"
    frame = pl.DataFrame(
        {
            "datetime": [START + HOUR * (i // 2) for i in range(rows)],
            "symbol": ["AAA", "BBB"] * (rows // 2),
            "open": [float(i) for i in range(rows)],
            "close": [None if i % 7 == 0 else float(i) for i in range(rows)],
        }
    ).with_columns(pl.col("datetime").cast(pl.Datetime("ns", "UTC")))
    frame.write_parquet(path, compression="uncompressed")
    before = full_read_inspect(path)
    with duckdb.connect() as con:
        pages = con.execute(
            "SELECT data_page_offset, total_compressed_size FROM parquet_metadata(?) "
            "WHERE path_in_schema IN ('open', 'close')",
            [str(path)],
        ).fetchall()
    raw = bytearray(path.read_bytes())
    for offset, size in pages:
        raw[offset : offset + size] = b"\xff" * size
    path.write_bytes(bytes(raw))
    with pytest.raises(pl.exceptions.ComputeError):
        pl.read_parquet(path)  # the pages cannot be read any more
    return path, before


def test_inspect_reads_the_footer_and_not_the_price_pages(
    local: Callable[..., Any], home: Path
) -> None:
    path, before = damaged(home)
    out = local("data", "inspect", str(path), "--json")
    assert out.code == 0, out.stderr + out.stdout
    envelope = json.loads(out.stdout)
    assert not schema_errors("vt.data.inspect.v1.json", envelope)
    assert envelope["data"] == before
    assert envelope["data"]["rows"] == 5000
    assert {c["name"]: c["nulls"] for c in before["columns"]}["close"] == 715
    assert (before["start"], before["end"]) == (iso(START), iso(START + HOUR * 2499))
    text = local("data", "inspect", str(path))
    assert text.code == 0 and "rows" in text.stdout and "close" in text.stdout


def test_inspect_of_a_csv_reads_mixed_text_times(local: Callable[..., Any], home: Path) -> None:
    path = home / "mixed.csv"
    path.write_text(
        "datetime,symbol,open,high,low,close,volume\n"
        "2024-01-01,AAA,1,1,1,1,1\n2024-01-01T05:00:00Z,AAA,1,1,1,1,1\n"
    )
    out = local("data", "inspect", str(path), "--json")
    data = json.loads(out.stdout)["data"]
    assert out.code == 0 and (data["start"], data["end"]) == (
        "2024-01-01T00:00:00Z", "2024-01-01T05:00:00Z"
    )  # fmt: skip
    assert data["rows"] == 2 and data["symbols"] == 1


def test_preview_pages_with_offset(pbt: Callable[..., Any]) -> None:
    assert pbt("data", "sample", "--bars", "100", "--symbols", "2").code == 0
    whole = pbt("data", "preview", "sample_panel", "--limit", "50", "--json").json()
    assert not schema_errors("vt.data.preview.v1.json", whole)
    page = pbt("data", "preview", "sample_panel", "--limit", "5", "--offset", "10", "--json")
    assert page.code == 0, page.stdout
    assert not schema_errors("vt.data.preview.v1.json", page.json())
    body = page.json()["data"]
    assert body["rows"] == whole["data"]["rows"][10:15]
    assert (body["offset"], body["total"], whole["data"]["offset"]) == (10, 200, 0)
    past = pbt("data", "preview", "sample_panel", "--offset", "200", "--json").json()["data"]
    assert (past["rows"], past["total"]) == ([], 200)
    text = pbt("data", "preview", "sample_panel", "--limit", "3", "--offset", "198")
    assert text.code == 0 and "2 of 200 rows" in text.stdout
    bad = pbt("data", "preview", "sample_panel", "--offset", "-1", "--json")
    assert bad.code != 0 and "offset must be 0 or more" in bad.stdout


@pytest.mark.parametrize("max_points", ["20", "33", "2000"])
def test_each_bar_bucket_gives_its_first_and_last_time_and_count(
    pbt: Callable[..., Any], max_points: str
) -> None:
    assert pbt("data", "sample", "--bars", "1000", "--symbols", "2").code == 0
    out = pbt(
        "data", "bars", "sample_panel", "--symbol", "BTCUSDT", "--max-points", max_points, "--json"
    )
    assert out.code == 0, out.stdout
    assert not schema_errors("vt.data.bars.v1.json", out.json())
    got = out.json()["data"]
    times = [
        row[0]
        for row in pbt("data", "preview", "sample_panel", "--symbol", "BTCUSDT", "--limit", "1000",
                       "--json").json()["data"]["rows"]
    ]  # fmt: skip
    assert sum(got["count"]) == 1000 == len(times)
    assert got["last"] == got["datetime"]
    at = 0
    for first, last, count in zip(got["first"], got["last"], got["count"], strict=True):
        assert first == times[at].replace("+00:00", "Z") and last == times[at + count - 1].replace(
            "+00:00", "Z"
        )
        at += count
    if max_points == "2000":
        assert set(got["count"]) == {1} and got["first"] == got["last"]
    assert "bars of BTCUSDT" in pbt("data", "bars", "sample_panel", "--symbol", "BTCUSDT").stdout


def test_a_damaged_footer_is_read_as_unstated_and_never_raises(tmp_path: Path) -> None:
    import random

    from vector_trading.services import data_read

    path = tmp_path / "f.parquet"
    shapes()["utc_us"].write_parquet(path, row_group_size=2)
    raw = path.read_bytes()
    size = int.from_bytes(raw[-8:-4], "little")
    assert sorted(data_read._footer(path)) == ["datetime", "symbol", "x"]
    rng = random.Random(7)  # noqa: S311 - seeded damage for a test, not security
    for _ in range(400):
        damaged = bytearray(raw)
        for _ in range(rng.randint(1, 8)):
            damaged[len(raw) - 8 - rng.randrange(size)] = rng.randrange(256)
        path.write_bytes(bytes(damaged))
        assert isinstance(data_read._footer(path), dict)
    for tail in (b"\xff\xff\xff\x7fPAR1", b"\x00\x00\x00\x00PAR1", b"\x10\x00\x00\x00PARE", b"x"):
        path.write_bytes(raw[:-8] + tail if len(tail) == 8 else tail)
        assert data_read._footer(path) == {}
