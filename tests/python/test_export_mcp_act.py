"""Spec 38 section 7.4.4: the four acting tools of the export's MCP endpoint.

``handle`` is called directly, in both eras, with a real act store on a temporary home, a fake
key check and an injected clock. No tool may reach a connector or a venue.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from vector_trading.connectors import registry
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.service import ConnectorService
from vector_trading.services.export import Feed, act_send, mcp_act
from vector_trading.services.export.act import ActRefused, ActStore, GrantSymbol, act_db_path
from vector_trading.services.export.events import Change
from vector_trading.services.export.mcp import INSTRUCTIONS, Caller, handle
from vector_trading.services.export_keys import ExportKey

VERSION = "9.9.9"
MODERN = "2026-07-28"
LEGACY = "2025-11-25"
ERAS = ["modern", "legacy"]
T0 = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)
KEY = "k_0123456789"
OTHER = "k_abcdefabcd"
ACCOUNT = "fake:main"
SECOND = "fake:second"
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
LOCAL = Caller(peer="127.0.0.1", local=True, origin=None)
REMOTE = Caller(peer="192.168.1.20", local=False, origin=None)
FROM_PAGE = Caller(peer="127.0.0.1", local=True, origin="https://app.example")
CAPS: dict[str, Any] = {
    "key": ACCOUNT,
    "connector": "fake",
    "environment": "SANDBOX",
    "max_order_value": "50000",
    "max_orders_per_day": 100,
    "max_notional_per_day": "1000000",
    "caps_currency": "USDT",
}
SYMBOLS = {
    "BTCUSDT": GrantSymbol("BTC", "USDT", Decimal("2")),
    "ETHUSDT": GrantSymbol("ETH", "USDT", Decimal("10")),
}
ORDER = {
    "request_id": "req-0001",
    "account": ACCOUNT,
    "symbol": "BTCUSDT",
    "qty": "0.5",
    "limit_price": "30000",
    "tif": "GTC",
}
PROPOSAL_KEYS = {
    "id",
    "state",
    "account",
    "action",
    "mode",
    "symbol",
    "side",
    "type",
    "qty",
    "limit_price",
    "tif",
    "reduce_only",
    "order_value",
    "quote",
    "created_at",
    "expires_at",
    "outcome",
}
PROPOSING = {
    "readOnlyHint": False,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": True,
}
READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


class Keys:
    def __init__(self, *active: str) -> None:
        self.active = set(active)

    def is_active(self, key_id: str, now: datetime) -> bool:
        return key_id in self.active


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


def _key(key_id: str = KEY) -> ExportKey:
    return ExportKey(
        id=key_id,
        name=key_id,
        hint="vtk_abcd",
        topics=("orders", "executions", "accounts", "paper", "runs"),
        origins=(),
        created_at="2026-11-30T11:00:00Z",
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


class Env:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.clock = Clock()
        self.keys = Keys(KEY, OTHER)
        self.act = ActStore(act_db_path(home), self.keys, self.clock)
        self.feed = Feed([EmptySource(t) for t in ("orders", "runs")], boot="b0b0b0")

    def grant(self, key: str = KEY, account: str = ACCOUNT, **over: Any) -> Any:
        args: dict[str, Any] = {
            "caps": {**CAPS, "key": account},
            "symbols": SYMBOLS,
            "tifs": ("DAY", "IOC", "FOK", "GTC"),
            "mode": "send",
            "max_order_value": "40000",
            "max_orders_per_day": 50,
            "max_notional_per_day": "1000000",
            "max_pending": 20,
            "allow_cancel": True,
        }
        args.update(over)
        return self.act.grant(key, account, **args)

    def rpc(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        era: str = "modern",
        key: str = KEY,
        caller: Caller | None = LOCAL,
        act: bool = True,
    ) -> tuple[int, Any]:
        params = dict(params or {})
        headers: dict[str, str]
        if era == "modern":
            params["_meta"] = {"io.modelcontextprotocol/protocolVersion": MODERN}
            headers = {"mcp-protocol-version": MODERN, "mcp-method": method}
            if method == "tools/call":
                headers["mcp-name"] = params["name"]
        else:
            headers = {"mcp-protocol-version": LEGACY}
        body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        return handle(
            body,
            headers,
            _key(key),
            self.feed,
            VERSION,
            act=self.act if act else None,
            caller=caller,
        )

    def call(self, name: str, arguments: Any, **kw: Any) -> dict[str, Any]:
        status, body = self.rpc("tools/call", {"name": name, "arguments": arguments}, **kw)
        assert status == 200, body
        assert "result" in body, body
        result: dict[str, Any] = body["result"]
        return result

    def ok(self, name: str, arguments: Any, **kw: Any) -> Any:
        result = self.call(name, arguments, **kw)
        assert result["isError"] is False, result
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
        return result["structuredContent"]

    def refused(self, name: str, arguments: Any, code: str, **kw: Any) -> dict[str, Any]:
        result = self.call(name, arguments, **kw)
        assert result["isError"] is True, result
        error: dict[str, Any] = result["structuredContent"]["error"]
        assert error["code"] == code, error
        assert set(error) == {"code", "message", "details"}
        assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
        return error

    def invalid(self, name: str, arguments: Any, **kw: Any) -> None:
        status, body = self.rpc("tools/call", {"name": name, "arguments": arguments}, **kw)
        assert status == 200, body
        assert body["error"]["code"] == -32602, body

    def rows(self, key: str = KEY) -> list[Any]:
        """The key's ``calls`` rows of MCP tools, oldest first (a terminal grant is a row too)."""
        rows = reversed(self.act.calls(key_id=key, limit=500))
        return [row for row in rows if not row.tool.startswith("export ")]

    def names(self, **kw: Any) -> list[str]:
        status, body = self.rpc("tools/list", **kw)
        assert status == 200, body
        return [tool["name"] for tool in body["result"]["tools"]]

    def tools(self) -> dict[str, Any]:
        _status, body = self.rpc("tools/list")
        return {tool["name"]: tool for tool in body["result"]["tools"]}


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


@pytest.fixture
def granted(env: Env) -> Env:
    env.grant()
    return env


def _one_more_row(env: Env, call: Callable[[], Any], result: str, key: str = KEY) -> Any:
    before = len(env.rows(key))
    out = call()
    rows = env.rows(key)
    assert len(rows) == before + 1, [(r.tool, r.result) for r in rows[before:]]
    assert rows[-1].result == result
    return out


def _walk_keys(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for name, item in value.items():
            yield name
            yield from _walk_keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_keys(item)


def _sent_order(env: Env, request_id: str = "req-sent-1", key: str = KEY) -> str:
    out = env.ok("propose_order", {**ORDER, "request_id": request_id}, key=key)
    proposal_id: str = out["proposal"]["id"]
    env.act.begin(proposal_id, env.act.code(proposal_id), "terminal")
    env.act.finish(
        proposal_id, "SENT", {"status": "NEW", "duplicate": False, "venue_order_id": "v-1"}
    )
    return proposal_id


# --------------------------------------------------------------------------------- tools/list


@pytest.mark.parametrize("era", ERAS)
def test_a_key_without_an_act_grant_lists_exactly_the_seven(env: Env, era: str) -> None:
    assert env.names(era=era) == SEVEN
    assert env.names(era=era, act=False, caller=None) == SEVEN
    env.grant(key=OTHER)
    assert env.names(era=era) == SEVEN


@pytest.mark.parametrize("era", ERAS)
def test_a_grant_and_a_local_caller_list_the_seven_and_the_four(granted: Env, era: str) -> None:
    assert granted.names(era=era) == SEVEN + FOUR


@pytest.mark.parametrize("era", ERAS)
@pytest.mark.parametrize(
    "caller",
    [None, REMOTE, FROM_PAGE, Caller("127.0.0.1", True, ""), Caller("127.0.0.1", False, None)],
)
def test_a_grant_without_a_local_caller_or_with_an_origin_lists_the_seven(
    granted: Env, era: str, caller: Caller | None
) -> None:
    assert granted.names(era=era, caller=caller) == SEVEN
    assert granted.names(era=era, act=False) == SEVEN


def test_a_revoked_expired_or_key_inactive_grant_lists_the_seven(granted: Env) -> None:
    granted.keys.active.discard(KEY)
    assert granted.names() == SEVEN
    granted.keys.active.add(KEY)
    granted.clock.advance(hours=25)
    assert granted.names() == SEVEN
    granted.grant()
    assert granted.names() == SEVEN + FOUR
    granted.act.revoke(key_id=KEY, actor="terminal")
    assert granted.names() == SEVEN


def test_listing_writes_no_row_and_creates_no_store(env: Env) -> None:
    env.names()
    assert not env.act.path.exists()


@pytest.mark.parametrize("era", ERAS)
def test_the_instructions_sentence_appears_only_when_the_tools_are_listed(
    env: Env, era: str
) -> None:
    method = "server/discover" if era == "modern" else "initialize"

    def instructions(**kw: Any) -> str:
        _status, body = env.rpc(method, era=era, **kw)
        text: str = body["result"]["instructions"]
        return text

    assert instructions() == INSTRUCTIONS
    env.grant()
    assert instructions() == f"{INSTRUCTIONS} {mcp_act.ACT_INSTRUCTIONS}"
    assert instructions(caller=REMOTE) == INSTRUCTIONS
    assert instructions(caller=FROM_PAGE) == INSTRUCTIONS
    assert instructions(act=False) == INSTRUCTIONS


# ------------------------------------------------------------------- schemas and annotations


def test_the_annotations_and_descriptions_are_pinned(granted: Env) -> None:
    tools = granted.tools()
    assert tools["propose_order"]["annotations"] == PROPOSING
    assert tools["propose_cancel"]["annotations"] == {**PROPOSING, "destructiveHint": True}
    assert tools["withdraw_proposal"]["annotations"] == {**PROPOSING, "openWorldHint": False}
    assert tools["list_proposals"]["annotations"] == READ_ONLY
    assert tools["propose_order"]["description"] == (
        "Propose a buy limit order on a symbol your grant lists. A person confirms it in a "
        "terminal on this computer; nothing is sent before that. The order value is qty times "
        "limit_price."
    )
    for name in SEVEN:
        assert tools[name]["annotations"] == READ_ONLY


def test_f9_the_propose_order_schema_is_exactly_six_required_fields(granted: Env) -> None:
    schema = granted.tools()["propose_order"]["inputSchema"]
    six = ["request_id", "account", "symbol", "qty", "limit_price", "tif"]
    assert list(schema["properties"]) == six
    assert schema["required"] == six
    assert schema["additionalProperties"] is False
    for spec in schema["properties"].values():
        assert spec["type"] == "string"
        assert "default" not in spec
    assert schema["properties"]["tif"]["enum"] == ["GTC", "IOC", "FOK", "DAY"]
    assert schema["properties"]["request_id"]["pattern"] == "^[A-Za-z0-9_-]{8,64}$"


def test_the_other_schemas_are_pinned(granted: Env) -> None:
    tools = granted.tools()
    cancel = tools["propose_cancel"]["inputSchema"]
    assert list(cancel["properties"]) == ["request_id", "proposal_id"]
    assert cancel["required"] == ["request_id", "proposal_id"]
    assert cancel["properties"]["proposal_id"]["pattern"] == "^p[0-9a-f]{12}$"
    withdraw = tools["withdraw_proposal"]["inputSchema"]
    assert withdraw["required"] == ["proposal_id"]
    listing = tools["list_proposals"]["inputSchema"]
    assert "required" not in listing
    assert len(listing["properties"]["state"]["enum"]) == 10
    assert listing["properties"]["limit"] == {
        "type": "integer",
        "minimum": 1,
        "maximum": 100,
        "default": 20,
    }
    for tool in tools.values():
        assert tool["inputSchema"]["additionalProperties"] is False


BAD_ORDERS = [
    pytest.param({**ORDER, "note": "x"}, id="unknown-key"),
    pytest.param({**ORDER, "side": "SELL"}, id="f9-side"),
    pytest.param({**ORDER, "type": "MARKET"}, id="f9-type"),
    pytest.param({**ORDER, "reference_price": "20"}, id="f9-reference-price"),
    pytest.param({**ORDER, "reduce_only": False}, id="f9-reduce-only"),
    pytest.param({k: v for k, v in ORDER.items() if k != "tif"}, id="f9-no-tif"),
    pytest.param({k: v for k, v in ORDER.items() if k != "limit_price"}, id="no-limit-price"),
    pytest.param({**ORDER, "qty": "1e3"}, id="exponent"),
    pytest.param({**ORDER, "qty": "0.1.2"}, id="two-points"),
    pytest.param({**ORDER, "qty": 0.5}, id="float"),
    pytest.param({**ORDER, "qty": "-1"}, id="negative"),
    pytest.param({**ORDER, "qty": "01"}, id="leading-zero"),
    pytest.param({**ORDER, "limit_price": "1." + "0" * 19}, id="19-decimals"),
    pytest.param({**ORDER, "limit_price": "NaN"}, id="nan"),
    pytest.param({**ORDER, "symbol": "BTC\x1b[31mUSDT"}, id="ansi"),
    pytest.param({**ORDER, "symbol": "BTCUSDT\n"}, id="trailing-newline"),
    pytest.param({**ORDER, "symbol": "BTC\x00"}, id="nul"),
    pytest.param({**ORDER, "symbol": "BTCUSDT" + chr(0x200B)}, id="zero-width"),
    pytest.param({**ORDER, "tif": "gtc"}, id="tif-case"),
    pytest.param({**ORDER, "tif": "GTD"}, id="tif-unknown"),
    pytest.param({**ORDER, "request_id": "short"}, id="request-id-short"),
    pytest.param({**ORDER, "request_id": "r" * 65}, id="request-id-long"),
    pytest.param({**ORDER, "request_id": "req 0001"}, id="request-id-space"),
]


@pytest.mark.parametrize("era", ERAS)
@pytest.mark.parametrize("arguments", BAD_ORDERS)
def test_each_schema_rule_is_32602_with_one_act_invalid_row(
    granted: Env, era: str, arguments: Any
) -> None:
    _one_more_row(
        granted,
        lambda: granted.invalid("propose_order", arguments, era=era),
        "ACT_INVALID",
    )
    assert granted.rows()[-1].tool == "propose_order"
    assert granted.rows()[-1].proposal_id is None
    assert granted.act.proposals(key_id=KEY) == []


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("propose_cancel", {"request_id": "req-0001"}),
        ("propose_cancel", {"request_id": "req-0001", "proposal_id": "P0123456789AB"}),
        ("withdraw_proposal", {}),
        ("withdraw_proposal", "not an object"),
        ("list_proposals", [{}]),
        ("withdraw_proposal", {"proposal_id": "p0123"}),
        ("withdraw_proposal", {"proposal_id": "p0123456789ab", "extra": 1}),
        ("list_proposals", {"state": "pending"}),
        ("list_proposals", {"limit": 0}),
        ("list_proposals", {"limit": 101}),
        ("list_proposals", {"limit": True}),
    ],
)
def test_the_other_tools_check_their_schema_with_one_row(
    granted: Env, name: str, arguments: Any
) -> None:
    _one_more_row(granted, lambda: granted.invalid(name, arguments), "ACT_INVALID")


def test_an_unknown_argument_name_is_not_stored_in_the_row(granted: Env) -> None:
    granted.invalid("propose_order", {**ORDER, "vtk_" + "s" * 40: "1"})
    row = granted.rows()[-1]
    assert row.detail == {"field": "fields"}
    granted.invalid("propose_order", {**ORDER, "side": "BUY"})
    assert granted.rows()[-1].detail == {"field": "side"}


# --------------------------------------------------------------------------- F9 regressions


@pytest.mark.parametrize("era", ERAS)
def test_f9_a_symbol_outside_the_grant_is_act_symbol_not_granted(granted: Env, era: str) -> None:
    error = _one_more_row(
        granted,
        lambda: granted.refused(
            "propose_order", {**ORDER, "symbol": "SOLUSDT"}, "ACT_SYMBOL_NOT_GRANTED", era=era
        ),
        "ACT_SYMBOL_NOT_GRANTED",
    )
    assert error["details"] == {"allowed": {"BTCUSDT": "2", "ETHUSDT": "10"}}


@pytest.mark.parametrize("era", ERAS)
def test_f9_a_stored_proposal_is_a_buy_limit_valued_at_qty_times_limit_price(
    granted: Env, era: str
) -> None:
    out = granted.ok("propose_order", {**ORDER, "qty": "0.25", "limit_price": "30000.10"}, era=era)
    proposal = out["proposal"]
    assert proposal["side"] == "BUY" and proposal["type"] == "LIMIT"
    assert proposal["reduce_only"] is False
    assert Decimal(proposal["order_value"]) == Decimal("0.25") * Decimal("30000.10")
    stored = granted.act.get(proposal["id"])
    assert stored is not None
    assert (stored.side, stored.type, stored.reduce_only) == ("BUY", "LIMIT", False)
    assert stored.order_value == "7500.025"
    body = json.loads(granted.act.body(proposal["id"]))
    assert "reference_price" not in body


def test_a_tif_the_grant_does_not_hold_is_refused_with_allowed(env: Env) -> None:
    env.grant(tifs=("IOC",))
    error = env.refused("propose_order", ORDER, "ACT_INVALID")
    assert error["details"] == {"field": "tif", "allowed": ["IOC"]}


# ------------------------------------------------------------------------------ propose_order


@pytest.mark.parametrize("era", ERAS)
def test_propose_order_result_shape_holds_no_digest_nonce_or_code(granted: Env, era: str) -> None:
    out = granted.ok("propose_order", ORDER, era=era)
    assert set(out) == {"proposal", "next"}
    proposal = out["proposal"]
    assert set(proposal) == PROPOSAL_KEYS
    assert proposal["state"] == "PENDING"
    assert proposal["action"] == "order" and proposal["mode"] == "send"
    assert proposal["quote"] == "USDT" and proposal["outcome"] is None
    assert out["next"] == (
        "Ask the user to run, in a terminal on this computer: vth export actions confirm "
        + proposal["id"]
    )
    assert not {"digest", "nonce", "code", "key_id", "body"} & set(_walk_keys(out))
    body = json.loads(granted.act.body(proposal["id"]))
    code = granted.act.code(proposal["id"])
    digest = hashlib.sha256(granted.act.body(proposal["id"]).encode()).hexdigest()
    _status, answer = granted.rpc("tools/list")
    text = json.dumps(out) + json.dumps(answer)
    for secret in (body["nonce"], digest, digest[:8], code, code.replace("-", "")):
        assert secret not in text and secret.lower() not in text.lower()


def test_a_replay_gives_the_same_proposal_and_one_store_row(granted: Env) -> None:
    first = _one_more_row(granted, lambda: granted.ok("propose_order", ORDER), "ok")
    again = _one_more_row(granted, lambda: granted.ok("propose_order", ORDER), "ok")
    legacy = granted.ok("propose_order", ORDER, era="legacy")
    assert first == again == legacy
    assert len(granted.act.proposals(key_id=KEY)) == 1
    error = _one_more_row(
        granted,
        lambda: granted.refused("propose_order", {**ORDER, "qty": "0.6"}, "ACT_REQUEST_ID_REUSED"),
        "ACT_REQUEST_ID_REUSED",
    )
    assert error["details"] == {}
    assert len(granted.act.proposals(key_id=KEY)) == 1


def test_concurrent_replays_store_one_proposal_and_one_row_each(granted: Env) -> None:
    results: list[Any] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(8)

    def run() -> None:
        try:
            barrier.wait()
            results.append(granted.ok("propose_order", ORDER))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=run) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert len({r["proposal"]["id"] for r in results}) == 1
    assert len(granted.act.proposals(key_id=KEY)) == 1
    rows = granted.rows()
    assert len(rows) == 8 and all(row.result == "ok" for row in rows)


def test_callers_behind_a_slow_writer_all_get_the_one_proposal(granted: Env) -> None:
    """Commits wait for the disk, so on a busy one the callers wait longer than the 5 s SQLite
    gives them. Each still gets the one stored proposal, never a database error."""
    with sqlite3.connect(granted.act.path, isolation_level=None) as writer:
        writer.execute("BEGIN IMMEDIATE;")
        with ThreadPoolExecutor(max_workers=9) as pool:
            calls = [pool.submit(granted.ok, "propose_order", ORDER) for _ in range(8)]
            time.sleep(5.5)
            assert not any(call.done() for call in calls)
            writer.execute("ROLLBACK;")
            ids = {call.result()["proposal"]["id"] for call in calls}
    writer.close()
    assert len(ids) == 1
    assert [p.id for p in granted.act.proposals(key_id=KEY)] == list(ids)


def test_another_key_reuses_a_request_id_freely(granted: Env) -> None:
    granted.grant(key=OTHER)
    mine = granted.ok("propose_order", ORDER)["proposal"]["id"]
    theirs = granted.ok("propose_order", ORDER, key=OTHER)["proposal"]["id"]
    assert mine != theirs


# ----------------------------------------------------------------------------- refusals


@pytest.mark.parametrize("era", ERAS)
@pytest.mark.parametrize("caller", [None, REMOTE, Caller("::ffff:127.0.0.1", False, None)])
def test_act_not_local_with_one_row(granted: Env, era: str, caller: Caller | None) -> None:
    for name, arguments in (
        ("propose_order", ORDER),
        ("propose_cancel", {"request_id": "req-0001", "proposal_id": "p0123456789ab"}),
        ("withdraw_proposal", {"proposal_id": "p0123456789ab"}),
        ("list_proposals", {}),
    ):
        _one_more_row(
            granted,
            lambda n=name, a=arguments: granted.refused(  # type: ignore[misc]
                n, a, "ACT_NOT_LOCAL", era=era, caller=caller
            ),
            "ACT_NOT_LOCAL",
        )
    assert granted.act.proposals(key_id=KEY) == []


@pytest.mark.parametrize("era", ERAS)
def test_act_from_web_page_with_one_row(granted: Env, era: str) -> None:
    for caller in (FROM_PAGE, Caller("127.0.0.1", True, ""), Caller("127.0.0.1", True, "null")):
        _one_more_row(
            granted,
            lambda c=caller: granted.refused(  # type: ignore[misc]
                "propose_order", ORDER, "ACT_FROM_WEB_PAGE", era=era, caller=c
            ),
            "ACT_FROM_WEB_PAGE",
        )
    assert granted.act.proposals(key_id=KEY) == []


def test_not_local_comes_before_from_a_web_page(granted: Env) -> None:
    granted.refused("propose_order", ORDER, "ACT_NOT_LOCAL", caller=Caller("x", False, "o"))


@pytest.mark.parametrize("era", ERAS)
def test_act_not_granted_with_one_row(env: Env, era: str) -> None:
    for name in FOUR:
        _one_more_row(
            env,
            lambda n=name: env.refused(n, {}, "ACT_NOT_GRANTED", era=era),  # type: ignore[misc]
            "ACT_NOT_GRANTED",
        )
    env.grant(account=SECOND, caps={**CAPS, "key": SECOND})
    _one_more_row(
        env,
        lambda: env.refused("propose_order", ORDER, "ACT_NOT_GRANTED", era=era),
        "ACT_NOT_GRANTED",
    )
    assert env.rows()[-1].detail == {"account": ACCOUNT}


def test_without_a_store_an_acting_call_is_refused_and_writes_nothing(env: Env) -> None:
    env.refused("propose_order", ORDER, "ACT_NOT_GRANTED", act=False)
    env.refused("propose_order", ORDER, "ACT_NOT_LOCAL", act=False, caller=None)
    assert not env.act.path.exists()


def test_the_defaults_refuse_an_acting_call(env: Env) -> None:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "propose_order", "arguments": ORDER},
    }
    status, answer = handle(body, {}, _key(), env.feed, VERSION)
    assert status == 200 and answer is not None
    assert answer["result"]["structuredContent"]["error"]["code"] == "ACT_NOT_LOCAL"
    assert not env.act.path.exists()


def test_the_grant_check_comes_before_the_schema(env: Env) -> None:
    _one_more_row(
        env,
        lambda: env.refused("propose_order", {"side": "SELL"}, "ACT_NOT_GRANTED"),
        "ACT_NOT_GRANTED",
    )


@pytest.mark.parametrize("era", ERAS)
def test_act_limit_with_one_row(granted: Env, era: str) -> None:
    error = _one_more_row(
        granted,
        lambda: granted.refused("propose_order", {**ORDER, "qty": "3"}, "ACT_LIMIT", era=era),
        "ACT_LIMIT",
    )
    assert error["details"] == {"limit": "max_qty", "max": "2", "used": "0", "asked": "3"}
    error = granted.refused(
        "propose_order", {**ORDER, "qty": "1.5", "request_id": "req-0002"}, "ACT_LIMIT"
    )
    assert error["details"]["limit"] == "max_order_value"


def test_act_rate_limited_is_the_21st_acting_call(granted: Env) -> None:
    for index in range(10):
        granted.ok("list_proposals", {})
        if index < 9:
            granted.invalid("withdraw_proposal", {"proposal_id": f"bad{index}"})
    # Every row of the key counts: the terminal's grant row and the 19 rows of MCP calls.
    assert len(granted.act.calls(key_id=KEY, limit=500)) == 20
    error = _one_more_row(
        granted,
        lambda: granted.refused("propose_order", ORDER, "ACT_RATE_LIMITED"),
        "ACT_RATE_LIMITED",
    )
    assert error["details"]["limit"] == "calls_per_minute"
    assert granted.act.proposals(key_id=KEY) == []
    granted.clock.advance(seconds=62)
    granted.ok("propose_order", ORDER)


def _pending(env: Env, count: int) -> list[str]:
    return [
        env.ok("propose_order", {**ORDER, "request_id": f"req-rate-{index}"})["proposal"]["id"]
        for index in range(count)
    ]


def test_a_person_s_confirm_and_deny_add_nothing_to_the_key_s_call_count(granted: Env) -> None:
    acts = granted.act
    first, second, third, fourth = _pending(granted, 4)
    acts.begin(first, acts.code(first), "terminal")
    acts.finish(first, "SENT", {"status": "NEW", "duplicate": False, "venue_order_id": "v-1"})
    acts.deny(second, "terminal")
    acts.deny(third, "gateway")
    for refused in (
        lambda: acts.deny(second, "terminal"),
        lambda: acts.begin(fourth, "AAAA-BBBB", "terminal"),
    ):
        with pytest.raises(ActRefused):
            refused()
    acts.record_call(KEY, act_send.TOOL, "ACT_INVALID", act_send.PEER, fourth, None)
    # The key's own rows: the terminal's grant row and four proposals.
    for _ in range(14):
        granted.ok("list_proposals", {})
    granted.ok("propose_order", {**ORDER, "request_id": "req-rate-20"})
    error = granted.refused(
        "propose_order", {**ORDER, "request_id": "req-rate-21"}, "ACT_RATE_LIMITED"
    )
    assert error["details"] == {"limit": "calls_per_minute", "max": 20, "used": 20}


@pytest.mark.parametrize(
    ("tool", "peer"),
    [
        ("export actions deny", "127.0.0.1"),
        ("export actions confirm", "invalid"),
        ("list_proposals", "terminal"),
        ("export act grant", "terminal"),
    ],
)
def test_any_other_row_of_the_key_counts_toward_its_call_limit(
    granted: Env, tool: str, peer: str
) -> None:
    for _ in range(19):
        granted.act.record_call(KEY, tool, "ok", peer)
    granted.refused("propose_order", ORDER, "ACT_RATE_LIMITED")


def test_at_its_call_limit_the_key_is_refused_while_a_person_confirms_and_denies(
    granted: Env,
) -> None:
    acts = granted.act
    first, second, third = _pending(granted, 3)
    for _ in range(16):
        granted.ok("list_proposals", {})
    order = {**ORDER, "request_id": "req-rate-20"}
    granted.refused("propose_order", order, "ACT_RATE_LIMITED")
    cancel = {"request_id": "req-rate-c1", "proposal_id": first}
    granted.refused("propose_cancel", cancel, "ACT_RATE_LIMITED")
    assert acts.begin(first, acts.code(first), "terminal").state == "CONFIRMED"
    assert acts.finish(first, "SENT", {"status": "NEW"}).state == "SENT"
    assert acts.deny(second, "terminal").state == "DENIED"
    assert acts.deny(third, "gateway").state == "DENIED"
    granted.refused("propose_order", order, "ACT_RATE_LIMITED")
    granted.refused("propose_cancel", cancel, "ACT_RATE_LIMITED")
    granted.clock.advance(seconds=62)
    granted.ok("propose_order", order)


@pytest.mark.parametrize(
    "name",
    ["confirm", "deny", "confirm_proposal", "deny_proposal", "export actions confirm",
     "export actions deny", "begin", "finish"],
)  # fmt: skip
def test_a_key_cannot_confirm_or_deny(granted: Env, name: str) -> None:
    proposal_id = _pending(granted, 1)[0]
    rows = granted.act.calls(limit=500)
    arguments = {"proposal_id": proposal_id, "code": granted.act.code(proposal_id)}
    granted.invalid(name, arguments)
    assert granted.act.get(proposal_id).state == "PENDING"  # type: ignore[union-attr]
    assert granted.act.calls(limit=500) == rows
    assert name not in granted.names()


def test_a_refusal_never_echoes_an_export_key(granted: Env) -> None:
    secret = "vtk_" + "S" * 43
    texts = []
    for arguments in (
        {**ORDER, "request_id": "a" + secret[:40]},
        {**ORDER, "account": "fake:" + secret},
        {**ORDER, "symbol": "vtk_" + "S" * 20},
    ):
        texts.append(json.dumps(granted.call("propose_order", arguments)))
    texts.append(json.dumps([row.to_dict() for row in granted.act.calls(limit=500)]))
    assert all("vtk_" not in text for text in texts), texts


# --------------------------------------------------------------------------- other tools


@pytest.mark.parametrize("era", ERAS)
def test_propose_cancel_reaches_only_the_key_s_own_sent_order(granted: Env, era: str) -> None:
    granted.grant(key=OTHER)
    mine = _sent_order(granted)
    theirs = _sent_order(granted, "req-theirs-1", key=OTHER)
    pending = granted.ok("propose_order", {**ORDER, "request_id": "req-pend-1"})
    out = _one_more_row(
        granted,
        lambda: granted.ok(
            "propose_cancel", {"request_id": "req-cancel-1", "proposal_id": mine}, era=era
        ),
        "ok",
    )
    proposal = out["proposal"]
    assert proposal["action"] == "cancel" and proposal["target"] == mine
    assert proposal["account"] == ACCOUNT and proposal["state"] == "PENDING"
    assert "symbol" not in proposal and proposal["order_value"] is None
    assert out["next"].endswith("vth export actions confirm " + proposal["id"])
    for target in (theirs, pending["proposal"]["id"], "p000000000000"):
        _one_more_row(
            granted,
            lambda t=target: granted.refused(  # type: ignore[misc]
                "propose_cancel",
                {"request_id": f"req-c-{t}", "proposal_id": t},
                "ACT_NOT_FOUND",
                era=era,
            ),
            "ACT_NOT_FOUND",
        )


def test_a_cancel_needs_allow_cancel(env: Env) -> None:
    env.grant(allow_cancel=False)
    sent = _sent_order(env)
    env.refused(
        "propose_cancel", {"request_id": "req-cancel-1", "proposal_id": sent}, "ACT_NOT_GRANTED"
    )


def test_a_pending_order_holds_the_place_a_cancel_needs(env: Env) -> None:
    env.grant(max_pending=1)
    sent = _sent_order(env)
    order = env.ok("propose_order", {**ORDER, "request_id": "req-pend-1"})["proposal"]["id"]
    env.refused("propose_order", {**ORDER, "request_id": "req-pend-2"}, "ACT_LIMIT")
    cancel = {"request_id": "req-cancel-1", "proposal_id": sent}
    error = _one_more_row(
        env, lambda: env.refused("propose_cancel", cancel, "ACT_LIMIT"), "ACT_LIMIT"
    )
    assert error["details"] == {"limit": "max_pending", "max": "1", "used": "1", "asked": "1"}
    assert [p.id for p in env.act.proposals(key_id=KEY, state="PENDING")] == [order]
    env.ok("withdraw_proposal", {"proposal_id": order})
    assert env.ok("propose_cancel", cancel)["proposal"]["action"] == "cancel"


def test_pending_cancels_and_orders_together_stay_within_max_pending(env: Env) -> None:
    env.grant(max_pending=2)
    first = _sent_order(env)
    second = _sent_order(env, "req-sent-2")
    cancel = env.ok("propose_cancel", {"request_id": "req-cancel-1", "proposal_id": first})
    env.ok("propose_order", {**ORDER, "request_id": "req-pend-1"})
    error = env.refused(
        "propose_cancel", {"request_id": "req-cancel-2", "proposal_id": second}, "ACT_LIMIT"
    )
    assert error["details"] == {"limit": "max_pending", "max": "2", "used": "2", "asked": "1"}
    error = env.refused("propose_order", {**ORDER, "request_id": "req-pend-2"}, "ACT_LIMIT")
    assert error["details"]["limit"] == "max_pending"
    assert len(env.act.proposals(key_id=KEY, state="PENDING")) == 2
    cancel_id = cancel["proposal"]["id"]
    assert env.act.begin(cancel_id, env.act.code(cancel_id), "terminal").state == "CONFIRMED"


def test_pending_cancels_alone_stay_within_max_pending(env: Env) -> None:
    env.grant(max_pending=1)
    first = _sent_order(env)
    second = _sent_order(env, "req-sent-2")
    env.ok("propose_cancel", {"request_id": "req-cancel-1", "proposal_id": first})
    env.refused(
        "propose_cancel", {"request_id": "req-cancel-2", "proposal_id": second}, "ACT_LIMIT"
    )
    assert len(env.act.proposals(key_id=KEY, state="PENDING")) == 1


@pytest.mark.parametrize("era", ERAS)
def test_withdraw_proposal_is_single_use(granted: Env, era: str) -> None:
    proposal_id = granted.ok("propose_order", ORDER)["proposal"]["id"]
    out = _one_more_row(
        granted,
        lambda: granted.ok("withdraw_proposal", {"proposal_id": proposal_id}, era=era),
        "ok",
    )
    assert set(out) == {"proposal"}
    assert out["proposal"]["state"] == "WITHDRAWN"
    error = _one_more_row(
        granted,
        lambda: granted.refused(
            "withdraw_proposal", {"proposal_id": proposal_id}, "ACT_STATE", era=era
        ),
        "ACT_STATE",
    )
    assert error["details"] == {"state": "WITHDRAWN"}


def test_withdraw_of_another_key_s_proposal_is_not_found(granted: Env) -> None:
    granted.grant(key=OTHER)
    theirs = granted.ok("propose_order", ORDER, key=OTHER)["proposal"]["id"]
    granted.refused("withdraw_proposal", {"proposal_id": theirs}, "ACT_NOT_FOUND")
    stored = granted.act.get(theirs)
    assert stored is not None and stored.state == "PENDING"


@pytest.mark.parametrize("era", ERAS)
def test_list_proposals_shows_only_the_key_s_proposals(granted: Env, era: str) -> None:
    granted.grant(key=OTHER)
    mine = [
        granted.ok("propose_order", {**ORDER, "request_id": f"req-mine-{i}"})["proposal"]["id"]
        for i in range(3)
    ]
    granted.ok("propose_order", {**ORDER, "request_id": "req-theirs"}, key=OTHER)
    granted.ok("withdraw_proposal", {"proposal_id": mine[0]})
    out = _one_more_row(granted, lambda: granted.ok("list_proposals", {}, era=era), "ok")
    assert [p["id"] for p in out["proposals"]] == list(reversed(mine))
    for proposal in out["proposals"]:
        assert set(proposal) == PROPOSAL_KEYS
    pending = granted.ok("list_proposals", {"state": "PENDING", "limit": 1})
    assert [p["id"] for p in pending["proposals"]] == [mine[2]]
    withdrawn = granted.ok("list_proposals", {"state": "WITHDRAWN"})
    assert [p["id"] for p in withdrawn["proposals"]] == [mine[0]]


def test_the_outcome_shows_only_its_fixed_keys(env: Env) -> None:
    env.grant(mode="dry-run")
    proposal_id = env.ok("propose_order", ORDER)["proposal"]["id"]
    env.act.begin(proposal_id, env.act.code(proposal_id), "terminal")
    env.act.finish(
        proposal_id, "FAILED", {"code": "CONNECTOR_HALTED", "message": "halted by a person"}
    )
    out = env.ok("list_proposals", {})
    assert out["proposals"][0]["outcome"] == {"code": "CONNECTOR_HALTED"}
    assert out["proposals"][0]["mode"] == "dry-run"


def test_read_only_tools_write_no_row_with_a_grant(granted: Env) -> None:
    before = len(granted.rows())
    for name in SEVEN:
        result = granted.call(name, {})
        assert result["isError"] is False, (name, result)
    assert len(granted.rows()) == before


# ---------------------------------------------------------------- no venue, no change


def _fingerprints(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_no_tool_reaches_a_connector_or_changes_an_account_file(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = ConnectorService(env.home, clock=lambda: T0, connectors={"fake": FakeConnector})
    service.add_account(
        ACCOUNT, environment="sandbox", fields={"api_key": "pub", "api_secret": "s3cr3t"}
    )
    env.grant()
    connectors = env.home / "connectors"
    before = _fingerprints(connectors)

    def boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("an MCP tool reached the connector layer")

    for name in ("__init__", "submit", "cancel", "get_account", "instruments", "auth"):
        monkeypatch.setattr(ConnectorService, name, boom)
    monkeypatch.setattr(FakeConnector, "__init__", boom)
    monkeypatch.setattr(registry, "discover", boom)

    sent = _sent_order(env)
    order = env.ok("propose_order", ORDER)["proposal"]["id"]
    env.ok("propose_cancel", {"request_id": "req-cancel-1", "proposal_id": sent})
    env.ok("withdraw_proposal", {"proposal_id": order})
    env.ok("list_proposals", {})
    env.refused(
        "propose_order",
        {**ORDER, "symbol": "SOLUSDT", "request_id": "req-sol-1"},
        "ACT_SYMBOL_NOT_GRANTED",
    )
    env.refused("propose_order", ORDER, "ACT_NOT_LOCAL", caller=REMOTE)
    env.refused("withdraw_proposal", {"proposal_id": order}, "ACT_STATE")
    env.invalid("propose_order", {**ORDER, "side": "SELL"})
    assert _fingerprints(connectors) == before
    text = json.dumps([row.to_dict() for row in env.act.calls(limit=500)])
    assert "s3cr3t" not in text


def test_the_calls_row_keeps_the_peer(granted: Env) -> None:
    granted.ok("propose_order", ORDER)
    granted.refused("propose_order", ORDER, "ACT_NOT_LOCAL", caller=Caller("::1", False, None))
    granted.refused("list_proposals", {}, "ACT_NOT_LOCAL", caller=Caller("a b\x1b", False, None))
    assert [row.peer for row in granted.rows()] == ["127.0.0.1", "::1", "invalid"]


def test_a_store_that_cannot_be_read_lists_the_seven(granted: Env) -> None:
    granted.act.path.write_bytes(b"not a database " * 64)
    granted.act._ready = False
    for era in ERAS:
        assert granted.names(era=era) == SEVEN
    method = "server/discover"
    _status, body = granted.rpc(method)
    assert body["result"]["instructions"] == INSTRUCTIONS
    result = granted.call("propose_order", ORDER)
    assert result["isError"] is True
    assert "structuredContent" not in result
