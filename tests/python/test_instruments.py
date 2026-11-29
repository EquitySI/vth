"""The instruments table (Spec 03 section 2): ``--instruments PATH`` reaches the simulator.

Per-symbol ``lot_size``, ``min_qty`` and ``min_notional`` override the profile defaults, the
``sector`` column drives ``max_sector_weight``, a missing column a feature needs is a
``ConfigError`` before the alpha runs and before a run is stored, and a row for a symbol the
dataset does not have is ignored. The table is part of ``config_hash`` by content.
"""

from __future__ import annotations

import io
import json
import sqlite3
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


SECRET = "s3cret-cell"  # noqa: S105 - a marker cell, not a password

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
    assert SECRET not in str(caught.value)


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
        assert SECRET not in str(caught.value)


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
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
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
