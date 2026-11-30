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
