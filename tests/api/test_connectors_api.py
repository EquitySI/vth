"""The connectors HTTP API over the fake connectors (Spec 33). No network."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.cli import runner
from vector_trading.connectors.errors import (
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    RateLimited,
    VenueUnavailable,
)
from vector_trading.connectors.fake import OTP_CODE, FakeConnector, FakeOtpConnector
from vector_trading.connectors.service import ConnectorService
from vector_trading.server.app import create_app
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import MOBILE, check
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
    assert missing.status_code == 422
    assert missing.json()["error"]["kind"] == "CONNECTOR_NOT_FOUND"
    assert client.get(f"{BASE}/accounts").json() == []


def test_add_is_an_upsert_and_secrets_are_write_only(client: TestClient) -> None:
    first = add(client)
    assert first.status_code == 200
    assert first.json()["created"] is True
    second = add(client, max_order_value="500")
    assert second.json()["created"] is False
    assert second.json()["account"]["max_order_value"] == "500"
    listed = client.get(f"{BASE}/accounts")
    assert len(listed.json()) == 1
    fields = {f["name"]: f for f in listed.json()[0]["fields"]}
    assert fields["api_secret"]["present"] is True
    assert fields["api_secret"]["fingerprint"] is None
    for resp in (first, second, listed):
        assert SECRET not in resp.text


def test_failed_update_keeps_the_account(client: TestClient) -> None:
    add(client)
    bad = add(client, environment="MOON")
    assert bad.status_code == 422
    assert bad.json()["error"]["kind"] == "CONNECTOR_CONFIG"
    assert len(client.get(f"{BASE}/accounts").json()) == 1


def test_two_step_auth_for_fake_otp(client: TestClient) -> None:
    add(client, "fake-otp")
    path = acct("fake-otp")
    blocked = client.get(f"{path}/account")
    assert blocked.status_code == 401
    error = blocked.json()["error"]
    assert error["kind"] == "CONNECTOR_AUTH_REQUIRED"
    assert (
        error["details"]["step"]["id"] == "otp" or error["details"]["step"]["id"] == "credentials"
    )
    first = client.post(f"{path}/auth", json={"fields": {}}).json()
    assert first["authenticated"] is False and first["step"]["id"] == "otp"
    done = client.post(f"{path}/auth", json={"step_id": "otp", "fields": {"otp": OTP_CODE}})
    assert done.status_code == 200 and done.json()["authenticated"] is True
    snap = client.get(f"{path}/account")
    assert snap.status_code == 200 and "equity" in snap.json()
    assert SECRET not in snap.text and SECRET not in done.text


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
    assert client.get(f"{acct()}/orders").json() == []


def test_real_send_list_cancel_and_fills(client: TestClient, service: ConnectorService) -> None:
    add(client, max_order_value="100000")
    authed(client)
    sent = client.post(
        f"{acct()}/orders",
        json={"order": {**ORDER, "type": "LIMIT", "limit_price": "30000"}, "dry_run": False},
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["ack"]["client_order_id"] == "c-1"
    assert [row["client_order_id"] for row in client.get(f"{acct()}/orders").json()] == ["c-1"]
    history = client.get(f"{acct()}/orders", params={"open": "false"}).json()
    assert history and history[0]["action"] == "submit"
    cancelled = client.delete(f"{acct()}/orders/c-1")
    assert cancelled.status_code == 200, cancelled.text
    assert client.get(f"{acct()}/orders").json() == []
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


def test_delete_account(client: TestClient) -> None:
    add(client)
    gone = client.delete(acct())
    assert gone.status_code == 200 and gone.json()["removed"] is True
    again = client.delete(acct())
    assert again.status_code == 422 and again.json()["error"]["kind"] == "CONNECTOR_CONFIG"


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


def test_remote_scope_refuses_connectors_submit() -> None:
    for path in ("connectors submit", "connectors cancel", "connectors add", "connectors auth"):
        assert path not in MOBILE
    runner.REGISTRY.setdefault("connectors submit", object())  # type: ignore[arg-type]
    try:
        with pytest.raises(CommandForbidden):
            check(["connectors", "submit", "fake:a"])
    finally:
        runner.REGISTRY.pop("connectors submit", None)
    assert {"connectors list", "connectors orders", "connectors fills"} <= set(MOBILE)
