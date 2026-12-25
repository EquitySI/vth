"""Every command group: a text form, a --json envelope and the main error paths (Spec 28 CLI-05)."""

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tests.cli.conftest import Out  # noqa: F401  (type of the fixture results)

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"


@pytest.fixture
def ready(pbt: Callable[..., Any], home: Path) -> Callable[..., Any]:
    """A home with the sample panel and the sample_momentum alpha."""
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    assert pbt("data", "sample", "--bars", "1200").code == 0
    return pbt


def ok(out: Any) -> dict[str, Any]:
    assert out.code == 0, out.stderr + out.stdout
    envelope = out.json()
    assert envelope["ok"] is True
    return envelope["data"]


# -- backtest and risk ----------------------------------------------------------------------------


def test_backtest_text_and_json(ready: Callable[..., Any]) -> None:
    text = ready("backtest", "-a", "sample_momentum", "-d", "sample_panel")
    assert text.code == 0 and "total_return" in text.stdout and "{" not in text.stdout
    data = ok(ready("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json"))
    assert (
        len(data["run_id"]) == 16
        and set(data["run_id"]) <= set("0123456789abcdef")
        and "total_return" in data["metrics"]
    )


def test_risk_controls_are_applied_and_recorded(ready: Callable[..., Any]) -> None:
    data = ok(
        ready(
            "backtest",
            "-a",
            "sample_momentum",
            "-d",
            "sample_panel",
            "--stop-loss",
            "0.02",
            "--max-drawdown",
            "0.1",
            "--json",
        )
    )
    types = {e["type"] for e in data["events"]}
    assert "STOP" in types or "BREAKER" in types
    assert data["diagnostics"]["rule_counts"]


def test_a_bad_risk_value_is_a_config_error(ready: Callable[..., Any]) -> None:
    out = ready(
        "backtest", "-a", "sample_momentum", "-d", "sample_panel", "--stop-loss", "5", "--json"
    )
    assert out.code == 1
    assert out.json()["error"]["code"] == "CONFIG_ERROR"


def test_unknown_alpha_exit_code_and_text_error(ready: Callable[..., Any]) -> None:
    out = ready("backtest", "-a", "nope", "-d", "sample_panel")
    assert out.code == 1 and "ALPHA_NOT_FOUND" in out.stderr and out.stdout == ""


def test_ndjson_ends_with_result_and_percent_never_decreases(ready: Callable[..., Any]) -> None:
    events = ready("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--ndjson").lines()
    assert events[0] == {"event": "start", "command": "backtest"}
    assert events[-1]["event"] == "result" and events[-1]["ok"] is True
    percents = [e["percent"] for e in events if e["event"] == "progress"]
    assert percents == sorted(percents) and max(percents) < 100


def test_check_passes_for_a_causal_alpha(ready: Callable[..., Any]) -> None:
    data = ok(ready("check", "-a", "sample_momentum", "-d", "sample_panel", "--json"))
    assert data["ok"] is True


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it, so
# it is a person's own local call (issue 456). Its standard output and error stay this
# process's pipes.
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

    from tests.cli.conftest import Out as Result

    def run(*args: str) -> Result:
        environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        done = subprocess.run(
            [sys.executable, "-c", TERMINAL, vth, *args, "--home", str(home)],
            capture_output=True,
            text=True,
            env=environ,
            stdin=subprocess.DEVNULL,
            timeout=600,
        )
        return Result(done.returncode, done.stdout, done.stderr)

    return run


def test_the_guard_blocks_a_whole_column_statistic(
    ready: Callable[..., Any], local: Callable[..., Any], home: Path
) -> None:
    leaky = home / "leaky.py"
    leaky.write_text(
        "from vector_trading import DataFrame, Series, register_alpha\n\n"
        "@register_alpha(name='leaky')\n"
        "def leaky(df: DataFrame) -> Series:\n"
        "    return df['close'] / df['close'].mean() - 1\n"
    )
    out = local("check", "--source", str(leaky), "-a", "leaky", "-d", "sample_panel", "--json")
    assert out.code == 1
    assert out.json()["error"]["code"] == "BANNED_METHOD"


def test_a_failed_check_exits_3(ready: Callable[..., Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from vector_trading.services import check

    monkeypatch.setattr(
        check,
        "check_alpha",
        lambda settings, request: {
            "alpha": "x",
            "causal": False,
            "rows_checked": 10,
            "cuts": [0.5],
            "message": "The alpha uses future data.",
            "mismatches": [{"symbol": "A", "datetime": "t", "with_future": 1.0, "without": 0.0}],
        },
    )
    out = ready("check", "-a", "sample_momentum", "-d", "sample_panel", "--json")
    assert out.code == 3
    assert out.json()["data"]["ok"] is False


def test_compare_has_three_variants(ready: Callable[..., Any]) -> None:
    data = ok(
        ready(
            "compare",
            "-a",
            "sample_momentum",
            "-d",
            "sample_panel",
            "--stop-loss",
            "0.03",
            "--json",
        )
    )
    assert set(data["variants"]) == {"raw", "managed", "benchmark"}


def test_optimize_ranks_and_previews(ready: Callable[..., Any]) -> None:
    preview = ok(
        ready(
            "optimize",
            "-a",
            "sample_momentum",
            "-d",
            "sample_panel",
            "-g",
            "lookback=10..20:5",
            "--preview",
            "--json",
        )
    )
    assert preview["combinations"] == 3
    data = ok(
        ready(
            "optimize",
            "-a",
            "sample_momentum",
            "-d",
            "sample_panel",
            "-g",
            "lookback=10..20:10",
            "--top",
            "2",
            "--json",
        )
    )
    assert (
        len(data["run_id"]) == 16
        and set(data["run_id"]) <= set("0123456789abcdef")
        and len(data["steps"]) == 2
    )


# -- runs -----------------------------------------------------------------------------------------


def test_runs_list_show_export_compare_delete(ready: Callable[..., Any]) -> None:
    a = ok(ready("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json"))["run_id"]
    b = ok(
        ready(
            "backtest",
            "-a",
            "sample_momentum",
            "-d",
            "sample_panel",
            "--stop-loss",
            "0.03",
            "--json",
        )
    )["run_id"]
    listed = ok(ready("runs", "list", "--json"))
    assert listed["total"] == 2
    assert "Run" in ready("runs", "list").stdout
    assert ok(ready("runs", "show", a, "--json"))["run"]["id"] == a
    csv_out = ready("runs", "export", a, "--what", "trades")
    assert csv_out.stdout.startswith("datetime,symbol,side")
    assert "total_return" in ready("runs", "compare", a, b).stdout
    assert ok(ready("runs", "delete", a, "--yes", "--json"))["deleted"] == a
    assert ready("runs", "show", a).code == 1


# -- alphas, editor, profiles, catalog ------------------------------------------------------------


def test_alpha_lifecycle(ready: Callable[..., Any], home: Path) -> None:
    created = ok(ready("alphas", "new", "demo", "--template", "momentum", "--json"))
    assert Path(created["path"]).name == "demo.py"
    names = {r["name"] for r in ok(ready("alphas", "list", "--json"))["items"]}
    assert {"demo", "sample_momentum"} <= names
    source = ready("alphas", "source", "demo").stdout
    assert "register_alpha" in source
    saved = ok(ready("alphas", "save", "demo", "-", "--json", input=source + "\n# edit\n"))
    assert saved["etag"]
    assert "No problems" in ready("alphas", "validate", "demo").stdout
    assert ready("alphas", "lint", "-", input="x = (\n").code == 1
    assert ok(ready("alphas", "library", "--json"))["items"]
    assert ok(ready("alphas", "suggest-name", "--json"))["name"]
    assert ok(ready("alphas", "delete", "demo", "--json"))["deleted"] == "demo"


def test_editor_completion(ready: Callable[..., Any]) -> None:
    code = "from vector_trading import ta\nta.\n"
    data = ok(
        ready("editor", "complete", "-", "--line", "2", "--column", "3", "--json", input=code)
    )
    assert any("ema" in str(i.get("label")) for i in data["items"])


def test_profiles_and_catalog(ready: Callable[..., Any], home: Path) -> None:
    assert "binance_spot" in ready("profiles", "list").stdout
    assert ok(ready("profiles", "show", "binance_spot", "--json"))["market_id"] == "binance_spot"
    bad = home / "profiles" / "bad.yaml"
    bad.parent.mkdir(exist_ok=True)
    bad.write_text("market_id: x\n")
    out = ready("profiles", "validate", str(bad), "--json")
    assert out.code == 1 and out.json()["data"]["valid"] is False
    assert ok(ready("ta", "list", "-q", "rsi", "--json"))["items"]
    assert "Series" in ready("series-api").stdout


# -- data -----------------------------------------------------------------------------------------


def test_dataset_commands(ready: Callable[..., Any]) -> None:
    listed = ok(ready("data", "list", "--json"))["items"]
    assert listed[0]["id"] == "sample_panel"
    assert "sample_panel" in ready("data", "show", "sample_panel").stdout
    preview = ok(ready("data", "preview", "sample_panel", "--limit", "3", "--json"))
    assert len(preview["rows"]) == 3
    query = ok(
        ready(
            "data",
            "query",
            "sample_panel",
            "--columns",
            "symbol,close",
            "--symbols",
            "BTCUSDT",
            "--limit",
            "2",
            "--json",
        )
    )
    assert query["columns"] == ["symbol", "close"] and len(query["rows"]) == 2
    assert ok(ready("data", "stats", "sample_panel", "--json"))
    assert ok(ready("data", "values", "sample_panel", "symbol", "--json"))["items"]
    ok(ready("data", "sample", "other", "--bars", "100", "--json"))
    merged = ok(ready("data", "merge", "sample_panel", "other", "--save-as", "both", "--json"))
    assert merged
    assert ok(ready("data", "delete", "both", "--json"))["deleted"] == "both"


def test_sources_list(ready: Callable[..., Any]) -> None:
    items = ok(ready("sources", "list", "--json"))["items"]
    assert {"dnse", "binance", "yahoo"} <= {s["id"] for s in items}


def test_ohlcv_catalog_on_an_empty_store(ready: Callable[..., Any]) -> None:
    assert ready("ohlcv", "catalog", "--json").code == 0


# -- the documented command list ------------------------------------------------------------------


def test_every_registered_command_is_in_the_spec() -> None:
    from vector_trading.cli.main import root_command  # noqa: F401  (imports every module)
    from vector_trading.cli.runner import REGISTRY

    spec = (
        Path(__file__).resolve().parents[2] / "specs" / "28_CLI_CORE_AND_CLIENTS.md"
    ).read_text()
    missing = []
    for name in REGISTRY:
        words = name.split()
        group, leaf = (words[0], words[-1])
        if f"`{name}`" in spec or (group in spec and leaf in spec):
            continue
        missing.append(name)
    assert not missing, f"commands missing from specs/28: {missing}"


# -- the rest of the data and run commands --------------------------------------------------------


def test_import_bars_series_and_steps(ready: Callable[..., Any], home: Path) -> None:
    import base64

    csv_text = (home / "data" / "sample_panel.parquet").read_bytes()
    encoded = base64.b64encode(csv_text).decode()
    info = ok(
        ready(
            "data",
            "import",
            "-",
            "--id",
            "copy",
            "--filename",
            "x.parquet",
            "--base64",
            "--json",
            input=encoded,
        )
    )
    assert info["id"] == "copy" and info["rows"] > 0
    assert (
        ready("data", "import", "-", "--id", "bad", "--filename", "x.txt", "--json", input="a").code
        == 1
    )
    bars = ok(
        ready("data", "bars", "sample_panel", "--symbol", "BTCUSDT", "--max-points", "50", "--json")
    )
    assert len(bars["close"]) <= 60 and set(bars) >= {"datetime", "open", "high", "low", "close"}

    run_id = ok(ready("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json"))[
        "run_id"
    ]
    equity = ok(
        ready("runs", "series", run_id, "--what", "equity", "--max-points", "100", "--json")
    )
    assert len(equity["equity"]) <= 120
    trades = ok(ready("runs", "series", run_id, "--what", "trades", "--page-size", "5", "--json"))
    assert trades["total"] > 5 and len(trades["rows"]) == 5
    assert ready("runs", "series", run_id, "--what", "nonsense", "--json").code == 1

    opt = ok(
        ready(
            "optimize",
            "-a",
            "sample_momentum",
            "-d",
            "sample_panel",
            "-g",
            "lookback=10..20:10",
            "--json",
        )
    )["run_id"]
    steps = ok(ready("runs", "steps", opt, "--page-size", "1", "--json"))
    assert steps["total"] == 2 and len(steps["steps"]) == 1
    assert ready("runs", "steps", run_id, "--json").code == 1  # a backtest has no steps


def test_pool_and_editor_help(ready: Callable[..., Any]) -> None:
    ok(ready("alphas", "new", "pooled_two", "--template", "momentum", "--json"))
    for alpha in ("sample_momentum", "pooled_two"):
        ok(ready("backtest", "-a", alpha, "-d", "sample_panel", "--json"))
    pool = ok(ready("alphas", "pool", "sample_momentum", "pooled_two", "--json"))
    assert len(pool["members"]) == 2
    code = "from vector_trading import ta\nta.ts_ema(\n"
    assert "signatures" in ok(
        ready("editor", "signature", "-", "--line", "2", "--column", "11", "--json", input=code)
    )
    assert "contents" in ok(
        ready("editor", "hover", "-", "--line", "2", "--column", "5", "--json", input=code)
    )


def test_every_command_has_working_help(capsys: pytest.CaptureFixture[str]) -> None:
    # The whole tree is built once and answers for every command. ``pbt`` builds all of it again
    # on each call, which made this one test the longest of the suite.
    from vector_trading.cli.main import root_command
    from vector_trading.cli.runner import REGISTRY

    root = root_command()
    assert REGISTRY.complete
    for name in REGISTRY:
        with pytest.raises(SystemExit) as ended:
            root.main(args=[*name.split(), "--help"], prog_name="vth")
        out = capsys.readouterr()
        assert ended.value.code == 0, f"{name}: {out.err}"
        assert out.out, name


# -- metrics, calendar, validate, signal with holdings --------------------------------------------


def test_metrics_list_and_profile_calendar(ready: Callable[..., Any], home: Path) -> None:
    keys = {m["key"] for m in ok(ready("metrics", "list", "--json"))["items"]}
    assert {"total_return", "sharpe_ratio", "max_drawdown"} <= keys
    assert "Meaning" in ready("metrics", "list").stdout
    # binance_spot trades every day; a weekday-only profile skips the weekend
    spot = ok(
        ready(
            "profiles",
            "calendar",
            "binance_spot",
            "--from",
            "2026-03-01",
            "--to",
            "2026-03-07",
            "--json",
        )
    )
    assert spot["count"] == 7
    (home / "profiles").mkdir(exist_ok=True)
    (home / "profiles" / "weekdays.yaml").write_text(
        "market_id: weekdays\ncurrency: USD\ntimezone: UTC\ntrading_sessions: ['09:00-17:00']\n"
        "trading_days_per_year: 252\nallow_short: false\nlot_size: 1\ntaker_fee_bps: 1\n"
        "weekmask: '1111100'\nholidays: ['2026-03-04']\n"
    )
    week = ok(
        ready(
            "profiles",
            "calendar",
            "weekdays",
            "--from",
            "2026-03-01",
            "--to",
            "2026-03-08",
            "--json",
        )
    )
    assert week["days"] == ["2026-03-02", "2026-03-03", "2026-03-05", "2026-03-06"]
    assert (
        ready("profiles", "calendar", "weekdays", "--from", "2026-03-09", "--to", "2026-03-01").code
        == 1
    )


def test_data_validate_accepts_a_panel_and_lists_problems(
    ready: Callable[..., Any], home: Path, local: Callable[..., Any]
) -> None:
    assert ok(ready("data", "validate", "sample_panel", "--json"))["valid"] is True
    bad = home / "bad.csv"
    bad.write_text("datetime,symbol,close\n2024-01-01T00:00:00Z,A,1\n")
    out = local("data", "validate", str(bad), "--json")
    assert out.code == 1
    assert out.json()["data"]["valid"] is False and out.json()["data"]["problems"]


def test_signal_with_holdings_sells_what_the_alpha_no_longer_wants(
    ready: Callable[..., Any], home: Path, local: Callable[..., Any]
) -> None:
    base = ok(ready("signal", "-a", "sample_momentum", "-d", "sample_panel", "--json"))
    held = home / "holdings.csv"
    held.write_text("symbol,qty\nBNBUSDT,50\n")
    with_hold = ok(
        local(
            "signal",
            "-a",
            "sample_momentum",
            "-d",
            "sample_panel",
            "--holdings",
            str(held),
            "--json",
        )
    )
    wanted = {t["symbol"] for t in base["targets"] if t["target_weight"]}
    sells = [i for i in with_hold["intents"] if i["symbol"] == "BNBUSDT" and i["delta_qty"] < 0]
    if "BNBUSDT" not in wanted:
        assert sells, with_hold
    else:
        assert not sells
    bad = home / "bad_holdings.csv"
    bad.write_text("symbol,qty\nNOPE,1\n")
    assert (
        local(
            "signal",
            "-a",
            "sample_momentum",
            "-d",
            "sample_panel",
            "--holdings",
            str(bad),
            "--json",
        ).code
        == 1
    )


def test_signal_with_off_grid_holdings_orders_whole_lots_of_them(
    ready: Callable[..., Any], home: Path, local: Callable[..., Any]
) -> None:
    from decimal import Decimal

    from vector_trading.connectors.models import Constraints, OrderRequest, OrderType, Side

    # Half of equity at most, so that a symbol held at four times its target is partly sold.
    args = ("signal", "-a", "sample_momentum", "-d", "sample_panel")
    args += ("--risk", '{"max_asset_weight": 0.5}', "--json")
    base = ok(ready(*args))
    wanted = {i["symbol"]: i["delta_qty"] for i in base["intents"] if i["delta_qty"] > 0}
    unwanted = sorted(t["symbol"] for t in base["targets"] if not t["target_weight"])
    assert wanted and unwanted, base
    kept = sorted(wanted)[0]
    exited = unwanted[0]
    # Off the 0.00001 grid of binance_spot, as a venue position after a fee in the base asset.
    held = {kept: Decimal(f"{4 * wanted[kept]:.5f}") + Decimal("0.00000003")}
    held[exited] = Decimal("0.07765227")
    holdings = home / "off_grid.csv"
    holdings.write_text("symbol,qty\n" + "".join(f"{s},{q}\n" for s, q in held.items()))
    out = ok(local(*args, "--holdings", str(holdings)))
    orders = {i["symbol"]: i["delta_qty"] for i in out["intents"]}
    assert orders[exited] < 0 and orders[kept] < 0, out
    assert Decimal(str(-orders[kept])) < held[kept], out
    prices = {t["symbol"]: t["price"] for t in out["targets"]}
    for symbol, delta in orders.items():
        constraints = Constraints(
            symbol=symbol,
            tick_size=Decimal("0.01"),
            step_size=Decimal("0.00001"),
            min_qty=Decimal("0.00001"),
            max_qty=Decimal("0"),
            min_notional=Decimal("0"),
        )
        request = OrderRequest(
            client_order_id=f"t-{symbol}",
            symbol=symbol,
            side=Side.BUY if delta > 0 else Side.SELL,
            type=OrderType.MARKET,
            qty=Decimal(str(abs(delta))),
        )
        price = Decimal(str(prices[symbol]))
        assert constraints.ok(request, market_price=price) == [], (symbol, delta)
        if delta < 0 and symbol in held:
            assert Decimal(str(-delta)) <= held[symbol], (symbol, delta)
