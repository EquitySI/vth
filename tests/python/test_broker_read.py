"""Host API 3, the connected account read only (Spec 41 section 8.7): the manifest rule, the reads
and their fields, the gate of the route (installed, ``broker.read``, the official owner), and a
read of the source that proves neither module can send, change or remove an order or read a
credential."""

from __future__ import annotations

import ast
import asyncio
import json
from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient

import vector_trading.server.routes.broker_read as route_module
import vector_trading.services.broker_read as service_module
from vector_trading.connectors.errors import AuthRequired, VenueUnavailable
from vector_trading.connectors.models import Quote
from vector_trading.connectors.service import ConnectorService
from vector_trading.errors import ConfigError
from vector_trading.extensions import manifest
from vector_trading.extensions.manifest import parse_js_manifest
from vector_trading.server.app import create_app
from vector_trading.services import broker_read, js_plugins
from vector_trading.services.settings import Settings, load_settings

pytestmark = pytest.mark.integration

HEADERS = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
AT = "2026-12-01T00:00:00Z"


def plugin_manifest(name: str = "account", **extra: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "schema": "vth.plugin.v1",
        "name": name,
        "title": "Account",
        "version": "1.0.0",
        "entry": "index.html",
        "host_api": 3,
        "permissions": ["broker.read"],
        "connect": [],
        "sends": "Nothing leaves the machine.",
    }
    body.update(extra)
    return body


def install(root: Path, owner: str, name: str = "account", **extra: Any) -> None:
    folder = root / owner / name / "1.0.0"
    folder.mkdir(parents=True)
    body = json.dumps(plugin_manifest(name, **extra))
    (folder / "vth-plugin.json").write_text(body, encoding="utf-8")
    (folder / "index.html").write_text("<!doctype html><title>a</title>", encoding="utf-8")
    (root / owner / name / "current.json").write_text(
        json.dumps({"version": "1.0.0", "pinned": False, "installed_at": AT}), encoding="utf-8"
    )


# ---------------------------------------------------------------------- the manifest


def test_broker_read_needs_host_api_3_and_an_empty_connect() -> None:
    ok = parse_js_manifest(json.dumps(plugin_manifest()))
    assert (ok.host_api, ok.permissions, ok.connect) == (3, ("broker.read",), ())
    refused = {
        "connect": plugin_manifest(connect=["https://example.com"]),
        "host_api": plugin_manifest(host_api=2),
    }
    with pytest.raises(ConfigError, match=r"broker\.read reads a connected account, so connect"):
        parse_js_manifest(json.dumps(refused["connect"]))
    with pytest.raises(ConfigError, match=r"permission broker\.read needs host_api 3"):
        parse_js_manifest(json.dumps(refused["host_api"]))
    assert manifest.HOST_API_VERSIONS == (1, 2, 3)
    assert set(manifest.JS_BROKER_PERMISSIONS) == {"broker.read"}
    # The JSON Schema says the same.
    schema = manifest.load_plugin_schema()
    validator = jsonschema.Draft202012Validator(schema)
    assert validator.is_valid(plugin_manifest())
    assert not validator.is_valid(refused["connect"])
    assert not validator.is_valid(refused["host_api"])
    both = plugin_manifest(permissions=["broker.read", "system.read", "market.read"])
    assert validator.is_valid(both)
    assert parse_js_manifest(json.dumps(both)).permissions == (
        "broker.read",
        "system.read",
        "market.read",
    )


def test_the_schema_has_the_five_reads_and_no_order_or_credential_method() -> None:
    schema = manifest.load_plugin_schema()
    defs = schema["$defs"]
    wire = [
        defs[c["$ref"].rsplit("/", 1)[1]]["properties"]["method"]["const"]
        for c in defs["hostRequest"]["oneOf"]
    ]
    broker = [m for m in wire if m.startswith("broker.")]
    assert broker == [
        "broker.accounts",
        "broker.snapshot",
        "broker.quote",
        "broker.subscribe",
        "broker.unsubscribe",
    ]
    for word in ("submit", "cancel", "amend", "order", "credential", "token", "secret"):
        assert not [m for m in wire if word in m.lower()], word
    subscribe = jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/call_broker_subscribe", "$defs": defs}
    )
    call = {"protocol": "vth.plugin.v1", "id": 1, "method": "broker.subscribe"}
    good = {"account_id": "acct-" + "0" * 16, "interval_ms": 2000}
    assert subscribe.is_valid({**call, "params": good})
    assert not subscribe.is_valid({**call, "params": {**good, "interval_ms": 1999}})


# ---------------------------------------------------------------------- the reads


class FakeService:
    """The reads of ``ConnectorService`` for two accounts, with fills in pages of two."""

    def __init__(self) -> None:
        self.fills_asked: list[tuple[str, str | None]] = []
        self.pages = [[self._fill(n) for n in range(start, start + 2)] for start in (0, 2, 4)]
        self.fail: Exception | None = None

    @staticmethod
    def _fill(n: int) -> dict[str, Any]:
        return {
            "fill_id": f"venue-{n}",
            "client_order_id": f"c{n}",
            "symbol": "BTCUSDT",
            "side": "BUY",
            "qty": "0.1",
            "price": str(30000 + n),
            "fee": "0.03",
            "fee_currency": "USDT",
            "at": f"2026-11-30T00:00:0{n}Z",
        }

    def accounts(self) -> list[dict[str, Any]]:
        if self.fail is not None:
            raise self.fail
        return [
            {"key": "fake:paper", "connector": "fake", "account": "paper",
             "environment": "SANDBOX", "live_enabled": False},
            {"key": "fake:real", "connector": "fake", "account": "real",
             "environment": "LIVE", "live_enabled": False},
        ]  # fmt: skip

    async def account_snapshot(self, target: str) -> dict[str, Any]:
        if self.fail is not None:
            raise self.fail
        return {
            "account_id": "VENUE-NUMBER-123",
            "environment": "SANDBOX",
            "currency": "USDT",
            "cash": "100000",
            "equity": "116500",
            "buying_power": "100000",
            "positions": [{"symbol": "BTCUSDT", "qty": "0.5", "avg_price": "30000",
                           "market_price": "31000", "market_value": "15500"}],
            "at": AT,
        }  # fmt: skip

    async def open_orders(self, target: str) -> list[dict[str, Any]]:
        return [
            {"client_order_id": "o1", "venue_order_id": "V1", "symbol": "BTCUSDT", "side": "BUY",
             "type": "LIMIT", "qty": "0.1", "filled_qty": "0", "avg_fill_price": None,
             "limit_price": "29000", "status": "NEW", "updated_at": AT, "reject_reason": None}
        ]  # fmt: skip

    async def fills(self, target: str, cursor: str | None = None) -> dict[str, Any]:
        self.fills_asked.append((target, cursor))
        index = 0 if cursor is None else int(cursor)
        if index >= len(self.pages):
            return {"fills": [], "cursor": cursor}
        return {"fills": self.pages[index], "cursor": str(index + 1)}

    async def quote(self, target: str, symbol: str) -> Quote | None:
        if symbol == "NONE":
            return None
        return Quote(
            symbol=symbol,
            bid=Decimal("30990"),
            ask=Decimal("31010"),
            bid_size=Decimal("1"),
            ask_size=Decimal("2"),
            at=datetime(2026, 12, 1, tzinfo=UTC),
        )


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def test_accounts_are_opaque_aliases_with_connector_environment_and_name() -> None:
    reader = broker_read.BrokerReader(FakeService())  # type: ignore[arg-type]
    rows = reader.accounts()
    assert [(r["connector"], r["environment"], r["name"]) for r in rows] == [
        ("fake", "SANDBOX", "paper"),
        ("fake", "LIVE", "real"),
    ]
    for row in rows:
        assert set(row) == {"account_id", "connector", "environment", "name"}
        assert row["account_id"].startswith("acct-") and len(row["account_id"]) == 21
        assert "paper" not in row["account_id"] and "fake" not in row["account_id"]
    assert rows[0]["account_id"] == broker_read.alias("fake:paper")
    assert reader.accounts() == rows


def test_a_snapshot_has_the_fields_of_the_contract_and_nothing_else() -> None:
    reader = broker_read.BrokerReader(FakeService())  # type: ignore[arg-type]
    got = run(reader.snapshot(broker_read.alias("fake:paper")))
    assert list(got) == ["at", "cash", "positions", "open_orders", "fills"]
    assert (got["at"], got["cash"]) == (AT, "100000")
    assert got["positions"] == [{"symbol": "BTCUSDT", "qty": "0.5", "avg_price": "30000"}]
    assert got["open_orders"] == [
        {"client_order_id": "o1", "symbol": "BTCUSDT", "side": "BUY", "type": "LIMIT",
         "qty": "0.1", "filled": "0", "price": "29000", "status": "NEW", "at": AT}
    ]  # fmt: skip
    # Newest first; the venue's own ids and account number never reach a plugin.
    assert [fill["client_order_id"] for fill in got["fills"]] == [f"c{n}" for n in range(5, -1, -1)]
    assert "VENUE-NUMBER-123" not in json.dumps(got) and "venue-" not in json.dumps(got)
    schema = manifest.load_plugin_schema()
    snapshot = {"$ref": "#/$defs/result_broker_snapshot", "$defs": schema["$defs"]}
    jsonschema.Draft202012Validator(snapshot).validate(got)


def test_fills_are_read_on_from_the_last_cursor_and_keep_the_newest_200(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = FakeService()
    reader = broker_read.BrokerReader(service)  # type: ignore[arg-type]
    account = broker_read.alias("fake:paper")
    run(reader.snapshot(account))
    assert [cursor for _key, cursor in service.fills_asked] == [None, "1", "2", "3"]
    service.fills_asked.clear()
    service.pages.append([service._fill(6), service._fill(7)])
    again = run(reader.snapshot(account))
    assert [cursor for _key, cursor in service.fills_asked] == ["3", "4"]
    assert again["fills"][0]["client_order_id"] == "c7"
    service.pages.extend([[service._fill(8)] * 2 for _ in range(150)])
    sizes = [len(run(reader.snapshot(account))["fills"]) for _ in range(3)]
    assert sizes == [108, broker_read.FILLS_MAX, broker_read.FILLS_MAX]  # 50 pages a call


def test_the_touch_is_the_four_figures_or_none() -> None:
    reader = broker_read.BrokerReader(FakeService())  # type: ignore[arg-type]
    account = broker_read.alias("fake:real")
    touch = run(reader.quote(account, "BTCUSDT"))
    assert touch == {"bid": "30990", "ask": "31010", "bid_size": "1", "ask_size": "2", "at": AT}
    assert run(reader.quote(account, "NONE")) is None
    with pytest.raises(ValueError, match="symbol"):
        run(reader.quote(account, "../x"))


def test_an_unknown_alias_or_a_key_is_not_an_account() -> None:
    reader = broker_read.BrokerReader(FakeService())  # type: ignore[arg-type]
    for account_id in ("fake:paper", "acct-" + "f" * 16, "paper", ""):
        with pytest.raises(broker_read.Unknown):
            run(reader.snapshot(account_id))


@pytest.mark.parametrize(
    ("error", "said"),
    [
        (AuthRequired(message="needs otp"), "needs a sign-in"),
        (VenueUnavailable("https://venue/x?token=abc failed"), "VENUE_UNAVAILABLE"),
    ],
)
def test_a_connector_error_is_unreadable_and_says_no_venue_text(
    error: Exception, said: str
) -> None:
    service = FakeService()
    reader = broker_read.BrokerReader(service)  # type: ignore[arg-type]
    account = broker_read.alias("fake:paper")
    service.fail = error
    with pytest.raises(broker_read.Unreadable) as raised:
        run(reader.snapshot(account))
    assert said in str(raised.value) or said in str(raised.value).upper()
    assert "token" not in str(raised.value)


# ---------------------------------------------------------------------- the route


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "plugins-js"
    folder.mkdir()
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(folder))
    return folder


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    home = tmp_path / "home"
    for name in ("data", "alphas", "profiles"):
        (home / name).mkdir(parents=True)
    return load_settings({"VT_HOME": str(home)}).ensure()


@pytest.fixture
def client(settings: Settings, root: Path) -> Iterator[TestClient]:
    with TestClient(create_app(settings, web_dist=None), headers=HEADERS) as started:
        started.app.state.broker_read = broker_read.BrokerReader(FakeService())  # type: ignore[attr-defined, arg-type]
        yield started


def test_the_official_plugin_reads_accounts_snapshot_and_touch(
    root: Path, client: TestClient
) -> None:
    install(root, "equitysi")
    plugin = {"plugin": "equitysi/account"}
    rows = client.get("/api/v1/broker-read/accounts", params=plugin).json()
    assert [row["environment"] for row in rows] == ["SANDBOX", "LIVE"]
    account = rows[0]["account_id"]
    snap = client.get("/api/v1/broker-read/snapshot", params={**plugin, "account_id": account})
    assert snap.status_code == 200
    assert snap.json()["positions"][0]["symbol"] == "BTCUSDT"
    touch = client.get(
        "/api/v1/broker-read/quote", params={**plugin, "account_id": account, "symbol": "BTCUSDT"}
    )
    assert touch.json()["bid"] == "30990"
    bare = client.get("/api/v1/broker-read/accounts", params={"plugin": "account"})
    assert bare.status_code == 422, "a bare name does not say whose page it is"


@pytest.mark.parametrize(
    ("installed", "plugin", "status", "kind"),
    [
        ({"permissions": []}, "equitysi/account", 403, "PERMISSION"),
        ({"permissions": ["market.read"], "host_api": 1}, "equitysi/account", 403, "PERMISSION"),
        ({}, "kimnt93/account", 403, "PERMISSION"),
        ({}, "equitysi/other", 404, "NOT_FOUND"),
        ({}, "equitysi/account/x", 422, "INVALID"),
        ({}, "../account", 422, "INVALID"),
    ],
)
def test_the_route_refuses_without_the_permission_the_install_or_the_official_owner(
    root: Path, client: TestClient, installed: dict[str, Any], plugin: str, status: int, kind: str
) -> None:
    install(root, "equitysi", **installed)
    install(root, "kimnt93")
    for path, extra in (
        ("accounts", {}),
        ("snapshot", {"account_id": broker_read.alias("fake:paper")}),
        ("quote", {"account_id": broker_read.alias("fake:paper"), "symbol": "BTCUSDT"}),
    ):
        answer = client.get(f"/api/v1/broker-read/{path}", params={"plugin": plugin, **extra})
        assert (answer.status_code, answer.json()["error"]["kind"]) == (status, kind), path
        assert "BTCUSDT" not in answer.text and "acct-" not in answer.text


def test_an_unknown_account_is_404_and_a_bad_symbol_422(root: Path, client: TestClient) -> None:
    install(root, "equitysi")
    plugin = {"plugin": "equitysi/account"}
    unknown = client.get("/api/v1/broker-read/snapshot", params={**plugin, "account_id": "x"})
    assert (unknown.status_code, unknown.json()["error"]["kind"]) == (404, "NOT_FOUND")
    account = broker_read.alias("fake:paper")
    bad = client.get(
        "/api/v1/broker-read/quote", params={**plugin, "account_id": account, "symbol": "a b"}
    )
    assert (bad.status_code, bad.json()["error"]["kind"]) == (422, "INVALID")


def test_there_is_no_route_that_writes(client: TestClient) -> None:
    routes = [
        ctx
        for ctx in iter_route_contexts(client.app.routes)  # type: ignore[attr-defined]
        if ctx.path.startswith("/api/v1/broker-read")
    ]
    assert sorted(ctx.path for ctx in routes) == [
        "/api/v1/broker-read/accounts",
        "/api/v1/broker-read/quote",
        "/api/v1/broker-read/snapshot",
    ]
    assert {method for ctx in routes for method in ctx.methods or ()} <= {"GET", "HEAD"}


def test_the_reads_go_through_a_real_connector_service(
    root: Path, settings: Settings, tmp_path: Path
) -> None:
    """The fake connector of the core, signed in by the service: the plugin's reads reach it and
    nothing of its document but connector, name and environment comes back."""
    install(root, "equitysi")
    service = ConnectorService(settings.home)
    service.add_account(
        "fake:paper", environment="SANDBOX", fields={"api_key": "KEY-1", "api_secret": "SECRET-1"}
    )
    run(service.auth("fake:paper"))
    with TestClient(create_app(settings, web_dist=None), headers=HEADERS) as client:
        client.app.state.connectors = service  # type: ignore[attr-defined]
        plugin = {"plugin": "equitysi/account"}
        rows = client.get("/api/v1/broker-read/accounts", params=plugin).json()
        assert rows == [
            {"account_id": broker_read.alias("fake:paper"), "connector": "fake",
             "environment": "SANDBOX", "name": "paper"}
        ]  # fmt: skip
        account = {**plugin, "account_id": rows[0]["account_id"]}
        snap = client.get("/api/v1/broker-read/snapshot", params=account)
        assert snap.status_code == 200, snap.text
        body = snap.json()
        assert [p["symbol"] for p in body["positions"]] == ["BTCUSDT", "ETHUSDT"]
        assert (body["open_orders"], body["fills"]) == ([], [])
        touch = client.get("/api/v1/broker-read/quote", params={**account, "symbol": "BTCUSDT"})
        assert set(touch.json()) == {"bid", "ask", "bid_size", "ask_size", "at"}
        for text in (snap.text, touch.text, json.dumps(rows)):
            assert "KEY-1" not in text and "SECRET-1" not in text


# ---------------------------------------------------------------------- read only, by its source

#: A name that would send, change or remove an order, sign in, or touch a credential.
FORBIDDEN = frozenset(
    {
        "submit", "submit_order", "cancel", "cancel_order", "cancel_all", "amend", "amend_order",
        "replace_order", "place_order", "enable_live", "disable", "add_account", "remove_account",
        "auth", "halt", "resume", "send_journal", "OrderRequest", "OrderBody",
        "fields", "credentials", "credential", "secret", "secrets", "_secrets", "token",
        "password", "api_key", "api_secret", "store", "session", "_env_fields", "_config",
        "overrides",
    }
)  # fmt: skip
#: Ways to reach a name the reader of the source cannot see.
DYNAMIC = frozenset({"eval", "exec", "__import__", "importlib", "__getattribute__"})


def forbidden_uses(source: str) -> list[str]:
    """Every use in ``source`` of a forbidden name: an import, a name, an attribute, a function
    or argument name, a string used as a key or an attribute name, and any dynamic lookup."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import | ast.ImportFrom):
            module = getattr(node, "module", None) or ""
            names += [part for part in module.split(".")]
            for alias in node.names:
                names += alias.name.split(".")
        elif isinstance(node, ast.Name):
            names.append(node.id)
        elif isinstance(node, ast.Attribute):
            names.append(node.attr)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            names.append(node.name)
        elif isinstance(node, ast.arg) or (isinstance(node, ast.keyword) and node.arg is not None):
            names.append(node.arg)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.append(node.value)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "getattr"
            and not (len(node.args) >= 2 and isinstance(node.args[1], ast.Constant))
        ):
            found.append("getattr with a computed name")
        found += [f"{name}" for name in names if name in FORBIDDEN or name in DYNAMIC]
    return found


@pytest.mark.parametrize("module", [service_module, route_module])
def test_the_broker_read_modules_never_name_an_order_write_or_a_credential(module: Any) -> None:
    source = Path(module.__file__).read_text(encoding="utf-8")
    assert forbidden_uses(source) == []


@pytest.mark.parametrize(
    "line",
    [
        "await self._service.submit(key, order, dry_run=False)",
        "await service.cancel(key, 'c1')",
        "from vector_trading.connectors.service import submit",
        "import vector_trading.connectors.send_journal",
        "secret = view['fields']",
        "value = getattr(service, name)",
        "method = getattr(service, 'cancel')",
        "self._service.store.read(key)",
        "async def amend(self): ...",
        "eval('service.sub' + 'mit')",
    ],
)
def test_the_source_check_fails_on_an_order_write_or_a_credential(line: str) -> None:
    source = Path(service_module.__file__).read_text(encoding="utf-8")
    assert forbidden_uses(source + "\n\n\ndef _added(service, key, order, view, name):\n    "
                          + line.replace("await ", "").replace("async def", "def") + "\n") != []  # fmt: skip
