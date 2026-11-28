"""The alpha host's output checks and error mapping (Spec 03 sections 3 and 9, Spec 04 section 12,
Spec 11 section 2, Spec 25 sections 7 and 9).

A Series of another DataFrame or of another length is ``AlphaOutputError``; an exception raised by
alpha code and an unknown parameter are ``AlphaError``, which the command line reports as
``ALPHA_ERROR`` with exit code 1.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from panels import only_a, two_symbols

from vector_trading.cli.runner import EXIT_BUG, EXIT_USER, error_info
from vector_trading.errors import (
    AlphaError,
    AlphaOutputError,
    BannedMethodError,
    InternalError,
)
from vector_trading.host import evaluate, registry, resolve_params


@pytest.fixture(autouse=True)
def _clean_registry() -> Any:
    yield
    registry.clear()


def alpha(fn: Callable[..., Any], name: str = "probe") -> registry.AlphaSpec:
    registry.register_alpha(name)(fn)
    return registry.get_alpha(name)


# ---- output checks ---------------------------------------------------------------------------


def test_a_series_built_from_df_is_returned() -> None:
    def ok(df: Any) -> Any:
        return df["close"] * 1.0

    assert evaluate(alpha(ok), two_symbols()).to_list() == [1.0, 2.0, 3.0, 10.0, 20.0, 30.0]


def test_a_series_of_another_dataframe_is_an_output_error() -> None:
    other = two_symbols()

    def foreign(df: Any) -> Any:
        return other["close"] * 1.0

    with pytest.raises(AlphaOutputError, match="another DataFrame"):
        evaluate(alpha(foreign), two_symbols())


def test_a_shorter_series_is_an_output_error() -> None:
    short = only_a()

    def shorter(df: Any) -> Any:
        return short["close"] * 1.0

    with pytest.raises(AlphaOutputError, match="returned 3 rows, but df has 6"):
        evaluate(alpha(shorter), two_symbols())


def test_a_boolean_series_of_another_dataframe_is_an_output_error() -> None:
    other = two_symbols()

    def foreign(df: Any) -> Any:
        return other["close"] > 2.0

    with pytest.raises(AlphaOutputError):
        evaluate(alpha(foreign), two_symbols())


# ---- exceptions raised by alpha code ----------------------------------------------------------


def test_a_value_error_in_alpha_code_becomes_alpha_error() -> None:
    def broken(df: Any) -> Any:
        raise ValueError("window must be positive")

    with pytest.raises(AlphaError) as caught:
        evaluate(alpha(broken, "broken"), two_symbols())

    error = caught.value
    assert type(error) is AlphaError
    assert str(error) == "alpha 'broken' raised ValueError: window must be positive"
    assert isinstance(error.__cause__, ValueError)
    assert "ValueError: window must be positive" in error.details["traceback"]


def test_a_type_error_in_alpha_code_becomes_alpha_error() -> None:
    def wrong_type(df: Any) -> Any:
        return df["close"] + "text"

    with pytest.raises(AlphaError, match="alpha 'probe' raised TypeError"):
        evaluate(alpha(wrong_type), two_symbols())


def test_library_errors_pass_through_unchanged() -> None:
    def banned(df: Any) -> Any:
        return df["close"].sum()

    with pytest.raises(BannedMethodError):
        evaluate(alpha(banned), two_symbols())


def test_an_internal_error_is_not_wrapped() -> None:
    def internal(df: Any) -> Any:
        raise InternalError("a Rust bug")

    with pytest.raises(InternalError):
        evaluate(alpha(internal), two_symbols())


def test_mixing_two_dataframes_inside_the_alpha_stays_alpha_error() -> None:
    other = two_symbols()

    def mixed(df: Any) -> Any:
        return df["close"] + other["close"]

    with pytest.raises(AlphaError, match="different DataFrames") as caught:
        evaluate(alpha(mixed), two_symbols())
    assert type(caught.value) is AlphaError


# ---- parameters ------------------------------------------------------------------------------


def test_an_unknown_parameter_is_alpha_error_listing_the_valid_names() -> None:
    def windowed(df: Any, fast: int = 5, slow: int = 20) -> Any:
        return df["close"] * 1.0

    spec = alpha(windowed)

    with pytest.raises(AlphaError) as caught:
        resolve_params(spec, {"fats": 3})

    assert type(caught.value) is AlphaError
    assert "no parameter 'fats'" in str(caught.value)
    assert "Its parameters are: fast, slow." in str(caught.value)


# ---- error codes -----------------------------------------------------------------------------


def test_alpha_error_maps_to_alpha_error_and_exit_1() -> None:
    error, code = error_info(AlphaError("alpha 'x' raised ValueError: boom"))

    assert (error["code"], code) == ("ALPHA_ERROR", EXIT_USER)
    assert error["message"] == "alpha 'x' raised ValueError: boom"


def test_subclasses_keep_their_own_codes() -> None:
    assert error_info(AlphaOutputError("x"))[0]["code"] == "ALPHA_OUTPUT"
    assert error_info(BannedMethodError("x"))[0]["code"] == "BANNED_METHOD"


def test_an_internal_error_stays_internal_and_exit_2() -> None:
    error, code = error_info(InternalError("bug"))

    assert (error["code"], code) == ("INTERNAL", EXIT_BUG)


# ---- the command line ------------------------------------------------------------------------

BAD_ALPHAS = """from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="raises")
def raises(df: DataFrame) -> Series:
    raise ValueError("bad window")


@register_alpha(name="windowed")
def windowed(df: DataFrame, fast: int = 5, slow: int = 20) -> Series:
    return df["close"] * 1.0
"""


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Path:
    home = tmp_path_factory.mktemp("vt_home")
    (home / "alphas").mkdir()
    (home / "alphas" / "bad.py").write_text(BAD_ALPHAS)
    out = vth(home, "data", "sample", "--symbols", "2", "--bars", "60", "--json")
    assert out.returncode == 0, out.stdout + out.stderr
    return home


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


def check_json(home: Path, *args: str) -> tuple[int, dict[str, Any]]:
    out = vth(home, "check", "-d", "sample_panel", "--no-lookback", "--json", *args)
    return out.returncode, json.loads(out.stdout)


def test_the_command_reports_an_alpha_exception_as_alpha_error_exit_1(home: Path) -> None:
    code, envelope = check_json(home, "-a", "raises")

    assert code == 1, envelope
    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "ALPHA_ERROR"
    assert envelope["error"]["message"] == "alpha 'raises' raised ValueError: bad window"
    assert "ValueError: bad window" in envelope["error"]["details"]["traceback"]


def test_the_command_reports_an_unknown_parameter_as_alpha_error_exit_1(home: Path) -> None:
    code, envelope = check_json(home, "-a", "windowed", "-P", "fats=3")

    assert code == 1, envelope
    assert envelope["error"]["code"] == "ALPHA_ERROR"
    assert "no parameter 'fats'" in envelope["error"]["message"]
    assert "Its parameters are: fast, slow." in envelope["error"]["message"]


def test_the_command_text_mode_names_the_code_on_stderr(home: Path) -> None:
    out = vth(home, "check", "-d", "sample_panel", "--no-lookback", "-a", "raises")

    assert out.returncode == 1, out.stdout + out.stderr
    assert "ALPHA_ERROR" in out.stderr
    assert "Traceback" not in out.stderr
