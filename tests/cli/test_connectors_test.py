"""``connectors test``, ``connectors add --verify`` and ``connectors auth --resend`` (UX11-14).

The fields go on standard input only. ``test`` keeps nothing; ``add --verify`` saves only after
the venue accepted the credentials; ``--resend`` asks the venue for a new code where its pending
step allows one. Every path is scanned for the secret: the argv, the logs, every file of the
home, and the gateway's ``jobs.sqlite3`` with its WAL.
"""

import json
import logging
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from fastapi.testclient import TestClient
from python.order_double import OrderDouble, Recording, no_sockets, order_double

from vector_trading.connectors import registry
from vector_trading.connectors.fake import OTP_CODE, FakeOtpConnector
from vector_trading.connectors.models import AuthKind, AuthStep, Environment, FieldKind, FieldSpec
from vector_trading.server.app import create_app
from vector_trading.services.settings import load_settings

MARKER = "MARKER-t3st-s3cr3t-5e2a"
CREDENTIALS = json.dumps({"api_key": "key-0123456789", "api_secret": MARKER})
WRONG = json.dumps({"api_key": "key-0123456789", "api_secret": "wrong"})

Out = Any
Pbt = Callable[..., Out]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name in ("VT_CANCEL_FILE", "VT_HOME"):
            monkeypatch.delenv(name)


def document(out: Out) -> dict[str, Any]:
    found: dict[str, Any] = json.loads(out.stdout)
    assert out.stdout.count("\n") == 1, out.stdout
    return found


def ok(out: Out) -> dict[str, Any]:
    found = document(out)
    assert out.code == 0 and found["ok"] is True, out.stdout + out.stderr
    data: dict[str, Any] = found["data"]
    return data


def failed(out: Out, code: str) -> dict[str, Any]:
    found = document(out)
    assert found["ok"] is False, found
    assert found["error"]["code"] == code, found
    assert out.code != 0
    error: dict[str, Any] = found["error"]
    return error


def files(home: Path) -> dict[str, bytes]:
    return {
        path.relative_to(home).as_posix(): path.read_bytes()
        for path in sorted(home.rglob("*"))
        if path.is_file()
    }


def holding(home: Path, secret: str) -> list[str]:
    return [name for name, data in files(home).items() if secret.encode() in data]


def accounts(pbt: Pbt) -> list[str]:
    return [row["key"] for row in ok(pbt("connectors", "accounts", "--json"))["accounts"]]


# -- connectors test ------------------------------------------------------------------------------


def test_a_test_signs_in_and_keeps_nothing(
    pbt: Pbt, home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    before = files(home)
    out = pbt("connectors", "test", "fake", "--fields-file", "-", "--json", input=CREDENTIALS)
    assert document(out)["schema"] == "vt.connectors.test.v1"
    assert ok(out) == {
        "connector": "fake",
        "environment": "SANDBOX",
        "account": "test",
        "accepted": True,
        "authenticated": True,
        "step": None,
        "kept": False,
    }
    assert files(home) == before
    assert not (home / "connectors").exists()
    assert MARKER not in out.stdout + out.stderr + caplog.text
    assert accounts(pbt) == []


def test_a_test_of_a_plan_with_a_code_stops_at_the_code(pbt: Pbt, home: Path) -> None:
    before = files(home)
    out = pbt("connectors", "test", "fake-otp", "--fields-file", "-", "--json", input=CREDENTIALS)
    data = ok(out)
    assert (data["accepted"], data["authenticated"], data["kept"]) == (True, False, False)
    assert data["step"]["id"] == "otp"
    assert files(home) == before


def test_a_refused_test_says_so_and_keeps_nothing(pbt: Pbt, home: Path) -> None:
    before = files(home)
    out = pbt("connectors", "test", "fake", "--fields-file", "-", "--json", input=WRONG)
    failed(out, "CONNECTOR_AUTH_FAILED")
    assert files(home) == before


def test_a_test_on_a_pipe_names_the_missing_fields(pbt: Pbt) -> None:
    out = pbt("connectors", "test", "fake", "--json")
    error = failed(out, "CONNECTOR_CONFIG")
    assert error["details"]["missing"] == ["api_key", "api_secret"]


def test_a_test_refuses_an_unknown_field_without_echoing_it(pbt: Pbt) -> None:
    fields = json.dumps({"api_key": "key-0123456789", "api_secret": "s", "other": MARKER})
    out = pbt("connectors", "test", "fake", "--fields-file", "-", "--json", input=fields)
    assert failed(out, "CONNECTOR_CONFIG")["details"]["field"] == "other"
    assert MARKER not in out.stdout + out.stderr


def test_a_test_text_says_nothing_was_kept(pbt: Pbt) -> None:
    out = pbt("connectors", "test", "fake-otp", "--fields-file", "-", input=CREDENTIALS)
    assert out.code == 0, out.stderr
    assert "accepted the credentials" in out.stdout
    assert "Nothing was kept" in out.stdout
    assert MARKER not in out.stdout + out.stderr


def test_a_test_in_its_own_process_leaves_no_secret_anywhere(home: Path) -> None:
    vth = str(Path(sys.executable).parent / "vth")
    argv = [vth, "connectors", "test", "fake", "--fields-file", "-", "--json", "--home", str(home)]
    environ = {key: value for key, value in os.environ.items() if not key.startswith("VT_")}
    done = subprocess.run(
        argv, input=CREDENTIALS, capture_output=True, text=True, env=environ, timeout=600
    )
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(done.stdout)["data"]["accepted"] is True
    assert MARKER not in " ".join(argv) + done.stdout + done.stderr
    assert holding(home, MARKER) == []


# -- through the gateway: argv, logs, the job registry and its WAL --------------------------------


@pytest.fixture
def gateway(home: Path) -> Iterator[TestClient]:
    app = create_app(load_settings({"VT_HOME": str(home)}), web_dist=home / "no_ui")
    with TestClient(app) as client:
        yield client


def call(client: TestClient, argv: list[str], stdin: str, request_id: str) -> dict[str, Any]:
    """A gateway call with a request id, so the job registry keeps a row of it."""
    body = {"argv": [*argv, "--json"], "stdin": stdin, "request_id": request_id}
    reply = client.post("/api/v1/cli", json=body)
    assert reply.status_code == 200, reply.text
    body: dict[str, Any] = reply.json()
    return body


def registry_bytes(home: Path) -> bytes:
    found = sorted(home.rglob("jobs.sqlite3*"))
    assert found, "the gateway kept no job registry"
    return b"".join(path.read_bytes() for path in found)


def test_the_gateway_keeps_the_fields_nowhere(
    gateway: TestClient, home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    test = ["connectors", "test", "fake", "--fields-file", "-"]
    assert call(gateway, test, CREDENTIALS, "req-test-1")["data"]["accepted"] is True
    assert call(gateway, test, WRONG, "req-test-2")["error"]["code"] == "CONNECTOR_AUTH_FAILED"
    add = ["connectors", "add", "fake", "--account", "main", "--verify", "--fields-file", "-"]
    added = call(gateway, add, CREDENTIALS, "req-add-1")
    assert added["data"]["account"]["authenticated_at"] is not None
    assert not (home / "connectors" / "fake-test.enc").exists()
    raw = registry_bytes(home)
    assert MARKER.encode() not in raw
    assert b"wrong" not in raw
    [path] = sorted(home.rglob("jobs.sqlite3"))
    with sqlite3.connect(path) as conn:
        rows = conn.execute("SELECT command, argv, stdin FROM jobs ORDER BY created").fetchall()
    assert [row[0] for row in rows] == ["connectors test", "connectors test", "connectors add"]
    assert all(row[2] is None for row in rows)
    assert all(MARKER not in (row[1] or "") for row in rows)
    assert MARKER not in caplog.text
    # The one file that holds it is the encrypted account, which does not hold it in clear.
    assert holding(home, MARKER) == []


# -- connectors add --verify ----------------------------------------------------------------------


def verify(pbt: Pbt, connector: str = "fake", fields: str = CREDENTIALS) -> Out:
    return pbt(
        "connectors", "add", connector, "--account", "main", "--verify",
        "--fields-file", "-", "--json", input=fields,
    )  # fmt: skip


def test_add_verify_saves_a_signed_in_account(pbt: Pbt, home: Path) -> None:
    data = ok(verify(pbt))
    assert data["action"] == "add"
    assert data["account"]["authenticated_at"] is not None
    assert data["step"] is None
    assert accounts(pbt) == ["fake:main"]
    assert holding(home, MARKER) == []
    events = (home / "connectors" / "fake-main.events.jsonl").read_text().splitlines()
    assert [json.loads(line)["kind"] for line in events] == ["sign_in"]


def test_add_verify_refused_by_the_venue_saves_nothing(pbt: Pbt, home: Path) -> None:
    failed(verify(pbt, fields=WRONG), "CONNECTOR_AUTH_FAILED")
    assert accounts(pbt) == []
    assert not list(home.rglob("*.enc"))
    assert not list(home.rglob("*.events.jsonl"))


def test_add_verify_of_a_plan_with_a_code_saves_the_waiting_step(pbt: Pbt) -> None:
    data = ok(verify(pbt, "fake-otp"))
    assert data["step"]["id"] == "otp"
    assert data["account"]["pending"]["step_id"] == "otp"
    out = pbt("connectors", "auth", "fake-otp:main", "--field", f"otp={OTP_CODE}", "--json")
    assert ok(out)["authenticated"] is True


def test_add_verify_refuses_a_taken_name_before_any_sign_in(pbt: Pbt) -> None:
    ok(verify(pbt))
    error = failed(verify(pbt, fields=WRONG), "CONNECTOR_CONFIG")
    assert "already exists" in error["message"]


def test_add_verify_text_names_the_next_step(pbt: Pbt) -> None:
    out = pbt(
        "connectors", "add", "fake-otp", "--account", "main", "--verify", "--fields-file", "-",
        input=CREDENTIALS,
    )  # fmt: skip
    assert out.code == 0, out.stderr
    assert "otp" in out.stdout
    assert MARKER not in out.stdout + out.stderr


# -- connectors auth --resend ---------------------------------------------------------------------

_SEND_STEP = AuthStep(
    id="otp",
    kind=AuthKind.CHALLENGE,
    title="Emailed code",
    description="Submit with no code to have a code sent; then submit the code.",
    fields=(
        FieldSpec(
            name="way",
            label="Way",
            kind=FieldKind.SELECT,
            options=("email", "sms"),
            default="email",
        ),
        FieldSpec(
            name="otp",
            label="Code",
            kind=FieldKind.OTP,
            required=False,
            pattern=r"^[0-9]{6}$",
        ),
    ),
)


class SendingFake(FakeOtpConnector):
    """fake-otp whose code is sent on request: the code field is optional, as DNSE email_otp."""

    id = "fake-send"
    name = "Fake sending connector"
    auth_steps: ClassVar[tuple[AuthStep, ...]] = (
        FakeOtpConnector.auth_steps[0],
        _SEND_STEP,
        FakeOtpConnector.auth_steps[2],
    )
    sent: ClassVar[list[str]] = []

    def _challenge(self) -> AuthStep:
        return replace(_SEND_STEP, expires_at=self.now() + timedelta(minutes=5))

    async def auth(self, inputs: dict[str, str]) -> AuthStep | None:
        pending = self.next_step()
        if pending is not None and pending.kind is AuthKind.CHALLENGE and not inputs.get("otp"):
            type(self).sent.append(inputs["way"])
            challenge = self._challenge()
            self.set_pending(challenge)
            return challenge
        step = await super().auth(inputs)
        if step is None:
            return None
        challenge = self._challenge()
        self.set_pending(challenge)
        return challenge


@pytest.fixture
def sending(monkeypatch: pytest.MonkeyPatch) -> type[SendingFake]:
    for environment in (Environment.SANDBOX, Environment.LIVE):
        monkeypatch.setitem(registry._REGISTRY, ("fake-send", environment), SendingFake)
    monkeypatch.setattr(SendingFake, "sent", [])
    return SendingFake


def waiting(pbt: Pbt, connector: str) -> None:
    ok(verify(pbt, connector))


def test_resend_asks_the_venue_for_a_new_code(pbt: Pbt, sending: type[SendingFake]) -> None:
    waiting(pbt, "fake-send")
    sent = pbt("connectors", "auth", "fake-send:main", "--resend", "--json")
    first = document(sent)["data"]
    assert sent.code == 6  # a code is needed: a result, with an exit code of its own
    assert first["step"]["id"] == "otp"
    assert first["authenticated"] is False
    again = pbt("connectors", "auth", "fake-send:main", "--resend", "--field", "way=sms", "--json")
    assert again.code == 6 and document(again)["ok"] is True
    assert sending.sent == ["email", "sms"]
    code = json.dumps({"way": "sms", "otp": OTP_CODE})
    out = pbt("connectors", "auth", "fake-send:main", "--fields-file", "-", "--json", input=code)
    assert ok(out)["authenticated"] is True


def test_resend_sends_no_code(pbt: Pbt, sending: type[SendingFake]) -> None:
    waiting(pbt, "fake-send")
    out = pbt(
        "connectors", "auth", "fake-send:main", "--resend", "--field", f"otp={OTP_CODE}", "--json"
    )
    assert failed(out, "CONNECTOR_CONFIG")["details"]["field"] == "otp"
    assert sending.sent == []


def test_resend_with_no_code_waiting_says_so(pbt: Pbt, sending: type[SendingFake]) -> None:
    pbt(
        "connectors", "add", "fake-send", "--account", "main", "--fields-file", "-", "--json",
        input=CREDENTIALS,
    )  # fmt: skip
    error = failed(
        pbt("connectors", "auth", "fake-send:main", "--resend", "--json"), "CONNECTOR_CONFIG"
    )
    assert error["details"]["field"] == "resend"
    assert sending.sent == []


def test_resend_where_the_venue_cannot_is_unsupported(pbt: Pbt) -> None:
    waiting(pbt, "fake-otp")
    before = ok(pbt("connectors", "accounts", "--json"))["accounts"]
    out = pbt("connectors", "auth", "fake-otp:main", "--resend", "--json")
    error = failed(out, "RESEND_UNSUPPORTED")
    assert error["details"] == {"step": "otp"}
    assert ok(pbt("connectors", "accounts", "--json"))["accounts"] == before


@pytest.mark.parametrize("command", ["test", "add"])
@pytest.mark.parametrize("posts", [False, True], ids=["reads", "posts"])
def test_a_trial_sign_in_uses_the_cores_client(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch, command: str, posts: bool
) -> None:
    """``connectors test`` and ``add --verify`` give a connector without the right a client that
    sends ``GET`` only, to its own host."""

    async def auth(self: OrderDouble, inputs: dict[str, str]) -> Any:
        await self._send("POST", "/session")
        return await OrderDouble.auth(self, inputs)

    cls = order_double("another-venue", **({"auth": auth} if posts else {}))
    cls.built = []
    monkeypatch.setattr(registry, "_builtins", lambda: (cls,))
    seen = Recording()

    async def answer(_: Any, request: httpx.Request) -> httpx.Response:
        return await seen.handle_async_request(request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)
    no_sockets(monkeypatch)
    registry.clear()
    more = ("--account", "main", "--env", "live", "--verify") if command == "add" else ()
    try:
        out = pbt(
            "connectors", command, "another-venue", *more, "--fields-file", "-", "--json",
            input=CREDENTIALS,
        )  # fmt: skip
    finally:
        registry.clear()
    assert seen.requests and seen.writes == []
    assert {url.split("/")[2] for _, url in seen.requests} == {"live.example.com"}
    assert cls.network.requests == [], "the connector opened no client of its own"
    if posts:
        assert failed(out, "CONNECTOR_HALTED")["details"]["guard"] == "order_right"
    else:
        ok(out)
