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

import fake_vendor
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
from vector_trading.services import plugin_datasets, plugin_install, sources
from vector_trading.services.sources import Http
from vector_trading.services.sources.base import Bar
from vector_trading.services.sources.synthetic import SyntheticSource

ITEM = "equitysi/majors-1d"
DATASET = "majors-1d"
HOST = f"https://{fake_vendor.HOST}"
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


class Vendor(fake_vendor.Answers):
    """The server of ``binance``: daily bars of two pairs since ``BEGAN``."""

    def __init__(self) -> None:
        super().__init__({"spot-usdt": ["AAAUSDT", "BBBUSDT"]}, bars=self.days)

    def days(self, symbol: str, interval: str, first: int, last: int) -> list[list[float]]:
        opened = [fake_vendor.millis(BEGAN + i * DAY) for i in range((TODAY - BEGAN).days)]
        return [[at, 10, 11, 9, 10, 5] for at in opened if at >= first]


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Vendor:
    served = Vendor()
    fake_vendor.serve(monkeypatch, "binance")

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


# ---------------------------------------------------------------------- the rows of a page


def test_the_rows_of_a_recipe_say_each_download(vendor: Vendor) -> None:
    named = {"source": "binance", "market": "spot-usdt", "interval": "1d", "start": "2020-01-01"}
    text = _recipe(
        requests=[{**named, "symbols": ["AAAUSDT", "BBBUSDT"]}, {**named, "group": "top"}]
    )
    rows = plugin_datasets.recipe_rows(plugin_datasets.check_recipe(text))
    assert rows == {
        "requests": [
            {**named, "symbols": ["AAAUSDT", "BBBUSDT"], "group": None},
            {**named, "symbols": [], "group": "top"},
        ],
        "hosts": [HOST],
        "limits": {"requests": 4, "symbols": 200},
    }
    assert vendor.requests == [], "the vendor is not asked what a group holds"


def test_the_limits_of_a_page_are_those_of_the_reader() -> None:
    limits = (plugin_datasets._MAX_REQUESTS, plugin_datasets._MAX_SYMBOLS)
    assert limits == (contracts._MAX_REQUESTS, contracts._MAX_SYMBOLS)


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
        ({"hosts": ["https://other.example"]}, "hosts must be exactly the hosts"),
        ({"hosts": [HOST, f"https://{fake_vendor.FUTURES_HOST}"]}, "hosts must be exactly the hosts"),
        ({"requests": [{"source": "other", "market": "x", "interval": "1d",
                        "start": "2026-01-01", "symbols": ["A"]}]}, "source must be one of synthetic"),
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


OKX_HOST = "https://www.okx.example"


class OkxDouble(SyntheticSource):
    """The source of an installed ``okx`` package: one bar a day, over ``self.http``."""

    id = "okx"
    hosts = ("www.okx.example", "ws.okx.example")

    def download_hosts(self, market_id: str) -> tuple[str, ...]:
        return self.hosts[:1]

    def fetch(self, chunk: Any, request: Any) -> list[Bar]:
        rows = self.http.get_json(f"{OKX_HOST}/bars", {"symbol": chunk.symbol})
        return [Bar(BEGAN + n * DAY, *numbers) for n, numbers in enumerate(rows)]


def _okx_recipe(**change: Any) -> str:
    request = {
        "source": "okx", "market": "random-walk", "interval": "1d",
        "start": BEGAN.strftime("%Y-%m-%d"), "symbols": ["AAA"],
    }  # fmt: skip
    return _recipe(**{"requests": [request], "hosts": [OKX_HOST], **change})


@pytest.fixture
def okx(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The ``okx`` package is installed; the addresses its vendor was asked for."""
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(f"{request.url.scheme}://{request.url.host}")
        return httpx.Response(200, json=[[10.0, 11.0, 9.0, 10.0, 5.0]] * 3)

    def http(cancel: Any, log: Any) -> Http:
        return Http(httpx.MockTransport(answer), cancel=cancel, log=log, sleep=lambda _s: None)

    len(sources.SOURCES)
    monkeypatch.setitem(sources.SOURCES, "okx", OkxDouble)
    monkeypatch.setattr(plugin_datasets, "_http", http)
    return asked


def test_a_recipe_of_an_installed_source_runs(shelf: Shelf, okx: list[str]) -> None:  # noqa: F811
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _okx_recipe()})
    assert _install(shelf)["status"] == "changed"
    frame = pl.read_parquet(_parquet(shelf))
    assert frame["symbol"].unique().to_list() == ["AAA"] and frame.height == 3
    assert set(okx) == {OKX_HOST}


@pytest.mark.parametrize(
    "hosts", [[], ["https://ws.okx.example"], [OKX_HOST, "https://ws.okx.example"], [HOST]]
)
def test_a_recipe_of_an_installed_source_names_exactly_its_download_hosts(
    shelf: Shelf,  # noqa: F811
    okx: list[str],
    hosts: list[str],
) -> None:
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _okx_recipe(hosts=hosts)})
    with pytest.raises(ConfigError, match="hosts must be exactly the hosts of the requests"):
        _install(shelf)
    assert okx == [] and not _parquet(shelf).exists()


def test_a_recipe_of_a_source_that_is_not_installed_names_its_plugin(
    shelf: Shelf,  # noqa: F811
    vendor: Vendor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delitem(sources.SOURCES, "okx", raising=False)
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _okx_recipe()})
    with pytest.raises(ConfigError, match=r"is in the plugin 'equitysi/okx', which is not in the"):
        _install(shelf)
    assert vendor.requests == [] and not _parquet(shelf).exists()


def test_a_dry_run_sends_nothing_to_the_vendor(shelf: Shelf, vendor: Vendor) -> None:  # noqa: F811
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": _recipe()})
    assert _install(shelf, dry_run=True)["status"] == "dry_run"
    assert vendor.requests == []
    assert not _parquet(shelf).exists()


@pytest.mark.parametrize(
    ("requests", "symbols"),
    [
        ([["AAAUSDT", "BBBUSDT"]], 2),
        ([["AAAUSDT", "BBBUSDT"], ["CCCUSDT"]], 3),
        ([["AAAUSDT", "BBBUSDT"], "top"], None),
        (["top"], None),
    ],
)
def test_the_review_shows_the_recipe_and_its_symbols_and_opens_no_connection(
    shelf: Shelf,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    requests: list[Any],
    symbols: int | None,
) -> None:
    """A group is counted when the recipe runs: only its vendor knows its size, and a review asks
    no vendor. It is null then, never 0."""
    fake_vendor.serve(monkeypatch, "binance")

    def no_transport(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("a review opens no connection")

    monkeypatch.setattr(plugin_datasets, "_http", no_transport)
    monkeypatch.setattr(httpx.Client, "send", no_transport)
    named = {"source": "binance", "market": "spot-usdt", "interval": "1d", "start": "2020-01-01"}
    text = _recipe(
        requests=[
            {**named, "group": one} if isinstance(one, str) else {**named, "symbols": one}
            for one in requests
        ]
    )
    shelf.release("dataset", DATASET, "1.0.0", {"dataset.json": text})
    review = _install(shelf, dry_run=True)["manifest"]
    assert review["recipe"] == plugin_datasets.recipe_rows(plugin_datasets.check_recipe(text))
    assert (review["requests"], review["symbols"]) == (len(requests), symbols)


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
