"""The message ``to_polars()`` raises: Python Polars interop is not built (Spec 25 section 8)."""

from __future__ import annotations

import re

import pytest
from panels import two_symbols

from vector_trading._core import errors

MESSAGE = "to_polars() is not available: Python Polars interop is not built."


def test_series_to_polars_names_only_what_exists() -> None:
    with pytest.raises(errors.ConfigError, match=re.escape(MESSAGE)) as raised:
        two_symbols()["close"].to_polars()
    assert "feature" not in str(raised.value)
    assert "Rebuild" not in str(raised.value)


def test_dataframe_to_polars_gives_the_same_message() -> None:
    with pytest.raises(errors.ConfigError, match=re.escape(MESSAGE)):
        two_symbols().to_polars()
