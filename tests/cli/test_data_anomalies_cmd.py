"""``vth data anomalies``: text, JSON, errors and who may run it (CDATA-04)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from conftest import Out

from vector_trading.cli.main import root_command
from vector_trading.services.bots.errors import BotForbidden
from vector_trading.services.bots.model import Bot, HarnessSettings
from vector_trading.services.bots.scopes import check_bot, check_father
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import MOBILE, parse

T0 = datetime(2024, 1, 1, tzinfo=UTC)
ARGV = ["data", "anomalies", "venues", "--a", "BTC_BINANCE", "--b", "BTC_HL", "--json"]


@pytest.fixture
def venues(home: Path) -> Path:
    """BTC_BINANCE closes 101, 102, 99 and BTC_HL 100 at hours 0 to 2."""
    rows = []
    for symbol, closes in (("BTC_BINANCE", [101.0, 102.0, 99.0]), ("BTC_HL", [100.0] * 3)):
        for i, close in enumerate(closes):
            rows.append(
                {"datetime": T0 + timedelta(hours=i), "symbol": symbol, "open": close,
                 "high": close * 1.001, "low": close * 0.999, "close": close, "volume": 10.0}
            )  # fmt: skip
    path = home / "data" / "venues.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(rows).with_columns(
        pl.col("datetime").cast(pl.Datetime("us", "UTC"))
    ).write_parquet(path)
    return path


def test_json_output(pbt: Callable[..., Out], venues: Path) -> None:
    before = hashlib.sha256(venues.read_bytes()).hexdigest()
    out = pbt(*ARGV, "--threshold-pct", "2")
    assert out.code == 0, out.stderr
    envelope = out.json()
    assert envelope["schema"] == "vt.data.anomalies.v1"
    data: dict[str, Any] = envelope["data"]
    assert data["spread"]["mean"] == pytest.approx((100 + 200 - 100) / 3)
    assert data["anomalies"]["by_kind"]["spike"] == 1
    assert hashlib.sha256(venues.read_bytes()).hexdigest() == before


def test_text_output_states_the_limits(pbt: Callable[..., Out], venues: Path) -> None:
    out = pbt(*ARGV[:-1], "--threshold-pct", "2")
    assert out.code == 0, out.stderr
    assert "Spread of BTC_BINANCE against BTC_HL" in out.stdout
    assert "3 shared" in out.stdout
    assert "| 2024-01-01T02:00:00Z | BTC_BINANCE | spike |" in out.stdout
    assert "not a tradable" in out.stdout and "later bars" in out.stdout


@pytest.mark.parametrize(
    ("extra", "code", "text"),
    [
        (["--b", "BTC_BINANCE"], "CONFIG_ERROR", "two different symbols"),
        (["--b", "NOPE"], "CONFIG_ERROR", "no symbol 'NOPE'"),
        (["--threshold-pct", "0"], "CONFIG_ERROR", "threshold"),
        (["--z-threshold", "nan"], "CONFIG_ERROR", "threshold"),
        (["--max-points", "1"], "CONFIG_ERROR", "max-points"),
    ],
)
def test_errors(
    pbt: Callable[..., Out], venues: Path, extra: list[str], code: str, text: str
) -> None:
    out = pbt(*ARGV, *extra)
    assert out.code == 1
    error = out.json()["error"]
    assert error["code"] == code and text in error["message"]


def test_an_unknown_dataset(pbt: Callable[..., Out], venues: Path) -> None:
    out = pbt("data", "anomalies", "missing", "--a", "A", "--b", "B", "--json")
    assert out.code == 1 and out.json()["error"]["code"] == "DATA_ERROR"


# ---- access: the same as ``data query`` ------------------------------------------------------


def _bot(platform_access: str) -> Bot:
    return Bot(
        id="analyst", name="Analyst", description="Test bot", kind="bot", enabled=True,
        harness=HarnessSettings(name="claude", model="sonnet"), platform_access=platform_access,
        created_at="2026-11-22T05:00:00Z", updated_at="2026-11-22T05:00:00Z",
    )  # fmt: skip


@pytest.mark.parametrize(
    "argv",
    [ARGV[:-1], ["data", "query", "venues", "--symbols", "BTC_HL"]],
)
def test_the_phone_and_ordinary_bots_are_refused_the_father_is_allowed(argv: list[str]) -> None:
    root_command()
    assert argv[1] not in {p.split()[-1] for p in MOBILE if p.startswith("data ")}
    with pytest.raises(CommandForbidden):
        parse(argv, MOBILE)
    for access in ("none", "read"):
        with pytest.raises(BotForbidden):
            check_bot(argv, _bot(access))
    assert check_father(argv) == " ".join(argv[:2])


def test_edge_cases_print_as_json_and_text(pbt: Callable[..., Out], home: Path) -> None:
    """A bar without a time, volume totals past the largest float and one valid spread."""
    rows = [
        {"datetime": T0 + timedelta(hours=i), "symbol": "A", "open": 1.0, "high": 1.0,
         "low": 1.0, "close": 1.0, "volume": 1.5e308 if i == 0 else 0.0}
        for i in range(2)
    ]  # fmt: skip
    rows.append({**rows[1], "datetime": None})
    rows += [
        {**row, "symbol": "B", "close": close, "high": 1.01, "volume": 1e308 if i == 0 else 1.0}
        for i, (row, close) in enumerate(zip(rows[:2], (1.0, None), strict=True))
    ]
    path = home / "data" / "edges.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(rows).with_columns(
        pl.col("datetime").cast(pl.Datetime("us", "UTC"))
    ).write_parquet(path)
    argv = ["data", "anomalies", "edges", "--a", "A", "--b", "B"]
    out = pbt(*argv, "--json")
    assert out.code == 0, out.stderr
    data: dict[str, Any] = out.json()["data"]
    assert data["volume"]["share_a"] == pytest.approx(0.6)
    reason = "only one of the 2 shared bars has a spread: a standard deviation needs two"
    assert data["spread"]["std_reason"] == reason
    assert data["anomalies"]["items"][-1]["datetime"] is None
    text = pbt(*argv)
    assert text.code == 0, text.stderr
    assert "Spread of A against B" in text.stdout
