"""The extension contracts of Spec 41: types, manifests, the host API schema, ``Source.load``,
``append_bars`` and the conformance functions."""

from __future__ import annotations

import dataclasses
import importlib
import json
import re
import textwrap
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import jsonschema
import polars as pl
import pytest

from vector_trading import _core
from vector_trading.connectors import registry
from vector_trading.connectors.fake import FakeConnector
from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import contracts, manifest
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
from vector_trading.services.execution import plugins as execution_plugins
from vector_trading.services.settings import Settings, load_settings
from vector_trading.services.sources import SOURCES
from vector_trading.services.sources import base as sources_base
from vector_trading.services.sources.binance import BinanceSource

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
    assert set(GROUP_OF_KIND) == set(KINDS) == {"source", "execution", "connector"}


def test_the_revisions_are_the_ones_core_enforces() -> None:
    from vector_trading.connectors.base import CONTRACT_REVISION, MIN_CONTRACT_REVISION
    from vector_trading.services.execution.algos.base import EXEC_CONTRACT_REVISION

    assert contracts.supported_revisions("connector") == (MIN_CONTRACT_REVISION, CONTRACT_REVISION)
    assert contracts.supported_revisions("execution") == (EXEC_CONTRACT_REVISION,) * 2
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
        "kind": "source",
        "contract_revision": 1,
        "hosts": ["api.example.com", "data.example.com:8443"],
        "sends": "The symbol list, to api.example.com.",
        "credentials": ["API_KEY"],
    }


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
    (variant(host_api=2), False),
    (variant(host_api="1"), False),
    (variant(host_api=...), False),
    (variant(permissions=["market.write"]), False),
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

    reported = host_validator("pluginEvent")
    assert reported.is_valid({"protocol": "vth.plugin.v1", "event": "alive"})
    assert reported.is_valid({"protocol": "vth.plugin.v1", "event": "violation", "data": "x"})
    assert not reported.is_valid({"protocol": "vth.plugin.v1", "event": "orders"})
    assert not reported.is_valid({"protocol": "vth.plugin.v1", "event": "error", "data": "x" * 501})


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


# ----------------------------------------------------------------------- the conformance


def klines(request: httpx.Request) -> httpx.Response:
    rows = [
        [int(day(n).timestamp() * 1000), "10", "12", "9", "11", "100", 0, 0, 0, 0, 0, 0]
        for n in (0, 1)
    ]
    return httpx.Response(200, json=rows)


def test_the_built_in_binance_source_conforms() -> None:
    check_source(BinanceSource)
    http = Http(transport=httpx.MockTransport(klines))
    wanted = DownloadRequest("binance", "spot-usdt", ["BTCUSDT"], "1d", day(0), day(2), None)
    check_source(BinanceSource, http=http, request=wanted)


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
        "execution": "execution",
        "connector": "broker",
    }
