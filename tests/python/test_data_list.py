"""``data list --all``, ``data show`` and the download of a market's dataset by its list (Spec 27
sections 14.1, 15.4 and 15.5), through the commands, on a temporary home.

Every source answer is recorded and served by ``httpx.MockTransport``: nothing opens a socket.
"""

from __future__ import annotations

import json
import os
import socket
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from jsonschema import Draft202012Validator

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.cli import runner
from vector_trading.cli.main import root_command
from vector_trading.errors import CancelledError
from vector_trading.services import data as data_service
from vector_trading.services import data_cache, downloads, markets, symbol_lists
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import Http
from vector_trading.services.sources.base import USER_AGENT
from vector_trading.services.sources.binance import BinanceSource
from vector_trading.services.sources.dnse import DnseSource

pytestmark = pytest.mark.integration

SCHEMAS = Path(__file__).resolve().parents[2] / "vector_trading" / "cli" / "schemas"
TODAY = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
#: The first day the recorded vendors have bars of.
BEGAN = TODAY - timedelta(days=40)
DAY = timedelta(days=1)


@pytest.fixture(autouse=True)
def no_vendor_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(BinanceSource, "_info", {})
    monkeypatch.setattr(DnseSource, "_cache", {})


class Vendors:
    """Binance spot and DNSE as recorded: daily bars since ``BEGAN`` up to ``today``."""

    def __init__(self) -> None:
        self.pairs = {"AAAUSDT": 300, "BBBUSDT": 200, "CCCUSDT": 100}
        self.broken = False
        self.today = TODAY
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path, query = request.url.path, request.url.params
        if path == "/api/v3/exchangeInfo":
            rows = [{"symbol": s, "status": "TRADING", "quoteAsset": "USDT"} for s in self.pairs]
            return httpx.Response(200, json={"symbols": rows})
        if path == "/api/v3/ticker/24hr":
            rows = [{"symbol": s, "quoteVolume": str(v)} for s, v in self.pairs.items()]
            return httpx.Response(200, json=rows)
        if path == "/chart-api/symbols":
            baskets = {
                "VN100": ["FPT", "ACB"],
                "HOSE": ["ACB", "FPT"],
                "HNX": ["SHS"],
                "UPCOM": ["BSR"],
            }
            return httpx.Response(200, json={"symbols": baskets[query["type"]]})
        if self.broken:
            return httpx.Response(400, text="vendor says no")
        if path == "/api/v3/klines":
            first = datetime.fromtimestamp(int(query["startTime"]) / 1000, UTC)
            rows = [
                [int(d.timestamp() * 1000), "10", "11", "9", "10", "5"] for d in self._days(first)
            ]
            return httpx.Response(200, json=rows)
        if path == "/chart-api/v2/ohlcs/stock":
            stamps = [int(d.timestamp()) for d in self._days(datetime.fromtimestamp(
                int(query["from"]), UTC))]  # fmt: skip
            price = {key: [10.0] * len(stamps) for key in ("o", "h", "l", "c", "v")}
            return httpx.Response(200, json={"t": stamps, **price})
        raise AssertionError(f"unexpected request {request.url}")

    def _days(self, first: datetime) -> list[datetime]:
        """The days whose bar opens at or after ``first`` and has closed."""
        count = (self.today - BEGAN).days
        return [d for d in (BEGAN + i * DAY for i in range(count)) if d >= first]

    def asked(self, path: str = "/api/v3/klines") -> list[str]:
        return [r.url.params["symbol"] for r in self.requests if r.url.path == path]


class Home:
    def __init__(self, settings: Settings, vendors: Vendors) -> None:
        self.settings = settings
        self.vendors = vendors

    def http(self, cancel: Any = None, log: Any = None) -> Http:
        transport = httpx.MockTransport(self.vendors)
        return Http(transport, cancel=cancel, log=log, sleep=lambda seconds: None)

    def run(self, *argv: str) -> dict[str, Any]:
        """The envelope of a command as the server runs it."""
        shared = runner.Shared(settings=self.settings, http_factory=self.http)
        return runner.run_in_process(root_command(), list(argv), shared=shared)

    def ok(self, *argv: str) -> dict[str, Any]:
        envelope = self.run(*argv)
        assert envelope["ok"], envelope
        name = envelope["schema"]
        schema = SCHEMAS / f"{name}.json"
        if schema.is_file():
            Draft202012Validator(json.loads(schema.read_text())).validate(envelope)
        return envelope["data"]

    def error(self, *argv: str) -> dict[str, Any]:
        envelope = self.run(*argv)
        assert not envelope["ok"], envelope
        return envelope["error"]

    def rows(self, *argv: str) -> dict[str, dict[str, Any]]:
        return {r["id"]: r for r in self.ok("data", "list", *argv)["items"]}

    def download(self, dataset_id: str, *more: str) -> dict[str, Any]:
        start = BEGAN.strftime("%Y-%m-%d")
        return self.ok("data", "download", "--id", dataset_id, "--start", start, *more)

    def sidecar(self, dataset_id: str) -> dict[str, Any]:
        return json.loads((self.settings.data_dir / f"{dataset_id}.meta.json").read_text())

    def bars(self, dataset_id: str) -> pl.DataFrame:
        return pl.read_parquet(self.settings.data_dir / f"{dataset_id}.parquet")


@pytest.fixture
def home(tmp_path: Path) -> Iterator[Home]:
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_cache.clear()
    yield Home(settings, Vendors())
    data_cache.clear()


# -- the one list --------------------------------------------------------------------------------


def test_every_market_is_listed_as_not_downloaded_until_its_dataset_exists(home: Home) -> None:
    rows = home.ok("data", "list", "--all")["items"]
    assert [r["id"] for r in rows] == [
        f"{market.id}_{bar}" for market in markets.available() for bar in ("1m", "1d")
    ]
    assert {r["state"] for r in rows} == {"not_downloaded"}
    first = rows[0]
    assert (first["market_id"], first["broker"], first["broker_name"], first["type"]) == (
        "binance_spot",
        "binance",
        "Binance",
        "spot",
    )
    assert (first["rows"], first["file"], first["fingerprint"], first["memory_bytes"]) == (
        None,
        None,
        None,
        None,
    )
    assert first["listed"] == [] and first["cached"] is False and first["error"] is None
    assert home.vendors.requests == []

    home.download("binance_spot_1d")
    rows = home.ok("data", "list", "--all")["items"]
    assert len(rows) == 2 * len(markets.available()) and rows[0]["id"] == "binance_spot_1d"
    assert [r["state"] for r in rows].count("not_downloaded") == 2 * len(markets.available()) - 1
    # the list is the market's, so the 1m row has it too
    assert rows[1]["id"] == "binance_spot_1m"
    assert rows[1]["listed"] == ["AAAUSDT", "BBBUSDT", "CCCUSDT"]


def test_without_all_the_items_are_the_files_with_the_new_fields(home: Home) -> None:
    home.ok("data", "sample", "--bars", "100")
    (row,) = home.ok("data", "list")["items"]
    before = data_service.dataset_info(home.settings, "sample_panel")
    assert {key: row[key] for key in before} == before
    added = {key: row[key] for key in row.keys() - before.keys()}
    assert added == {
        "market_id": None,
        "broker": None,
        "broker_name": None,
        "type": None,
        "listed": [],
        "state": "downloaded",
        "memory_bytes": data_cache.estimate_bytes(row["rows"], 5),
        "cached": False,
        "error": None,
        "tier": "official",
        "owner": None,
        "plugin": None,
        "stale": False,
        "stale_reason": None,
    }
    data_service.load_panel(home.settings, "sample_panel")
    shown = home.ok("data", "show", "sample_panel")
    assert shown["cached"] is True and shown["missing"] == []
    assert shown["memory_bytes"] == added["memory_bytes"]


def test_a_file_changed_outside_vth_is_stale_with_the_reason(home: Home) -> None:
    home.ok("data", "sample", "--bars", "100")
    path = home.settings.data_dir / "sample_panel.parquet"
    recorded = home.sidecar("sample_panel")["fingerprint"]
    before = path.stat()
    # the same bytes with a new time: the fingerprint still matches
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + 10**9))
    envelope = home.run("data", "list")
    (row,) = envelope["data"]["items"]
    assert (row["stale"], row["stale_reason"]) == (False, None)
    assert not envelope.get("warnings")

    pl.read_parquet(path).head(50).write_parquet(path)
    envelope = home.run("data", "list")
    (row,) = envelope["data"]["items"]
    assert row["stale"] is True and row["rows"] == 50
    reason = row["stale_reason"]
    assert reason.startswith("sample_panel.parquet changed after its sidecar was written on ")
    assert recorded[:16] in reason and row["fingerprint"][:16] in reason
    assert envelope["warnings"] == [f"dataset 'sample_panel' is stale: {reason}"]
    assert home.ok("data", "show", "sample_panel")["stale"] is True

    (home.settings.data_dir / "sample_panel.meta.json").unlink()
    (row,) = home.rows().values()
    assert (row["stale"], row["stale_reason"]) == (False, None)
    home.ok("data", "sample", "--bars", "100")
    assert home.rows()["sample_panel"]["stale"] is False
    assert all(r["stale"] is False for r in home.ok("data", "list", "--all")["items"])


def test_a_dataset_installed_from_the_catalog_carries_its_owner(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_datasets

    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    folder = plugin_datasets.records_dir()
    folder.mkdir(parents=True)
    record = {"schema": "vt.plugins.dataset.v1", "id": "kimnt93/sample-panel"}
    (folder / "sample_panel.json").write_text(json.dumps({**record, "dataset_id": "sample_panel"}))
    (folder / "other.json").write_text(json.dumps({**record, "dataset_id": "not_this_name"}))
    home.ok("data", "sample", "--bars", "100")
    rows = home.rows("--all")
    found = rows["sample_panel"]
    assert (found["tier"], found["owner"], found["plugin"]) == (
        "community",
        "kimnt93",
        "kimnt93/sample-panel",
    )
    market = rows["binance_spot_1d"]
    assert (market["tier"], market["owner"], market["plugin"]) == ("official", None, None)
    shown = home.ok("data", "show", "sample_panel")
    assert (shown["tier"], shown["owner"]) == ("community", "kimnt93")


@pytest.mark.parametrize(
    ("source", "tier"),
    [
        ({"id": "github", "url": "https://github.com/EquitySI/vth-community"}, "official"),
        ({"kind": "folder", "path": "/x/sample-panel"}, "community"),
    ],
    ids=["catalog", "folder"],
)
def test_a_dataset_has_the_mark_vth_plugins_list_gives(
    home: Home, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: dict[str, Any], tier: str
) -> None:
    from vector_trading.services import plugin_datasets

    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    record = {
        "schema": "vt.plugins.dataset.v1", "id": "equitysi/sample-panel", "version": "1.0.0",
        "commit": None, "source": source, "dataset_id": "sample_panel",
    }  # fmt: skip
    folder = plugin_datasets.records_dir()
    folder.mkdir(parents=True)
    (folder / "sample_panel.json").write_text(json.dumps(record))
    home.ok("data", "sample", "--bars", "100")
    home.download("binance_spot_1d")
    rows = home.rows("--all")
    assert (rows["sample_panel"]["tier"], rows["sample_panel"]["owner"]) == (tier, "equitysi")
    assert home.ok("data", "show", "sample_panel")["tier"] == tier
    [listed] = [r for r in home.ok("plugins", "list")["items"] if r["kind"] == "dataset"]
    assert (listed["name"], listed["tier"]) == ("equitysi/sample-panel", tier)
    own = rows["binance_spot_1d"]
    assert (own["tier"], own["owner"], own["plugin"]) == ("official", None, None)


def test_list_and_show_open_no_socket(home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    home.download("binance_spot_1d")
    home.vendors.requests.clear()

    def refused(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a socket was opened")

    for name in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, name, refused)
    monkeypatch.setattr(socket, "getaddrinfo", refused)
    monkeypatch.setattr(Http, "_request_json", refused)
    home.ok("data", "list")
    home.ok("data", "list", "--all")
    home.ok("data", "show", "binance_spot_1d")
    assert home.vendors.requests == []


def test_a_damaged_symbol_list_does_not_hide_the_datasets(home: Home) -> None:
    folder = home.settings.data_dir / "markets"
    folder.mkdir()
    (folder / "binance_spot.json").write_text("{")
    envelope = home.run("data", "list", "--all")
    assert envelope["ok"] and len(envelope["data"]["items"]) == 2 * len(markets.available())
    assert len(envelope["warnings"]) == 1 and "binance_spot.json" in envelope["warnings"][0]


# -- the download by list ------------------------------------------------------------------------


def test_a_market_download_fetches_exactly_the_list_into_a_market_dataset(home: Home) -> None:
    done = home.download("binance_spot_1d")
    assert done["dataset_id"] == "binance_spot_1d" and done["skipped"] == []
    assert home.vendors.asked() == ["AAAUSDT", "BBBUSDT", "CCCUSDT"]
    assert {r.url.host for r in home.vendors.requests} == {"data-api.binance.vision"}
    assert {r.headers["User-Agent"] for r in home.vendors.requests} == {USER_AGENT}
    assert [r.url.path for r in home.vendors.requests][:2] == [
        "/api/v3/exchangeInfo",
        "/api/v3/ticker/24hr",
    ]

    meta = home.sidecar("binance_spot_1d")
    assert (meta["schema"], meta["kind"], meta["market_id"]) == (
        "vt.dataset.v2",
        "market",
        "binance_spot",
    )
    assert (meta["source"], meta["market"], meta["interval"]) == ("binance", "spot-usdt", "1d")
    assert [(i["name"], i["source"], i["market"]) for i in meta["instruments"]] == [
        (s, "binance", "spot-usdt") for s in ("AAAUSDT", "BBBUSDT", "CCCUSDT")
    ]

    row = home.rows()["binance_spot_1d"]
    assert (row["kind"], row["state"], row["source"], row["market"]) == (
        "market",
        "downloaded",
        "binance",
        "spot-usdt",
    )
    assert row["listed"] == row["symbols"] == ["AAAUSDT", "BBBUSDT", "CCCUSDT"]
    assert row["memory_bytes"] == data_cache.estimate_bytes(row["rows"], 5) > 0
    assert home.ok("data", "show", "binance_spot_1d")["missing"] == []
    lists = symbol_lists.get(home.settings, "binance_spot")
    assert lists["downloaded"] == {"1m": [], "1d": row["symbols"]}
    assert symbol_lists.missing(home.settings, "binance_spot", "1m") == row["symbols"]
    # no half-written file and no mark of a running download are left
    assert list((home.settings.data_dir / ".downloads").iterdir()) == []
    assert list(home.settings.data_dir.glob(".*.tmp")) == []


def test_dnse_stock_has_one_leg_per_exchange(home: Home) -> None:
    symbol_lists.save(home.settings, "dnse_stock", ["FPT", "SHS", "BSR"], home.http())
    home.vendors.requests.clear()
    home.download("dnse_stock_1d")
    meta = home.sidecar("dnse_stock_1d")
    assert (meta["kind"], meta["source"], meta["market"], meta["unit"]) == (
        "market",
        "dnse",
        None,
        "VND",
    )
    assert [(leg["market"], leg["symbols"], leg["start"]) for leg in meta["origin"]["legs"]] == [
        ("hose", ["FPT"], None),
        ("hnx", ["SHS"], None),
        ("upcom", ["BSR"], None),
    ]
    assert {r.url.host for r in home.vendors.requests} == {"api.dnse.com.vn"}
    row = home.rows()["dnse_stock_1d"]
    assert (row["market"], row["broker"], row["type"]) == (None, "dnse", "stock")
    assert [v["market"] for v in row["venues"]] == ["hnx", "hose", "upcom"]


def test_a_refresh_follows_the_list(home: Home) -> None:
    home.vendors.today = TODAY - 5 * DAY
    home.download("binance_spot_1d")
    home.vendors.pairs["DDDUSDT"] = 50
    BinanceSource._info.clear()  # the broker's symbols are remembered for an hour
    symbol_lists.save(home.settings, "binance_spot", ["AAAUSDT", "BBBUSDT", "DDDUSDT"], home.http())
    shown = home.ok("data", "show", "binance_spot_1d")
    assert shown["missing"] == ["DDDUSDT"]
    first = home.bars("binance_spot_1d")["datetime"].min()

    home.vendors.today = TODAY
    home.vendors.requests.clear()
    home.ok("data", "refresh", "binance_spot_1d")
    starts = {
        r.url.params["symbol"]: datetime.fromtimestamp(int(r.url.params["startTime"]) / 1000, UTC)
        for r in home.vendors.requests
        if r.url.path == "/api/v3/klines"
    }
    assert set(starts) == {"AAAUSDT", "BBBUSDT", "DDDUSDT"}  # not the removed CCCUSDT
    assert starts["DDDUSDT"] == first - DAY  # the whole period of the dataset
    assert starts["AAAUSDT"] == starts["BBBUSDT"] == TODAY - 7 * DAY
    # no second ranking
    assert all(r.url.path != "/api/v3/ticker/24hr" for r in home.vendors.requests)

    bars = home.bars("binance_spot_1d")
    ends = dict(bars.group_by("symbol").agg(pl.col("datetime").max()).iter_rows())
    assert ends["AAAUSDT"] == ends["DDDUSDT"] == TODAY
    assert ends["CCCUSDT"] == TODAY - 5 * DAY  # kept, no longer fetched
    assert bars.filter(pl.col("symbol") == "DDDUSDT").height == (
        bars.filter(pl.col("symbol") == "AAAUSDT").height
    )
    meta = home.sidecar("binance_spot_1d")
    assert (meta["kind"], meta["market_id"]) == ("market", "binance_spot")
    # the removed CCCUSDT stays an instrument of the file, after the listed ones
    names = [i["name"] for i in meta["instruments"]]
    assert names == ["AAAUSDT", "BBBUSDT", "DDDUSDT", "CCCUSDT"]
    assert meta["origin"]["legs"][0]["symbols"] == ["AAAUSDT", "BBBUSDT", "DDDUSDT"]
    assert home.ok("data", "show", "binance_spot_1d")["missing"] == []


@pytest.mark.parametrize(
    "option",
    [
        ["--source", "binance"],
        ["--market", "spot-usdt"],
        ["--symbols", "AAAUSDT"],
        ["--legs", "[]"],
        ["--scale", "0"],
        ["--symbol-map", "A=B"],
        ["--symbol-template", "{symbol}"],
    ],
)
def test_a_market_id_takes_no_choice_of_what_to_download(home: Home, option: list[str]) -> None:
    error = home.error("data", "download", "--id", "binance_spot_1d", *option)
    assert error["code"] == "USAGE" and option[0] in error["message"]
    assert home.vendors.requests == []


def test_the_interval_of_a_market_download_is_the_ids(home: Home) -> None:
    error = home.error("data", "download", "--id", "binance_spot_1d", "--interval", "1m")
    assert error["code"] == "CONFIG_ERROR" and "holds 1d bars" in error["message"]
    home.download("binance_spot_1d", "--interval", "1d")


def test_a_dataset_of_another_kind_is_refused_before_any_request(home: Home) -> None:
    data_service.generate_sample(home.settings, "binance_spot_1d", bars_per_symbol=100)
    before = (home.settings.data_dir / "binance_spot_1d.parquet").read_bytes()
    error = home.error("data", "download", "--id", "binance_spot_1d")
    assert error["code"] == "CONFIG_ERROR" and "kind 'sample'" in error["message"]
    assert home.vendors.requests == []
    assert (home.settings.data_dir / "binance_spot_1d.parquet").read_bytes() == before
    # refused before it began: the dataset's last download did not fail
    assert home.rows()["binance_spot_1d"]["state"] == "downloaded"


def test_an_unknown_market_id_is_an_ordinary_dataset_id(home: Home) -> None:
    error = home.error("data", "download", "--id", "kraken_spot_1d")
    assert "--source, --market and --symbols" in error["message"]
    home.ok(
        "data", "download", "--id", "kraken_spot_1d", "--source", "binance",
        "--market", "spot-usdt", "--symbols", "AAAUSDT",
    )  # fmt: skip
    assert home.sidecar("kraken_spot_1d")["kind"] == "venue"
    assert home.sidecar("kraken_spot_1d")["market_id"] is None


# -- states --------------------------------------------------------------------------------------


def test_a_failed_download_shows_failed_with_its_message(home: Home) -> None:
    home.vendors.broken = True
    error = home.error("data", "download", "--id", "binance_spot_1d")
    row = home.rows("--all")["binance_spot_1d"]
    assert row["state"] == "failed" and row["error"] == error["message"]
    assert "vendor says no" in row["error"] and row["file"] is None
    assert not (home.settings.data_dir / "binance_spot_1d.parquet").exists()

    home.vendors.broken = False
    home.download("binance_spot_1d")
    row = home.rows()["binance_spot_1d"]
    assert (row["state"], row["error"]) == ("downloaded", None)

    # a failed refresh leaves the old file, and says so
    before = (home.settings.data_dir / "binance_spot_1d.parquet").read_bytes()
    home.vendors.broken = True
    home.error("data", "refresh", "binance_spot_1d")
    assert home.rows()["binance_spot_1d"]["state"] == "failed"
    assert (home.settings.data_dir / "binance_spot_1d.parquet").read_bytes() == before


def test_a_running_download_is_downloading_and_a_killed_one_is_not(home: Home) -> None:
    folder = home.settings.data_dir / downloads.STATE_DIR
    folder.mkdir()
    mine = folder / f"binance_spot_1d~{os.getpid()}~1.running"
    mine.write_text(data_cache.process_start(os.getpid()) or "")
    assert home.rows("--all")["binance_spot_1d"]["state"] == "downloading"
    # the same pid, started at another time: the process that wrote the mark is gone
    mine.write_text("1")
    row = home.rows("--all")["binance_spot_1d"]
    assert row["state"] == "failed" and "stopped before it finished" in row["error"]
    home.download("binance_spot_1d")
    assert not mine.exists() and home.rows()["binance_spot_1d"]["state"] == "downloaded"


def test_the_row_is_downloading_while_the_job_runs(home: Home) -> None:
    seen: list[str] = []

    def progress(percent: float, label: str, info: dict[str, Any]) -> None:
        seen.append(str(downloads.state_of(home.settings, "binance_spot_1d")[0]))

    body = {"dataset_id": "binance_spot_1d", "by_list": True}
    downloads.run_download(home.settings, body, progress=progress, http=home.http())
    assert seen[0] == "downloading"
    assert downloads.state_of(home.settings, "binance_spot_1d") == (None, None)


def test_a_cancelled_download_leaves_no_state(home: Home) -> None:
    def progress(percent: float, label: str, info: dict[str, Any]) -> None:
        raise CancelledError("cancelled")

    body = {"dataset_id": "binance_spot_1d", "by_list": True}
    with pytest.raises(CancelledError):
        downloads.run_download(home.settings, body, progress=progress, http=home.http())
    assert downloads.state_of(home.settings, "binance_spot_1d") == (None, None)
    assert not (home.settings.data_dir / "binance_spot_1d.parquet").exists()
