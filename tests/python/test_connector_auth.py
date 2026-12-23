"""The persisted auth step machine: pending steps, expiry, input rules and ensure_authenticated."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import Coroutine, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, ClassVar, TypeVar

import httpx
import pytest

from vector_trading.connectors.auth import (
    AuthMachine,
    ResendUnsupported,
    can_resend,
    credential_only_plan,
    resend_inputs,
    try_sign_in,
)
from vector_trading.connectors.base import Connector
from vector_trading.connectors.credentials import AccountDocument, MemoryStore, PendingStep
from vector_trading.connectors.errors import (
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    RateLimited,
)
from vector_trading.connectors.fake import OTP_CODE, FakeConnector, FakeOtpConnector
from vector_trading.connectors.models import AuthKind, AuthStep, ConnectorConfig, Environment
from vector_trading.connectors.venues.dnse.base import CREDENTIALS_STEP as DNSE_CREDENTIALS
from vector_trading.connectors.venues.dnse.base import OTP_STEP as DNSE_OTP
from vector_trading.connectors.venues.dnse.sandbox import DnseSandbox
from vector_trading.connectors.venues.dnse.testing import OTP_CODE as DNSE_CODE
from vector_trading.connectors.venues.dnse.testing import ContractCase as DnseCase
from vector_trading.connectors.venues.dnse.testing import DnseMock

T = TypeVar("T")
MARKER = "S3CR3T-MARKER-a91c"
T0 = datetime(2026, 11, 24, 9, 0, tzinfo=UTC)
CREDS = {"api_key": "public-key-1234", "api_secret": f"secret-{MARKER}"}


class Clock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


def run(coro: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(coro)


def _document(connector: str = "fake", **changes: Any) -> AccountDocument:
    base: dict[str, Any] = {
        "connector": connector,
        "account": "main",
        "environment": Environment.SANDBOX,
        "created_at": T0,
        "updated_at": T0,
    }
    base.update(changes)
    return AccountDocument(**base)


def _connect(cls: type[Connector], clock: Clock, fields: dict[str, str] | None = None) -> Connector:
    config = ConnectorConfig(
        connector_id=cls.id, account="main", environment=Environment.SANDBOX, fields=fields or {}
    )
    connector = cls(config, clock=clock)
    run(connector.connect())
    return connector


class CountingOtp(FakeOtpConnector):
    """fake-otp that counts auth() calls and can report a successful refresh()."""

    refresh_result = False

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.auth_calls = 0
        self.refresh_calls = 0

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        self.auth_calls += 1
        return await super().auth(inputs)

    async def refresh(self) -> bool:
        self.refresh_calls += 1
        if self.refresh_result:
            self._mark_authenticated()
        return self.refresh_result


class CountingFake(FakeConnector):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.auth_calls = 0
        self.refresh_calls = 0

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        self.auth_calls += 1
        return await super().auth(inputs)

    async def refresh(self) -> bool:
        self.refresh_calls += 1
        return False


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store() -> MemoryStore:
    return MemoryStore()


@pytest.fixture
def machine(store: MemoryStore, clock: Clock) -> AuthMachine:
    return AuthMachine(store, clock)


# ---------------------------------------------------------------------- advance


def test_credentials_only_plan_completes_and_stores_fields(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    connector = _connect(FakeConnector, clock)
    step, document = run(machine.advance(connector, _document(), CREDS))
    assert step is None
    assert connector.authenticated
    assert document.authenticated_at == T0
    assert document.pending is None
    assert document.fields == CREDS
    assert document.session["method"] == "credentials"
    assert store.load("fake", "main") == document


def test_otp_plan_persists_the_pending_step_and_resumes_in_a_new_connector(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    first = _connect(FakeOtpConnector, clock)
    step, document = run(machine.advance(first, _document("fake-otp"), CREDS))
    assert step is not None and step.id == "otp"
    assert step.expires_at == T0 + timedelta(minutes=5)
    stored = store.load("fake-otp", "main")
    assert stored is not None
    assert stored.pending == PendingStep("otp", T0, T0 + timedelta(minutes=5))
    assert stored.authenticated_at is None
    assert stored.fields == CREDS

    # Another process: a fresh connector that never saw the credentials step.
    clock.advance(minutes=2)
    second = _connect(FakeOtpConnector, clock, fields=dict(stored.fields))
    assert second.next_step() is not None and second.next_step().id == "credentials"  # type: ignore[union-attr]
    step, document = run(machine.advance(second, stored, {"otp": OTP_CODE}))
    assert step is None
    assert second.authenticated
    assert document.pending is None
    assert document.authenticated_at == T0 + timedelta(minutes=2)
    assert "otp" not in document.fields
    assert OTP_CODE not in json.dumps(document.to_storage())


def test_an_expired_pending_step_raises_and_clears_pending(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    connector = _connect(FakeOtpConnector, clock)
    run(machine.advance(connector, _document("fake-otp"), CREDS))
    clock.advance(minutes=6)
    stored = store.load("fake-otp", "main")
    assert stored is not None
    with pytest.raises(ChallengeExpired):
        run(machine.advance(_connect(FakeOtpConnector, clock), stored, {"otp": OTP_CODE}))
    cleared = store.load("fake-otp", "main")
    assert cleared is not None and cleared.pending is None

    # The plan restarts at the credentials step.
    step, _ = run(machine.advance(_connect(FakeOtpConnector, clock), cleared, CREDS))
    assert step is not None and step.id == "otp"


def test_an_expiry_raised_by_the_connector_also_clears_pending(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    connector = _connect(FakeOtpConnector, clock)
    _, document = run(machine.advance(connector, _document("fake-otp"), CREDS))
    # The venue's own clock says expired while the stored expiry is still in the future.
    connector.transport.expire_challenge()  # type: ignore[attr-defined]
    with pytest.raises(ChallengeExpired):
        run(machine.advance(connector, document, {"otp": OTP_CODE}))
    cleared = store.load("fake-otp", "main")
    assert cleared is not None and cleared.pending is None
    assert connector.next_step().id == "credentials"  # type: ignore[union-attr]


def test_an_extra_key_is_connector_config_and_changes_nothing(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    connector = _connect(FakeConnector, clock)
    with pytest.raises(ConnectorConfigError) as caught:
        run(machine.advance(connector, _document(), {**CREDS, "otp": "123456"}))
    assert caught.value.details["field"] == "otp"
    assert store.load("fake", "main") is None
    assert not connector.authenticated


def test_a_missing_required_field_names_it(machine: AuthMachine, clock: Clock) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        run(machine.advance(_connect(FakeConnector, clock), _document(), {"api_key": "k"}))
    assert caught.value.details["field"] == "api_secret"


def test_a_value_off_the_field_pattern_is_refused(machine: AuthMachine, clock: Clock) -> None:
    connector = _connect(FakeOtpConnector, clock)
    _, document = run(machine.advance(connector, _document("fake-otp"), CREDS))
    with pytest.raises(ConnectorConfigError) as caught:
        run(machine.advance(connector, document, {"otp": "12ab"}))
    assert caught.value.details["field"] == "otp"
    assert "12ab" not in str(caught.value)


def test_a_rejected_secret_is_not_stored(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    original = _document(fields=CREDS)
    store.save(original)
    # The fake rejects the secret 'wrong'; the marker rides in the rejected input's key.
    rejected_marker = "REJECTED-MARKER-5e2b"
    rejected = {"api_key": f"key-{rejected_marker}", "api_secret": "wrong"}
    with pytest.raises(AuthFailed) as caught:
        run(machine.advance(_connect(FakeConnector, clock), original, rejected))
    stored = store.load("fake", "main")
    assert stored == original
    assert stored is not None
    assert rejected_marker not in json.dumps(stored.to_storage())
    for text in (str(caught.value), repr(caught.value), json.dumps(caught.value.details)):
        assert rejected_marker not in text
        assert MARKER not in text


def test_a_wrong_code_keeps_the_pending_step(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    connector = _connect(FakeOtpConnector, clock)
    run(machine.advance(connector, _document("fake-otp"), CREDS))
    stored = store.load("fake-otp", "main")
    assert stored is not None
    with pytest.raises(AuthFailed):
        run(machine.advance(connector, stored, {"otp": "000000"}))
    again = store.load("fake-otp", "main")
    assert again is not None and again.pending is not None and again.pending.step_id == "otp"
    step, _ = run(machine.advance(connector, again, {"otp": OTP_CODE}))
    assert step is None


def test_the_credentials_step_falls_back_on_stored_fields_and_overrides(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    document = _document(fields={"api_key": "public-key-1234"})
    env_secret = f"env-{MARKER}"
    step, document = run(
        machine.advance(
            _connect(FakeConnector, clock), document, {}, overrides={"api_secret": env_secret}
        )
    )
    assert step is None
    assert document.fields == {"api_key": "public-key-1234"}  # the env value is never stored
    stored = store.load("fake", "main")
    assert stored is not None
    assert env_secret not in json.dumps(stored.to_storage())


def test_new_inputs_on_an_authenticated_session_authenticate_again(
    machine: AuthMachine, clock: Clock
) -> None:
    connector = _connect(FakeConnector, clock)
    _, document = run(machine.advance(connector, _document(), CREDS))
    assert run(machine.advance(connector, document, {})) == (None, document)
    with pytest.raises(AuthFailed):
        run(machine.advance(connector, document, {"api_key": "k", "api_secret": "wrong"}))
    assert not connector.authenticated


def test_a_stored_pending_step_the_plan_no_longer_has_restarts(
    machine: AuthMachine, clock: Clock
) -> None:
    document = _document(pending=PendingStep("gone", T0, None))
    step, document = run(machine.advance(_connect(FakeConnector, clock), document, CREDS))
    assert step is None
    assert document.pending is None


# ---------------------------------------------------------------------- ensure_authenticated


def test_plan_shapes() -> None:
    clock = Clock()
    assert credential_only_plan(_connect(FakeConnector, clock))
    assert not credential_only_plan(_connect(FakeOtpConnector, clock))


def test_a_live_session_on_a_credentials_plan_is_restored_without_input(
    machine: AuthMachine, clock: Clock
) -> None:
    document = _document(fields=CREDS, authenticated_at=T0, session={"expires_at": None})
    connector = _connect(CountingFake, clock, fields=CREDS)
    result = run(machine.ensure_authenticated(connector, document))
    assert connector.authenticated
    assert result == document
    assert connector.auth_calls == 1  # type: ignore[attr-defined]
    assert connector.refresh_calls == 0  # type: ignore[attr-defined]


def test_an_expired_session_is_not_replayed_it_tries_refresh(
    machine: AuthMachine, clock: Clock
) -> None:
    document = _document(
        fields=CREDS, authenticated_at=T0, session={"expires_at": "2026-11-24T08:00:00Z"}
    )
    connector = _connect(CountingFake, clock, fields=CREDS)
    with pytest.raises(AuthRequired) as caught:
        run(machine.ensure_authenticated(connector, document))
    assert connector.auth_calls == 0  # type: ignore[attr-defined]
    assert connector.refresh_calls == 1  # type: ignore[attr-defined]
    assert caught.value.details["step"]["id"] == "credentials"


def test_an_interactive_plan_is_never_replayed(machine: AuthMachine, clock: Clock) -> None:
    document = _document("fake-otp", fields=CREDS, authenticated_at=T0)
    connector = _connect(CountingOtp, clock, fields=CREDS)
    with pytest.raises(AuthRequired) as caught:
        run(machine.ensure_authenticated(connector, document))
    assert connector.auth_calls == 0  # type: ignore[attr-defined]
    assert connector.refresh_calls == 1  # type: ignore[attr-defined]
    assert caught.value.details["step"]["id"] == "credentials"
    assert MARKER not in json.dumps(caught.value.details)


def test_a_successful_refresh_records_authenticated_at(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    clock.advance(hours=3)
    document = _document("fake-otp", fields=CREDS, authenticated_at=T0)

    class Refreshing(CountingOtp):
        refresh_result = True

    connector = _connect(Refreshing, clock, fields=CREDS)
    result = run(machine.ensure_authenticated(connector, document))
    assert connector.authenticated
    assert result.authenticated_at == T0 + timedelta(hours=3)
    assert result.session["method"] == "refresh"
    assert store.load("fake-otp", "main") == result
    assert connector.auth_calls == 0  # type: ignore[attr-defined]


def test_auth_required_carries_the_pending_step(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    run(machine.advance(_connect(FakeOtpConnector, clock), _document("fake-otp"), CREDS))
    stored = store.load("fake-otp", "main")
    assert stored is not None
    with pytest.raises(AuthRequired) as caught:
        run(machine.ensure_authenticated(_connect(FakeOtpConnector, clock), stored))
    step = caught.value.details["step"]
    assert step["id"] == "otp"
    assert step["expires_at"] == "2026-11-24T09:05:00Z"


def test_an_expired_pending_step_is_cleared_by_ensure_authenticated(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    run(machine.advance(_connect(FakeOtpConnector, clock), _document("fake-otp"), CREDS))
    clock.advance(minutes=10)
    stored = store.load("fake-otp", "main")
    assert stored is not None
    with pytest.raises(AuthRequired) as caught:
        run(machine.ensure_authenticated(_connect(FakeOtpConnector, clock), stored))
    assert caught.value.details["step"]["id"] == "credentials"
    cleared = store.load("fake-otp", "main")
    assert cleared is not None and cleared.pending is None


def test_stored_credentials_rejected_by_the_venue_clear_the_session(
    machine: AuthMachine, store: MemoryStore, clock: Clock
) -> None:
    document = _document(fields={"api_key": "k", "api_secret": "wrong"}, authenticated_at=T0)
    with pytest.raises(AuthFailed):
        run(machine.ensure_authenticated(_connect(FakeConnector, clock), document))
    stored = store.load("fake", "main")
    assert stored is not None and stored.authenticated_at is None


def test_an_authenticated_connector_needs_nothing(machine: AuthMachine, clock: Clock) -> None:
    connector = _connect(CountingFake, clock)
    run(connector.auth(CREDS))
    document = _document()
    assert run(machine.ensure_authenticated(connector, document)) is document
    assert connector.refresh_calls == 0  # type: ignore[attr-defined]


# ---------------------------------------------------------------------- one sign-in, kept nowhere


def test_try_sign_in_signs_in_and_touches_no_store(clock: Clock) -> None:
    connector = _connect(FakeConnector, clock)
    assert run(try_sign_in(connector, CREDS)) is None
    assert connector.authenticated


def test_try_sign_in_returns_the_challenge_a_plan_asks_for_next(clock: Clock) -> None:
    connector = _connect(FakeOtpConnector, clock)
    step = run(try_sign_in(connector, CREDS))
    assert step is not None
    assert (step.id, step.kind) == ("otp", AuthKind.CHALLENGE)
    assert not connector.authenticated


def test_try_sign_in_starts_at_the_credentials_step_even_when_signed_in(clock: Clock) -> None:
    connector = _connect(CountingFake, clock)
    run(connector.auth(CREDS))
    with pytest.raises(AuthFailed) as caught:
        run(try_sign_in(connector, {**CREDS, "api_secret": "wrong"}))
    assert MARKER not in str(caught.value)
    assert not connector.authenticated


def test_try_sign_in_refuses_an_unknown_field_without_its_value(clock: Clock) -> None:
    connector = _connect(CountingFake, clock)
    with pytest.raises(ConnectorConfigError) as caught:
        run(try_sign_in(connector, {**CREDS, "extra": MARKER}))
    assert caught.value.details["field"] == "extra"
    assert MARKER not in str(caught.value)
    assert connector.auth_calls == 0  # type: ignore[attr-defined]


def test_try_sign_in_names_a_missing_field(clock: Clock) -> None:
    connector = _connect(FakeConnector, clock)
    with pytest.raises(ConnectorConfigError) as caught:
        run(try_sign_in(connector, {"api_key": "public-key-1234"}))
    assert caught.value.details["field"] == "api_secret"


# ---------------------------------------------------------------------- resend


def test_a_step_with_an_optional_code_can_be_resent() -> None:
    assert can_resend(DNSE_OTP)
    assert not can_resend(DNSE_CREDENTIALS)
    assert not can_resend(FakeOtpConnector.auth_steps[1])
    assert not can_resend(FakeConnector.auth_steps[0])


def test_resend_inputs_take_the_way_and_its_default_never_a_code() -> None:
    assert resend_inputs(DNSE_OTP, {}) == {"otp_type": "email_otp"}
    assert resend_inputs(DNSE_OTP, {"otp_type": "smart_otp"}) == {"otp_type": "smart_otp"}
    with pytest.raises(ConnectorConfigError) as caught:
        resend_inputs(DNSE_OTP, {"passcode": "123456"})
    assert caught.value.details["field"] == "passcode"
    assert "123456" not in str(caught.value)


def test_resend_on_a_step_without_an_optional_code_is_unsupported() -> None:
    with pytest.raises(ResendUnsupported) as caught:
        resend_inputs(FakeOtpConnector.auth_steps[1], {})
    error = caught.value
    assert error.code == "RESEND_UNSUPPORTED"
    assert error.exit_code == 1
    assert error.details == {"step": "otp"}


# ---------------------------------------------------------------------- the account lock


class Lock:
    """The account lock a service hands the machine, recording who holds it and when."""

    def __init__(self) -> None:
        self.held = False
        self.entries: list[tuple[str, str]] = []

    @contextlib.contextmanager
    def __call__(self, connector: str, account: str) -> Iterator[None]:
        assert not self.held
        self.held = True
        self.entries.append((connector, account))
        try:
            yield
        finally:
            self.held = False


class LockWatchingOtp(FakeOtpConnector):
    lock: ClassVar[Lock]
    seen: ClassVar[list[bool]]

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        self.seen.append(self.lock.held)
        return await super().auth(inputs)


def test_each_save_holds_the_lock_and_the_venue_call_does_not(
    store: MemoryStore, clock: Clock
) -> None:
    lock = Lock()
    venue = type("Watching", (LockWatchingOtp,), {"lock": lock, "seen": []})
    machine = AuthMachine(store, clock, locked=lock)
    store.save(_document("fake-otp"))
    connector = _connect(venue, clock)
    step, document = run(machine.advance(connector, _document("fake-otp"), CREDS))
    assert step is not None and step.id == "otp"
    step, document = run(machine.advance(connector, document, {"otp": OTP_CODE}))
    assert step is None and document.authenticated_at == T0
    assert venue.seen == [False, False]
    assert lock.entries == [("fake-otp", "main"), ("fake-otp", "main")]


def test_a_save_applies_its_change_to_the_stored_document(store: MemoryStore, clock: Clock) -> None:
    """Another command changed the document after this one read it: both changes stay."""
    machine = AuthMachine(store, clock, locked=Lock())
    read_before = _document()
    store.save(replace(read_before, live_enabled=True, max_order_value=Decimal("500")))
    clock.advance(minutes=1)
    step, document = run(machine.advance(_connect(FakeConnector, clock), read_before, CREDS))
    assert step is None
    stored = store.load("fake", "main")
    assert stored is not None and stored == document
    assert (stored.live_enabled, stored.max_order_value) == (True, Decimal("500"))
    assert stored.authenticated_at == T0 + timedelta(minutes=1)
    assert stored.fields == CREDS


def test_a_refused_lock_saves_nothing(store: MemoryStore, clock: Clock) -> None:
    @contextlib.contextmanager
    def busy(connector: str, account: str) -> Iterator[None]:
        raise RateLimited("another call is using account 'fake:main'.", retry_after=1)
        yield

    machine = AuthMachine(store, clock, locked=busy)
    store.save(_document())
    with pytest.raises(RateLimited):
        run(machine.advance(_connect(FakeConnector, clock), _document(), CREDS))
    assert store.load("fake", "main") == _document()


# ---------------------------------------------------------------------- the DNSE sandbox


def test_the_dnse_sandbox_signs_in_on_its_host_with_the_typed_code_only() -> None:
    """The sandbox's OTP is simulated, yet nothing fills the code in: no code typed, none sent."""
    mock = DnseMock()
    sent: list[tuple[str, str, bytes]] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append((request.method, str(request.url), request.content))
        return mock.handler(request)

    config = ConnectorConfig(
        connector_id="dnse-sandbox",
        account="main",
        environment=Environment.SANDBOX,
        fields=DnseCase().credentials(),
    )
    host = "https://sb-openapi.dnse.com.vn"

    async def sign_in() -> None:
        async with httpx.AsyncClient(
            base_url=DnseSandbox.base_urls[Environment.SANDBOX],
            transport=httpx.MockTransport(answer),
        ) as http:
            connector = DnseSandbox(config, http=http, clock=mock.clock)
            await connector.connect()
            step = await connector.auth(DnseCase().credentials())
            assert step is not None and step.id == "otp"
            assert [spec.default for spec in step.fields if spec.name == "passcode"] == [None]
            with pytest.raises(ConnectorConfigError) as caught:
                await connector.auth({"otp_type": "smart_otp"})
            assert caught.value.details["field"] == "passcode"
            assert len(sent) == 1
            assert await connector.auth({"otp_type": "email_otp", "passcode": DNSE_CODE}) is None
            expires = connector.session_expires_at
            assert expires is not None and expires - mock.clock() == timedelta(hours=8)

    run(sign_in())
    assert [(method, url) for method, url, _ in sent] == [
        ("GET", f"{host}/accounts"),
        ("POST", f"{host}/registration/trading-token"),
    ]
    assert json.loads(sent[1][2]) == {"otpType": "email_otp", "passcode": DNSE_CODE}
