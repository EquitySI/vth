"""``alphas setup NAME``: the run setup an alpha declares, read without running it, its checks,
and ``--run``, the matrix of stored backtests.

Every test writes alpha files and a synthetic daily sample panel in a temporary home; nothing is
downloaded. The runs are a handful of backtests on a small panel.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.host import registry
from vector_trading.services import alpha_setup, alpha_setup_checks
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
