"""Dataset recipes from the catalog through the one install front (Spec 37 section 2 as changed by
CCR-37-15, Spec 41 section 17.3): ``vth plugins install <id>`` of a ``dataset`` item reads its
``dataset.json`` and runs the existing download job into the dataset named like the item.

The repository is a real ``file://`` git repository (``test_plugin_profiles.Shelf``) and the vendor
is recorded and served by ``httpx.MockTransport``: nothing opens a socket.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_profiles import Shelf, shelf  # noqa: F401
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.extensions import contracts
from vector_trading.services import plugin_datasets, plugin_install
from vector_trading.services.sources import Http
from vector_trading.services.sources.binance import BinanceSource

ITEM = "equitysi/majors-1d"
DATASET = "majors-1d"
HOST = "https://data-api.binance.vision"
TODAY = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
BEGAN = TODAY - timedelta(days=20)
DAY = timedelta(days=1)


def _recipe(**change: Any) -> str:
    request = {
        "source": "binance", "market": "spot-usdt", "interval": "1d",
        "start": BEGAN.strftime("%Y-%m-%d"), "symbols": ["AAAUSDT", "BBBUSDT"],
    }  # fmt: skip
    document = {
        "schema": contracts.DATASET_RECIPE_SCHEMA, "requests": [request], "hosts": [HOST],
        "sends": "The symbols and the dates of the bars it asks for.",
    }  # fmt: skip
    return json.dumps({**document, **change})


class Vendor:
    """Binance spot as recorded: daily bars of two pairs since ``BEGAN``."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path, query = request.url.path, request.url.params
        if path == "/api/v3/exchangeInfo":
            rows = [
                {"symbol": s, "status": "TRADING", "quoteAsset": "USDT"}
                for s in ("AAAUSDT", "BBBUSDT")
            ]
            return httpx.Response(200, json={"symbols": rows})
        if path == "/api/v3/klines":
            first = datetime.fromtimestamp(int(query["startTime"]) / 1000, UTC)
            days = [BEGAN + i * DAY for i in range((TODAY - BEGAN).days)]
            rows = [
                [int(d.timestamp() * 1000), "10", "11", "9", "10", "5"] for d in days if d >= first
            ]
            return httpx.Response(200, json=rows)
        raise AssertionError(f"unexpected request {request.url}")


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Vendor:
    served = Vendor()
    monkeypatch.setattr(BinanceSource, "_info", {})

    def http(cancel: Any, log: Any) -> Http:
        return Http(httpx.MockTransport(served), cancel=cancel, log=log, sleep=lambda _s: None)

    monkeypatch.setattr(plugin_datasets, "_http", http)
    return served


def _say(_line: str) -> None:
    return None


def _progress(*_args: Any, **_kwargs: Any) -> None:
    return None


def _install(shelf: Shelf, text: str = ITEM, **kw: Any) -> Any:  # noqa: F811
    return plugin_install.install(
        text, kw.pop("version", None), settings=shelf.settings, notice=kw.pop("notice", _say),
        progress=_progress, **kw,
    )  # fmt: skip


def _parquet(shelf: Shelf, dataset_id: str = DATASET) -> Path:  # noqa: F811
    return shelf.settings.data_dir / f"{dataset_id}.parquet"


# ---------------------------------------------------------------------- install


def test_a_recipe_runs_the_download_job_and_makes_the_dataset(
    shelf: Shelf,  # noqa: F811
    vendor: Vendor,
) -> None:
    commit = shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _recipe()})
    notices: list[str] = []
    result = _install(shelf, notice=notices.append)
    assert list(result) == list(contracts.PLUGINS_CHANGE_FIELDS)
    assert (result["action"], result["name"], result["status"]) == ("install", ITEM, "changed")
    assert result["after"] == {"version": "1.0.0", "commit": commit}
    assert result["manifest"]["hosts"] == [HOST]
    assert f"hosts: {HOST}" in notices
    frame = pl.read_parquet(_parquet(shelf))
    assert sorted(frame["symbol"].unique().to_list()) == ["AAAUSDT", "BBBUSDT"]
    assert {f"{r.url.scheme}://{r.url.host}" for r in vendor.requests} == {HOST}
    record = plugin_datasets.record_of(ITEM)
    assert record is not None and record["dataset_id"] == DATASET


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"hosts": ["https://evil.example"]}, "names a host the core does not reach"),
        ({"hosts": [HOST, "https://fapi.binance.com"]}, "hosts must be exactly the hosts"),
        ({"requests": [{"source": "other", "market": "x", "interval": "1d",
                        "start": "2026-01-01", "symbols": ["A"]}]}, "source must be one of"),
        ({"requests": [{"source": "binance", "market": "spot-usdt", "interval": "1d",
                        "start": "2026-01-01", "symbols": ["A"]}] * 5}, "requests must be a list"),
        ({"requests": [{"source": "binance", "market": "spot-usdt", "interval": i,
                        "start": "2026-01-01", "symbols": ["A"]} for i in ("1d", "1m")]},
         "share one interval"),
    ],
)  # fmt: skip
def test_a_recipe_that_breaks_a_rule_is_refused_before_any_request(
    shelf: Shelf,  # noqa: F811
    vendor: Vendor,
    change: dict[str, Any],
    problem: str,
) -> None:
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _recipe(**change)})
    with pytest.raises(ConfigError, match=problem):
        _install(shelf)
    assert vendor.requests == []
    assert not _parquet(shelf).exists()
    assert plugin_datasets.record_of(ITEM) is None


def test_the_host_table_is_the_core_table() -> None:
    assert {s: min(h) for s, h in plugin_datasets.ALLOWED_HOSTS.items()} == {
        "dnse": "https://api.dnse.com.vn",
        "binance": "https://data-api.binance.vision",
        "yahoo": "https://query1.finance.yahoo.com",
    }
    assert plugin_datasets.ALLOWED_HOSTS["binance"] == {HOST, "https://fapi.binance.com"}


def test_a_dry_run_sends_nothing_to_the_vendor(shelf: Shelf, vendor: Vendor) -> None:  # noqa: F811
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _recipe()})
    assert _install(shelf, dry_run=True)["status"] == "dry_run"
    assert vendor.requests == []
    assert not _parquet(shelf).exists()


def test_a_dataset_vth_did_not_install_is_never_written_over(
    shelf: Shelf,  # noqa: F811
    vendor: Vendor,
) -> None:
    _parquet(shelf).write_bytes(b"mine")
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _recipe()})
    with pytest.raises(ConfigError, match="that vth did not install from equitysi/majors-1d"):
        _install(shelf)
    assert _parquet(shelf).read_bytes() == b"mine"
    assert vendor.requests == []


# ---------------------------------------------------------------------- remove and pin


def test_remove_deletes_only_the_installed_dataset(shelf: Shelf, vendor: Vendor) -> None:  # noqa: F811
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _recipe()})
    _install(shelf)
    other = _parquet(shelf, "other")
    pl.DataFrame({"x": [1]}).write_parquet(other)
    pinned = plugin_install.pin(
        DATASET, None, settings=shelf.settings, notice=_say, progress=_progress
    )
    assert (pinned["action"], pinned["status"]) == ("pin", "changed")
    with pytest.raises(ConfigError, match=r"is pinned at 1\.0\.0"):
        plugin_install.update(ITEM, None, settings=shelf.settings, notice=_say, progress=_progress)
    requests = len(vendor.requests)
    removed = plugin_install.remove(ITEM, settings=shelf.settings, notice=_say, progress=_progress)
    assert (removed["action"], removed["status"], removed["after"]) == ("remove", "changed", None)
    assert not _parquet(shelf).exists()
    assert other.exists()
    assert plugin_datasets.record_of(ITEM) is None
    assert len(vendor.requests) == requests  # a removal sends nothing


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "_typed_local", lambda _names: True)


def test_the_command_installs_a_dataset_recipe(shelf: Shelf, vendor: Vendor, typed: None) -> None:  # noqa: F811
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _recipe()})
    done = CliRunner().invoke(app, ["plugins", "install", ITEM, "--json"])
    assert done.exit_code == 0, done.output
    assert _parquet(shelf).exists()
    assert [r["id"] for r in plugin_datasets.records()] == [ITEM]
    listed = CliRunner().invoke(app, ["data", "list", "--json"])
    assert listed.exit_code == 0, listed.output
    row = next(r for r in json.loads(listed.stdout)["data"]["items"] if r["id"] == DATASET)
    assert (row["tier"], row["owner"], row["plugin"]) == ("official", "equitysi", ITEM)
