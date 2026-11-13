"""Exception classes created in Rust (Spec 03, section 9; Spec 25, section 9)."""

from __future__ import annotations

from datetime import datetime

import pytest
from panels import hours, two_symbols

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading._core import errors

TREE = {
    "VectorTradingError": "Exception",
    "ConfigError": "VectorTradingError",
    "ProfileValidationError": "ConfigError",
    "DataError": "VectorTradingError",
    "AlphaError": "VectorTradingError",
    "AlphaNotFoundError": "AlphaError",
    "DuplicateAlphaError": "AlphaError",
    "AlphaImportError": "AlphaError",
    "AlphaOutputError": "AlphaError",
    "BannedMethodError": "AlphaError",
    "LookaheadBiasError": "VectorTradingError",
    "StoreError": "VectorTradingError",
    "CancelledError": "VectorTradingError",
    "PaperError": "VectorTradingError",
}


def test_exception_tree_matches_spec_03() -> None:
    for name, parent in TREE.items():
        cls = getattr(errors, name)
        assert cls.__bases__[0].__name__ == parent, name
        assert cls.__module__ == "vector_trading.errors"


def test_internal_error_is_outside_the_tree() -> None:
    assert issubclass(errors.InternalError, Exception)
    assert not issubclass(errors.InternalError, errors.VectorTradingError)


def test_errors_module_is_importable() -> None:
    import importlib

    module = importlib.import_module("vector_trading._core.errors")
    assert module.ConfigError is errors.ConfigError


def test_library_errors_carry_details_and_code() -> None:
    with pytest.raises(errors.DataError) as caught:
        _core._panel_from_columns(
            {
                "datetime": [_core_time(1)],
                "symbol": ["A"],
                "open": [0.0],
                "high": [1.0],
                "low": [0.5],
                "close": [1.0],
                "volume": [1.0],
            }
        )
    assert caught.value.details["column"] == "open"
    assert caught.value.details["row"] == "0"
    assert caught.value.code == "DATA_ERROR"
    assert caught.value.problems == []


def _core_time(hour: int) -> datetime:
    return hours(hour)


def test_every_message_says_what_and_how_to_fix() -> None:
    df = two_symbols()
    cases = [
        lambda: df["close"].rolling(0),
        lambda: df["close"].diff(0),
        lambda: df["close"].shift(-1),
        lambda: df["close"].sum(),
        lambda: df["nope"],
    ]
    for case in cases:
        with pytest.raises(errors.VectorTradingError) as caught:
            case()
        assert len(str(caught.value)) > 30


def test_profile_validation_error_has_problems() -> None:
    with pytest.raises(errors.ProfileValidationError) as caught:
        _core.MarketProfile(market_id="x", lot_size=0, board_lot=1)  # type: ignore[call-arg]
    problems = dict(caught.value.problems)
    assert problems["lot_size"] == "must be > 0, got 0"
    assert "did you mean 'lot_size'" in problems["board_lot"]
    assert isinstance(caught.value, errors.ConfigError)
    assert caught.value.code == "PROFILE_INVALID"


def test_builtin_type_error_is_used_for_bad_operands() -> None:
    with pytest.raises(TypeError, match="Compare"):
        two_symbols()["close"] & True
