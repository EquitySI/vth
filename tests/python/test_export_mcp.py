"""Spec 38 section 7: the MCP messages and the seven read-only tools of the export.

``handle`` is called directly with fake sources, then once on a temporary home whose stores the
real writers filled and whose connector fails on any venue call.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from vector_trading.connectors import registry
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import (
    Environment,
    OrderRequest,
    OrderType,
    Side,
    TimeInForce,
)
from vector_trading.connectors.service import ConnectorService, OrderAudit
from vector_trading.services import paper
from vector_trading.services.execution import ExecutionRuntime, ParentOrder, PriceRule, Slice
from vector_trading.services.execution.journal import ExecJournal, journal_path, plan_document
from vector_trading.services.execution.models import Window
from vector_trading.services.export import TOPICS, Feed
from vector_trading.services.export.events import Change
from vector_trading.services.export.mcp import (
    INSTRUCTIONS,
    SUPPORTED,
    handle,
)
from vector_trading.services.export.sources import default_sources
from vector_trading.services.export_keys import ExportKey
from vector_trading.services.settings import load_settings
from vector_trading.services.store import Store

VERSION = "9.9.9"
MODERN = "2026-07-28"
AT = "2026-11-29T12:00:00Z"
BOOT = "b0b0b0"
CANARY = "sk-live-CANARY-0123456789-FAKE"
T0 = datetime(2026, 11, 27, 9, 0, tzinfo=UTC)
SEVEN = [
    "list_topics",
    "recent_events",
    "list_orders",
    "list_accounts",
    "list_executions",
    "paper_status",
    "list_runs",
]
READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}
SERVER_INFO = {"name": "vector-trading", "version": VERSION}
META_OUT = {"io.modelcontextprotocol/serverInfo": SERVER_INFO}


def _key(topics: tuple[str, ...] = tuple(TOPICS)) -> ExportKey:
    return ExportKey(
        id="k1",
        name="test",
        hint="vtk_abcd",
        topics=topics,
        origins=(),
        created_at=AT,
        expires_at=None,
        revoked=False,
        revoked_at=None,
        last_used_at=None,
        last_ip=None,
        last_origin=None,
        last_user_agent=None,
        last_route=None,
        use_count=0,
    )


class FakeSource:
    """A source with fixed recent rows that records how it was asked."""

    def __init__(self, topic: str, rows: list[Change]) -> None:
        self.topic = topic
        self.interval_s = 0.0
        self.rows = rows
        self.asked: list[tuple[int, str | None]] = []

    def poll(self, now: datetime) -> list[Change]:
        return []

    def recent(self, limit: int, account: str | None) -> list[Change]:
        self.asked.append((limit, account))
        return self.rows[-limit:]

    def snapshot(self) -> list[Change]:
        return []


ORDER: Change = (
    "order.submit",
    AT,
    {"account": "fake:main", "client_order_id": "c-1", "symbol": "BTCUSDT", "ok": True},
)
EXEC_A: Change = ("exec.plan", AT, {"account": "fake:main", "parent_id": "p-1", "attempt": 1})
EXEC_B: Change = ("exec.run_done", AT, {"account": "fake:main", "parent_id": "p-2", "attempt": 1})
ACCOUNT: Change = ("account.snapshot", AT, {"account": "fake:main", "halted": False})
PAPER: list[Change] = [
    ("paper.session", AT, {"id": "s-1", "alpha": "momo"}),
    ("paper.fill", AT, {"fill_id": "f-1", "qty": 0.01}),
    ("paper.fill", AT, {"fill_id": "f-2", "qty": 0.02}),
    ("paper.equity", AT, {"equity": 1000.0}),
    ("paper.control", AT, {"state": "running"}),
]
RUN: Change = ("run.created", AT, {"id": "r-1", "alpha": "momo", "state": "done"})


@pytest.fixture
def feed() -> Feed:
    sources = [
        FakeSource("orders", [ORDER]),
        FakeSource("executions", [EXEC_A, EXEC_B]),
        FakeSource("accounts", [ACCOUNT]),
        FakeSource("paper", PAPER),
        FakeSource("runs", [RUN]),
    ]
    return Feed(sources, boot=BOOT)


def _source(feed: Feed, topic: str) -> FakeSource:
    found = next(source for source in feed.sources if source.topic == topic)
    assert isinstance(found, FakeSource)
    return found


def _modern_headers(method: str, name: str | None = None) -> dict[str, str]:
    headers = {"mcp-protocol-version": MODERN, "mcp-method": method}
    if name is not None:
        headers["mcp-name"] = name
    return headers


def _modern_body(method: str, params: dict[str, Any] | None = None, rid: Any = 1) -> Any:
    meta = {
        "io.modelcontextprotocol/protocolVersion": MODERN,
        "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "1"},
        "io.modelcontextprotocol/clientCapabilities": {},
    }
    return {
        "jsonrpc": "2.0",
        "id": rid,
        "method": method,
        "params": {**(params or {}), "_meta": meta},
    }


def _modern(feed: Feed, method: str, params: dict[str, Any] | None = None, key: Any = None) -> Any:
    name = (params or {}).get("name") if method == "tools/call" else None
    return handle(
        _modern_body(method, params),
        _modern_headers(method, name),
        key or _key(),
        feed,
        VERSION,
    )


def _legacy(
    feed: Feed,
    method: str,
    params: dict[str, Any] | None = None,
    version: str | None = "2025-11-25",
    key: Any = None,
) -> Any:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": 7, "method": method}
    if params is not None:
        body["params"] = params
    headers = {} if version is None else {"mcp-protocol-version": version}
    return handle(body, headers, key or _key(), feed, VERSION)


def _call(feed: Feed, name: str, arguments: dict[str, Any] | None = None, key: Any = None) -> Any:
    params: dict[str, Any] = {"name": name}
    if arguments is not None:
        params["arguments"] = arguments
    status, body = _modern(feed, "tools/call", params, key)
    assert status == 200, body
    return body["result"]


def _structured(feed: Feed, name: str, arguments: dict[str, Any] | None = None) -> Any:
    result = _call(feed, name, arguments)
    assert result["isError"] is False, result
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
    return result["structuredContent"]


# ---------------------------------------------------------------- golden pairs, modern era


def test_modern_discover_golden(feed: Feed) -> None:
    assert _modern(feed, "server/discover") == (
        200,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "resultType": "complete",
                "supportedVersions": list(SUPPORTED),
                "capabilities": {"tools": {"listChanged": False}},
                "instructions": INSTRUCTIONS,
                "ttlMs": 0,
                "cacheScope": "private",
                "_meta": META_OUT,
            },
        },
    )


def test_modern_tools_list_golden(feed: Feed) -> None:
    status, body = _modern(feed, "tools/list")
    assert status == 200
    result = body["result"]
    assert set(result) == {"resultType", "tools", "ttlMs", "cacheScope", "_meta"}
    assert result["resultType"] == "complete"
    assert result["_meta"] == META_OUT
    assert result["tools"][2] == {
        "name": "list_orders",
        "description": (
            "Recent order submissions and cancels, of one account (connector:account) or all."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "account": {"type": "string", "maxLength": 128},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
            },
            "additionalProperties": False,
        },
        "annotations": READ_ONLY,
    }


def test_modern_tools_call_golden(feed: Feed) -> None:
    status, body = _modern(feed, "tools/call", {"name": "list_runs", "arguments": {}})
    payload = {"runs": [RUN[2]]}
    assert (status, body) == (
        200,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "resultType": "complete",
                "content": [{"type": "text", "text": json.dumps(payload, separators=(",", ":"))}],
                "structuredContent": payload,
                "isError": False,
                "_meta": META_OUT,
            },
        },
    )


def test_modern_mcp_name_in_base64_matches(feed: Feed) -> None:
    body = _modern_body("tools/call", {"name": "list_runs"})
    headers = _modern_headers("tools/call", "=?base64?bGlzdF9ydW5z?=")
    status, answer = handle(body, headers, _key(), feed, VERSION)
    assert status == 200 and answer is not None
    assert answer["result"]["isError"] is False


# ---------------------------------------------------------------- golden pairs, legacy era


@pytest.mark.parametrize(
    ("asked", "answered"),
    [
        ("2025-11-25", "2025-11-25"),
        ("2025-06-18", "2025-06-18"),
        ("2025-03-26", "2025-03-26"),
        ("2024-11-05", "2025-11-25"),
        (MODERN, "2025-11-25"),
        (None, "2025-11-25"),
    ],
)
def test_legacy_initialize_golden(feed: Feed, asked: str | None, answered: str) -> None:
    params = {"protocolVersion": asked, "capabilities": {}, "clientInfo": {"name": "c"}}
    assert _legacy(feed, "initialize", params, version=None) == (
        200,
        {
            "jsonrpc": "2.0",
            "id": 7,
            "result": {
                "protocolVersion": answered,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": SERVER_INFO,
                "instructions": INSTRUCTIONS,
            },
        },
    )


def test_legacy_ping_and_notifications(feed: Feed) -> None:
    assert _legacy(feed, "ping") == (200, {"jsonrpc": "2.0", "id": 7, "result": {}})
    note = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert handle(note, {}, _key(), feed, VERSION) == (202, None)
    cancelled = {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"id": 1}}
    assert handle(cancelled, _modern_headers("notifications/cancelled"), _key(), feed, VERSION) == (
        202,
        None,
    )


def test_legacy_tools_list_and_call_golden(feed: Feed) -> None:
    status, body = _legacy(feed, "tools/list", {})
    assert status == 200
    assert set(body["result"]) == {"tools"}
    assert [tool["name"] for tool in body["result"]["tools"]] == SEVEN
    status, body = _legacy(feed, "tools/call", {"name": "list_runs", "arguments": {"limit": 5}})
    payload = {"runs": [RUN[2]]}
    assert (status, body) == (
        200,
        {
            "jsonrpc": "2.0",
            "id": 7,
            "result": {
                "content": [{"type": "text", "text": json.dumps(payload, separators=(",", ":"))}],
                "structuredContent": payload,
                "isError": False,
            },
        },
    )


def test_legacy_without_header_is_read_as_2025_03_26(feed: Feed) -> None:
    status, body = _legacy(feed, "tools/list", None, version=None)
    assert status == 200 and len(body["result"]["tools"]) == 7


def test_a_session_id_is_ignored_and_none_is_minted(feed: Feed) -> None:
    headers = {"mcp-protocol-version": "2025-11-25", "mcp-session-id": "anything"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    status, answer = handle(body, headers, _key(), feed, VERSION)
    assert status == 200 and answer == {"jsonrpc": "2.0", "id": 1, "result": {}}


# ---------------------------------------------------------------------------------- errors


def _code(answer: Any) -> int:
    code: int = answer["error"]["code"]
    return code


@pytest.mark.parametrize(
    "headers",
    [
        {"mcp-protocol-version": MODERN},
        {"mcp-protocol-version": MODERN, "mcp-method": "tools/call"},
        {"mcp-method": "tools/list"},
        {"mcp-protocol-version": "2025-11-25", "mcp-method": "tools/list"},
        {"mcp-protocol-version": MODERN, "mcp-method": "tools/list, tools/list"},
    ],
)
def test_header_mismatch_is_32020(feed: Feed, headers: dict[str, str]) -> None:
    status, answer = handle(_modern_body("tools/list"), headers, _key(), feed, VERSION)
    assert status == 400 and _code(answer) == -32020


@pytest.mark.parametrize(
    "sent", ["list_orders", None, "=?base64?!!?=", "=?base64?bGlzdF9vcmRlcnM=?="]
)
def test_mcp_name_mismatch_is_32020(feed: Feed, sent: str | None) -> None:
    body = _modern_body("tools/call", {"name": "list_runs"})
    headers = _modern_headers("tools/call", sent)
    status, answer = handle(body, headers, _key(), feed, VERSION)
    assert status == 400 and _code(answer) == -32020


def test_meta_without_header_is_a_mismatch(feed: Feed) -> None:
    status, answer = handle(
        _modern_body("tools/list"), {"mcp-method": "tools/list"}, _key(), feed, VERSION
    )
    assert status == 400 and _code(answer) == -32020


@pytest.mark.parametrize("version", ["2099-01-01", "2024-11-05", "garbage"])
def test_unsupported_version_is_32022(feed: Feed, version: str) -> None:
    body = {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
    status, answer = handle(body, {"mcp-protocol-version": version}, _key(), feed, VERSION)
    assert status == 400 and answer is not None
    assert answer["error"]["code"] == -32022
    assert answer["error"]["data"] == {"requested": version, "supported": list(SUPPORTED)}


def test_modern_meta_with_a_legacy_version_is_32022(feed: Feed) -> None:
    body = _modern_body("tools/list")
    body["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"] = "2025-11-25"
    headers = {"mcp-protocol-version": "2025-11-25", "mcp-method": "tools/list"}
    status, answer = handle(body, headers, _key(), feed, VERSION)
    assert status == 400 and _code(answer) == -32022


@pytest.mark.parametrize("method", ["initialize", "ping", "resources/list", "prompts/list"])
def test_modern_unknown_method_is_32601_with_404(feed: Feed, method: str) -> None:
    status, answer = _modern(feed, method)
    assert status == 404 and _code(answer) == -32601


@pytest.mark.parametrize("method", ["server/discover", "resources/read", "logging/setLevel"])
def test_legacy_unknown_method_is_32601(feed: Feed, method: str) -> None:
    status, answer = _legacy(feed, method, {})
    assert status == 200 and _code(answer) == -32601


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("no_such_tool", {}),
        ("list_topics", {"extra": 1}),
        ("list_orders", {"limit": 0}),
        ("list_orders", {"limit": 201}),
        ("list_orders", {"limit": "5"}),
        ("list_orders", {"limit": True}),
        ("list_orders", {"limit": 5.0}),
        ("list_orders", {"account": "../x"}),
        ("list_orders", {"account": "fake:../x"}),
        ("list_orders", {"account": 3}),
        ("list_orders", {"account": ""}),
        ("list_orders", {"account": "fake:" + "a" * 200}),
        ("list_executions", {"parent_id": ["p"]}),
        ("list_runs", {"limit": 101}),
        ("recent_events", {"topic": "chat"}),
        ("recent_events", {"after_id": 5}),
    ],
)
def test_invalid_input_is_32602(feed: Feed, name: str, arguments: dict[str, Any]) -> None:
    status, answer = _modern(feed, "tools/call", {"name": name, "arguments": arguments})
    assert status == 200 and _code(answer) == -32602
    assert CANARY not in json.dumps(answer)


def test_arguments_not_an_object_is_32602(feed: Feed) -> None:
    status, answer = _modern(feed, "tools/call", {"name": "list_runs", "arguments": [1]})
    assert status == 200 and _code(answer) == -32602


def test_a_batch_is_32600(feed: Feed) -> None:
    status, answer = handle([_modern_body("tools/list")], {}, _key(), feed, VERSION)
    assert status == 400
    assert answer == {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": -32600, "message": "batches are not supported"},
    }


@pytest.mark.parametrize(
    "body",
    [
        "text",
        3,
        None,
        {"id": 1, "method": "ping"},
        {"jsonrpc": "1.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "id": 1, "method": 5},
        {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": [1]},
        {"jsonrpc": "2.0", "id": None, "method": "ping"},
        {"jsonrpc": "2.0", "id": True, "method": "ping"},
        {"jsonrpc": "2.0", "id": {"a": 1}, "method": "ping"},
        {"jsonrpc": "2.0", "id": 1, "result": {}},
    ],
)
def test_an_invalid_request_is_32600(feed: Feed, body: Any) -> None:
    status, answer = handle(body, {}, _key(), feed, VERSION)
    assert status == 400 and _code(answer) == -32600


# ------------------------------------------------------------------------- tools and topics


def test_exactly_the_seven_tools_all_read_only(feed: Feed) -> None:
    """The pin of Spec 38 section 7.3, for a key without an act grant."""
    for answer in (_modern(feed, "tools/list")[1], _legacy(feed, "tools/list", {})[1]):
        tools = answer["result"]["tools"]
        assert [tool["name"] for tool in tools] == SEVEN
        for tool in tools:
            assert tool["annotations"] == READ_ONLY
            assert tool["inputSchema"]["type"] == "object"
            assert tool["inputSchema"]["additionalProperties"] is False


def test_tools_list_shows_only_the_key_topics(feed: Feed) -> None:
    answer = _modern(feed, "tools/list", key=_key(("orders", "runs")))[1]
    names = [tool["name"] for tool in answer["result"]["tools"]]
    assert names == ["list_topics", "recent_events", "list_orders", "list_runs"]


@pytest.mark.parametrize(
    ("tool", "topic"),
    [
        ("list_orders", "orders"),
        ("list_accounts", "accounts"),
        ("list_executions", "executions"),
        ("paper_status", "paper"),
        ("list_runs", "runs"),
    ],
)
def test_a_tool_of_a_topic_not_on_the_key_is_an_error_result(
    feed: Feed, tool: str, topic: str
) -> None:
    others = tuple(name for name in TOPICS if name != topic)
    result = _call(feed, tool, {}, key=_key(others))
    assert result["isError"] is True
    assert result["content"] == [{"type": "text", "text": f"this key does not allow topic {topic}"}]
    assert "structuredContent" not in result
    assert _source(feed, topic).asked == []


def test_recent_events_of_a_topic_not_on_the_key_is_an_error_result(feed: Feed) -> None:
    result = _call(feed, "recent_events", {"topic": "paper"}, key=_key(("orders",)))
    assert result["isError"] is True
    assert result["content"][0]["text"] == "this key does not allow topic paper"


def test_list_topics_gives_the_key_topics_with_kinds_and_fields(feed: Feed) -> None:
    result = _call(feed, "list_topics", None, key=_key(("runs", "orders")))
    assert result["structuredContent"] == {
        "topics": [
            {
                "name": name,
                "kinds": list(TOPICS[name].kinds),
                "fields": list(TOPICS[name].fields),
            }
            for name in ("orders", "runs")
        ]
    }


def _ring(feed: Feed) -> None:
    feed._publish("orders", [ORDER, ORDER])
    feed._publish("runs", [RUN])
    feed._publish("paper", [PAPER[0]])


def test_recent_events_reads_the_feed_ring_of_the_key_topics(feed: Feed) -> None:
    _ring(feed)
    out = _structured(feed, "recent_events")
    assert out["boot"] == BOOT
    assert [event["id"] for event in out["events"]] == [f"{BOOT}-{n}" for n in (1, 2, 3, 4)]
    out = _structured(feed, "recent_events", {"topic": "orders", "limit": 1})
    assert [event["id"] for event in out["events"]] == [f"{BOOT}-2"]
    out = _structured(feed, "recent_events", {"after_id": f"{BOOT}-2"})
    assert [event["id"] for event in out["events"]] == [f"{BOOT}-3", f"{BOOT}-4"]
    result = _call(feed, "recent_events", {}, key=_key(("runs",)))
    assert [event["topic"] for event in result["structuredContent"]["events"]] == ["runs"]


def test_list_orders_passes_a_parsed_account(feed: Feed) -> None:
    out = _structured(feed, "list_orders", {"account": "fake:main", "limit": 3})
    assert out == {"orders": [{"kind": ORDER[0], "at": AT, "data": ORDER[2]}]}
    assert _source(feed, "orders").asked == [(3, "fake:main")]
    _structured(feed, "list_orders")
    assert _source(feed, "orders").asked[-1] == (50, None)


def test_list_executions_filters_by_parent(feed: Feed) -> None:
    out = _structured(feed, "list_executions", {"parent_id": "p-2"})
    assert [row["kind"] for row in out["rows"]] == ["exec.run_done"]
    out = _structured(feed, "list_executions", {"limit": 1})
    assert [row["data"]["parent_id"] for row in out["rows"]] == ["p-2"]


def test_list_accounts_and_paper_status_and_runs(feed: Feed) -> None:
    assert _structured(feed, "list_accounts") == {"accounts": [ACCOUNT[2]]}
    assert _structured(feed, "paper_status") == {
        "session": {"id": "s-1", "alpha": "momo"},
        "control": {"state": "running"},
        "equity": {"equity": 1000.0},
        "fills": [{"fill_id": "f-1", "qty": 0.01}, {"fill_id": "f-2", "qty": 0.02}],
    }
    assert _source(feed, "paper").asked == [(20, None)]
    _structured(feed, "list_runs", {"alpha": "momo", "limit": 2})
    assert _source(feed, "runs").asked == [(2, "momo")]


def test_a_source_that_raises_gives_an_error_result_without_its_text(feed: Feed) -> None:
    def broken(limit: int, account: str | None) -> list[Change]:
        raise RuntimeError(f"/home/secret/{CANARY}")

    _source(feed, "runs").recent = broken  # type: ignore[method-assign]
    result = _call(feed, "list_runs")
    assert result["isError"] is True
    assert CANARY not in json.dumps(result) and "/home" not in json.dumps(result)


def test_paper_status_with_no_database_gives_nulls(tmp_path: Path) -> None:
    feed = Feed([FakeSource("paper", [])], boot=BOOT)
    assert _structured(feed, "paper_status") == {
        "session": None,
        "control": None,
        "equity": None,
        "fills": [],
    }


# ------------------------------------------------------------ real stores, raising connector


class RaisingVenue(FakeConnector):
    """Fails as soon as anything builds it or calls the venue."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise AssertionError("a tool built a connector")


def _write_real_stores(home: Path) -> None:
    service = ConnectorService(home, clock=lambda: T0, connectors={"fake": FakeConnector})
    service.add_account(
        "fake:main", environment="sandbox", fields={"api_key": "pub", "api_secret": CANARY}
    )
    asyncio.run(service.auth("fake:main"))
    service.halt("fake:main", reason=CANARY)
    request = OrderRequest(
        client_order_id="c-1",
        symbol="BTCUSDT",
        side=Side.BUY,
        type=OrderType.LIMIT,
        qty=Decimal("0.010"),
        limit_price=Decimal("31000.50"),
        tif=TimeInForce.GTC,
        note=f"note {CANARY}",
    )
    OrderAudit(home / "connectors" / "fake-main.orders.jsonl").write(
        at=T0,
        action="submit",
        account="fake:main",
        environment=Environment.SANDBOX,
        dry_run=False,
        client_order_id="c-1",
        request=request,
        risk={
            "ok": True,
            "cap": CANARY,
            "checks": [{"name": "halt", "ok": True, "detail": CANARY}],
        },
        sent=True,
        result={"status": "NEW", "warnings": [CANARY]},
        error=None,
        latency_ms=7,
    )
    window = Window(T0, T0 + timedelta(minutes=30), timedelta(minutes=5))
    slices = tuple(
        Slice(index, T0 + timedelta(minutes=5 * index), Decimal("0.01"), PriceRule.MARKET, None)
        for index in range(3)
    )
    parent = ParentOrder(
        parent_id="p-1",
        account="fake:main",
        symbol="BTCUSDT",
        side=Side.BUY,
        qty=Decimal("0.03"),
        limit_price=None,
        window=window,
        algo="even-slices",
        options={"note": CANARY},
    )
    journal = ExecJournal(journal_path(home, "fake", "main"))
    journal.append(plan_document(parent=parent, slices=slices, attempt=1, at=T0, profile="d"))
    journal.append(ExecutionRuntime._row("run_started", parent, 1, T0 + timedelta(minutes=1)))
    settings = load_settings({"VT_HOME": str(home)})
    with paper.connect(paper.default_db(settings)) as conn:
        conn.execute(
            "INSERT INTO sessions (id, started_at, alpha, params, profile, feed, interval,"
            " config, risk, max_order_value, max_orders_per_bar)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("s-1", AT, "momo", CANARY, "default", "binance", "1h", CANARY, CANARY, 1000.0, 5),
        )
        conn.execute(
            "INSERT INTO fills VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("f-1", "c-1", AT, "BTCUSDT", "BUY", 0.01, 31000.5, 0.31, 0.0, CANARY),
        )
        conn.execute("INSERT INTO equity VALUES (?,?,?,?,?,?)", (AT, 9690.0, 310.0, 1e4, 0, 1))
    store = Store(settings.db_path)
    store.create_run("r-1", "backtest", {"secret": CANARY}, alpha="momo", dataset="d", profile="p")
    store.close()


def _fingerprints(home: Path) -> dict[str, tuple[str, int]]:
    """Every file of the home but the SQLite ``-wal`` and ``-shm`` files a read-only reader of
    a WAL database may create; the database files themselves must not change."""
    found = {}
    for path in sorted(home.rglob("*")):
        if path.is_file() and not path.name.endswith(("-wal", "-shm")):
            data = path.read_bytes()
            found[str(path.relative_to(home))] = (
                hashlib.sha256(data).hexdigest(),
                path.stat().st_mtime_ns,
            )
    return found


def _within_fields(topic: str, data: dict[str, Any]) -> None:
    assert set(data) <= set(TOPICS[topic].fields), (topic, sorted(data))


def test_every_tool_on_real_stores_with_a_raising_connector(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("VT_HOME", "VT_ALPHAS_DIR", "VT_CONNECTORS", "VT_DB_PATH", "VT_CONNECTORS_KEY"):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    _write_real_stores(home)

    def no_discovery() -> Any:
        raise AssertionError("a tool loaded the connector plugins")

    monkeypatch.setattr(registry, "discover", no_discovery)
    settings = load_settings({"VT_HOME": str(home)})
    feed = Feed(
        default_sources(
            settings,
            lambda: ConnectorService(
                home, connectors={"fake": RaisingVenue}, order_proof=lambda connector_id, cls: None
            ),
        ),
        boot=BOOT,
    )
    before = _fingerprints(home)

    results = {}
    for tool in SEVEN:
        results[tool] = _structured(feed, tool)
    assert _fingerprints(home) == before
    text = json.dumps(results)
    assert CANARY not in text and str(home) not in text and "pub" not in text

    orders = results["list_orders"]["orders"]
    assert [row["data"]["client_order_id"] for row in orders] == ["c-1"]
    for row in orders:
        _within_fields("orders", row["data"])
    rows = results["list_executions"]["rows"]
    assert [row["kind"] for row in rows] == ["exec.plan", "exec.run_started"]
    for row in rows:
        _within_fields("executions", row["data"])
    accounts = results["list_accounts"]["accounts"]
    assert [(a["account"], a["halted"]) for a in accounts] == [("fake:main", True)]
    for account in accounts:
        _within_fields("accounts", account)
    status = results["paper_status"]
    assert status["session"]["id"] == "s-1" and len(status["fills"]) == 1
    for part in (status["session"], status["control"], status["equity"], *status["fills"]):
        _within_fields("paper", part)
    runs = results["list_runs"]["runs"]
    assert [run["id"] for run in runs] == ["r-1"]
    for run in runs:
        _within_fields("runs", run)
