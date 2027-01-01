"""The connectors HTTP API over the fake connectors (Spec 33). No network."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from followed_profile import follow_a_profile
from python.order_double import no_sockets, order_double

from vector_trading.connectors.errors import (
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    RateLimited,
    VenueUnavailable,
)
from vector_trading.connectors.fake import OTP_CODE, FakeConnector, FakeOtpConnector
from vector_trading.connectors.models import Environment
from vector_trading.connectors.service import ConnectorService
from vector_trading.server.app import create_app
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import MOBILE, REFUSED, check
from vector_trading.services.settings import load_settings

SECRET = "MARKER-s3cret-9f2c71"  # noqa: S105  (a test marker)
BASE = "/api/v1/connectors"
ORDER = {
    "client_order_id": "c-1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "qty": "0.01",
}


@pytest.fixture
def service(tmp_path: Path) -> ConnectorService:
    return ConnectorService(
        tmp_path, connectors={"fake": FakeConnector, "fake-otp": FakeOtpConnector}
    )


@pytest.fixture
def client(tmp_path: Path, service: ConnectorService) -> Iterator[TestClient]:
    app = create_app(load_settings({"VT_HOME": str(tmp_path)}), web_dist=tmp_path / "no_ui")
    app.state.connectors = service
    with TestClient(app) as c:
        yield c


def add(client: TestClient, connector: str = "fake", account: str = "a", **extra: Any) -> Any:
    extra.setdefault("caps_currency", "USDT")
    body = {
        "connector": connector,
        "account": account,
        "fields": {"api_key": "KEY-public-1", "api_secret": SECRET},
        **extra,
    }
    return client.post(f"{BASE}/accounts", json=body)


def acct(connector: str = "fake", account: str = "a") -> str:
    return f"{BASE}/accounts/{connector}/{account}"


def authed(client: TestClient) -> None:
    resp = client.post(f"{acct()}/auth", json={"fields": {}})
    assert resp.status_code == 200, resp.text
    assert resp.json()["authenticated"] is True


def venue(service: ConnectorService, key: str = "fake:a") -> Any:
    return service._open[key]


def test_list_and_show(client: TestClient) -> None:
    rows = client.get(BASE).json()
    assert {"fake", "fake-otp"} <= {row["id"] for row in rows}
    shown = client.get(f"{BASE}/fake").json()
    assert shown["id"] == "fake" and "fields" in shown
    missing = client.get(f"{BASE}/nope")
    assert missing.status_code == 404
    assert missing.json()["error"]["kind"] == "CONNECTOR_NOT_FOUND"
    assert client.get(f"{BASE}/accounts").json() == []


def test_venues_are_served_before_the_connector_id_route(client: TestClient) -> None:
    from vector_trading.connectors.venues import VENUES

    rows = client.get(f"{BASE}/venues")
    assert rows.status_code == 200, rows.text
    venues = rows.json()
    assert [row["venue"] for row in venues] == [venue.venue for venue in VENUES]
    assert {row["readiness"] for row in venues} <= {"not_installed", "needs_setup", "ready"}
    assert all(row["accounts"] == 0 for row in venues)
    by_venue = {row["venue"]: row for row in venues}
    assert by_venue["binance"]["plugin"] == "equitysi.connectors"
    assert by_venue["alpaca"]["plugin"] is None
    assert all(row["restart_pending"] is False for row in venues)
    add(client)
    listed = {row["id"]: row for row in client.get(BASE).json()}
    assert (listed["fake"]["owner"], listed["fake"]["tier"]) == ("equitysi", "official")
    assert SECRET not in client.get(f"{BASE}/venues").text


def test_account_create_refuses_existing(client: TestClient, service: ConnectorService) -> None:
    first = add(client, max_order_value="500")
    assert first.status_code == 200 and first.json()["created"] is True
    # State a remove+add would wipe: the live guard, the caps and the creation time.
    service.enable_live("fake:a", max_order_value="500", max_orders_per_day=3, caps_currency="USDT")
    before = client.get(f"{BASE}/accounts").json()
    assert before[0]["live_enabled"] is True

    again = add(client, max_order_value="9")
    assert again.status_code == 422
    error = again.json()["error"]
    assert error["kind"] == "CONNECTOR_CONFIG"
    assert "Remove it first" in error["message"]

    after = client.get(f"{BASE}/accounts").json()
    assert len(after) == 1
    assert after == before
    assert after[0]["created_at"] == first.json()["account"]["created_at"]
    assert after[0]["live_enabled"] is True
    assert after[0]["max_order_value"] == "500" and after[0]["max_orders_per_day"] == 3
    for resp in (first, again):
        assert SECRET not in resp.text
    assert SECRET not in str(after)


def test_account_body_has_no_base_url(client: TestClient) -> None:
    resp = add(client, base_url="https://evil.example")
    assert resp.status_code == 422
    assert client.get(f"{BASE}/accounts").json() == []


def test_two_step_auth_for_fake_otp(client: TestClient) -> None:
    created = client.post(f"{BASE}/accounts", json={"connector": "fake-otp", "account": "a"})
    assert created.status_code == 200
    path = acct("fake-otp")

    # 1. No stored credential: the first step is the credentials form.
    blocked = client.get(f"{path}/account")
    assert blocked.status_code == 401
    error = blocked.json()["error"]
    assert error["kind"] == "CONNECTOR_AUTH_REQUIRED"
    assert error["details"]["step"]["id"] == "credentials"

    # 2. Submitting the credentials moves the machine to the OTP challenge.
    first = client.post(
        f"{path}/auth",
        json={
            "step_id": "credentials",
            "fields": {"api_key": "KEY-public-1", "api_secret": SECRET},
        },
    )
    assert first.status_code == 200, first.text
    assert first.json()["authenticated"] is False
    assert first.json()["step"]["id"] == "otp"

    # 3. C4 probe: with the OTP pending, an operation reports otp, never credentials.
    pending = client.get(f"{path}/account")
    assert pending.status_code == 401
    assert pending.json()["error"]["kind"] == "CONNECTOR_AUTH_REQUIRED"
    assert pending.json()["error"]["details"]["step"]["id"] == "otp"

    # 4. The code finishes the sign-in.
    done = client.post(f"{path}/auth", json={"step_id": "otp", "fields": {"otp": OTP_CODE}})
    assert done.status_code == 200 and done.json()["authenticated"] is True
    snap = client.get(f"{path}/account")
    assert snap.status_code == 200 and "equity" in snap.json()
    for resp in (blocked, first, pending, done, snap):
        assert SECRET not in resp.text


def test_reads(client: TestClient) -> None:
    add(client)
    authed(client)
    path = acct()
    assert client.get(f"{path}/positions").json()[0]["symbol"] == "BTCUSDT"
    every = client.get(f"{path}/instruments").json()
    assert len(every) >= 2
    only = client.get(f"{path}/instruments", params={"search": "eth"}).json()
    assert [row["symbol"] for row in only] == ["ETHUSDT"]
    checks = client.get(f"{path}/doctor")
    assert checks.status_code == 200 and all("ok" in row for row in checks.json())
    assert SECRET not in checks.text


def test_dry_run_is_the_default_and_sends_nothing(
    client: TestClient, service: ConnectorService
) -> None:
    add(client, max_order_value="100000")
    authed(client)
    resp = client.post(f"{acct()}/orders", json={"order": ORDER, "reference_price": "31000"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["dry_run"] is True and body["would_submit"] is True
    assert "ack" not in body or body["ack"] is None
    assert venue(service).transport.writes == 0
    listed = client.get(f"{acct()}/orders").json()
    assert listed["key"] == "fake:a" and listed["open_orders"] == []
    assert [row["action"] for row in listed["history"]] == ["submit"]
    assert listed["history"][0]["dry_run"] is True


def test_the_dry_run_of_a_ticket_says_that_it_follows_no_execution_profile(
    client: TestClient, tmp_path: Path
) -> None:
    """Spec 44 section 12: an order with a typed price follows no profile, and the ticket says so."""
    add(client, max_order_value="100000")
    authed(client)
    body = {"order": ORDER, "reference_price": "31000"}
    before = client.post(f"{acct()}/orders", json=body).json()["risk"]["checks"]
    follow_a_profile(tmp_path, "fake:a")
    after = client.post(f"{acct()}/orders", json=body).json()["risk"]["checks"]
    assert after[:-1] == before and after[-1]["name"] == "execution_profile"
    assert after[-1]["ok"] is True and "fake:a follows local/try@" in after[-1]["detail"]
    sent = client.post(f"{acct()}/orders", json={**body, "dry_run": False})
    assert sent.status_code == 200 and "execution_profile" not in sent.text


def test_real_send_list_cancel_and_fills(client: TestClient, service: ConnectorService) -> None:
    add(client, max_order_value="100000")
    authed(client)
    sent = client.post(
        f"{acct()}/orders",
        json={"order": {**ORDER, "type": "LIMIT", "limit_price": "30000"}, "dry_run": False},
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["ack"]["client_order_id"] == "c-1"
    both = client.get(f"{acct()}/orders").json()
    assert set(both) == {"key", "open_orders", "history"} and both["key"] == "fake:a"
    assert [row["client_order_id"] for row in both["open_orders"]] == ["c-1"]
    assert both["history"] and both["history"][-1]["action"] == "submit"
    only_open = client.get(f"{acct()}/orders", params={"open": "true"}).json()
    assert [row["client_order_id"] for row in only_open["open_orders"]] == ["c-1"]
    assert only_open["history"] == []
    cancelled = client.delete(f"{acct()}/orders/c-1")
    assert cancelled.status_code == 200, cancelled.text
    after = client.get(f"{acct()}/orders", params={"open": "true"}).json()
    assert after["open_orders"] == [] and after["history"] == []
    page = client.get(f"{acct()}/fills").json()
    assert "fills" in page and "cursor" in page
    again = client.get(f"{acct()}/fills", params={"since": page["cursor"]})
    assert again.status_code == 200 and again.json()["fills"] == []
    bad = client.get(f"{acct()}/fills", params={"since": "garbage"})
    assert bad.status_code == 422 and bad.json()["error"]["kind"] == "CONNECTOR_CONFIG"


def test_live_guard_refusal_names_the_missing_guard(client: TestClient) -> None:
    add(client, environment="LIVE", max_order_value="100000")
    authed(client)
    resp = client.post(
        f"{acct()}/orders",
        json={"order": ORDER, "reference_price": "31000", "dry_run": False},
    )
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["kind"] == "CONNECTOR_CONFIG"
    assert error["details"]["field"] == "live_enabled"
    assert "not enabled" in error["message"]
    assert SECRET not in resp.text


def test_the_reference_price_cannot_lower_the_value(
    client: TestClient, service: ConnectorService
) -> None:
    add(client, max_order_value="1000")
    authed(client)
    order = {**ORDER, "qty": "1"}
    plan = client.post(f"{acct()}/orders", json={"order": order, "reference_price": "20"})
    assert plan.status_code == 200, plan.text
    risk = plan.json()["risk"]
    assert (risk["order_value"], risk["price_source"]) == ("31000.05", "ask")
    assert plan.json()["would_submit"] is False
    resp = client.post(
        f"{acct()}/orders",
        json={"order": order, "reference_price": "20", "dry_run": False},
    )
    assert resp.status_code == 422, resp.text
    error = resp.json()["error"]
    assert error["kind"] == "ORDER_CONSTRAINT"
    assert error["details"]["guard"] == "order_value"
    assert venue(service).transport.writes == 0


def test_the_caps_currency_is_taken_shown_and_enforced(
    client: TestClient, service: ConnectorService
) -> None:
    for bad in ("", "US DT", "USD\u0422", "\uff35\uff33\uff24\uff34", "U", 5):
        resp = add(client, account="bad", caps_currency=bad)
        assert resp.status_code == 422, resp.text
    assert client.get(f"{BASE}/accounts").json() == []
    created = add(client, max_order_value="1000", caps_currency="usdc")
    assert created.json()["account"]["caps_currency"] == "USDC"
    assert client.get(f"{BASE}/accounts").json()[0]["caps_currency"] == "USDC"
    authed(client)
    plan = client.post(f"{acct()}/orders", json={"order": ORDER})
    assert plan.json()["would_submit"] is False
    assert plan.json()["risk"]["currency"] == "USDC"
    resp = client.post(f"{acct()}/orders", json={"order": ORDER, "dry_run": False})
    assert resp.status_code == 422, resp.text
    error = resp.json()["error"]
    assert (error["kind"], error["details"]["guard"]) == ("ORDER_CONSTRAINT", "caps_currency")
    assert venue(service).transport.writes == 0


def test_an_account_without_a_caps_currency_sends_nothing_real(
    client: TestClient, service: ConnectorService
) -> None:
    add(client, max_order_value="1000", caps_currency=None)
    authed(client)
    resp = client.post(f"{acct()}/orders", json={"order": ORDER, "dry_run": False})
    assert resp.status_code == 422, resp.text
    error = resp.json()["error"]
    assert (error["kind"], error["details"]["field"]) == ("CONNECTOR_CONFIG", "caps_currency")
    assert venue(service).transport.writes == 0


def test_delete_account(client: TestClient) -> None:
    add(client)
    gone = client.delete(acct())
    assert gone.status_code == 200 and gone.json()["removed"] is True
    again = client.delete(acct())
    assert again.status_code == 404 and again.json()["error"]["kind"] == "CONNECTOR_CONFIG"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (AuthRequired(), 401, "CONNECTOR_AUTH_REQUIRED"),
        (ChallengeExpired(), 401, "CONNECTOR_CHALLENGE_EXPIRED"),
        (RateLimited(retry_after=2.5), 429, "CONNECTOR_RATE_LIMITED"),
        (VenueUnavailable("down", retry_after=7), 503, "VENUE_UNAVAILABLE"),
        (ConnectorConfigError("bad", field="x"), 422, "CONNECTOR_CONFIG"),
    ],
)
def test_status_map(
    client: TestClient, service: ConnectorService, error: Any, status: int, code: str
) -> None:
    add(client)
    authed(client)
    venue(service).transport.fail_with(error)
    resp = client.get(f"{acct()}/account")
    assert resp.status_code == status, resp.text
    body = resp.json()["error"]
    assert body["kind"] == code
    assert isinstance(body["details"], dict)
    if status == 429:
        assert resp.headers["Retry-After"] == "3"
        assert body["details"]["retry_after"] == 2.5  # JSON-native, not a string
    if status == 503:
        assert resp.headers["Retry-After"] == "7"
    if status in (401, 422):
        assert "Retry-After" not in resp.headers


def test_unknown_order_rejection_is_422_with_native_details(
    client: TestClient, service: ConnectorService
) -> None:
    add(client, max_order_value="100000")
    authed(client)
    venue(service).transport.inject("rejected")
    resp = client.post(
        f"{acct()}/orders",
        json={"order": ORDER, "reference_price": "31000", "dry_run": False},
    )
    assert resp.status_code == 422
    error = resp.json()["error"]
    assert error["kind"] == "ORDER_REJECTED"
    assert error["details"]["retryable"] is False


def test_no_response_ever_carries_the_secret(client: TestClient) -> None:
    add(client)
    texts = [client.get(f"{BASE}/accounts").text, client.get(f"{acct()}/account").text]
    texts.append(client.get(f"{acct()}/doctor").text)
    texts.append(client.post(f"{acct()}/auth", json={"fields": {"api_secret": SECRET}}).text)
    texts.append(client.post(f"{acct()}/orders", json={"order": {"bogus": SECRET}}).text)
    texts.append(client.post(f"{acct()}/auth", json={"extra": SECRET}).text)
    assert all(SECRET not in text for text in texts)


READ_PATHS = (
    "connectors list",
    "connectors show",
    "connectors accounts",
    "connectors doctor",
    "connectors account",
    "connectors instruments",
    "connectors orders",
    "connectors fills",
)
WRITE_PATHS = (
    "connectors add",
    "connectors auth",
    "connectors enable",
    "connectors disable",
    "connectors resume",
    "connectors remove",
    "connectors submit",
    "connectors cancel",
)


def test_remote_allow_list_has_the_read_surface_only() -> None:
    assert set(READ_PATHS) <= set(MOBILE)
    for path in WRITE_PATHS:
        assert path in REFUSED
        assert path not in MOBILE
    # The one write the phone has: stopping an account (D-111, Spec 30 section 13.2).
    assert "connectors halt" in MOBILE
    assert "connectors halt" not in REFUSED
    no_target = {"connectors list", "connectors accounts"}
    for path in READ_PATHS:
        argv = path.split() if path in no_target else [*path.split(), "fake:a"]
        assert check(argv) == path


@pytest.mark.parametrize("path", ["submit", "cancel", "add", "auth"])
def test_remote_mode_refuses_connectors_writes(path: str) -> None:
    with pytest.raises(CommandForbidden):
        check(["connectors", path, "fake:a"])


# ---------------------------------------------------------------------- a removed plugin


@pytest.fixture
def orphan(client: TestClient, tmp_path: Path) -> ConnectorService:
    """One good account and one whose connector is gone, as after a restart without its plugin."""
    assert add(client).status_code == 200
    authed(client)
    lost = {"connector": "fake-otp", "account": "old", "fields": {"api_secret": SECRET}}
    assert client.post(f"{BASE}/accounts", json=lost).status_code == 200
    service = ConnectorService(tmp_path, connectors={"fake": FakeConnector})
    client.app.state.connectors = service  # type: ignore[attr-defined]
    return service


def test_the_lists_answer_with_an_orphan(client: TestClient, orphan: ConnectorService) -> None:
    listed = client.get(f"{BASE}/accounts")
    assert listed.status_code == 200, listed.text
    rows = {row["key"]: row for row in listed.json()}
    assert list(rows) == ["fake:a", "fake-otp:old"]
    assert rows["fake:a"]["unavailable"] is None
    lost = rows["fake-otp:old"]["unavailable"]
    assert "not installed" in lost["reason"] and lost["plugin"] is None
    venues = client.get(f"{BASE}/venues")
    assert venues.status_code == 200, venues.text
    assert client.get(f"{acct()}/positions").status_code == 200
    left_out = client.get(f"{acct('fake-otp', 'old')}/positions")
    assert left_out.status_code == 422
    error = left_out.json()["error"]
    assert error["kind"] == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
    assert "vth connectors remove fake-otp:old" in error["message"]
    assert SECRET not in listed.text + venues.text + left_out.text


def test_an_orphan_is_deleted_without_its_connector(
    client: TestClient, orphan: ConnectorService, tmp_path: Path
) -> None:
    folder = tmp_path / "connectors"
    assert (folder / "fake%2Dotp-old.enc").is_file()
    done = client.delete(acct("fake-otp", "old"))
    assert (done.status_code, done.json()) == (200, {"key": "fake-otp:old", "removed": True})
    assert [path.name for path in folder.glob("*.enc")] == ["fake-a.enc"]
    assert "fake-otp:old" not in orphan._open
    assert [row["key"] for row in client.get(f"{BASE}/accounts").json()] == ["fake:a"]


def test_an_orphan_takes_no_order_and_no_sign_in(
    client: TestClient, orphan: ConnectorService, tmp_path: Path
) -> None:
    path = acct("fake-otp", "old")
    calls = [
        client.post(f"{path}/orders", json={"order": ORDER, "dry_run": False}),
        client.post(f"{path}/auth", json={"fields": {}}),
        client.delete(f"{path}/orders/c-1"),
        client.get(f"{path}/orders"),
        client.get(f"{path}/fills"),
    ]
    assert [resp.status_code for resp in calls] == [422] * len(calls)
    assert "fake-otp:old" not in orphan._open
    assert not (tmp_path / "connectors" / "fake%2Dotp-old.sends.jsonl").exists()
    assert SECRET not in "".join(resp.text for resp in calls)


# ---------------------------------------------------------------------- sign-in alerts


class TwoStep(FakeOtpConnector):
    """A venue that needs a person to sign in again; its id has no ``otp`` in it (the alert
    store takes ``otp:x`` for an assigned secret)."""

    id = "fake-two"


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[TestClient, Any]]:
    """An application that builds its own connector service, and the alerts of its home."""
    from datetime import UTC, datetime

    from vector_trading.connectors import registry
    from vector_trading.services import js_plugins
    from vector_trading.services.alerts import AlertStore

    for environment in TwoStep.capabilities.environments:
        monkeypatch.setitem(registry._REGISTRY, ("fake-two", environment), TwoStep)
    plugins = tmp_path / "plugins-js"
    folder = plugins / "equitysi" / "account" / "1.0.0"
    folder.mkdir(parents=True)
    manifest = {
        "schema": "vth.plugin.v1", "name": "account", "title": "Account", "version": "1.0.0",
        "entry": "index.html", "host_api": 3, "permissions": ["broker.read"], "connect": [],
        "sends": "Nothing leaves the machine.",
    }  # fmt: skip
    (folder / "vth-plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "index.html").write_text("<!doctype html><title>a</title>", encoding="utf-8")
    current = {"version": "1.0.0", "pinned": False, "installed_at": "2026-12-01T00:00:00Z"}
    (folder.parent / "current.json").write_text(json.dumps(current), encoding="utf-8")
    monkeypatch.setenv(js_plugins.PLUGINS_DIR_ENV, str(plugins))
    settings = load_settings({"VT_HOME": str(tmp_path / "home")}).ensure()
    app = create_app(settings, web_dist=tmp_path / "no_ui")
    headers = {"Sec-Fetch-Site": "same-origin", "Host": "localhost:8000"}
    with TestClient(app, headers=headers) as c:
        yield c, AlertStore(settings.db_path, lambda: datetime.now(UTC))


def test_a_route_call_that_needs_a_sign_in_raises_one_alert(
    own_home: tuple[TestClient, Any],
) -> None:
    client, box = own_home
    created = client.post(f"{BASE}/accounts", json={"connector": "fake-two", "account": "desk"})
    assert created.status_code == 200, created.text
    for _ in range(2):
        blocked = client.get(f"{acct('fake-two', 'desk')}/account")
        assert blocked.status_code == 401
    (alert,) = box.list()["items"]
    assert (alert["kind"], alert["ref"], alert["count"]) == ("needs_sign_in", "fake-two:desk", 1)
    assert alert["details"]["cause"] == "required"
    assert alert["link"] == "/live/accounts?account=fake-two:desk"


def test_a_plugin_broker_read_that_needs_a_sign_in_raises_the_alert(
    own_home: tuple[TestClient, Any],
) -> None:
    client, box = own_home
    created = client.post(f"{BASE}/accounts", json={"connector": "fake-two", "account": "desk"})
    assert created.status_code == 200, created.text
    plugin = {"plugin": "equitysi/account"}
    (row,) = client.get("/api/v1/broker-read/accounts", params=plugin).json()
    snap = client.get(
        "/api/v1/broker-read/snapshot", params={**plugin, "account_id": row["account_id"]}
    )
    assert snap.status_code == 503
    (alert,) = box.list()["items"]
    assert (alert["kind"], alert["ref"]) == ("needs_sign_in", "fake-two:desk")


@pytest.mark.parametrize("environment", ["LIVE", "SANDBOX"])
def test_a_connector_that_only_reads_takes_no_order_and_no_cancel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    no_sockets(monkeypatch)
    cls = order_double("another-venue", Environment(environment))
    service = ConnectorService(
        tmp_path, connectors={"another-venue": cls}, demo_transport=cls.network
    )
    app = create_app(load_settings({"VT_HOME": str(tmp_path)}), web_dist=tmp_path / "no_ui")
    app.state.connectors = service
    with TestClient(app) as client:
        add(client, "another-venue", environment=environment, max_order_value="100000")
        cls.network.requests.clear()
        base = f"{BASE}/accounts/another-venue/a"
        order = {**ORDER, "type": "LIMIT", "limit_price": "20000"}
        for answer in (
            client.post(f"{base}/orders", json={"order": order, "dry_run": False}),
            client.delete(f"{base}/orders/c-1"),
        ):
            assert answer.status_code == 422, answer.text
            error = answer.json()["error"]
            assert error["kind"] == "CONNECTOR_HALTED"
            assert error["details"]["reason"] == "orders_refused"
            assert "Nothing was sent. Use the broker's own app" in error["message"]
    assert cls.network.requests == []
