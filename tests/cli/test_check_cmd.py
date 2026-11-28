"""``pbt check`` through the app: the prefix test, the lookback measurement and their flags."""

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from tests.cli.conftest import Out
from vector_trading import ta
from vector_trading.host import registry

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
BARS = 1500
SYMBOLS = 2

HEADER = "from vector_trading import DataFrame, Series, register_alpha, ta\n\n"

FILES = {
    "sma_ratio": HEADER
    + (
        "@register_alpha(name='sma_ratio')\n"
        "def sma_ratio(df: DataFrame) -> Series:\n"
        "    return df['close'] / ta.ts_sma(df['close'], 20) - 1\n"
    ),
    "ema_ratio": HEADER
    + (
        "@register_alpha(name='ema_ratio', tags=('trend',))\n"
        "def ema_ratio(df: DataFrame, span: int = 50) -> Series:\n"
        "    return df['close'] / ta.ts_ema(df['close'], span=span) - 1\n"
    ),
    "ema_declared": HEADER
    + (
        "@register_alpha(name='ema_declared', lookback=100)\n"
        "def ema_declared(df: DataFrame, span: int = 50) -> Series:\n"
        "    return df['close'] / ta.ts_ema(df['close'], span=span) - 1\n"
    ),
    "obv_raw": HEADER
    + (
        "@register_alpha(name='obv_raw')\n"
        "def obv_raw(df: DataFrame) -> Series:\n"
        "    return ta.ts_obv(df['close'], df['volume'])\n"
    ),
    "leaky": HEADER
    + (
        "def row_count(x: Series) -> Series:\n"
        "    return x * 0.0 + float(len(x))\n\n"
        "if 'ts_row_count' not in ta.CUSTOM:\n"
        "    ta.register_ta('ts_row_count')(row_count)\n\n"
        "@register_alpha(name='leaky')\n"
        "def leaky(df: DataFrame) -> Series:\n"
        "    return ta.ts_row_count(df['close'])\n"
    ),
}


@pytest.fixture(autouse=True)
def _clean_registries() -> Any:
    yield
    ta.clear_custom()
    registry.clear()


@pytest.fixture
def check(pbt: Callable[..., Out], home: Path) -> Callable[..., Out]:
    """``pbt check -d sample_panel ...`` in a home with the test alphas and a 1500-bar panel."""
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    for name, source in FILES.items():
        (home / "alphas" / f"{name}.py").write_text(source)
    sample = pbt("data", "sample", "--bars", str(BARS), "--symbols", str(SYMBOLS))
    assert sample.code == 0, sample.stderr

    def run(*args: str) -> Out:
        return pbt("check", "-d", "sample_panel", *args)

    return run


def data(out: Out, code: int = 0) -> dict[str, Any]:
    assert out.code == code, out.stderr + out.stdout
    return out.json()["data"]


def test_the_sample_alpha_passes_with_every_report_field(check: Callable[..., Out]) -> None:
    report = data(check("-a", "sample_momentum", "--samples", "30", "--json"))
    assert report["ok"] is True
    assert report["prefix_status"] == "PASS"
    assert report["prefix_bars_tested"] == 31
    assert report["lookback_status"] in {"OK", "UNBOUNDED"}
    for key in (
        "alpha",
        "params",
        "data_fingerprint",
        "prefix_mismatches",
        "lookback_measured",
        "lookback_declared",
        "worst_difference",
        "alpha_eval_seconds",
        "causal",
        "message",
        "rows_checked",
    ):
        assert key in report
    assert report["causal"] is True
    assert report["rows_checked"] == 31 * SYMBOLS


def test_a_leaky_alpha_exits_3_with_the_first_bad_bar(check: Callable[..., Out]) -> None:
    report = data(check("-a", "leaky", "--no-lookback", "--json"), code=3)
    assert report["ok"] is False and report["causal"] is False
    assert report["prefix_status"] == "FAIL"
    first = report["prefix_mismatches"][0]
    assert first["full_value"] == float(BARS * SYMBOLS)
    assert first["datetime"] in report["message"]
    assert len(report["prefix_mismatches"]) == 20


def test_sampling_is_deterministic(check: Callable[..., Out]) -> None:
    once = data(check("-a", "leaky", "--no-lookback", "--samples", "5", "--json"), code=3)
    again = data(check("-a", "leaky", "--no-lookback", "--samples", "5", "--json"), code=3)
    assert once["prefix_mismatches"] == again["prefix_mismatches"]
    assert len({m["datetime"] for m in once["prefix_mismatches"]}) == 6


def test_samples_and_full_set_the_tested_bars(
    check: Callable[..., Out], pbt: Callable[..., Out]
) -> None:
    sampled = data(check("-a", "sma_ratio", "--samples", "10", "--no-lookback", "--json"))
    assert sampled["prefix_bars_tested"] == 11
    assert pbt("data", "sample", "small", "--bars", "60", "--symbols", str(SYMBOLS)).code == 0
    every = data(
        pbt("check", "-d", "small", "-a", "sma_ratio", "--full", "--no-lookback", "--json")
    )
    assert every["prefix_bars_tested"] == 60
    assert every["rows_checked"] == 60 * SYMBOLS


def test_sma20_measures_32(check: Callable[..., Out]) -> None:
    report = data(check("-a", "sma_ratio", "--json"))
    assert report["lookback_status"] == "OK"
    assert report["lookback_measured"] == 32


def test_ema50_measures_between_256_and_1024(check: Callable[..., Out]) -> None:
    report = data(check("-a", "ema_ratio", "--json"))
    assert report["lookback_status"] == "OK"
    assert 256 <= report["lookback_measured"] <= 1024


def test_obv_is_unbounded_and_still_ok(check: Callable[..., Out]) -> None:
    report = data(check("-a", "obv_raw", "--json"))
    assert report["lookback_status"] == "UNBOUNDED"
    assert report["lookback_measured"] is None
    assert report["ok"] is True


def test_declared_too_small_exits_3(check: Callable[..., Out]) -> None:
    report = data(check("-a", "ema_declared", "--json"), code=3)
    assert report["lookback_status"] == "DECLARED_TOO_SMALL"
    assert report["lookback_declared"] == 100
    assert report["prefix_status"] == "PASS"
    assert report["ok"] is False


def test_max_lookback_limits_the_windows(check: Callable[..., Out]) -> None:
    short = data(check("-a", "ema_ratio", "--max-lookback", "128", "--json"))
    assert short["lookback_status"] == "UNBOUNDED"
    long = data(check("-a", "ema_ratio", "--max-lookback", "1024", "--json"))
    assert long["lookback_status"] == "OK"


def test_no_lookback_skips_the_measurement(check: Callable[..., Out]) -> None:
    report = data(check("-a", "ema_ratio", "--no-lookback", "--json"))
    assert report["lookback_status"] == "SKIP"
    assert report["lookback_measured"] is None


def test_atol_and_rtol_set_the_tolerance(check: Callable[..., Out]) -> None:
    loose = data(check("-a", "ema_ratio", "--atol", "1", "--json"))
    assert loose["lookback_measured"] == 32
    relative = data(check("-a", "ema_ratio", "--atol", "0", "--rtol", "1e6", "--json"))
    assert relative["lookback_measured"] == 32


def test_a_bad_flag_value_is_a_config_error(check: Callable[..., Out]) -> None:
    out = check("-a", "sma_ratio", "--samples", "0", "--json")
    assert out.code == 1
    assert out.json()["error"]["code"] == "CONFIG_ERROR"


def test_the_text_report(check: Callable[..., Out]) -> None:
    out = check("-a", "ema_ratio")
    assert out.code == 0, out.stderr
    assert "prefix test" in out.stdout and "PASS (31 bars tested)" in out.stdout
    assert "measured" in out.stdout and "Result: ok" in out.stdout
    leaky = check("-a", "leaky", "--no-lookback")
    assert leaky.code == 3
    assert "Prefix value" in leaky.stdout and "Result: failed" in leaky.stdout


def test_alphas_list_shows_the_declared_lookback_and_tags(
    pbt: Callable[..., Out], check: Callable[..., Out]
) -> None:
    items = {row["name"]: row for row in data(pbt("alphas", "list", "--json"))["items"]}
    assert items["ema_declared"]["lookback"] == 100
    assert items["ema_ratio"]["tags"] == ["trend"]
