"""A bar with a bad price in the dataset of a strategy version (issue 1372, REC-R4): the decision
that ``live run`` and the live session of a version make."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from vector_trading.errors import DataError
from vector_trading.host import registry
from vector_trading.services import data, profiles, strategy_run
from vector_trading.services.settings import load_settings
from vector_trading.services.strategies import decide, members

ALPHA = '''"""A constant weight for every symbol."""
from vector_trading import DataFrame, Series, register_alpha


@register_alpha(name="bad_price_version", lookback=1)
def bad_price_version(df: DataFrame) -> Series:
    return (df["close"] > 0) * 0.3
'''


@pytest.fixture
def saved(tmp_path: Path) -> Iterator[tuple[Any, strategy_run.VersionRun]]:
    """A dataset of four symbols and a version of one alpha on it, without the fit that saves one:
    a decision reads only what is here."""
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data.generate_sample(settings, "daily", 4, 60, "1d", 11)
    registry.clear()
    source = members.Source("bad_price_version", {}, ALPHA, registry.source_hash(ALPHA), "")
    yield (
        settings,
        strategy_run.VersionRun(
            name="blend@1",
            strategy="blend",
            version=1,
            dataset="daily",
            interval="1d",
            profile_id="binance_spot",
            profile=profiles.get_profile(settings, "binance_spot"),
            config={},
            risk={},
            sources=[source],
            weights={"bad_price_version": 1.0},
            specs={"bad_price_version": members.load_pinned(ALPHA, "bad_price_version")},
            source_hash="",
        ),
    )
    registry.clear()


def rewrite(settings: Any, change: Callable[[pl.DataFrame], pl.DataFrame]) -> None:
    path = settings.data_dir / "daily.parquet"
    data.write_parquet_atomic(change(pl.read_parquet(path)), path)


def signal(settings: Any, run: Any, held: str, bar: datetime | None = None) -> Any:
    return decide.signal_version(
        settings, run, cash=1e6, holdings={held: (10.0, 50.0)}, bar=bar, leave_out_bad=True
    )


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, 0.0, -5.0])
def test_a_version_decides_as_with_the_bar_missing(saved: tuple[Any, Any], value: float) -> None:
    settings, run = saved
    whole = pl.read_parquet(settings.data_dir / "daily.parquet")
    last, held = whole["datetime"].max(), sorted(whole["symbol"].unique())[0]
    here = (pl.col("datetime") == last) & (pl.col("symbol") == held)
    rewrite(settings, lambda _: whole.filter(~here))
    missing = signal(settings, run, held)
    assert missing.net and missing.signal.intents and missing.signal.bad == {}
    assert held not in {intent["symbol"] for intent in missing.signal.intents}

    close = pl.when(here).then(value).otherwise(pl.col("close")).alias("close")
    rewrite(settings, lambda _: whole.with_columns(close))
    got = signal(settings, run, held)
    assert (got.members, got.net) == (missing.members, missing.net)
    assert replace(got.signal, bad={}) == missing.signal
    [(when, prices)] = got.signal.bad[held]
    assert when == last and prices == {"close": str(value)}


@pytest.mark.parametrize("named", [False, True])
def test_a_version_decides_nothing_without_a_good_price(
    saved: tuple[Any, Any],
    named: bool,
) -> None:
    settings, run = saved
    whole = pl.read_parquet(settings.data_dir / "daily.parquet")
    last, held = whole["datetime"].max(), sorted(whole["symbol"].unique())[0]
    close = pl.when(pl.col("datetime") == last).then(0.0).otherwise(pl.col("close")).alias("close")
    rewrite(settings, lambda _: whole.with_columns(close))
    got = signal(settings, run, held, last if named else None)
    assert got.signal.bar_end == got.signal.latest == last
    assert got.members == got.net == {} and got.signal.intents == got.signal.targets == []
    assert sorted(got.signal.bad) == sorted(whole["symbol"].unique())
    # The preview of an assignment still refuses such a dataset.
    with pytest.raises(DataError, match="non-positive or non-finite price"):
        decide.signal_version(settings, run, cash=1e6, holdings={})
