"""``pbt connectors`` (Spec 33 section 10): envelopes, inputs, the live guard and exit codes."""

import asyncio
import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from vector_trading.cli import runner
from vector_trading.cli.commands import connectors as cli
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
from vector_trading.errors import ConfigError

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
        if name.startswith("VT_CONNECTORS") or name == "VT_CANCEL_FILE":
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


def test_list_needs_no_connector_directory_and_creates_nothing(pbt: Pbt, home: Path) -> None:
    before = sorted(home.rglob("*"))
    out = pbt("connectors", "list", "--json")
    data = ok(out)
    assert one_document(out)["schema"] == "vt.connectors.list.v1"
    rows = {item["id"]: item for item in data["connectors"]}
    assert list(rows) == [
        "binance",
        "binance-demo",
        "binance-sandbox",
        "bybit",
        "bybit-sandbox",
        "dnse",
        "dnse-sandbox",
        "fake",
        "fake-otp",
        "fake-shared",
        "okx",
        "okx-sandbox",
        "ssi",
    ]
    assert {
        name: (row["kind"], row["venue"], row["installed"], row["install"])
        for name, row in rows.items()
        if name in ("binance", "binance-sandbox", "fake")
    } == {
        "binance": ("live", "binance", False, "vector-trading-connectors"),
        "binance-sandbox": ("sandbox", "binance", True, None),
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
        "binance-demo",
        "binance-sandbox",
        "bybit",
        "bybit-sandbox",
        "dnse",
        "dnse-sandbox",
        "fake",
        "fake-otp",
        "fake-shared",
        "okx",
        "okx-sandbox",
        "ssi",
    ]


def test_show_says_kind_venue_and_what_to_install(pbt: Pbt) -> None:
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


def test_add_takes_the_connectors_environment_without_env(pbt: Pbt) -> None:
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
        ("binance", "live", "vector-trading-connectors"),
    ],
)
def test_add_refuses_an_env_that_disagrees(
    pbt: Pbt, home: Path, connector_id: str, env: str, use: str
) -> None:
    out = pbt(
        "connectors", "add", connector_id, "--account", "main", "--env", env,
        "--fields-file", "-", "--json", input=CREDENTIALS,
    )  # fmt: skip
    error = failed(out, "CONNECTOR_ENVIRONMENT_UNAVAILABLE", 1)
    assert use in error["message"], error
    assert ok(pbt("connectors", "accounts", "--json"))["accounts"] == []


def _old_binance_account(home: Path) -> None:
    """An account document as the release before the split wrote it: the venue id, SANDBOX."""
    FileStore(home / "connectors").save(
        AccountDocument(
            connector="binance",
            account="main",
            environment=Environment.SANDBOX,
            created_at=datetime(2026, 11, 1, tzinfo=UTC),
            updated_at=datetime(2026, 11, 1, tzinfo=UTC),
            fields={"api_key": "key-0123456789", "api_secret": MARKER},
        )
    )


def test_an_old_account_keeps_working_and_doctor_calls_it_legacy(pbt: Pbt, home: Path) -> None:
    _old_binance_account(home)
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
    data = ok(pbt("connectors", "auth", "fake-otp:main", "--json"))
    assert data["authenticated"] is False
    step = data["step"]
    assert (step["id"], step["kind"]) == ("otp", "challenge")
    assert step["expires_at"].endswith("Z")
    assert data["account"]["pending"]["step_id"] == "otp"

    text = pbt("connectors", "auth", "fake-otp:main").stdout
    error = failed(pbt("connectors", "auth", "fake-otp:main", "--json"), "CONNECTOR_CONFIG", 1)
    assert error["details"]["missing"] == ["otp"]
    assert error["details"]["step"]["id"] == "otp"
    assert text == ""  # the error goes to stderr in text mode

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
    assert out.code == 0
    assert "otp (challenge)" in out.stdout
    assert "expires_at" in out.stdout and "(in 4m" in out.stdout
    assert "pending step" in out.stdout


def test_auth_streams_a_step_event_then_the_result(pbt: Pbt) -> None:
    add_account(pbt, "fake-otp:main")
    events = pbt("connectors", "auth", "fake-otp:main", "--ndjson").lines()
    assert [e["event"] for e in events] == ["start", "step", "result"]
    assert events[1]["step"]["id"] == "otp"
    assert events[2]["schema"] == "vt.connectors.auth.v1"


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


def test_positions_by_symbol_sum_quantities_and_values_exactly(pbt: Pbt) -> None:
    authed(pbt, "fake:main")
    authed(pbt, "fake:second")
    data = ok(pbt("connectors", "positions", "--by", "symbol", "--json"))
    assert data["by"] == "symbol" and data["errors"] == []
    assert data["positions"] == [
        {
            "symbol": "BTCUSDT",
            "currency": "USDT",
            "qty": "1.0",
            "avg_price": "30000",
            "market_value": "31000",
            "accounts": ["fake:main", "fake:second"],
        },
        {
            "symbol": "ETHUSDT",
            "currency": "USDT",
            "qty": "4",
            "avg_price": "1900",
            "market_value": "8000",
            "accounts": ["fake:main", "fake:second"],
        },
    ]
    error = failed(pbt("connectors", "positions", "--by", "nope", "--json"), "CONFIG_ERROR", 1)
    assert "--by" in error["message"]


def test_a_symbol_held_in_two_currencies_is_never_summed_across_them() -> None:
    from vector_trading.services.connector_positions import by_symbol

    def position(qty: str, value: str | None) -> dict[str, Any]:
        return {"symbol": "BTC", "qty": qty, "avg_price": "10", "market_value": value}

    rows = by_symbol(
        [
            ("a:usd", {"currency": "USD", "positions": [position("1", "11")]}),
            ("b:vnd", {"currency": "VND", "positions": [position("2", None)]}),
            ("c:usd", {"currency": "USD", "positions": [position("0.5", "6")]}),
        ]
    )
    assert [(r["currency"], r["qty"], r["market_value"], r["accounts"]) for r in rows] == [
        ("USD", "1.5", "17", ["a:usd", "c:usd"]),
        ("VND", "2", None, ["b:vnd"]),
    ]


def test_venues_count_the_accounts_of_a_venue(pbt: Pbt) -> None:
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
