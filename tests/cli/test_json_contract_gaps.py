"""Three ``--json`` gaps of Spec 13 (issue 442): the data commands write times as ISO 8601 with
``Z``, a backtest carries ``equity_curve``, and ``serve`` and ``ui`` print one error envelope when
the server cannot start (sections 5 and 8)."""

import json
import os
import re
import shutil
import socket
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from tests.cli.conftest import Out
from vector_trading.services import backtest as backtest_service
from vector_trading.services import data as data_service
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

ALPHAS = Path(__file__).resolve().parents[2] / "alphas"
ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
BACKTEST = ("backtest", "-a", "sample_momentum", "-d", "sample_panel", "--json")


@pytest.fixture
def vt_home(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("VT_HOME", str(home))
    shutil.copy(ALPHAS / "sample_momentum.py", home / "alphas" / "sample_momentum.py")
    return home


@pytest.fixture
def ready(pbt: Callable[..., Out], vt_home: Path) -> Callable[..., Out]:
    assert pbt("data", "sample", "--bars", "600").code == 0
    return pbt


# -- data inspect, data list and data show ---------------------------------------------------------


def _bars(times: list[Any]) -> pl.DataFrame:
    n = len(times)
    return pl.DataFrame({"datetime": times, "symbol": ["BTCUSDT"] * n, "close": [1.0] * n})


AWARE = [datetime(2024, 1, 1, 1, tzinfo=UTC), datetime(2024, 1, 1, 2, tzinfo=UTC)]


def _typed_on_a_terminal(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> None:
    """Make ``argv`` this process's command line on a terminal it leads: the person's own call
    that alone may name a file (issue 459)."""
    from vector_trading.cli import runner

    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.setattr(sys, "argv", ["vth", *argv])
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)


@pytest.mark.parametrize(
    "column",
    [
        pl.Series(AWARE),
        pl.Series(AWARE).dt.convert_time_zone("Asia/Ho_Chi_Minh"),
        pl.Series([t.replace(tzinfo=None) for t in AWARE]),
        pl.Series(["2024-01-01T01:00:00Z", "2024-01-01T02:00:00Z"]),
        pl.Series([*AWARE, None]),
    ],
    ids=["utc", "other-zone", "naive", "iso-text", "with-null"],
)
def test_data_inspect_writes_start_and_end_as_iso_z(
    pbt: Callable[..., Out], tmp_path: Path, column: pl.Series, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "bars.parquet"
    _bars(column.to_list()).with_columns(column.alias("datetime")).write_parquet(path)
    _typed_on_a_terminal(monkeypatch, ["data", "inspect", str(path), "--json"])
    out = pbt("data", "inspect", str(path), "--json")
    assert out.code == 0, out.stderr
    data = out.json()["data"]
    assert (data["start"], data["end"]) == ("2024-01-01T01:00:00Z", "2024-01-01T02:00:00Z")


def test_data_inspect_gives_null_for_times_it_cannot_read(
    pbt: Callable[..., Out], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "bars.csv"
    _bars(["yesterday", "today"]).write_csv(path)
    _typed_on_a_terminal(monkeypatch, ["data", "inspect", str(path), "--json"])
    out = pbt("data", "inspect", str(path), "--json")
    assert out.code == 0, out.stderr
    data = out.json()["data"]
    assert data["start"] is None and data["end"] is None


def test_data_list_and_show_write_modified_as_iso_z(ready: Callable[..., Out], home: Path) -> None:
    (path,) = (home / "data").glob("sample_panel.parquet")
    stamp = datetime(2024, 3, 5, 8, 30, 15, 987654, tzinfo=UTC).timestamp()
    os.utime(path, (stamp, stamp))
    (item,) = ready("data", "list", "--json").json()["data"]["items"]
    shown = ready("data", "show", "sample_panel", "--json").json()["data"]
    assert item["modified"] == shown["modified"] == "2024-03-05T08:30:15Z"
    for key in ("start", "end"):
        assert ISO_Z.match(item[key]), item[key]


# -- backtest equity_curve -------------------------------------------------------------------------


def test_backtest_json_has_an_equity_curve(ready: Callable[..., Out]) -> None:
    data = ready(*BACKTEST).json()["data"]
    curve = data["equity_curve"]
    assert 2 <= len(curve) <= backtest_service.CURVE_POINTS
    assert curve[0][0] == data["period"]["start"]
    assert curve[-1][0] == data["period"]["end"]
    for when, equity, drawdown in curve:
        assert ISO_Z.match(when)
        assert isinstance(equity, float) and isinstance(drawdown, float)
        assert drawdown <= 0.0


def test_equity_curve_keeps_at_most_500_points_and_both_ends() -> None:
    n = 5000
    times = [f"2024-01-01T00:00:00Z#{i:05d}" for i in range(n)]
    table: dict[str, list[Any]] = {
        "datetime": times,
        "cash": [0.0] * n,
        "equity": [float((i * 7919) % 1009) for i in range(n)],
        "drawdown": [-0.5] * n,
    }
    curve = backtest_service.equity_curve(table)
    assert len(curve) <= 500
    assert curve[0] == [times[0], table["equity"][0], -0.5]
    assert curve[-1] == [times[-1], table["equity"][-1], -0.5]
    assert [p[0] for p in curve] == sorted(p[0] for p in curve)


def test_a_short_equity_table_is_kept_whole() -> None:
    table: dict[str, list[Any]] = {"datetime": ["a", "b"], "equity": [1.0, 2.0]}
    table["drawdown"] = [0.0, 0.0]
    assert backtest_service.equity_curve(table) == [["a", 1.0, 0.0], ["b", 2.0, 0.0]]


@pytest.fixture
def stored(vt_home: Path) -> tuple[Any, Store, dict[str, Any], dict[str, Any]]:
    """A saved backtest: settings, store, request and its result."""
    settings = load_settings({"VT_HOME": str(vt_home)}).ensure()
    data_service.generate_sample(settings, bars_per_symbol=600)
    store = Store(settings.db_path)
    request = {"alpha": "sample_momentum", "dataset": "sample_panel"}
    out = backtest_service.run_backtest(settings, store, request)
    return settings, store, request, out


def test_a_reused_run_returns_the_stored_curve(
    stored: tuple[Any, Store, dict[str, Any], dict[str, Any]],
) -> None:
    settings, store, request, first = stored
    again = backtest_service.run_backtest(settings, store, request, reuse=True)
    assert again["reused"] is True and again["run_id"] == first["run_id"]
    assert again["equity_curve"] == first["equity_curve"]


def _strip_curve(monkeypatch: pytest.MonkeyPatch, store: Store) -> None:
    """Make the store hand back result bodies as stored before ``equity_curve`` existed."""
    get_artifact = store.get_artifact

    def old_body(*args: Any, **kwargs: Any) -> bytes:
        body = json.loads(get_artifact(*args, **kwargs))
        assert "equity_curve" in body
        del body["equity_curve"]
        return json.dumps(body).encode("utf-8")

    monkeypatch.setattr(store, "get_artifact", old_body)


def test_a_run_stored_before_the_curve_is_reused_with_the_curve_of_its_series(
    stored: tuple[Any, Store, dict[str, Any], dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, store, request, first = stored
    _strip_curve(monkeypatch, store)
    again = backtest_service.run_backtest(settings, store, request, reuse=True)
    assert again["reused"] is True and again["run_id"] == first["run_id"]
    assert again["equity_curve"] == first["equity_curve"]


def test_a_run_stored_before_the_curve_without_its_series_is_not_reused(
    stored: tuple[Any, Store, dict[str, Any], dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    settings, store, request, first = stored
    _strip_curve(monkeypatch, store)
    monkeypatch.setattr(store, "get_series", lambda *args, **kwargs: None)
    again = backtest_service.run_backtest(settings, store, request, reuse=True)
    assert "reused" not in again and again["run_id"] != first["run_id"]
    assert again["equity_curve"] == first["equity_curve"]


# -- serve and ui when the server cannot start ----------------------------------------------------


@pytest.fixture
def busy_port() -> Iterator[int]:
    """A loopback port another socket listens on."""
    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    try:
        yield int(holder.getsockname()[1])
    finally:
        holder.close()


@pytest.fixture
def no_scheduler(monkeypatch: pytest.MonkeyPatch) -> None:
    # ``serve`` writes VT_SCHEDULER; setting it here makes monkeypatch restore it.
    monkeypatch.setenv("VT_SCHEDULER", "0")


def _one_config_error(out: Out) -> str:
    """The message of the one CONFIG_ERROR envelope ``out`` printed."""
    assert out.code == 1, (out.code, out.stdout, out.stderr)
    assert out.stdout.count("\n") == 1 and out.stdout.endswith("\n"), out.stdout
    envelope = out.json()
    assert envelope["ok"] is False and envelope["schema"] == "vt.error.v1"
    assert envelope["error"]["code"] == "CONFIG_ERROR"
    return str(envelope["error"]["message"])


def test_serve_json_prints_an_error_envelope_when_the_port_is_taken(
    pbt: Callable[..., Out], vt_home: Path, busy_port: int, no_scheduler: None
) -> None:
    out = pbt("serve", "--port", str(busy_port), "--no-scheduler", "--json")
    assert f"127.0.0.1:{busy_port}" in _one_config_error(out)


def test_ui_json_prints_an_error_envelope_when_the_port_is_taken(
    pbt: Callable[..., Out], vt_home: Path, busy_port: int, no_scheduler: None
) -> None:
    out = pbt("ui", "--port", str(busy_port), "--no-open", "--json")
    assert f"127.0.0.1:{busy_port}" in _one_config_error(out)


@pytest.mark.parametrize("port", ["-1", "0", "65536"])
@pytest.mark.parametrize(
    "argv",
    [("serve", "--no-scheduler"), ("serve", "--remote"), ("ui", "--no-open")],
    ids=["serve", "serve-remote", "ui"],
)
def test_a_port_out_of_range_is_a_config_error(
    pbt: Callable[..., Out], vt_home: Path, no_scheduler: None, argv: tuple[str, ...], port: str
) -> None:
    out = pbt(*argv, "--port", port, "--json")
    assert "between 1 and 65535" in _one_config_error(out)
