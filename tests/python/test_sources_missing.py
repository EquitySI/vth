"""A source that left core stays out until its package is installed (Spec 27 section 2, Spec 41
section 7): a dataset it made still reads, and refreshing or downloading it says the command that
installs the source. No network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.services import data as data_service
from vector_trading.services import downloads, ohlcv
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
}
#: The rows of sources the core still has: their plugins may take the ids over.
IN_CORE = {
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
    assert MOVED == PLUGINS | IN_CORE
    assert {source_id: install_command(source_id) for source_id in PLUGINS} == COMMANDS
    assert install_command("binance") == "vth plugins install equitysi/binance-market-data"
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


def test_the_five_stay_out_of_core(not_installed: None) -> None:
    assert sorted(SOURCES) == ["binance", "dnse", "synthetic", "tradingview", "yahoo"]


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
