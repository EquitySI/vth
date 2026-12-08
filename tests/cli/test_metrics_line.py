"""The metrics line (Spec 16 section 17.5): seven keys, one order, one text form."""

from __future__ import annotations

import math

import pytest

from vector_trading.cli import metrics_line

#: The first example of Spec 16 section 17.5.
TRADED = {
    "total_return": 0.1834,
    "sharpe_ratio": 1.42,
    "max_drawdown": -0.0912,
    "fee_rate": 0.0042,
    "turnover": 12.3,
    "win_rate": 0.54,
    "round_trips": 132,
}
TRADED_TEXT = (
    "Return +18.3 %  Sharpe 1.42  MDD -9.1 %  Fee 0.42 % / Turnover 12.3x  Win 54 % of 132"
)

#: The second example: a run of 12 days with no trade.
IDLE = {
    "total_return": 0.0,
    "sharpe_ratio": None,
    "max_drawdown": 0.0,
    "fee_rate": 0.0,
    "turnover": 0.0,
    "win_rate": None,
    "round_trips": 0,
}
IDLE_TEXT = "Return 0.0 %  Sharpe -  MDD 0.0 %  Fee 0.00 % / Turnover 0.0x  Win -"

NOTHING_TEXT = "Return -  Sharpe -  MDD -  Fee - / Turnover -  Win -"


def test_the_keys_and_their_order() -> None:
    assert metrics_line.KEYS == (
        "total_return",
        "sharpe_ratio",
        "max_drawdown",
        "fee_rate",
        "turnover",
        "win_rate",
        "round_trips",
    )


@pytest.mark.parametrize(("metrics", "text"), [(TRADED, TRADED_TEXT), (IDLE, IDLE_TEXT)])
def test_the_two_examples_of_the_spec(metrics: dict[str, float | None], text: str) -> None:
    assert metrics_line.text(metrics) == text


def test_the_order_does_not_follow_the_mapping() -> None:
    assert metrics_line.text(dict(reversed(list(TRADED.items())))) == TRADED_TEXT


def test_every_null_and_every_missing_key_is_a_dash() -> None:
    assert metrics_line.text(dict.fromkeys(metrics_line.KEYS)) == NOTHING_TEXT
    assert metrics_line.text({}) == NOTHING_TEXT


@pytest.mark.parametrize(
    ("key", "text"),
    [
        ("total_return", TRADED_TEXT.replace("+18.3 %", "-")),
        ("sharpe_ratio", TRADED_TEXT.replace("1.42", "-")),
        ("max_drawdown", TRADED_TEXT.replace("-9.1 %", "-")),
        ("fee_rate", TRADED_TEXT.replace("0.42 %", "-")),
        ("turnover", TRADED_TEXT.replace("12.3x", "-")),
        ("win_rate", TRADED_TEXT.replace("54 % of 132", "-")),
        ("round_trips", TRADED_TEXT.replace(" of 132", "")),
    ],
)
def test_one_null_is_a_dash_in_its_own_place(key: str, text: str) -> None:
    assert metrics_line.text({**TRADED, key: None}) == text


def test_a_value_that_is_not_finite_is_a_dash() -> None:
    assert metrics_line.text(dict.fromkeys(metrics_line.KEYS, math.nan)) == NOTHING_TEXT
    assert metrics_line.text(dict.fromkeys(metrics_line.KEYS, math.inf)) == NOTHING_TEXT


def test_large_figures_are_grouped_and_a_large_turnover_has_no_decimals() -> None:
    metrics = {**TRADED, "total_return": 12.345, "turnover": 1234.4, "round_trips": 1500.0}
    assert metrics_line.text(metrics) == (
        "Return +1,234.5 %  Sharpe 1.42  MDD -9.1 %  Fee 0.42 % / Turnover 1,234x  Win 54 % of 1,500"
    )


def test_fill_adds_the_keys_a_row_lacks_as_null_and_keeps_the_rest() -> None:
    filled = metrics_line.fill({"total_return": 0.1, "trades": 3})
    assert filled == {**dict.fromkeys(metrics_line.KEYS), "total_return": 0.1, "trades": 3}


def test_fill_leaves_a_row_with_no_result_as_it_is() -> None:
    assert metrics_line.fill(None) is None
