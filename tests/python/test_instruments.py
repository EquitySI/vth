"""The instruments table (Spec 03 section 2): ``--instruments PATH`` reaches the simulator.

Per-symbol ``lot_size``, ``min_qty`` and ``min_notional`` override the profile defaults, the
``sector`` column drives ``max_sector_weight``, a missing column a feature needs is a
``ConfigError`` before the alpha runs and before a run is stored, and a row for a symbol the
dataset does not have is ignored. The table is part of ``config_hash`` by content.
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

import polars as pl
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.errors import AlphaError, ConfigError
from vector_trading.services import backtest as backtest_service
from vector_trading.services import compare as compare_service
from vector_trading.services import instruments as instruments_service
from vector_trading.services import optimize as optimize_service
from vector_trading.services.settings import Settings
from vector_trading.services.store import Store

pytestmark = pytest.mark.integration

DATASET = "inst_panel"
PROFILE = "inst_spot"
SYMBOLS = ("AAA", "BBB", "CCC")
BARS = 40

ALPHA = """
from vector_trading import register_alpha


@register_alpha(name="inst_hold")
def inst_hold(df, w: float = 0.3):
    return df["close"] * 0.0 + w


@register_alpha(name="inst_boom")
def inst_boom(df):
    raise RuntimeError("the alpha ran")
"""

PROFILE_YAML = f"""market_id: {PROFILE}
currency: USDT
timezone: UTC
trading_sessions: ["00:00-24:00"]
trading_days_per_year: 365
allow_short: false
max_leverage: 1.0
lot_size: 0.01
min_notional: 5.0
taker_fee_bps: 10.0
"""

CONFIG = {"initial_cash": 10000.0, "fill_at": "NEXT_OPEN", "slippage_bps": 0.0, "check": False}


def _panel_csv() -> str:
    lines = ["datetime,symbol,open,high,low,close,volume"]
    for day in range(BARS):
        stamp = (
            f"2026-01-{day + 1:02d}T00:00:00Z" if day < 31 else f"2026-02-{day - 30:02d}T00:00:00Z"
        )
        for i, symbol in enumerate(SYMBOLS):
            price = 100.0 * (1.0 + 0.01 * (i + 1)) ** day
            lines.append(f"{stamp},{symbol},{price},{price * 1.01},{price * 0.99},{price},1e9")
    return "\n".join(lines) + "\n"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for name in ("data", "alphas", "profiles"):
        (tmp_path / name).mkdir()
    (tmp_path / "data" / f"{DATASET}.csv").write_text(_panel_csv())
    (tmp_path / "alphas" / "inst_alphas.py").write_text(ALPHA)
    (tmp_path / "profiles" / f"{PROFILE}.yaml").write_text(PROFILE_YAML)
    return tmp_path


@pytest.fixture
def settings(home: Path) -> Settings:
    return Settings(
        home=home,
        data_dir=home / "data",
        alphas_dir=home / "alphas",
        profiles_dir=home / "profiles",
        db_path=home / "data" / "vt.sqlite",
        max_jobs=4,
        max_upload_mb=10,
    ).ensure()


@pytest.fixture
def store(settings: Settings) -> Store:
    return Store(settings.db_path)


def table(path: Path, rows: list[dict[str, Any]]) -> Path:
    """Write ``rows`` as CSV or Parquet, by the suffix of ``path``."""
    frame = pl.DataFrame(rows)
    if path.suffix == ".parquet":
        frame.write_parquet(path)
    else:
        frame.write_csv(path)
    return path


def request(home: Path, path: Path | None = None, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "alpha": "inst_hold",
        "dataset": DATASET,
        "profile": PROFILE,
        "params": {},
        "config": dict(CONFIG),
        "risk": {},
    }
    if path is not None:
        out["instruments"] = instruments_service.read_instruments(path)
    out.update(extra)
    return out


def runs(settings: Settings) -> int:
    conn = sqlite3.connect(settings.db_path)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0])
    except sqlite3.OperationalError:
        return 0
    finally:
        conn.close()


def run_row(settings: Settings, run_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone())
    finally:
        conn.close()


def fills(columns: dict[str, list[Any]], symbol: str) -> list[float]:
    """The filled quantities of ``symbol`` in a trades table."""
    return [q for s, q in zip(columns["symbol"], columns["qty"], strict=True) if s == symbol]


def artifact_fills(store: Store, run_id: str, tag: str, variant: str, symbol: str) -> list[float]:
    raw = store.get_artifact(run_id, tag, variant, "trades")
    frame = pl.read_parquet(io.BytesIO(raw))
    return fills({"symbol": frame["symbol"].to_list(), "qty": frame["qty"].to_list()}, symbol)


def multiple_of(value: float, step: float) -> bool:
    return abs(value / step - round(value / step)) < 1e-9


LOT = [{"symbol": "AAA", "lot_size": 7.0}]
SECTORS = [
    {"symbol": "AAA", "sector": "x"},
    {"symbol": "BBB", "sector": "x"},
    {"symbol": "CCC", "sector": "y"},
]
#: AAA steps by 7 and has no sector; BBB and CCC share sector y.
LOT_AND_Y = [*LOT, {"symbol": "BBB", "sector": "y"}, {"symbol": "CCC", "sector": "y"}]


# ---- the four checks of the issue -----------------------------------------------------------


@pytest.mark.parametrize("suffix", [".csv", ".parquet"])
def test_a_lot_size_row_changes_the_filled_quantity(
    home: Path, settings: Settings, store: Store, suffix: str
) -> None:
    plain = backtest_service.run_backtest(settings, store, request(home))
    path = table(home / f"inst{suffix}", LOT)
    lot = backtest_service.run_backtest(settings, store, request(home, path))
    before = fills(store.get_series(plain["run_id"], "trades"), "AAA")
    after = fills(store.get_series(lot["run_id"], "trades"), "AAA")
    assert before and after
    assert not all(multiple_of(q, 7.0) for q in before)
    assert all(multiple_of(q, 7.0) for q in after)
    assert after[0] != before[0]
    # the other symbols keep the profile step
    bbb = fills(store.get_series(lot["run_id"], "trades"), "BBB")
    assert bbb[0] == fills(store.get_series(plain["run_id"], "trades"), "BBB")[0]
    assert not all(multiple_of(q, 7.0) for q in bbb)


def test_min_qty_and_min_notional_rows_reach_the_simulator(
    home: Path, settings: Settings, store: Store
) -> None:
    plain = backtest_service.run_backtest(settings, store, request(home))
    rows = [{"symbol": "BBB", "min_qty": 1e6}, {"symbol": "CCC", "min_notional": 1e9}]
    blocked = backtest_service.run_backtest(
        settings, store, request(home, table(home / "mins.csv", rows))
    )
    trades = store.get_series(blocked["run_id"], "trades")
    assert fills(store.get_series(plain["run_id"], "trades"), "BBB")
    assert fills(trades, "BBB") == [] and fills(trades, "CCC") == []
    assert fills(trades, "AAA")[0] == fills(store.get_series(plain["run_id"], "trades"), "AAA")[0]


def test_the_sector_column_drives_max_sector_weight(
    home: Path, settings: Settings, store: Store
) -> None:
    risk = {"max_sector_weight": 0.3}
    path = table(home / "sectors.csv", SECTORS)
    capped = backtest_service.run_backtest(settings, store, request(home, path, risk=risk))
    free = backtest_service.run_backtest(settings, store, request(home, path))
    trades, base = (store.get_series(r["run_id"], "trades") for r in (capped, free))
    # sector x (AAA, BBB) holds 0.6 and is scaled to 0.3; sector y (CCC) holds 0.3 and is not
    for symbol in ("AAA", "BBB"):
        assert fills(trades, symbol)[0] == pytest.approx(fills(base, symbol)[0] / 2, rel=0.01)
    assert fills(trades, "CCC")[0] == pytest.approx(fills(base, "CCC")[0], rel=0.01)
    assert capped["diagnostics"]["rule_counts"].get("SECTOR_CAP", 0) > 0
    assert "warnings" not in capped


def test_max_sector_weight_without_a_sector_column_fails_before_the_run(
    home: Path, settings: Settings, store: Store
) -> None:
    path = table(home / "lots.csv", LOT)
    body = request(home, path, alpha="inst_boom", risk={"max_sector_weight": 0.3})
    with pytest.raises(ConfigError, match="'sector' column"):
        backtest_service.run_backtest(settings, store, body)
    with pytest.raises(ConfigError, match="'sector' column"):
        compare_service.compare_backtest(settings, body, "none", store=store)
    with pytest.raises(ConfigError, match="'sector' column"):
        optimize_service.run_optimization(settings, store, {**body, "grid": {}}, jobs=2)
    assert runs(settings) == 0
    # without the table the same alpha does run (and fails in the alpha)
    with pytest.raises(AlphaError):
        backtest_service.run_backtest(settings, store, request(home, alpha="inst_boom"))


def test_an_unknown_symbol_row_is_ignored(home: Path, settings: Settings, store: Store) -> None:
    known = backtest_service.run_backtest(
        settings, store, request(home, table(home / "known.csv", LOT))
    )
    extra = [*LOT, {"symbol": "ZZZ", "lot_size": 3.0, "sector": "z"}]
    more = backtest_service.run_backtest(
        settings, store, request(home, table(home / "extra.csv", extra))
    )
    assert more["metrics"] == known["metrics"]
    assert store.get_series(more["run_id"], "trades") == store.get_series(known["run_id"], "trades")


# ---- sectors: precedence, missing sectors, no table -----------------------------------------


def test_sectors_flag_wins_over_the_table_per_symbol(
    home: Path, settings: Settings, store: Store
) -> None:
    path = table(home / "sectors.csv", SECTORS)
    body = request(home, path, risk={"max_sector_weight": 0.3}, sectors={"BBB": "y"})
    out = backtest_service.run_backtest(settings, store, body)
    trades = store.get_series(out["run_id"], "trades")
    base = store.get_series(
        backtest_service.run_backtest(settings, store, request(home))["run_id"], "trades"
    )
    # x = {AAA} 0.3 is not capped; y = {BBB, CCC} 0.6 is scaled to 0.3
    assert fills(trades, "AAA")[0] == pytest.approx(fills(base, "AAA")[0], rel=0.01)
    assert fills(trades, "BBB")[0] == pytest.approx(fills(base, "BBB")[0] / 2, rel=0.01)


def test_symbols_without_a_sector_are_named_in_a_warning(
    home: Path, settings: Settings, store: Store
) -> None:
    path = table(
        home / "part.csv", [{"symbol": "AAA", "sector": "x"}, {"symbol": "BBB", "sector": ""}]
    )
    body = request(home, path, risk={"max_sector_weight": 0.3})
    out = backtest_service.run_backtest(settings, store, body)
    assert out["warnings"] == [
        "max_sector_weight does not apply to 2 symbols with no sector: BBB, CCC. "
        "Give them a sector in the instruments table or --sectors."
    ]
    assert out["warnings"][0] in out["assumptions"]
    compared = compare_service.compare_backtest(settings, body, "none", store=store)
    assert compared["warnings"] == out["warnings"]
    swept = optimize_service.run_optimization(
        settings, store, {**body, "grid": {"w": [0.2, 0.3]}, "min_trades": 0}, jobs=2
    )
    assert swept["warnings"] == out["warnings"]


def test_a_sector_column_with_no_values_fails_before_the_run(
    home: Path, settings: Settings, store: Store
) -> None:
    path = table(home / "blank.csv", [{"symbol": "AAA", "sector": "", "lot_size": 1.0}])
    body = request(home, path, alpha="inst_boom", risk={"max_sector_weight": 0.3})
    with pytest.raises(ConfigError, match="every 'sector' cell"):
        backtest_service.run_backtest(settings, store, body)
    assert runs(settings) == 0


def test_max_sector_weight_with_no_sector_source_fails_before_the_run(
    home: Path, settings: Settings, store: Store
) -> None:
    body = request(home, alpha="inst_boom", risk={"max_sector_weight": 0.3})
    with pytest.raises(ConfigError, match="Pass --instruments PATH"):
        backtest_service.run_backtest(settings, store, body)
    with pytest.raises(ConfigError, match="Pass --instruments PATH"):
        compare_service.compare_backtest(settings, body, "none", store=store)
    with pytest.raises(ConfigError, match="Pass --instruments PATH"):
        optimize_service.run_optimization(settings, store, {**body, "grid": {}}, jobs=1)
    assert runs(settings) == 0


# ---- compare and optimize -------------------------------------------------------------------


def test_compare_applies_the_table_to_every_variant(
    home: Path, settings: Settings, store: Store
) -> None:
    path = table(home / "inst.parquet", LOT)
    out = compare_service.compare_backtest(
        settings, request(home, path), "equal_weight", store=store
    )
    plain = compare_service.compare_backtest(settings, request(home), "equal_weight", store=store)
    for variant in ("raw", "managed", "benchmark"):
        after = artifact_fills(store, out["run_id"], out["params_hash"], variant, "AAA")
        before = artifact_fills(store, plain["run_id"], plain["params_hash"], variant, "AAA")
        assert after and all(multiple_of(q, 7.0) for q in after), variant
        assert not all(multiple_of(q, 7.0) for q in before), variant


def test_compare_sector_cap_uses_the_table(home: Path, settings: Settings, store: Store) -> None:
    path = table(home / "sectors.csv", SECTORS)
    risk = {"max_sector_weight": 0.3}
    out = compare_service.compare_backtest(settings, request(home, path, risk=risk), "none")
    managed = out["variants"]["managed"]["diagnostics"]["rule_counts"]
    raw = out["variants"]["raw"]["diagnostics"]["rule_counts"]
    assert managed.get("SECTOR_CAP", 0) > 0 and raw.get("SECTOR_CAP", 0) == 0


@pytest.mark.parametrize("jobs", [1, 3])
def test_optimize_applies_the_table_to_every_combination(
    home: Path, settings: Settings, store: Store, jobs: int
) -> None:
    grid = {"grid": {"w": [0.2, 0.25, 0.3]}, "min_trades": 0, "top_k_artifacts": 3}
    path = table(home / "inst.csv", LOT_AND_Y)
    risk = {"max_sector_weight": 0.2}
    out = optimize_service.run_optimization(
        settings, store, {**request(home, path, risk=risk), **grid}, jobs=jobs
    )
    steps = store.get_series(out["run_id"], "steps")
    assert len(steps) == 3 and all(s["error"] is None for s in steps)
    for step in steps:
        tag = backtest_service.params_hash(step["params"])
        qty = artifact_fills(store, out["run_id"], tag, "train", "AAA")
        assert qty and all(multiple_of(q, 7.0) for q in qty)
        # BBB and CCC share sector y: each holds w, the pair is scaled to 0.2
        bbb = artifact_fills(store, out["run_id"], tag, "train", "BBB")[0]
        assert bbb * 102.0 / 10000.0 == pytest.approx(0.1, rel=0.02), step["params"]


def test_optimize_results_do_not_depend_on_jobs(
    home: Path, settings: Settings, store: Store
) -> None:
    grid = {"grid": {"w": [0.2, 0.25, 0.3]}, "min_trades": 0}
    path = table(home / "inst.csv", LOT_AND_Y)
    body = {**request(home, path, risk={"max_sector_weight": 0.2}), **grid}
    one = optimize_service.run_optimization(settings, store, body, jobs=1)
    three = optimize_service.run_optimization(settings, store, body, jobs=3)
    a, b = (store.get_series(r["run_id"], "steps") for r in (one, three))
    assert a == b


# ---- reproducibility --------------------------------------------------------------------------


def test_no_table_keeps_the_config_hash_inputs(
    home: Path, settings: Settings, store: Store
) -> None:
    out = backtest_service.run_backtest(settings, store, request(home))
    assert "instruments" not in json.loads(run_row(settings, out["run_id"])["config_json"])


def test_the_hash_follows_the_content_not_the_path(
    home: Path, settings: Settings, store: Store
) -> None:
    first = backtest_service.run_backtest(
        settings, store, request(home, table(home / "a.csv", SECTORS)), reuse=True
    )
    moved = backtest_service.run_backtest(
        settings, store, request(home, table(home / "b.csv", list(reversed(SECTORS)))), reuse=True
    )
    assert moved["reused"] is True and moved["run_id"] == first["run_id"]
    table(home / "a.csv", [{"symbol": "AAA", "sector": "x", "lot_size": 7.0}, *SECTORS[1:]])
    changed = backtest_service.run_backtest(
        settings, store, request(home, home / "a.csv"), reuse=True
    )
    assert "reused" not in changed and changed["run_id"] != first["run_id"]
    assert (
        run_row(settings, first["run_id"])["config_hash"]
        != run_row(settings, changed["run_id"])["config_hash"]
    )
    stored = json.loads(run_row(settings, changed["run_id"])["request_json"])["instruments"]
    assert stored["rows"]["AAA"] == {"sector": "x", "lot_size": 7.0}


def test_a_changed_table_is_not_reused_by_optimize_or_compare(
    home: Path, settings: Settings, store: Store
) -> None:
    path = table(home / "inst.csv", SECTORS)
    body = {**request(home, path), "grid": {"w": [0.2, 0.3]}, "min_trades": 0}
    first = optimize_service.run_optimization(settings, store, body, reuse=True, jobs=2)
    again = optimize_service.run_optimization(settings, store, body, reuse=True, jobs=2)
    assert again["reused"] is True
    table(path, [*SECTORS[1:], {"symbol": "AAA", "sector": "x", "lot_size": 7.0}])
    edited = {**body, "instruments": instruments_service.read_instruments(path)}
    changed = optimize_service.run_optimization(settings, store, edited, reuse=True, jobs=2)
    assert "reused" not in changed and changed["run_id"] != first["run_id"]
    a = compare_service.compare_backtest(settings, request(home, path), "none", store=store)
    b = compare_service.compare_backtest(settings, request(home), "none", store=store)
    assert (
        run_row(settings, a["run_id"])["config_hash"]
        != run_row(settings, b["run_id"])["config_hash"]
    )


# ---- reading the file -------------------------------------------------------------------------


def test_read_keeps_symbol_and_the_four_columns(home: Path) -> None:
    rows = [
        {"symbol": "AAA", "sector": "x", "lot_size": "7", "min_qty": "", "min_notional": "10",
         "tick_size": "0.01", "secret_note": "do not copy"},
        {"symbol": "0700", "sector": "", "lot_size": "", "min_qty": "2", "min_notional": "",
         "tick_size": "", "secret_note": ""},
    ]  # fmt: skip
    out = instruments_service.read_instruments(table(home / "t.csv", rows))
    assert out["columns"] == ["lot_size", "min_notional", "min_qty", "sector"]
    assert out["rows"] == {
        "AAA": {"sector": "x", "lot_size": 7.0, "min_notional": 10.0},
        "0700": {"min_qty": 2.0},
    }
    assert "do not copy" not in json.dumps(out)


MARKER = "s3cret-cell"

BAD: dict[str, tuple[str, str]] = {
    "duplicate symbol": ("symbol,lot_size,note\nAAA,1,s3cret-cell\nAAA,2,x\n", "more than one row"),
    "negative": ("symbol,lot_size,note\nAAA,-1,s3cret-cell\n", "positive number, got '-1'"),
    "zero": ("symbol,min_qty,note\nAAA,0,s3cret-cell\n", "positive number, got '0'"),
    "nan": ("symbol,min_notional,note\nAAA,NaN,s3cret-cell\n", "positive number, got 'NaN'"),
    "infinite": ("symbol,lot_size,note\nAAA,inf,s3cret-cell\n", "positive number, got 'inf'"),
    "not a number": ("symbol,lot_size,note\nAAA,abc,s3cret-cell\n", "'abc', not a number"),
    "bad tick_size": ("symbol,tick_size,note\nAAA,-2,s3cret-cell\n", "tick_size of 'AAA'"),
    "empty symbol": ("symbol,lot_size,note\n,1,s3cret-cell\n", "row 1 has no symbol"),
    "no symbol column": ("ticker,lot_size\nAAA,1\n", "no 'symbol' column"),
    "header only": ("symbol,lot_size,sector\n", "no rows"),
    "empty file": ("", "is empty"),
}


@pytest.mark.parametrize("case", sorted(BAD))
def test_bad_input_is_a_clear_config_error(home: Path, case: str) -> None:
    text, message = BAD[case]
    path = home / "bad.csv"
    path.write_text(text)
    with pytest.raises(ConfigError, match=message) as caught:
        instruments_service.read_instruments(path)
    assert MARKER not in str(caught.value)


def test_bad_files_are_config_errors(home: Path) -> None:
    (home / "t.json").write_text("{}")
    (home / "dir.csv").mkdir()
    (home / "broken.parquet").write_bytes(b"PAR1 s3cret-cell not parquet")
    cases = {
        home / "missing.csv": "does not exist",
        home / "dir.csv": "is a directory",
        home / "t.json": "unknown file type '.json'",
        home / "broken.parquet": "not a valid Parquet file",
    }
    for path, message in cases.items():
        with pytest.raises(ConfigError, match=message) as caught:
            instruments_service.read_instruments(path)
        assert MARKER not in str(caught.value)


def test_an_unreadable_file_is_a_config_error(home: Path) -> None:
    path = table(home / "locked.csv", LOT)
    path.chmod(0)
    try:
        if path.open("rb").readable():  # running as root: permissions are not enforced
            pytest.skip("permissions are not enforced for this user")
    except PermissionError:
        pass
    try:
        with pytest.raises(ConfigError, match="cannot be read \\(permission denied\\)"):
            instruments_service.read_instruments(path)
    finally:
        path.chmod(0o644)


def test_parquet_columns_must_have_the_right_type(home: Path) -> None:
    path = home / "ints.parquet"
    pl.DataFrame({"symbol": [1, 2], "lot_size": [1.0, 2.0]}).write_parquet(path)
    with pytest.raises(ConfigError, match="column 'symbol' must be text"):
        instruments_service.read_instruments(path)
    path = home / "flags.parquet"
    pl.DataFrame({"symbol": ["AAA"], "lot_size": [True]}).write_parquet(path)
    with pytest.raises(ConfigError, match="lot_size of 'AAA' must be a positive number"):
        instruments_service.read_instruments(path)


# ---- the command line -------------------------------------------------------------------------


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Callable[[list[str]], None]:
    """Run the next command as a local call: ``argv`` typed by a person at this terminal.

    It sets this process's argv and answers runner's terminal test with yes; the gateway, bot
    and server conditions are the real ones. The real terminal case is in ``_terminal`` below.
    """
    from vector_trading.cli import runner as cli_runner

    def establish(argv: list[str]) -> None:
        monkeypatch.delenv("VT_BOT_ID", raising=False)
        monkeypatch.setattr(sys, "argv", ["vth", *argv])
        monkeypatch.setattr(cli_runner, "_leads_terminal", lambda: True)

    return establish


@pytest.fixture
def vth(home: Path, typed: Callable[[list[str]], None]) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        typed([*args, "--home", str(home), "--json"])
        result = runner.invoke(app, [*args, "--home", str(home), "--json"])
        return result.exit_code, json.loads(result.stdout) if result.stdout.strip() else {}

    return run


def run_args(path: Path | None = None) -> list[str]:
    args = ["-a", "inst_hold", "-d", DATASET, "-p", PROFILE, "--config", json.dumps(CONFIG)]
    return [*args, "--instruments", str(path)] if path is not None else args


def test_backtest_flag_reaches_the_simulator(home: Path, vth: Callable[..., Any]) -> None:
    path = table(home / "inst.csv", LOT)
    code, envelope = vth("backtest", *run_args(path))
    assert code == 0, envelope
    plain_code, plain = vth("backtest", *run_args())
    assert plain_code == 0
    store = Store(home / "data" / "vt.sqlite")
    after = fills(store.get_series(envelope["data"]["run_id"], "trades"), "AAA")
    before = fills(store.get_series(plain["data"]["run_id"], "trades"), "AAA")
    assert all(multiple_of(q, 7.0) for q in after) and after != before


def test_compare_and_optimize_take_the_flag(home: Path, vth: Callable[..., Any]) -> None:
    path = table(home / "sectors.parquet", SECTORS)
    risk = ["--risk", json.dumps({"max_sector_weight": 0.3})]
    code, out = vth("compare", *run_args(path), *risk, "--benchmark", "none")
    assert code == 0, out
    assert out["data"]["variants"]["managed"]["diagnostics"]["rule_counts"]["SECTOR_CAP"] > 0
    code, out = vth("optimize", *run_args(path), *risk, "-g", "w=[0.2,0.3]", "--min-trades",
                    "0", "--jobs", "2")  # fmt: skip
    assert code == 0, out
    assert out["data"]["failed"] == []


def test_the_missing_column_error_through_the_command(home: Path, vth: Callable[..., Any]) -> None:
    path = table(home / "lots.csv", LOT)
    risk = ["--risk", json.dumps({"max_sector_weight": 0.3})]
    for command in ("backtest", "compare", "optimize"):
        code, out = vth(command, *run_args(path), *risk)
        assert code != 0 and out["error"]["code"] == "CONFIG_ERROR", (command, out)
        assert "'sector' column" in out["error"]["message"]
    code, out = vth("backtest", *run_args(home / "nope.csv"))
    assert out["error"]["code"] == "CONFIG_ERROR" and "does not exist" in out["error"]["message"]
    assert runs(Settings(
        home=home, data_dir=home / "data", alphas_dir=home / "alphas",
        profiles_dir=home / "profiles", db_path=home / "data" / "vt.sqlite", max_jobs=1,
        max_upload_mb=10,
    )) == 0  # fmt: skip


def test_optimize_reads_the_table_once(
    home: Path, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    real = instruments_service.read_instruments

    def counted(path: Any) -> dict[str, Any]:
        calls.append(str(path))
        return real(path)

    monkeypatch.setattr(instruments_service, "read_instruments", counted)
    path = table(home / "inst.csv", LOT)
    code, out = vth("optimize", *run_args(path), "-g", "w=[0.2,0.25,0.3]", "--min-trades", "0",
                    "--jobs", "3")  # fmt: skip
    assert code == 0, out
    assert calls == [str(path)]


def test_the_experiment_file_key(home: Path, vth: Callable[..., Any]) -> None:
    path = table(home / "inst.csv", SECTORS)
    exp = home / "exp.yaml"
    exp.write_text(
        f"alpha: inst_hold\ndata: {DATASET}\nprofile: {PROFILE}\ninstruments: {path}\n"
        "grid:\n  w: [0.2, 0.3]\nmin_trades: 0\nbacktest:\n  check: false\n"
        "risk:\n  max_sector_weight: 0.3\n"
    )
    code, out = vth("optimize", "--config", str(exp))
    assert code == 0, out
    exp.write_text(f"alpha: inst_hold\ndata: {DATASET}\ninstruments: [{path}]\ngrid: {{}}\n")
    code, out = vth("optimize", "--config", str(exp))
    assert out["error"]["code"] == "CONFIG_ERROR" and "instruments" in out["error"]["message"]


# ---- the header and rows of a file ------------------------------------------------------------

#: Cell values the header errors must never repeat.
CELLS = ("500", "4242", "AAA")

HEADERS: dict[str, tuple[str, str]] = {
    "repeated size column": (
        "symbol,lot_size,lot_size\nAAA,4242,500\n",
        "column 'lot_size' appears 2 times",
    ),
    "repeated extra column": ("symbol,note,note\nAAA,4242,500\n", "column 'note' appears 2 times"),
    "repeated symbol column": ("symbol,symbol\nAAA,500\n", "column 'symbol' appears 2 times"),
    "two unnamed columns": ("symbol,,\nAAA,4242,500\n", "column '' appears 2 times"),
    "size with a leading space": (
        "symbol,lot_size, lot_size\nAAA,4242,500\n",
        "column ' lot_size' looks like 'lot_size'",
    ),
    "symbol with a leading space": (
        "symbol, symbol\nAAA,500\n",
        "column ' symbol' looks like 'symbol'",
    ),
    "size in another case": (
        "symbol,Lot_Size\nAAA,500\n",
        "column 'Lot_Size' looks like 'lot_size'",
    ),
    "symbol in another case": ("Symbol,lot_size\nAAA,500\n", "column 'Symbol' looks like 'symbol'"),
    "sector with spaces": ("symbol, Sector \nAAA,500\n", "column ' Sector ' looks like 'sector'"),
    "spaced words": (
        "symbol,Min Notional\nAAA,500\n",
        "column 'Min Notional' looks like 'min_notional'",
    ),
    "tick_size in another case": ("symbol,TICK_SIZE\nAAA,500\n", "looks like 'tick_size'"),
    "short row": ("symbol,lot_size\nAAA\n", "line 2 has 1 fields, the header has 2"),
    "long row": ("symbol,lot_size\nAAA,4242,500\n", "line 2 has 3 fields, the header has 2"),
    "not utf-8": ("symbol,sector\nAAA,caf\xe9\n", "is not UTF-8 text"),
    "nul byte": ("symbol,lot_size\nAAA,4\x0042\n", "is not a valid CSV file"),
}


@pytest.mark.parametrize("case", sorted(HEADERS))
def test_a_bad_header_or_row_is_a_config_error(home: Path, case: str) -> None:
    text, message = HEADERS[case]
    path = home / "header.csv"
    path.write_bytes(text.encode("latin-1"))
    with pytest.raises(ConfigError, match=message) as caught:
        instruments_service.read_instruments(path)
    shown = str(caught.value).replace(str(path), "")
    assert not any(cell in shown for cell in CELLS if cell not in message), shown


def test_header_problems_are_config_errors_through_the_command(
    home: Path, vth: Callable[..., Any]
) -> None:
    for name, (text, _) in sorted(HEADERS.items()):
        path = home / "h.csv"
        path.write_bytes(text.encode("latin-1"))
        code, out = vth("backtest", *run_args(path))
        assert code != 0 and out["error"]["code"] == "CONFIG_ERROR", (name, out)


def test_allowed_header_shapes(home: Path) -> None:
    cases = {
        "bom": "﻿symbol,lot_size\nAAA,7\n",
        "crlf": "symbol,lot_size\r\nAAA,7\r\n",
        "quoted": '"symbol","lot_size"\n"AAA","7"\n',
        "one unnamed column": "symbol,lot_size,\nAAA,7,\n",
        "other extra columns": "symbol,lot_size,Note,LOT\nAAA,7,x,y\n",
        "blank lines": "symbol,lot_size\n\nAAA,7\n\n",
    }
    for name, text in cases.items():
        path = home / f"{name.replace(' ', '_')}.csv"
        path.write_text(text, encoding="utf-8")
        out = instruments_service.read_instruments(path)
        assert out["rows"] == {"AAA": {"lot_size": 7.0}}, name


def _parquet_with_two(path: Path, name: str) -> None:
    """A Parquet file with two columns named ``name`` (polars cannot write one: the footer of a
    file with a placeholder name is patched, same length)."""
    buffer = io.BytesIO()
    placeholder = name[:-1] + "#"
    pl.DataFrame({"symbol": ["AAA"], placeholder: [500.0], name: [4242.0]}).write_parquet(buffer)
    path.write_bytes(buffer.getvalue().replace(placeholder.encode(), name.encode()))


def test_parquet_header_problems(home: Path) -> None:
    path = home / "dup.parquet"
    _parquet_with_two(path, "lot_size")
    with pytest.raises(ConfigError, match="more than one column named 'lot_size'") as caught:
        instruments_service.read_instruments(path)
    assert "500" not in str(caught.value) and "4242" not in str(caught.value)
    path = home / "case.parquet"
    pl.DataFrame({"symbol": ["AAA"], "Lot_Size": [500.0]}).write_parquet(path)
    with pytest.raises(ConfigError, match="column 'Lot_Size' looks like 'lot_size'"):
        instruments_service.read_instruments(path)
    path = home / "cat.parquet"
    pl.DataFrame(
        {"symbol": ["AAA"], "sector": ["x"]},
        schema={"symbol": pl.Categorical, "sector": pl.Categorical},
    ).write_parquet(path)
    assert instruments_service.read_instruments(path)["rows"] == {"AAA": {"sector": "x"}}


# ---- the sector warning in plain output -------------------------------------------------------

WARNED = "max_sector_weight does not apply to 2 symbols with no sector: BBB, CCC."


@pytest.fixture
def plain(home: Path, typed: Callable[[list[str]], None]) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        typed([*args, "--home", str(home)])
        return runner.invoke(app, [*args, "--home", str(home)])

    return run


def _schema_problems(envelope: dict[str, Any]) -> list[str]:
    from jsonschema import Draft202012Validator

    schemas = Path(__file__).resolve().parents[2] / "vector_trading" / "cli" / "schemas"
    schema = json.loads((schemas / f"{envelope['schema']}.json").read_text("utf-8"))
    return [e.message for e in Draft202012Validator(schema).iter_errors(envelope)]


def test_the_sector_warning_is_in_plain_and_json_output(
    home: Path, plain: Callable[..., Any], vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = table(home / "part.csv", [{"symbol": "AAA", "sector": "x"}])
    risk = ["--risk", json.dumps({"max_sector_weight": 0.3})]
    sweep = ["-g", "w=[0.2,0.3]", "--min-trades", "0"]
    out = plain("backtest", *run_args(path), *risk)
    assert out.exit_code == 0 and WARNED in out.stdout, out.stdout
    out = plain("compare", *run_args(path), *risk, "--benchmark", "none")
    assert out.exit_code == 0 and WARNED in out.stdout, out.stdout
    monkeypatch.setenv("VT_MAX_JOBS", "1")
    new = plain("optimize", *run_args(path), *risk, *sweep, "--jobs", "3")
    assert new.exit_code == 0 and WARNED in new.stdout, new.stdout
    assert "--jobs 3 is above VT_MAX_JOBS=1" in new.stdout
    reused = plain("optimize", *run_args(path), *risk, *sweep)
    assert reused.exit_code == 0 and "reused run" in reused.stderr, reused.stderr
    assert WARNED in reused.stdout, reused.stdout
    for command, extra in (
        ("backtest", []),
        ("compare", ["--benchmark", "none"]),
        ("optimize", sweep),
        ("optimize", [*sweep, "--rerun"]),
    ):
        code, envelope = vth(command, *run_args(path), *risk, *extra)
        assert code == 0 and _schema_problems(envelope) == [], (command, envelope)
        assert WARNED in json.dumps(envelope), command


def test_no_warning_without_the_cap(home: Path, plain: Callable[..., Any]) -> None:
    path = table(home / "part.csv", [{"symbol": "AAA", "sector": "x"}])
    for command, extra in (("compare", ["--benchmark", "none"]), ("optimize", ["-g", "w=[0.2]"])):
        out = plain(command, *run_args(path), *extra)
        assert out.exit_code == 0 and "max_sector_weight" not in out.stdout, (command, out.stdout)


# ---- quotes and line ends: no row is merged or dropped ----------------------------------------

#: Cell values the quote errors must never repeat.
QUOTED_CELLS = ("tech", "bank", "500")

QUOTES: dict[str, tuple[str, str]] = {
    "unterminated quote hides rows": (
        'symbol,lot_size,sector\nA,1,"tech\nB,500,bank\nC,500,bank\n',
        "the record that starts on line 2 has a quoted value that is never closed",
    ),
    "unterminated quote at the end": (
        'symbol,sector\nA,"tech',
        "the record that starts on line 2 has a quoted value that is never closed",
    ),
    "text after a closing quote": (
        'symbol,sector\nA,"te"ch\n',
        "the record that starts on line 2 has text after a closing quote",
    ),
    "space after a closing quote": (
        'symbol,sector\nA,"tech" \nB,bank\n',
        "the record that starts on line 2 has text after a closing quote",
    ),
    "closed quote hides rows in sector": (
        'symbol,lot_size,sector\nA,1,"tech\nB,500,bank"\n',
        "sector of 'A' holds a line break",
    ),
    "closed quote hides rows in symbol": (
        'symbol,lot_size\n"A\nB",500\n',
        "line 2: a symbol holds a line break",
    ),
    "short row after a multi-line record": (
        'symbol,lot_size,note\nA,1,"x\ny"\nB,500\n',
        "line 4 has 2 fields, the header has 3",
    ),
}


@pytest.mark.parametrize("case", sorted(QUOTES))
def test_a_broken_quote_is_a_config_error(home: Path, case: str) -> None:
    text, message = QUOTES[case]
    path = home / "quotes.csv"
    path.write_text(text, encoding="utf-8", newline="")
    with pytest.raises(ConfigError, match=message) as caught:
        instruments_service.read_instruments(path)
    shown = str(caught.value).replace(str(path), "")
    assert not any(cell in shown for cell in QUOTED_CELLS), shown


def test_valid_quotes_and_line_ends_keep_every_row(home: Path) -> None:
    want = {"A": {"sector": "x", "lot_size": 7.0}, "B": {"sector": "y", "lot_size": 2.0}}
    cases = {
        "lf": "symbol,sector,lot_size\nA,x,7\nB,y,2\n",
        "crlf": "symbol,sector,lot_size\r\nA,x,7\r\nB,y,2\r\n",
        "cr": "symbol,sector,lot_size\rA,x,7\rB,y,2\r",
        "no final line end": "symbol,sector,lot_size\nA,x,7\nB,y,2",
        "quoted comma and newline": 'symbol,sector,lot_size,note\nA,x,7,"a,b"\nB,y,2,"c\r\nd"\n',
        "escaped quote": 'symbol,sector,lot_size,note\nA,x,7,"say ""hi"""\nB,y,2,\n',
        "quoted values": '"symbol","sector","lot_size"\n"A","x","7"\n"B","y","2"\n',
    }
    for name, text in cases.items():
        path = home / "ends.csv"
        path.write_text(text, encoding="utf-8", newline="")
        assert instruments_service.read_instruments(path)["rows"] == want, name


@pytest.mark.parametrize("char", ["\u2028", "\u2029", "\x85", "\x1c", "\x1e", "\x0b", "\x0c"])
def test_unicode_line_separators_are_text_not_line_ends(home: Path, char: str) -> None:
    path = home / "sep.csv"
    text = f'symbol,sector,lot_size,note\nA,te{char}ch,7,"n{char}o"\nB,"ba{char}nk",2,x\n'
    path.write_text(text, encoding="utf-8", newline="")
    rows = instruments_service.read_instruments(path)["rows"]
    assert rows == {
        "A": {"sector": f"te{char}ch", "lot_size": 7.0},
        "B": {"sector": f"ba{char}nk", "lot_size": 2.0},
    }


# ---- what the reader opens: a regular file, at most MAX_BYTES ---------------------------------


def test_the_size_cap_is_64_mib() -> None:
    assert instruments_service.MAX_BYTES == 64 * 1024 * 1024


@pytest.mark.parametrize("suffix", [".csv", ".parquet"])
def test_a_file_over_the_cap_is_refused(home: Path, suffix: str) -> None:
    path = home / f"big{suffix}"
    with path.open("wb") as handle:
        handle.truncate(instruments_service.MAX_BYTES + 1)  # sparse: no disk used
    with pytest.raises(ConfigError, match="larger than 64 MiB"):
        instruments_service.read_instruments(path)


def test_the_cap_counts_the_bytes_read_not_the_stat_size(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    status = Path("/proc/self/status")
    if not status.is_file() or status.stat().st_size != 0:
        pytest.skip("needs a /proc file whose stat size is 0")
    link = home / "proc.csv"
    link.symlink_to(status)
    monkeypatch.setattr(instruments_service, "MAX_BYTES", 100)
    with pytest.raises(ConfigError, match="larger than"):
        instruments_service.read_instruments(link)


def _writer(path: Path) -> threading.Thread:
    """A writer that opens ``path`` and closes it at once, so no read of the FIFO can hang."""

    def write() -> None:
        with path.open("wb"):
            pass

    thread = threading.Thread(target=write, daemon=True)
    thread.start()
    return thread


@pytest.mark.parametrize("target", ["fifo", "/dev/zero", "/dev/null"])
@pytest.mark.parametrize("suffix", [".csv", ".parquet"])
def test_only_a_regular_file_is_read(home: Path, target: str, suffix: str) -> None:
    path = home / f"special{suffix}"
    writer = None
    if target == "fifo":
        os.mkfifo(path)
        writer = _writer(path)
    else:
        if not Path(target).exists():
            pytest.skip(f"{target} is missing")
        path.symlink_to(target)
    try:
        with pytest.raises(ConfigError, match="is not a regular file"):
            instruments_service.read_instruments(path)
    finally:
        if writer is not None:
            # Release the writer if the reader never opened the FIFO. The read end stays open
            # until the writer ends: a writer thread that starts late (a loaded machine) would
            # otherwise open the FIFO after this end closed and block with no reader.
            release = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            try:
                writer.join(timeout=10)
            finally:
                os.close(release)
            assert not writer.is_alive()


def test_a_link_to_a_regular_file_is_read(home: Path) -> None:
    real = table(home / "real.csv", LOT)
    link = home / "link.csv"
    link.symlink_to(real)
    assert instruments_service.read_instruments(link)["rows"] == {"AAA": {"lot_size": 7.0}}


# ---- who may name a table: only a person's own command line, as an outside --profile ----------

#: The refusal of ``--instruments`` and of the experiment key, for every caller but a local one.
FLAG_REFUSED = "--instruments is read only on a command a person types on their own terminal"
KEY_REFUSED = "the experiment key 'instruments' is read only when a person types --config"

# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it.
TERMINAL = """\
import os, pty, signal, sys
pid, fd = pty.fork()
if pid == 0:
    os.execv(sys.argv[1], sys.argv[1:])
signal.signal(signal.SIGTERM, lambda *_: os.kill(pid, signal.SIGTERM))
while True:
    try:
        chunk = os.read(fd, 65536)
    except OSError:
        break
    if not chunk:
        break
    os.write(1, chunk)
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""

# A program that starts vth as its child, as the terminal UI and the desktop app do.
CHILD = "import subprocess, sys; sys.exit(subprocess.run(sys.argv[1:]).returncode)"

VTH = str(Path(sys.executable).parent / "vth")


def _env(home: Path, **extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("VT_") and k not in {"HOME", "XDG_CONFIG_HOME"}
    }
    return {**env, "VT_HOME": str(home), "HOME": str(home), **extra}


def _terminal(
    home: Path, *args: str, via: tuple[str, ...] = (), **extra: str
) -> subprocess.CompletedProcess[str]:
    """``vth <args> --json --quiet`` typed on a terminal (``via`` starts it as a child)."""
    command = [sys.executable, "-c", TERMINAL, *via, VTH, *args, "--json", "--quiet"]
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        env=_env(home, **extra),
        cwd=home,
        stdin=subprocess.DEVNULL,
        timeout=180,
    )


def _no_terminal(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """``vth <args> --json`` started by a script: a new session, so no terminal at all."""
    return subprocess.run(
        [VTH, *args, "--json", "--quiet"],
        capture_output=True,
        text=True,
        env=_env(home),
        cwd=home,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        timeout=180,
    )


def _envelope(result: subprocess.CompletedProcess[str]) -> Any:
    lines = [line.strip() for line in result.stdout.splitlines()]
    return json.loads([line for line in lines if line.startswith('{"ok"')][-1])


def _writers(path: Path, stop: threading.Event) -> threading.Thread:
    """Writers that open and close the FIFO ``path`` until ``stop``, so no read of it hangs."""

    def write() -> None:
        while not stop.is_set():
            with path.open("wb"):
                pass

    thread = threading.Thread(target=write, daemon=True)
    thread.start()
    return thread


def _secret_table(home: Path) -> Path:
    """A valid table whose sector cells hold :data:`MARKER`, so a leak is visible."""
    return table(home / "secret.csv", [{"symbol": "AAA", "lot_size": 7, "sector": MARKER}])


def _refused(out: Any, message: str = FLAG_REFUSED) -> None:
    assert out["ok"] is False, out
    assert out["error"]["code"] == "CONFIG_ERROR", out["error"]
    assert message in out["error"]["message"], out["error"]
    assert MARKER not in json.dumps(out)


def _settings_of(home: Path) -> Settings:
    return Settings(
        home=home, data_dir=home / "data", alphas_dir=home / "alphas",
        profiles_dir=home / "profiles", db_path=home / "data" / "vt.sqlite", max_jobs=1,
        max_upload_mb=10,
    )  # fmt: skip


def _boom_args(path: Path) -> list[str]:
    """Run arguments with an alpha that fails if it runs, so a refusal is seen to come first."""
    args = ["-a", "inst_boom", "-d", DATASET, "-p", PROFILE, "--config", json.dumps(CONFIG)]
    return [*args, "--instruments", str(path)]


def test_a_call_that_is_not_local_is_refused_without_touching_the_file(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A CliRunner call is not this process's typed command line: refused for every file."""
    opened: list[str] = []
    real = instruments_service.read_instruments
    monkeypatch.setattr(
        instruments_service, "read_instruments", lambda p: opened.append(str(p)) or real(p)
    )
    locked = table(home / "locked.csv", LOT)
    locked.chmod(0)
    fifo = home / "fifo.csv"
    os.mkfifo(fifo)
    stop = threading.Event()
    writer = _writers(fifo, stop)
    files = [_secret_table(home), home / "missing.csv", locked, fifo, home / "data"]
    runner = CliRunner()
    messages = set()
    try:
        for command in ("backtest", "compare", "optimize"):
            for path in files:
                argv = [command, *_boom_args(path), "--home", str(home), "--json"]
                out = json.loads(runner.invoke(app, argv).stdout)
                _refused(out)
                messages.add(out["error"]["message"])
    finally:
        stop.set()
        while writer.is_alive():
            os.close(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK))
            writer.join(timeout=0.1)
    assert len(messages) == 1, messages
    assert opened == []
    assert runs(_settings_of(home)) == 0


def test_the_gateway_is_refused_even_when_the_terminal_typed_the_path(
    home: Path, typed: Callable[[list[str]], None]
) -> None:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    path = _secret_table(home)
    exp = home / "exp.yaml"
    exp.write_text(f"alpha: inst_boom\ndata: {DATASET}\ninstruments: {path}\ngrid: {{}}\n")
    shared = runner.Shared(_settings_of(home))
    for argv, message in (
        (["backtest", *_boom_args(path), "--json"], FLAG_REFUSED),
        (["compare", *_boom_args(path), "--json"], FLAG_REFUSED),
        (["optimize", *_boom_args(path), "--json"], FLAG_REFUSED),
        (["optimize", "--config", str(exp), "--json"], KEY_REFUSED),
    ):
        typed(argv)  # the same argv on this terminal: the gateway call still wins
        _refused(runner.run_in_process(root_command(), argv, shared=shared), message)
    assert runs(_settings_of(home)) == 0


def test_a_bot_is_refused(home: Path, typed: Callable[[list[str]], None]) -> None:
    path = _secret_table(home)
    argv = ["backtest", *_boom_args(path), "--home", str(home), "--json"]
    typed(argv)
    os.environ["VT_BOT_ID"] = "father"
    try:
        out = json.loads(CliRunner().invoke(app, argv).stdout)
    finally:
        del os.environ["VT_BOT_ID"]
    _refused(out)
    assert runs(_settings_of(home)) == 0


def test_a_bot_on_a_real_terminal_is_refused(home: Path) -> None:
    path = _secret_table(home)
    assert _no_terminal(home, "bots", "list").returncode == 0  # creates the Father bot
    result = _terminal(home, "backtest", *_boom_args(path), VT_BOT_ID="father")
    assert result.returncode != 0, result.stdout + result.stderr
    _refused(_envelope(result))
    assert MARKER not in result.stderr
    assert runs(_settings_of(home)) == 0


def test_a_script_without_a_terminal_is_refused(home: Path) -> None:
    path = _secret_table(home)
    result = _no_terminal(home, "backtest", *_boom_args(path))
    assert result.returncode == 1, result.stdout + result.stderr
    _refused(_envelope(result))
    assert MARKER not in result.stderr


def test_a_program_that_starts_vth_on_a_terminal_is_refused(home: Path) -> None:
    path = _secret_table(home)
    result = _terminal(home, "backtest", *_boom_args(path), via=(sys.executable, "-c", CHILD))
    assert result.returncode == 1, result.stdout + result.stderr
    _refused(_envelope(result))
    assert runs(_settings_of(home)) == 0


def test_the_server_never_reads_a_table(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.services import completion

    monkeypatch.setattr(completion, "warm_up", lambda: None)
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    opened: list[str] = []
    real = instruments_service.read_instruments
    monkeypatch.setattr(
        instruments_service, "read_instruments", lambda p: opened.append(str(p)) or real(p)
    )
    path = _secret_table(home)
    settings = _settings_of(home).ensure()
    headers = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
    with TestClient(create_app(settings, scheduler=False)) as client:
        cli = client.post(
            "/api/v1/cli",
            json={"argv": ["backtest", *_boom_args(path), "--json"]},
            headers=headers,
        ).json()
        started = client.post(
            "/api/v1/backtests",
            json={"alpha": "inst_hold", "dataset": DATASET, "profile": PROFILE,
                  "config": CONFIG, "instruments": str(path), "save": True},
            headers=headers,
        )  # fmt: skip
        job_id = started.json()["job_id"]
        import time

        deadline = time.monotonic() + 60
        job: dict[str, Any] = {}
        while time.monotonic() < deadline:
            job = client.get(f"/api/v1/jobs/{job_id}", headers=headers).json()
            if job.get("state") not in ("queued", "running"):
                break
            time.sleep(0.1)
    _refused(cli)
    # The REST request has no instruments field: the key is dropped and no file is read.
    assert job.get("state") == "succeeded", job
    assert MARKER not in json.dumps(job)
    assert opened == []
    with sqlite3.connect(settings.db_path) as db:
        configs = [row[0] for row in db.execute("SELECT config_json FROM runs")]
    assert configs and all("instruments" not in json.loads(c) for c in configs)


def test_the_phone_gateway_refuses_the_commands(home: Path) -> None:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.server.remote import RemoteConfig, RemoteState

    path = _secret_table(home)
    settings = _settings_of(home).ensure()
    app_ = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    with TestClient(app_) as client:
        state: RemoteState = app_.state.remote
        code = state.store.create_code(ttl_seconds=300).code
        token = client.post(
            "/api/v1/remote/pair", json={"code": code, "device_name": "phone", "platform": "ios"}
        ).json()["token"]
        for command in ("backtest", "compare", "optimize"):
            answer = client.post(
                "/api/v1/cli",
                headers={"Authorization": f"Bearer {token}"},
                json={"argv": [command, *_boom_args(path), "--json"]},
            )
            assert answer.status_code == 403, answer.text
            assert answer.json()["error"]["kind"] == "FORBIDDEN_COMMAND"
            assert MARKER not in answer.text
    assert runs(_settings_of(home)) == 0


def test_a_person_on_a_real_terminal_may_name_a_table(home: Path) -> None:
    path = table(home / "inst.csv", LOT)
    run = ["-a", "inst_hold", "-d", DATASET, "-p", PROFILE, "--config", json.dumps(CONFIG)]
    result = _terminal(home, "backtest", *run, "--instruments", str(path))
    assert result.returncode == 0, result.stdout + result.stderr
    run_id = _envelope(result)["data"]["run_id"]
    store = Store(home / "data" / "vt.sqlite")
    assert all(multiple_of(q, 7.0) for q in fills(store.get_series(run_id, "trades"), "AAA"))
    for command, extra in (("compare", ["--benchmark", "none"]), ("optimize", ["-g", "w=[0.3]"])):
        result = _terminal(home, command, *run, *extra, "--instruments", str(path))
        assert result.returncode == 0, (command, result.stdout + result.stderr)


def test_a_person_on_a_real_terminal_may_use_the_experiment_key(home: Path) -> None:
    path = table(home / "inst.csv", SECTORS)
    exp = home / "exp.yaml"
    exp.write_text(
        f"alpha: inst_hold\ndata: {DATASET}\nprofile: {PROFILE}\ninstruments: {path}\n"
        "grid:\n  w: [0.3]\nmin_trades: 0\nbacktest:\n  check: false\n"
        "risk:\n  max_sector_weight: 0.3\n"
    )
    result = _terminal(home, "optimize", "--config", str(exp))
    assert result.returncode == 0, result.stdout + result.stderr
    assert _envelope(result)["data"]["failed"] == []
    for refused in (
        _terminal(home, "optimize", "--config", str(exp), via=(sys.executable, "-c", CHILD)),
        _no_terminal(home, "optimize", "--config", str(exp)),
    ):
        assert refused.returncode == 1, refused.stdout + refused.stderr
        _refused(_envelope(refused), KEY_REFUSED)


def test_the_key_needs_the_experiment_file_typed(
    home: Path, typed: Callable[[list[str]], None]
) -> None:
    path = _secret_table(home)
    exp = home / "exp.yaml"
    exp.write_text(f"alpha: inst_boom\ndata: {DATASET}\ninstruments: {path}\ngrid: {{}}\n")
    argv = ["optimize", "--config", str(exp), "--home", str(home), "--json"]
    typed(["optimize", "--config", "other.yaml", "--home", str(home), "--json"])
    _refused(json.loads(CliRunner().invoke(app, argv).stdout), KEY_REFUSED)
    typed(["optimize", str(path), "--home", str(home), "--json"])  # the table typed, not --config
    _refused(json.loads(CliRunner().invoke(app, argv).stdout), KEY_REFUSED)


def test_the_flag_needs_its_own_value_typed(home: Path, typed: Callable[[list[str]], None]) -> None:
    path = _secret_table(home)
    argv = ["backtest", *_boom_args(path), "--home", str(home), "--json"]
    typed(["backtest", *_boom_args(home / "other.csv"), "--home", str(home), "--json"])
    _refused(json.loads(CliRunner().invoke(app, argv).stdout))


def test_commands_without_a_table_are_unchanged_for_every_caller(home: Path) -> None:
    from vector_trading.cli import runner
    from vector_trading.cli.main import root_command

    run = ["-a", "inst_hold", "-d", DATASET, "-p", PROFILE, "--config", json.dumps(CONFIG)]
    answer = runner.run_in_process(
        root_command(), ["backtest", *run, "--json"], shared=runner.Shared(_settings_of(home))
    )
    assert answer["ok"] is True, answer
    out = json.loads(
        CliRunner().invoke(app, ["backtest", *run, "--home", str(home), "--json"]).stdout
    )
    assert out["ok"] is True, out
    result = _no_terminal(home, "backtest", *run)
    assert result.returncode == 0, result.stdout + result.stderr
