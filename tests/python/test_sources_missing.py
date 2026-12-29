"""A source that left core stays out until its package is installed (Spec 27 section 2, Spec 41
section 7): a dataset it made still reads, and refreshing or downloading it says the command that
installs the source. No network."""

from __future__ import annotations

import json
import runpy
import shutil
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from fake_vendor import Answers, millis, serve
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.services import data as data_service
from vector_trading.services import downloads, follows, markets, ohlcv
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import (
    MOVED,
    SOURCES,
    get_source,
    install_command,
    known_closes,
)
from vector_trading.services.sources.synthetic import SyntheticSource

PLUGINS = {
    "okx": "equitysi/okx",
    "bybit": "equitysi/bybit",
    "hyperliquid": "equitysi/hyperliquid",
    "dex": "equitysi/dex",
    "vietnam": "equitysi/vietnam-ssi",
    "binance": "equitysi/binance-market-data",
    "dnse": "equitysi/dnse-market-data",
    "yahoo": "equitysi/yahoo-market-data",
    "tradingview": "equitysi/tradingview-market-data",
}
COMMANDS = {source_id: f"vth plugins install {plugin}" for source_id, plugin in PLUGINS.items()}


class _Stand(SyntheticSource):
    """A source that serves the id of a moved one, so a download can write its dataset."""

    id = "okx"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path)}).ensure()


@pytest.fixture
def not_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    """No package of a moved source is installed, whatever the machine has."""
    len(SOURCES)  # read the installed ones first
    for source_id in PLUGINS:
        monkeypatch.delitem(SOURCES, source_id, raising=False)


@pytest.fixture
def okx_dataset(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> str:
    """A dataset downloaded while the package of ``okx`` was installed."""
    len(SOURCES)
    monkeypatch.setitem(SOURCES, "okx", _Stand)
    downloads.run_download(
        settings,
        {
            "source": "okx",
            "market": "random-walk",
            "symbols": ["ALPHA", "BRAVO"],
            "interval": "1d",
            "start": "2024-01-01",
            "end": "2024-03-01",
            "dataset_id": "from_okx",
        },
    )
    return "from_okx"


def test_the_commands_name_every_moved_source() -> None:
    assert MOVED == PLUGINS
    assert {source_id: install_command(source_id) for source_id in PLUGINS} == COMMANDS
    assert install_command("synthetic") is None and install_command("nope") is None


@pytest.mark.parametrize("source_id", sorted(COMMANDS))
def test_a_moved_source_that_is_not_installed_says_the_install_command(
    source_id: str, not_installed: None
) -> None:
    with pytest.raises(ConfigError) as caught:
        get_source(source_id)
    message = str(caught.value)
    assert message.startswith(
        f"The data source '{source_id}' is in the plugin '{PLUGINS[source_id]}'. "
        f"Run: {COMMANDS[source_id]} "
    )
    assert "stay readable" in message and "<" not in message


def test_an_unknown_source_is_still_unknown(not_installed: None) -> None:
    with pytest.raises(ConfigError, match="unknown data source 'nope'") as caught:
        get_source("nope")
    assert "install" not in str(caught.value)


def test_the_core_has_synthetic_alone(not_installed: None) -> None:
    assert sorted(SOURCES) == ["synthetic"]


def test_an_installed_package_takes_the_place_of_the_message(
    monkeypatch: pytest.MonkeyPatch, not_installed: None
) -> None:
    monkeypatch.setitem(SOURCES, "okx", _Stand)
    assert get_source("okx").id == "okx"


def test_a_dataset_of_a_moved_source_reads(
    settings: Settings, okx_dataset: str, not_installed: None
) -> None:
    info = data_service.dataset_info(settings, okx_dataset)
    assert info["rows"] == 2 * 60 and info["valid"] is True
    meta = downloads.read_meta(settings, okx_dataset)
    assert meta["source"] == "okx" and meta["symbols"] == ["ALPHA", "BRAVO"]
    frame = pl.read_parquet(settings.data_dir / f"{okx_dataset}.parquet")
    assert frame.height == 120


def test_the_cli_shows_a_dataset_of_a_moved_source(
    settings: Settings, okx_dataset: str, not_installed: None
) -> None:
    runner = CliRunner()
    shown = runner.invoke(
        app, ["data", "show", okx_dataset, "--json", "--home", str(settings.home)]
    )
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.stdout)["data"]["id"] == okx_dataset
    listed = runner.invoke(app, ["data", "list", "--json", "--home", str(settings.home)])
    assert listed.exit_code == 0, listed.output
    assert okx_dataset in listed.stdout


def test_refresh_of_a_dataset_whose_source_is_missing_says_the_install_command(
    settings: Settings, okx_dataset: str, not_installed: None
) -> None:
    body = downloads.refresh_body(settings, okx_dataset)  # the request needs no source
    assert body["source"] == "okx"
    with pytest.raises(ConfigError) as caught:
        downloads.run_download(settings, body)
    assert COMMANDS["okx"] in str(caught.value)
    # the dataset is as it was
    assert data_service.dataset_info(settings, okx_dataset)["rows"] == 120


def test_the_cli_refresh_says_the_install_command(
    settings: Settings, okx_dataset: str, not_installed: None
) -> None:
    result = CliRunner().invoke(app, ["data", "refresh", okx_dataset, "--home", str(settings.home)])
    assert result.exit_code != 0
    assert COMMANDS["okx"] in result.output


def test_a_download_from_a_moved_source_says_the_install_command(
    settings: Settings, not_installed: None
) -> None:
    body: dict[str, Any] = {
        "source": "bybit",
        "market": "spot-usdt",
        "symbols": ["BTCUSDT"],
        "interval": "1d",
        "start": "2024-01-01",
        "end": "2024-02-01",
        "dataset_id": "x",
    }
    with pytest.raises(ConfigError, match="plugin 'equitysi/bybit'"):
        downloads.run_download(settings, body)
    assert not (settings.data_dir / "x.parquet").exists()


def test_the_closes_of_a_moved_source_are_known_without_it(not_installed: None) -> None:
    closes = known_closes()
    assert closes[("vietnam", "hose")] == ("Asia/Ho_Chi_Minh", "14:45")
    assert closes[("vietnam", "upcom")] == ("Asia/Ho_Chi_Minh", "15:00")
    assert closes[("okx", "perp-usdt")] == ("UTC", "24:00")
    assert closes[("dnse", "hose")] == ("Asia/Ho_Chi_Minh", "14:45")
    assert ohlcv.market_closes() == closes


def test_a_dataset_of_the_moved_vietnam_source_is_still_migrated(not_installed: None) -> None:
    from vector_trading.services import data_migrate

    moved = data_migrate._moved_markets()
    assert {("vietnam", m) for m in ("hose", "hnx", "etf", "futures", "index")} <= moved
    assert ("vietnam", "upcom") not in moved and ("dnse", "hose") in moved


# ---- a home with stored bars of dnse and binance, and no plugin of theirs --------------------

ALPHA = Path(__file__).resolve().parents[2] / "alphas" / "sample_momentum.py"
#: The stored datasets: id -> (source, market, symbol, interval).
STORED = {
    "vn": ("dnse", "hose", "FPT", "1d"),
    "crypto": ("binance", "spot-usdt", "BTCUSDT", "1d"),
    "vn_1m": ("dnse", "hose", "FPT", "1m"),
}


def _bars(symbol: str, interval: str, first: int, last: int) -> list[list[float]]:
    if interval == "1m":  # the last trade of the day is at 10:13 local time
        days = [datetime(2026, 11, day, 2, 15, tzinfo=UTC) for day in (16, 18)]
        opened = [day + timedelta(minutes=n) for day in days for n in range(58)]
    else:
        opened = [datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=n) for n in range(300)]
    price = [100.0 + n % 7 for n in range(len(opened))]
    return [[millis(t), p, p + 1, p - 1, p + 0.5, 10.0] for t, p in zip(opened, price, strict=True)]


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every request a real client sends; each is refused."""
    asked: list[str] = []

    def refuse(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        raise httpx.ConnectError("a test reaches no network", request=request)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    return asked


@pytest.fixture
def stored(settings: Settings, monkeypatch: pytest.MonkeyPatch, sent: list[str]) -> Settings:
    """Downloaded while the plugins were installed; then they were removed."""
    with monkeypatch.context() as patch:
        serve(patch, "dnse", "binance")
        for dataset_id, (source, market, symbol, interval) in STORED.items():
            body = {"source": source, "market": market, "symbols": [symbol], "interval": interval,
                    "start": "2026-01-01", "end": "2026-12-01", "dataset_id": dataset_id}  # fmt: skip
            downloads.run_download(settings, body, http=Answers(bars=_bars).http())
    for source_id in PLUGINS:
        monkeypatch.delitem(SOURCES, source_id, raising=False)
    return settings


def _snapshot(settings: Settings) -> dict[str, bytes]:
    """The datasets, their sidecars and the store."""
    files = [p for end in ("parquet", "json") for p in settings.data_dir.glob(f"*.{end}")]
    found = [*files, *(settings.data_dir / "store").rglob("*.parquet")]
    return {str(p.relative_to(settings.data_dir)): p.read_bytes() for p in found}


def _vth(settings: Settings, *argv: str) -> dict[str, Any]:
    done = CliRunner().invoke(app, [*argv, "--json", "--home", str(settings.home)])
    envelope: dict[str, Any] = json.loads(done.stdout)
    assert envelope["ok"] is (done.exit_code == 0), done.output
    return envelope


def _message(source: str) -> str:
    plugin = PLUGINS[source]
    return (
        f"The data source '{source}' is in the plugin '{plugin}'. Run: vth plugins install {plugin}"
    )


def test_stored_bars_are_listed_shown_and_queried_without_the_plugin(
    stored: Settings, sent: list[str]
) -> None:
    listed = {row["id"]: row for row in _vth(stored, "data", "list")["data"]["items"]}
    for dataset_id, (source, market, symbol, interval) in STORED.items():
        shown = _vth(stored, "data", "show", dataset_id)["data"]
        for row in (listed[dataset_id], shown):
            assert (row["source"], row["market"], row["interval"]) == (source, market, interval)
            assert row["symbols"] == [symbol] and row["valid"] is True
    query = "SELECT symbol, count(*) AS n, max(close) AS top FROM data GROUP BY symbol"
    rows = _vth(stored, "data", "sql", "vn", query)["data"]["rows"]
    assert rows in ([{"symbol": "FPT", "n": 300, "top": 106.5}], [["FPT", 300, 106.5]])
    assert sent == []


def test_stored_minutes_make_a_daily_bar_that_ends_at_the_close_without_the_plugin(
    stored: Settings, sent: list[str]
) -> None:
    known = ohlcv.catalog(stored)
    assert {row["value"] for row in known["sources"]} == {"dnse", "binance"}
    shutil.rmtree(stored.data_dir / "store" / "1d")  # only the minutes are left
    frame, _ = ohlcv.panel_frame(stored, {"instruments": ["FPT"], "interval": "1d"})
    # 14:45 in Hanoi, and not 10:13, the last trade of the day
    assert frame["datetime"].to_list() == [datetime(2026, 11, 16, 7, 45, tzinfo=UTC)]
    assert sent == []


@pytest.mark.parametrize("dataset_id", ["vn", "crypto"])
def test_a_backtest_of_stored_bars_runs_without_the_plugin(
    stored: Settings, sent: list[str], dataset_id: str
) -> None:
    stored.alphas_dir.mkdir(exist_ok=True)
    shutil.copy(ALPHA, stored.alphas_dir / ALPHA.name)
    done = _vth(stored, "backtest", "-a", "sample_momentum", "-d", dataset_id)
    assert done["ok"], done
    assert "total_return" in done["data"]["metrics"]
    assert sent == []


@pytest.mark.parametrize("command", ["refresh", "live", "follow", "quotes"])
@pytest.mark.parametrize("dataset_id", ["vn", "crypto"])
def test_a_command_that_asks_a_missing_source_says_its_plugin_and_sends_nothing(
    stored: Settings, sent: list[str], dataset_id: str, command: str
) -> None:
    before = _snapshot(stored)
    refused = _vth(stored, "data", command, dataset_id)
    assert refused["ok"] is False
    assert refused["error"]["message"].startswith(_message(STORED[dataset_id][0]))
    assert sent == [] and _snapshot(stored) == before
    assert follows.followed(stored) == []


@pytest.mark.parametrize("command", ["groups", "symbols"])
def test_the_symbols_of_a_missing_source_say_its_plugin(
    stored: Settings, sent: list[str], command: str
) -> None:
    refused = _vth(stored, "sources", command, "dnse", "--market", "hose")
    assert refused["error"]["message"].startswith(_message("dnse")) and sent == []


@pytest.fixture
def client(stored: Settings, tmp_path: Path) -> Iterator[TestClient]:
    registry.clear()
    server = create_app(stored, web_dist=tmp_path / "none", scheduler=False, checks=True)
    with TestClient(server) as opened:
        yield opened
    registry.clear()


def _until(check: Callable[[], Any]) -> Any:
    deadline = time.monotonic() + 30
    while not (found := check()):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return found


def test_the_server_gives_the_same_message_and_sends_nothing(
    stored: Settings, client: TestClient, sent: list[str]
) -> None:
    before = _snapshot(stored)
    for dataset_id, source in (("vn", "dnse"), ("crypto", "binance")):
        live = client.post(f"/api/v1/datasets/{dataset_id}/live")
        quotes = client.get(f"/api/v1/datasets/{dataset_id}/quotes")
        groups = client.get(f"/api/v1/sources/{source}/groups", params={"market": "hose"})
        for refused in (live, quotes, groups):
            assert 400 <= refused.status_code < 500, refused.text
            assert _message(source) in json.dumps(refused.json(), ensure_ascii=False)
        job_id = client.post(f"/api/v1/datasets/{dataset_id}/refresh").json()["job_id"]
        job = _until(
            lambda job_id=job_id: (
                (found := client.get(f"/api/v1/jobs/{job_id}").json())["state"] == "failed"
                and found
            )
        )
        assert _message(source) in json.dumps(job, ensure_ascii=False)
        assert client.get(f"/api/v1/datasets/{dataset_id}/live").json()["running"] is False
    assert sent == [] and _snapshot(stored) == before


def test_the_feed_of_a_dataset_followed_before_its_plugin_was_removed_stops_with_the_message(
    stored: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sent: list[str]
) -> None:
    with monkeypatch.context() as patch:
        serve(patch, "dnse")
        assert follows.follow(stored, "vn") is True
    before = _snapshot(stored)
    registry.clear()
    server = create_app(stored, web_dist=tmp_path / "none", scheduler=False, checks=True)
    with TestClient(server):
        row = _until(lambda: (found := follows.listing(stored)["items"][0]).get("error") and found)
    registry.clear()
    assert _message("dnse") in json.dumps(row, ensure_ascii=False)
    assert [item.dataset for item in follows.followed(stored)] == [
        "vn"
    ]  # the person's choice stays
    assert sent == [] and _snapshot(stored) == before


def test_a_broker_market_is_offered_only_while_its_source_is_installed(
    not_installed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert markets.available() == ()
    serve(monkeypatch, "dnse")
    assert [market.id for market in markets.available()] == ["dnse_stock", "dnse_futures"]
    assert len(markets.MARKETS) == 8  # the ids stay known


# ---- the two scripts a person runs by hand ----------------------------------------------------

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


@pytest.mark.parametrize(
    ("script", "argv", "needed"),
    [
        ("smoke_sources", ["yahoo"], ["yahoo"]),
        ("smoke_sources", [], ["vietnam", "dnse", "binance", "yahoo"]),
        ("seed_ohlcv", [], ["dnse", "binance"]),
    ],
)
def test_a_script_that_needs_a_missing_plugin_names_it_and_sends_nothing(
    script: str,
    argv: list[str],
    needed: list[str],
    not_installed: None,
    sent: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("VT_HOME", str(tmp_path / "home"))
    module = runpy.run_path(str(SCRIPTS / f"{script}.py"))
    assert module["main"](argv if script == "smoke_sources" else "2024-01-01") > 0
    said = capsys.readouterr().out.splitlines()
    assert said[: len(needed)] == [_message(name) for name in needed]
    assert sent == [] and not list((tmp_path / "home").rglob("*.parquet"))
