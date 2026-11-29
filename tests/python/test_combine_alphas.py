"""``combine_alphas`` and ``backtest --combine`` (Spec 10 section 7, Spec 13 section 4.2)."""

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

from vector_trading import combine_alphas, ta
from vector_trading.errors import (
    AlphaImportError,
    AlphaNotFoundError,
    ConfigError,
    LookaheadBiasError,
)
from vector_trading.host import combine, registry
from vector_trading.services import backtest as backtest_service
from vector_trading.services import check as check_service
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.store import Store

BARS = 300
SYMBOLS = 3
EXIT_USER = 1
EXIT_CHECK = 3

HEADER = "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"

TREND = HEADER + (
    "@register_alpha(name='trend')\n"
    "def trend(df: DataFrame) -> Series:\n"
    "    return (df['close'] > ta.ts_sma(df['close'], 20)) * 3.0\n"
)
REVERSAL = HEADER + (
    "@register_alpha(name='reversal')\n"
    "def reversal(df: DataFrame) -> Series:\n"
    "    return ta.cs_demean(df['close'].pct_change(5)) * -7.0\n"
)
# Keeps the first evaluation's row count in its module: only a freshly loaded module per
# evaluation lets the prefix test see it.
MODULE_STATE = HEADER + (
    "ROWS: list[float] = []\n\n"
    "@register_alpha(name='module_state')\n"
    "def module_state(df: DataFrame) -> Series:\n"
    "    if not ROWS:\n"
    "        ROWS.append(float(len(df)))\n"
    "    return df['close'] - ROWS[0]\n"
)
# Weighs symbols by the number of rows it is given, which grows with the later bars.
LEAKY = HEADER + (
    "def rows_seen(x: Series) -> Series:\n"
    "    return x * 0.0 + float(len(x))\n\n"
    "if 'ts_rows_seen' not in ta.CUSTOM:\n"
    "    ta.register_ta('ts_rows_seen')(rows_seen)\n\n"
    "@register_alpha(name='leaky')\n"
    "def leaky(df: DataFrame) -> Series:\n"
    "    return df['close'] - ta.ts_rows_seen(df['close'])\n"
)
UNCHECKED = (
    "import os\n\n"
    + HEADER
    + (
        "@register_alpha(name='unchecked')\n"
        "def unchecked(df: DataFrame) -> Series:\n"
        "    return df['close'] * 0.0 + 1.0\n"
    )
)
ALPHAS = {
    "trend": TREND,
    "reversal": REVERSAL,
    "module_state": MODULE_STATE,
    "unchecked": UNCHECKED,
}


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


@pytest.fixture
def panel(settings: Settings) -> Any:
    registry.discover_alphas(settings.alphas_dir)
    from vector_trading.services import window as window_service

    df, _ = window_service.load_window(settings, "sample_panel", {})
    return df


def vth(home: Path, *args: str, **extra_env: str) -> subprocess.CompletedProcess[str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS", "VT_DEBUG", "VT_BOT_ID")
    }
    env["VT_HOME"] = str(home)
    env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-c", "from vector_trading.cli.main import main; main()", *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
        check=False,
    )


def gross_by_time(df: Any, weights: Any) -> dict[Any, float]:
    gross: dict[Any, float] = {}
    for when, value in zip(df["datetime"].to_list(), weights.to_list(), strict=True):
        gross[when] = gross.get(when, 0.0) + abs(value or 0.0)
    return gross


def by_row(df: Any, weights: Any) -> dict[tuple[Any, str], float | None]:
    keys = zip(df["datetime"].to_list(), df["symbol"].to_list(), strict=True)
    return dict(zip(keys, weights.to_list(), strict=True))


# ---- combine_alphas ----------------------------------------------------------------------------


def test_normalize_scales_each_component_to_gross_one_before_weighting(panel: Any) -> None:
    one = combine_alphas({"trend": 1.0}, normalize=True)(panel)
    blended = combine_alphas({"trend": 0.4, "reversal": 0.6}, normalize=True)(panel)
    trend = ta.cs_scale(registry.get_alpha("trend").bind()(panel) * 1.0)
    reversal = ta.cs_scale(registry.get_alpha("reversal").bind()(panel))

    gross = [g for g in gross_by_time(panel, one).values() if g > 0]
    assert gross
    assert all(abs(g - 1.0) < 1e-9 for g in gross)
    expected = by_row(panel, (trend * 0.4).fillna(0.0) + (reversal * 0.6).fillna(0.0))
    for key, value in by_row(panel, blended).items():
        assert value == pytest.approx(expected[key], abs=1e-12)


def test_without_normalize_outputs_are_summed_as_they_are(panel: Any) -> None:
    blended = combine_alphas({"trend": 0.5, "reversal": 2.0}, normalize=False)(panel)
    trend = registry.get_alpha("trend").bind()(panel) * 1.0
    reversal = registry.get_alpha("reversal").bind()(panel)

    expected = by_row(panel, (trend * 0.5).fillna(0.0) + (reversal * 2.0).fillna(0.0))
    for key, value in by_row(panel, blended).items():
        assert value == pytest.approx(expected[key], abs=1e-12)
    assert max(gross_by_time(panel, blended).values()) > 1.5


def test_an_unknown_component_raises_alpha_not_found(panel: Any) -> None:
    with pytest.raises(AlphaNotFoundError, match="nope"):
        combine_alphas({"trend": 0.5, "nope": 0.5})


@pytest.mark.parametrize(
    "weights",
    [{}, {"trend": float("nan")}, {"trend": True}, {"trend": "0.5"}, {"../trend": 1.0}],
)
def test_bad_weights_are_refused(panel: Any, weights: dict[str, Any]) -> None:
    with pytest.raises(ConfigError):
        combine_alphas(weights)


@pytest.mark.parametrize(
    ("text", "parsed"),
    [
        ("a=0.4,b=0.6", {"a": 0.4, "b": 0.6}),
        (" trend = 1 , reversal=-0.5 ", {"trend": 1.0, "reversal": -0.5}),
    ],
)
def test_the_combine_text_is_parsed(text: str, parsed: dict[str, float]) -> None:
    assert combine.parse_combine(text) == parsed


@pytest.mark.parametrize(
    "text", ["", "a", "a=x", "a=0.4,a=0.6", "a/b=1", "../x=1", "A=1", "a=inf", "a=1,,b"]
)
def test_bad_combine_text_is_refused(text: str) -> None:
    with pytest.raises(ConfigError):
        combine.parse_combine(text)


# ---- the services ------------------------------------------------------------------------------


def combine_request(weights: dict[str, float], **extra: Any) -> dict[str, Any]:
    return {"alpha": None, "combine": weights, "dataset": "sample_panel", **extra}


def test_the_backtest_service_runs_a_combine_request(settings: Settings) -> None:
    store = Store(settings.db_path)
    result = backtest_service.run_backtest(
        settings, store, combine_request({"trend": 0.4, "reversal": 0.6})
    )

    assert result["alpha"] == "combine:reversal=0.6,trend=0.4"
    assert result["diagnostics"]["checked"] is True
    assert result["metrics"]["trades"] > 0


def test_resolve_alpha_names_no_component_registered_nowhere(settings: Settings) -> None:
    with pytest.raises(AlphaNotFoundError):
        backtest_service.resolve_alpha(settings, combine_request({"trend": 0.5, "nope": 0.5}))


def test_a_component_that_fails_the_import_check_cannot_be_combined(settings: Settings) -> None:
    with pytest.raises(AlphaNotFoundError, match="unchecked"):
        backtest_service.resolve_alpha(settings, combine_request({"unchecked": 1.0}))


def test_a_component_loaded_without_the_import_check_cannot_be_combined(
    settings: Settings,
) -> None:
    registry._grant_unsafe_imports()
    try:
        registry.load_file(settings.alphas_dir / "unchecked.py", unsafe_imports=True)
        with pytest.raises((AlphaImportError, AlphaNotFoundError)):
            backtest_service.resolve_alpha(settings, combine_request({"unchecked": 1.0}))
    finally:
        registry._unsafe_granted = False


def test_a_component_registered_by_an_import_cannot_be_combined(settings: Settings) -> None:
    @registry.register_alpha(name="imported")
    def imported(df: Any) -> Any:
        return df["close"] * 0.0

    with pytest.raises(AlphaImportError, match="imported"):
        backtest_service.resolve_alpha(settings, combine_request({"imported": 1.0}))


@pytest.mark.parametrize(
    "extra",
    [
        {"unsafe_imports": True},
        {"source": TREND},
        {"params": {"k": 1}},
    ],
)
def test_combine_refuses_what_could_load_unchecked_code(
    settings: Settings, extra: dict[str, Any]
) -> None:
    with pytest.raises(ConfigError):
        backtest_service.resolve_alpha(settings, combine_request({"trend": 1.0}, **extra))


def test_a_component_name_cannot_reach_a_file(settings: Settings, tmp_path: Path) -> None:
    outside = tmp_path / "outside.py"
    outside.write_text(TREND.replace("'trend'", "'outside'"))

    with pytest.raises(ConfigError):
        backtest_service.resolve_alpha(settings, combine_request({"../outside": 1.0}))
    assert "outside" not in registry.ALPHAS


def test_the_check_fails_a_combination_with_a_leaking_component(settings: Settings) -> None:
    (settings.alphas_dir / "leaky.py").write_text(LEAKY)
    report = check_service.run_check(
        settings, combine_request({"trend": 0.5, "leaky": 0.5}, check={"lookback": False})
    )

    assert report.prefix_status == "FAIL", report.message


def test_the_check_reloads_every_component_for_every_evaluation(settings: Settings) -> None:
    report = check_service.run_check(
        settings,
        combine_request({"trend": 0.5, "module_state": 0.5}, check={"lookback": False}),
    )

    assert report.prefix_status == "FAIL", report.message


def test_the_check_passes_a_combination_of_causal_alphas(settings: Settings) -> None:
    report = check_service.run_check(
        settings, combine_request({"trend": 0.4, "reversal": 0.6}, check={"lookback": False})
    )

    assert report.prefix_status == "PASS", report.message


def test_a_backtest_of_a_leaking_combination_is_refused(settings: Settings) -> None:
    (settings.alphas_dir / "leaky.py").write_text(LEAKY)
    store = Store(settings.db_path)

    with pytest.raises(LookaheadBiasError):
        backtest_service.run_backtest(
            settings, store, combine_request({"trend": 0.5, "leaky": 0.5}, save=False)
        )


# ---- the command -------------------------------------------------------------------------------


def test_backtest_combine_runs_a_backtest(settings: Settings) -> None:
    out = vth(
        settings.home, "backtest", "--combine", "trend=0.4,reversal=0.6", "-d", "sample_panel",
        "--json",
    )  # fmt: skip

    assert out.returncode == 0, out.stdout + out.stderr
    data = json.loads(out.stdout)["data"]
    assert data["alpha"] == "combine:reversal=0.6,trend=0.4"
    assert data["diagnostics"]["checked"] is True
    assert data["saved"] is True


def test_backtest_combine_with_an_unknown_component_fails(settings: Settings) -> None:
    out = vth(settings.home, "backtest", "--combine", "trend=0.5,nope=0.5", "-d", "sample_panel")

    assert out.returncode == EXIT_USER, out.stdout + out.stderr
    assert "nope" in out.stderr


def test_backtest_combine_exits_3_on_a_leaking_component(settings: Settings) -> None:
    (settings.alphas_dir / "leaky.py").write_text(LEAKY)
    out = vth(
        settings.home, "backtest", "--combine", "trend=0.5,leaky=0.5", "-d", "sample_panel",
        "--no-save", "--json",
    )  # fmt: skip

    assert out.returncode == EXIT_CHECK, out.stdout + out.stderr


@pytest.mark.parametrize(
    "extra",
    [
        ("-a", "trend"),
        ("-s", "alphas/trend.py"),
        ("-P", "k=1"),
        ("--unsafe-imports",),
    ],
)
def test_backtest_combine_refuses_other_alpha_inputs(
    settings: Settings, extra: tuple[str, ...]
) -> None:
    out = vth(
        settings.home, "backtest", "--combine", "trend=1", "-d", "sample_panel", *extra,
    )  # fmt: skip

    assert out.returncode == EXIT_USER, out.stdout + out.stderr


def test_backtest_combine_of_a_program_loads_only_checked_components(settings: Settings) -> None:
    out = vth(
        settings.home, "backtest", "--combine", "unchecked=1", "-d", "sample_panel",
        VT_UNSAFE_IMPORTS="1",
    )  # fmt: skip

    assert out.returncode == EXIT_USER, out.stdout + out.stderr
    assert "unchecked" in out.stderr


def gateway(settings: Settings, *argv: str) -> dict[str, Any]:
    from fastapi.testclient import TestClient

    from vector_trading.server.app import create_app

    with TestClient(create_app(settings, web_dist=settings.home / "none")) as client:
        body: dict[str, Any] = client.post("/api/v1/cli", json={"argv": list(argv)}).json()
    return body


def test_the_gateway_runs_a_blend_of_checked_alphas(settings: Settings) -> None:
    out = gateway(
        settings, "backtest", "--combine", "trend=0.4,reversal=0.6", "-d", "sample_panel",
        "--no-save",
    )  # fmt: skip

    assert out["ok"] is True, out
    assert out["data"]["alpha"] == "combine:reversal=0.6,trend=0.4"


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        (("--combine", "unchecked=1"), "ALPHA_NOT_FOUND"),
        (("--combine", "unchecked=1", "--unsafe-imports"), "CONFIG_ERROR"),
        (("--combine", "../alphas/trend=1"), "CONFIG_ERROR"),
        (("--combine", "trend=1", "-s", "alphas/trend.py"), "CONFIG_ERROR"),
    ],
)
def test_the_gateway_cannot_combine_unchecked_code_or_name_a_file(
    settings: Settings, extra: tuple[str, ...], code: str
) -> None:
    out = gateway(settings, "backtest", "-d", "sample_panel", "--no-save", *extra)

    assert out["ok"] is False, out
    assert out["error"]["code"] == code, out
    assert "unchecked" not in registry.ALPHAS


def test_backtest_combine_names_no_file(settings: Settings, tmp_path: Path) -> None:
    out = vth(
        settings.home, "backtest", "--combine", f"{tmp_path}/alphas/trend=1", "-d",
        "sample_panel",
    )  # fmt: skip

    assert out.returncode == EXIT_USER, out.stdout + out.stderr
