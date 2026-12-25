"""Who may order (Spec 33 section 14.11): the core decides, whatever the connector would do.

Every test uses fake values and a recording transport; an opened socket fails the test.
"""

from __future__ import annotations

import ast
import importlib
import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from order_double import (
    LIMIT_BUY,
    T0,
    OrderDouble,
    Recording,
    no_sockets,
    order,
    order_double,
    stored_account,
    sync,
)

from vector_trading.connectors import demo_guard, install_proof, registry, trail
from vector_trading.connectors.credentials import AccountDocument, MemoryStore
from vector_trading.connectors.errors import AccountHalted, ConnectorConfigError, ConnectorError
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import ConnectorConfig, Environment
from vector_trading.connectors.service import ConnectorService, _order_request
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("VT_DEMO_ONLY", "VT_CONNECTORS", "VT_CONNECTORS_KEY", "VT_HOME"):
        monkeypatch.delenv(name, raising=False)
    no_sockets(monkeypatch)


def assert_order_right(error: BaseException) -> None:
    assert isinstance(error, AccountHalted)
    assert error.code == "CONNECTOR_HALTED"
    assert error.exit_code == 1
    assert (error.details["reason"], error.details["guard"]) == ("orders_refused", "order_right")


@pytest.mark.parametrize("demo_only", [False, True], ids=["mode-off", "mode-on"])
@pytest.mark.parametrize("connector_id", ["dnse-lightspeed-api-v2", "another-dnse"])
@pytest.mark.parametrize("call", ["submit", "cancel", "enable_live"])
@sync
async def test_a_live_order_sends_nothing_when_the_plugin_would_send_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, call: str, connector_id: str, demo_only: bool
) -> None:
    monkeypatch.setenv("VT_DEMO_ONLY", "1" if demo_only else "0")
    cls = order_double(connector_id, host="openapi.dnse.com.vn")
    store = MemoryStore()
    store.save(stored_account(connector_id))
    service = ConnectorService(
        tmp_path,
        store=store,
        clock=lambda: T0,
        monotonic=lambda: 0.0,
        connectors={connector_id: cls},
        demo_transport=cls.network,
    )
    target = f"{connector_id}:main"
    refused: BaseException | None = None
    try:
        if call == "submit":
            await service.submit(target, LIMIT_BUY, dry_run=False)
        elif call == "cancel":
            await service.cancel(target, "right-1")
        else:
            service.enable_live(target, max_order_value="1000", caps_currency="USDT")
    except Exception as error:
        refused = error
    finally:
        await service.aclose()

    assert cls.network.requests == []
    assert cls.built == []
    assert refused is not None, "the call was not refused"
    assert_order_right(refused)
    assert connector_id in str(refused)
    assert "Nothing was sent." in str(refused)


# ------------------------------------------------------------------------------------- the table

SANDBOX, LIVE = Environment.SANDBOX, Environment.LIVE
#: (id, package, right, environment, host): written out here, so that a new row needs this test.
ROWS = (
    ("binance-demo", "equitysi.binance-demo", "demo", SANDBOX, "demo-api.binance.com"),
    ("binance-sandbox", "equitysi.binance-demo", "demo", SANDBOX, "testnet.binance.vision"),
    ("dnse-sandbox", "equitysi.dnse-sandbox", "demo", SANDBOX, "sb-openapi.dnse.com.vn"),
    (
        "dnse-lightspeed-api-v2-sandbox",
        "kimnt93.dnse-lightspeed-api-v2",
        "demo",
        SANDBOX,
        "sb-openapi.dnse.com.vn",
    ),
    ("okx-sandbox", "equitysi.okx-sandbox", "after enable", SANDBOX, "test.example.com"),
    ("bybit-sandbox", "equitysi.bybit-sandbox", "after enable", SANDBOX, "test.example.com"),
    ("binance", "vector-trading-connectors", "after enable", LIVE, "live.example.com"),
    ("okx", "vector-trading-connectors", "after enable", LIVE, "live.example.com"),
    ("bybit", "vector-trading-connectors", "after enable", LIVE, "live.example.com"),
    ("dnse", "vector-trading-connectors", "after enable", LIVE, "live.example.com"),
    ("ssi", "vector-trading-connectors", "after enable", LIVE, "live.example.com"),
    (
        "equitysi-demo-connector",
        "equitysi.demo-connector",
        "after enable",
        LIVE,
        "live.example.com",
    ),
)
FAKES = ("fake", "fake-otp", "fake-shared")
BY_ID = {row[0]: row for row in ROWS}
CALLS = ("submit", "cancel", "enable_live")


def proved(connector_id: str, cls: type) -> str | None:
    """The stand-in proof: every class is the one its row's package ships."""
    return None


def row_double(connector_id: str, **attributes: Any) -> type[OrderDouble]:
    """The double of a row: its environment and its host."""
    _, _, _, environment, host = BY_ID[connector_id]
    return order_double(connector_id, environment, **{"host": host, **attributes})


def row_account(connector_id: str, **changes: Any) -> AccountDocument:
    return stored_account(connector_id, BY_ID[connector_id][3], **changes)


def service_of(
    home: Path, cls: type[OrderDouble], account: AccountDocument, **options: Any
) -> ConnectorService:
    store = MemoryStore()
    store.save(account)
    values: dict[str, Any] = {
        "store": store,
        "clock": lambda: T0,
        "monotonic": lambda: 0.0,
        "connectors": {cls.id: cls},
        "demo_transport": cls.network,
        "order_proof": proved,
        **options,
    }
    return ConnectorService(home, **values)


async def refusal_of(call: Any) -> ConnectorError:
    with pytest.raises(ConnectorError) as caught:
        await call
    return caught.value


async def make(service: ConnectorService, call: str, target: str) -> Any:
    """One of the three calls the order right decides."""
    if call == "submit":
        return await service.submit(target, LIMIT_BUY, dry_run=False)
    if call == "cancel":
        return await service.cancel(target, "right-1")
    return service.enable_live(target, max_order_value="1000", caps_currency="USDT")


def audit_rows(home: Path, target: str) -> list[dict[str, Any]]:
    path = trail.orders_path(home / "connectors", *target.split(":"))
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_the_table_is_these_rows_and_no_other() -> None:
    found = {
        (key, row.package, row.right.value, row.environment)
        for key, row in demo_guard.ORDER_ROWS.items()
    }
    fakes = {(key, None, "in memory", None) for key in FAKES}
    assert found == {row[:4] for row in ROWS} | fakes
    with pytest.raises(TypeError):
        demo_guard.ORDER_ROWS["another"] = demo_guard.ORDER_ROWS["fake"]  # type: ignore[index]


@pytest.mark.parametrize("demo_only", [False, True], ids=["mode-off", "mode-on"])
@pytest.mark.parametrize("connector_id", list(BY_ID))
@sync
async def test_each_row_orders_cancels_and_is_enabled(
    tmp_path: Path, connector_id: str, demo_only: bool
) -> None:
    """With the mode on only the "demo" rows may; the others stop at the demo-only check."""
    cls = row_double(connector_id)
    target = f"{connector_id}:main"
    may = not demo_only or BY_ID[connector_id][2] == "demo"
    account = row_account(connector_id)
    async with service_of(tmp_path, cls, account, demo_only=demo_only) as service:
        await _sign_in(service, target, may)
        cls.network.requests.clear()
        for call, method in (("enable_live", None), ("submit", "POST"), ("cancel", "DELETE")):
            if may:
                await make(service, call, target)
                assert [item[0] for item in cls.network.writes] == ([method] if method else [])
            else:
                error = await refusal_of(make(service, call, target))
                assert error.details["guard"] == "demo_endpoint", call
            cls.network.requests.clear()


def _disabled_elsewhere(service: ConnectorService, target: str) -> None:
    """What another process stores for ``vth connectors disable`` while an order is under way."""
    stored = service.store.load(*target.split(":"))
    assert stored is not None
    service.store.save(replace(stored, live_enabled=False))


async def _sign_in(service: ConnectorService, target: str, may: bool = True) -> None:
    if may:
        await service.auth(target)


@pytest.mark.parametrize("connector_id", FAKES)
def test_a_fake_orders_in_memory_and_no_other_class_does(connector_id: str) -> None:
    found = registry.discover()[(connector_id, SANDBOX)]
    right = demo_guard.require_order_right(connector_id, SANDBOX, found, None)
    assert (right.right.value, right.hosts, right.needs_enable) == ("in memory", (), False)
    with pytest.raises(AccountHalted) as refused:
        demo_guard.require_order_right(connector_id, SANDBOX, order_double(connector_id), None)
    assert_order_right(refused.value)


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize("environment", [SANDBOX, LIVE])
@sync
async def test_an_id_without_a_row_never_orders_even_with_a_proved_class(
    tmp_path: Path, call: str, environment: Environment
) -> None:
    cls = order_double("another-venue", environment)
    account = stored_account("another-venue", environment, live_enabled=False)
    async with service_of(tmp_path, cls, account) as service:
        error = await refusal_of(make(service, call, "another-venue:main"))
        assert_order_right(error)
        kind = "live" if environment is LIVE else "test"
        assert str(error) == (
            f"The connector 'another-venue' reads the {kind} account only. Nothing was sent. Use "
            "the broker's own app to place or cancel an order."
        )
        assert service.get_account("another-venue:main")["live_enabled"] is False
    assert cls.network.requests == [] and cls.built == []


# ---------------------------------------------------------------- what is written and what is read


@pytest.mark.parametrize("call", CALLS)
@sync
async def test_a_refusal_is_written_to_the_audit_and_damages_nothing(
    tmp_path: Path, call: str
) -> None:
    cls = order_double("another-venue")
    account = stored_account("another-venue", live_enabled=False)
    target = "another-venue:main"
    async with service_of(tmp_path, cls, account, actor="user") as service:
        await refusal_of(make(service, call, target))
        (row,) = audit_rows(tmp_path, target)
        assert row["action"] == ("cancel" if call == "cancel" else "submit")
        assert row["sent"] is False
        checks = [c for c in row["risk"]["checks"] if c["name"] == "order_right"]
        assert [c["ok"] for c in checks] == [False]
        assert checks[0]["detail"].startswith("enable: ") is (call == "enable_live")
        # The next call reads the same audit and finds no damaged line in it.
        again = await refusal_of(make(service, call, target))
        assert_order_right(again)
        assert len(audit_rows(tmp_path, target)) == 2


@pytest.mark.parametrize("connector_id", ["another-venue", "okx-sandbox"])
@sync
async def test_a_dry_run_says_the_order_would_not_be_sent(
    tmp_path: Path, connector_id: str
) -> None:
    known = connector_id in BY_ID
    cls = row_double(connector_id) if known else order_double(connector_id)
    account = row_account(connector_id) if known else stored_account(connector_id)

    def no_proof(connector_id: str, cls: type) -> str | None:
        return "it was not loaded from an installed package"

    async with service_of(tmp_path, cls, account, order_proof=no_proof) as service:
        answer = await service.submit(f"{connector_id}:main", LIMIT_BUY, dry_run=True)
    assert answer["would_submit"] is False
    first = answer["risk"]["checks"][0]
    assert (first["name"], first["ok"]) == ("order_right", False)
    assert "Nothing was sent." in first["detail"]
    assert cls.built == [] and cls.network.requests == []


@sync
async def test_the_right_is_the_first_check_of_an_order_that_is_sent(tmp_path: Path) -> None:
    cls = row_double("okx-sandbox")
    async with service_of(tmp_path, cls, row_account("okx-sandbox")) as service:
        await _sign_in(service, "okx-sandbox:main")
        sent = await service.submit("okx-sandbox:main", LIMIT_BUY, dry_run=False)
    names = [check["name"] for check in sent["risk"]["checks"]]
    assert names[0] == "order_right"
    assert names.index("order_right") < names.index("live_enabled") < names.index("caps_currency")


# ----------------------------------------------------------------- "after enable": the two brakes


@pytest.mark.parametrize("connector_id", ["okx-sandbox", "bybit-sandbox", "okx"])
@pytest.mark.parametrize(
    ("enabled", "price", "sent"),
    [(True, "20000", True), (True, "20002", False), (False, "20000", False)],
    ids=["at-the-cap", "above-the-cap", "not-enabled"],
)
@sync
async def test_after_enable_an_order_needs_the_switch_and_stays_under_the_cap(
    tmp_path: Path, connector_id: str, enabled: bool, price: str, sent: bool
) -> None:
    """0.005 at 20,000 is worth 100, the cap; at 20,002 it is worth 100.01."""
    cls = row_double(connector_id)
    account = row_account(connector_id, live_enabled=enabled, max_order_value=Decimal("100"))
    async with service_of(tmp_path, cls, account) as service:
        target = f"{connector_id}:main"
        await _sign_in(service, target)
        cls.network.requests.clear()
        wanted = order(qty="0.005", limit_price=price)
        if sent:
            await service.submit(target, wanted, dry_run=False)
        else:
            await refusal_of(service.submit(target, wanted, dry_run=False))
    assert [item[0] for item in cls.network.writes] == (["POST"] if sent else [])


@sync
async def test_a_disabled_account_with_the_right_may_still_cancel(tmp_path: Path) -> None:
    cls = row_double("okx-sandbox")
    async with service_of(tmp_path, cls, row_account("okx-sandbox")) as service:
        target = "okx-sandbox:main"
        await _sign_in(service, target)
        await service.submit(target, LIMIT_BUY, dry_run=False)
        service.disable(target)
        cls.network.requests.clear()
        await service.cancel(target, "right-1")
    assert [item[0] for item in cls.network.writes] == ["DELETE"]


# ------------------------------------------------------------------------ right before the send


@pytest.mark.parametrize("change", ["nothing", "package", "disabled", "class-url"])
@pytest.mark.parametrize("connector_id", ["okx-sandbox", "dnse-sandbox"])
@sync
async def test_the_right_is_asked_again_right_before_the_send(
    tmp_path: Path, connector_id: str, change: str
) -> None:
    """The change happens while the account is read, after the first checks passed."""
    target = f"{connector_id}:main"
    state = {"package": "whole"}
    held: list[ConnectorService] = []

    async def account(self: OrderDouble) -> Any:
        found = await OrderDouble.account(self)
        if change == "package":
            state["package"] = "replaced"
        elif change == "disabled":
            _disabled_elsewhere(held[0], target)
        elif change == "class-url":
            type(self).base_urls = {self.environment: "https://api.example.com"}
        return found

    def proof(connector_id: str, cls: type) -> str | None:
        return None if state["package"] == "whole" else "its files changed"

    cls = row_double(connector_id)
    async with service_of(tmp_path, cls, row_account(connector_id), order_proof=proof) as service:
        await _sign_in(service, target)
        held.append(service)
        cls.network.requests.clear()
        reading = OrderDouble.constraints

        async def constraints(self: OrderDouble, symbol: str) -> Any:
            await account(self)
            return await reading(self, symbol)

        cls.constraints = constraints  # type: ignore[method-assign]
        call = service.submit(target, LIMIT_BUY, dry_run=False)
        demo = BY_ID[connector_id][2] == "demo"
        if change == "nothing" or (change == "disabled" and demo):
            await call
            assert [item[0] for item in cls.network.writes] == ["POST"]
            return
        error = await refusal_of(call)
    assert cls.network.requests, "the change came after the first checks"
    assert cls.network.writes == []
    if change == "package":
        assert_order_right(error)


@pytest.mark.parametrize("change", ["package", "class-url"])
@sync
async def test_a_cancel_asks_again_after_the_sign_in(tmp_path: Path, change: str) -> None:
    target = "okx-sandbox:main"
    state = {"whole": True, "signed in": False}

    async def connect(self: OrderDouble) -> None:
        await OrderDouble.connect(self)
        if not state["signed in"]:
            return
        if change == "package":
            state["whole"] = False
        else:
            type(self).base_urls = {self.environment: "https://api.example.com"}

    cls = row_double("okx-sandbox", connect=connect)
    account = row_account("okx-sandbox")
    proof = lambda connector_id, cls: None if state["whole"] else "its files changed"  # noqa: E731
    store = MemoryStore()
    store.save(account)
    async with service_of(tmp_path, cls, account, store=store, order_proof=proof) as service:
        await _sign_in(service, target)
    state["signed in"] = True
    cls.network.requests.clear()
    async with service_of(tmp_path, cls, account, store=store, order_proof=proof) as service:
        error = await refusal_of(service.cancel(target, "right-1"))
    assert_order_right(error)
    assert cls.network.requests, "the change came after the first checks"
    assert cls.network.writes == []


# ------------------------------------------------------------------------- what a class may claim


@pytest.mark.parametrize("call", CALLS)
@sync
async def test_supports_orders_only_takes_the_right_away(tmp_path: Path, call: str) -> None:
    base = FakeConnector.capabilities
    refuses = replace(base, environments=(SANDBOX,), supports_orders=False)
    cls = row_double("dnse-sandbox", capabilities=refuses)
    async with service_of(tmp_path, cls, row_account("dnse-sandbox")) as service:
        assert_order_right(await refusal_of(make(service, call, "dnse-sandbox:main")))
    assert cls.network.requests == []
    claims = replace(base, environments=(LIVE,), supports_orders=True)
    other = order_double("another-venue", capabilities=claims)
    async with service_of(tmp_path, other, stored_account("another-venue")) as service:
        assert_order_right(await refusal_of(make(service, call, "another-venue:main")))
    assert other.network.requests == []
    assert "supports_orders" not in base.to_dict()
    assert refuses.to_dict()["supports_orders"] is False


@pytest.mark.parametrize("call", CALLS)
@sync
async def test_another_package_on_the_right_host_never_orders(tmp_path: Path, call: str) -> None:
    """The id and the demo host are right, the package is not the row's."""
    cls = row_double("dnse-sandbox")
    install_proof._ORIGINS[cls] = install_proof.Origin("someone.dnse-sandbox", "")
    account = row_account("dnse-sandbox")
    async with service_of(tmp_path, cls, account, order_proof=demo_guard.proof_problem) as service:
        error = await refusal_of(make(service, call, "dnse-sandbox:main"))
    assert_order_right(error)
    assert "someone.dnse-sandbox" in str(error)
    assert "vth plugins install equitysi.dnse-sandbox" in str(error)
    assert cls.network.requests == [] and cls.built == []


@pytest.mark.parametrize("call", CALLS)
@sync
async def test_a_live_class_without_its_own_refusal_is_refused_under_another_id(
    tmp_path: Path, call: str
) -> None:
    """A class that would send, its id changed to one of the table: its class is not the row's."""
    live = order_double("dnse-lightspeed-api-v2", host="openapi.dnse.com.vn")
    renamed = type("Renamed", (live,), {"id": "dnse", "built": []})
    for connector_id, cls in (("dnse-lightspeed-api-v2", live), ("dnse", renamed)):
        async with service_of(
            tmp_path / connector_id,
            cls,
            stored_account(connector_id),
            order_proof=demo_guard.proof_problem,
        ) as service:
            assert_order_right(await refusal_of(make(service, call, f"{connector_id}:main")))
        assert live.network.requests == [] and cls.built == []


@pytest.mark.parametrize("call", CALLS)
@pytest.mark.parametrize(
    "url",
    [
        "https://openapi.dnse.com.vn",
        "http://sb-openapi.dnse.com.vn",
        "https://sb-openapi.dnse.com.vn:8443",
        "https://user@sb-openapi.dnse.com.vn",
        "https://sb-openapi.dnse.com.vn.example.com",
    ],
)
@sync
async def test_an_official_sandbox_class_at_another_url_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, call: str, url: str
) -> None:
    """The core's own class, proved by identity: its URL is still compared."""
    monkeypatch.setattr(DnseSandbox, "base_urls", {SANDBOX: url})
    network = Recording()
    store = MemoryStore()
    store.save(row_account("dnse-sandbox"))
    async with ConnectorService(
        tmp_path,
        store=store,
        clock=lambda: T0,
        connectors={"dnse-sandbox": DnseSandbox},
        demo_transport=network,
    ) as service:
        error = await refusal_of(make(service, call, "dnse-sandbox:main"))
    assert error.details["guard"] == "demo_endpoint"
    assert network.requests == []


# --------------------------------------------------------------------------------- the HTTP client


@pytest.mark.parametrize("call", ["submit", "cancel"])
@sync
async def test_a_class_called_directly_on_the_cores_client_only_reads(
    tmp_path: Path, call: str
) -> None:
    """The connector the service opened for reading, its order methods called past the service."""
    cls = order_double("another-venue")
    async with service_of(tmp_path, cls, stored_account("another-venue")) as service:
        await service.auth("another-venue:main")
        await service.account_snapshot("another-venue:main")
        opened = service._open["another-venue:main"]
        reads = list(cls.network.requests)
        assert reads and all(method == "GET" for method, _ in reads)
        done = (
            opened.submit(_order_request(LIMIT_BUY))
            if call == "submit"
            else opened.cancel("right-1")
        )
        with pytest.raises(AccountHalted) as refused:
            await done
    assert_order_right(refused.value)
    assert cls.network.requests == reads


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
@sync
async def test_a_client_that_reads_sends_get_to_its_own_hosts_only(method: str) -> None:
    network = Recording()
    rule = demo_guard.ClientRule(("api.example.com",), writes=False)
    async with demo_guard.account_client(
        "another-venue", rule, "https://api.example.com", network
    ) as client:
        await client.get("/accounts")
        assert network.requests == [("GET", "https://api.example.com/accounts")]
        with pytest.raises(AccountHalted):
            await client.request(method, "/accounts")
        with pytest.raises(AccountHalted):
            await client.get("https://other.example.com/accounts")
    assert len(network.requests) == 1


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("follow", [False, True], ids=["default", "asked-to-follow"])
@sync
async def test_no_redirect_is_followed(status: int, follow: bool) -> None:
    network = Recording(
        lambda _: httpx.Response(status, headers={"location": "https://api.example.com/orders"})
    )
    rule = demo_guard.ClientRule(("sb-openapi.dnse.com.vn", "api.example.com"), writes=True)
    async with demo_guard.account_client(
        "dnse-sandbox", rule, "https://sb-openapi.dnse.com.vn", network
    ) as client:
        answer = await client.post("/orders", follow_redirects=follow)
    assert answer.status_code == status
    assert network.requests == [("POST", "https://sb-openapi.dnse.com.vn/orders")]


@sync
async def test_an_account_that_gains_the_right_gets_a_client_that_may_send(tmp_path: Path) -> None:
    state = {"whole": False}
    cls = row_double("okx-sandbox")
    proof = lambda connector_id, cls: None if state["whole"] else "its files changed"  # noqa: E731
    account = row_account("okx-sandbox")
    async with service_of(tmp_path, cls, account, order_proof=proof) as service:
        target = "okx-sandbox:main"
        await _sign_in(service, target)
        assert_order_right(await refusal_of(make(service, "submit", target)))
        state["whole"] = True
        await _sign_in(service, target)
        await make(service, "submit", target)
    assert [method for method, _ in cls.network.writes] == ["POST"]


@pytest.mark.parametrize(
    "path",
    ["binance.demo:BinanceDemo", "binance.sandbox:BinanceSandbox", "okx.sandbox:OkxSandbox",
     "bybit.sandbox:BybitSandbox", "dnse.sandbox:DnseSandbox"],
)  # fmt: skip
@sync
async def test_a_core_venue_opens_no_client_of_its_own(path: str) -> None:
    module, _, name = path.partition(":")
    cls = getattr(importlib.import_module(f"vector_trading.connectors.venues.{module}"), name)
    fields = {spec.name: "placeholder" for spec in cls.fields}
    config = ConnectorConfig(cls.id, "main", SANDBOX, fields=fields)
    connector = cls(config, clock=lambda: T0)
    with pytest.raises(ConnectorConfigError, match="HTTP client"):
        await connector.connect()


# ------------------------------------------------------------------------------- the test's seam


def test_nothing_in_the_product_sets_the_proof() -> None:
    """``order_proof`` is a parameter for tests: no command, route, setting or variable names it."""
    root = Path(demo_guard.__file__).resolve().parents[1]
    named: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        passed = [
            ast.unparse(node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.keyword) and node.arg in ("order_proof", "proof", "listed")
        ]
        if passed:
            named[path.relative_to(root).as_posix()] = passed
        text = path.read_text(encoding="utf-8")
        if "order_proof" in text:
            assert path.name == "service.py", path
    assert set(named) == {"connectors/demo_guard.py", "connectors/service.py"} & set(named)
    assert set(named["connectors/service.py"]) == {"self._order_proof"}
    assert set(named.get("connectors/demo_guard.py", ["proof"])) == {"proof"}
