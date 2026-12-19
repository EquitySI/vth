"""The seven playbook alphas of Spec 11 section 5: each file exists, passes the import check,
loads, returns one weight per row, and passes the look-ahead check with 30 samples (Spec 11
section 7, Spec 06 section 10)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import ta
from vector_trading.host import evaluate, registry
from vector_trading.services import check as check_service
from vector_trading.services import data as data_service
from vector_trading.services import window as window_service
from vector_trading.services.settings import Settings, load_settings

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
PLAYBOOK = (
    "trend_atr",
    "quantile_reversion",
    "cs_momentum",
    "liquidity_reversal",
    "relative_strength",
    "iqr_breakout",
    "blend_momentum_reversal",
)
SYMBOLS = 6
BARS = 400
#: The sample panel has no VNINDEX, so relative_strength reads one of its own symbols.
PARAMS: dict[str, dict[str, Any]] = {"relative_strength": {"benchmark": "BTCUSDT"}}


@pytest.fixture(autouse=True)
def _clean_registries() -> Any:
    yield
    ta.clear_custom()
    registry.clear()


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("playbook")
    (root / "alphas").mkdir()
    for name in PLAYBOOK:
        shutil.copy(ALPHAS / f"{name}.py", root / "alphas" / f"{name}.py")
    settings = load_settings({"VT_HOME": str(root)}).ensure()
    data_service.generate_sample(settings, symbols=SYMBOLS, bars_per_symbol=BARS)
    return root


@pytest.fixture
def settings(home: Path) -> Settings:
    return load_settings({"VT_HOME": str(home)}).ensure()


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it, so
# it is a person's own local call, the only caller that may name a file (issue 459).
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


def vth(home: Path, *args: str, typed: bool = False) -> subprocess.CompletedProcess[str]:
    """``vth <args>`` as a program starts it, or typed on a terminal with ``typed``."""
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS", "VT_DEBUG", "VT_UNSAFE_IMPORTS")
    }
    env["VT_HOME"] = str(home)
    return subprocess.run(
        [
            *((sys.executable, "-c", TERMINAL) if typed else ()),
            sys.executable,
            "-c",
            "from vector_trading.cli.main import main; main()",
            *args,
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
        check=False,
    )


@pytest.mark.parametrize("name", PLAYBOOK)
def test_the_file_passes_the_import_check(name: str) -> None:
    path = ALPHAS / f"{name}.py"

    registry.check_imports(path.read_text(encoding="utf-8"), str(path))


@pytest.mark.parametrize("name", PLAYBOOK)
def test_the_file_registers_its_alpha_with_the_check_on(name: str) -> None:
    found = registry.load_file(ALPHAS / f"{name}.py")

    assert [spec.name for spec in found] == [name]
    assert found[0].description


def test_every_playbook_file_loads_from_the_repository_alphas() -> None:
    errors = registry.discover_alphas(ALPHAS)

    assert errors == {}
    assert set(PLAYBOOK) <= set(registry.ALPHAS)


@pytest.mark.parametrize("name", PLAYBOOK)
def test_the_alpha_returns_one_number_per_row(settings: Settings, name: str) -> None:
    registry.discover_alphas(settings.alphas_dir)
    df, _ = window_service.load_window(settings, "sample_panel", {})

    weights = evaluate(registry.get_alpha(name), df, PARAMS.get(name))

    assert len(weights) == len(df)
    assert weights.dtype in ("Float64", "Int64")
    assert any(value not in (None, 0.0) for value in weights.to_list())


@pytest.mark.parametrize("name", PLAYBOOK)
def test_the_alpha_passes_the_look_ahead_check(settings: Settings, name: str) -> None:
    request = {
        "alpha": name,
        "dataset": "sample_panel",
        "params": PARAMS.get(name, {}),
        "check": {"samples": 30},
    }

    report = check_service.run_check(settings, request)

    assert report.prefix_status == "PASS", report.message
    assert report.ok(), report.message


@pytest.mark.parametrize("name", PLAYBOOK)
def test_vth_check_with_30_samples_passes(home: Path, name: str) -> None:
    out = vth(home, "check", "-a", name, "-d", "sample_panel", "--samples", "30", "--json")

    assert out.returncode == 0, out.stdout + out.stderr
    data = json.loads(out.stdout)["data"]
    assert data["prefix_status"] == "PASS"
    assert data["ok"] is True


@pytest.mark.parametrize("name", PLAYBOOK)
def test_vth_alphas_lint_accepts_the_file(home: Path, name: str) -> None:
    out = vth(home, "alphas", "lint", str(ALPHAS / f"{name}.py"), "--json", typed=True)

    assert out.returncode == 0, out.stdout + out.stderr


def test_liquidity_reversal_says_dollar_neutral_not_beta_neutral() -> None:
    text = (ALPHAS / "liquidity_reversal.py").read_text(encoding="utf-8")
    doc = text.split('"""')[1]

    assert "dollar neutral" in doc
    assert "not beta neutral" in doc


def test_liquidity_reversal_is_dollar_neutral_per_bar(settings: Settings) -> None:
    registry.discover_alphas(settings.alphas_dir)
    df, _ = window_service.load_window(settings, "sample_panel", {})
    weights = evaluate(registry.get_alpha("liquidity_reversal"), df).to_list()

    net: dict[Any, float] = {}
    gross: dict[Any, float] = {}
    for when, value in zip(df["datetime"].to_list(), weights, strict=True):
        net[when] = net.get(when, 0.0) + (value or 0.0)
        gross[when] = gross.get(when, 0.0) + abs(value or 0.0)
    traded = [when for when, total in gross.items() if total > 0]
    assert traded
    assert all(abs(net[when]) < 1e-9 for when in traded)
    assert all(abs(gross[when] - 1.0) < 1e-9 for when in traded)


def test_the_blend_matches_combine_alphas_with_its_weights(settings: Settings) -> None:
    from vector_trading import combine_alphas

    registry.discover_alphas(settings.alphas_dir)
    df, _ = window_service.load_window(settings, "sample_panel", {})
    blend = evaluate(registry.get_alpha("blend_momentum_reversal"), df).to_list()
    combined = combine_alphas({"cs_momentum": 0.6, "liquidity_reversal": 0.4})(df).to_list()

    for mine, theirs in zip(blend, combined, strict=True):
        assert (mine or 0.0) == pytest.approx(theirs, abs=1e-12)


def test_relative_strength_never_holds_the_benchmark(settings: Settings) -> None:
    registry.discover_alphas(settings.alphas_dir)
    df, _ = window_service.load_window(settings, "sample_panel", {})
    weights = evaluate(registry.get_alpha("relative_strength"), df, PARAMS["relative_strength"])

    held = {
        symbol
        for symbol, value in zip(df["symbol"].to_list(), weights.to_list(), strict=True)
        if value
    }
    assert held
    assert "BTCUSDT" not in held


SPEC_11 = ALPHAS.parent / "specs" / "11_ALPHA_REGISTRY_AND_PLAYBOOK.md"


def _spec_block(heading: str) -> str:
    """The Python block under ``heading`` in Spec 11."""
    text = SPEC_11.read_text(encoding="utf-8")
    after = text[text.index(heading) :]
    start = after.index("```python\n") + len("```python\n")
    return after[start : after.index("```", start)]


def test_the_spec_reading_another_instrument_runs_on_the_sample_by_position(
    settings: Settings, tmp_path: Path
) -> None:
    """Spec 11 section 5.5 passes the symbol to ``ta.ref`` by position, and names a symbol
    the sample panel has."""
    source = _spec_block("### 5.5 Reading another instrument")
    (call,) = [line for line in source.splitlines() if "ta.ref(" in line]
    assert "ta.ref(ret, benchmark)" in call
    (named,) = re.findall(r'"([A-Z0-9]+)"', call.split("#", 1)[1])
    df, _ = window_service.load_window(settings, "sample_panel", {})
    assert named in set(df["symbol"].to_list())
    path = tmp_path / "relative_strength_spec.py"
    path.write_text(source, encoding="utf-8")
    (spec,) = registry.load_file(path)

    weights = evaluate(spec, df, {"benchmark": named})

    held = {s for s, w in zip(df["symbol"].to_list(), weights.to_list(), strict=True) if w}
    assert held and named not in held


def test_vth_backtest_runs_an_alpha_that_passes_ta_arguments_by_position(home: Path) -> None:
    source = (
        "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"
        "@register_alpha('positional_top')\n"
        "def positional_top(df: DataFrame) -> Series:\n"
        "    ret = df['close'].pct_change(5)\n"
        "    bench = ta.ref(ret, 'BTCUSDT')\n"
        "    return ta.cs_top_n(ret - bench, 2) * 1.0\n"
    )
    (home / "alphas" / "positional_top.py").write_text(source, encoding="utf-8")
    try:
        out = vth(home, "backtest", "-a", "positional_top", "-d", "sample_panel", "--json")
    finally:
        (home / "alphas" / "positional_top.py").unlink()

    assert out.returncode == 0, out.stdout + out.stderr
    data = json.loads(out.stdout)["data"]
    assert data["metrics"]["trades"] > 0


CUSTOM_OPERATOR = (
    "from vector_trading import DataFrame, Series, register_alpha, register_ta, ta\n\n"
    "@register_ta({name})\n"
    "def ts_spread(x: Series, window: int = 5) -> Series:\n"
    "    return x - ta.ts_sma(x, window)\n\n"
    "@register_alpha('spread')\n"
    "def spread(df: DataFrame) -> Series:\n"
    "    return ta.ts_spread(df['close'])\n"
)


@pytest.mark.parametrize("decorator", ["'ts_spread'", "name='ts_spread'"])
def test_lint_knows_an_operator_the_file_registers(decorator: str) -> None:
    from vector_trading.services import lint

    diagnostics = lint.lint(CUSTOM_OPERATOR.format(name=decorator))

    assert diagnostics == []
    assert "ts_spread" not in ta.CUSTOM


def test_lint_still_refuses_an_operator_nobody_registers() -> None:
    from vector_trading.services import lint

    source = CUSTOM_OPERATOR.format(name="'ts_spread'").replace("ta.ts_spread(", "ta.ts_sprea(")

    codes = [d["code"] for d in lint.lint(source)]
    assert codes == ["unknown-operator"]
