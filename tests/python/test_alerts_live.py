"""The alerts of the live accounts: ``live_halted``, ``needs_sign_in`` and the 60 s check.

Spec 30 sections 13.2 and 14.2 to 14.5. Every home is a temporary folder, every clock a fake one
and every connector a fake that talks to nothing: no request goes to a venue, and no account of
this machine is read.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from vector_trading.connectors import registry
from vector_trading.connectors.auth import AccountAlert
from vector_trading.connectors.base import Connector
from vector_trading.connectors.credentials import KEY_ENV, FileStore
from vector_trading.connectors.errors import AccountHalted, AuthFailed, AuthRequired
from vector_trading.connectors.fake import OTP_CODE, FakeConnector, FakeOtpConnector
from vector_trading.connectors.models import AuthStep
from vector_trading.connectors.service import ConnectorService
from vector_trading.server.app import create_app
from vector_trading.server.remote import RemoteConfig, RemoteState
from vector_trading.server.routes import broker_read as broker_read_route
from vector_trading.server.routes import connectors as connectors_route
from vector_trading.services import alert_check, broker_read
from vector_trading.services.alert_check import (
    AlertCheckThread,
    check_sessions,
    connector_alerts,
    expired_accounts,
)
from vector_trading.services.alerts import AlertStore
from vector_trading.services.settings import load_settings

START = datetime(2026, 12, 6, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": "secret-value-0000"}
BUY = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "qty": "0.01",
}


class TwoStep(FakeOtpConnector):
    """A venue that needs a person to sign in again: credentials, a code, then done.

    Its id has no ``otp`` in it: the alert store takes ``otp:x`` for an assigned secret.
    """

    id = "fake-two"


CLASSES: dict[str, type[Connector]] = {"fake": FakeConnector, "fake-two": TwoStep}


class Clock:
    def __init__(self, now: datetime = START) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


class Refusing(FakeConnector):
    """A credentials-only venue that refuses the stored credentials."""

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        raise AuthFailed("the venue refused the stored credentials")


@pytest.fixture(autouse=True)
def _own_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """A home of its own key: nothing of this machine's connector setup is read."""
    for environment in TwoStep.capabilities.environments:
        monkeypatch.setitem(registry._REGISTRY, ("fake-two", environment), TwoStep)
    for name in (KEY_ENV, "VT_CONNECTORS", "VT_HOME", "VT_DB_PATH", "VT_SCHEDULER"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def alerts(tmp_path: Path, clock: Clock) -> AlertStore:
    return AlertStore(tmp_path / "data" / "vt.sqlite", clock)


def build(
    home: Path,
    clock: Clock,
    alerts: AlertStore | None = None,
    classes: dict[str, type[Connector]] | None = None,
    **kwargs: Any,
) -> ConnectorService:
    """A service over the files of ``home``, its alerts recorded in ``alerts``."""
    if alerts is not None:
        kwargs["on_alert"] = connector_alerts(alerts)
    return ConnectorService(
        home,
        store=FileStore(home / "connectors", env={}),
        clock=clock,
        monotonic=lambda: 0.0,
        connectors=classes or CLASSES,
        order_proof=lambda connector_id, cls: None,
        **kwargs,
    )


def items(alerts: AlertStore) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = alerts.list()["items"]
    return found


def expire(home: Path, connector: str, account: str, at: datetime) -> None:
    """Give the stored session of an account an end, as a venue that signs out does."""
    store = FileStore(home / "connectors", env={})
    document = store.load(connector, account)
    assert document is not None
    stamp = at.astimezone(UTC).isoformat().replace("+00:00", "Z")
    store.save(replace(document, session={**document.session, "expires_at": stamp}))


# ---------------------------------------------------------------------- live_halted


def test_a_halt_raises_live_halted_with_the_words_of_the_spec(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    svc = build(tmp_path, clock, alerts)
    svc.add_account("fake:main", environment="live")
    done = svc.halt("fake:main", "halted from work phone")
    assert done == {"key": "fake:main", "halted": True, "reason": "halted from work phone"}
    (alert,) = items(alerts)
    assert alert["kind"] == "live_halted"
    assert alert["severity"] == "critical"
    assert alert["subject"] == "fake:main halted"
    assert alert["message"] == (
        "New orders are refused until someone resumes the account on the PC. "
        "Reason: halted from work phone."
    )
    assert alert["ref"] == "fake:main"
    assert alert["link"] == "/live/accounts?account=fake:main"
    assert alert["time"] == "2026-12-06T09:00:00Z"
    assert alert["count"] == 1
    assert alert["details"] == {
        "account": "fake:main",
        "environment": "LIVE",
        "reason": "halted from work phone",
    }


def test_a_sandbox_halt_is_a_warning(tmp_path: Path, clock: Clock, alerts: AlertStore) -> None:
    svc = build(tmp_path, clock, alerts)
    svc.add_account("fake:main", environment="sandbox")
    svc.halt("fake:main")
    (alert,) = items(alerts)
    assert alert["severity"] == "warning"
    assert alert["details"]["environment"] == "SANDBOX"
    assert alert["details"]["reason"] == ""
    assert alert["message"] == "New orders are refused until someone resumes the account on the PC."


def test_the_reason_is_cut_to_120_characters_and_cleaned(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    svc = build(tmp_path, clock, alerts)
    svc.add_account("fake:main", environment="sandbox")
    svc.halt("fake:main", "because " + "x y " * 100 + "/home/someone/secret.txt")
    (alert,) = items(alerts)
    assert len(alert["details"]["reason"]) <= 120
    assert alert["details"]["reason"].endswith("...")
    assert len(alert["message"]) <= 280
    assert "/home" not in str(alert)


def test_a_second_halt_raises_nothing_and_leaves_the_account_halted(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    svc = build(tmp_path, clock, alerts)
    svc.add_account("fake:main", environment="live")
    svc.halt("fake:main", "first")
    clock.advance(minutes=5)
    again = svc.halt("fake:main", "second")
    assert again["halted"] is True
    (alert,) = items(alerts)
    assert alert["count"] == 1
    assert alert["details"]["reason"] == "first"
    assert svc.halted("fake:main") is True


def test_a_halt_after_a_resume_is_a_new_halt(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    svc = build(tmp_path, clock, alerts)
    svc.add_account("fake:main", environment="live")
    svc.halt("fake:main")
    svc.resume("fake:main")
    svc.halt("fake:main")
    (alert,) = items(alerts)  # the unread alert of the account is replaced, count 2
    assert alert["count"] == 2


def test_a_halt_of_an_unknown_account_raises_nothing(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    svc = build(tmp_path, clock, alerts)
    with pytest.raises(Exception, match="does not exist"):
        svc.halt("fake:nope")
    assert items(alerts) == []
    assert not (tmp_path / "connectors" / "fake-nope.halt").exists()


def test_the_halt_file_is_written_before_the_alert(tmp_path: Path, clock: Clock) -> None:
    seen: list[bool] = []
    path = tmp_path / "connectors" / "fake-main.halt"
    svc = build(tmp_path, clock, on_alert=lambda alert: seen.append(path.exists()))
    svc.add_account("fake:main", environment="live")
    svc.halt("fake:main")
    assert seen == [True]


def test_an_alert_that_cannot_be_written_leaves_the_halt_done(
    tmp_path: Path, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("not a folder")
    broken = AlertStore(blocker / "vt.sqlite", clock)
    svc = build(tmp_path, clock, broken)
    svc.add_account("fake:main", environment="live")
    with caplog.at_level(logging.WARNING):
        done = svc.halt("fake:main", "from the phone")
    assert done["halted"] is True
    assert (tmp_path / "connectors" / "fake-main.halt").is_file()
    assert svc.get_account("fake:main")["halted"] is True
    assert "was not written" in caplog.text


def test_a_callable_that_raises_leaves_the_halt_done_and_logs_only_its_class(
    tmp_path: Path, clock: Clock, caplog: pytest.LogCaptureFixture
) -> None:
    def boom(alert: AccountAlert) -> None:
        raise RuntimeError("secret text /home/someone/key")

    svc = build(tmp_path, clock, on_alert=boom)
    svc.add_account("fake:main", environment="live")
    with caplog.at_level(logging.WARNING):
        assert svc.halt("fake:main")["halted"] is True
    assert svc.halted("fake:main") is True
    assert "RuntimeError" in caplog.text
    assert "secret text" not in caplog.text


def test_a_service_without_a_callable_halts_as_before(tmp_path: Path, clock: Clock) -> None:
    svc = build(tmp_path, clock)
    svc.add_account("fake:main", environment="live")
    assert svc.halt("fake:main", "x")["halted"] is True


# ---------------------------------------------------------------------- needs_sign_in


def test_an_account_that_needs_a_step_raises_required_once(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    svc = build(tmp_path, clock, alerts)
    svc.add_account("fake-two:desk", environment="live")

    async def call() -> None:
        with pytest.raises(AuthRequired):
            await svc.account_snapshot("fake-two:desk")

    asyncio.run(call())
    (alert,) = items(alerts)
    assert alert["kind"] == "needs_sign_in"
    assert alert["severity"] == "warning"
    assert alert["subject"] == "fake-two:desk needs a sign-in"
    assert alert["ref"] == "fake-two:desk"
    assert alert["link"] == "/live/accounts?account=fake-two:desk"
    assert alert["details"] == {
        "account": "fake-two:desk",
        "environment": "LIVE",
        "cause": "required",
    }
    assert "Sign in again on the PC" in alert["message"]

    clock.advance(minutes=10)
    asyncio.run(call())
    asyncio.run(call())
    (same,) = items(alerts)
    assert same["id"] == alert["id"]
    assert same["count"] == 1


def test_stored_credentials_the_venue_refuses_raise_failed_once(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    good = build(tmp_path, clock, alerts)
    good.add_account("fake:main", environment="sandbox", fields=CREDS)
    asyncio.run(good.auth("fake:main"))
    clock.advance(hours=1)
    refusing = build(tmp_path, clock, alerts, classes={"fake": Refusing})

    async def call() -> None:
        with pytest.raises(AuthFailed):
            await refusing.account_snapshot("fake:main")

    asyncio.run(call())
    (alert,) = items(alerts)
    assert alert["details"] == {
        "account": "fake:main",
        "environment": "SANDBOX",
        "cause": "failed",
    }
    assert "credentials were refused" in alert["message"]
    # The session is cleared; a later call needs a step and finds the account already asked.
    clock.advance(hours=1)
    with pytest.raises(AuthRequired):
        asyncio.run(refusing.account_snapshot("fake:main"))
    assert [(a["id"], a["count"]) for a in items(alerts)] == [(alert["id"], 1)]


def test_a_new_lost_session_after_a_sign_in_raises_again(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    svc = build(tmp_path, clock, alerts)
    svc.add_account("fake-two:desk", environment="live", fields=CREDS)

    async def sign_in() -> None:
        await svc.auth("fake-two:desk")
        await svc.auth("fake-two:desk", {"otp": OTP_CODE})

    async def lost() -> None:
        # A new process: its connector starts signed out.
        with pytest.raises(AuthRequired):
            await build(tmp_path, clock, alerts).account_snapshot("fake-two:desk")

    asyncio.run(lost())  # never signed in: the first alert
    first = items(alerts)
    assert len(first) == 1
    alerts.mark_read(first[0]["id"])  # a person saw it; the next lost session is a new alert
    clock.advance(hours=1)
    asyncio.run(sign_in())
    clock.advance(hours=1)
    expire(tmp_path, "fake-two", "desk", clock() - timedelta(minutes=1))
    asyncio.run(lost())  # the session of that sign-in is lost: a second alert
    asyncio.run(lost())  # but only one for it
    found = items(alerts)
    assert len(found) == 2
    assert found[0]["id"] != first[0]["id"]
    assert found[0]["count"] == 1 and found[0]["read"] is False


def test_a_service_without_a_callable_still_raises_the_sign_in_error(
    tmp_path: Path, clock: Clock
) -> None:
    svc = build(tmp_path, clock)
    svc.add_account("fake-two:desk", environment="live")
    with pytest.raises(AuthRequired):
        asyncio.run(svc.account_snapshot("fake-two:desk"))


# ---------------------------------------------------------------------- the 60 s check


@pytest.fixture
def signed_in_desk(tmp_path: Path, clock: Clock) -> Path:
    """An account of a two-step venue that signed in at START and whose session ends in 1 h."""
    svc = build(tmp_path, clock)
    svc.add_account("fake-two:desk", environment="live", fields=CREDS)

    async def sign_in() -> None:
        await svc.auth("fake-two:desk")
        await svc.auth("fake-two:desk", {"otp": OTP_CODE})

    asyncio.run(sign_in())
    expire(tmp_path, "fake-two", "desk", clock() + timedelta(hours=1))
    return tmp_path


def run_check(home: Path, alerts: AlertStore, clock: Clock) -> int:
    return check_sessions(home, alerts, clock, {})


def test_a_session_that_has_not_expired_raises_nothing(
    signed_in_desk: Path, clock: Clock, alerts: AlertStore
) -> None:
    clock.advance(minutes=59)
    assert run_check(signed_in_desk, alerts, clock) == 0
    assert items(alerts) == []


def test_an_expired_session_raises_expired_once_per_lost_session(
    signed_in_desk: Path, clock: Clock, alerts: AlertStore
) -> None:
    clock.advance(hours=2)
    assert run_check(signed_in_desk, alerts, clock) == 1
    (alert,) = items(alerts)
    assert alert["kind"] == "needs_sign_in"
    assert alert["details"] == {
        "account": "fake-two:desk",
        "environment": "LIVE",
        "cause": "expired",
    }
    assert alert["message"] == (
        "Its stored session expired. Sign in again on the PC: Accounts, fake-two:desk."
    )
    for _ in range(5):  # a minute each
        clock.advance(minutes=1)
        run_check(signed_in_desk, alerts, clock)
    (still,) = items(alerts)
    assert still["id"] == alert["id"] and still["count"] == 1
    # Read on the phone: the same lost session is still not raised again.
    alerts.mark_read(alert["id"])
    clock.advance(minutes=1)
    run_check(signed_in_desk, alerts, clock)
    assert len(items(alerts)) == 1 and items(alerts)[0]["read"] is True


def test_the_next_lost_session_raises_a_new_alert(
    signed_in_desk: Path, clock: Clock, alerts: AlertStore
) -> None:
    clock.advance(hours=2)
    run_check(signed_in_desk, alerts, clock)
    alerts.mark_read(items(alerts)[0]["id"])
    svc = build(signed_in_desk, clock)

    async def sign_in_again() -> None:
        await svc.auth("fake-two:desk", {"api_key": "public-key-1234", "api_secret": "x" * 12})
        await svc.auth("fake-two:desk", {"otp": OTP_CODE})

    asyncio.run(sign_in_again())
    expire(signed_in_desk, "fake-two", "desk", clock() + timedelta(hours=1))
    clock.advance(hours=3)
    run_check(signed_in_desk, alerts, clock)
    run_check(signed_in_desk, alerts, clock)
    found = items(alerts)
    assert [(a["read"], a["count"]) for a in found] == [(False, 1), (True, 1)]


def test_an_account_that_never_signed_in_raises_nothing(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    build(tmp_path, clock).add_account("fake-two:desk", environment="live")
    clock.advance(days=3)
    assert run_check(tmp_path, alerts, clock) == 0
    assert items(alerts) == []


def test_a_credentials_only_venue_signs_in_again_alone_and_raises_nothing(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    svc = build(tmp_path, clock)
    svc.add_account("fake:main", environment="sandbox", fields=CREDS)
    asyncio.run(svc.auth("fake:main"))
    expire(tmp_path, "fake", "main", clock() + timedelta(hours=1))
    clock.advance(hours=2)
    assert run_check(tmp_path, alerts, clock) == 0
    assert items(alerts) == []


def test_the_check_reads_local_files_and_calls_no_venue(
    signed_in_desk: Path, clock: Clock, alerts: AlertStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("the check reached for a connector or a socket")

    monkeypatch.setattr(Connector, "__init__", refuse)
    monkeypatch.setattr(Connector, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    clock.advance(hours=2)
    assert run_check(signed_in_desk, alerts, clock) == 1
    assert len(items(alerts)) == 1


def test_a_damaged_account_hides_no_other(
    signed_in_desk: Path, clock: Clock, alerts: AlertStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = alert_check._cannot_sign_in_alone

    def picky(document: Any) -> bool:
        if document.account == "desk":
            raise ValueError("damaged")
        return real(document)

    svc = build(signed_in_desk, clock)
    svc.add_account("fake-two:other", environment="live", fields=CREDS)

    async def sign_in() -> None:
        await svc.auth("fake-two:other")
        await svc.auth("fake-two:other", {"otp": OTP_CODE})

    asyncio.run(sign_in())
    expire(signed_in_desk, "fake-two", "other", clock() + timedelta(hours=1))
    monkeypatch.setattr(alert_check, "_cannot_sign_in_alone", picky)
    clock.advance(hours=2)
    found = expired_accounts(signed_in_desk, clock(), {})
    assert [document.key for document in found] == ["fake-two:other"]


def test_the_check_with_no_account_files_does_nothing(
    tmp_path: Path, clock: Clock, alerts: AlertStore
) -> None:
    assert run_check(tmp_path, alerts, clock) == 0
    assert not (tmp_path / "connectors").exists()


# ---------------------------------------------------------------------- the thread


def test_the_thread_checks_at_once_and_again_each_interval_and_stops(
    tmp_path: Path, clock: Clock, alerts: AlertStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Path] = []
    monkeypatch.setattr(alert_check, "check_sessions", lambda home, *rest: calls.append(home))
    thread = AlertCheckThread(tmp_path, alerts, clock=clock, interval=0.01)
    assert thread.running is False
    thread.start()
    thread.start()  # a second start while it runs does nothing
    deadline = time.monotonic() + 10
    while len(calls) < 3 and time.monotonic() < deadline:
        time.sleep(0.005)
    assert len(calls) >= 3
    assert [t.name for t in threading.enumerate()].count("vt-alert-check") == 1
    thread.stop()
    assert thread.running is False
    assert "vt-alert-check" not in [t.name for t in threading.enumerate()]
    seen = len(calls)
    time.sleep(0.05)
    assert len(calls) == seen


def test_the_default_interval_is_60_seconds() -> None:
    assert alert_check.CHECK_SECONDS == 60.0


def test_a_failing_pass_is_logged_once_and_the_loop_goes_on(
    tmp_path: Path,
    clock: Clock,
    alerts: AlertStore,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[int] = []

    def broken(*args: object) -> int:
        calls.append(1)
        raise RuntimeError("the account files are damaged")

    monkeypatch.setattr(alert_check, "check_sessions", broken)
    thread = AlertCheckThread(tmp_path, alerts, clock=clock, interval=0.01)
    with caplog.at_level(logging.WARNING):
        thread.start()
        deadline = time.monotonic() + 10
        while len(calls) < 4 and time.monotonic() < deadline:
            time.sleep(0.005)
        thread.stop()
    assert len(calls) >= 4
    assert caplog.text.count("the alert check failed") == 1


# ---------------------------------------------------------------------- the server


def _settings(home: Path) -> Any:
    return load_settings({"VT_HOME": str(home)}).ensure()


def _wait(done: Callable[[], bool], seconds: float = 15.0) -> None:
    deadline = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < deadline, "the condition was not met in time"
        time.sleep(0.02)


def _threads() -> list[str]:
    return [t.name for t in threading.enumerate()]


def test_the_server_starts_and_stops_the_check_beside_the_scheduler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    server = create_app(_settings(tmp_path), web_dist=tmp_path / "no_ui", scheduler=True)
    with TestClient(server):
        _wait(lambda: "vt-alert-check" in _threads())
        assert "vt-scheduler" in _threads()
    assert "vt-alert-check" not in _threads()
    assert "vt-scheduler" not in _threads()


def test_a_server_without_a_scheduler_starts_no_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    server = create_app(_settings(tmp_path), web_dist=tmp_path / "no_ui", scheduler=False)
    with TestClient(server):
        time.sleep(0.2)
        assert "vt-alert-check" not in _threads()


def test_the_running_server_raises_expired_for_a_lost_session(
    signed_in_desk: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 60 s check, end to end: an account file with an old session, a started server."""
    monkeypatch.delenv("VT_SCHEDULER", raising=False)
    expire(signed_in_desk, "fake-two", "desk", datetime(2020, 1, 1, tzinfo=UTC))
    settings = _settings(signed_in_desk)
    server = create_app(settings, web_dist=signed_in_desk / "no_ui", scheduler=True)
    box = AlertStore(settings.db_path, lambda: datetime.now(UTC))
    with TestClient(server):
        _wait(lambda: len(items(box)) == 1)
        (alert,) = items(box)
        assert alert["details"]["cause"] == "expired"
        assert alert["ref"] == "fake-two:desk"
    assert "vt-alert-check" not in _threads()


# ---------------------------------------------------------------------- the server's service


def _route_args(home: Path) -> tuple[Any, Any]:
    """A request of an application whose service is not built yet, and its context."""
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    return request, SimpleNamespace(settings=_settings(home))


def test_the_route_service_records_a_lost_sign_in_in_the_home(tmp_path: Path) -> None:
    request, ctx = _route_args(tmp_path)
    service = connectors_route.get_service(request, ctx)
    assert connectors_route.get_service(request, ctx) is service
    service.add_account("fake-two:desk", environment="live")
    box = AlertStore(ctx.settings.db_path, lambda: datetime.now(UTC))

    for _ in range(2):
        with pytest.raises(AuthRequired):
            asyncio.run(service.account_snapshot("fake-two:desk"))

    (alert,) = items(box)
    assert (alert["kind"], alert["ref"], alert["count"]) == ("needs_sign_in", "fake-two:desk", 1)
    assert alert["details"]["cause"] == "required"


def test_the_route_service_records_a_halt(tmp_path: Path) -> None:
    request, ctx = _route_args(tmp_path)
    service = connectors_route.get_service(request, ctx)
    service.add_account("fake:main", environment="live")
    service.halt("fake:main", "from the page")

    (alert,) = items(AlertStore(ctx.settings.db_path, lambda: datetime.now(UTC)))
    assert (alert["kind"], alert["severity"]) == ("live_halted", "critical")


def test_a_broker_read_of_an_account_that_lost_its_sign_in_raises_the_alert(
    tmp_path: Path,
) -> None:
    request, ctx = _route_args(tmp_path)
    reader = broker_read_route._reader(request, ctx)
    assert reader._service is connectors_route.get_service(request, ctx)
    reader._service.add_account("fake-two:desk", environment="live")
    (row,) = reader.accounts()

    with pytest.raises(broker_read.Unreadable):
        asyncio.run(reader.snapshot(row["account_id"]))

    (alert,) = items(AlertStore(ctx.settings.db_path, lambda: datetime.now(UTC)))
    assert (alert["kind"], alert["ref"]) == ("needs_sign_in", "fake-two:desk")


# ---------------------------------------------------------------------- the phone's halt


def _pair(client: TestClient, app: Any) -> dict[str, str]:
    state: RemoteState = app.state.remote
    code = state.store.create_code(ttl_seconds=300)
    resp = client.post(
        "/api/v1/remote/pair",
        json={"code": code.code, "device_name": "work phone", "platform": "ios"},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['token']}"}


@pytest.fixture
def phone_home(tmp_path: Path) -> Iterator[tuple[Path, TestClient, dict[str, str], AlertStore]]:
    """A home with a signed-in, enabled live account, and a server a paired phone talks to."""
    home = tmp_path / "home"
    settings = _settings(home)
    plain = ConnectorService(home, store=FileStore(home / "connectors", env={}))
    plain.add_account("fake:main", environment="live", fields=CREDS, caps_currency="USDT")
    asyncio.run(plain.auth("fake:main"))
    plain.enable_live("fake:main", max_order_value="100000", caps_currency="USDT")
    app = create_app(settings, remote=RemoteConfig(name="pc", host="127.0.0.1", port=8765))
    with TestClient(app) as client:
        headers = _pair(client, app)
        yield home, client, headers, AlertStore(settings.db_path, lambda: datetime.now(UTC))


HALT = ["connectors", "halt", "--json", "--reason", "halted from work phone", "--", "fake:main"]


def test_a_halt_from_a_phone_writes_the_halt_file_and_one_alert(
    phone_home: tuple[Path, TestClient, dict[str, str], AlertStore],
) -> None:
    home, client, headers, box = phone_home
    resp = client.post("/api/v1/cli", headers=headers, json={"argv": HALT})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    assert body["schema"] == "vt.connectors.change.v1"
    data = body["data"]
    assert (data["action"], data["key"], data["reason"]) == (
        "halt",
        "fake:main",
        "halted from work phone",
    )
    assert data["account"]["halted"] is True
    assert CREDS["api_secret"] not in resp.text
    assert CREDS["api_key"] not in resp.text
    assert (home / "connectors" / "fake-main.halt").is_file()
    (alert,) = items(box)
    assert alert["kind"] == "live_halted"
    assert alert["severity"] == "critical"
    assert alert["details"] == {
        "account": "fake:main",
        "environment": "LIVE",
        "reason": "halted from work phone",
    }
    # A second halt, or the same call sent again, raises nothing.
    for _ in range(2):
        again = client.post("/api/v1/cli", headers=headers, json={"argv": HALT})
        assert again.status_code == 200 and again.json()["ok"] is True
    (still,) = items(box)
    assert still["id"] == alert["id"] and still["count"] == 1
    # The phone reads it the way the app does.
    listed = client.post(
        "/api/v1/cli", headers=headers, json={"argv": ["alerts", "list", "--json"]}
    ).json()
    assert [a["kind"] for a in listed["data"]["items"]] == ["live_halted"]


def test_a_submit_after_the_phone_halted_is_refused(
    phone_home: tuple[Path, TestClient, dict[str, str], AlertStore],
) -> None:
    home, client, headers, _ = phone_home
    assert client.post("/api/v1/cli", headers=headers, json={"argv": HALT}).status_code == 200
    svc = ConnectorService(home, store=FileStore(home / "connectors", env={}))

    async def submit() -> None:
        with pytest.raises(AccountHalted) as caught:
            await svc.submit("fake:main", BUY, dry_run=False)
        assert caught.value.code == "CONNECTOR_HALTED"
        assert caught.value.details["guard"] == "halt"

    asyncio.run(submit())
    (row,) = svc.audit("fake:main").read()
    assert row["error"]["code"] == "CONNECTOR_HALTED"
    assert row["sent"] is False


@pytest.mark.parametrize(
    "path", ["resume", "enable", "disable", "add", "auth", "remove", "submit", "cancel"]
)
def test_the_phone_still_cannot_start_or_change_an_account(
    phone_home: tuple[Path, TestClient, dict[str, str], AlertStore], path: str
) -> None:
    home, client, headers, box = phone_home
    resp = client.post(
        "/api/v1/cli", headers=headers, json={"argv": ["connectors", path, "--", "fake:main"]}
    )
    assert resp.status_code == 403
    assert resp.json()["error"]["kind"] == "FORBIDDEN_COMMAND"
    assert not (home / "connectors" / "fake-main.halt").exists()
    assert items(box) == []


# ---------------------------------------------------------------------- the replay


EVENTS: list[tuple[str, str]] = [
    ("halt", "fake:main"),
    ("halt", "fake:prod"),
    ("check", ""),
    ("halt", "fake:main"),
]

#: What the home holds after the recorded day, whatever the delivery: (kind, ref, severity, count).
GOLDEN = {
    "halt_files": ["fake-main.halt", "fake-prod.halt"],
    "alerts": [
        ("live_halted", "fake:main", "warning", 1),
        ("live_halted", "fake:prod", "critical", 1),
        ("needs_sign_in", "fake-two:desk", "warning", 1),
    ],
}


def _replay(home: Path, deliver: list[tuple[str, str]]) -> dict[str, Any]:
    """Run ``deliver`` through the real service, store and check on a fresh home."""
    clock = Clock()
    box = AlertStore(home / "data" / "vt.sqlite", clock)
    svc = build(home, clock, box)
    svc.add_account("fake:main", environment="sandbox")
    svc.add_account("fake:prod", environment="live")
    svc.add_account("fake-two:desk", environment="live", fields=CREDS)

    async def sign_in() -> None:
        await svc.auth("fake-two:desk")
        await svc.auth("fake-two:desk", {"otp": OTP_CODE})

    asyncio.run(sign_in())
    expire(home, "fake-two", "desk", clock() + timedelta(minutes=30))
    for name, target in deliver:
        clock.advance(minutes=1)
        if name == "halt":
            svc.halt(target, "replay")
        else:
            check_sessions(home, box, clock, {})
    clock.advance(hours=1)
    check_sessions(home, box, clock, {})  # the account's session is over by now
    found = sorted(items(box), key=lambda a: int(a["id"][3:]))
    return {
        "halt_files": sorted(p.name for p in (home / "connectors").glob("*.halt")),
        "alerts": [(a["kind"], a["ref"], a["severity"], a["count"]) for a in found],
    }


def _mutations() -> dict[str, list[tuple[str, str]]]:
    twice = [event for event in EVENTS for _ in range(2)]
    redelivered: list[tuple[str, str]] = []
    for index, event in enumerate(EVENTS):
        redelivered.extend(EVENTS[max(0, index - 3) : index])
        redelivered.append(event)
    return {"once": list(EVENTS), "duplicate": twice, "redeliver:3": redelivered}


@pytest.mark.parametrize("mutation", ["once", "duplicate", "redeliver:3"])
def test_a_recorded_day_ends_in_the_same_state_however_it_is_delivered(
    tmp_path: Path, mutation: str
) -> None:
    """No halt is lost and no event alerts twice, with every event sent twice or sent again."""
    state = _replay(tmp_path / mutation.replace(":", "_"), _mutations()[mutation])
    assert state == GOLDEN


def test_the_replay_can_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Break the rule on purpose: an alert for every halt makes a duplicate delivery differ."""
    real = ConnectorService.halt

    def always_alert(self: ConnectorService, target: str, reason: str = "") -> dict[str, Any]:
        self.resume(target)  # forget that it was halted, so the second halt looks like a first
        return real(self, target, reason)

    monkeypatch.setattr(ConnectorService, "halt", always_alert)
    state = _replay(tmp_path / "broken", _mutations()["duplicate"])
    assert state != GOLDEN
