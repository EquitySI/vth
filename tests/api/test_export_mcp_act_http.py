"""Spec 38 section 7.4.4 over HTTP: which connections may act on ``/api/v1/export/mcp``.

The app is called without its lifespan so the test's feed stays in place; nothing listens on a
port. The acting tools are listed only for a loopback peer on a loopback server address, out of
remote mode, with no ``Origin``; forwarding headers and ``Host`` never make a caller local.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from vector_trading.host import registry
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig
from vector_trading.server.routes import mcp as route
from vector_trading.services.export import Feed
from vector_trading.services.export.act import ActStore, GrantSymbol, act_db_path
from vector_trading.services.export.events import Change
from vector_trading.services.export.mcp import INSTRUCTIONS
from vector_trading.services.export_keys import KeyStore, export_dir
from vector_trading.services.settings import load_settings
from vector_trading.ta import clear_custom

MCP = "/api/v1/export/mcp"
MODERN = "2026-07-28"
APP_ORIGIN = "https://app.example"
ACCOUNT = "fake:main"
LOOPBACK = ("127.0.0.1", 50000)
#: A peer or server value under test; nothing binds to it.
UNSPECIFIED = ".".join(["0"] * 4)
SEVEN = [
    "list_topics",
    "recent_events",
    "list_orders",
    "list_accounts",
    "list_executions",
    "paper_status",
    "list_runs",
]
FOUR = ["propose_order", "propose_cancel", "withdraw_proposal", "list_proposals"]
ORDER = {
    "request_id": "req-0001",
    "account": ACCOUNT,
    "symbol": "BTCUSDT",
    "qty": "0.5",
    "limit_price": "30000",
    "tif": "GTC",
}
CAPS: dict[str, Any] = {
    "key": ACCOUNT,
    "connector": "fake",
    "environment": "SANDBOX",
    "max_order_value": "50000",
    "max_orders_per_day": 100,
    "max_notional_per_day": "1000000",
    "caps_currency": "USDT",
}


class EmptySource:
    def __init__(self, topic: str) -> None:
        self.topic = topic
        self.interval_s = 0.0

    def poll(self, now: datetime) -> list[Change]:
        return []

    def recent(self, limit: int, account: str | None) -> list[Change]:
        return []

    def snapshot(self) -> list[Change]:
        return []


@dataclass
class Setup:
    home: Path
    app: Any
    keys: KeyStore
    act: ActStore
    key: str
    key_id: str
    feed: Feed

    def client(self, base_url: str = "http://127.0.0.1", **kw: Any) -> TestClient:
        return TestClient(self.app, base_url=base_url, **kw)


def _build(home: Path, remote: bool = False) -> Setup:
    registry.clear()
    clear_custom()
    settings = load_settings({"VT_HOME": str(home)}).ensure()
    config = RemoteConfig(name="pc", host="127.0.0.1", port=8765) if remote else None
    app = create_app(settings, web_dist=home / "no_ui", remote=config, scheduler=False)
    keys = KeyStore(export_dir(home) / "keys.sqlite3")
    key, plain = keys.create("agent", None, [APP_ORIGIN], None, datetime.now(UTC))
    act = ActStore(act_db_path(home), keys, lambda: datetime.now(UTC))
    act.grant(
        key.id,
        ACCOUNT,
        caps=CAPS,
        symbols={"BTCUSDT": GrantSymbol("BTC", "USDT", Decimal("2"))},
        tifs=("GTC", "IOC"),
        max_order_value="40000",
        max_orders_per_day=10,
        max_notional_per_day="100000",
    )
    feed = Feed([EmptySource("orders"), EmptySource("runs")], boot="b0b0b0")
    app.state.export_feed = feed
    return Setup(home, app, keys, act, plain, key.id, feed)


@pytest.fixture
def setup(tmp_path: Path) -> Iterator[Setup]:
    built = _build(tmp_path)
    yield built
    built.feed.stop()
    registry.clear()


@pytest.fixture
def remote(tmp_path: Path) -> Iterator[Setup]:
    built = _build(tmp_path, remote=True)
    yield built
    built.feed.stop()
    registry.clear()


def _headers(key: str, method: str, name: str | None = None) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {key}",
        "MCP-Protocol-Version": MODERN,
        "Mcp-Method": method,
        "Accept": "application/json, text/event-stream",
    }
    if name is not None:
        headers["Mcp-Name"] = name
    return headers


def _body(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    meta = {"io.modelcontextprotocol/protocolVersion": MODERN}
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": method,
        "params": {**(params or {}), "_meta": meta},
    }


def _names(client: TestClient, key: str, extra: dict[str, str] | None = None) -> list[str]:
    resp = client.post(
        MCP, json=_body("tools/list"), headers={**_headers(key, "tools/list"), **(extra or {})}
    )
    assert resp.status_code == 200, resp.text
    return [tool["name"] for tool in resp.json()["result"]["tools"]]


def _propose(client: TestClient, key: str, extra: dict[str, str] | None = None, **over: str) -> Any:
    params = {"name": "propose_order", "arguments": {**ORDER, **over}}
    headers = {**_headers(key, "tools/call", "propose_order"), **(extra or {})}
    return client.post(MCP, json=_body("tools/call", params), headers=headers)


def _code(resp: Any) -> str:
    assert resp.status_code == 200, resp.text
    result = resp.json()["result"]
    assert result["isError"] is True, result
    code: str = result["structuredContent"]["error"]["code"]
    return code


def test_a_loopback_client_lists_and_uses_the_acting_tools(setup: Setup) -> None:
    client = setup.client(client=LOOPBACK)
    assert _names(client, setup.key) == SEVEN + FOUR
    resp = _propose(client, setup.key)
    assert resp.status_code == 200
    result = resp.json()["result"]
    assert result["isError"] is False, result
    proposal = result["structuredContent"]["proposal"]
    assert proposal["state"] == "PENDING" and proposal["side"] == "BUY"
    assert setup.key not in resp.text
    rows = setup.act.calls(key_id=setup.key_id)
    assert [(row.tool, row.result, row.peer) for row in rows] == [
        ("propose_order", "ok", "127.0.0.1"),
        ("export act grant", "ok", "terminal"),
    ]
    assert isinstance(setup.app.state.export_act, ActStore)
    assert setup.app.state.export_act.path == setup.act.path


def test_the_ipv6_loopback_is_local(setup: Setup) -> None:
    client = setup.client("http://[::1]", client=("::1", 50000))
    assert _names(client, setup.key) == SEVEN + FOUR


def test_the_default_testclient_peer_is_act_not_local(setup: Setup) -> None:
    client = setup.client()
    assert _names(client, setup.key) == SEVEN
    assert _code(_propose(client, setup.key)) == "ACT_NOT_LOCAL"
    rows = setup.act.calls(key_id=setup.key_id)
    assert [(row.result, row.peer) for row in rows][0] == ("ACT_NOT_LOCAL", "testclient")
    assert len(rows) == 2
    assert setup.act.proposals() == []


@pytest.mark.parametrize(
    "spoof",
    [
        {"X-Forwarded-For": "127.0.0.1"},
        {"X-Real-IP": "127.0.0.1"},
        {"Forwarded": "for=127.0.0.1;host=127.0.0.1"},
        {"X-Forwarded-Host": "127.0.0.1"},
    ],
)
def test_forwarding_headers_never_make_a_caller_local(setup: Setup, spoof: dict[str, str]) -> None:
    client = setup.client(client=("203.0.113.9", 50000))
    assert _names(client, setup.key, spoof) == SEVEN
    assert _code(_propose(client, setup.key, spoof)) == "ACT_NOT_LOCAL"


@pytest.mark.parametrize("peer", ["::ffff:127.0.0.1", "localhost", UNSPECIFIED, "127.0.0.1.nip.io"])
def test_a_mapped_or_named_peer_is_not_local(setup: Setup, peer: str) -> None:
    client = setup.client(client=(peer, 50000))
    assert _code(_propose(client, setup.key)) == "ACT_NOT_LOCAL"


def test_a_non_ip_server_name_is_not_local(setup: Setup) -> None:
    client = setup.client("http://localhost", client=LOOPBACK)
    resp = _propose(client, setup.key)
    if resp.status_code == 200:
        assert _code(resp) == "ACT_NOT_LOCAL"
    else:
        assert resp.status_code in (400, 403), resp.text
    assert setup.act.proposals() == []


def _scope_request(app: Any, client: Any, server: Any, headers: list[Any]) -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": MCP,
        "headers": headers,
        "client": client,
        "server": server,
        "app": app,
    }
    return Request(scope)


@pytest.mark.parametrize(
    ("client", "server", "local"),
    [
        (("127.0.0.1", 1), ("127.0.0.1", 8765), True),
        (("127.9.9.9", 1), ("127.0.0.2", 8765), True),
        (("::1", 1), ("::1", 8765), True),
        (("127.0.0.1", 1), ("192.168.1.5", 8765), False),
        (("192.168.1.9", 1), ("127.0.0.1", 8765), False),
        (("127.0.0.1", 1), ("localhost", 8765), False),
        (("127.0.0.1", 1), None, False),
        (None, ("127.0.0.1", 8765), False),
        (("::ffff:127.0.0.1", 1), ("127.0.0.1", 8765), False),
        (("::1%lo", 1), ("::1", 8765), False),
        (("127.0.0.1", 1), (UNSPECIFIED, 8765), False),
        (("unix:/tmp/vt.sock", 1), ("127.0.0.1", 8765), False),
    ],
)
def test_the_caller_rule(setup: Setup, client: Any, server: Any, local: bool) -> None:
    request = _scope_request(setup.app, client, server, [])
    caller = route._caller(request)
    assert caller.local is local
    assert caller.origin is None


def test_the_caller_keeps_every_origin_header(setup: Setup) -> None:
    headers = [(b"origin", b"https://a.example"), (b"origin", b"null")]
    caller = route._caller(_scope_request(setup.app, ("127.0.0.1", 1), ("127.0.0.1", 1), headers))
    assert caller.origin == "https://a.example, null"
    caller = route._caller(
        _scope_request(setup.app, ("127.0.0.1", 1), ("127.0.0.1", 1), [(b"origin", b"")])
    )
    assert caller.origin == ""


def test_a_listed_origin_is_act_from_web_page(setup: Setup) -> None:
    client = setup.client(client=LOOPBACK)
    page = {"Origin": APP_ORIGIN}
    assert _names(client, setup.key, page) == SEVEN
    resp = _propose(client, setup.key, page)
    assert resp.headers.get("access-control-allow-origin") == APP_ORIGIN
    assert _code(resp) == "ACT_FROM_WEB_PAGE"
    assert setup.act.proposals() == []


def test_remote_mode_is_act_not_local(remote: Setup) -> None:
    client = remote.client(client=LOOPBACK)
    assert _names(client, remote.key) == SEVEN
    assert _code(_propose(client, remote.key)) == "ACT_NOT_LOCAL"
    assert remote.act.proposals() == []


def test_a_revoked_key_gets_401_and_writes_nothing(setup: Setup) -> None:
    setup.keys.revoke(setup.key_id, datetime.now(UTC))
    before = setup.act.calls(limit=500)
    client = setup.client(client=LOOPBACK)
    resp = _propose(client, setup.key)
    assert resp.status_code == 401
    assert resp.json()["error"]["kind"] == "EXPORT_KEY_INVALID"
    assert setup.act.calls(limit=500) == before
    assert setup.act.proposals() == []


def test_no_key_or_a_wrong_key_writes_no_calls_row(setup: Setup) -> None:
    client = setup.client(client=LOOPBACK)
    before = setup.act.path.read_bytes()
    params = {"name": "propose_order", "arguments": ORDER}
    for auth in ({}, {"Authorization": "Bearer vtk_" + "w" * 43}):
        headers = {**_headers("x", "tools/call", "propose_order"), **auth}
        if not auth:
            headers.pop("Authorization")
        resp = client.post(MCP, json=_body("tools/call", params), headers=headers)
        assert resp.status_code == 401
    assert setup.act.path.read_bytes() == before


def test_the_key_never_reaches_the_act_store_or_an_answer(setup: Setup) -> None:
    client = setup.client(client=LOOPBACK)
    texts = [_propose(client, setup.key).text]
    texts.append(_propose(client, setup.key, request_id="req-0002", symbol="ETHUSDT").text)
    params = {"name": "list_proposals", "arguments": {}}
    resp = client.post(
        MCP,
        json=_body("tools/call", params),
        headers=_headers(setup.key, "tools/call", "list_proposals"),
    )
    texts.append(resp.text)
    secret = setup.key.removeprefix("vtk_")
    assert all(secret not in text for text in texts)
    for path in setup.act.path.parent.glob("act.sqlite3*"):
        assert secret.encode() not in path.read_bytes()
    dumped = json.dumps([row.to_dict() for row in setup.act.calls(limit=500)])
    assert secret not in dumped


# ------------------------------------------------------------- an unreadable act store


def _legacy(client: TestClient, key: str, method: str, params: dict[str, Any]) -> Any:
    headers = {"Authorization": f"Bearer {key}", "MCP-Protocol-Version": "2025-11-25"}
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    resp = client.post(MCP, json=body, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()["result"]


def _assert_read_only_answers(setup: Setup, key: str) -> None:
    client = setup.client(client=LOOPBACK)
    assert _names(client, key) == SEVEN
    discover = client.post(
        MCP, json=_body("server/discover"), headers=_headers(key, "server/discover")
    )
    assert discover.status_code == 200, discover.text
    assert discover.json()["result"]["instructions"] == INSTRUCTIONS
    init = _legacy(client, key, "initialize", {"protocolVersion": "2025-11-25"})
    assert init["instructions"] == INSTRUCTIONS
    assert [t["name"] for t in _legacy(client, key, "tools/list", {})["tools"]] == SEVEN
    runs = _legacy(client, key, "tools/call", {"name": "list_runs", "arguments": {}})
    assert runs["isError"] is False and runs["structuredContent"] == {"runs": []}
    acting = _propose(client, key)
    assert acting.status_code == 200, acting.text
    assert acting.json()["result"]["isError"] is True


@pytest.mark.parametrize("granted", [False, True])
def test_an_unreadable_act_store_leaves_the_seven_tools(
    setup: Setup, granted: bool, caplog: pytest.LogCaptureFixture
) -> None:
    key = setup.key
    if not granted:
        _other, key = setup.keys.create("nogrant", None, [], None, datetime.now(UTC))
    for path in setup.act.path.parent.glob("act.sqlite3*"):
        path.unlink()
    garbage = b"not a database " * 64
    setup.act.path.write_bytes(garbage)
    with caplog.at_level("WARNING"):
        _assert_read_only_answers(setup, key)
    assert setup.act.path.read_bytes() == garbage
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "DatabaseError" in logged
    assert "not a database" not in logged and key not in logged


def test_a_store_that_cannot_be_made_leaves_the_seven_tools(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*args: Any, **kwargs: Any) -> Any:
        raise OSError("no store at /secret/path")

    monkeypatch.setattr(route, "export_auth_for", broken)
    with caplog.at_level("WARNING"):
        _assert_read_only_answers(setup, setup.key)
        client = setup.client(client=LOOPBACK)
        assert _code(_propose(client, setup.key)) == "ACT_NOT_GRANTED"
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "OSError" in logged and "/secret/path" not in logged
    assert setup.act.proposals() == []
