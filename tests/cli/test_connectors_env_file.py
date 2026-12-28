"""``connectors add|auth|test --fields-env-file``: the demo connectors' keys from an env file.

Every value is fake and no test reaches a venue: the connectors and the venue of the sign-ins are
the ones of ``venue_double``. The one-time code is that venue's own, typed at the prompt.
"""

import builtins
import io
import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar

import pytest
from python.venue_double import (
    API_KEY,
    API_SECRET,
    CLASSES,
    CODE,
    Exchange,
    on_the_wire,
    serve,
    venue_class,
    write_site,
)

from tests.cli.conftest import Out
from vector_trading.cli import runner
from vector_trading.cli.commands import connectors as cli
from vector_trading.connectors import install_proof, registry
from vector_trading.connectors.credentials import FileStore
from vector_trading.connectors.env_aliases import SANDBOX_ENV_ALIASES, fields_from_env_text
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.models import ConnectorConfig, Environment

Pbt = Callable[..., Out]

BINANCE_KEY = "fake-binance-key-0001"
BINANCE_SECRET = "fake-binance-secret-0001"  # noqa: S105 - a fake test value
#: Names the file may hold besides the four; none of their values may come out anywhere.
DECOYS = {
    "BINANCE_LIVE_KEY": "fake-live-key-9901",
    "BINANCE_LIVE_SECRET": "fake-live-secret-9902",
    "API_KEY": "fake-generic-key-9903",
    "API_SECRET": "fake-generic-secret-9904",
    "VT_CONNECTORS_BINANCE_SANDBOX_API_SECRET": "fake-override-9905",
    "DNSE_OTP": "fake-otp-9906",
    "DNSE_PASSCODE": "fake-passcode-9907",
}
VALUES = (BINANCE_KEY, BINANCE_SECRET, *DECOYS.values())
ADD = ("connectors", "add", "binance-sandbox", "--account", "demo", "--env", "sandbox")
LIGHTSPEED = "dnse-lightspeed-api-v2-sandbox"
LIGHTSPEED_LIVE = "dnse-lightspeed-api-v2"
LIGHTSPEED_ADD = ("connectors", "add", LIGHTSPEED, "--account", "demo", "--env", "sandbox")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("VT_CONNECTORS") or name in {"VT_BOT_ID", "VT_DEMO_ONLY"}:
            monkeypatch.delenv(name)


SERVED = [
    *(CLASSES[name] for name in ("binance-demo", "binance-sandbox", "dnse-sandbox")),
    venue_class(LIGHTSPEED),
]


@pytest.fixture(autouse=True)
def plugins(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The plugins of the four connectors are installed."""
    serve(monkeypatch, *SERVED)
    registry.clear()
    yield
    registry.clear()


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The in-process run counts as a person's own terminal for the file check."""
    monkeypatch.setattr(runner, "_typed_local", lambda _values: True)


def env_file(tmp_path: Path, text: str, mode: int = 0o600, name: str = "creds.env") -> Path:
    path = tmp_path / name
    path.write_text(text)
    path.chmod(mode)
    return path


def binance_file(tmp_path: Path, mode: int = 0o600) -> Path:
    decoys = "".join(f"{name}={value}\n" for name, value in DECOYS.items())
    text = (
        "# sandbox keys\n"
        f"{decoys}"
        "not a variable line\n"
        f'export BINANCE_API_KEY="{BINANCE_KEY}"\n'
        f"BINANCE_API_SECRET='{BINANCE_SECRET}'\n"
        f"DNSE_API_KEY={DECOYS['API_KEY']}\n"
    )
    return env_file(tmp_path, text, mode)


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The path of every file this process opens; a test clears it once its own file is written."""
    paths: list[str] = []
    real = builtins.open

    def spy(file: Any, *args: Any, **kwargs: Any) -> Any:
        paths.append(str(file))
        return real(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", spy)
    monkeypatch.setattr(io, "open", spy)
    return paths


def document(out: Out) -> dict[str, Any]:
    body = json.loads(out.stdout.splitlines()[-1])
    assert isinstance(body, dict)
    return body


def ok(out: Out) -> dict[str, Any]:
    body = document(out)
    assert out.code == 0 and body["ok"] is True, out.stdout + out.stderr
    data = body["data"]
    assert isinstance(data, dict)
    return data


def waiting_step(out: Out) -> str:
    """The step a sign-in stopped at: a result, with the exit code of a code that is needed."""
    body = document(out)
    assert out.code == 6 and body["ok"] is True, out.stdout + out.stderr
    return str(body["data"]["step"]["id"])


def refused(out: Out, field: str = "fields_env_file") -> dict[str, Any]:
    body = document(out)
    assert out.code == 1 and body["ok"] is False, out.stdout + out.stderr
    error = body["error"]
    assert error["code"] == "CONNECTOR_CONFIG", error
    assert error["details"]["field"] == field, error
    assert isinstance(error, dict)
    return error


def assert_no_value(*texts: str) -> None:
    for text in texts:
        for value in VALUES:
            assert value not in text


def enc(home: Path, connector: str, account: str = "demo") -> Path:
    return FileStore(home / "connectors").path(connector, account)


def stored_fields(home: Path, connector: str, account: str = "demo") -> dict[str, str]:
    stored = FileStore(home / "connectors").load(connector, account)
    assert stored is not None
    return dict(stored.fields)


# -- the alias map ---------------------------------------------------------------------------------


def test_the_alias_map_is_the_demo_connectors_and_their_four_names() -> None:
    assert {key: dict(value) for key, value in SANDBOX_ENV_ALIASES.items()} == {
        "binance-demo": {"api_key": "BINANCE_API_KEY", "api_secret": "BINANCE_API_SECRET"},
        "binance-sandbox": {"api_key": "BINANCE_API_KEY", "api_secret": "BINANCE_API_SECRET"},
        "dnse-lightspeed-api-v2-sandbox": {
            "api_key": "DNSE_API_KEY",
            "api_secret": "DNSE_API_SECRET",
        },
        "dnse-sandbox": {"api_key": "DNSE_API_KEY", "api_secret": "DNSE_API_SECRET"},
    }


def test_only_the_connectors_two_names_are_read(tmp_path: Path) -> None:
    text = binance_file(tmp_path).read_text()
    assert fields_from_env_text("binance-sandbox", text) == {
        "api_key": BINANCE_KEY,
        "api_secret": BINANCE_SECRET,
    }
    text = "DNSE_API_KEY=k # note\nDNSE_API_SECRET=s1\nDNSE_API_SECRET=s2\nBINANCE_API_KEY=x\n"
    for connector in ("dnse-sandbox", LIGHTSPEED):
        assert fields_from_env_text(connector, text) == {"api_key": "k", "api_secret": "s2"}


@pytest.mark.parametrize(
    "connector",
    [
        "binance", "dnse", "fake", "okx-sandbox", "bybit-sandbox", LIGHTSPEED_LIVE,
        f"{LIGHTSPEED}-2", "dnse-lightspeed-api-v3-sandbox", LIGHTSPEED.upper(), "",
    ],
)  # fmt: skip
def test_the_parser_refuses_every_other_connector(connector: str) -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        fields_from_env_text(connector, "API_KEY=fake-generic-key-9903\n")
    assert caught.value.details["field"] == "fields_env_file"
    assert "9903" not in str(caught.value)


def test_a_missing_or_empty_name_is_named_without_a_value() -> None:
    with pytest.raises(ConnectorConfigError) as caught:
        fields_from_env_text(
            "binance-sandbox", f"BINANCE_API_KEY={BINANCE_KEY}\nBINANCE_API_SECRET=\n"
        )
    assert caught.value.details["missing"] == ["BINANCE_API_SECRET"]
    assert BINANCE_KEY not in str(caught.value) + json.dumps(caught.value.details)


# -- add ------------------------------------------------------------------------------------------


def test_add_stores_the_two_names_only_and_never_shows_a_value(
    pbt: Pbt, home: Path, tmp_path: Path, typed: None, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    out = pbt(*ADD, "--fields-env-file", str(binance_file(tmp_path)), "--json")
    data = ok(out)
    assert data["key"] == "binance-sandbox:demo"
    assert stored_fields(home, "binance-sandbox") == {
        "api_key": BINANCE_KEY,
        "api_secret": BINANCE_SECRET,
    }
    raw = enc(home, "binance-sandbox").read_bytes()
    assert all(value.encode() not in raw for value in VALUES)
    texts = [out.stdout, out.stderr, caplog.text]
    for args in (("connectors", "accounts", "--json"), ("connectors", "accounts"),
                 ("connectors", "list", "--json"), ("connectors", "doctor", "binance-sandbox:demo")):  # fmt: skip
        shown = pbt(*args)
        texts += [shown.stdout, shown.stderr]
    assert_no_value(*texts, caplog.text)


def test_a_file_other_users_can_read_is_refused(
    pbt: Pbt, home: Path, tmp_path: Path, typed: None
) -> None:
    path = binance_file(tmp_path, mode=0o644)
    out = pbt(*ADD, "--fields-env-file", str(path), "--json")
    error = refused(out)
    assert "chmod 600" in error["message"]
    assert_no_value(out.stdout, out.stderr)
    assert not enc(home, "binance-sandbox").exists()


@pytest.mark.parametrize(
    ("connector", "environment"),
    [
        ("binance", "live"),
        ("dnse", "live"),
        ("fake", "sandbox"),
        ("okx-sandbox", "sandbox"),
        (LIGHTSPEED_LIVE, "live"),
        ("no-such-sandbox", "sandbox"),
    ],
)
def test_every_other_connector_is_refused_before_the_file_is_read(
    pbt: Pbt, home: Path, tmp_path: Path, typed: None, connector: str, environment: str
) -> None:
    missing = tmp_path / "no-such.env"
    args = ("connectors", "add", connector, "--account", "demo", "--env", environment)
    out = pbt(*args, "--fields-env-file", str(missing), "--json")
    error = refused(out)
    assert "may hold a live key" in error["message"]
    assert not (home / "connectors").exists()


def test_a_sandbox_id_in_live_is_refused(pbt: Pbt, tmp_path: Path, typed: None) -> None:
    path = binance_file(tmp_path)
    out = pbt(*ADD[:-1], "live", "--fields-env-file", str(path), "--json")
    body = document(out)
    assert out.code != 0 and body["ok"] is False
    assert_no_value(out.stdout, out.stderr)


def test_the_option_does_not_combine_with_a_fields_file_or_stdin(
    pbt: Pbt, tmp_path: Path, typed: None
) -> None:
    path = str(binance_file(tmp_path))
    out = pbt(*ADD, "--fields-env-file", path, "--fields-file", "-", "--json", input="{}")
    assert "not both" in refused(out)["message"]
    assert "--fields-file -" in refused(pbt(*ADD, "--fields-env-file", "-", "--json"))["message"]


def test_a_missing_name_fails_and_names_it(pbt: Pbt, tmp_path: Path, typed: None) -> None:
    path = env_file(tmp_path, f"BINANCE_API_KEY={BINANCE_KEY}\n{list(DECOYS)[0]}=x\n")
    error = refused(pbt(*ADD, "--fields-env-file", str(path), "--json"))
    assert error["details"]["missing"] == ["BINANCE_API_SECRET"]


def test_a_program_or_a_bot_cannot_name_the_file(pbt: Pbt, tmp_path: Path) -> None:
    """No ``typed`` here: an in-process run is a program, as the gateway is."""
    out = pbt(*ADD, "--fields-env-file", str(binance_file(tmp_path)), "--json")
    body = document(out)
    assert body["ok"] is False
    assert "own terminal" in body["error"]["message"]
    assert_no_value(out.stdout, out.stderr)


# -- the guard ------------------------------------------------------------------------------------


class LookAlike(CLASSES["binance-sandbox"]):  # type: ignore[misc]
    """A class under the demo id that is not proved to be the one of its row's package."""

    built: ClassVar[list[str]] = []

    def __init__(self, config: ConnectorConfig, *args: Any, **kwargs: Any) -> None:
        type(self).built.append(config.account)
        super().__init__(config, *args, **kwargs)


@pytest.fixture
def look_alike(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """``binance-sandbox`` served by ``LookAlike``, whose install is not proved."""
    problem = install_proof.problem
    serve(monkeypatch, *(cls for cls in SERVED if cls.id != "binance-sandbox"), LookAlike)
    monkeypatch.setattr(install_proof, "problem", problem)
    registry.clear()
    LookAlike.built.clear()
    yield
    LookAlike.built.clear()


def test_the_option_refuses_a_class_that_its_plugin_does_not_serve(
    pbt: Pbt, home: Path, tmp_path: Path, typed: None, look_alike: None
) -> None:
    assert registry.discover()[("binance-sandbox", Environment.SANDBOX)] is LookAlike
    out = pbt(*ADD, "--fields-env-file", str(binance_file(tmp_path)), "--json")
    error = refused(out)
    assert error["details"]["reason"] == "sandbox_endpoint"
    assert "testnet.binance.vision" in error["message"]
    assert not enc(home, "binance-sandbox").exists()
    assert LookAlike.built == []


def test_the_setting_for_tests_takes_no_id_of_the_order_table(
    pbt: Pbt, home: Path, tmp_path: Path, typed: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    ok(pbt(*ADD, "--fields-env-file", str(binance_file(tmp_path)), "--json"))
    stored = enc(home, "binance-sandbox").read_bytes()
    monkeypatch.setenv("VT_CONNECTORS", f"{__name__}:LookAlike")
    LookAlike.built.clear()
    commands = (
        ("connectors", "doctor", "binance-sandbox:demo"),
        ("connectors", "account", "binance-sandbox:demo"),
        (*ADD[:4], "other", *ADD[5:], "--fields-env-file", str(binance_file(tmp_path))),
    )
    for command in commands:
        registry.clear()
        out = pbt(*command, "--json")
        error = document(out)["error"]
        assert out.code == 1 and error["code"] == "CONNECTOR_CONFIG", error
        assert "'binance-sandbox'" in error["message"]
        assert "Install that package" in error["message"]
        assert_no_value(out.stdout, out.stderr)
    assert LookAlike.built == []
    assert enc(home, "binance-sandbox").read_bytes() == stored
    assert not enc(home, "binance-sandbox", "other").exists()


def test_demo_only_still_refuses_an_account_added_this_way_off_its_sandbox(
    pbt: Pbt,
    tmp_path: Path,
    typed: None,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    ok(pbt(*ADD, "--fields-env-file", str(binance_file(tmp_path)), "--json"))
    # Later the id is served by another class: it may not order, in demo-only mode either.
    request.getfixturevalue("look_alike")
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    order = {
        "client_order_id": "env-file-1",
        "symbol": "BTCUSDT",
        "side": "BUY",
        "type": "LIMIT",
        "qty": "0.001",
        "limit_price": "20000",
        "tif": "GTC",
    }
    out = pbt(
        "connectors", "submit", "binance-sandbox:demo", "--order", "-", "--live", "--json",
        input=json.dumps(order),
    )  # fmt: skip
    body = document(out)
    assert out.code == 1 and body["error"]["code"] == "CONNECTOR_HALTED", body
    assert body["error"]["details"]["reason"] == "orders_refused"
    assert LookAlike.built == []
    assert_no_value(out.stdout, out.stderr)


# -- the DNSE LightSpeed sandbox ------------------------------------------------------------------


def test_the_lightspeed_sandbox_takes_its_key_from_the_file(
    pbt: Pbt,
    home: Path,
    tmp_path: Path,
    typed: None,
    opened: list[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    path = str(dnse_file(tmp_path))
    opened.clear()
    out = pbt(*LIGHTSPEED_ADD, "--fields-env-file", path, "--json")
    assert ok(out)["key"] == f"{LIGHTSPEED}:demo"
    assert opened.count(path) == 1  # the spy of the refusals below sees the one read
    assert stored_fields(home, LIGHTSPEED) == {"api_key": API_KEY, "api_secret": API_SECRET}
    raw = enc(home, LIGHTSPEED).read_bytes()
    assert API_KEY.encode() not in raw and API_SECRET.encode() not in raw
    shown = pbt("connectors", "accounts", "--json")
    texts = (out.stdout, out.stderr, shown.stdout, shown.stderr, caplog.text)
    assert_no_value(*texts)
    assert all(value not in text for text in texts for value in (API_KEY, API_SECRET))


def live_lightspeed() -> Any:
    """The live connector of the same plugin."""
    host = "openapi.dnse.com.vn"
    capabilities = CLASSES["dnse-sandbox"].capabilities
    return venue_class(
        LIGHTSPEED_LIVE,
        hosts={Environment.LIVE: (host,)},
        base_urls={Environment.LIVE: f"https://{host}"},
        capabilities=replace(capabilities, environments=(Environment.LIVE,)),
    )


def test_the_live_lightspeed_connector_is_refused_and_the_file_is_not_opened(
    pbt: Pbt,
    home: Path,
    tmp_path: Path,
    typed: None,
    opened: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    serve(monkeypatch, *SERVED, live_lightspeed())
    registry.clear()
    path = str(dnse_file(tmp_path))
    opened.clear()
    add = ("connectors", "add", LIGHTSPEED_LIVE, "--account", "main", "--env", "live")
    keys = json.dumps({"api_key": "fake-old-key", "api_secret": "fake-old-secret"})
    ok(pbt(*add, "--fields-file", "-", "--json", input=keys))
    stored = enc(home, LIGHTSPEED_LIVE, "main").read_bytes()
    for command in (
        (*add[:4], "other", *add[5:]),
        ("connectors", "auth", f"{LIGHTSPEED_LIVE}:main"),
        ("connectors", "test", LIGHTSPEED_LIVE),
    ):
        out = pbt(*command, "--fields-env-file", path, "--json")
        assert "may hold a live key" in refused(out)["message"]
        assert API_KEY not in out.stdout + out.stderr
    assert path not in opened
    assert enc(home, LIGHTSPEED_LIVE, "main").read_bytes() == stored
    assert not enc(home, LIGHTSPEED_LIVE, "other").exists()


@pytest.mark.parametrize(
    "address",
    [
        "https://openapi.dnse.com.vn",
        "https://sb-openapi.dnse.com.vn.example.com",
        "http://sb-openapi.dnse.com.vn",
        "https://sb-openapi.dnse.com.vn:8443",
    ],
)
def test_the_lightspeed_sandbox_at_another_address_is_refused_before_the_file_is_opened(
    pbt: Pbt,
    home: Path,
    tmp_path: Path,
    typed: None,
    opened: list[str],
    monkeypatch: pytest.MonkeyPatch,
    address: str,
) -> None:
    serve(monkeypatch, venue_class(LIGHTSPEED, base_urls={Environment.SANDBOX: address}))
    registry.clear()
    path = str(dnse_file(tmp_path))
    opened.clear()
    out = pbt(*LIGHTSPEED_ADD, "--fields-env-file", path, "--json")
    error = refused(out)
    assert error["details"]["reason"] == "sandbox_endpoint"
    assert "https://sb-openapi.dnse.com.vn," in error["message"]
    assert path not in opened
    assert not enc(home, LIGHTSPEED).exists()


def test_another_class_under_the_lightspeed_id_is_refused_before_the_file_is_opened(
    pbt: Pbt,
    home: Path,
    tmp_path: Path,
    typed: None,
    opened: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    problem = install_proof.problem
    other = venue_class(LIGHTSPEED)
    serve(monkeypatch, other)
    monkeypatch.setattr(install_proof, "problem", problem)  # its install is not proved
    registry.clear()
    assert registry.discover()[(LIGHTSPEED, Environment.SANDBOX)] is other
    path = str(dnse_file(tmp_path))
    opened.clear()
    out = pbt(*LIGHTSPEED_ADD, "--fields-env-file", path, "--json")
    assert refused(out)["details"]["reason"] == "sandbox_endpoint"
    assert path not in opened
    assert not enc(home, LIGHTSPEED).exists()


def test_a_lightspeed_file_that_others_can_read_is_refused(
    pbt: Pbt, home: Path, tmp_path: Path, typed: None, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    path = dnse_file(tmp_path)
    path.chmod(0o640)
    out = pbt(*LIGHTSPEED_ADD, "--fields-env-file", str(path), "--json")
    assert "chmod 600" in refused(out)["message"]
    for value in (API_KEY, API_SECRET):
        assert value not in out.stdout + out.stderr + caplog.text
    assert not enc(home, LIGHTSPEED).exists()


def test_test_and_auth_give_the_file_to_the_lightspeed_sandbox(
    pbt: Pbt, home: Path, tmp_path: Path, typed: None, dnse_venue: Exchange
) -> None:
    path = str(dnse_file(tmp_path))
    tested = pbt("connectors", "test", LIGHTSPEED, "--fields-env-file", path, "--json")
    assert (ok(tested)["accepted"], ok(tested)["kept"]) == (True, False)
    assert not enc(home, LIGHTSPEED, "test").exists()

    old = json.dumps({"api_key": "fake-old-key", "api_secret": "fake-old-secret"})
    ok(pbt(*LIGHTSPEED_ADD, "--fields-file", "-", "--json", input=old))
    auth = ("connectors", "auth", f"{LIGHTSPEED}:demo", "--fields-env-file", path, "--json")
    signed = pbt(*auth)
    assert waiting_step(signed) == "otp"
    assert stored_fields(home, LIGHTSPEED) == {"api_key": API_KEY, "api_secret": API_SECRET}
    # The one-time code never comes from the file.
    again = pbt(*auth)
    assert "type the code at the prompt" in refused(again)["message"]
    assert (dnse_venue.codes_sent, len(dnse_venue.sessions)) == (0, 0)
    assert dnse_venue.hosts == {"sb-openapi.dnse.com.vn"}
    for out in (tested, signed, again):
        assert_no_value(out.stdout, out.stderr)
        assert API_KEY not in out.stdout + out.stderr
        assert API_SECRET not in out.stdout + out.stderr


# -- auth and test against the venue mocks ---------------------------------------------------------


@pytest.fixture
def binance_venue(monkeypatch: pytest.MonkeyPatch) -> Exchange:
    """The network itself: every request of the connector, its client and the guard ends here."""
    venue = Exchange(lambda: datetime.now(UTC))
    venue.key = BINANCE_KEY
    on_the_wire(monkeypatch, venue)
    return venue


def test_connectors_test_signs_in_with_the_file_and_keeps_nothing(
    pbt: Pbt, home: Path, tmp_path: Path, typed: None, binance_venue: Exchange
) -> None:
    path = str(binance_file(tmp_path))
    out = pbt("connectors", "test", "binance-sandbox", "--fields-env-file", path, "--json")
    data = ok(out)
    assert (data["accepted"], data["kept"], data["environment"]) == (True, False, "SANDBOX")
    assert binance_venue.hosts == {"testnet.binance.vision"}
    assert not enc(home, "binance-sandbox", "test").exists()
    assert_no_value(out.stdout, out.stderr)
    out = pbt("connectors", "test", "binance", "--fields-env-file", path, "--json")
    assert "may hold a live key" in refused(out)["message"]


def test_auth_takes_the_file_on_the_credentials_step(
    pbt: Pbt, home: Path, tmp_path: Path, typed: None, binance_venue: Exchange
) -> None:
    ok(pbt(*ADD, "--field", "api_key=fake-old-key", "--field", "api_secret=fake-old", "--json"))
    out = pbt("connectors", "auth", "binance-sandbox:demo", "--fields-env-file",
              str(binance_file(tmp_path)), "--json")  # fmt: skip
    assert ok(out)["authenticated"] is True
    assert stored_fields(home, "binance-sandbox")["api_secret"] == BINANCE_SECRET
    assert_no_value(out.stdout, out.stderr)


DEMO = "binance-demo:demo"
DEMO_ADD = ("connectors", "add", "binance-demo", "--account", "demo", "--env", "sandbox")
PLANNED = {
    "client_order_id": "env-file-demo-1",
    "symbol": "BTCUSDT",
    "side": "BUY",
    "type": "LIMIT",
    "qty": "0.001",
    "limit_price": "20000",
    "tif": "GTC",
}


def test_binance_demo_from_the_env_file_to_a_canceled_order_in_demo_only_mode(
    pbt: Pbt,
    home: Path,
    tmp_path: Path,
    typed: None,
    binance_venue: Exchange,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Add, auth, test, a planned limit order, the same order sent, its cancel: one host."""
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    path = str(binance_file(tmp_path))
    texts: list[str] = []

    def run(*args: str, input: str | None = None) -> dict[str, Any]:
        out = pbt(*args, "--json", input=input)
        texts.extend((out.stdout, out.stderr))
        return ok(out)

    assert run(*DEMO_ADD, "--fields-env-file", path)["key"] == DEMO
    assert stored_fields(home, "binance-demo") == {
        "api_key": BINANCE_KEY,
        "api_secret": BINANCE_SECRET,
    }
    assert binance_venue.requests == []
    assert run("connectors", "auth", DEMO)["authenticated"] is True
    tested = run("connectors", "test", "binance-demo", "--fields-env-file", path)
    assert (tested["accepted"], tested["kept"]) == (True, False)
    run("connectors", "enable", DEMO, "--max-order-value", "100", "--caps-currency", "USDT")

    order = json.dumps(PLANNED)
    planned = run("connectors", "submit", DEMO, "--order", "-", input=order)
    assert (planned["dry_run"], planned["would_submit"]) == (True, True)
    assert binance_venue.writes == []
    sent = run("connectors", "submit", DEMO, "--order", "-", "--live", input=order)
    assert sent["ack"]["client_order_id"] == "env-file-demo-1"
    canceled = ("connectors", "cancel", DEMO, "--client-order-id", "env-file-demo-1")
    run(*canceled)

    placed, cancelled = binance_venue.writes
    assert [(row.method, row.path) for row in (placed, cancelled)] == [
        ("POST", "/order"),
        ("DELETE", "/order"),
    ]
    sent = placed.body
    assert (sent["side"], sent["type"], sent["limit_price"]) == ("BUY", "LIMIT", "20000")
    assert binance_venue.hosts == {"demo-api.binance.com"}
    assert_no_value(*texts)


def test_a_key_the_venue_refuses_fails_and_is_not_shown(
    pbt: Pbt, tmp_path: Path, typed: None, binance_venue: Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VT_DEMO_ONLY", "1")
    other = env_file(tmp_path, "BINANCE_API_KEY=fake-testnet-key\nBINANCE_API_SECRET=fake-other\n")
    ok(pbt(*DEMO_ADD, "--fields-env-file", str(other), "--json"))
    out = pbt("connectors", "auth", DEMO, "--json")
    error = document(out)["error"]
    assert error["code"] == "CONNECTOR_AUTH_FAILED"
    assert "fake-testnet-key" not in out.stdout + out.stderr
    assert "fake-other" not in out.stdout + out.stderr


@pytest.fixture
def dnse_venue(monkeypatch: pytest.MonkeyPatch) -> Exchange:
    """The same for the venue that asks for a one-time code."""
    venue = Exchange(lambda: datetime.now(UTC), coded=True)
    on_the_wire(monkeypatch, venue)
    return venue


def test_the_terminal_walk_asks_for_the_optional_dnse_code(
    pbt: Pbt, dnse_venue: Exchange, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty code asks the venue to mail one; the code typed next makes the session.

    A walk that asked only the method would mail a code each round.
    """
    args = ("connectors", "add", "dnse-sandbox", "--account", "demo", "--env", "sandbox")
    keys = json.dumps({"api_key": API_KEY, "api_secret": API_SECRET})
    ok(pbt(*args, "--fields-file", "-", "--json", input=keys))
    monkeypatch.setattr(cli, "_can_prompt", lambda env: True)
    answers = f"mail\n\nmail\n{CODE}\n"
    out = pbt("connectors", "auth", "dnse-sandbox:demo", "--json", input=answers)
    assert document(out)["data"]["authenticated"] is True, out.stdout + out.stderr
    assert (dnse_venue.codes_sent, len(dnse_venue.sessions)) == (1, 1)
    assert dnse_venue.hosts == {"sb-openapi.dnse.com.vn"}
    assert CODE not in out.stdout + out.stderr


def test_on_a_pipe_the_dnse_code_stays_optional(pbt: Pbt, dnse_venue: Exchange) -> None:
    args = ("connectors", "add", "dnse-sandbox", "--account", "demo", "--env", "sandbox")
    keys = json.dumps({"api_key": API_KEY, "api_secret": API_SECRET})
    ok(pbt(*args, "--fields-file", "-", "--json", input=keys))
    assert waiting_step(pbt("connectors", "auth", "dnse-sandbox:demo", "--json")) == "otp"
    # ``waiting_step`` checks exit code 6: nobody gave the code, so the step still waits.
    assert waiting_step(pbt("connectors", "auth", "dnse-sandbox:demo", "--json")) == "otp"
    assert dnse_venue.codes_sent == 0


def dnse_file(tmp_path: Path) -> Path:
    text = (
        f"DNSE_API_KEY={API_KEY}\n"
        f"DNSE_API_SECRET={API_SECRET}\n"
        f"DNSE_OTP={DECOYS['DNSE_OTP']}\n"
        f"DNSE_PASSCODE={DECOYS['DNSE_PASSCODE']}\n"
    )
    return env_file(tmp_path, text)


def test_dnse_keys_come_from_the_file_and_the_code_is_typed_at_the_prompt(
    pbt: Pbt,
    home: Path,
    tmp_path: Path,
    typed: None,
    dnse_venue: Exchange,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = str(dnse_file(tmp_path))
    args = ("connectors", "add", "dnse-sandbox", "--account", "demo", "--env", "sandbox")
    added = ok(pbt(*args, "--fields-env-file", path, "--json"))
    assert {row["name"]: row["present"] for row in added["account"]["fields"]} == {
        "api_key": True,
        "api_secret": True,
    }
    assert stored_fields(home, "dnse-sandbox") == {
        "api_key": API_KEY,
        "api_secret": API_SECRET,
    }
    monkeypatch.setattr(cli, "_can_prompt", lambda env: True)
    # The walk: the stored keys pass the credentials step; then the method and the code are
    # typed at the prompt (the first answer asks the venue to mail the code).
    typed_answers = f"mail\n\nmail\n{CODE}\n"
    out = pbt("connectors", "auth", "dnse-sandbox:demo", "--json", input=typed_answers)
    assert document(out)["data"]["authenticated"] is True, out.stdout + out.stderr
    assert (dnse_venue.codes_sent, len(dnse_venue.sessions)) == (1, 1)
    # The code is read without echo, as a secret field.
    assert CODE not in out.stdout + out.stderr
    sent = json.dumps([row.body for row in dnse_venue.requests])
    assert DECOYS["DNSE_OTP"] not in sent and DECOYS["DNSE_PASSCODE"] not in sent
    assert_no_value(out.stdout, out.stderr)


def test_auth_refuses_the_file_while_a_code_is_pending(
    pbt: Pbt, tmp_path: Path, typed: None, dnse_venue: Exchange
) -> None:
    path = str(dnse_file(tmp_path))
    args = ("connectors", "add", "dnse-sandbox", "--account", "demo", "--env", "sandbox")
    ok(pbt(*args, "--fields-env-file", path, "--json"))
    assert waiting_step(pbt("connectors", "auth", "dnse-sandbox:demo", "--json")) == "otp"
    out = pbt("connectors", "auth", "dnse-sandbox:demo", "--fields-env-file", path, "--json")
    assert "type the code at the prompt" in refused(out)["message"]
    assert (dnse_venue.codes_sent, len(dnse_venue.sessions)) == (0, 0)


# -- functional: a person's own terminal, the installed vth ---------------------------------------

# Runs argv[1:] as the command line of a new terminal: the child leads its session and the
# foreground process group of a new pseudo-terminal, as a shell with job control starts it.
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


# ``venue_double.CLASSES`` has no class for this id: the process makes it before it serves the ids.
ALSO_SERVED = f"""
def serve_also(module, then=After.does["vector_trading.connectors.registry"]):
    import venue_double

    venue_double.CLASSES["{LIGHTSPEED}"] = venue_double.venue_class("{LIGHTSPEED}")
    then(module)


After.does["vector_trading.connectors.registry"] = serve_also
"""


def vth(home: Path, *args: str, extra: dict[str, str] | None = None) -> Out:
    """``vth ARGS --home HOME`` typed at a new terminal, with ``extra`` in its environment.

    Its connectors are the four of ``plugins``; it needs no answer of a venue."""
    environ = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    site = home.with_name("site")
    paths = write_site(site, site / "book", site / "wire", *(cls.id for cls in SERVED))
    with (site / "sitecustomize.py").open("a", encoding="utf-8") as handle:
        handle.write(ALSO_SERVED)
    environ.update({"PYTHONPATH": paths, **(extra or {})})
    program = str(Path(sys.executable).parent / "vth")
    done = subprocess.run(
        [sys.executable, "-c", TERMINAL, program, *args, "--home", str(home)],
        capture_output=True,
        text=True,
        env=environ,
        stdin=subprocess.DEVNULL,
        timeout=600,
    )
    return Out(done.returncode, done.stdout, done.stderr)


@pytest.mark.parametrize(
    ("connector", "names"),
    [
        ("binance-demo", ("BINANCE_API_KEY", "BINANCE_API_SECRET")),
        ("binance-sandbox", ("BINANCE_API_KEY", "BINANCE_API_SECRET")),
        ("dnse-sandbox", ("DNSE_API_KEY", "DNSE_API_SECRET")),
        (LIGHTSPEED, ("DNSE_API_KEY", "DNSE_API_SECRET")),
    ],
)
def test_terminal_add_stores_encrypted_and_lists_masked(
    home: Path, tmp_path: Path, connector: str, names: tuple[str, str]
) -> None:
    key, secret = f"fake-{connector}-key-0002", f"fake-{connector}-secret-0002"
    decoys = "".join(f"{name}={value}\n" for name, value in DECOYS.items())
    path = env_file(tmp_path, f"{decoys}{names[0]}={key}\n{names[1]}={secret}\n")
    args = ("connectors", "add", connector, "--account", "demo", "--env", "sandbox")

    shared = path.with_name("shared.env")
    shared.write_text(path.read_text())
    shared.chmod(0o644)
    assert (
        "chmod 600"
        in refused(vth(home, *args, "--fields-env-file", str(shared), "--json"))["message"]
    )

    added = vth(home, *args, "--fields-env-file", str(path), "--json")
    assert ok(added)["key"] == f"{connector}:demo"
    raw = enc(home, connector).read_bytes()
    assert key.encode() not in raw and secret.encode() not in raw
    accounts = vth(home, "connectors", "accounts", "--json")
    (view,) = ok(accounts)["accounts"]
    assert {row["name"]: (row["present"], row["source"]) for row in view["fields"]} == {
        "api_key": (True, "store"),
        "api_secret": (True, "store"),
    }
    listed = vth(home, "connectors", "list", "--json")
    ok(listed)
    for out in (added, accounts, listed):
        for value in (key, secret, *DECOYS.values()):
            assert value not in out.stdout + out.stderr


def test_a_bot_cannot_name_the_file_even_on_a_terminal(home: Path, tmp_path: Path) -> None:
    path = str(binance_file(tmp_path))
    out = vth(home, *ADD, "--fields-env-file", path, "--json", extra={"VT_BOT_ID": "bot-1"})
    body = document(out)
    assert out.code != 0 and body["ok"] is False
    assert "bot 'bot-1'" in body["error"]["message"]
    assert not enc(home, "binance-sandbox").exists()
    assert_no_value(out.stdout, out.stderr)
