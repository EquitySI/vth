"""``alphas setup NAME``: the run setup an alpha declares, read without running it, its checks,
and ``--run``, the matrix of stored backtests.

Every test writes alpha files and a synthetic daily sample panel in a temporary home; nothing is
downloaded. The runs are a handful of backtests on a small panel.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import moved_profiles
import polars as pl
import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.host import child_limits, registry
from vector_trading.services import alpha_setup, alpha_setup_checks, check, check_process
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

SCHEMA = "vt.alphas.setup.v1"

MOMENTUM = '''"""A momentum alpha with a run setup."""

from vector_trading import DataFrame, Series, register_alpha, ta


@register_alpha(
    name="setup_mom",
    lookback=20,
    ranges={{
        "window": {{"min": 5, "max": 40, "step": 5, "grid": [10, 20]}},
        "scale": {{"min": 0.5, "max": 2.0, "step": 0.5}},
    }},
    targets=[{{"venue": "binance", "kind": "spot", "symbol": "{symbol}"}}],
)
def setup_mom(df: DataFrame, window: int = 10, scale: float = 1.0, side: str = "long") -> Series:
    """Buys when the close is above its moving average."""
    return (df["close"] > ta.ts_sma(df["close"], window)) * scale


raise RuntimeError("this module must never be run by alphas setup")
'''

PLAIN = """from vector_trading import DataFrame, Series, register_alpha


@register_alpha("plain", "No declaration")
def plain(df: DataFrame, k: int = 3) -> Series:
    return df["close"] * 0.0
"""


@pytest.fixture(autouse=True)
def own_names() -> Iterator[None]:
    """The registry is global: the test alphas start and end unregistered, whatever other tests
    of the worker registered."""
    names = ("setup_mom", "other", "plain")
    saved = {n: registry.ALPHAS.pop(n) for n in names if n in registry.ALPHAS}
    yield
    for name in names:
        registry.ALPHAS.pop(name, None)
    registry.ALPHAS.update(saved)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in list(os.environ):
        if name.startswith("VT_"):
            monkeypatch.delenv(name)
    home = tmp_path / "vt"
    (home / "alphas").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("VT_HOME", str(home))
    return home


@pytest.fixture
def vth(home: Path) -> Callable[..., Any]:
    runner = CliRunner()

    def run(*args: str) -> Any:
        return runner.invoke(app, [*args, "--home", str(home)])

    return run


@pytest.fixture
def symbol(vth: Callable[..., Any]) -> str:
    """The one symbol of a 120-bar daily sample panel ``panel``."""
    out = vth(
        "data", "sample", "panel", "--symbols", "1", "--bars", "120", "--interval", "1d", "--json"
    )
    assert out.exit_code == 0, out.stdout
    symbols: list[str] = json.loads(out.stdout)["data"]["symbols"]
    return symbols[0]


def _write(home: Path, name: str, text: str) -> None:
    (home / "alphas" / f"{name}.py").write_text(text, encoding="utf-8")


def _data(result: Any) -> dict[str, Any]:
    assert result.exit_code == 0, result.stdout + result.stderr
    document = json.loads(result.stdout)
    assert document["ok"] is True and document["schema"] == SCHEMA
    data: dict[str, Any] = document["data"]
    return data


def _error(result: Any) -> dict[str, Any]:
    assert result.exit_code != 0, result.stdout
    error: dict[str, Any] = json.loads(result.stdout)["error"]
    return error


def _kinds(data: dict[str, Any], severity: str = "refused") -> list[str]:
    return [c["kind"] for c in data["checks"] if c["severity"] == severity]


# ---- the SPEC, read without running ------------------------------------------------------------


def test_the_spec_is_read_from_the_source_without_running_it(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    data = _data(vth("alphas", "setup", "setup_mom", "-d", "panel", "--json"))
    spec = data["spec"]
    assert (
        data["declared"] is True
        and spec["summary"] == "Buys when the close is above its moving average."
    )
    params = {p["name"]: p for p in spec["params"]}
    assert params["window"] == {
        "name": "window", "kind": "int", "default": 10, "choices": None,
        "min": 5, "max": 40, "step": 5, "grid_from": 10, "grid_to": 20,
    }  # fmt: skip
    assert (params["scale"]["min"], params["scale"]["max"], params["scale"]["grid_from"]) == (
        0.5, 2.0, None,
    )  # fmt: skip
    assert params["side"]["min"] is None and params["side"]["kind"] == "str"
    target = spec["targets"][0]
    assert (target["venue"], target["kind"], target["symbol"], target["status"]) == (
        "binance", "spot", symbol, "supported",
    )  # fmt: skip
    assert target["backtest"] is True and target["funding_not_modelled"] is False
    dataset = spec["datasets"][0]
    assert (dataset["name"], dataset["installed"], dataset["symbols"], dataset["bar"]) == (
        "panel", True, [symbol], "1d",
    )  # fmt: skip
    time = spec["time"]
    assert (time["warmup_bars"], time["warmup_derived"], time["bar"]) == (20, True, "1d")
    assert time["start"] == alpha_setup.first_start(time["data_start"], 20, "1d")
    assert spec["symbols"] == [symbol] and spec["chosen_profiles"] == ["binance_spot"]
    assert spec["profiles"][0]["name"] == "binance_spot"
    assert data["checks"] == [] and data["plans"]["grid"]["trials"] == 3
    assert "setup_mom" not in registry.ALPHAS  # the module raises when run: it never ran


def test_an_alpha_that_declares_nothing_answers_declared_false_with_its_signature(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "plain", PLAIN)
    data = _data(vth("alphas", "setup", "plain", "-d", "panel", "--json"))
    assert data["declared"] is False
    assert data["spec"]["summary"] == "No declaration"
    assert [(p["name"], p["default"], p["min"]) for p in data["spec"]["params"]] == [("k", 3, None)]
    assert (
        data["spec"]["symbols"] == [alpha_setup.ALL_SYMBOLS]
        and data["spec"]["time"]["warmup_derived"] is False
    )


def test_without_data_the_setup_is_refused_and_names_the_fix(
    home: Path, vth: Callable[..., Any]
) -> None:
    _write(home, "plain", PLAIN)
    data = _data(vth("alphas", "setup", "plain", "--json"))
    assert _kinds(data) == ["data"] and "--dataset" in data["checks"][0]["text"]


def test_an_unknown_alpha_is_not_found(vth: Callable[..., Any]) -> None:
    assert _error(vth("alphas", "setup", "nope", "--json"))["code"] == "ALPHA_NOT_FOUND"


def test_the_static_read_gives_the_parameters_registration_gives(home: Path, symbol: str) -> None:
    source = MOMENTUM.format(symbol=symbol).rsplit("raise", 1)[0]
    _write(home, "setup_mom", source)
    loaded = registry.load_source(source, "setup_mom.py")[0]
    _path, _text, declared = alpha_setup.locate(load_settings({"VT_HOME": str(home)}), "setup_mom")
    assert declared["params"] == loaded.params
    assert declared["targets"] == loaded.targets
    assert loaded.to_dict()["params"][0]["grid"] == [10, 20]


# ---- the checks ---------------------------------------------------------------------------------


def test_a_value_outside_the_declared_bounds_is_refused(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    data = _data(vth("alphas", "setup", "setup_mom", "-d", "panel", "-P", "window=80", "--json"))
    assert _kinds(data) == ["bounds"]
    assert data["checks"][0]["text"] == "window is 80 but the code allows 5 to 40."
    grid = _data(
        vth("alphas", "setup", "setup_mom", "-d", "panel", "--grid", "window=1..30", "--json")
    )
    assert _kinds(grid) == ["bounds"] and "grid of window" in grid["checks"][0]["text"]


def test_a_start_inside_the_warmup_is_refused(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    spec = _data(vth("alphas", "setup", "setup_mom", "-d", "panel", "--json"))["spec"]
    early = spec["time"]["data_start"]
    data = _data(vth("alphas", "setup", "setup_mom", "-d", "panel", "--from", early, "--json"))
    assert _kinds(data) == ["warmup"]
    assert spec["time"]["start"] in data["checks"][0]["text"]


def test_a_run_with_no_profile_is_refused(home: Path, symbol: str) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    spec = alpha_setup.resolve(load_settings({"VT_HOME": str(home)}), "setup_mom", "panel")
    setup = alpha_setup.setup_of(spec, profiles=[])
    kinds = [c["kind"] for c in alpha_setup_checks.checks(spec, setup, "one")]
    assert kinds == ["profile"]
    assert alpha_setup.plan(spec, setup, "one")["cells"] == 0


def test_a_profile_path_is_refused_and_never_read(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol).rsplit("raise", 1)[0])
    secret = home.parent / "secret.yaml"
    secret.write_text("market_id: secret_profile\n", encoding="utf-8")
    data = _data(vth("alphas", "setup", "setup_mom", "-d", "panel", "-p", str(secret), "--json"))
    assert _kinds(data) == ["profile"] and "secret_profile" not in json.dumps(data)
    error = _error(
        vth("alphas", "setup", "setup_mom", "-d", "panel", "-p", str(secret), "--run", "--json")
    )
    assert error["code"] == "CONFIG_ERROR" and "secret_profile" not in json.dumps(error)


def test_a_perp_profile_says_funding_is_not_modelled_never_zero(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    moved_profiles.put(home / "profiles", "binance_perp")
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    data = _data(vth("alphas", "setup", "setup_mom", "-d", "panel", "-p", "binance_perp", "--json"))
    perp = next(p for p in data["spec"]["profiles"] if p["name"] == "binance_perp")
    assert (perp["perp"], perp["funding_bps"], perp["funding"]) == (True, None, "not modelled")
    assert _kinds(data) == [] and _kinds(data, "flagged") == ["funding"]
    assert "funding not modelled" in data["checks"][0]["text"]


def test_a_data_symbol_that_differs_from_the_target_is_refused_unless_declared(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    other = MOMENTUM.format(symbol="ZZZUSDT").replace("setup_mom", "other")
    _write(home, "other", other)
    refused = _data(vth("alphas", "setup", "other", "-d", "panel", "--json"))
    assert _kinds(refused) == ["symbol"]
    assert refused["checks"][0]["text"].startswith(f"Target ZZZUSDT reads the data of {symbol}")
    declared = other.replace(
        '"symbol": "ZZZUSDT"', f'"symbol": "ZZZUSDT", "data_symbol": "{symbol}"'
    )
    _write(home, "other", declared)
    data = _data(vth("alphas", "setup", "other", "-d", "panel", "--json"))
    assert _kinds(data) == [] and data["spec"]["targets"][0]["declared"] is True


def test_a_venue_the_app_does_not_hold_is_unsupported(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol).replace('"binance"', '"nowhere"'))
    data = _data(vth("alphas", "setup", "setup_mom", "-d", "panel", "--json"))
    assert data["spec"]["targets"][0]["status"] == "unsupported"
    assert _kinds(data) == ["unsupported"]


def test_a_perpetual_leg_without_a_funding_series_is_refused(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    legs = MOMENTUM.format(symbol=symbol).replace(
        f'targets=[{{"venue": "binance", "kind": "spot", "symbol": "{symbol}"}}],',
        f'targets=[{{"venue": "binance", "kind": "perp", "symbol": "{symbol}"}}],\n'
        '    legs=[{"target": "t1", "side": "short", "profile": "binance_perp", "leverage": 5}],',
    )
    moved_profiles.put(home / "profiles", "binance_perp")
    _write(home, "setup_mom", legs)
    data = _data(vth("alphas", "setup", "setup_mom", "-d", "panel", "--json"))
    assert data["spec"]["legs"][0]["bar"] == "1d"
    assert _kinds(data) == ["funding", "leverage"]
    assert "funding not modelled" in data["checks"][0]["text"]
    assert data["plan"]["cells"] == 1 and data["setup"]["profiles"] == ["binance_perp"]


def test_a_grid_above_the_hard_cap_is_refused_before_anything_runs(home: Path, symbol: str) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    spec = alpha_setup.resolve(load_settings({"VT_HOME": str(home)}), "setup_mom", "panel")
    setup = alpha_setup.setup_of(spec, grid={"window": (5, 40), "scale": (0.5, 2.0)})
    wide = {
        **spec,
        "params": [{**p, "step": 0.0001} if p["name"] == "scale" else p for p in spec["params"]],
    }
    plan = alpha_setup.plan(wide, setup, "grid")
    assert plan["trials"] == 8 * 15001 and plan["trials"] > alpha_setup.HARD_CAP
    assert [c["kind"] for c in alpha_setup_checks.checks(wide, setup, "grid")] == ["cap"]


def test_a_huge_grid_is_counted_without_being_built(home: Path, symbol: str) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    spec = alpha_setup.resolve(load_settings({"VT_HOME": str(home)}), "setup_mom", "panel")
    setup = alpha_setup.setup_of(spec, grid={"window": (1, 1e12)})
    assert alpha_setup.plan(spec, setup, "grid")["trials"] == 2 * 10**11  # step 5
    assert "cap" in [c["kind"] for c in alpha_setup_checks.checks(spec, setup, "grid")]
    with pytest.raises(ConfigError, match="above 5000"):
        alpha_setup.trials(spec, setup, "grid")


@pytest.mark.parametrize("span", ["0..inf", "nan..3", "-inf..2"])
def test_a_grid_bound_that_is_not_finite_is_refused(
    home: Path, symbol: str, vth: Callable[..., Any], span: str
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    error = _error(
        vth("alphas", "setup", "setup_mom", "-d", "panel", "--grid", f"window={span}", "--json")
    )
    assert error["code"] == "CONFIG_ERROR" and "finite" in error["message"]


# ---- the run ------------------------------------------------------------------------------------


def test_a_grid_above_the_run_cap_needs_confirm_and_shows_the_trials(
    home: Path, symbol: str, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    monkeypatch.setattr(alpha_setup_checks, "SOFT_CAP", 2)
    error = _error(
        vth("alphas", "setup", "setup_mom", "-d", "panel", "--mode", "grid", "--run", "--json")
    )
    assert error["code"] == "CONFIG_ERROR" and error["details"] == {
        "trials": 3,
        "needs_confirm": True,
    }
    assert "3 trials" in error["message"]
    db = load_settings({"VT_HOME": str(home)}).db_path
    assert not db.exists() or Store(db).list_runs()[0] == 0


def test_run_streams_each_cell_and_stores_the_resolved_setup_with_each_run(
    home: Path, symbol: str, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol).rsplit("raise", 1)[0])  # it runs
    monkeypatch.setattr(alpha_setup_checks, "SOFT_CAP", 2)
    args = ("alphas", "setup", "setup_mom", "-d", "panel", "--mode", "grid", "--run", "--confirm")
    result = vth(*args, "--ndjson")
    assert result.exit_code == 0, result.stdout
    lines = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    key = f"{symbol}|binance_spot"
    cells = [line for line in lines if line.get("event") == "cell"]
    assert [c["cell"]["status"] for c in cells] == [
        "queued",
        "running",
        "running",
        "running",
        "done",
    ]
    assert all(c["key"] == key for c in cells)
    assert {"event": "finished"} in [
        {k: v for k, v in line.items() if k == "event"} for line in lines
    ]
    done = cells[-1]["cell"]
    assert done["trials"] == 3 and done["best_params"]["window"] in (10, 15, 20)
    final = lines[-1]
    assert final["schema"] == SCHEMA and final["data"]["run"]["trials"] == 3
    runs = final["data"]["run"]["runs"]
    assert len(runs) == 3 and done["run_id"] in runs
    store = Store(load_settings({"VT_HOME": str(home)}).db_path)
    stored = store.get_run(runs[0])
    record = stored["request"]["setup"]
    assert record["source_hash"] == final["data"]["spec"]["source_hash"]
    assert record["cell"] == key and record["params"]["window"] == 10
    assert record["engine_version"] and record["datasets"][0]["name"] == "panel"
    assert stored["dataset_fingerprint"] and stored["request"]["range"]["symbols"] == [symbol]


def test_a_refused_setup_runs_nothing(home: Path, symbol: str, vth: Callable[..., Any]) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    error = _error(
        vth("alphas", "setup", "setup_mom", "-d", "panel", "-P", "window=99", "--run", "--json")
    )
    assert error["code"] == "CONFIG_ERROR"
    assert [c["kind"] for c in error["details"]["checks"]] == ["bounds"]


# ---- UX11-04: the bar, the legs' profile and leverage, no grid, no profile ------------------------

LEGS = """from vector_trading import DataFrame, Series, register_alpha


@register_alpha(
    name="setup_mom",
    targets=[{{"venue": "binance", "kind": "spot", "symbol": "{symbol}"}}],
    legs=[{{"target": "t1", "side": "long", "profile": "binance_spot", "leverage": 1}}],
)
def setup_mom(df: DataFrame, window: int = 10) -> Series:
    return df["close"] * 0.0
"""

RECIPE = """from vector_trading import DataFrame, Series, register_alpha


@register_alpha(
    name="setup_mom",
    lookback=2,
    data={{"instruments": ["CLK", "SLOW"], "interval": "60m", {clock}}},
)
def setup_mom(df: DataFrame, window: int = 10) -> Series:
    return df["close"] * 0.0
"""


def _ends(first: datetime, step: timedelta, count: int) -> list[datetime]:
    return [first + step * (i + 1) for i in range(count)]


def _put(home: Path, symbol: str, ends: list[datetime], interval: str) -> None:
    from vector_trading.services import ohlcv

    close = [100.0 + i * 0.01 for i in range(len(ends))]
    frame = pl.DataFrame(
        {
            "datetime": ends,
            "symbol": [symbol] * len(ends),
            "open": close,
            "high": [c + 1 for c in close],
            "low": [c - 1 for c in close],
            "close": close,
            "volume": [10.0] * len(ends),
        }
    )
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    ohlcv.ingest(settings, frame, source="binance", market="spot-usdt", interval=interval)


@pytest.fixture
def clocked(home: Path) -> Path:
    """CLK: minute bars over three days, 72 bars at 60m. SLOW: daily bars that end at 00:00 of
    the second, third and fourth day: the first 23 hourly bars have no SLOW bar before them."""
    day = datetime(2024, 1, 1, tzinfo=UTC)
    _put(home, "CLK", _ends(day, timedelta(minutes=1), 3 * 1440), "1m")
    _put(home, "SLOW", _ends(day, timedelta(days=1), 3), "1d")
    return home


def _slow(data: dict[str, Any]) -> dict[str, Any]:
    return next(d for d in data["spec"]["datasets"] if d["name"] == "SLOW")


def test_dropped_bars_are_counted_from_the_clock_and_the_tolerance(
    clocked: Path, vth: Callable[..., Any]
) -> None:
    clock = '"align_to": "CLK", "tolerance_hours": 24'
    _write(clocked, "setup_mom", RECIPE.format(clock=clock))
    data = _data(vth("alphas", "setup", "setup_mom", "--json"))
    slow = _slow(data)
    assert (slow["alignment"], slow["bar"], slow["dropped_bars"]) == ("as of", "1d", 23)
    clk = next(d for d in data["spec"]["datasets"] if d["name"] == "CLK")
    assert clk["dropped_bars"] == 0
    assert "alignment" not in _kinds(data)
    tight = '"align_to": "CLK", "tolerance_hours": 4'
    _write(clocked, "setup_mom", RECIPE.format(clock=tight))
    # from the second day on, only the 5 hourly bars at most 4 hours after a SLOW bar keep it:
    # 5 + 5 + 1 of the last 49
    assert _slow(_data(vth("alphas", "setup", "setup_mom", "--json")))["dropped_bars"] == 23 + 38


def test_a_coarser_series_with_no_clock_is_refused_with_its_dropped_bars(
    clocked: Path, vth: Callable[..., Any]
) -> None:
    _write(clocked, "setup_mom", RECIPE.format(clock='"tolerance_hours": 24'))
    data = _data(vth("alphas", "setup", "setup_mom", "--json"))
    slow = _slow(data)
    # 72 hourly bars; the 3 SLOW bar ends fall on 3 of them, the other 69 are dropped
    assert (slow["alignment"], slow["bar"], slow["dropped_bars"]) == (None, "1d", 69)
    assert _kinds(data) == ["alignment"]
    assert data["checks"][0]["text"] == (
        "SLOW has no alignment rule for the 60m bars: 69 bars would be dropped, never filled "
        "forward. Declare a clock (align_to) in the code."
    )


def test_bar_lists_the_bars_of_the_data_and_moves_the_warmup(
    clocked: Path, vth: Callable[..., Any]
) -> None:
    clock = '"align_to": "CLK", "tolerance_hours": 12'
    _write(clocked, "setup_mom", RECIPE.format(clock=clock))
    data = _data(vth("alphas", "setup", "setup_mom", "--json"))
    time = data["spec"]["time"]
    assert time["bar"] == "60m"
    assert time["bars"] == ["60m", "1m", "5m", "15m", "30m", "120m", "240m", "1d"]
    assert data["setup"]["bar"] == "60m"
    coarse = _data(vth("alphas", "setup", "setup_mom", "--bar", "1d", "--json"))
    assert coarse["setup"]["bar"] == "1d"
    assert coarse["setup"]["start"] == alpha_setup.first_start(time["data_start"], 2, "1d")
    assert "warmup" not in _kinds(coarse)
    wrong = _error(vth("alphas", "setup", "setup_mom", "--bar", "7m", "--json"))
    assert wrong["code"] == "CONFIG_ERROR" and "7m" in wrong["message"]


def test_a_named_dataset_takes_its_own_bar_only(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    data = _data(vth("alphas", "setup", "setup_mom", "-d", "panel", "--bar", "60m", "--json"))
    assert data["spec"]["time"]["bars"] == ["1d"]
    assert _kinds(data) == ["bar"]
    assert data["checks"][0]["text"] == "Bar 60m is not one this data can run at. Bars: 1d."
    assert data["spec"]["datasets"][0]["dropped_bars"] == 0


def test_leg_profile_and_leverage_replace_the_declared_ones(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", LEGS.format(symbol=symbol))
    base = ("alphas", "setup", "setup_mom", "-d", "panel")
    data = _data(vth(*base, "--json"))
    assert data["setup"]["legs"] == [{"id": "leg1", "profile": "binance_spot", "leverage": 1.0}]
    assert _kinds(data) == [] and data["plan"]["cells"] == 1
    cap = next(p for p in data["spec"]["profiles"] if p["name"] == "binance_spot")["leverage_cap"]
    high = _data(vth(*base, "--leg-leverage", f"leg1={cap + 1}", "--json"))
    assert _kinds(high) == ["leverage"]
    check = high["checks"][0]
    assert check["reason"] == "above_cap" and check["id"] == "leverage:leg1"
    moved_profiles.put(home / "profiles", "binance_perp")
    moved = _data(vth(*base, "--leg-profile", "leg1=binance_perp", "--json"))
    assert moved["setup"]["legs"][0]["profile"] == "binance_perp"
    assert moved["setup"]["profiles"] == ["binance_perp"]
    assert moved["plan"]["cells"] == 1
    unknown = _data(vth(*base, "--leg-profile", "leg1=nope", "--json"))
    assert _kinds(unknown) == ["profile"] and "nope" in unknown["checks"][0]["text"]


@pytest.mark.parametrize(
    ("option", "text"),
    [
        (("--leg-profile", "leg9=binance_spot"), "no leg leg9"),
        (("--leg-leverage", "leg1=0"), "above 0"),
        (("--leg-leverage", "leg1=inf"), "above 0"),
        (("--leg-leverage", "leg1"), "LEG=X"),
    ],
)
def test_a_wrong_leg_option_is_a_config_error(
    home: Path, symbol: str, vth: Callable[..., Any], option: tuple[str, ...], text: str
) -> None:
    _write(home, "setup_mom", LEGS.format(symbol=symbol))
    error = _error(vth("alphas", "setup", "setup_mom", "-d", "panel", *option, "--json"))
    assert error["code"] == "CONFIG_ERROR" and text in error["message"]


def test_a_leg_option_on_an_alpha_without_legs_is_a_config_error(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    args = ("alphas", "setup", "setup_mom", "-d", "panel", "--leg-leverage", "leg1=2", "--json")
    error = _error(vth(*args))
    assert error["code"] == "CONFIG_ERROR" and "no leg leg1" in error["message"]


def test_grid_none_sends_an_empty_grid_and_profile_none_is_refused(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    base = ("alphas", "setup", "setup_mom", "-d", "panel")
    empty = _data(vth(*base, "--grid", "none", "--mode", "grid", "--json"))
    assert empty["setup"]["grid"] == {} and empty["plan"]["trials_per_cell"] == 1
    none = _data(vth(*base, "--profile", "none", "--json"))
    assert none["setup"]["profiles"] == [] and _kinds(none) == ["profile"]
    assert none["checks"][0]["text"].startswith("No profile: a run needs at least one.")
    error = _error(vth(*base, "--profile", "none", "--run", "--json"))
    assert [c["kind"] for c in error["details"]["checks"]] == ["profile"]
    mixed = _error(vth(*base, "--grid", "none", "--grid", "window=5..10", "--json"))
    assert mixed["code"] == "CONFIG_ERROR" and "none" in mixed["message"]
    mixed = _error(vth(*base, "--profile", "none", "-p", "binance_spot", "--json"))
    assert mixed["code"] == "CONFIG_ERROR" and "none" in mixed["message"]


def test_a_run_at_another_bar_builds_the_recipe_at_that_bar(
    clocked: Path, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = '"align_to": "CLK", "tolerance_hours": 12'
    _write(clocked, "setup_mom", RECIPE.format(clock=clock))
    sent: list[dict[str, Any]] = []

    def fake(settings: Any, store: Any, request: dict[str, Any], cancel: Any) -> dict[str, Any]:
        sent.append(request)
        return {"run_id": f"r{len(sent)}", "metrics": {"sharpe_ratio": 1.0}}

    monkeypatch.setattr("vector_trading.services.backtest.run_backtest", fake)
    data = _data(vth("alphas", "setup", "setup_mom", "--bar", "120m", "--run", "--json"))
    assert data["run"]["trials"] == 1 and len(sent) == 1
    dataset = sent[0]["dataset"]
    assert dataset == "data_setup_mom" and sent[0]["setup"]["bar"] == "120m"
    from vector_trading.services import data as data_service

    info = data_service.dataset_info(load_settings({"VT_HOME": str(clocked)}), dataset)
    assert info["interval"] == "120m"


def test_a_leg_profile_path_is_refused_and_never_read(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", LEGS.format(symbol=symbol))
    secret = home.parent / "secret.yaml"
    secret.write_text("market_id: secret_profile\nmax_leverage: 99\n", encoding="utf-8")
    base = ("alphas", "setup", "setup_mom", "-d", "panel", "--leg-profile", f"leg1={secret}")
    data = _data(vth(*base, "--json"))
    assert _kinds(data) == ["profile"] and "secret_profile" not in json.dumps(data)
    error = _error(vth(*base, "--run", "--json"))
    assert error["code"] == "CONFIG_ERROR" and "secret_profile" not in json.dumps(error)


def test_a_recipe_with_no_data_counts_no_dropped_bars(home: Path, vth: Callable[..., Any]) -> None:
    clock = '"align_to": "CLK", "tolerance_hours": 4'
    _write(home, "setup_mom", RECIPE.format(clock=clock))
    data = _data(vth("alphas", "setup", "setup_mom", "--json"))
    assert [d["dropped_bars"] for d in data["spec"]["datasets"]] == [0, 0]
    assert _kinds(data)[:2] == ["installed", "installed"]
    assert data["spec"]["time"]["bars"] == ["60m"]
    unaligned = RECIPE.format(clock='"tolerance_hours": 4')
    _write(home, "setup_mom", unaligned)
    data = _data(vth("alphas", "setup", "setup_mom", "--bar", "1m", "--json"))
    assert [d["dropped_bars"] for d in data["spec"]["datasets"]] == [0, 0]


# ---- UX11-27: --run --on NAME|auto|main ----------------------------------------------------------

GRID = ("alphas", "setup", "setup_mom", "-d", "panel", "--mode", "grid", "--run", "--confirm")


def _events(text: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in text.splitlines() if line.strip()]


@pytest.mark.parametrize(
    ("on", "placement"), [("main", "main: named by you"), ("auto", "main: no worker added")]
)
def test_run_on_the_main_keeps_a_job_and_streams_each_cell(
    home: Path, symbol: str, vth: Callable[..., Any], on: str, placement: str
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol).rsplit("raise", 1)[0])
    lines = _events(vth(*GRID, "--on", on, "--ndjson").stdout)
    cells = [x for x in lines if x.get("event") == "cell"]
    assert cells[0]["cell"]["status"] == "queued" and cells[-1]["cell"]["status"] == "done"
    assert [x["event"] for x in lines if x.get("event") == "finished"] == ["finished"]
    data = lines[-1]["data"]
    assert data["run"]["trials"] == 3 and len(data["run"]["runs"]) == 3
    where = data["dispatch"]
    assert (where["where"], where["worker_id"], where["imported"]) == ("main", None, None)
    assert where["placement"].startswith(placement)
    from vector_trading.services.job_registry import JobRegistry

    settings = load_settings({"VT_HOME": str(home)})
    job = JobRegistry(settings.data_dir).get(where["job_id"])
    assert job is not None and (job["command"], job["state"]) == ("alphas setup", "succeeded")
    assert job["argv"][:3] == ["alphas", "setup", "setup_mom"] and "--on" not in job["argv"]
    store = Store(settings.db_path)
    try:
        assert store.list_runs()[0] == 3
    finally:
        store.close()
    text = vth(*GRID, "--on", on)
    assert text.exit_code == 0, text.stdout
    assert "3 trials, 3 runs stored" in text.stdout and "ran on main" in text.stdout


def test_on_needs_run_and_a_refused_setup_is_never_placed(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    error = _error(vth("alphas", "setup", "setup_mom", "-d", "panel", "--on", "main", "--json"))
    assert error["code"] == "CONFIG_ERROR" and "give --run too" in error["message"]
    refused = _error(vth(*GRID, "-P", "window=99", "--on", "main", "--json"))
    assert [c["kind"] for c in refused["details"]["checks"]] == ["bounds"]
    none = _error(vth(*GRID, "--profile", "none", "--on", "auto", "--json"))
    assert none["code"] == "CONFIG_ERROR"
    unloadable = _error(vth(*GRID, "--on", "ghost", "--json"))
    assert "not in a file of the main's alphas folder" in unloadable["message"]
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol).rsplit("raise", 1)[0])
    unknown = _error(vth(*GRID, "--on", "ghost", "--json"))
    assert "no worker 'ghost'" in unknown["message"]
    from vector_trading.services.job_registry import JobRegistry

    settings = load_settings({"VT_HOME": str(home)})
    assert JobRegistry(settings.data_dir).list_jobs() == []


def test_the_api_runs_a_setup_on_the_main_and_streams_its_cells(
    home: Path, symbol: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app
    from vector_trading.services import completion

    monkeypatch.setattr(completion, "warm_up", lambda: None)
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol).rsplit("raise", 1)[0])
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    headers = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
    with TestClient(create_app(settings, scheduler=False)) as client:
        answer = client.post(
            "/api/v1/cli/stream", json={"argv": [*GRID, "--on", "main"]}, headers=headers
        )
    assert answer.status_code == 200, answer.text
    lines = _events(answer.text)
    cells = [x for x in lines if x.get("event") == "cell"]
    assert cells and cells[-1]["cell"]["status"] == "done"
    (result,) = [x for x in lines if x.get("event") == "result"]
    data = result["data"]
    assert data["run"]["trials"] == 3 and data["dispatch"]["where"] == "main"


# ---- FINAL-47: the look-ahead check before a run ------------------------------------------------

LOOK = ("alphas", "setup", "setup_mom", "-d", "panel", "--lookahead", "--json")


def _alpha(body: str, head: str = "", before: str = "") -> str:
    """The alpha ``setup_mom`` whose function is ``body``, with ``head`` in its decorator."""
    return (
        "from vector_trading import DataFrame, Series, register_alpha, ta\n\n\n"
        f'{before}@register_alpha(name="setup_mom"{head})\n'
        f"def setup_mom(df: DataFrame, window: int = 10) -> Series:\n{body}\n"
    )


#: Causal, and one whose weight is the number of rows it is given: it changes with later bars.
CAUSAL = '    return (df["close"] > ta.ts_sma(df["close"], window)) * 1.0'
PEEKS = '    return df["close"] * 0.0 + float(len(df))'


@pytest.fixture
def utc() -> Iterator[None]:
    """The time zone of the process is UTC: a date of the range without an offset is local time
    (``data_read._at``), so the bars a test counts would follow the computer."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("TZ", "UTC")
        time.tzset()
        yield
    time.tzset()


def _runs(home: Path) -> int:
    store = Store(load_settings({"VT_HOME": str(home)}).ensure().db_path)
    try:
        return int(store.list_runs()[0])
    finally:
        store.close()


def _passes(home: Path, vth: Callable[..., Any]) -> None:
    """A good alpha still passes after a check that ended badly."""
    _write(home, "setup_mom", _alpha(CAUSAL))
    assert _data(vth(*LOOK))["lookahead"]["status"] == "passed"


def test_lookahead_of_an_alpha_that_reads_no_later_bar_passes_and_stores_nothing(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", _alpha(CAUSAL))
    data = _data(vth(*LOOK))
    found = data["lookahead"]
    assert (found["status"], found["cells_checked"]) == ("passed", 1)
    assert found["bars_tested"] == 6 and found["seconds"] > 0  # 5 samples and the last bar
    assert found["text"] == "Look-ahead: passed. Cells checked: 1. Bars tested: 6."
    assert data["checks"] == [] and "run" not in data
    assert _runs(home) == 0
    assert _data(vth(*LOOK[:-2], "--json"))["lookahead"] is None  # not asked
    text = vth(*LOOK[:-1])
    assert text.exit_code == 0 and found["text"] in text.stdout


def test_lookahead_of_an_alpha_that_reads_a_later_bar_is_a_refused_check(
    home: Path, utc: None, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", _alpha(PEEKS))
    data = _data(vth(*LOOK))
    found = data["lookahead"]
    assert (found["status"], found["cells_checked"]) == ("refused", 1)
    (row,) = data["checks"]
    assert (row["id"], row["kind"]) == ("lookahead:*|binance_spot", "lookahead")
    assert row["severity"] == "refused" and row["text"] == found["text"]
    assert row["text"].startswith(f"Look-ahead: the weight of {symbol} at 2")
    assert " is 120 with the later bars and 48 without them. " in row["text"]
    assert row["text"].endswith(" without them. The alpha uses future data.")
    assert _runs(home) == 0
    _passes(home, vth)


def test_lookahead_checks_the_values_of_the_setup_not_its_grid(
    home: Path, symbol: str, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[dict[str, Any]] = []
    real = check.run_check

    def spy(settings: Any, request: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        seen.append(request)
        return real(settings, request, *args, **kwargs)

    monkeypatch.setattr(check, "run_check", spy)
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol).rsplit("raise", 1)[0])
    options = ("-P", "window=15", "-p", "binance_spot", "--to", "2024-04-01", "--mode", "grid")
    assert _data(vth(*LOOK, *options))["lookahead"]["status"] == "passed"
    (request,) = seen
    assert request["params"] == {"window": 15, "scale": 1.0, "side": "long"}
    assert (request["dataset"], request["profile"]) == ("panel", "binance_spot")
    assert request["range"]["to"] == "2024-04-01" and request["range"]["symbols"] == [symbol]
    assert request["check"] == {"samples": 5, "lookback": False}


def test_an_alpha_that_raises_is_the_error_of_the_command(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", _alpha('    raise ValueError("no such column")'))
    error = _error(vth(*LOOK))
    assert error["code"] == "ALPHA_ERROR" and "no such column" in error["message"]
    assert _runs(home) == 0
    _passes(home, vth)


def test_an_alpha_that_hangs_ends_at_the_limit_of_one_evaluation(
    home: Path, symbol: str, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(home, "setup_mom", _alpha("    while True:\n        pass"))
    with monkeypatch.context() as limit:
        limit.setattr(check_process, "EVAL_TIMEOUT", 2.0)
        error = _error(vth(*LOOK))
    assert error["code"] == "ALPHA_ERROR" and "took more than 2 s" in error["message"]
    _passes(home, vth)


@pytest.mark.skipif(os.name == "nt", reason="POSIX resource limits")
def test_an_alpha_that_uses_too_much_memory_ends_as_an_error(
    home: Path, symbol: str, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    body = "    held = [0.0] * (2 ** 28)\n    return df['close'] * float(len(held) * 0)"
    _write(home, "setup_mom", _alpha(body))
    with monkeypatch.context() as limit:  # the child sets it on itself before it loads the alpha
        limit.setattr(child_limits, "limits_left", lambda: {"data": 1 << 30})
        error = _error(vth(*LOOK))
        assert error["code"] == "ALPHA_ERROR"
        _passes(home, vth)  # under the same limit


def test_a_cancelled_look_ahead_check_ends_and_starts_nothing(home: Path, symbol: str) -> None:
    import threading

    from vector_trading import _core
    from vector_trading.cli.main import root_command
    from vector_trading.cli.runner import Shared, run_in_process

    _write(home, "setup_mom", _alpha("    while True:\n        pass"))
    token = _core.CancelToken()
    timer = threading.Timer(1.5, token.cancel)
    timer.start()
    argv = [*LOOK[:-1], "--home", str(home)]
    shared = Shared(load_settings({"VT_HOME": str(home)}).ensure())
    answer = run_in_process(root_command(), argv, shared=shared, cancel=token)
    timer.join()
    assert answer["ok"] is False and answer["error"]["code"] == "CANCELLED"
    assert _runs(home) == 0


def test_a_cancel_between_two_cells_ends_the_look_ahead_check_before_the_next(
    home: Path, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check of the first cell ends well and the cancel comes then: the second never starts."""
    from types import SimpleNamespace

    from vector_trading import _core
    from vector_trading.cli.main import root_command
    from vector_trading.cli.runner import Shared, run_in_process

    out = vth("data", "sample", "panel", "--symbols", "2", "--bars", "60", "--interval", "1d",
              "--json")  # fmt: skip
    one, two = json.loads(out.stdout)["data"]["symbols"]
    targets = "".join(
        f'{{"venue": "binance", "kind": "spot", "symbol": "{s}"}},' for s in (one, two)
    )
    _write(home, "setup_mom", _alpha(CAUSAL, f", targets=[{targets}]"))
    token = _core.CancelToken()
    checked: list[list[str]] = []

    def passes_then_cancels(settings: Any, request: dict[str, Any], **kwargs: Any) -> Any:
        checked.append(request["range"]["symbols"])
        token.cancel()
        return SimpleNamespace(prefix_bars_tested=6, prefix_status="PASS", prefix_mismatches=[])

    monkeypatch.setattr(check, "run_check", passes_then_cancels)
    shared = Shared(load_settings({"VT_HOME": str(home)}).ensure())
    argv = [*LOOK[:-1], "--home", str(home)]
    answer = run_in_process(root_command(), argv, shared=shared, cancel=token)
    assert answer["ok"] is False and answer["error"]["code"] == "CANCELLED"
    assert checked == [[one]]


def test_the_first_cell_that_fails_ends_the_check(
    home: Path, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three symbols, the second reads the future: the third is never checked."""
    out = vth("data", "sample", "panel", "--symbols", "3", "--bars", "60", "--interval", "1d",
              "--json")  # fmt: skip
    one, two, three = json.loads(out.stdout)["data"]["symbols"]
    targets = "".join(
        f'{{"venue": "binance", "kind": "spot", "symbol": "{s}"}},' for s in (one, two, three)
    )
    body = f'    return (df["symbol"] == "{two}") * float(len(df))'
    _write(home, "setup_mom", _alpha(body, f", targets=[{targets}]"))
    lines = _events(vth(*LOOK[:-1], "--ndjson").stdout)
    data = lines[-1].get("data")
    assert data is not None, lines[-1]
    assert (data["lookahead"]["status"], data["lookahead"]["cells_checked"]) == ("refused", 2)
    assert data["lookahead"]["bars_tested"] == 12
    assert [c["id"] for c in data["checks"]] == [f"lookahead:{two}|binance_spot"]
    steps = [x["label"] for x in lines if x.get("event") == "progress"]
    assert steps == [f"{one}|binance_spot", f"{two}|binance_spot"]
    only = _data(vth(*LOOK, "--symbol", one, "--symbol", three))["lookahead"]
    assert only["text"] == "Look-ahead: passed. Cells checked: 2. Bars tested: 12."


def test_lookahead_with_run_is_a_wrong_use(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    """So the check never travels to a worker."""
    _write(home, "setup_mom", _alpha(CAUSAL))
    for options in (("--run",), ("--run", "--on", "main"), ("--run", "--on", "auto")):
        error = _error(vth(*LOOK, *options))
        assert error["code"] == "CONFIG_ERROR"
        assert error["message"] == "--lookahead only checks the setup: leave out --run."
    assert "give --run too" in _error(vth(*LOOK, "--on", "main"))["message"]
    assert _runs(home) == 0


def test_a_refused_setup_runs_no_alpha_code_in_its_look_ahead_check(
    home: Path, symbol: str, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def never(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the check of a refused setup ran")

    monkeypatch.setattr(check, "run_check", never)
    _write(home, "setup_mom", MOMENTUM.format(symbol=symbol))
    data = _data(vth(*LOOK, "-P", "window=99"))
    assert _kinds(data) == ["bounds"]
    found = data["lookahead"]
    assert (found["status"], found["cells_checked"], found["bars_tested"]) == ("skipped", 0, 0)
    assert found["text"] == "Look-ahead: not tested, because the setup is refused."


def test_data_too_short_to_test_is_skipped(
    home: Path, utc: None, symbol: str, vth: Callable[..., Any]
) -> None:
    _write(home, "setup_mom", _alpha(CAUSAL))
    first = _data(vth(*LOOK[:-2], "--json"))["spec"]["time"]["data_start"]
    found = _data(vth(*LOOK, "--from", first, "--to", first))["lookahead"]
    assert (found["status"], found["cells_checked"], found["bars_tested"]) == ("skipped", 1, 0)
    assert found["text"] == "Look-ahead: not tested, because the data has fewer than two bars."


@pytest.mark.parametrize(("body", "status"), [(CAUSAL, "passed"), (PEEKS, "refused")])
def test_the_legs_of_an_alpha_are_checked_as_one_cell(
    home: Path, symbol: str, vth: Callable[..., Any], body: str, status: str
) -> None:
    head = (
        f', targets=[{{"venue": "binance", "kind": "spot", "symbol": "{symbol}"}}], '
        'legs=[{"target": "t1", "side": "long", "profile": "binance_spot", "leverage": 1}]'
    )
    _write(home, "setup_mom", _alpha(body, head))
    data = _data(vth(*LOOK))
    assert (data["lookahead"]["status"], data["lookahead"]["cells_checked"]) == (status, 1)
    assert data["lookahead"]["bars_tested"] == 6
    ids = [f"lookahead:{symbol}|binance_spot"] if status == "refused" else []
    assert [c["id"] for c in data["checks"]] == ids


def test_the_code_on_disk_is_checked_not_the_code_loaded_before(
    home: Path, symbol: str, vth: Callable[..., Any]
) -> None:
    """A long-lived server holds the alpha it loaded: the answer is about the file as it is."""
    _passes(home, vth)
    _write(home, "setup_mom", _alpha(PEEKS))
    data = _data(vth(*LOOK))
    assert data["lookahead"]["status"] == "refused"
    assert data["spec"]["source_hash"] == registry.source_hash(_alpha(PEEKS))
    _write(home, "setup_mom", _alpha(CAUSAL) + "import pandas\n")
    assert _error(vth(*LOOK))["code"] == "ALPHA_IMPORT"


def test_a_file_that_changes_while_the_setup_is_read_is_not_checked(
    home: Path, symbol: str, vth: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The setup is of the file as it was read; the answer would be about other code."""
    _write(home, "setup_mom", _alpha(CAUSAL))
    resolve = alpha_setup.resolve

    def read_then_saved(*args: Any, **kwargs: Any) -> dict[str, Any]:
        spec = resolve(*args, **kwargs)
        _write(home, "setup_mom", _alpha(PEEKS))
        return spec

    monkeypatch.setattr(alpha_setup, "resolve", read_then_saved)
    error = _error(vth(*LOOK))
    assert error["code"] == "CONFIG_ERROR"
    assert error["message"] == "setup_mom.py changed while the setup was read. Ask again."


def test_the_check_of_each_backtest_stays(home: Path, symbol: str, vth: Callable[..., Any]) -> None:
    _write(home, "setup_mom", _alpha(PEEKS))
    data = _data(vth("alphas", "setup", "setup_mom", "-d", "panel", "--run", "--json"))
    (cell,) = data["run"]["cells"]
    assert cell["status"] == "refused" and "Look-ahead pre-check: FAIL" in cell["reason"]
    assert data["lookahead"] is None and data["checks"] == []
