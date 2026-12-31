"""The extension contracts of Spec 41: types, manifests, the host API schema, ``Source.load``,
``append_bars`` and the conformance functions."""

from __future__ import annotations

import dataclasses
import importlib
import json
import os
import re
import subprocess
import sys
import textwrap
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import jsonschema
import polars as pl
import pytest
import test_plugin_harness_kind as harness_kind
import test_plugin_versions_python as versions
from fake_vendor import Answers, FakeVendor
from test_plugin_change_progress_paired import Clicks
from test_plugin_harness_kind import clicks, shelf  # noqa: F401
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_ui_session import PREPARE, pair, post
from test_plugin_versions_python import World, world  # noqa: F401

from vector_trading import _core
from vector_trading.connectors import registry
from vector_trading.connectors.fake import FakeConnector
from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import check, contracts, manifest
from vector_trading.extensions.check_stream import poll_problems
from vector_trading.extensions.contracts import (
    CONNECTOR_GROUP,
    EXECUTION_GROUP,
    GROUP_OF_KIND,
    KINDS,
    SOURCE_GROUP,
    Bar,
    Chunk,
    DownloadRequest,
    Http,
    Market,
    Source,
    StreamBar,
    append_bars,
)
from vector_trading.extensions.manifest import parse_js_manifest, parse_package_manifest
from vector_trading.extensions.testing import (
    ExtensionCheckError,
    check_algo,
    check_connector,
    check_source,
)
from vector_trading.services import data as data_service
from vector_trading.services.chat import harness_registry
from vector_trading.services.execution import plugins as execution_plugins
from vector_trading.services.plugin_sources import views
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES
from vector_trading.services.sources import base as sources_base

REPO = Path(__file__).resolve().parents[2]
SPEC = (REPO / "specs" / "41_EXTENSION_INTERFACES.md").read_text(encoding="utf-8")
UTC_DAY = datetime(2024, 1, 2, tzinfo=UTC)


def day(n: int) -> datetime:
    return datetime(2024, 1, 1, tzinfo=UTC) + timedelta(days=n)


# ------------------------------------------------------------------ the types and the groups


def test_the_types_are_the_ones_the_sources_use() -> None:
    """contracts.py names the types; it does not define a second copy of any of them."""
    assert contracts.Bar is sources_base.Bar
    assert contracts.Chunk is sources_base.Chunk
    assert contracts.StreamBar is sources_base.StreamBar
    assert contracts.DownloadRequest is sources_base.DownloadRequest
    assert contracts.Source is sources_base.Source


def test_the_fields_are_those_of_the_plan() -> None:
    def names(cls: type) -> list[str]:
        return [f.name for f in dataclasses.fields(cls)]

    assert names(DownloadRequest) == [
        "source",
        "market",
        "symbols",
        "interval",
        "start",
        "end",
        "scale",
        "extra",
    ]
    assert names(Chunk) == ["symbol", "start", "end"]
    assert names(Bar) == ["end", "open", "high", "low", "close", "volume"]
    assert names(StreamBar) == ["symbol", "interval", "bar"]


def test_the_entry_point_groups_are_the_ones_core_reads() -> None:
    assert CONNECTOR_GROUP == registry.ENTRY_POINT_GROUP
    assert EXECUTION_GROUP == execution_plugins.ENTRY_POINT_GROUP
    assert SOURCE_GROUP == "vector_trading.sources"
    assert set(KINDS) == {"source", "execution", "connector"}
    assert set(GROUP_OF_KIND) == {"dataset", "source", "execution", "connector", "harness"}
    assert GROUP_OF_KIND["dataset"] == GROUP_OF_KIND["source"] == SOURCE_GROUP
    assert contracts.KIND_OF_GROUP == {
        SOURCE_GROUP: "dataset", EXECUTION_GROUP: "execution", CONNECTOR_GROUP: "connector",
        contracts.HARNESS_GROUP: "harness",
    }  # fmt: skip


# ------------------------------------------------------------------------ the seven kinds


def test_the_core_knows_exactly_seven_plugin_kinds() -> None:
    five = ("profile", "connector", "dataset", "execution", "page")
    assert (*five, "harness", "execution-profile") == contracts.PLUGIN_KINDS
    assert five == contracts.KINDS_OF_CATALOG_V3
    assert contracts.PACKAGE_PLUGIN_KINDS == ("connector", "dataset", "execution", "harness")
    assert contracts.PLUGIN_KIND_LABELS == {
        "profile": "Market profile", "connector": "Connector", "dataset": "Dataset",
        "execution": "Execution algorithm", "page": "Page", "harness": "Chat harness",
        "execution-profile": "Execution profile",
    }  # fmt: skip


def test_the_group_and_the_revision_of_a_harness_are_the_ones_the_chat_reads() -> None:
    from vector_trading.services.chat import harness_contract, harness_registry

    assert contracts.HARNESS_GROUP == harness_registry.GROUP
    revision = harness_contract.CONTRACT_REVISION
    assert contracts.supported_revisions("harness") == (revision, revision)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("js", "page"),
        ("plugin", "page"),
        ("source", "dataset"),
        ("data", "dataset"),
        ("broker", "connector"),
        ("connectors", "connector"),
        *[(kind, kind) for kind in contracts.PLUGIN_KINDS],
    ],
)
def test_every_former_kind_name_maps_to_one_of_the_seven(name: str, kind: str) -> None:
    assert contracts.plugin_kind(name) == kind


@pytest.mark.parametrize(
    "name",
    ["", "python", "bot-template", "execution-profiles", "Page", "brokers", "wheel", "harnesses"],
)
def test_any_other_kind_name_is_refused(name: str) -> None:
    with pytest.raises(ConfigError, match="kind must be one of profile, connector, dataset"):
        contracts.plugin_kind(name)


def test_every_catalog_kind_of_version_1_has_one_plugin_kind() -> None:
    assert contracts.V1_KIND_OF == {
        "js": "page", "source": "dataset", "execution": "execution",
        "connector": "connector", "profile": "profile", "dataset": "dataset",
        "harness": "harness", "execution-profile": "execution-profile",
    }  # fmt: skip
    assert set(contracts.V1_KIND_OF) == set(contracts.CATALOG_KINDS)


def test_the_revisions_are_the_ones_core_enforces() -> None:
    from vector_trading.connectors.base import CONTRACT_REVISION, MIN_CONTRACT_REVISION
    from vector_trading.services.execution.algos.base import EXEC_CONTRACT_REVISION

    assert contracts.supported_revisions("connector") == (MIN_CONTRACT_REVISION, CONTRACT_REVISION)
    assert contracts.supported_revisions("execution") == (EXEC_CONTRACT_REVISION, 2)
    assert contracts.supported_revisions("source") == (1, 1)
    assert Source.contract_revision == 1


# --------------------------------------------------------------------------- Source.load


class FakeSource(Source):
    id = "fake-feed"
    name = "Fake feed"
    description = "A source that serves canned bars."
    markets = (Market("spot", "Spot", "crypto", "USD", "UTC", ("1d",), default_scale=None),)

    def __init__(self, http: Http | None = None, bars: dict[str, list[Bar]] | None = None) -> None:
        super().__init__(http)
        self.bars = bars or {}

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        return [Chunk(s, request.start, request.end) for s in request.symbols]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        return self.bars.get(chunk.symbol, [])


def bar(end: datetime, close: float = 10.0, volume: float = 5.0) -> Bar:
    return Bar(end, close, close + 1, close - 1, close, volume)


def request(symbols: list[str], scale: float | None = None) -> DownloadRequest:
    return DownloadRequest("fake-feed", "spot", symbols, "1d", day(0), day(10), scale)


def test_load_gives_the_dataset_format() -> None:
    forming = datetime.now(UTC) + timedelta(days=1)
    source = FakeSource(
        bars={
            "BBB": [bar(day(2), 20.0), bar(day(1), 21.0), bar(day(1), 22.0)],  # unsorted, repeated
            "AAA": [
                bar(day(1)),
                Bar(day(2), 0.0, 1.0, 0.0, 1.0, 1.0),  # a placeholder price
                Bar(day(3), 10.0, 9.0, 8.0, 12.0, 1.0),  # high below close: widened
                bar(forming),  # still forming: not data yet
            ],
        }
    )
    frame = source.load(request(["BBB", "AAA"], scale=2.0))
    assert frame.schema == pl.Schema(sources_base.DATASET_SCHEMA)
    assert frame["symbol"].to_list() == ["AAA", "AAA", "BBB", "BBB"]
    assert frame["datetime"].to_list() == [day(1), day(3), day(1), day(2)]
    assert frame["close"].to_list() == [20.0, 24.0, 44.0, 40.0]  # the later of two bars wins
    assert frame["volume"].to_list() == [5.0, 1.0, 5.0, 5.0]  # volume is not scaled
    row = frame.row(1, named=True)
    assert row["high"] >= max(row["open"], row["close"])


def test_load_uses_the_default_scale_of_the_market_and_checks_the_request() -> None:
    market = Market("spot", "Spot", "crypto", "USD", "UTC", ("1d",), default_scale=100.0)

    class Scaled(FakeSource):
        markets = (market,)

    frame = Scaled(bars={"AAA": [bar(day(1))]}).load(request(["AAA"]))
    assert frame["close"].to_list() == [1000.0]
    with pytest.raises(ConfigError, match="choose at least one symbol"):
        Scaled().load(request([]))


def test_load_checks_the_cancel_token_before_each_chunk() -> None:
    token = _core.CancelToken()
    token.cancel()
    with pytest.raises(_core.CancelledError):
        FakeSource(bars={"AAA": [bar(day(1))]}).load(request(["AAA"]), token)


def test_load_refuses_a_bar_end_without_a_time_zone() -> None:
    naive = datetime(2024, 1, 2)  # noqa: DTZ001
    with pytest.raises(DataError, match="not timezone-aware"):
        FakeSource(bars={"AAA": [bar(naive)]}).load(request(["AAA"]))


def test_a_source_may_override_load() -> None:
    class Own(FakeSource):
        def load(self, request: DownloadRequest, cancel: Any = None) -> pl.DataFrame:
            return sources_base.bars_frame([("ZZZ", bar(day(1)))])

    assert Own().load(request(["AAA"]))["symbol"].to_list() == ["ZZZ"]


# --------------------------------------------------------------------------- append_bars


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    found = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(found, "live", symbols=2, bars_per_symbol=20, seed=1)
    return found


def stored(settings: Settings) -> pl.DataFrame:
    return data_service._read(settings.data_dir / "live.parquet").sort("symbol", "datetime")


def update(symbol: str, end: datetime, close: float, interval: str = "60m") -> StreamBar:
    return StreamBar(symbol, interval, bar(end, close))


def test_append_bars_upserts_and_the_new_bar_wins(settings: Settings) -> None:
    before = stored(settings)
    symbol = before["symbol"][0]
    last = before.filter(pl.col("symbol") == symbol)["datetime"].max()
    assert isinstance(last, datetime)
    now = last + timedelta(hours=5)
    new_end = last + timedelta(hours=1)

    assert append_bars("live", [update(symbol, new_end, 11.0)], settings=settings, now=now) == 1
    # the same bar grows and is sent again: the later update replaces it, it is not added
    assert append_bars("live", [update(symbol, new_end, 12.0)], settings=settings, now=now) == 1
    after = stored(settings)
    assert after.height == before.height + 1
    row = after.filter((pl.col("symbol") == symbol) & (pl.col("datetime") == new_end))
    assert row["close"].to_list() == [12.0]
    # an identical update is not a write
    assert append_bars("live", [update(symbol, new_end, 12.0)], settings=settings, now=now) == 0
    assert stored(settings).equals(after)
    # two updates of one bar in one call: the last one wins
    batch = [update(symbol, new_end + timedelta(hours=1), c) for c in (1.5, 2.5)]
    assert append_bars("live", batch, settings=settings, now=now) == 1
    row = stored(settings).filter(pl.col("datetime") == new_end + timedelta(hours=1))
    assert row.filter(pl.col("symbol") == symbol)["close"].to_list() == [2.5]


def test_append_bars_never_writes_before_the_first_bar_nor_an_open_bar(settings: Settings) -> None:
    before = stored(settings)
    symbol = before["symbol"][0]
    first = before["datetime"].min()
    last = before["datetime"].max()
    assert isinstance(first, datetime) and isinstance(last, datetime)
    early = update(symbol, first - timedelta(hours=1), 9.0)
    forming = update(symbol, last + timedelta(hours=3), 9.0)
    junk = update(symbol, last + timedelta(hours=1), 0.0)  # a placeholder price is not a bar
    assert (
        append_bars(
            "live", [early, forming, junk], settings=settings, now=last + timedelta(hours=2)
        )
        == 0
    )
    assert stored(settings).equals(before)
    # the bar that ends exactly at the first bar is not before it
    assert append_bars("live", [update(symbol, first, 77.0)], settings=settings, now=last) == 1


def test_append_bars_takes_the_dataset_lock(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import contextlib

    taken: list[Path] = []
    real = data_service.locked

    @contextlib.contextmanager
    def spy(target: Path) -> Any:
        taken.append(target)
        with real(target):
            yield

    monkeypatch.setattr(data_service, "locked", spy)
    before = stored(settings)
    last = before["datetime"].max()
    assert isinstance(last, datetime)
    end = last + timedelta(hours=1)
    assert (
        append_bars("live", [update(before["symbol"][0], end, 5.0)], settings=settings, now=end)
        == 1
    )
    assert taken and set(taken) == {settings.data_dir / "live.parquet"}


def test_append_bars_refuses_a_bad_or_missing_dataset(settings: Settings) -> None:
    with pytest.raises(ConfigError, match="not a dataset id"):
        append_bars("../x", [], settings=settings)
    with pytest.raises(DataError, match="does not exist"):
        append_bars("missing", [], settings=settings)
    assert append_bars("live", [], settings=settings) == 0


class _Pushed(Source):
    """A vendor that pushes the given batches, spelling its symbol as the vendor does."""

    id = "synthetic"
    streams = True
    markets = (Market("random-walk", "Random walk", "any", "USD", "UTC", ("60m",)),)

    def __init__(self, batches: list[list[StreamBar]]) -> None:
        super().__init__()
        self.batches = batches

    def stream(self, market: Any, symbols: list[str], interval: str, cancel: Any) -> Any:
        yield from self.batches


def test_the_live_stream_writes_the_dataset_through_append_bars(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import downloads, ohlcv

    before = stored(settings)
    symbol = before["symbol"][0]
    first, last = before["datetime"].min(), before["datetime"].max()
    assert isinstance(first, datetime) and isinstance(last, datetime)
    early = update("RAW", first - timedelta(hours=1), 9.0)  # before the dataset's first bar
    closed = update("RAW", last + timedelta(hours=1), 10.0)
    forming = update("RAW", last + timedelta(hours=3), 11.0)
    clock = last + timedelta(hours=2)
    calls: list[tuple[str, list[StreamBar], dict[str, Any]]] = []
    real = contracts.append_bars

    def spy(dataset_id: str, updates: Any, **options: Any) -> int:
        calls.append((dataset_id, list(updates), options))
        return real(dataset_id, calls[-1][1], **options)

    monkeypatch.setattr(contracts, "append_bars", spy)
    monkeypatch.setattr(ohlcv, "ingest_columns", lambda *args, **kwargs: 0)  # 60m is not stored
    events: list[tuple[str, dict[str, Any]]] = []
    meta = {"source": "synthetic", "market": "random-walk", "interval": "60m",
            "symbols": ["RAW"], "symbol_map": {"RAW": symbol}, "scale": 2.0}  # fmt: skip
    out = downloads.run_stream(
        settings, "live", meta, _Pushed([[early, closed, forming]]), _core.CancelToken(),
        lambda kind, payload: events.append((kind, payload)),
        flush_every=0.0, quote_every=60.0, clock=lambda: clock, max_batches=1,
    )  # fmt: skip

    # one call with the closed updates, under the dataset's name and in its units
    assert len(calls) == 1
    dataset_id, updates, options = calls[0]
    assert dataset_id == "live" and options == {"settings": settings, "now": clock}
    assert [(u.symbol, u.bar.end, u.bar.close) for u in updates] == [
        (symbol, early.bar.end, 18.0),
        (symbol, closed.bar.end, 20.0),
    ]
    after = stored(settings)
    assert after.height == before.height + 1 and after["datetime"].min() == first
    row = after.filter((pl.col("symbol") == symbol) & (pl.col("datetime") == closed.bar.end))
    assert row["close"].to_list() == [20.0]
    assert out["new_bars"] == 1
    assert [p["new_bars"] for kind, p in events if kind == "bar"] == [1]


# ------------------------------------------------------------------- the Python manifest

GOOD = """
[project]
name = "vth-data-demo"

[tool.vth]
kind = "source"
contract_revision = 1
hosts = ["api.example.com", "data.example.com:8443"]
sends = "The symbol list, to api.example.com."
credentials = ["API_KEY"]
"""


def test_a_manifest_is_read() -> None:
    parsed = parse_package_manifest(GOOD)
    assert parsed.to_dict() == {
        "kind": "dataset",
        "contract_revision": 1,
        "hosts": ["api.example.com", "data.example.com:8443"],
        "sends": "The symbol list, to api.example.com.",
        "credentials": ["API_KEY"],
    }


def test_the_modes_of_a_dataset_manifest_are_read_and_written_only_when_declared() -> None:
    parsed = parse_package_manifest(GOOD + 'modes = ["offline", "realtime"]\n')
    assert parsed.modes == ("offline", "realtime")
    assert parsed.to_dict()["modes"] == ["offline", "realtime"]
    assert parse_package_manifest(GOOD + 'modes = ["offline"]\n').modes == ("offline",)
    undeclared = parse_package_manifest(GOOD)
    assert undeclared.modes is None and "modes" not in undeclared.to_dict()


def test_the_origins_of_a_dataset_manifest_are_read_and_written_only_when_declared() -> None:
    parsed = parse_package_manifest(GOOD + 'origins = ["https://board.example.com"]\n')
    assert parsed.origins == ("https://board.example.com",)
    assert parsed.to_dict()["origins"] == ["https://board.example.com"]
    assert parsed.hosts == ("api.example.com", "data.example.com:8443")  # not a host it contacts
    undeclared = parse_package_manifest(GOOD)
    assert undeclared.origins == () and "origins" not in undeclared.to_dict()


@pytest.mark.parametrize(
    "value",
    [
        '["board.example.com"]',
        '["http://board.example.com"]',
        '["wss://board.example.com"]',
        '["https://board.example.com/path"]',
        '["https://board.example.com:99999"]',
        '["https://*.example.com"]',
        '["https://board..example.com"]',
        '["https://a.example.com", "https://a.example.com"]',
        '"https://board.example.com"',
    ],
)
def test_an_origin_is_an_https_address_without_a_path(value: str) -> None:
    with pytest.raises(ConfigError, match="origins"):
        parse_package_manifest(GOOD + f"origins = {value}\n")


def test_an_execution_manifest_has_no_hosts_and_says_nothing_leaves() -> None:
    parsed = parse_package_manifest('[tool.vth]\nkind = "execution"\ncontract_revision = 1\n')
    assert (parsed.hosts, parsed.credentials, parsed.sends) == ((), (), "Nothing.")


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda t: t.replace("[tool.vth]", "[tool.other]"), "the table is missing"),
        (lambda t: t.replace('kind = "source"', 'kind = "plugin"'), "kind must be one of"),
        (lambda t: t.replace("contract_revision = 1", "contract_revision = 99"), "implements 1"),
        (
            lambda t: t.replace("contract_revision = 1", 'contract_revision = "1"'),
            "must be an integer",
        ),
        (
            lambda t: t.replace("contract_revision = 1", "contract_revision = true"),
            "must be an integer",
        ),
        (lambda t: t.replace('"api.example.com", ', '"API.example.com", '), "not allowed"),
        (lambda t: t.replace('"api.example.com", ', '"https://api.example.com", '), "not allowed"),
        (lambda t: t.replace('"api.example.com", ', '"*.example.com", '), "not allowed"),
        (
            lambda t: t.replace(
                'hosts = ["api.example.com", "data.example.com:8443"]', "hosts = []"
            ),
            "at least one host",
        ),
        (
            lambda t: t.replace('sends = "The symbol list, to api.example.com."\n', ""),
            "sends is required",
        ),
        (lambda t: t.replace("The symbol list", "The symbol\\nlist"), "one line"),
        (lambda t: t.replace('"API_KEY"', '"api_key"'), "not allowed"),
        (lambda t: t.replace('credentials = ["API_KEY"]', 'credentials = ["A", "A"]'), "repeats"),
        (lambda t: t + "extra = 1\n", "unknown key extra"),
        (lambda t: t + 'modes = ["realtime"]\n', "must hold offline"),
        (lambda t: t + "modes = []\n", "must hold offline"),
        (lambda t: t + 'modes = ["offline", "live"]\n', "not allowed"),
        (lambda t: t + 'modes = ["offline", "offline"]\n', "repeats"),
        (lambda t: t + 'modes = "offline"\n', "modes"),
        (lambda t: "[tool.vth\n", "not valid TOML"),
    ],
)
def test_a_manifest_that_breaks_a_rule_is_refused(edit: Any, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_package_manifest(edit(GOOD))


def test_an_execution_manifest_with_a_host_or_a_credential_is_refused() -> None:
    base = '[tool.vth]\nkind = "execution"\ncontract_revision = 1\n'
    with pytest.raises(ConfigError, match="no network access"):
        parse_package_manifest(base + 'hosts = ["a.example.com"]\n')
    with pytest.raises(ConfigError, match="no credentials"):
        parse_package_manifest(base + 'credentials = ["KEY"]\n')
    with pytest.raises(ConfigError, match="modes is a field of a dataset"):
        parse_package_manifest(base + 'modes = ["offline"]\n')
    with pytest.raises(ConfigError, match="origins is a field of a dataset"):
        parse_package_manifest(base + 'origins = ["https://a.example.com"]\n')


def test_a_connector_manifest_follows_the_connector_range() -> None:
    from vector_trading.connectors.base import CONTRACT_REVISION

    text = (
        '[tool.vth]\nkind = "connector"\ncontract_revision = {}\nhosts = ["api.venue.com"]\n'
        'sends = "Orders and the account, to api.venue.com."\ncredentials = ["API_KEY", "API_SECRET"]\n'
    )
    assert parse_package_manifest(text.format(CONTRACT_REVISION)).kind == "connector"
    with pytest.raises(ConfigError, match=f"implements 1 to {CONTRACT_REVISION}"):
        parse_package_manifest(text.format(CONTRACT_REVISION + 1))


# --------------------------------------------------------------------- the JS manifest

JS_GOOD: dict[str, Any] = {
    "schema": "vth.plugin.v1",
    "name": "yahoo-chart",
    "title": "Yahoo chart",
    "version": "1.0.0",
    "entry": "index.html",
    "icon": "chart",
    "host_api": 1,
    "permissions": ["market.read"],
    "connect": ["wss://streamer.finance.yahoo.com"],
    "sends": "The symbols you chart, to Yahoo's quote stream.",
}


def variant(**changes: Any) -> dict[str, Any]:
    out = dict(JS_GOOD)
    for key, value in changes.items():
        if value is ...:
            out.pop(key)
        else:
            out[key] = value
    return out


#: (manifest, is it valid). The JSON Schema and the parser must agree on every row.
JS_CASES: list[tuple[dict[str, Any], bool]] = [
    (JS_GOOD, True),
    (variant(icon=..., permissions=..., connect=...), True),
    (variant(connect=["https://api.example.com:8443", "wss://a.b.c"]), True),
    (variant(entry="ui/main.html"), True),
    (variant(version="1.2.3-rc.1"), True),
    (variant(name="a"), True),
    (variant(schema="vth.plugin.v2"), False),
    (variant(name="Yahoo"), False),
    (variant(name="-rf"), False),
    (variant(name="a_b"), False),
    (variant(name=""), False),
    (variant(title=""), False),
    (variant(title="two\nlines"), False),
    (variant(version="1.0"), False),
    (variant(entry="/index.html"), False),
    (variant(entry="../index.html"), False),
    (variant(entry="a/../index.html"), False),
    (variant(entry="./index.html"), False),
    (variant(entry="main.js"), False),
    (variant(entry="https://x.example.com/a.html"), False),
    (variant(host_api=2), True),
    (variant(host_api=3), True),
    (variant(host_api=4), False),
    (variant(host_api=0), False),
    (variant(host_api=True), False),
    (variant(host_api="1"), False),
    (variant(host_api=...), False),
    (variant(permissions=["market.write"]), False),
    (variant(permissions=["fs.read"]), False),
    (variant(host_api=2, permissions=["system.read"], connect=[]), True),
    (variant(host_api=3, permissions=["broker.read"], connect=[]), True),
    (variant(host_api=3, permissions=["broker.read"], connect=...), True),
    (variant(host_api=3, permissions=["broker.read", "market.read"], connect=[]), True),
    (variant(host_api=3, permissions=["broker.read"]), False),
    (variant(host_api=2, permissions=["broker.read"], connect=[]), False),
    (variant(host_api=2, permissions=["usage.read"], connect=...), True),
    (
        variant(host_api=2, permissions=["market.read", "system.read", "usage.read"], connect=[]),
        True,
    ),
    (variant(host_api=2, permissions=["system.read"]), False),  # connect is not empty
    (variant(host_api=2, permissions=["usage.read", "market.read"]), False),
    (variant(host_api=1, permissions=["system.read"], connect=[]), False),  # needs host_api 2
    (variant(host_api=1, permissions=["usage.read"], connect=...), False),
    (variant(host_api=2, permissions=["system.read", "system.read"], connect=[]), False),
    (variant(permissions=["market.read", "market.read"]), False),
    (variant(connect=["wss://*.example.com"]), False),
    (variant(connect=["ws://example.com"]), False),
    (variant(connect=["http://example.com"]), False),
    (variant(connect=["https://example.com/path"]), False),
    (variant(connect=["https://Example.com"]), False),
    (variant(connect=["example.com"]), False),
    (variant(connect=["wss://a.com", "wss://a.com"]), False),
    (variant(sends=...), False),
    (variant(sends=""), False),
    (variant(sends="x" * 301), False),
    (variant(extra=1), False),
]


@pytest.mark.parametrize(("document", "valid"), JS_CASES)
def test_the_schema_and_the_parser_agree(document: dict[str, Any], valid: bool) -> None:
    validator = jsonschema.Draft202012Validator(manifest.load_plugin_schema())
    assert validator.is_valid(document) is valid
    if valid:
        parsed = parse_js_manifest(json.dumps(document))
        assert validator.is_valid(parsed.to_dict())
    else:
        with pytest.raises(ConfigError, match=r"vth-plugin\.json"):
            parse_js_manifest(json.dumps(document))


def test_the_parser_reads_the_example_of_the_plan() -> None:
    parsed = parse_js_manifest(json.dumps(JS_GOOD))
    assert parsed.name == "yahoo-chart"
    assert parsed.connect == ("wss://streamer.finance.yahoo.com",)
    assert parsed.permissions == ("market.read",)
    defaults = parse_js_manifest(json.dumps(variant(icon=..., permissions=..., connect=...)))
    assert (defaults.icon, defaults.permissions, defaults.connect) == ("plugin", (), ())


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {"host_api": 2, "permissions": ["system.read"]},
            r"permissions system\.read read local data, so connect must be empty",
        ),
        (
            {"host_api": 2, "permissions": ["market.read", "usage.read"]},
            r"permissions usage\.read read local data, so connect must be empty",
        ),
        (
            {"host_api": 2, "permissions": ["usage.read", "system.read"]},
            r"permissions system\.read, usage\.read read local data",
        ),
        (
            {"host_api": 1, "permissions": ["system.read"], "connect": []},
            r"permissions system\.read need host_api 2",
        ),
        ({"host_api": 4}, r"host_api must be 1, 2 or 3; found 4"),
        ({"host_api": "2"}, r"host_api must be 1, 2 or 3"),
        ({"host_api": True}, r"host_api must be 1, 2 or 3"),
    ],
)
def test_the_parser_names_the_local_data_and_host_api_rules(
    changes: dict[str, Any], message: str
) -> None:
    with pytest.raises(ConfigError, match=rf"vth-plugin\.json: {message}"):
        parse_js_manifest(json.dumps(variant(**changes)))


def test_a_plugin_that_reads_local_data_is_read_and_one_that_declares_one_sees_no_new_permission() -> (
    None
):
    local = parse_js_manifest(
        json.dumps(variant(host_api=2, permissions=["system.read", "usage.read"], connect=[]))
    )
    assert (local.host_api, local.permissions, local.connect) == (
        2,
        ("system.read", "usage.read"),
        (),
    )
    assert manifest.HOST_API_VERSIONS == (1, 2, 3)
    assert set(manifest.JS_LOCAL_PERMISSIONS) == {"system.read", "usage.read"}
    assert set(manifest.JS_MARKET_PERMISSIONS) == {"market.read"}
    assert set(manifest.JS_PERMISSIONS) == {
        "market.read",
        "system.read",
        "usage.read",
        "broker.read",
    }
    # a host API 1 plugin keeps working as before
    old = parse_js_manifest(json.dumps(variant()))
    assert (old.host_api, old.permissions) == (1, ("market.read",))
    # host API 2 may still name market.read and a host
    assert parse_js_manifest(json.dumps(variant(host_api=2))).connect == (
        "wss://streamer.finance.yahoo.com",
    )


@pytest.mark.parametrize(
    "text",
    ["", "[]", "not json", '{"schema": 1', json.dumps(variant(connect=["wss://a.com:70000"]))],
)
def test_the_parser_refuses_what_is_not_a_manifest(text: str) -> None:
    with pytest.raises(ConfigError, match=r"vth-plugin\.json"):
        parse_js_manifest(text)


# ----------------------------------------------------------------- the host API messages


def host_validator(name: str) -> jsonschema.Draft202012Validator:
    schema = manifest.load_plugin_schema()
    return jsonschema.Draft202012Validator({"$ref": f"#/$defs/{name}", "$defs": schema["$defs"]})


def call(method: str, **params: Any) -> dict[str, Any]:
    message: dict[str, Any] = {"protocol": "vth.plugin.v1", "id": 1, "method": method}
    if params:
        message["params"] = params
    return message


def test_the_schema_is_a_valid_json_schema_with_every_method() -> None:
    schema = manifest.load_plugin_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    methods = {c["$ref"].rsplit("/", 1)[1] for c in schema["$defs"]["hostRequest"]["oneOf"]}
    assert methods == {
        "call_hello",
        "call_market_datasets",
        "call_market_history",
        "call_market_subscribe",
        "call_market_unsubscribe",
        "call_ui_setTitle",
        "call_ui_setStatus",
        "call_ui_setQuery",
        "call_system_sample",
        "call_system_subscribe",
        "call_system_unsubscribe",
        "call_usage_summary",
        "call_usage_subscribe",
        "call_usage_unsubscribe",
        "call_broker_accounts",
        "call_broker_snapshot",
        "call_broker_quote",
        "call_broker_subscribe",
        "call_broker_unsubscribe",
    }
    assert "No orders" not in json.dumps(schema)  # nothing in the schema can place an order
    assert not [m for m in schema["$defs"]["hostRequest"]["oneOf"] if "order" in json.dumps(m)]


@pytest.mark.parametrize(
    ("message", "valid"),
    [
        (call("hello"), True),
        (call("market.datasets"), True),
        (call("market.history", dataset="binance_spot_1m", symbols=["BTCUSDT"], limit=5000), True),
        (call("market.history", dataset="d", start="2024-01-01T00:00:00Z"), True),
        (call("market.subscribe", dataset="d", symbols=["BTCUSDT"]), True),
        (call("market.unsubscribe", subscription="s1"), True),
        (call("ui.setTitle", text="Yahoo"), True),
        (call("ui.setStatus", state="running"), True),
        (call("ui.setStatus", state="disconnected", detail="retrying in 5 s"), True),
        (call("ui.setStatus", state="blocked"), False),
        (call("ui.setStatus", state="running", detail="x" * 201), False),
        (call("ui.setStatus"), False),
        (call("ui.setQuery", params={"symbol": "AAA", "range": "1M"}), True),
        (call("ui.setQuery", params={}), True),
        (call("ui.setQuery", params={"bad key": "x"}), False),
        (call("ui.setQuery", params={"a": 1}), False),
        (call("ui.setQuery", params={f"k{i}": "v" for i in range(21)}), False),
        (call("ui.setQuery", params={"a": "x" * 201}), False),
        (call("market.history", dataset="d", limit=5001), False),
        (call("market.history", dataset="d", limit=0), False),
        (call("market.history"), False),
        (call("market.history", dataset="../etc"), False),
        (call("market.history", dataset="d", start="2024-01-01T00:00:00+07:00"), False),
        (call("market.subscribe", dataset="d", symbols=[]), False),
        (call("market.subscribe", dataset="d"), False),
        (call("system.sample"), True),
        (call("system.sample", metrics=["cpu", "memory", "disk", "network", "process"]), True),
        (call("system.sample", metrics=["cpu"]), True),
        (call("system.sample", metrics=[]), False),
        (call("system.sample", metrics=["cpu", "cpu"]), False),
        (call("system.sample", metrics=["gpu"]), False),
        (call("system.sample", metrics="cpu"), False),
        (call("system.sample", interval_ms=1000), False),
        (call("system.subscribe", metrics=["cpu", "memory"]), True),
        (call("system.subscribe", metrics=["process"], interval_ms=1000), True),
        (call("system.subscribe", metrics=["process"], interval_ms=60000), True),
        (call("system.subscribe", metrics=["process"], interval_ms=999), False),
        (call("system.subscribe", metrics=["process"], interval_ms=60001), False),
        (call("system.subscribe", metrics=["process"], interval_ms=2.5), False),
        (call("system.subscribe", metrics=["process"], interval_ms="2000"), False),
        (call("system.subscribe", interval_ms=2000), False),
        (call("system.subscribe"), False),
        (call("system.unsubscribe", subscription="s1"), True),
        (call("system.unsubscribe"), False),
        (call("system.unsubscribe", subscription=1), False),
        (call("usage.summary", group_by="day"), True),
        (call("usage.summary", group_by="model", since="2024-01-01T00:00:00Z"), True),
        (
            call(
                "usage.summary",
                group_by="harness",
                since="2024-01-01T00:00:00Z",
                until="2024-02-01T00:00:00Z",
            ),
            True,
        ),
        (call("usage.summary", group_by="session"), False),
        (call("usage.summary", group_by="day", since="2024-01-01T00:00:00+07:00"), False),
        (call("usage.summary", group_by="day", limit=10), False),
        (call("usage.summary", since="2024-01-01T00:00:00Z"), False),
        (call("usage.summary"), False),
        (call("usage.subscribe", group_by="day"), True),
        (call("usage.subscribe", group_by="model", since="2024-01-01T00:00:00Z"), True),
        (call("usage.subscribe", group_by="model", until="2024-01-01T00:00:00Z"), False),
        (call("usage.subscribe"), False),
        (call("usage.unsubscribe", subscription="u1"), True),
        (call("usage.unsubscribe"), False),
        (call("system.read"), False),
        (call("usage.export", group_by="day"), False),
        (call("orders.submit", symbol="BTCUSDT"), False),
        (call("fetch", url="https://example.com"), False),
        (call("hello", extra=1), False),
        ({**call("hello"), "protocol": "vth.plugin.v2"}, False),
        ({**call("hello"), "id": 0}, False),
        ({**call("hello"), "extra": 1}, False),
    ],
)
def test_a_host_request_is_checked(message: dict[str, Any], valid: bool) -> None:
    assert host_validator("hostRequest").is_valid(message) is valid


def test_host_responses_and_events_are_checked() -> None:
    response = host_validator("hostResponse")
    assert response.is_valid({"protocol": "vth.plugin.v1", "id": 1, "result": None})
    assert response.is_valid(
        {"protocol": "vth.plugin.v1", "id": 1, "error": {"code": "PERMISSION", "message": "no"}}
    )
    assert not response.is_valid({"protocol": "vth.plugin.v1", "id": 1})
    assert not response.is_valid(
        {
            "protocol": "vth.plugin.v1",
            "id": 1,
            "result": 1,
            "error": {"code": "INTERNAL", "message": "x"},
        }
    )
    assert not response.is_valid(
        {"protocol": "vth.plugin.v1", "id": 1, "error": {"code": "BOOM", "message": "x"}}
    )
    assert response.is_valid(
        {"protocol": "vth.plugin.v1", "id": 1, "error": {"code": "UNAVAILABLE", "message": "no"}}
    )

    event = host_validator("hostEvent")
    bar_data = {
        "symbol": "BTCUSDT",
        "interval": "1m",
        "end": "2024-01-01T00:01:00Z",
        "open": 1,
        "high": 2,
        "low": 1,
        "close": 2,
        "volume": 3,
    }
    assert event.is_valid(
        {"protocol": "vth.plugin.v1", "event": "bar", "subscription": "s1", "data": bar_data}
    )
    assert not event.is_valid({"protocol": "vth.plugin.v1", "event": "bar", "data": bar_data})
    assert not event.is_valid(
        {"protocol": "vth.plugin.v1", "event": "bar", "subscription": "s1", "data": {"symbol": "x"}}
    )
    assert event.is_valid({"protocol": "vth.plugin.v1", "event": "theme", "data": "dark"})
    assert not event.is_valid({"protocol": "vth.plugin.v1", "event": "theme", "data": "blue"})
    assert event.is_valid({"protocol": "vth.plugin.v1", "event": "retry"})
    assert not event.is_valid({"protocol": "vth.plugin.v1", "event": "reload"})

    sample = {"at": "2024-01-01T00:00:00Z", "cpu": {"percent": 3.5, "cores": [1.0, 6.0]}}
    assert event.is_valid(
        {"protocol": "vth.plugin.v1", "event": "system", "subscription": "s1", "data": sample}
    )
    assert not event.is_valid({"protocol": "vth.plugin.v1", "event": "system", "data": sample})
    assert not event.is_valid(
        {"protocol": "vth.plugin.v1", "event": "system", "subscription": "s1", "data": {}}
    )
    assert not event.is_valid(
        {"protocol": "vth.plugin.v1", "event": "system", "subscription": "s1", "data": "x"}
    )
    summary = {"rows": [USAGE_ROW], "revision": "r1"}
    assert event.is_valid(
        {"protocol": "vth.plugin.v1", "event": "usage", "subscription": "u1", "data": summary}
    )
    assert not event.is_valid({"protocol": "vth.plugin.v1", "event": "usage", "data": summary})
    assert not event.is_valid(
        {"protocol": "vth.plugin.v1", "event": "usage", "subscription": "u1", "data": {"rows": []}}
    )

    reported = host_validator("pluginEvent")
    assert reported.is_valid({"protocol": "vth.plugin.v1", "event": "alive"})
    assert reported.is_valid({"protocol": "vth.plugin.v1", "event": "violation", "data": "x"})
    assert not reported.is_valid({"protocol": "vth.plugin.v1", "event": "orders"})
    assert not reported.is_valid({"protocol": "vth.plugin.v1", "event": "error", "data": "x" * 501})


USAGE_ROW: dict[str, Any] = {
    "key": "2024-01-01",
    "turns": 3,
    "input_tokens": 1200,
    "output_tokens": 300,
    "cache_tokens": 0,
    "cost_usd": 0.42,
    "cost_known": True,
}
FULL_SAMPLE: dict[str, Any] = {
    "at": "2024-01-01T00:00:00Z",
    "cpu": {"percent": 12.5, "cores": [10.0, 15.0]},
    "memory": {
        "used": 8_000_000_000,
        "total": 16_000_000_000,
        "percent": 50.0,
        "swap_used": 0,
        "swap_total": 2_000_000_000,
    },
    "disk": [{"mount": "/", "fs": "ext4", "used": 100, "total": 200}],
    "network": {"rx_bytes_per_s": 1024.5, "tx_bytes_per_s": 0},
    "process": {"pid": 42, "cpu_percent": 1.5, "rss": 100_000_000, "threads": 12, "uptime_s": 60.2},
}


def test_the_system_sample_and_the_usage_summary_have_the_fields_of_the_plan() -> None:
    sample = host_validator("result_system_sample")
    assert sample.is_valid(FULL_SAMPLE)
    assert sample.is_valid({"at": "2024-01-01T00:00:00Z"})
    assert sample.is_valid({"at": "2024-01-01T00:00:00Z", "disk": []})
    assert not sample.is_valid({k: v for k, v in FULL_SAMPLE.items() if k != "at"})
    assert not sample.is_valid({**FULL_SAMPLE, "at": "2024-01-01T00:00:00+07:00"})
    assert not sample.is_valid({**FULL_SAMPLE, "hostname": "box"})
    assert not sample.is_valid({**FULL_SAMPLE, "network": {"rx_bytes_per_s": 1}})
    assert not sample.is_valid({**FULL_SAMPLE, "network": {**FULL_SAMPLE["network"], "ip": "x"}})
    assert not sample.is_valid(
        {**FULL_SAMPLE, "process": {**FULL_SAMPLE["process"], "cmdline": "x"}}
    )
    assert not sample.is_valid({**FULL_SAMPLE, "disk": [{"mount": "/"}]})
    assert not sample.is_valid({**FULL_SAMPLE, "cpu": {"percent": -1, "cores": []}})
    assert {k for k in FULL_SAMPLE} == {"at", "cpu", "memory", "disk", "network", "process"}

    summary = host_validator("result_usage_summary")
    assert summary.is_valid({"rows": [], "revision": "0"})
    assert summary.is_valid({"rows": [USAGE_ROW], "revision": "r1"})
    unknown = {
        **USAGE_ROW,
        "input_tokens": None,
        "output_tokens": None,
        "cache_tokens": None,
        "cost_usd": None,
        "cost_known": False,
    }
    assert summary.is_valid({"rows": [unknown], "revision": "r1"})
    assert not summary.is_valid({"rows": [USAGE_ROW]})
    assert not summary.is_valid({"rows": [{**USAGE_ROW, "text": "hello"}], "revision": "r"})
    assert not summary.is_valid({"rows": [{**USAGE_ROW, "session": "s1"}], "revision": "r"})
    assert not summary.is_valid({"rows": [{**USAGE_ROW, "cost_known": None}], "revision": "r"})
    assert not summary.is_valid({"rows": [{**USAGE_ROW, "turns": -1}], "revision": "r"})
    assert not summary.is_valid({"rows": [{"key": "x"}], "revision": "r"})
    assert summary.is_valid({"rows": [USAGE_ROW] * 400, "revision": "r"})
    assert not summary.is_valid({"rows": [USAGE_ROW] * 401, "revision": "r"})


def test_the_results_of_the_new_methods_are_the_ones_of_the_plan() -> None:
    assert host_validator("result_system_subscribe").is_valid("s1")
    assert not host_validator("result_system_subscribe").is_valid(1)
    assert host_validator("result_usage_subscribe").is_valid("u1")
    assert host_validator("result_system_unsubscribe").is_valid(None)
    assert host_validator("result_usage_unsubscribe").is_valid(None)
    assert not host_validator("result_usage_unsubscribe").is_valid("x")
    hello = host_validator("result_hello")
    for version in (1, 2):
        assert hello.is_valid(
            {"host_api": version, "theme": "dark", "owner": "o", "name": "a", "version": "1.0.0"}
        )
    assert not hello.is_valid({"host_api": 1, "theme": "dark", "name": "a", "version": "1.0.0"})
    assert not hello.is_valid(
        {"host_api": 9, "theme": "dark", "owner": "o", "name": "a", "version": "1.0.0"}
    )


def test_the_results_have_the_columnar_history_and_the_dataset_rows() -> None:
    history = host_validator("result_market_history")
    columns = {k: [] for k in ("datetime", "symbol", "open", "high", "low", "close", "volume")}
    assert history.is_valid(columns)
    assert not history.is_valid({k: v for k, v in columns.items() if k != "volume"})
    datasets = host_validator("result_market_datasets")
    row = {
        "id": "d",
        "source": "binance",
        "market": "spot-usdt",
        "interval": "1m",
        "symbols": ["A"],
    }
    assert datasets.is_valid([row])
    assert not datasets.is_valid([{**row, "extra": 1}])


# ------------------------------------------------------------ the change API (Spec 41 section 16)

COMMIT = "0123456789abcdef0123456789abcdef01234567"
CONFIRM = "c0nfirm-0123456789abcdef"
REVIEW: dict[str, Any] = {
    "kind": "js",
    "name": "yahoo-chart",
    "from_version": "1.0.0",
    "to_version": "1.1.0",
    "commit": COMMIT,
    "source_url": "https://github.com/example/plugins",
    "manifest": parse_js_manifest(json.dumps(JS_GOOD)).to_dict(),
    "widened": {"permissions": [], "hosts": ["wss://new.example.com"], "credentials": []},
    "yanked": False,
    "runs_code": False,
    "files": 4,
    "size_bytes": 12345,
}
PY_MANIFEST = {
    "kind": "execution",
    "contract_revision": 1,
    "hosts": [],
    "sends": "Nothing.",
    "credentials": [],
}


@pytest.mark.parametrize(
    ("message", "valid"),
    [
        ({"kind": "js", "action": "install", "name": "yahoo-chart"}, True),
        (
            {
                "kind": "python",
                "action": "install",
                "name": "vector-trading-exec",
                "version": "latest",
            },
            True,
        ),
        (
            {
                "kind": "js",
                "action": "update",
                "name": "a",
                "version": "1.2.3",
                "allow_yanked": True,
            },
            True,
        ),
        ({"kind": "js", "action": "use", "name": "a", "version": "1.0.0-rc.1"}, True),
        ({"kind": "python", "action": "remove", "name": "a"}, True),
        ({"kind": "js", "action": "install"}, False),
        ({"kind": "js", "name": "a"}, False),
        ({"action": "install", "name": "a"}, False),
        ({"kind": "ruby", "action": "install", "name": "a"}, False),
        ({"kind": "js", "action": "pin", "name": "a"}, False),
        ({"kind": "js", "action": "install", "name": "../a"}, False),
        ({"kind": "js", "action": "install", "name": "a", "version": "newest"}, False),
        ({"kind": "js", "action": "install", "name": "a", "version": "1.0"}, False),
        ({"kind": "js", "action": "install", "name": "a", "allow_yanked": "yes"}, False),
        ({"kind": "js", "action": "install", "name": "a", "url": "https://x.example/a/b"}, False),
        ({"kind": "js", "action": "install", "name": "a", "path": "../a"}, False),
        ({"kind": "js", "action": "install", "name": "a", "commit": COMMIT}, False),
    ],
)
def test_a_prepare_request_has_no_url_and_no_path(message: dict[str, Any], valid: bool) -> None:
    assert host_validator("changePrepareRequest").is_valid(message) is valid


def test_a_prepare_response_carries_the_review_and_a_confirmation() -> None:
    response = host_validator("changePrepareResponse")
    document = {"confirm_id": CONFIRM, "expires_at": "2024-01-01T00:02:00Z", "review": REVIEW}
    assert response.is_valid(document)
    python_review = {
        **REVIEW,
        "kind": "python",
        "name": "vector-trading-exec",
        "from_version": None,
        "to_version": "0.1.0",
        "manifest": PY_MANIFEST,
        "widened": {"permissions": [], "hosts": [], "credentials": []},
        "runs_code": True,
    }
    assert response.is_valid({**document, "review": python_review})
    assert not response.is_valid(
        {**document, "review": {**python_review, "manifest": {"kind": "x"}}}
    )
    removed = {**REVIEW, "to_version": None, "manifest": None, "commit": None, "source_url": None}
    assert response.is_valid({**document, "review": removed})
    for key in REVIEW:
        assert not response.is_valid(
            {**document, "review": {k: v for k, v in REVIEW.items() if k != key}}
        ), key
    assert not response.is_valid({**document, "review": {**REVIEW, "commit": "main"}})
    assert not response.is_valid({**document, "review": {**REVIEW, "commit": COMMIT[:39]}})
    assert not response.is_valid(
        {**document, "review": {**REVIEW, "source_url": "http://x.example/a/b"}}
    )
    assert not response.is_valid({**document, "review": {**REVIEW, "widened": {"permissions": []}}})
    # CCR-41-40: what is new of a chat harness; a server without it is still valid (above)
    words = {"old": "Nothing.", "new": "Your words."}
    more = {**REVIEW["widened"], "programs": ["demo"], "environment": ["DEMO_HOME"],
            "reads": ["~/.demo/settings.json: model"], "sends": words}  # fmt: skip
    for sends in (words, {**words, "old": None}, None):
        added = {**more, "sends": sends}
        assert response.is_valid({**document, "review": {**REVIEW, "widened": added}})
    for bad in ({"programs": [1]}, {"reads": "x"}, {"sends": "x"}, {"sends": {"new": "x"}},
                {"sends": {**words, "new": None}}, {"other": []}):  # fmt: skip
        assert not response.is_valid(
            {**document, "review": {**REVIEW, "widened": {**more, **bad}}}
        ), bad
    assert not response.is_valid({**document, "review": {**REVIEW, "secret": "x"}})
    assert not response.is_valid({**document, "expires_at": "tomorrow"})
    assert not response.is_valid({"confirm_id": CONFIRM, "review": REVIEW})
    assert not response.is_valid({**document, "confirm_id": "short"})


def test_apply_takes_only_a_confirmation_and_a_job_has_a_state() -> None:
    assert host_validator("changeApplyRequest").is_valid({"confirm_id": CONFIRM})
    assert not host_validator("changeApplyRequest").is_valid({})
    assert not host_validator("changeApplyRequest").is_valid({"confirm_id": CONFIRM, "name": "a"})
    assert not host_validator("changeApplyRequest").is_valid(
        {"confirm_id": CONFIRM, "commit": COMMIT}
    )
    assert host_validator("changeApplyResponse").is_valid({"job_id": "job-12345678"})
    job = host_validator("changeJob")
    assert job.is_valid({"state": "running", "stage": "inspect", "result": None, "error": None})
    assert job.is_valid({"state": "running", "stage": None, "result": None, "error": None})
    assert job.is_valid(
        {"state": "succeeded", "stage": "verify", "result": {"status": "changed"}, "error": None}
    )
    assert job.is_valid(
        {"state": "failed", "stage": "check", "result": None, "error": "check failed"}
    )
    for stage in ("resolve", "inspect", "stage", "check", "install", "verify"):
        assert job.is_valid({"state": "running", "stage": stage, "result": None, "error": None})
    assert not job.is_valid({"state": "running", "stage": "pip", "result": None, "error": None})
    assert not job.is_valid({"state": "done", "stage": None, "result": None, "error": None})
    assert not job.is_valid({"state": "running", "stage": None})


def test_a_pin_and_a_refusal_and_an_audit_line_have_the_fields_of_the_spec() -> None:
    pin = host_validator("changePinRequest")
    assert pin.is_valid({"kind": "js", "name": "a", "version": "1.0.0"})
    assert pin.is_valid({"kind": "python", "name": "a", "version": None})
    assert not pin.is_valid({"kind": "js", "name": "a"})
    assert not pin.is_valid({"kind": "js", "name": "a", "version": "latest"})
    assert host_validator("changePinResponse").is_valid(
        {"kind": "js", "name": "a", "pinned": True, "version": "1.0.0"}
    )
    refusal = host_validator("changeRefusal")
    assert refusal.is_valid({"code": "FORBIDDEN", "reason": "not_local", "message": "no"})
    for code in ("FORBIDDEN", "NOT_FOUND", "INVALID", "RATE_LIMITED", "BUSY", "UNAVAILABLE"):
        assert refusal.is_valid({"code": code, "reason": "x", "message": "m"})
    assert not refusal.is_valid({"code": "BOOM", "reason": "x", "message": "m"})
    assert not refusal.is_valid({"code": "FORBIDDEN", "message": "m"})
    assert not refusal.is_valid({"code": "FORBIDDEN", "reason": "Not Local", "message": "m"})
    line = {
        "time": "2024-01-01T00:00:00Z",
        "step": "apply",
        "action": "install",
        "kind": "python",
        "name": "vector-trading-exec",
        "from": None,
        "to": "0.1.0",
        "commit": COMMIT,
        "source_url": "https://github.com/example/community",
        "origin": "local",
        "session": "0123456789abcdef",
        "result": "changed",
        "reason": None,
    }
    audit = host_validator("auditLine")
    assert audit.is_valid(line)
    assert audit.is_valid({**line, "step": "prepare", "result": "refused", "reason": "not_local"})
    assert not audit.is_valid({**line, "session": "not-a-hash"})
    assert not audit.is_valid({**line, "token": "secret"})
    assert not audit.is_valid({k: v for k, v in line.items() if k != "origin"})


def test_the_catalog_listing_is_the_one_of_the_page() -> None:
    version = {"folder": None, "commit": None, "built_in": None, "installed": False}
    entry = {
        "id": "equitysi/yahoo-chart",
        "owner": "equitysi",
        "tier": "official",
        "name": "yahoo-chart",
        "title": "Yahoo chart",
        "kind": "js",
        "plugin_kind": "page",
        "summary": "Candles from Yahoo.",
        "tags": ["chart"],
        "license": "MIT",
        "support_url": "https://github.com/EquitySI/vth-community/issues",
        "hosts": [],
        "permissions": ["market.read"],
        "cover": {"url": "/api/v1/plugins/assets/github/" + COMMIT + "/a.png", "alt": "A chart"},
        "source": "github",
        "repo_url": "https://github.com/EquitySI/vth-community",
        "folder": None,
        "wheels": [],
        "latest": "1.1.0",
        "versions": [
            {"version": "1.0.0", "yanked": False, **version, "installed": True},
            {"version": "1.1.0", "yanked": False, **version},
        ],
        "installed": True,
        "current": "1.0.0",
        "pinned": False,
        "update_available": True,
    }
    document = {
        "schema": "vt.plugins.catalog.v1",
        "kind": "js",
        "revision": COMMIT,
        "checked_at": "2024-01-01T00:00:00Z",
        "changes": "terminal",
        "reason": None,
        "entries": [entry],
    }
    listing = host_validator("catalogListing")
    assert listing.is_valid(document)
    assert listing.is_valid(
        {**document, "changes": "none", "reason": "the desktop bundle", "entries": []}
    )
    assert listing.is_valid(
        {**document, "entries": [{**entry, "installed": False, "current": None}]}
    )
    assert not listing.is_valid({**document, "changes": "click"})
    assert not listing.is_valid({**document, "kind": "ruby"})
    assert listing.is_valid({**document, "kind": "all"})
    assert "left_out" not in document, "a document of before the field is still a valid one"
    assert listing.is_valid({**document, "left_out": 0, "kind": "harness"})
    assert not listing.is_valid({**document, "left_out": -1})
    assert not listing.is_valid({**document, "left_over": 1}), "the object stays closed"
    harness = {**entry, "kind": "harness", "plugin_kind": "harness"}
    assert listing.is_valid({**document, "left_out": 2, "entries": [harness]})
    assert not listing.is_valid({**document, "entries": [{**entry, "tier": "gold"}]})
    assert not listing.is_valid(
        {
            **document,
            "entries": [{**entry, "cover": {"url": "https://example.com/a.png", "alt": ""}}],
        }
    )
    assert not listing.is_valid({**document, "entries": [{**entry, "update_available": "yes"}]})
    assert not listing.is_valid(
        {**document, "entries": [{k: v for k, v in entry.items() if k != "pinned"}]}
    )
    assert not listing.is_valid({**document, "entries": [{**entry, "commit": COMMIT}]})


HARNESS_MANIFEST = (check.FIXTURES / "_base" / "harness" / "pyproject.toml").read_text()


def test_the_schema_holds_the_manifest_of_a_harness_and_that_of_every_other_package() -> None:
    package = host_validator("packageManifest")
    for form in ("broker", "execution"):
        text = (check.FIXTURES / "_base" / form / "pyproject.toml").read_text()
        written = manifest.parse_package_manifest(text).to_dict()
        assert "harness" not in written and package.is_valid(written), form
    written = manifest.parse_package_manifest(HARNESS_MANIFEST).to_dict()
    package.validate(written)
    bare = manifest.parse_package_manifest(
        HARNESS_MANIFEST.partition("[tool.vth.harness.settings]")[0]
    )
    package.validate(bare.to_dict())
    asked = written["harness"]
    second = {"folder": ".demo-agent", "file": "models.json", "fields": ["models.*.id"]}
    package.validate({**written, "harness": {**asked, "models_file": second}})
    for broken in (
        {**asked, "models_file": {**second, "text": "all of it"}},
        {**asked, "models_file": {**second, "folder": "Documents"}},
        {**asked, "models_file": {**second, "fields": []}},
        {**asked, "shell": True},
        {**asked, "settings": {**asked["settings"], "text": "all of it"}},
        {**asked, "programs": []},
        {**asked, "programs": ["../demo-agent"]},
        {**asked, "environment": ["not a name"]},
        {**asked, "settings": {**asked["settings"], "folder": "Documents"}},
        {**asked, "settings": {**asked["settings"], "file": "id_rsa"}},
        {"programs": asked["programs"]},
    ):
        assert not package.is_valid({**written, "harness": broken}), broken
    assert not package.is_valid({**written, "another": 1}), "the manifest stays closed"
    needed = package.schema["$defs"]["packageManifest"]["required"]
    assert "harness" not in needed


def test_the_answers_of_the_code_about_a_harness_follow_the_schema(
    clicks: Clicks,  # noqa: F811
    shelf: World,  # noqa: F811
    tmp_path: Path,
) -> None:
    """A catalog with a harness and with what this vth does not know, the review of the install,
    and the removal that stops an agent, a schedule, a chat and the default."""
    listing, review = host_validator("catalogListing"), host_validator("changeReview")
    unknown = {"kind": "x", "owner": "kimnt93", "name": "later"}
    demo = json.loads(shelf.raw.index)["entries"]
    harness_kind.publish(shelf, *demo, unknown)
    settings = load_settings({"VT_HOME": str(tmp_path / "vt")})
    for kind, installed in (("harness", False), ("all", False), ("harness", True)):
        if installed:
            versions._install(harness_kind.PACKAGE)
        document = views.catalog_listing(kind)
        listing.validate(document)
        (row,) = document["entries"]
        assert (row["kind"], row["plugin_kind"], row["installed"]) == (
            "harness", "harness", installed,
        )  # fmt: skip
        assert document["left_out"] == 1

    harness_registry.forget()
    harness_kind._names(
        settings, harness_kind.NAME, bot=True, schedule=True, chat=True, default=True
    )
    with clicks.client() as ui:
        pair(ui, clicks.terminal)
        for action in ("update", "remove"):
            answer = post(ui, PREPARE, {**harness_kind.CHANGE, "action": action})
            assert answer.status_code == 200, answer.text
            # The pattern of ``name`` is that of a page; no package has ever matched it.
            review.validate({**answer.json()["review"], "name": "demo"})
    stops = answer.json()["review"]["stops"]
    assert {item["kind"] for item in stops} == {
        "agent", "chat", "default", "harness", "schedule",
    }  # fmt: skip


def test_spec_41_section_16_names_the_routes_the_refusals_and_the_guard() -> None:
    section = SPEC.split("## 16. ", 1)[1]
    for text in (
        "vt.plugins.change.prepare.v1",
        "/api/v1/plugins/catalog",
        "/api/v1/plugins/changes/prepare",
        "/api/v1/plugins/changes/apply",
        "/api/v1/plugins/changes/jobs/{job_id}",
        "/api/v1/plugins/pin",
        "audit.jsonl",
        "X-Requested-By: vth-ui",
        "Sec-Fetch-Site",
        "confirm_id",
        "120 seconds",
        "FORBIDDEN",
        'extra["origin"]',
        "allow_yanked",
    ):
        assert text in section, text
    schema = manifest.load_plugin_schema()
    for reason in (
        "not_local",
        "not_ui_session",
        "bad_origin",
        "bad_fetch_site",
        "missing_requested_by",
        "bad_content_type",
        "confirm_unknown",
        "confirm_expired",
        "confirm_used",
        "confirm_other_session",
        "commit_moved",
        "yanked_not_allowed",
    ):
        assert f"`{reason}`" in section, reason
    for definition in (
        "changePrepareRequest",
        "changePrepareResponse",
        "changeApplyRequest",
        "changeJob",
        "changePinRequest",
        "changeRefusal",
        "catalogListing",
        "auditLine",
    ):
        assert definition in schema["$defs"]
        assert f"`{definition}`" in section, definition
    # no free URL and no path can reach the change API
    props = schema["$defs"]["changePrepareRequest"]["properties"]
    assert set(props) == {"kind", "action", "name", "version", "allow_yanked"}
    assert schema["$defs"]["changePrepareRequest"]["additionalProperties"] is False


# ----------------------------------------------------------------------- the conformance


def test_a_source_with_its_own_http_client_conforms() -> None:
    check_source(FakeVendor)
    wanted = DownloadRequest("vendor", "spot-usdt", ["BTCUSDT"], "1d", day(0), day(2), None)
    check_source(FakeVendor, http=Answers().http(), request=wanted)


def test_every_built_in_source_passes_the_static_checks() -> None:
    for cls in SOURCES.values():
        check_source(cls)


def broken_source(**attrs: Any) -> type[Source]:
    return type("Broken", (FakeSource,), attrs)


def problems_of(call: Any, *args: Any, **kwargs: Any) -> str:
    with pytest.raises(ExtensionCheckError) as raised:
        call(*args, **kwargs)
    return "\n".join(raised.value.problems)


def test_a_source_that_breaks_the_contract_lists_every_problem() -> None:
    text = problems_of(
        check_source,
        broken_source(
            id="Bad_Id",
            name="",
            contract_revision=7,
            markets=(
                Market("spot", "Spot", "bond", "USD", "Nowhere/Land", ("7y",), close="25:00"),
                Market("spot", "Spot", "crypto", "USD", "UTC", ("1d",)),
            ),
            notes="not a tuple",
        ),
    )
    for expected in (
        "id 'Bad_Id'",
        "name is empty",
        "contract_revision 7",
        "markets repeats an id",
        "kind 'bond'",
        "not an IANA zone",
        "close '25:00'",
        "interval '7y'",
        "notes must be a tuple",
    ):
        assert expected in text


@pytest.mark.parametrize("modes", [("realtime",), (), ("offline", "live"), ["offline"], "offline"])
def test_the_modes_of_a_source_class_are_checked(modes: Any) -> None:
    assert "modes" in problems_of(check_source, broken_source(modes=modes))


def test_a_pushed_source_names_the_realtime_mode() -> None:
    text = problems_of(
        check_source,
        broken_source(modes=("offline",), streams=True, stream=lambda self, *a: iter(())),
    )
    assert "modes does not name realtime" in text


def _paced(answer: Any) -> Source:
    def poll_seconds(self: Source, interval: str) -> Any:
        return answer(interval) if callable(answer) else answer

    return broken_source(poll_seconds=poll_seconds)(Http())


@pytest.mark.parametrize(
    ("answer", "wait"),
    [
        (None, 300.0),  # a quarter of a day, kept within five minutes
        (20, 20.0),
        (1, sources_base.POLL_MIN_SECONDS),
        (0, sources_base.POLL_MIN_SECONDS),
        (9000, sources_base.POLL_MAX_SECONDS),
        (float("nan"), 300.0),
        (float("inf"), 300.0),
    ],
)
def test_a_feed_polls_at_the_declared_pace_within_the_bounds(answer: Any, wait: float) -> None:
    assert sources_base.poll_wait(_paced(answer), "1d") == wait


def test_a_source_that_declares_no_pace_is_polled_four_times_a_bar() -> None:
    assert [sources_base.poll_wait(_paced(None), i) for i in ("1m", "5m", "60m")] == [15, 75, 300]


BOTH = ("offline", "realtime")


@pytest.mark.parametrize("answer", [None, 5, 301, float("nan"), float("inf"), "60", True, [60]])
def test_a_polled_dataset_without_an_interval_breaks_con_poll(answer: Any) -> None:
    (problem,) = poll_problems(_paced(answer), BOTH)
    assert "poll_seconds('1d')" in problem and "15 to 300" in problem


def test_con_poll_asks_only_a_declared_realtime_package_that_is_polled() -> None:
    assert poll_problems(_paced(60), BOTH) == []
    assert poll_problems(_paced(None), None) == []  # a package released before the field
    assert poll_problems(broken_source(streams=True)(Http()), BOTH) == []  # pushed
    assert poll_problems(broken_source(modes=("offline",))(Http()), ("offline",)) == []


def test_con_poll_refuses_a_manifest_and_a_class_that_differ() -> None:
    (problem,) = poll_problems(_paced(60), ("offline",))
    assert "name the same modes in both" in problem


def test_con_poll_names_a_pace_that_raises() -> None:
    def broken(interval: str) -> float:
        raise KeyError(interval)

    (problem,) = poll_problems(_paced(broken), BOTH)
    assert "raised KeyError" in problem


def test_a_source_must_implement_plan_fetch_and_stream() -> None:
    class Bare(Source):
        id = "bare"
        name = "Bare"
        description = "d"
        markets = (Market("m", "M", "any", "USD", "UTC", ("1d",)),)
        streams = True

    text = problems_of(check_source, Bare)
    assert "plan is not implemented" in text
    assert "fetch is not implemented" in text
    assert "streams is True but stream is not implemented" in text
    assert "not a subclass of Source" in problems_of(check_source, dict)


def test_a_source_that_changes_the_signature_of_load_is_refused() -> None:
    class Odd(FakeSource):
        def load(self, request: DownloadRequest) -> pl.DataFrame:  # type: ignore[override]
            return pl.DataFrame()

    assert "signature load(self, request, cancel)" in problems_of(check_source, Odd)


def test_load_output_is_checked_when_the_package_gives_a_transport() -> None:
    wanted = request(["AAA"])
    source_with = lambda frame: type(  # noqa: E731
        "Own", (FakeSource,), {"load": lambda self, request, cancel=None: frame}
    )
    ok = sources_base.bars_frame([("AAA", bar(day(1)))])
    check_source(source_with(ok), http=Http(), request=wanted)
    cases = {
        "not a polars DataFrame": [1, 2],
        "no rows": ok.clear(),
        "the columns": ok.drop("volume"),
        "repeated (symbol, datetime)": pl.concat([ok, ok]),
        "did not sort": sources_base.bars_frame(
            [("AAA", bar(day(2))), ("AAA", bar(day(1)))]
        ).reverse(),
        "non-positive price": ok.with_columns(low=pl.lit(-1.0)),
        "does not contain open and close": ok.with_columns(high=pl.lit(1.0)),
        "negative volume": ok.with_columns(volume=pl.lit(-1.0)),
    }
    for message, frame in cases.items():
        assert message in problems_of(check_source, source_with(frame), http=Http(), request=wanted)


def test_a_source_whose_plan_returns_the_wrong_type_is_refused() -> None:
    class BadPlan(FakeSource):
        def plan(self, request: DownloadRequest) -> list[Chunk]:
            return [Chunk("A", day(2), day(1))]

    assert "start >= end" in problems_of(check_source, BadPlan)

    class Crash(FakeSource):
        def plan(self, request: DownloadRequest) -> list[Chunk]:
            raise KeyError("x")

    assert "plan raised KeyError" in problems_of(check_source, Crash)


def test_the_check_never_reaches_a_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(self: Any, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("a socket was opened")

    monkeypatch.setattr("socket.socket.connect", refuse)

    class Reaching(FakeSource):
        def plan(self, request: DownloadRequest) -> list[Chunk]:
            self.http.get_json("https://api.example.com/symbols")
            return []

    check_source(Reaching)  # the refusing transport answers; the DataError is accepted offline


ICEBERG = '''
"""An iceberg algorithm: it shows a small part of the parent at a time."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from vector_trading.services.execution.models import Finish, PriceRule, Slice


class IcebergAlgo:
    name = "iceberg"
    version = "0.1.0"
    options_schema = {"visible": "decimal"}
    contract_revision = 1
    plan_with_history = None

    def validate(self, parent: Any, constraints: Any) -> None:
        return None

    def plan(self, parent: Any, constraints: Any) -> tuple[Slice, ...]:
        return (Slice(0, parent.window.start, parent.qty, PriceRule.MARKET, None),)

    def decide(self, snapshot: Any, state: Any) -> Finish:
        return Finish("plan-complete") if Decimal("0") < state.remaining_qty else Finish("done")
'''


def load_module(tmp_path: Path, name: str, source: str) -> Any:
    folder = tmp_path / name
    folder.mkdir()
    (folder / f"{name}.py").write_text(textwrap.dedent(source), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, folder / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_an_iceberg_algorithm_conforms(tmp_path: Path) -> None:
    module = load_module(tmp_path, "iceberg_pkg", ICEBERG)
    check_algo(module.IcebergAlgo)
    check_algo(module.IcebergAlgo())


def test_a_builtin_algorithm_name_is_reserved(tmp_path: Path) -> None:
    module = load_module(tmp_path, "twap_pkg", ICEBERG.replace('"iceberg"', '"twap"'))
    assert "built-in name" in problems_of(check_algo, module.IcebergAlgo)


@pytest.mark.parametrize("name", ["best-bid-ask", "limit", "market", "twap", "vwap"])
def test_a_built_in_name_passes_only_for_its_official_package(tmp_path: Path, name: str) -> None:
    """``market`` and ``limit`` are nobody's; the checker reads the same table as the core."""
    slug = name.replace("-", "_")
    module = load_module(tmp_path, f"{slug}_pkg", ICEBERG.replace('"iceberg"', f'"{name}"'))
    algo = module.IcebergAlgo
    for owner, folder in (("someone", slug), ("equitysi", "other"), ("equitysi_x", slug)):
        algo.__module__ = f"vth.community_{owner}.{folder}"
        assert "built-in name" in problems_of(partial(check_algo, lint=False), algo)
    algo.__module__ = f"vth.community_equitysi.{slug}.algo"
    if name in ("limit", "market"):
        assert "reserved for the core" in problems_of(partial(check_algo, lint=False), algo)
    else:
        check_algo(algo, lint=False)


def test_needs_touch_is_checked(tmp_path: Path) -> None:
    for index, value in enumerate(("True", "False")):
        source = ICEBERG.replace("    plan_with", f"    needs_touch = {value}\n    plan_with")
        check_algo(load_module(tmp_path, f"touch{index}_pkg", source).IcebergAlgo)
    source = ICEBERG.replace("    plan_with", "    needs_touch = 1\n    plan_with")
    module = load_module(tmp_path, "touch_pkg", source)
    assert "needs_touch" in problems_of(check_algo, module.IcebergAlgo)


def test_an_algorithm_that_breaks_the_seam_is_refused(tmp_path: Path) -> None:
    revision = load_module(tmp_path, "rev_pkg", ICEBERG.replace("revision = 1", "revision = 99"))
    assert "contract_revision 99" in problems_of(check_algo, revision.IcebergAlgo)
    clock = load_module(
        tmp_path, "clock_pkg", ICEBERG.replace("from decimal", "import time\nfrom decimal")
    )
    assert "lint_algo" in problems_of(check_algo, clock.IcebergAlgo)
    check_algo(clock.IcebergAlgo, lint=False)  # the lint is the only finding
    no_method = load_module(tmp_path, "nm_pkg", ICEBERG.replace("def decide", "def pick"))
    assert "decide" in problems_of(check_algo, no_method.IcebergAlgo)
    assert "creating it with no arguments failed" in problems_of(
        check_algo, type("A", (), {"__init__": lambda self, x: None})
    )


def test_the_fake_connector_conforms() -> None:
    check_connector(FakeConnector)
    for cls in registry.discover().values():
        if cls.__module__.startswith("vector_trading.connectors.fake"):
            check_connector(cls)


def test_a_connector_that_breaks_the_contract_is_refused() -> None:
    class NoHosts(FakeConnector):
        hosts = {}  # noqa: RUF012

    assert "hosts declares no host" in problems_of(check_connector, NoHosts)

    class Upper(FakeConnector):
        hosts = {env: ("API.Venue.COM",) for env in FakeConnector.hosts}  # noqa: RUF012

    assert "lower-case host names" in problems_of(check_connector, Upper)

    class Future(FakeConnector):
        contract_revision = 99

    assert "contract_revision 99" in problems_of(check_connector, Future)

    class Sync(FakeConnector):
        def submit(self, order: Any) -> Any:  # type: ignore[override]
            return None

    assert "submit must be an async function" in problems_of(check_connector, Sync)
    assert "not a subclass of Connector" in problems_of(check_connector, int)


# --------------------------------------------------------------------- Spec 41 stays true


def table_names(section: str) -> list[str]:
    """The backticked first column of the table that follows ``section`` in Spec 41."""
    body = SPEC.split(section, 1)[1].split("\n\n", 2)[1]
    return re.findall(r"^\| `([a-z_.]+)`", body, flags=re.MULTILINE)


def test_spec_41_names_every_method_of_the_host_api() -> None:
    schema = manifest.load_plugin_schema()
    wire = [
        schema["$defs"][c["$ref"].rsplit("/", 1)[1]]["properties"]["method"]["const"]
        for c in schema["$defs"]["hostRequest"]["oneOf"]
    ]
    assert len(wire) == 19
    api = SPEC.split("### 8.4 Host API 1", 1)[1].split("## 9. ", 1)[0]
    for method in wire:
        assert f"vth.{method}(" in api, method
    assert not [m for m in wire if "order" in m or "token" in m or "file" in m]
    assert not [m for m in wire if "account" in m and not m.startswith("broker.")]
    for method in ("system.sample", "usage.summary", "system.subscribe", "usage.subscribe"):
        assert method in wire


def test_spec_41_fixes_the_list_fields_of_the_code() -> None:
    for fields in (
        contracts.PLUGINS_LIST_FIELDS,
        contracts.PLUGINS_LIST_ITEM_FIELDS,
        contracts.PLUGINS_CHANGE_FIELDS,
        contracts.JS_LIST_ITEM_FIELDS,
    ):
        for field in fields:
            assert f"`{field}`" in SPEC, field
    for kind in contracts.PLUGINS_LIST_ITEM_KINDS:
        assert f"`{kind}`" in SPEC
    for group in (SOURCE_GROUP, EXECUTION_GROUP, CONNECTOR_GROUP):
        assert group in SPEC


def test_the_spec_folder_rule_is_the_code_rule() -> None:
    assert contracts.FOLDER_PATTERN in SPEC
    assert re.fullmatch(contracts.FOLDER_PATTERN, "data/binance")
    assert re.fullmatch(contracts.FOLDER_PATTERN, "broker/connectors")
    for bad in ("data/", "data/-x", "data/a/b", "other/x", "data/A", "../data/x"):
        assert not re.fullmatch(contracts.FOLDER_PATTERN, bad)
    assert contracts.FOLDER_OF_KIND == {
        "source": "data",
        "dataset": "data",
        "execution": "execution",
        "connector": "broker",
    }
    for good in ("connector/kimnt93/okx-live/1.2.0", "dataset/kimnt93/x"):
        assert re.fullmatch(contracts.KIND_FOLDER_PATTERN, good), good
    for bad in (
        "broker/kimnt93/okx/1.0.0",
        "page/kimnt93/x/1.0.0",
        "page/kimnt93/x",
        "dataset/kimnt93",
        "dataset/kimnt93/x/",
        "dataset/k/x/1.0",
    ):
        assert not re.fullmatch(contracts.KIND_FOLDER_PATTERN, bad), bad


# ------------------------------------------------------------------ names loaded on first use


#: The names ``contracts`` reads from the execution engine and the dataset format on first use.
LAZY_NAMES = (
    "DATASET_SCHEMA",
    "EXECUTION_CONTRACT_REVISION",
    "EXEC_CONTRACT_REVISION",
    "ExecutionAlgo",
    "Decision",
    "Finish",
    "ParentOrder",
    "ParentState",
    "Refuse",
    "Send",
    "Slice",
    "Snapshot",
    "Wait",
)

_FIRST_USE_PROBE = """
import json, sys
import vector_trading.extensions.contracts as contracts
watch = ["polars", "vector_trading.services.execution.models",
         "vector_trading.services.execution.runtime", "vector_trading.services.execution.algos"]
before = sorted(n for n in dir(contracts) if not n.startswith("_"))
loaded = [m for m in watch if m in sys.modules]
names = {}
exec("from vector_trading.extensions.contracts import *", names)
after = sorted(n for n in dir(contracts) if not n.startswith("_"))
star = sorted(n for n in names if not n.startswith("__"))
import vector_trading.services.execution.models
runtime = "vector_trading.services.execution.runtime" in sys.modules
print(json.dumps({"before": before, "after": after, "loaded": loaded, "star": star,
                  "all": sorted(contracts.__all__), "runtime": runtime}))
"""


def test_contracts_loads_the_engine_and_polars_only_when_a_name_is_used(tmp_path: Path) -> None:
    """Importing ``contracts`` loads neither polars nor the execution engine; ``dir()`` lists the
    same names before and after every name is used, and ``import *`` gives all of ``__all__``.
    Importing ``execution.models`` does not run ``runtime``."""
    done = subprocess.run(
        [sys.executable, "-c", _FIRST_USE_PROBE],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**os.environ, "HOME": str(tmp_path), "VT_HOME": str(tmp_path)},
        check=False,
    )
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert report["loaded"] == []
    assert report["before"] == report["after"]
    assert set(LAZY_NAMES) <= set(report["before"])
    assert set(report["all"]) <= set(report["before"])
    assert report["star"] == report["all"]
    assert report["runtime"] is False


@pytest.mark.parametrize("name", LAZY_NAMES)
def test_each_name_loaded_on_first_use_is_its_modules_own(name: str) -> None:
    from vector_trading.services.execution import models
    from vector_trading.services.execution.algos import base as algos_base

    owner = {
        "DATASET_SCHEMA": (sources_base, "DATASET_SCHEMA"),
        "EXECUTION_CONTRACT_REVISION": (algos_base, "EXEC_CONTRACT_REVISION"),
        "EXEC_CONTRACT_REVISION": (algos_base, "EXEC_CONTRACT_REVISION"),
        "ExecutionAlgo": (algos_base, "ExecutionAlgo"),
    }.get(name, (models, name))
    assert getattr(contracts, name) is getattr(*owner)
    assert name in dir(contracts)


def test_the_dataset_schema_is_built_once_with_its_types() -> None:
    schema = sources_base.dataset_schema()
    assert sources_base.dataset_schema() is schema
    assert contracts.DATASET_SCHEMA is schema
    assert schema == {
        "datetime": pl.Datetime("ns", "UTC"),
        "symbol": pl.String,
        "open": pl.Float64,
        "high": pl.Float64,
        "low": pl.Float64,
        "close": pl.Float64,
        "volume": pl.Float64,
    }
    assert contracts.supported_revisions("execution") == (1, 2)
    with pytest.raises(AttributeError):
        contracts.NO_SUCH_NAME  # noqa: B018 - the lookup is the test


def test_the_execution_package_names_are_those_of_their_modules() -> None:
    from vector_trading.services import execution

    for name in execution.__all__:
        value = getattr(execution, name)
        module = importlib.import_module(f"vector_trading.{execution._LAZY[name]}")
        assert value is getattr(module, name), name
        assert name in dir(execution)
    assert set(execution.__all__) == set(execution._LAZY)
