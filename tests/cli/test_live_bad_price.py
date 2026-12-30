"""A bar with a bad price in the dataset of a live run (issue 1372, REC-R4).

``vth live run`` on the fake connector, whose account holds 0.5 BTC: a price that is NaN, infinite,
zero or negative counts as no bar of that symbol. The other symbol gets the orders of a dataset
without that bar, and the report names the price.
"""

import json
import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from tests.cli.test_live_run import add_account, audit_rows, data_of, failed, fake_orders
from vector_trading.services import data, paper
from vector_trading.services import live as live_service
from vector_trading.services.settings import load_settings

Pbt = Callable[..., Any]
#: The newest bar of the sample panel, and one interval later.
LAST = datetime(2024, 1, 11, tzinfo=UTC)
NOW = LAST + timedelta(hours=1)
NEWEST = pl.col("datetime") == LAST
PRICES = ("open", "high", "low", "close")
BAD = {"nan": math.nan, "inf": math.inf, "-inf": -math.inf, "0.0": 0.0, "-5.0": -5.0}
ALPHA = '''"""A constant weight for every symbol."""
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="bad_price_run", lookback=1)
def bad_price_run(df: DataFrame) -> Series:
    return (df["close"] > 0) * 0.3
'''


@pytest.fixture
def ready(pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch) -> Pbt:
    monkeypatch.setenv("VT_HOME", str(home))
    monkeypatch.setattr(live_service, "utc_now", lambda: NOW)
    (home / "alphas" / "bad_price_run.py").write_text(ALPHA)
    assert pbt("data", "sample", "--symbols", "2", "--bars", "240").code == 0
    # At 100, the order value of 1,000 is 10 units: whole steps of both instruments of the fake.
    whole = [pl.when(NEWEST).then(100.0).otherwise(pl.col(name)).alias(name) for name in PRICES]
    rewrite(home, lambda frame: frame.with_columns(whole))
    add_account(pbt, enable=True, cap="100000000")
    return pbt


def rewrite(home: Path, change: Callable[[pl.DataFrame], pl.DataFrame]) -> None:
    """Change the dataset file as another program would: no command of vth stores a bad price."""
    path = load_settings({"VT_HOME": str(home)}).data_dir / "sample_panel.parquet"
    data.write_parquet_atomic(change(pl.read_parquet(path)), path)


def at_bar(symbol: str, when: datetime = LAST) -> pl.Expr:
    return (pl.col("symbol") == symbol) & (pl.col("datetime") == when)


def set_price(where: pl.Expr, value: float, column: str = "close") -> Callable[..., pl.DataFrame]:
    return lambda frame: frame.with_columns(
        pl.when(where).then(value).otherwise(pl.col(column)).alias(column)
    )


def live(pbt: Pbt, *extra: str) -> Any:
    return pbt(
        "live", "run", "--connector", "fake:main", "--alpha", "bad_price_run", "--dataset",
        "sample_panel", "--max-order-value", "1000", "--json", *extra,
    )  # fmt: skip


def decided(document: dict[str, Any]) -> dict[str, Any]:
    """What a run decided and sent, without its word about bad prices."""
    return {
        "bar": document["bar"],
        "intents": document["intents"],
        "accepted": document["accepted"],
        "rejected": [row for row in document["rejected"] if row["reason"] != "BAD_PRICE"],
        "orders": document["orders"],
        "errors": document["errors"],
    }


@pytest.mark.parametrize("symbol", ["BTCUSDT", "ETHUSDT"])
def test_the_other_symbol_gets_the_orders_of_a_dataset_without_that_bar(
    ready: Pbt, home: Path, symbol: str
) -> None:
    """BTCUSDT is held, ETHUSDT is not; every bad value gives the same decision."""
    settings = load_settings({"VT_HOME": str(home)})
    path = settings.data_dir / "sample_panel.parquet"
    whole = pl.read_parquet(path)
    data.write_parquet_atomic(whole.filter(~at_bar(symbol)), path)
    expected = decided(data_of(live(ready)))
    other = "ETHUSDT" if symbol == "BTCUSDT" else "BTCUSDT"
    assert [row["symbol"] for row in expected["intents"]] == [other]
    for name, value in BAD.items():
        data.write_parquet_atomic(set_price(at_bar(symbol), value)(whole), path)
        got = data_of(live(ready))
        assert decided(got) == expected, name
        [row] = [row for row in got["rejected"] if row["reason"] == "BAD_PRICE"]
        assert (row["symbol"], row["delta_qty"], row["reference_price"]) == (symbol, 0.0, None)
        assert [problem["field"] for problem in row["problems"]] == ["close"]
        assert f"'{symbol}' has the close {name} " in row["problems"][0]["message"]


def test_a_real_run_sends_the_order_of_the_other_symbol_only(ready: Pbt, home: Path) -> None:
    rewrite(home, set_price(at_bar("BTCUSDT"), math.nan))
    sent = data_of(live(ready, "--live"))
    assert [row["symbol"] for row in sent["orders"]] == ["ETHUSDT"]
    assert [order["symbol"] for order in fake_orders(home)["orders"].values()] == ["ETHUSDT"]
    shown = ready(
        "live", "run", "--connector", "fake:main", "--alpha", "bad_price_run", "--dataset",
        "sample_panel", "--max-order-value", "1000",
    )  # fmt: skip
    assert "'BTCUSDT' has the close nan at the decision bar" in shown.stdout


@pytest.mark.parametrize("bar", [None, "2024-01-11T00:00:00Z"])
def test_a_bar_without_any_good_price_decides_nothing(
    ready: Pbt, home: Path, bar: str | None
) -> None:
    """The bar before it is still current, and must not be decided in its place."""
    rewrite(home, set_price(NEWEST, 0.0))
    extra = () if bar is None else ("--bar", bar)
    got = data_of(live(ready, "--live", *extra))
    assert got["bar"] == "2024-01-11T00:00:00Z"
    assert got["intents"] == got["orders"] == got["accepted"] == got["errors"] == []
    assert [row["symbol"] for row in got["rejected"]] == ["BTCUSDT", "ETHUSDT"]
    assert not fake_orders(home)["orders"] and not audit_rows(home)


def test_an_earlier_bad_bar_is_named_too(ready: Pbt, home: Path) -> None:
    earlier = LAST - timedelta(hours=30)
    rewrite(home, set_price(at_bar("BTCUSDT", earlier), math.inf, "high"))
    got = data_of(live(ready))
    assert {row["symbol"] for row in got["intents"]} == {"BTCUSDT", "ETHUSDT"}
    [row] = got["rejected"]
    [problem] = row["problems"]
    assert problem["field"] == "bars" and "1 earlier bar(s) of 'BTCUSDT'" in problem["message"]
    assert "2024-01-09T18:00:00Z" in problem["message"]


def test_another_fault_of_the_data_is_still_refused(ready: Pbt, home: Path) -> None:
    rewrite(home, set_price(at_bar("BTCUSDT"), 1.0, "high"))
    assert "is below max(open, close)" in failed(live(ready), "DATA_ERROR")["message"]


def test_vth_signal_still_refuses_a_bad_price(ready: Pbt, home: Path) -> None:
    rewrite(home, set_price(at_bar("BTCUSDT"), math.nan))
    out = ready("signal", "--alpha", "bad_price_run", "--dataset", "sample_panel", "--json")
    assert "non-positive or non-finite price" in failed(out, "DATA_ERROR")["message"]


def test_good_prices_are_read_as_before(ready: Pbt, home: Path) -> None:
    settings = load_settings({"VT_HOME": str(home)})
    panel, bad = paper.load_priced(settings, "sample_panel")
    same = data.load_panel(settings, "sample_panel")
    assert bad == {} and all(
        panel[name].to_list() == same[name].to_list() for name in ("datetime", "symbol", "close")
    )
    assert json.dumps(data_of(live(ready))["rejected"]) == "[]"
