"""``pbt connectors`` (Spec 33 section 10): envelopes, inputs, the live guard and exit codes."""

import asyncio
import importlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import typer
from python.order_double import InstalledPackage, Recording, no_sockets, order_double
from python.venue_double import API_KEY, API_SECRET, CLASSES, CODE, Exchange, serve, write_site

from vector_trading.cli import runner
from vector_trading.cli.commands import connectors as cli
from vector_trading.connectors import install_proof, registry
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.connectors.errors import ConstraintViolation, RateLimited
from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import (
    AuthKind,
    AuthStep,
    Environment,
    FieldKind,
    FieldSpec,
)
from vector_trading.connectors.service import ConnectorService
from vector_trading.connectors.venues import VENUES
from vector_trading.errors import ConfigError
from vector_trading.services.alerts import AlertStore

MARKER = "MARKER-s3cr3t-7f1d"
CREDENTIALS = json.dumps({"api_key": "key-0123456789", "api_secret": MARKER})
ORDER = {
    "client_order_id": "c1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "MARKET",
    "qty": "0.01",
}

#: ``conftest.Out``: ``code``, ``stdout``, ``stderr``, ``json()``, ``lines()``.
Out = Any
Pbt = Callable[..., Out]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name in ("VT_CANCEL_FILE", "VT_RUN_ID"):
            monkeypatch.delenv(name)


# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it, so
# it is a person's own local call (issue 459). Its standard output and error stay this
# process's pipes, apart from each other.
TERMINAL = """\
import os, pty, sys
out, err = os.dup(1), os.dup(2)
pid, fd = pty.fork()
if pid == 0:
    os.dup2(out, 1)
    os.dup2(err, 2)
    os.execv(sys.argv[1], sys.argv[1:])
os.close(out)
os.close(err)
while True:
    try:
        if not os.read(fd, 65536):
            break
    except OSError:
        break
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


@pytest.fixture
def local(home: Path) -> Pbt:
    """``pbt``, but typed by a person on a real terminal (the same ``Out`` result)."""
    vth = str(Path(sys.executable).parent / "vth")

    from tests.cli.conftest import Out as Result

    def run(*args: str) -> Result:
        environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        done = subprocess.run(
            [sys.executable, "-c", TERMINAL, vth, *args, "--home", str(home)],
            capture_output=True,
            text=True,
            env=environ,
            stdin=subprocess.DEVNULL,
            timeout=600,
        )
        return Result(done.returncode, done.stdout, done.stderr)

    return run


def one_document(out: Out) -> dict[str, Any]:
    """stdout is exactly one JSON document and stderr holds no JSON."""
    document = json.loads(out.stdout)
    assert out.stdout.count("\n") == 1
    for line in out.stderr.splitlines():
        assert not line.lstrip().startswith("{"), line
    return document


def ok(out: Out) -> dict[str, Any]:
    document = one_document(out)
    assert out.code == 0, out.stdout + out.stderr
    assert document["ok"] is True
    return document["data"]


def waiting(out: Out) -> dict[str, Any]:
    """The data of a sign-in that waits for a person: a result, with an exit code of its own."""
    document = one_document(out)
    assert out.code == 6, out.stdout + out.stderr
    assert document["ok"] is True and document["data"]["authenticated"] is False
    return document["data"]


def failed(out: Out, code: str, exit_code: int) -> dict[str, Any]:
    document = one_document(out)
    assert document["ok"] is False
    assert document["schema"] == "vt.error.v1"
    assert (document["error"]["code"], out.code) == (code, exit_code), document
    return document["error"]


def add_account(pbt: Pbt, target: str = "fake:main", env: str = "sandbox") -> dict[str, Any]:
    connector, _, account = target.partition(":")
    out = pbt(
        "connectors", "add", connector, "--account", account, "--env", env,
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    return ok(out)


def authed(pbt: Pbt, target: str = "fake:main", env: str = "sandbox") -> None:
    add_account(pbt, target, env)
    assert ok(pbt("connectors", "auth", target, "--json"))["authenticated"] is True


def submit(pbt: Pbt, *extra: str, order: dict[str, Any] | None = None) -> Out:
    return pbt(
        "connectors", "submit", "fake:main", "--order", "-", *extra, "--json",
        input=json.dumps(order or ORDER),
    )  # fmt: skip


# -- discovery ------------------------------------------------------------------------------------


@pytest.fixture
def binance_plugin(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The plugin of ``binance-sandbox`` is installed."""
    serve(monkeypatch, CLASSES["binance-sandbox"])
    registry.clear()
    yield
    registry.clear()


def test_list_needs_no_connector_directory_and_creates_nothing(pbt: Pbt, home: Path) -> None:
    before = sorted(home.rglob("*"))
    out = pbt("connectors", "list", "--json")
    data = ok(out)
    assert one_document(out)["schema"] == "vt.connectors.list.v1"
    rows = {item["id"]: item for item in data["connectors"]}
    assert list(rows) == [
        "binance",
        "bybit",
        "dnse",
        "fake",
        "fake-otp",
        "fake-shared",
        "okx",
        "ssi",
    ]
    assert {
        name: (row["kind"], row["venue"], row["installed"], row["install"])
        for name, row in rows.items()
        if name in ("binance", "fake")
    } == {
        "binance": ("live", "binance", False, "vector-trading-connectors"),
        "fake": ("test", "fake", True, None),
    }
    assert not (home / "connectors").exists()
    assert sorted(home.rglob("*")) == before


def test_list_text_is_a_table(pbt: Pbt) -> None:
    out = pbt("connectors", "list")
    assert out.code == 0
    assert out.stdout.splitlines()[0].split()[:2] == ["Id", "Name"]
    assert "fake-otp" in out.stdout


def test_show_renders_every_descriptor_and_refuses_an_unknown_id(pbt: Pbt) -> None:
    data = ok(pbt("connectors", "show", "fake-otp", "--json"))
    assert [step["id"] for step in data["auth_steps"]] == ["credentials", "otp", "complete"]
    text = pbt("connectors", "show", "fake-otp").stdout
    assert "Auth steps" in text and "^[0-9]{6}$" in text
    error = failed(pbt("connectors", "show", "nope", "--json"), "CONNECTOR_NOT_FOUND", 1)
    assert error["details"]["known"] == [
        "binance",
        "bybit",
        "dnse",
        "fake",
        "fake-otp",
        "fake-shared",
        "okx",
        "ssi",
    ]


def test_the_connector_of_a_plugin_is_in_the_list(pbt: Pbt, binance_plugin: None) -> None:
    rows = {row["id"]: row for row in ok(pbt("connectors", "list", "--json"))["connectors"]}
    shown = {name: rows["binance-sandbox"][name] for name in ("kind", "venue", "installed")}
    assert shown == {"kind": "sandbox", "venue": "binance", "installed": True}
    assert rows["binance-sandbox"]["install"] is None
    assert "binance-demo" not in rows


def test_show_says_kind_venue_and_what_to_install(pbt: Pbt, binance_plugin: None) -> None:
    for connector_id, expected in (
        ("binance-sandbox", ("sandbox", "binance", True, None)),
        ("binance", ("live", "binance", False, "vector-trading-connectors")),
        ("fake", ("test", "fake", True, None)),
    ):
        data = ok(pbt("connectors", "show", connector_id, "--json"))
        assert (data["kind"], data["venue"], data["installed"], data["install"]) == expected
    text = pbt("connectors", "show", "binance").stdout
    assert "vector-trading-connectors" in text and "live" in text
    header = pbt("connectors", "list").stdout.splitlines()[0].split()
    assert {"Kind", "Venue", "Installed"} <= set(header)


# -- one id, one environment ----------------------------------------------------------------------


def test_add_takes_the_connectors_environment_without_env(pbt: Pbt, binance_plugin: None) -> None:
    for connector_id in ("binance-sandbox", "fake"):
        out = pbt(
            "connectors", "add", connector_id, "--account", "main",
            "--fields-file", "-", "--json", input=CREDENTIALS,
        )  # fmt: skip
        assert ok(out)["account"]["environment"] == "SANDBOX"


@pytest.mark.parametrize(
    ("connector_id", "env", "use"),
    [
        ("binance-sandbox", "live", "for a live account use 'binance'"),
        ("binance", "sandbox", "for a test account use 'binance-sandbox'"),
        ("binance", "live", "vth plugins install equitysi/connectors"),
    ],
)
def test_add_refuses_an_env_that_disagrees(
    pbt: Pbt, home: Path, binance_plugin: None, connector_id: str, env: str, use: str
) -> None:
    out = pbt(
        "connectors", "add", connector_id, "--account", "main", "--env", env,
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    error = failed(out, "CONNECTOR_ENVIRONMENT_UNAVAILABLE", 1)
    assert use in error["message"], error
    assert ok(pbt("connectors", "accounts", "--json"))["accounts"] == []


def _kept_account(home: Path, connector: str) -> None:
    """The document of an account that an earlier release made."""
    FileStore(home / "connectors").save(
        AccountDocument(
            connector=connector,
            account="main",
            environment=Environment.SANDBOX,
            created_at=datetime(2026, 11, 1, tzinfo=UTC),
            updated_at=datetime(2026, 11, 1, tzinfo=UTC),
            fields={"api_key": "key-0123456789", "api_secret": MARKER},
        )
    )


def test_an_old_account_keeps_working_and_doctor_calls_it_legacy(
    pbt: Pbt, home: Path, binance_plugin: None
) -> None:
    _kept_account(home, "binance")  # the release before the split: the venue id, SANDBOX
    accounts = ok(pbt("connectors", "accounts", "--json"))["accounts"]
    assert [item["key"] for item in accounts] == ["binance:main"]
    checks = one_document(pbt("connectors", "doctor", "binance:main", "--json"))["data"]["checks"]
    legacy = {item["name"]: item for item in checks}["legacy"]
    assert legacy["ok"] is True
    assert legacy["detail"] == (
        "made before the sandbox connectors; add a new account on binance-sandbox when convenient"
    )
    out = pbt("connectors", "add", "binance", "--account", "second", "--env", "sandbox", "--json")
    failed(out, "CONNECTOR_ENVIRONMENT_UNAVAILABLE", 1)


def test_a_new_account_has_no_legacy_check(pbt: Pbt) -> None:
    add_account(pbt)
    checks = one_document(pbt("connectors", "doctor", "fake:main", "--json"))["data"]["checks"]
    assert "legacy" not in [item["name"] for item in checks]


def test_instruments_of_a_static_source_need_no_account(pbt: Pbt, home: Path) -> None:
    data = ok(pbt("connectors", "instruments", "fake", "--json"))
    assert data["account"] is None
    assert [item["symbol"] for item in data["instruments"]] == ["BTCUSDT", "ETHUSDT"]
    eth = ok(pbt("connectors", "instruments", "fake", "--search", "eth", "--json"))
    assert [item["symbol"] for item in eth["instruments"]] == ["ETHUSDT"]
    assert not (home / "connectors").exists()


# -- add and secrets ------------------------------------------------------------------------------


def test_add_reads_stdin_and_never_shows_a_secret(pbt: Pbt, home: Path) -> None:
    data = add_account(pbt)
    assert data["action"] == "add"
    assert data["account"]["environment"] == "SANDBOX"
    fields = {row["name"]: row for row in data["account"]["fields"]}
    assert fields["api_secret"] == {
        "name": "api_secret",
        "present": True,
        "secret": True,
        "required": True,
        "fingerprint": None,
        "source": "store",
    }
    assert MARKER.encode() not in (home / "connectors" / "fake-main.enc").read_bytes()


def test_add_reads_a_private_fields_file_and_refuses_a_shared_one(
    local: Pbt, tmp_path: Path
) -> None:
    path = tmp_path / "fields.json"
    path.write_text(CREDENTIALS)
    path.chmod(0o644)
    args = ("connectors", "add", "fake", "--account", "main", "--env", "sandbox")
    error = failed(local(*args, "--fields-file", str(path), "--json"), "CONNECTOR_CONFIG", 1)
    assert error["details"]["field"] == "fields_file"
    assert "chmod 600" in error["message"]
    path.chmod(0o600)
    assert ok(local(*args, "--fields-file", str(path), "--json"))["key"] == "fake:main"


def test_a_bad_fields_document_never_echoes_its_text(pbt: Pbt) -> None:
    args = ("connectors", "add", "fake", "--account", "main", "--env", "sandbox")
    out = pbt(*args, "--fields-file", "-", "--json", input=f'{{"api_secret": "{MARKER}"')
    failed(out, "CONNECTOR_CONFIG", 1)
    out = pbt(*args, "--fields-file", "-", "--json", input=json.dumps({"api_secret": 7}))
    assert failed(out, "CONNECTOR_CONFIG", 1)["details"]["field"] == "api_secret"
    out = pbt(*args, "--field", MARKER, "--json")
    failed(out, "CONNECTOR_CONFIG", 1)
    assert MARKER not in out.stdout + out.stderr


def test_add_on_a_pipe_names_every_missing_field(pbt: Pbt, home: Path) -> None:
    out = pbt("connectors", "add", "fake", "--account", "main", "--env", "sandbox", "--json")
    error = failed(out, "CONNECTOR_CONFIG", 1)
    assert error["details"]["missing"] == ["api_key", "api_secret"]
    assert error["details"]["field"] == "api_key"
    assert "api_key, api_secret" in error["message"]
    assert not (home / "connectors").exists()


def test_add_prompts_at_a_terminal(pbt: Pbt, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_can_prompt", lambda env: True)
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox", "--json",
        input=f"key-0123456789\n{MARKER}\n",
    )  # fmt: skip
    # CliRunner echoes typed input into stdout; the hidden secret is not echoed.
    data = json.loads(out.stdout.splitlines()[-1])["data"]
    assert out.code == 0
    assert all(row["present"] for row in data["account"]["fields"])
    assert MARKER not in out.stdout + out.stderr


def test_a_secret_on_the_command_line_gets_a_notice(pbt: Pbt) -> None:
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--field", "api_key=key-0123456789", "--field", f"api_secret={MARKER}", "--json",
    )  # fmt: skip
    ok(out)
    assert "field 'api_secret' is secret" in out.stderr
    assert "api_key" not in out.stderr
    assert MARKER not in out.stdout + out.stderr


def test_env_overrides_count_as_present_and_the_env_key_is_used(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import base64

    monkeypatch.setenv("VT_CONNECTORS_KEY", base64.b64encode(b"k" * 32).decode())
    monkeypatch.setenv("VT_CONNECTORS_FAKE_API_SECRET", MARKER)
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--field", "api_key=key-0123456789", "--json",
    )  # fmt: skip
    fields = {row["name"]: row for row in ok(out)["account"]["fields"]}
    assert fields["api_secret"]["source"] == "env"
    assert not (home / "connectors" / "key").exists()
    assert ok(pbt("connectors", "auth", "fake:main", "--json"))["authenticated"] is True


def test_no_secret_reaches_any_output_or_log(pbt: Pbt, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    authed(pbt)
    pbt(
        "connectors",
        "enable",
        "fake:main",
        "--max-order-value",
        "1000",
        "--caps-currency",
        "USDT",
        "--json",
    )
    outs = [
        pbt("connectors", "accounts", "--json"),
        pbt("connectors", "accounts"),
        pbt("connectors", "doctor", "fake:main"),
        pbt("connectors", "account", "fake:main"),
        submit(pbt, "--live"),
        pbt("connectors", "orders", "fake:main"),
        pbt("connectors", "auth", "fake:main"),
    ]
    for out in outs:
        assert out.code == 0, out.stdout + out.stderr
        assert MARKER not in out.stdout + out.stderr
    assert MARKER not in caplog.text


# -- auth -----------------------------------------------------------------------------------------


def test_the_two_step_auth_returns_the_challenge_then_completes(pbt: Pbt) -> None:
    add_account(pbt, "fake-otp:main")
    step = (data := waiting(pbt("connectors", "auth", "fake-otp:main", "--json")))["step"]
    assert (step["id"], step["kind"]) == ("otp", "challenge")
    assert step["expires_at"].endswith("Z")
    assert data["account"]["pending"]["step_id"] == "otp"

    # Nobody answers: the step still waits, the same one each time, and no new one is started.
    for _ in range(3):
        again = waiting(pbt("connectors", "auth", "fake-otp:main", "--json"))
        assert again["step"] == step
    out = pbt("connectors", "auth", "fake-otp:main")
    assert out.code == 6 and "otp (challenge)" in out.stdout

    # An answer without the code is a wrong answer, not nobody.
    empty = pbt("connectors", "auth", "fake-otp:main", "--field", "otp=", "--json")
    error = failed(empty, "CONNECTOR_CONFIG", 1)
    assert error["details"]["field"] == "otp"
    wrong = pbt("connectors", "auth", "fake-otp:main", "--field", "otp=12", "--json")
    assert failed(wrong, "CONNECTOR_CONFIG", 1)["details"]["field"] == "otp"
    done = pbt(
        "connectors", "auth", "fake-otp:main", "--fields-file", "-", "--json",
        input='{"otp": "123456"}',
    )  # fmt: skip
    finished = ok(done)
    assert finished["authenticated"] is True and finished["step"] is None


def test_the_auth_text_keeps_the_expiry_with_a_countdown(pbt: Pbt) -> None:
    add_account(pbt, "fake-otp:main")
    out = pbt("connectors", "auth", "fake-otp:main")
    assert out.code == 6
    assert "otp (challenge)" in out.stdout
    assert "expires_at" in out.stdout and "(in 4m" in out.stdout
    assert "pending step" in out.stdout


def test_auth_streams_a_step_event_then_the_result(pbt: Pbt) -> None:
    add_account(pbt, "fake-otp:main")
    out = pbt("connectors", "auth", "fake-otp:main", "--ndjson")
    events = out.lines()
    assert out.code == 6
    assert [e["event"] for e in events] == ["start", "step", "result"]
    assert events[1]["step"]["id"] == "otp"
    assert events[2]["schema"] == "vt.connectors.auth.v1"


# A schedule runs ``vth connectors auth`` with nobody to enter a code: it says so with an exit code
# of its own and raises one alert for that run.


def code_alerts(home: Path) -> list[dict[str, Any]]:
    page = AlertStore(home / "data" / "vt.sqlite", lambda: datetime.now(UTC)).list()
    return [row for row in page["items"] if row["kind"] == "needs_sign_in"]


def expire_the_step(home: Path) -> None:
    store = FileStore(home / "connectors")
    document = store.load("fake-otp", "main")
    assert document is not None and document.pending is not None
    past = datetime.now(UTC) - timedelta(minutes=1)
    store.save(replace(document, pending=replace(document.pending, expires_at=past)))


def test_a_scheduled_sign_in_exits_6_and_raises_one_alert(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_account(pbt, "fake-otp:main")
    monkeypatch.setenv("VT_RUN_ID", "run-monday")
    first = waiting(pbt("connectors", "auth", "fake-otp:main", "--json"))

    (alert,) = code_alerts(home)
    assert alert["subject"].endswith(" needs your code")
    assert alert["link"] == "/live/accounts?account=fake-otp:main"
    assert alert["severity"] == "warning"

    # A retry in the same run finds the step waiting: no second challenge, no second alert.
    again = waiting(pbt("connectors", "auth", "fake-otp:main", "--json"))
    assert again["step"]["expires_at"] == first["step"]["expires_at"]
    assert [row["id"] for row in code_alerts(home)] == [alert["id"]]
    assert code_alerts(home)[0]["count"] == 1

    # The next day the unanswered step is over: the run starts a new one and says so once.
    expire_the_step(home)
    monkeypatch.setenv("VT_RUN_ID", "run-tuesday")
    later = waiting(pbt("connectors", "auth", "fake-otp:main", "--json"))
    # Whole seconds: both sign-ins can start in the same one. The step that is over would show a time
    # six minutes earlier.
    assert later["step"]["expires_at"] >= first["step"]["expires_at"]
    (newer,) = code_alerts(home)
    assert newer["id"] != alert["id"] and newer["count"] == 2
    for path in (home / "data").glob("vt.sqlite*"):
        assert MARKER.encode() not in path.read_bytes()


def test_a_scheduled_sign_in_that_needs_nobody_exits_0_without_an_alert(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_account(pbt)
    monkeypatch.setenv("VT_RUN_ID", "run-monday")
    assert ok(pbt("connectors", "auth", "fake:main", "--json"))["authenticated"] is True
    assert code_alerts(home) == []


def test_a_person_who_starts_the_sign_in_raises_no_scheduled_alert(pbt: Pbt, home: Path) -> None:
    add_account(pbt, "fake-otp:main")
    waiting(pbt("connectors", "auth", "fake-otp:main", "--json"))
    assert [a for a in code_alerts(home) if a["subject"].endswith("needs your code")] == []


def test_a_fill_taken_from_the_order_says_so_and_an_unknown_price_is_unknown(
    pbt: Pbt, monkeypatch: pytest.MonkeyPatch
) -> None:
    authed(pbt)
    row = {
        "client_order_id": "c1",
        "venue_order_id": "7",
        "trade_id": "7",
        "symbol": "VNM",
        "side": "BUY",
        "qty": "100",
        "price": None,
        "fee": None,
        "fee_currency": "VND",
        "at": "2026-12-23T03:00:00Z",
        "source": "order",
    }
    page = {"fills": [row], "cursor": None}
    monkeypatch.setattr(cli, "_run", lambda env, call: page)
    text = pbt("connectors", "fills", "fake:main").stdout
    assert "Source" in text and "unknown" in text
    assert "taken from the order itself" in " ".join(text.split())
    assert "Price unknown: the venue gave no price for that fill." in text
    assert ok(pbt("connectors", "fills", "fake:main", "--json"))["fills"] == [row]


def test_a_wrong_secret_is_auth_failed(pbt: Pbt) -> None:
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--fields-file", "-", "--json", input='{"api_key": "key-0123456789", "api_secret": "wrong"}',
    )  # fmt: skip
    ok(out)
    failed(pbt("connectors", "auth", "fake:main", "--json"), "CONNECTOR_AUTH_FAILED", 1)


def test_a_step_renders_select_options_pattern_and_expiry() -> None:
    expires = (datetime.now(UTC) + timedelta(seconds=150)).strftime("%Y-%m-%dT%H:%M:%SZ")
    step = AuthStep(
        id="method",
        kind=AuthKind.CHALLENGE,
        title="Second factor",
        fields=(
            FieldSpec("via", "Send the code by", FieldKind.SELECT, options=("sms", "email")),
            FieldSpec("code", "Code", FieldKind.OTP, pattern=r"^[0-9]{6}$"),
        ),
        expires_at=datetime.fromisoformat(expires.replace("Z", "+00:00")),
    ).to_dict()
    text = cli._step_text(step)
    assert "sms, email" in text
    assert "^[0-9]{6}$" in text
    assert "(in 2m" in text
    assert cli._expiry("2020-01-01T00:00:00Z").endswith("(expired)")


def test_a_prompt_enforces_options_and_pattern(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter(["fax", "sms"])
    monkeypatch.setattr(cli.typer, "prompt", lambda *a, **k: next(answers))
    assert cli._prompt_field(FieldSpec("via", "Via", FieldKind.SELECT, options=("sms",))) == "sms"
    codes = iter(["12ab56", "123456"])
    seen: list[dict[str, Any]] = []

    def prompt(*args: Any, **kwargs: Any) -> str:
        seen.append(kwargs)
        return next(codes)

    monkeypatch.setattr(cli.typer, "prompt", prompt)
    spec = FieldSpec("code", "Code", FieldKind.OTP, pattern=r"^[0-9]{6}$")
    assert cli._prompt_field(spec) == "123456"
    assert seen[0]["hide_input"] is True and seen[0]["err"] is True


# -- one Ctrl-C ends a prompt (issue 1311) ---------------------------------------------------------

CTRL_C, CTRL_D = "\x03", "\x04"


@pytest.fixture
def first_ctrl_c_only_marks() -> Iterator[None]:
    """The handler ``vth`` installs: the first Ctrl-C sets a mark, and a read of the terminal goes
    on after it."""
    before = signal.signal(signal.SIGINT, lambda *_: None)
    yield
    signal.signal(signal.SIGINT, before)


def types(monkeypatch: pytest.MonkeyPatch, *answers: str) -> list[str]:
    """A person at the prompts, one of ``answers`` each; the labels of the prompts they saw."""
    left, seen = iter(answers), []

    def prompt(text: str, **_: Any) -> str:
        seen.append(text)
        answer = next(left)
        if answer == CTRL_C:
            signal.raise_signal(signal.SIGINT)
            return "typed-after-it"  # the first Ctrl-C did not end the read
        if answer == CTRL_D:
            raise typer.Abort from EOFError()
        return answer

    monkeypatch.setattr(cli, "_can_prompt", lambda env: True)
    monkeypatch.setattr(cli.typer, "prompt", prompt)
    return seen


@pytest.mark.parametrize(
    "answers", [(CTRL_C,), ("key-0123456789", CTRL_C)], ids=["visible", "hidden"]
)
def test_one_ctrl_c_at_a_prompt_of_add_stores_nothing(
    pbt: Pbt,
    home: Path,
    monkeypatch: pytest.MonkeyPatch,
    first_ctrl_c_only_marks: None,
    answers: tuple[str, ...],
) -> None:
    ours = signal.getsignal(signal.SIGINT)
    seen = types(monkeypatch, *answers)
    out = pbt("connectors", "add", "fake", "--account", "main", "--env", "sandbox", "--json")
    failed(out, "CANCELLED", 4)
    assert len(seen) == len(answers)  # no prompt after it
    assert not (home / "connectors").exists()
    assert signal.getsignal(signal.SIGINT) is ours


def test_one_ctrl_c_at_a_prompt_of_auth_or_remove_changes_nothing(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch, first_ctrl_c_only_marks: None
) -> None:
    add_account(pbt, "fake-otp:main")
    waiting(pbt("connectors", "auth", "fake-otp:main", "--json"))
    stored = {p: p.read_bytes() for p in (home / "connectors").rglob("*.enc")}
    assert stored
    seen = types(monkeypatch, CTRL_C)
    failed(pbt("connectors", "auth", "fake-otp:main", "--json"), "CANCELLED", 4)
    assert len(seen) == 1
    seen = types(monkeypatch, CTRL_C)
    monkeypatch.setattr(cli.typer, "confirm", cli.typer.prompt)
    failed(pbt("connectors", "remove", "fake-otp:main", "--json"), "CANCELLED", 4)
    assert len(seen) == 1
    assert {p: p.read_bytes() for p in (home / "connectors").rglob("*.enc")} == stored


def test_the_end_of_the_input_at_a_prompt_stays_an_abort(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    types(monkeypatch, CTRL_D)
    out = pbt("connectors", "add", "fake", "--account", "main", "--env", "sandbox")
    assert out.code == 1 and "Aborted" in out.stderr
    assert not (home / "connectors").exists()


# -- the live guard (C7) --------------------------------------------------------------------------


def test_submit_is_a_dry_run_by_default(pbt: Pbt) -> None:
    authed(pbt)
    out = submit(pbt)
    data = ok(out)
    assert one_document(out)["schema"] == "vt.connectors.order.v1"
    assert (data["dry_run"], data["would_submit"], data["ack"], data["duplicate"]) == (
        True,
        False,
        None,
        False,
    )
    assert data["problems"] == []
    guard = {check["name"]: check["ok"] for check in data["risk"]["checks"]}
    assert guard["max_order_value"] is False
    text = pbt("connectors", "submit", "fake:main", "--order", "-", input=json.dumps(ORDER))
    assert "Dry run: nothing was sent" in text.stdout


def test_a_dry_run_lists_constraint_problems_and_exits_zero(pbt: Pbt) -> None:
    authed(pbt)
    data = ok(submit(pbt, order={**ORDER, "qty": "0.0001"}))
    assert data["would_submit"] is False
    assert data["problems"] and {"field", "message"} == set(data["problems"][0])


def test_live_on_a_sandbox_account_names_the_missing_cap(pbt: Pbt) -> None:
    authed(pbt)
    error = failed(submit(pbt, "--live"), "CONNECTOR_CONFIG", 1)
    assert error["details"]["field"] == "max_order_value"
    assert "max_order_value" in error["message"]


def test_live_on_a_capped_sandbox_account_sends_once(pbt: Pbt, home: Path) -> None:
    authed(pbt)
    enabled = ok(
        pbt(
            "connectors",
            "enable",
            "fake:main",
            "--max-order-value",
            "1000",
            "--caps-currency",
            "USDT",
            "--json",
        )
    )
    assert enabled["account"]["max_order_value"] == "1000"
    data = ok(submit(pbt, "--live"))
    assert (data["dry_run"], data["would_submit"], data["duplicate"]) == (False, True, False)
    assert data["ack"]["client_order_id"] == "c1"
    assert data["ack"]["status"] == "FILLED"
    orders = ok(pbt("connectors", "orders", "fake:main", "--json"))
    assert [row["sent"] for row in orders["history"]] == [True]
    only_open = ok(pbt("connectors", "orders", "fake:main", "--open", "--json"))
    assert only_open["history"] == [] and only_open["open_orders"] == []
    page = ok(pbt("connectors", "fills", "fake:main", "--json"))
    assert set(page) == {"key", "fills", "cursor"}


def test_the_reference_price_flag_cannot_lower_the_value(pbt: Pbt) -> None:
    authed(pbt)
    ok(
        pbt(
            "connectors",
            "enable",
            "fake:main",
            "--max-order-value",
            "1000",
            "--caps-currency",
            "USDT",
            "--json",
        )
    )
    order = {**ORDER, "qty": "1"}
    plan = ok(submit(pbt, "--reference-price", "20", order=order))
    assert (plan["risk"]["order_value"], plan["risk"]["price_source"]) == ("31000.05", "ask")
    assert plan["would_submit"] is False
    error = failed(
        submit(pbt, "--reference-price", "20", "--live", order=order), "ORDER_CONSTRAINT", 1
    )
    assert error["details"]["guard"] == "order_value"
    orders = ok(pbt("connectors", "orders", "fake:main", "--json"))
    assert [row["sent"] for row in orders["history"]] == [False, False]
    assert orders["open_orders"] == []
    fills = ok(pbt("connectors", "fills", "fake:main", "--json"))
    assert fills["fills"] == []


def test_a_live_account_needs_live_enabled_and_the_risk_flags(pbt: Pbt) -> None:
    authed(pbt, env="live")
    error = failed(
        pbt(
            "connectors",
            "enable",
            "fake:main",
            "--max-order-value",
            "1000",
            "--caps-currency",
            "USDT",
            "--json",
        ),
        "CONNECTOR_CONFIG",
        1,
    )
    assert error["details"]["field"] == "live_enabled"
    no_cap = pbt(
        "connectors", "enable", "fake:main", "--live", "--i-understand-live-risk", "--json"
    )
    assert failed(no_cap, "CONNECTOR_CONFIG", 1)["details"]["field"] == "max_order_value"
    flags = ("--live", "--i-understand-live-risk", "--max-order-value", "1000")
    no_currency = pbt("connectors", "enable", "fake:main", *flags, "--json")
    assert failed(no_currency, "CONNECTOR_CONFIG", 1)["details"]["field"] == "caps_currency"
    flags = (*flags, "--caps-currency", "USDT")
    assert ok(pbt("connectors", "enable", "fake:main", *flags, "--json"))["account"]["live_enabled"]
    disabled = ok(pbt("connectors", "disable", "fake:main", "--json"))
    assert disabled["account"]["live_enabled"] is False
    assert disabled["account"]["max_order_value"] == "1000"
    error = failed(submit(pbt, "--live"), "CONNECTOR_CONFIG", 1)
    assert error["details"]["field"] == "live_enabled"


def enable(pbt: Pbt, *extra: str) -> Out:
    return pbt("connectors", "enable", "fake:main", "--max-order-value", "1000", *extra, "--json")


def test_enable_needs_the_caps_currency_and_keeps_none_silently(pbt: Pbt) -> None:
    authed(pbt)
    error = failed(enable(pbt), "CONNECTOR_CONFIG", 1)
    assert error["details"]["field"] == "caps_currency"
    assert "--caps-currency" in error["message"]
    assert ok(pbt("connectors", "account", "fake:main", "--json"))["key"] == "fake:main"
    view = ok(pbt("connectors", "accounts", "--json"))["accounts"][0]
    assert (view["live_enabled"], view["max_order_value"], view["caps_currency"]) == (
        False,
        None,
        None,
    )
    for bad in ("", "US DT", "USD\u0422", "\uff35\uff33\uff24\uff34", "U"):
        refused = failed(enable(pbt, "--caps-currency", bad), "CONNECTOR_CONFIG", 1)
        assert refused["details"]["field"] == "caps_currency"
    assert ok(enable(pbt, "--caps-currency", "usdt"))["account"]["caps_currency"] == "USDT"
    error = failed(enable(pbt), "CONNECTOR_CONFIG", 1)
    assert error["details"]["field"] == "caps_currency"


def test_add_takes_the_caps_currency(pbt: Pbt, home: Path) -> None:
    out = pbt(
        "connectors", "add", "fake", "--account", "main", "--env", "sandbox",
        "--caps-currency", "usdc", "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert ok(out)["account"]["caps_currency"] == "USDC"
    bad = pbt(
        "connectors", "add", "fake", "--account", "other", "--env", "sandbox",
        "--caps-currency", "US$", "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    assert failed(bad, "CONNECTOR_CONFIG", 1)["details"]["field"] == "caps_currency"
    keys = [view["key"] for view in ok(pbt("connectors", "accounts", "--json"))["accounts"]]
    assert keys == ["fake:main"]
    table = pbt("connectors", "accounts").stdout
    assert "Currency" in table.splitlines()[0] and "USDC" in table


def test_a_symbol_quoted_in_another_currency_is_refused_and_shown(pbt: Pbt) -> None:
    authed(pbt)
    ok(enable(pbt, "--caps-currency", "USDC"))
    plan = ok(submit(pbt))
    assert plan["would_submit"] is False
    assert plan["risk"]["currency"] == "USDC"
    checks = {item["name"]: item for item in plan["risk"]["checks"]}
    assert checks["caps_currency"]["detail"] == "BTCUSDT is quoted in USDT; the caps are in USDC"
    text = pbt("connectors", "submit", "fake:main", "--order", "-", input=json.dumps(ORDER))
    assert "currency" in text.stdout and "USDC" in text.stdout
    error = failed(submit(pbt, "--live"), "ORDER_CONSTRAINT", 1)
    assert error["details"]["guard"] == "caps_currency"
    orders = ok(pbt("connectors", "orders", "fake:main", "--json"))
    assert [row["sent"] for row in orders["history"]] == [False, False, False]
    assert ok(pbt("connectors", "fills", "fake:main", "--json"))["fills"] == []


def test_halt_refuses_submits_until_resume(pbt: Pbt) -> None:
    authed(pbt)
    ok(
        pbt(
            "connectors",
            "enable",
            "fake:main",
            "--max-order-value",
            "1000",
            "--caps-currency",
            "USDT",
            "--json",
        )
    )
    halted = ok(pbt("connectors", "halt", "fake:main", "--reason", "drill", "--json"))
    assert halted["account"]["halted"] is True and halted["reason"] == "drill"
    error = failed(submit(pbt, "--live"), "CONNECTOR_HALTED", 1)
    assert error["details"]["reason"] == "halt"
    assert ok(pbt("connectors", "resume", "fake:main", "--json"))["account"]["halted"] is False
    assert ok(submit(pbt, "--live"))["ack"] is not None


def test_an_order_with_a_float_is_refused(pbt: Pbt) -> None:
    authed(pbt)
    error = failed(submit(pbt, order={**ORDER, "qty": 0.01}), "CONNECTOR_CONFIG", 1)
    assert error["details"]["field"] == "qty"


# -- the account lifecycle -----------------------------------------------------------------------


def test_accounts_account_and_remove(pbt: Pbt) -> None:
    authed(pbt)
    listed = ok(pbt("connectors", "accounts", "--json"))
    assert [view["key"] for view in listed["accounts"]] == ["fake:main"]
    snapshot = ok(pbt("connectors", "account", "fake:main", "--json"))
    assert snapshot["key"] == "fake:main" and snapshot["currency"] == "USDT"
    assert isinstance(snapshot["cash"], str)
    assert [row["unrealized_pnl"] for row in snapshot["positions"]] == ["500", "200"]
    refused = failed(pbt("connectors", "remove", "fake:main", "--json"), "CONNECTOR_CONFIG", 1)
    assert refused["details"]["field"] == "yes"
    removed = ok(pbt("connectors", "remove", "fake:main", "--yes", "--json"))
    assert (removed["action"], removed["removed"], removed["account"]) == ("remove", True, None)
    assert ok(pbt("connectors", "accounts", "--json"))["accounts"] == []


def test_a_missing_account_is_a_config_error(pbt: Pbt) -> None:
    error = failed(pbt("connectors", "account", "fake:ghost", "--json"), "CONNECTOR_CONFIG", 1)
    assert error["details"]["field"] == "account"
    failed(pbt("connectors", "account", "fake", "--json"), "CONNECTOR_CONFIG", 1)


# -- exit codes -----------------------------------------------------------------------------------


def test_exit_0_and_3_doctor(pbt: Pbt) -> None:
    add_account(pbt)
    out = pbt("connectors", "doctor", "fake:main", "--json")
    data = one_document(out)["data"]
    assert out.code == runner.EXIT_CHECK == 3
    assert data["ok"] is False
    session = next(check for check in data["checks"] if check["name"] == "session")
    assert session["ok"] is False and "auth" in session["fix"]
    ok(pbt("connectors", "auth", "fake:main", "--json"))
    healthy = ok(pbt("connectors", "doctor", "fake:main", "--json"))
    assert healthy["ok"] is True and all(check["ok"] for check in healthy["checks"])


def test_exit_5_rate_limited(pbt: Pbt, monkeypatch: pytest.MonkeyPatch) -> None:
    authed(pbt)

    async def limited(self: FakeConnector) -> None:
        raise RateLimited(retry_after=2.0)

    monkeypatch.setattr(FakeConnector, "account", limited)
    error = failed(pbt("connectors", "account", "fake:main", "--json"), "CONNECTOR_RATE_LIMITED", 5)
    assert error["details"]["retry_after"] == 2.0  # JSON-native, not "2.0" (C5)


def test_exit_5_venue_unavailable(pbt: Pbt, monkeypatch: pytest.MonkeyPatch) -> None:
    authed(pbt)

    async def broken(self: FakeConnector) -> None:
        raise OSError("socket closed")

    monkeypatch.setattr(FakeConnector, "account", broken)
    error = failed(pbt("connectors", "account", "fake:main", "--json"), "VENUE_UNAVAILABLE", 5)
    assert error["details"]["cause"] == "OSError"


def test_exit_5_order_unknown(pbt: Pbt) -> None:
    authed(pbt)
    out = pbt("connectors", "cancel", "fake:main", "--client-order-id", "nope", "--json")
    assert failed(out, "ORDER_UNKNOWN", 5)["details"]["client_order_id"] == "nope"


def test_exit_2_a_bug(pbt: Pbt, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(self: ConnectorService) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr(ConnectorService, "accounts", boom)
    error = failed(pbt("connectors", "accounts", "--json"), "INTERNAL", 2)
    assert error["details"]["type"] == "RuntimeError"


def test_exit_4_cancelled(pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    authed(pbt)

    async def slow(self: FakeConnector) -> None:
        await asyncio.sleep(30)

    flag = home / "cancel"
    flag.write_text("")
    monkeypatch.setenv("VT_CANCEL_FILE", str(flag))
    monkeypatch.setattr(FakeConnector, "account", slow)
    failed(pbt("connectors", "account", "fake:main", "--json"), "CANCELLED", 4)


def test_exit_1_a_usage_of_a_bad_target(pbt: Pbt) -> None:
    error = failed(pbt("connectors", "doctor", "nocolon", "--json"), "CONNECTOR_CONFIG", 1)
    assert "<connector>:<account>" in error["message"]


# -- the runner (C5, C6) --------------------------------------------------------------------------


def test_error_details_stay_json_native() -> None:
    error, code = runner.error_info(
        ConstraintViolation("bad", problems=[{"field": "qty", "message": "below min_qty"}])
    )
    assert (error["code"], code) == ("ORDER_CONSTRAINT", 1)
    assert error["details"]["problems"] == [{"field": "qty", "message": "below min_qty"}]
    assert "  - qty: below min_qty" in runner._text_error(error)


def test_other_errors_keep_their_codes() -> None:
    assert runner.error_info(ConfigError("x"))[1] == runner.EXIT_USER
    assert runner.error_info(RuntimeError("x"))[0]["code"] == "INTERNAL"
    assert runner.error_info(RateLimited())[1] == runner.EXIT_RETRY == 5


# -- positions of every account, and the venues ---------------------------------------------------


def test_positions_by_account_list_each_account_and_name_the_unread_ones(pbt: Pbt) -> None:
    authed(pbt, "fake:main")
    authed(pbt, "fake:second")
    add_account(pbt, "fake:cold")
    data = ok(pbt("connectors", "positions", "--json"))
    assert data["by"] == "account"
    assert [(row["account"], row["symbol"]) for row in data["positions"]] == [
        ("fake:main", "BTCUSDT"),
        ("fake:main", "ETHUSDT"),
        ("fake:second", "BTCUSDT"),
        ("fake:second", "ETHUSDT"),
    ]
    assert all(row["currency"] == "USDT" for row in data["positions"])
    assert [error["key"] for error in data["errors"]] == ["fake:cold"]
    text = pbt("connectors", "positions").stdout
    assert "Not read" in text and "fake:cold" in text and MARKER not in text


def test_the_day_of_an_account_needs_a_symbol_that_was_bought_today(
    pbt: Pbt, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The test connector holds 0.5 BTCUSDT whatever is bought: 0.5 bought reads as opened today."""
    monkeypatch.setenv("VT_HOME", str(home))  # where it keeps its orders from call to call
    authed(pbt)
    ok(pbt("connectors", "enable", "fake:main", "--caps-currency", "USDT", "--max-order-value",
           "20000", "--json"))  # fmt: skip
    assert "day" not in ok(pbt("connectors", "account", "fake:main", "--json"))

    def day() -> dict[str, dict[str, Any]]:
        data = ok(pbt("connectors", "account", "fake:main", "--day", "--json"))
        return {row["symbol"]: row for row in data["day"]["symbols"]}

    ok(submit(pbt, "--live", order={**ORDER, "qty": "0.5"}))
    rows = day()
    assert (rows["BTCUSDT"]["total_pnl"], rows["BTCUSDT"]["fees"]) == ("-15.5", "15.5")
    assert rows["ETHUSDT"]["unknown"] == {"total_pnl": "open_at_day_start"}
    text = pbt("connectors", "account", "fake:main", "--day").stdout
    assert "-15.5" in text and "- (open_at_day_start)" in text
    ok(submit(pbt, "--live", order={**ORDER, "client_order_id": "c2", "qty": "0.5"}))
    assert day()["BTCUSDT"]["unknown"]["total_pnl"] == "open_at_day_start"


def test_positions_by_symbol_sum_quantities_and_values_exactly(pbt: Pbt) -> None:
    authed(pbt, "fake:main")
    authed(pbt, "fake:second")
    data = ok(pbt("connectors", "positions", "--by", "symbol", "--json"))
    assert data["by"] == "symbol" and data["errors"] == []
    assert all(row.pop("mark_at").endswith("Z") for row in data["positions"])
    assert data["positions"] == [
        {
            "symbol": "BTCUSDT",
            "currency": "USDT",
            "qty": "1.0",
            "avg_price": "30000",
            "market_value": "31000",
            "market_price": "31000",
            "notional": "31000",
            "unrealized_pnl": "1000",
            "unknown": {},
            "accounts": ["fake:main", "fake:second"],
        },
        {
            "symbol": "ETHUSDT",
            "currency": "USDT",
            "qty": "4",
            "avg_price": "1900",
            "market_value": "8000",
            "market_price": "2000",
            "notional": "8000",
            "unrealized_pnl": "400",
            "unknown": {},
            "accounts": ["fake:main", "fake:second"],
        },
    ]
    error = failed(pbt("connectors", "positions", "--by", "nope", "--json"), "CONFIG_ERROR", 1)
    assert "--by" in error["message"]


def test_a_symbol_held_in_two_currencies_is_never_summed_across_them() -> None:
    from vector_trading.services.connector_figures import with_figures
    from vector_trading.services.connector_positions import by_symbol

    at = datetime(2026, 12, 31, tzinfo=UTC)

    def account(key: str, currency: str, qty: str, value: str | None) -> tuple[str, dict[str, Any]]:
        position = {"symbol": "BTC", "qty": qty, "avg_price": "10", "market_value": value}
        position["market_price"] = None if value is None else "12"
        seen = {"currency": currency, "positions": [position], "at": "2026-12-31T00:00:00Z"}
        return key, with_figures(key, seen, at)

    rows = by_symbol(
        [
            account("fake:a", "USD", "1", "12"),
            account("fake:b", "VND", "2", None),
            account("fake:c", "USD", "0.5", "6"),
        ]
    )
    assert [(r["currency"], r["qty"], r["market_value"], r["accounts"]) for r in rows] == [
        ("USD", "1.5", "18", ["fake:a", "fake:c"]),
        ("VND", "2", None, ["fake:b"]),
    ]
    assert [r["unrealized_pnl"] for r in rows] == ["3", None]
    assert rows[1]["unknown"] == dict.fromkeys(
        ("notional", "unrealized_pnl", "market_price", "mark_at"), "no_mark"
    )


def test_venues_count_the_accounts_of_a_venue(pbt: Pbt, binance_plugin: None) -> None:
    add_account(pbt, "binance-sandbox:t1")
    rows = {row["venue"]: row for row in ok(pbt("connectors", "venues", "--json"))["venues"]}
    binance = rows["binance"]
    assert binance["accounts"] == 1
    assert binance["readiness"] == "not_installed"
    assert binance["package"] == "vector-trading-connectors"
    assert binance["fields"] == [] and binance["sandbox_fields"]
    assert (binance["owner"], binance["tier"]) == ("equitysi", "official")
    assert MARKER not in json.dumps(rows)


# -- health kept (UX11-15) ------------------------------------------------------------------------


def health_of(pbt: Pbt, key: str = "fake:main") -> dict[str, Any]:
    rows = {row["key"]: row for row in ok(pbt("connectors", "accounts", "--json"))["accounts"]}
    found: dict[str, Any] = rows[key]["health"]
    return found


def test_an_account_never_checked_is_unchecked(pbt: Pbt) -> None:
    add_account(pbt)
    assert health_of(pbt) == {"state": "unchecked", "at": None, "ok": None, "failed": []}


def test_doctor_keeps_its_verdict_for_the_account_rows(pbt: Pbt, home: Path) -> None:
    add_account(pbt)
    pbt("connectors", "doctor", "fake:main", "--json")
    warned = health_of(pbt)
    assert (warned["state"], warned["ok"]) == ("warning", False)
    assert "session" in warned["failed"]
    assert datetime.fromisoformat(warned["at"]).tzinfo is not None
    ok(pbt("connectors", "auth", "fake:main", "--json"))
    ok(pbt("connectors", "doctor", "fake:main", "--json"))
    assert health_of(pbt)["state"] == "ok"
    assert health_of(pbt)["failed"] == []
    kept = (home / "connectors" / "fake-main.health.json").read_text()
    assert MARKER not in kept and "key-0123456789" not in kept


def test_doctor_streams_k_of_n_then_the_result(pbt: Pbt) -> None:
    authed(pbt)
    events = pbt("connectors", "doctor", "fake:main", "--ndjson").lines()
    assert events[0]["event"] == "start" and events[-1]["event"] == "result"
    checks = [event for event in events if event["event"] == "check"]
    total = len(events[-1]["data"]["checks"])
    assert [(e["done"], e["total"]) for e in checks] == [(k, total) for k in range(1, total + 1)]
    assert [e["check"] for e in checks] == [c["name"] for c in events[-1]["data"]["checks"]]
    assert all(set(e) == {"event", "done", "total", "check", "ok"} for e in checks)


def test_a_recreated_account_is_unchecked_again(pbt: Pbt) -> None:
    authed(pbt)
    ok(pbt("connectors", "doctor", "fake:main", "--json"))
    ok(pbt("connectors", "remove", "fake:main", "--yes", "--json"))
    add_account(pbt)
    assert health_of(pbt)["state"] == "unchecked"


def test_a_doctor_that_cannot_run_keeps_nothing(pbt: Pbt, home: Path) -> None:
    failed(pbt("connectors", "doctor", "fake:nobody", "--json"), "CONNECTOR_CONFIG", 1)
    assert not list(home.rglob("*.health.json"))


def test_the_accounts_table_has_a_health_column(pbt: Pbt) -> None:
    add_account(pbt)
    header = pbt("connectors", "accounts").stdout.splitlines()[0].split()
    assert "Health" in header
    assert "unchecked" in pbt("connectors", "accounts").stdout


# -- account file names ---------------------------------------------------------------------------


def account_files_of(home: Path) -> dict[str, bytes]:
    root = home / "connectors"
    return {path.name: path.read_bytes() for path in sorted(root.iterdir()) if path.is_file()}


def test_a_halted_account_keeps_its_halt_when_its_files_move(pbt: Pbt, home: Path) -> None:
    add_account(pbt, "fake:Desk-1")
    ok(pbt("connectors", "halt", "fake:Desk-1", "--reason", "drill", "--json"))
    root = home / "connectors"
    own = "fake-%44esk%2D1"
    assert {f"{own}.enc", f"{own}.halt"} <= set(account_files_of(home))
    for path in sorted(root.glob(f"{own}.*")):
        path.rename(root / ("fake-Desk-1" + path.name[len(own) :]))
    before = account_files_of(home)

    listed = ok(pbt("connectors", "accounts", "--json"))["accounts"]
    assert [(row["key"], row["halted"]) for row in listed] == [("fake:Desk-1", True)]
    after = account_files_of(home)
    assert after == {name.replace("fake-Desk-1", own): data for name, data in before.items()}
    assert ok(pbt("connectors", "accounts", "--json"))["accounts"] == listed
    assert account_files_of(home) == after


DESK = "fake-%44esk%2D1"


def refused_home(pbt: Pbt, home: Path) -> dict[str, bytes]:
    """A home whose file move is refused: ``fake-otp-main.enc`` could be either of two accounts.

    ``fake:Desk-1`` has its files under its earlier names, which the move gives it once it runs.
    """
    for target in ("fake:main", "fake-otp:main", "fake:otp-main", "fake:Desk-1"):
        add_account(pbt, target)
    root = home / "connectors"
    (root / "fake%2Dotp-main.enc").rename(root / "fake-otp-main.enc")
    for path in sorted(root.glob(f"{DESK}.*")):
        path.rename(root / ("fake-Desk-1" + path.name[len(DESK) :]))
    return account_files_of(home)


def halt_kinds(home: Path, connector: str, account: str) -> list[str]:
    from vector_trading.connectors import trail

    items = trail.read_log(home / "connectors", connector, account)["items"]
    return [item["kind"] for item in reversed(items) if item["kind"] in ("halt", "resume")]


def alerts_of(pbt: Pbt) -> list[tuple[str, str]]:
    items = ok(pbt("alerts", "list", "--json"))["items"]
    return [(item["kind"], item["details"]["account"]) for item in items]


def test_accounts_that_had_one_file_name_stop_every_command_but_halt(pbt: Pbt, home: Path) -> None:
    before = refused_home(pbt, home)

    error = failed(pbt("connectors", "accounts", "--json"), "CONNECTOR_CONFIG", 1)
    assert "fake-otp-main.enc" in error["message"] and "No file was changed" in error["message"]
    for argv in (
        ("resume", "fake:main"),
        ("disable", "fake:main"),
        ("auth", "fake:main"),
        ("remove", "fake:main", "--yes"),
    ):
        failed(pbt("connectors", *argv, "--json"), "CONNECTOR_CONFIG", 1)
    assert account_files_of(home) == before


def test_halt_while_the_file_move_is_refused_writes_its_own_halt_file(pbt: Pbt, home: Path) -> None:
    before = refused_home(pbt, home)
    root = home / "connectors"

    out = pbt("connectors", "halt", "fake:main", "--reason", "drill", "--json")
    document = one_document(out)
    assert out.code == 0 and document["ok"] is True, document
    data = document["data"]
    assert (data["action"], data["key"], data["reason"]) == ("halt", "fake:main", "drill")
    assert data["account"]["halted"] is True
    (pending,) = document["warnings"]
    assert pending.startswith("the account file move is pending: ")
    assert "fake-otp-main.enc" in pending and "No file was changed" in pending
    assert json.loads((root / "fake-main.halt").read_text())["reason"] == "drill"
    # Recorded and alerted as any halt; nothing was renamed, only fake:main's files changed.
    assert halt_kinds(home, "fake", "main") == ["halt"]
    assert alerts_of(pbt) == [("live_halted", "fake:main")]
    after = account_files_of(home)
    assert set(after) - set(before) == {"fake-main.halt", "fake-main.events.jsonl"}
    assert {name: after[name] for name in before if name != "fake-main.enc"} == {
        name: data for name, data in before.items() if name != "fake-main.enc"
    }
    failed(pbt("connectors", "accounts", "--json"), "CONNECTOR_CONFIG", 1)

    again = pbt("connectors", "halt", "fake:main", "--reason", "drill")
    assert again.code == 0, again.stdout + again.stderr
    assert "halt: fake:main (drill)" in again.stdout
    assert "Warning: the account file move is pending: " in again.stdout
    assert alerts_of(pbt) == [("live_halted", "fake:main")]


def test_halt_of_an_account_whose_document_cannot_be_read_names_what_it_skipped(
    pbt: Pbt, home: Path
) -> None:
    before = refused_home(pbt, home)
    root = home / "connectors"

    for target, stem in (("fake-otp:main", "fake%2Dotp-main"), ("fake:Desk-1", DESK)):
        out = pbt("connectors", "halt", target, "--json")
        document = one_document(out)
        assert out.code == 0 and document["ok"] is True, document
        assert document["data"]["account"] is None
        pending, unread = document["warnings"]
        assert pending.startswith("the account file move is pending: ")
        assert unread.startswith(f"the account document of {target} cannot be read (")
        assert unread.endswith("the halt is not recorded in the account trail and raised no alert.")
        assert json.loads((root / f"{stem}.halt").read_text())["reason"] == ""
        assert not (root / f"{stem}.events.jsonl").exists()
    assert alerts_of(pbt) == []
    after = account_files_of(home)
    assert set(after) - set(before) == {"fake%2Dotp-main.halt", f"{DESK}.halt"}
    assert {name: after[name] for name in before} == before


def test_halt_then_resume_after_the_move_is_done(pbt: Pbt, home: Path) -> None:
    refused_home(pbt, home)
    root = home / "connectors"
    ok(pbt("connectors", "halt", "fake:main", "--json"))
    ok(pbt("connectors", "halt", "fake:Desk-1", "--reason", "drill", "--json"))
    # The refusal is settled: the document goes back to the name of the account it belongs to.
    (root / "fake-otp-main.enc").rename(root / "fake%2Dotp-main.enc")

    listed = ok(pbt("connectors", "accounts", "--json"))["accounts"]
    halted = {row["key"]: row["halted"] for row in listed}
    assert halted == {
        "fake-otp:main": False,
        "fake:Desk-1": True,
        "fake:main": True,
        "fake:otp-main": False,
    }
    assert not list(root.glob("fake-Desk-1.*"))
    assert (root / f"{DESK}.enc").is_file()
    for target in ("fake:main", "fake:Desk-1"):
        assert ok(pbt("connectors", "resume", target, "--json"))["account"]["halted"] is False
    assert not (root / "fake-main.halt").exists() and not (root / f"{DESK}.halt").exists()
    assert halt_kinds(home, "fake", "main") == ["halt", "resume"]
    assert halt_kinds(home, "fake", "Desk-1") == ["resume"]
    assert ok(pbt("connectors", "halt", "fake:Desk-1", "--json"))["account"]["halted"] is True
    assert halt_kinds(home, "fake", "Desk-1") == ["resume", "halt"]


# -- functional: the DNSE sandbox, each step its own vth process ----------------------------------

DNSE = "dnse-sandbox:main"

# A person at a terminal: runs argv[2:] on a new pseudo-terminal and types the next answer of the
# JSON list argv[1] each time its prompt shows whole (it ends in ": "; a hidden answer typed before
# that is dropped, as the terminal turns its echo off). Prints all that the terminal showed.
# Ctrl-C waits until the command sleeps in its read, as it does when a person has read the prompt:
# Python notes a signal between the prompt and the read, and the read then waits all the same.
TYPIST = """\
import json, os, pty, sys, time
answers = json.loads(sys.argv[1])
pid, fd = pty.fork()
if pid == 0:
    os.execv(sys.argv[2], sys.argv[2:])
def until_it_waits():
    same, last = 0, None
    while same < 10:  # asleep, and not woken once in ten looks
        time.sleep(0.01)
        with open(f"/proc/{pid}/status") as file:
            now = [x for x in file if x.startswith(("State", "voluntary"))]
        same = same + 1 if now == last and "S (sleeping)" in now[0] else 0
        last = now
shown, seen = b"", 0
while True:
    try:
        chunk = os.read(fd, 65536)
    except OSError:
        break
    if not chunk:
        break
    shown += chunk
    if answers and answers[0][0].encode() in shown[seen:] and shown.endswith(b": "):
        seen = len(shown)
        key = answers.pop(0)[1].encode()
        if key == b"\\x03":
            until_it_waits()
        os.write(fd, key if key == b"\\x03" else key + b"\\n")  # Ctrl-C needs no Enter
sys.stdout.write(shown.decode())
sys.exit(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]))
"""


class Desk:
    """The stand-in venue of these processes: its state and its requests are files between them."""

    def __init__(self, folder: Path) -> None:
        self.book, self.wire = folder / "book.json", folder / "wire"
        self.paths = write_site(folder / "site", self.book, self.wire, "dnse-sandbox", fills=True)

    @property
    def venue(self) -> Exchange:
        found = Exchange(lambda: datetime.now(UTC), coded=True)
        if self.book.exists():
            found.load(self.book)
        return found

    def limit_next(self, method: str) -> None:
        venue = self.venue
        venue.inject("limited", method)
        venue.save(self.book)

    @property
    def requests(self) -> list[str]:
        return self.wire.read_text("utf-8").splitlines() if self.wire.exists() else []

    @property
    def sent(self) -> int:
        """The orders that were sent."""
        return sum(line.startswith("POST ") and line.endswith("/order") for line in self.requests)

    @property
    def sign_ins(self) -> tuple[int, int]:
        """The codes that were sent and the sessions that were made."""
        return self.venue.codes_sent, len(self.venue.sessions)


@pytest.fixture
def desk(tmp_path_factory: pytest.TempPathFactory) -> Desk:
    return Desk(tmp_path_factory.mktemp("desk"))


@pytest.fixture
def step(home: Path, desk: Desk) -> Pbt:
    """One ``vth`` process in ``home`` against the stand-in: ``input`` on a pipe, or typed on a
    terminal of its own that answers the prompts of ``typed`` in turn."""
    from tests.cli.conftest import Out as Result

    vth = str(Path(sys.executable).parent / "vth")

    def run(
        *args: str,
        input: str = "",
        typed: Any = None,
        run_id: str | None = None,
        seconds: float = 600,
    ) -> Result:
        environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
        environ |= {
            "HOME": str(home),
            "PYTHONPATH": desk.paths,
            **({} if run_id is None else {"VT_RUN_ID": run_id}),
        }
        person = [] if typed is None else [sys.executable, "-c", TYPIST, json.dumps(typed)]
        done = subprocess.run(
            [*person, vth, *args, "--home", str(home)],
            capture_output=True,
            text=True,
            env=environ,
            input=input,
            timeout=seconds,
        )
        assert "desk-session-" not in done.stdout + done.stderr
        assert API_SECRET not in done.stdout + done.stderr
        return Result(done.returncode, done.stdout, done.stderr)

    return run


def test_dnse_sandbox_from_the_sign_in_to_a_holding_each_step_its_own_process(
    step: Pbt, home: Path, desk: Desk
) -> None:
    keys = json.dumps({"api_key": API_KEY, "api_secret": API_SECRET})
    # 200 shares of HPG at 20,000 rest below the market; at 25,000 the venue fills them.
    order = {"symbol": "HPG", "side": "BUY", "type": "LIMIT", "tif": "DAY", "qty": "200"}
    rests = json.dumps({**order, "client_order_id": "rests", "limit_price": "20000"})
    fills_at_once = json.dumps({**order, "client_order_id": "fills", "limit_price": "25000"})
    submit = ("connectors", "submit", DNSE, "--order", "-", "--json")

    add = ("connectors", "add", "dnse-sandbox", "--account", "main", "--env", "sandbox")
    ok(step(*add, "--fields-file", "-", "--json", input=keys))

    # Sign in: without a code the exit code is 6; a person at a terminal asks for the mail with
    # an empty code, then types the code it brought.
    assert waiting(step("connectors", "auth", DNSE, "--json"))["step"]["id"] == "otp"
    assert desk.sign_ins == (0, 0)
    answers = [["Method", ""], ["Code", ""], ["Method", ""], ["Code", CODE]]
    signed_in = step("connectors", "auth", DNSE, typed=answers)
    assert signed_in.code == 0, signed_in.stdout
    assert CODE not in signed_in.stdout  # typed without an echo
    assert desk.sign_ins == (1, 1)

    # Every later step is a new process that uses the stored token: no second sign-in.
    cap = ("--max-order-value", "10000000", "--caps-currency", "VND")
    ok(step("connectors", "enable", DNSE, *cap, "--json"))
    dry = ok(step(*submit, input=rests))
    assert dry["dry_run"] is True and desk.sent == 0
    ok(step(*submit, "--live", input=rests))
    assert desk.sent == 1
    (resting,) = ok(step("connectors", "orders", DNSE, "--open", "--json"))["open_orders"]
    assert (resting["client_order_id"], resting["filled_qty"]) == ("rests", "0")
    ok(step("connectors", "cancel", DNSE, "--client-order-id", "rests", "--json"))
    assert desk.venue.row(resting["venue_order_id"])["status"] == "CANCELED"

    ok(step(*submit, "--live", input=fills_at_once))
    (fill,) = ok(step("connectors", "fills", DNSE, "--json"))["fills"]
    assert (fill["client_order_id"], fill["qty"], fill["price"]) == ("fills", "200", "25000")
    assert fill["source"] == "order"
    (holding,) = ok(step("connectors", "account", DNSE, "--json"))["positions"]
    assert (holding["symbol"], holding["qty"]) == ("HPG", "200")

    # The same two answers as a person reads them.
    shown = step("connectors", "fills", DNSE, typed=[])
    assert shown.code == 0 and "25000" in shown.stdout and "Source" in shown.stdout
    shown = step("connectors", "account", DNSE, typed=[])
    assert shown.code == 0 and "HPG" in shown.stdout

    assert desk.sign_ins == (1, 1)
    assert {line.split()[1] for line in desk.requests} == {"sb-openapi.dnse.com.vn"}
    for path in home.rglob("*"):
        if path.is_file():
            stored = path.read_bytes()
            assert b"desk-session-" not in stored, path
            assert API_SECRET.encode() not in stored, path

    # Removing the account ends the sign-in: the next command has no account to use.
    ok(step("connectors", "remove", DNSE, "--yes", "--json"))
    assert step("connectors", "account", DNSE, "--json").code != 0


@pytest.mark.parametrize(
    "typed", [["API key"], ["API key", "API secret"]], ids=["visible", "hidden"]
)
def test_one_ctrl_c_on_a_real_terminal_ends_add(
    step: Pbt, home: Path, desk: Desk, typed: list[str]
) -> None:
    answers = [[label, API_KEY] for label in typed[:-1]] + [[typed[-1], CTRL_C]]
    add = ("connectors", "add", "dnse-sandbox", "--account", "main", "--env", "sandbox")
    out = step(*add, typed=answers, seconds=60)
    assert out.code == 4 and "CANCELLED" in out.stdout, out.stdout
    assert not (home / "connectors").exists()
    assert desk.requests == []


@pytest.mark.parametrize("typed", [["Method"], ["Method", "Code"]], ids=["visible", "hidden"])
def test_one_ctrl_c_on_a_real_terminal_ends_auth(
    step: Pbt, home: Path, desk: Desk, typed: list[str]
) -> None:
    keys = json.dumps({"api_key": API_KEY, "api_secret": API_SECRET})
    add = ("connectors", "add", "dnse-sandbox", "--account", "main", "--env", "sandbox")
    ok(step(*add, "--fields-file", "-", "--json", input=keys))
    answers = [[label, ""] for label in typed[:-1]] + [[typed[-1], CTRL_C]]
    out = step("connectors", "auth", DNSE, typed=answers, seconds=60)
    assert out.code == 4 and "CANCELLED" in out.stdout, out.stdout
    assert desk.sign_ins == (0, 0)  # no code was asked for and no session was made


def test_the_schedule_of_a_dnse_sign_in_raises_one_alert_and_asks_for_no_code(
    step: Pbt, home: Path, desk: Desk
) -> None:
    keys = json.dumps({"api_key": API_KEY, "api_secret": API_SECRET})
    add = ("connectors", "add", "dnse-sandbox", "--account", "main", "--env", "sandbox")
    ok(step(*add, "--fields-file", "-", "--json", input=keys))
    for _ in range(2):
        waiting(step("connectors", "auth", DNSE, "--json", run_id="run-monday"))
    (alert,) = code_alerts(home)
    assert (alert["subject"], alert["count"]) == ("dnse-sandbox needs your code", 1)
    assert alert["link"] == f"/live/accounts?account={DNSE}"
    assert desk.sign_ins == (0, 0)


def test_auth_of_dnse_without_a_terminal_exits_6_each_time_while_the_code_is_awaited(
    step: Pbt, home: Path, desk: Desk
) -> None:
    keys = json.dumps({"api_key": API_KEY, "api_secret": API_SECRET})
    add = ("connectors", "add", "dnse-sandbox", "--account", "main", "--env", "sandbox")
    ok(step(*add, "--fields-file", "-", "--json", input=keys))
    first = waiting(step("connectors", "auth", DNSE, "--json"))
    requests = len(desk.requests)
    for _ in range(3):
        again = waiting(step("connectors", "auth", DNSE, "--json"))
        assert again["step"] == first["step"]
        assert again["step"]["id"] == "otp"
    assert (len(desk.requests), desk.sign_ins) == (requests, (0, 0))
    assert code_alerts(home) == []  # only a scheduled run raises one


def test_a_rate_limit_is_shown_and_the_next_order_needs_no_code(step: Pbt, desk: Desk) -> None:
    keys = json.dumps({"api_key": API_KEY, "api_secret": API_SECRET})
    code = json.dumps({"method": "mail", "code": CODE})
    order = {"symbol": "HPG", "side": "BUY", "type": "LIMIT", "tif": "DAY", "qty": "200",
             "limit_price": "20000"}  # fmt: skip
    first, second = (json.dumps({**order, "client_order_id": name}) for name in ("one", "two"))
    submit = ("connectors", "submit", DNSE, "--order", "-", "--live")

    add = ("connectors", "add", "dnse-sandbox", "--account", "main", "--env", "sandbox")
    ok(step(*add, "--fields-file", "-", "--json", input=keys))
    waiting(step("connectors", "auth", DNSE, "--json"))
    ok(step("connectors", "auth", DNSE, "--fields-file", "-", "--json", input=code))
    cap = ("--max-order-value", "10000000", "--caps-currency", "VND")
    ok(step("connectors", "enable", DNSE, *cap, "--json"))

    # A read.
    desk.limit_next("GET")
    read = failed(step("connectors", "account", DNSE, "--json"), "CONNECTOR_RATE_LIMITED", 5)
    assert "rate limit was reached" in read["message"]

    # An order, as a person at a terminal reads it: it is sent once.
    desk.limit_next("POST")
    refused = step(*submit, input=first)
    assert refused.code == 5
    said = " ".join((refused.stdout + refused.stderr).split())
    assert "rate limit was reached" in said
    assert "otp" not in said and "API secret" not in said
    assert (desk.sent, len(desk.venue.orders)) == (1, 0)

    # The same id is not sent again; the next order goes out on the same sign-in.
    failed(step(*submit, "--json", input=first), "ORDER_UNKNOWN", 5)
    assert desk.sent == 1
    ok(step(*submit, "--json", input=second))
    assert (desk.sent, len(desk.venue.orders)) == (2, 1)
    assert desk.sign_ins == (0, 1)


def test_the_stand_in_of_these_tests_leaves_the_demo_guard_in_force(desk: Desk) -> None:
    program = (
        "import asyncio, sys\n"
        "from vector_trading.connectors.demo_guard import demo_client\n"
        "async def main():\n"
        "    async with demo_client('dnse-sandbox') as client:\n"
        "        await client.get(sys.argv[1])\n"
        "asyncio.run(main())\n"
    )
    environ = {**os.environ, "PYTHONPATH": desk.paths}
    for url in ("https://openapi.dnse.com.vn/accounts", "https://example.com/"):
        done = subprocess.run(
            [sys.executable, "-c", program, url],
            capture_output=True, text=True, env=environ, timeout=600,
        )  # fmt: skip
        assert done.returncode != 0 and "AccountHalted" in done.stderr, done.stderr
    assert desk.requests == []


# -- an account whose plugin was removed (Spec 33 section 7.1) ------------------------------------

PLUGIN = "equitysi.demo-connector"
PLUGIN_CODE = """\
from dataclasses import replace

from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment

LIVE = replace(FakeConnector.capabilities, environments=(Environment.LIVE,))


class Demo(FakeConnector):
    id = "{connector_id}"
    capabilities = LIVE


def connectors():
    return [Demo]
"""


class Plugin:
    """A connector package on ``sys.path``: installed as pip lays it out, removed as pip does."""

    def __init__(
        self,
        site: Path,
        name: str = PLUGIN,
        connector_id: str = "demo-venue",
        module: str = "vth_test_demo_connector",
        version: str = "0.1.0",
    ) -> None:
        self.site = site
        self.module = module
        info = site / f"{re.sub('[-.]', '_', name)}-{version}.dist-info"
        info.mkdir(parents=True)
        code = PLUGIN_CODE.replace("{connector_id}", connector_id)
        (site / f"{self.module}.py").write_text(code)
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
        (info / "RECORD").write_text(f"{self.module}.py,,\n")
        (info / "entry_points.txt").write_text(
            f"[vector_trading.connectors]\ndemo = {self.module}:connectors\n"
        )

    def remove(self) -> None:
        """The next command is a new process: nothing of the package is left in this one."""
        shutil.rmtree(self.site)
        self.forget()

    def forget(self) -> None:
        sys.modules.pop(self.module, None)
        importlib.invalidate_caches()
        registry.clear()


@pytest.fixture
def plugin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Plugin]:
    installed = Plugin(tmp_path / "plugin-site")
    monkeypatch.syspath_prepend(str(installed.site))
    registry.clear()
    yield installed
    installed.forget()


@pytest.fixture
def orphan(pbt: Pbt, plugin: Plugin) -> Plugin:
    """One good account and one whose plugin is gone."""
    authed(pbt, "fake:main")
    authed(pbt, "demo-venue:old", env="live")
    plugin.remove()
    return plugin


def test_accounts_list_an_orphan_beside_a_good_account(pbt: Pbt, orphan: Plugin) -> None:
    rows = {v["key"]: v for v in ok(pbt("connectors", "accounts", "--json"))["accounts"]}
    assert list(rows) == ["demo-venue:old", "fake:main"]
    assert rows["fake:main"]["unavailable"] is None
    lost = rows["demo-venue:old"]["unavailable"]
    assert lost["plugin"] == PLUGIN
    assert f"Install the plugin '{PLUGIN}'" in lost["reason"]
    assert "vth connectors remove demo-venue:old" in lost["reason"]
    assert (rows["demo-venue:old"]["environment"], rows["demo-venue:old"]["halted"]) == (
        "LIVE",
        False,
    )
    # Without its class every stored field counts as secret: no value and no fingerprint.
    assert {f["name"]: f["fingerprint"] for f in rows["demo-venue:old"]["fields"]} == {
        "api_key": None,
        "api_secret": None,
    }
    out = pbt("connectors", "accounts")
    assert out.code == 0, out.stderr
    table, _, lines = out.stdout.partition("Not available\n")
    assert "demo-venue:old" in table and "fake:main" in table
    assert "demo-venue:old" in lines and PLUGIN in lines and "fake:main" not in lines
    assert MARKER not in out.stdout + json.dumps(rows)


def test_positions_name_the_orphan_they_leave_out(pbt: Pbt, orphan: Plugin) -> None:
    for by in ("account", "symbol"):
        data = ok(pbt("connectors", "positions", "--by", by, "--json"))
        assert {row["symbol"] for row in data["positions"]} == {"BTCUSDT", "ETHUSDT"}
        assert [e["key"] for e in data["errors"]] == ["demo-venue:old"]
        assert data["errors"][0]["code"] == "CONNECTOR_ENVIRONMENT_UNAVAILABLE"
        assert PLUGIN in data["errors"][0]["message"]
    text = pbt("connectors", "positions", "--by", "symbol").stdout
    assert "Not read" in text and "demo-venue:old" in text and PLUGIN in text


def test_venues_count_an_orphan_and_name_the_package(
    pbt: Pbt, home: Path, plugin: Plugin, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live = Plugin(
        tmp_path / "live-site", "vector-trading-connectors", "binance", "vth_test_live", "0.2.0"
    )
    monkeypatch.syspath_prepend(str(live.site))
    live.forget()
    _kept_account(home, "binance-sandbox")
    add_account(pbt, "binance:old", env="live")
    add_account(pbt, "demo-venue:old", env="live")
    plugin.remove()
    live.remove()
    rows = {row["venue"]: row for row in ok(pbt("connectors", "venues", "--json"))["venues"]}
    assert (rows["binance"]["accounts"], rows["binance"]["readiness"]) == (2, "not_installed")
    assert rows["binance"]["package"] == "vector-trading-connectors"


def test_an_orphan_is_removed_without_its_plugin(
    pbt: Pbt, orphan: Plugin, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = home / "connectors"
    assert (folder / "demo%2Dvenue-old.enc").is_file()
    deleted: list[str] = []
    real = FileStore.delete

    def delete(self: FileStore, connector: str, account: str) -> bool:
        deleted.append(f"{connector}:{account}")
        return real(self, connector, account)

    async def no_venue(self: ConnectorService, document: AccountDocument) -> None:
        raise AssertionError("a removal builds no connector")

    monkeypatch.setattr(FileStore, "delete", delete)
    monkeypatch.setattr(ConnectorService, "_connector", no_venue)
    out = pbt("connectors", "remove", "demo-venue:old", "--yes", "--json")
    assert (ok(out)["key"], ok(out)["removed"]) == ("demo-venue:old", True)
    assert MARKER not in out.stdout + out.stderr
    assert deleted == ["demo-venue:old"]
    assert [path.name for path in folder.glob("*.enc")] == ["fake-main.enc"]
    listed = ok(pbt("connectors", "accounts", "--json"))["accounts"]
    assert [view["key"] for view in listed] == ["fake:main"]
    # A second removal finds no account, and deletes nothing.
    failed(
        pbt("connectors", "remove", "demo-venue:old", "--yes", "--json"), "CONNECTOR_NOT_FOUND", 1
    )
    assert deleted == ["demo-venue:old"]


@pytest.mark.parametrize(
    "words",
    [
        ("submit", "demo-venue:old", "--order", "-", "--live"),
        ("auth", "demo-venue:old", "--fields-file", "-"),
        ("cancel", "demo-venue:old", "--client-order-id", "c1"),
        ("account", "demo-venue:old"),
        ("enable", "demo-venue:old", "--max-order-value", "9", "--caps-currency", "USDT",
         "--live", "--i-understand-live-risk"),
    ],
    ids=lambda words: words[0],
)  # fmt: skip
def test_nothing_else_works_on_an_orphan(
    pbt: Pbt, orphan: Plugin, home: Path, words: tuple[str, ...]
) -> None:
    before = (home / "connectors" / "demo%2Dvenue-old.enc").read_bytes()
    given = json.dumps(ORDER) if words[0] == "submit" else CREDENTIALS
    out = pbt("connectors", *words, "--json", input=given)
    error = failed(out, "CONNECTOR_ENVIRONMENT_UNAVAILABLE", 1)
    assert error["details"]["install"] == PLUGIN
    assert not (home / "connectors" / "demo%2Dvenue-old.sends.jsonl").exists()
    assert (home / "connectors" / "demo%2Dvenue-old.enc").read_bytes() == before


def test_an_orphan_of_an_unknown_plugin_says_so(pbt: Pbt, orphan: Plugin, home: Path) -> None:
    kept = home / "connectors" / "plugins.json"
    assert json.loads(kept.read_text()) == {"demo-venue": PLUGIN}
    assert kept.stat().st_mode & 0o777 == 0o600
    for text in (None, "not json", "[]", '{"demo-venue": 3}'):
        kept.unlink(missing_ok=True)
        if text is not None:
            kept.write_text(text)
        rows = {v["key"]: v for v in ok(pbt("connectors", "accounts", "--json"))["accounts"]}
        lost = rows["demo-venue:old"]["unavailable"]
        assert lost["plugin"] is None
        assert "Install the plugin that ships it" in lost["reason"]


def test_core_accounts_keep_no_plugin_names(pbt: Pbt, home: Path) -> None:
    add_account(pbt)
    assert not (home / "connectors" / "plugins.json").exists()


@pytest.fixture
def uninstalls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """``plugins remove`` typed on a terminal; the packages it would uninstall."""
    from vector_trading.services import plugin_install

    done: list[str] = []

    def remove(text: str, **_: Any) -> dict[str, Any]:
        done.append(text)
        return {
            "action": "remove", "name": text, "status": "changed", "before": None, "after": None,
            "error": None, "restart_required": True,
        }  # fmt: skip

    monkeypatch.setattr(runner, "_typed_local", lambda forms: True)
    monkeypatch.setattr(plugin_install, "remove", remove)
    return done


def test_plugins_remove_names_the_accounts_and_asks(
    pbt: Pbt, plugin: Plugin, uninstalls: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    authed(pbt, "fake:main")
    add_account(pbt, "demo-venue:old", env="live")
    add_account(pbt, "demo-venue:two", env="live")
    refused = pbt("plugins", "remove", PLUGIN, "--json")
    failed(refused, "CONFIG_ERROR", 1)
    assert "demo-venue:old, demo-venue:two" in refused.stderr
    assert "fake:main" not in refused.stderr
    assert uninstalls == []

    monkeypatch.setattr(cli, "_can_prompt", lambda env: True)
    declined = pbt("plugins", "remove", "equitysi/demo-connector", input="n\n")
    assert (declined.code, uninstalls) == (4, [])
    assert declined.stderr.index("demo-venue:old") < declined.stderr.index("Remove equitysi")
    assert pbt("plugins", "remove", PLUGIN, input="y\n").code == 0
    assert uninstalls == [PLUGIN]

    monkeypatch.setattr(cli, "_can_prompt", lambda env: False)
    named = pbt("plugins", "remove", PLUGIN, "--yes", "--json")
    assert ok_plugin(named)["status"] == "changed"
    assert "demo-venue:old, demo-venue:two" in named.stderr
    assert uninstalls == [PLUGIN, PLUGIN]


def ok_plugin(out: Out) -> dict[str, Any]:
    assert out.code == 0, out.stdout + out.stderr
    data: dict[str, Any] = json.loads(out.stdout)["data"]
    return data


def test_plugins_remove_asks_nothing_when_no_account_uses_it(
    pbt: Pbt, plugin: Plugin, uninstalls: list[str]
) -> None:
    authed(pbt, "fake:main")
    for name in (PLUGIN, "vector-trading-exec"):
        out = pbt("plugins", "remove", name, "--json")
        assert ok_plugin(out)["status"] == "changed"
        assert "unavailable" not in out.stderr
    assert uninstalls == [PLUGIN, "vector-trading-exec"]


def test_plugins_remove_takes_out_a_package_that_does_not_load(
    pbt: Pbt, plugin: Plugin, uninstalls: list[str]
) -> None:
    """Its accounts are named all the same: the package is not imported to find them."""
    add_account(pbt, "demo-venue:old", env="live")
    (plugin.site / f"{plugin.module}.py").write_text("raise RuntimeError('broken')\n")
    plugin.forget()
    failed(pbt("plugins", "remove", PLUGIN, "--json"), "CONFIG_ERROR", 1)
    assert uninstalls == []
    out = pbt("plugins", "remove", PLUGIN, "--yes", "--json")
    assert ok_plugin(out)["status"] == "changed"
    assert "accounts: demo-venue:old" in out.stderr
    assert uninstalls == [PLUGIN] and plugin.module not in sys.modules


# -- who may order --------------------------------------------------------------------------------

READER = "dnse-lightspeed-api-v2"
REFUSAL = (
    f"The connector '{READER}' reads the live account only. Nothing was sent. Use the broker's own "
    "app to place or cancel an order."
)


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> Iterator[Recording]:
    """Every request that would leave this process; nothing does."""
    seen = Recording()

    async def answer(_: Any, request: httpx.Request) -> httpx.Response:
        return await seen.handle_async_request(request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)
    no_sockets(monkeypatch)
    yield seen
    registry.clear()


def install_sending(
    monkeypatch: pytest.MonkeyPatch, site: Path, name: str, connector_id: str, env: str, host: str
) -> None:
    """Install a package whose connector sends one HTTP request for every operation."""
    package = InstalledPackage(site, name, connector_id, "python.order_double:OrderDouble")
    cls: Any = package.load(monkeypatch)
    environment = Environment(env.upper())
    double = order_double(connector_id, environment, host=host)
    for attribute in ("hosts", "base_urls", "capabilities", "network", "built", "name"):
        setattr(cls, attribute, getattr(double, attribute))
    registry.clear()


def test_a_connector_that_only_reads_refuses_every_order_command(
    pbt: Pbt, home: Path, tmp_path: Path, wire: Recording, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_sending(
        monkeypatch, tmp_path / "site", f"kimnt93.{READER}", READER, "live", "openapi.dnse.com.vn"
    )
    authed(pbt, f"{READER}:main", env="live")
    assert wire.requests and wire.writes == []
    wire.requests.clear()
    order = json.dumps({**ORDER, "type": "LIMIT", "limit_price": "20000", "tif": "GTC"})
    commands = (
        ("enable", f"{READER}:main", "--max-order-value", "1000", "--caps-currency", "USDT",
         "--live", "--i-understand-live-risk"),
        ("enable", f"{READER}:main"),
        ("submit", f"{READER}:main", "--order", "-", "--live"),
        ("cancel", f"{READER}:main", "--client-order-id", "c1"),
    )  # fmt: skip
    for command in commands:
        stdin = order if command[0] == "submit" else None
        error = failed(pbt("connectors", *command, "--json", input=stdin), "CONNECTOR_HALTED", 1)
        assert error["message"] == REFUSAL, command
        assert error["details"]["reason"] == "orders_refused"
        assert error["details"]["guard"] == "order_right"
        plain = pbt("connectors", *command, input=stdin)
        assert plain.code == 1 and REFUSAL in plain.stderr
    assert wire.requests == []
    shown = ok(pbt("connectors", "accounts", "--json"))["accounts"]
    assert [row["live_enabled"] for row in shown] == [False]
    # The refusals are in the account's trail, and a dry run says the same without a request.
    log = ok(pbt("connectors", "log", f"{READER}:main", "--json"))
    assert log["items"] and wire.requests == []
    dry = ok(pbt("connectors", "submit", f"{READER}:main", "--order", "-", "--json", input=order))
    assert dry["would_submit"] is False and wire.requests == []


def test_the_official_demo_package_sends_one_order(
    pbt: Pbt, tmp_path: Path, wire: Recording, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = "dnse-sandbox:main"
    install_sending(
        monkeypatch,
        tmp_path / "site",
        "equitysi.dnse-sandbox",
        "dnse-sandbox",
        "sandbox",
        "sb-openapi.dnse.com.vn",
    )
    authed(pbt, target)
    enable = (
        "connectors", "enable", target, "--max-order-value", "1000", "--caps-currency", "USDT",
        "--json",
    )  # fmt: skip
    order = json.dumps({**ORDER, "type": "LIMIT", "limit_price": "20000", "tif": "GTC"})
    send = ("connectors", "submit", target, "--order", "-", "--live", "--json")
    # From a folder that no catalog lists it only reads ...
    refused = failed(pbt(*enable), "CONNECTOR_HALTED", 1)
    assert "vth plugins install equitysi.dnse-sandbox" in refused["message"]
    failed(pbt(*send, input=order), "CONNECTOR_HALTED", 1)
    assert wire.writes == []
    # ... and once its install is proved it orders.
    monkeypatch.setattr(install_proof, "problem", lambda cls, package: None)
    ok(pbt(*enable))
    wire.requests.clear()
    assert ok(pbt(*send, input=order))["ack"]["duplicate"] is False
    assert wire.writes == [("POST", "https://sb-openapi.dnse.com.vn/orders")]


def test_a_plugin_that_does_not_load_is_listed_and_the_others_work(
    pbt: Pbt, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = "vector_trading.connectors.fake:FakeConnector"
    broken = InstalledPackage(
        tmp_path / "one", "a.broken", "broken-venue", fake, "raise ImportError('no wire')"
    )
    good = InstalledPackage(
        tmp_path / "two", "a.good", "good-venue", "python.order_double:LiveVenue"
    )
    for package in (broken, good):
        monkeypatch.syspath_prepend(str(package.site))
    registry.clear()
    try:
        rows = {row["id"]: row for row in ok(pbt("connectors", "list", "--json"))["connectors"]}
        assert rows["good-venue"]["installed"] is True and "broken-venue" not in rows
        assert rows["a.broken:broken-venue"]["error"] == "ImportError: no wire"
        text = pbt("connectors", "list")
        assert text.code == 0 and "good-venue" in text.stdout
        assert "a.broken" in text.stdout and "ImportError: no wire" in text.stdout
        shown = pbt("connectors", "show", "a.broken:broken-venue")
        assert shown.code == 0 and "ImportError: no wire" in shown.stdout
        venues = ok(pbt("connectors", "venues", "--json"))["venues"]
        assert len(venues) == len(VENUES) and pbt("connectors", "venues").code == 0
        authed(pbt, "good-venue:main", env="live")
        authed(pbt, "fake:main")
        assert len(ok(pbt("connectors", "accounts", "--json"))["accounts"]) == 2
    finally:
        registry.clear()
