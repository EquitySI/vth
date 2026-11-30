"""The look-ahead check sees an alpha that keeps values from one evaluation to the next in its
module state: every evaluation of the check runs on a freshly loaded alpha module."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import register_alpha, ta
from vector_trading.errors import LookaheadBiasError
from vector_trading.host import registry, resolve_params
from vector_trading.services import backtest as backtest_service
from vector_trading.services import check as check_service
from vector_trading.services import check_process
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

BARS = 300
SYMBOLS = 2
EXIT_CHECK = 3

HEADER = "from vector_trading import DataFrame, Series, register_alpha, register_ta, ta\n\n"

# Fills a module-level list on the first, full call and returns it on every later call.
MODULE_LIST = HEADER + (
    "ROWS: list[float] = []\n\n"
    "@register_alpha(name='module_list')\n"
    "def module_list(df: DataFrame) -> Series:\n"
    "    if not ROWS:\n"
    "        ROWS.append(float(len(df)))\n"
    "    return df['close'] * 0.0 + ROWS[0]\n"
)

# Keeps the value of the first call as an attribute of the alpha function.
FUNCTION_ATTRIBUTE = HEADER + (
    "@register_alpha(name='function_attribute')\n"
    "def function_attribute(df: DataFrame) -> Series:\n"
    "    if not hasattr(function_attribute, 'rows'):\n"
    "        function_attribute.rows = float(len(df))\n"
    "    return df['close'] * 0.0 + function_attribute.rows\n"
)

# Keeps the value of the first call in a closure.
CLOSURE = HEADER + (
    "def _make():\n"
    "    rows: list[float] = []\n\n"
    "    def closure(df: DataFrame) -> Series:\n"
    "        if not rows:\n"
    "            rows.append(float(len(df)))\n"
    "        return df['close'] * 0.0 + rows[0]\n\n"
    "    return closure\n\n"
    "closure = register_alpha(name='closure')(_make())\n"
)

# Keeps the value of the first call in a custom operator the file registers.
OPERATOR_STATE = HEADER + (
    "SEEN: list[float] = []\n\n"
    "@register_ta('ts_first_rows')\n"
    "def first_rows(x: Series) -> Series:\n"
    "    if not SEEN:\n"
    "        SEEN.append(float(len(x)))\n"
    "    return x * 0.0 + SEEN[0]\n\n"
    "@register_alpha(name='operator_state')\n"
    "def operator_state(df: DataFrame) -> Series:\n"
    "    return ta.ts_first_rows(df['close'])\n"
)

# Keeps the value of the first call on the default value object of a parameter.
STR_DEFAULT = HEADER + (
    "class Box(str):\n"
    "    pass\n\n"
    "@register_alpha(name='str_default')\n"
    "def str_default(df: DataFrame, tag: str = Box('a')) -> Series:\n"
    "    if not hasattr(tag, 'v'):\n"
    "        tag.v = float(len(df))\n"
    "    return df['close'] * 0.0 + tag.v\n"
)

# The same, with a second parameter for an optimizer grid.
GRID_DEFAULT = HEADER + (
    "class Box(str):\n"
    "    pass\n\n"
    "@register_alpha(name='grid_default')\n"
    "def grid_default(df: DataFrame, n: int = 1, tag: str = Box('a')) -> Series:\n"
    "    if not hasattr(tag, 'v'):\n"
    "        tag.v = float(len(df))\n"
    "    return df['close'] * 0.0 + tag.v * n\n"
)

# A causal alpha whose weight is its parameter.
SCALED = HEADER + (
    "@register_alpha(name='scaled')\n"
    "def scaled(df: DataFrame, k: float = 1.0) -> Series:\n"
    "    return (df['close'] > ta.ts_sma(df['close'], 20)) * k\n"
)

# A causal alpha with a custom operator registered as Spec 11 shows it (no guard).
CORRECT = HEADER + (
    "@register_ta('ts_trend')\n"
    "def trend(x: Series, span: int = 20) -> Series:\n"
    "    return (x > ta.ts_sma(x, span)) * 1.0\n\n"
    "@register_alpha(name='correct')\n"
    "def correct(df: DataFrame) -> Series:\n"
    "    return ta.ts_trend(df['close'])\n"
)

STATEFUL = {
    "module_list": MODULE_LIST,
    "function_attribute": FUNCTION_ATTRIBUTE,
    "closure": CLOSURE,
    "operator_state": OPERATOR_STATE,
    "str_default": STR_DEFAULT,
    "grid_default": GRID_DEFAULT,
}
ALPHAS = {**STATEFUL, "correct": CORRECT, "scaled": SCALED}


@pytest.fixture(autouse=True)
def _clean_registries() -> Any:
    yield
    ta.clear_custom()
    registry.clear()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    (tmp_path / "alphas").mkdir()
    for name, source in ALPHAS.items():
        (tmp_path / "alphas" / f"{name}.py").write_text(source)
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, symbols=SYMBOLS, bars_per_symbol=BARS)
    return settings


def request(alpha: str, **extra: Any) -> dict[str, Any]:
    return {"alpha": alpha, "dataset": "sample_panel", **extra}


def check(settings: Settings, alpha: str) -> check_service.CheckReport:
    return check_service.run_check(settings, request(alpha, check={"lookback": False}))


def vth(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS", "VT_DEBUG")
    }
    env["VT_HOME"] = str(home)
    return subprocess.run(
        [sys.executable, "-c", "from vector_trading.cli.main import main; main()", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
        check=False,
    )


# ---- the check -------------------------------------------------------------------------------


@pytest.mark.parametrize("alpha", sorted(STATEFUL))
def test_the_check_fails_an_alpha_that_keeps_values_between_evaluations(
    settings: Settings, alpha: str
) -> None:
    report = check(settings, alpha)

    assert report.prefix_status == "FAIL", report.message
    assert not report.ok()


def test_the_check_fails_unsaved_source_that_keeps_values_in_a_module_list(
    settings: Settings,
) -> None:
    body = {"alpha": None, "source": MODULE_LIST, "dataset": "sample_panel"}
    report = check_service.run_check(settings, {**body, "check": {"lookback": False}})

    assert report.prefix_status == "FAIL", report.message


def test_the_lookback_measurement_sees_no_value_kept_by_the_full_run(settings: Settings) -> None:
    report = check_service.run_check(settings, request("module_list"))

    assert report.lookback_status == "UNBOUNDED", report.message


@pytest.mark.parametrize("alpha", sorted(STATEFUL))
def test_the_check_command_exits_3_on_an_alpha_that_keeps_values_between_evaluations(
    settings: Settings, alpha: str
) -> None:
    out = vth(settings.home, "check", "-a", alpha, "-d", "sample_panel", "--no-lookback", "--json")

    assert out.returncode == EXIT_CHECK, out.stdout + out.stderr
    data = json.loads(out.stdout)["data"]
    assert data["prefix_status"] == "FAIL"
    assert data["ok"] is False


def test_the_check_passes_a_correct_alpha(settings: Settings) -> None:
    report = check_service.run_check(settings, request("correct"))

    assert report.prefix_status == "PASS", report.message
    assert report.ok()


def test_the_check_fails_a_default_value_alpha_given_its_loaded_defaults(
    settings: Settings,
) -> None:
    registry.discover_alphas(settings.alphas_dir)
    defaults = registry.get_alpha("str_default").defaults

    report = check_service.run_check(
        settings, request("str_default", params=defaults, check={"lookback": False})
    )

    assert report.prefix_status == "FAIL", report.message
    assert report.params == {"tag": "a"}


def test_the_check_reports_the_default_params_of_a_default_value_alpha(
    settings: Settings,
) -> None:
    report = check(settings, "str_default")

    assert report.params == {"tag": "a"}


def test_every_evaluation_runs_with_the_params_the_caller_gave(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    used: list[Any] = []
    returned: list[set[float]] = []
    real = check_process.evaluate_in_child

    def spy(request_: Any, panel: Any, given: Any, cancel: Any = None, timeout: Any = None) -> Any:
        used.append(resolve_params(request_.spec, given)["k"])
        dtype, weights, seconds = real(request_, panel, given, cancel, timeout)
        returned.append({w for w in weights if w is not None})
        return dtype, weights, seconds

    monkeypatch.setattr(check_process, "evaluate_in_child", spy)
    report = check_service.run_check(settings, request("scaled", params={"k": 2}))

    assert report.prefix_status == "PASS", report.message
    assert report.params == {"k": 2.0}
    assert used
    assert set(used) == {2.0}
    # what each child evaluated with: 'scaled' weighs k or 0, so 1.0 (the default) never shows
    assert len(returned) == len(used)
    assert all(values <= {0.0, 2.0} for values in returned)
    assert 2.0 in set().union(*returned)


def test_the_check_command_passes_a_correct_alpha(settings: Settings) -> None:
    out = vth(settings.home, "check", "-a", "correct", "-d", "sample_panel", "--json")

    assert out.returncode == 0, out.stdout + out.stderr
    assert json.loads(out.stdout)["data"]["prefix_status"] == "PASS"


# ---- the backtest pre-check ------------------------------------------------------------------


@pytest.mark.parametrize("alpha", sorted(STATEFUL))
def test_the_backtest_pre_check_refuses_an_alpha_that_keeps_values_between_evaluations(
    settings: Settings, alpha: str
) -> None:
    store = Store(settings.db_path)

    with pytest.raises(LookaheadBiasError, match="Look-ahead pre-check: FAIL"):
        backtest_service.run_backtest(settings, store, request(alpha))


def test_the_backtest_command_exits_3_on_an_alpha_that_keeps_a_module_list(
    settings: Settings,
) -> None:
    out = vth(settings.home, "backtest", "-a", "module_list", "-d", "sample_panel", "--json")

    assert out.returncode == EXIT_CHECK, out.stdout + out.stderr
    assert '"LOOKAHEAD"' in out.stdout


def test_the_optimize_pre_check_refuses_a_default_value_alpha(settings: Settings) -> None:
    out = vth(
        settings.home, "optimize", "-a", "grid_default", "-d", "sample_panel", "-g", "n=[1,2]",
        "--json",
    )  # fmt: skip

    assert out.returncode == EXIT_CHECK, out.stdout + out.stderr
    assert '"LOOKAHEAD"' in out.stdout


def test_the_backtest_runs_a_correct_alpha(settings: Settings) -> None:
    store = Store(settings.db_path)

    result = backtest_service.run_backtest(settings, store, request("correct"))

    assert result["run_id"]


def test_the_backtest_command_runs_a_correct_alpha(settings: Settings) -> None:
    out = vth(settings.home, "backtest", "-a", "correct", "-d", "sample_panel", "--json")

    assert out.returncode == 0, out.stdout + out.stderr


# ---- the fresh load --------------------------------------------------------------------------


def test_the_check_runs_the_loaded_source_not_the_file_on_disk(settings: Settings) -> None:
    path = settings.alphas_dir / "correct.py"
    registry.load_file(path)
    path.write_text(MODULE_LIST.replace("module_list", "correct"))

    report = check(settings, "correct")

    assert report.prefix_status == "PASS", report.message


def test_the_check_leaves_the_registries_as_it_found_them(settings: Settings) -> None:
    registry.discover_alphas(settings.alphas_dir)
    alphas = dict(registry.ALPHAS)
    custom = vars(ta)["CUSTOM"]
    operators = sorted(custom)

    check(settings, "correct")
    check(settings, "operator_state")

    assert alphas == registry.ALPHAS
    assert all(registry.ALPHAS[n] is spec for n, spec in alphas.items())
    assert sorted(custom) == operators
    assert all(ta.__all__.count(name) == 1 for name in operators)


def test_a_fresh_load_is_a_new_function_with_the_same_registration(settings: Settings) -> None:
    (spec,) = registry.load_file(settings.alphas_dir / "module_list.py")

    again = registry.fresh(spec)

    assert again.fn is not spec.fn
    assert again.fn.__globals__ is not spec.fn.__globals__
    assert (again.name, again.file, again.source_hash) == (spec.name, spec.file, spec.source_hash)
    assert again.params == spec.params
    assert registry.ALPHAS["module_list"] is spec


def test_a_fresh_load_of_unsaved_source_keeps_it_unsaved() -> None:
    (spec,) = registry.load_source(MODULE_LIST)

    again = registry.fresh(spec)

    assert again.file is None
    assert again.fn is not spec.fn
    assert "module_list" not in registry.ALPHAS


def test_an_alpha_registered_by_an_import_is_used_as_it_is() -> None:
    def imported(df: Any) -> Any:
        return df["close"] * 0.0

    register_alpha(name="imported")(imported)
    spec = registry.get_alpha("imported")

    assert registry.fresh(spec) is spec
