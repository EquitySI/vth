"""Every chat driver redacts the CLI text its live error shows (Spec 29 section 4.1, NEXT-89).

Each test starts a fake CLI that prints token-shaped strings on stderr, or in a stdout error
event, and fails. The error a driver yields, or the note of a failed model list, must show none
of the secrets. Every secret below is made up; no real credential is read or printed.
"""

from __future__ import annotations

import json
import stat
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers import (
    AntigravityDriver,
    ClaudeDriver,
    CodexDriver,
    DevinDriver,
    Driver,
    GrokDriver,
    OmpDriver,
    OpencodeDriver,
    PiDriver,
    QwenDriver,
    SendRequest,
)

#: Made-up values; each is distinctive so a piece of one is easy to find.
FAKE_TOKEN = "sk-ZQ9fakeTOKENvalue0123456789"  # noqa: S105 - made up
FAKE_GITHUB = "ghp_ZQ9fakeGITHUBvalue0123456789"
FAKE_BEARER = "ZQ9fakeBEARERvalue-0123456789"
FAKE_KEY = "ZQ9fakeKEYvalue0123456789"
FAKE_PASSWORD = "ZQ9fakePASSWORDvalue"  # noqa: S105 - made up
SECRET_LINE = (
    f"auth failed: {FAKE_TOKEN} {FAKE_GITHUB} "
    f"Authorization header was Bearer {FAKE_BEARER} api_key={FAKE_KEY} password={FAKE_PASSWORD}"
)
SECRET_VALUES = (FAKE_TOKEN, FAKE_GITHUB, FAKE_BEARER, FAKE_KEY, FAKE_PASSWORD)


def _assert_no_secret(text: str) -> None:
    for secret in SECRET_VALUES:
        # The whole value and its first characters (a cut in the middle must not leave a piece).
        assert secret not in text
        assert secret[-12:] not in text
    assert "ZQ9fake" not in text


@pytest.fixture(autouse=True)
def _isolated_home(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("VT_HOME", str(home / "vt"))
    monkeypatch.setattr(Path, "home", lambda: home)


def _fake_cli(directory: Path, *, stderr: str, stdout: str = "", code: int = 1) -> str:
    """A program that prints ``stdout`` and ``stderr`` for any arguments and exits with ``code``.

    ``--version`` answers a plain version, so a driver that probes it still works.
    """
    directory.mkdir(parents=True, exist_ok=True)
    payload = directory / "payload.json"
    payload.write_text(json.dumps({"stderr": stderr, "stdout": stdout, "code": code}), "utf-8")
    script = directory / "fake_cli.py"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"p = json.load(open({str(payload)!r}, encoding='utf-8'))\n"
        "if '--version' in sys.argv[1:]:\n"
        "    print('1.2.3')\n"
        "    sys.exit(0)\n"
        "sys.stdout.write(p['stdout'])\n"
        "sys.stdout.flush()\n"
        "sys.stderr.write(p['stderr'])\n"
        "sys.exit(p['code'])\n",
        "utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return str(script)


def _event(**fields: object) -> str:
    return json.dumps(fields) + "\n"


class Case:
    """One driver: how to build it and the stdout line that makes it report an error."""

    def __init__(
        self,
        name: str,
        make: Callable[[], Driver],
        stdout_error: Callable[[str], str] | None = None,
        stdout_error_code: int = 1,
        lists_with_cli: bool = True,
    ) -> None:
        self.name = name
        self.make = make
        self.stdout_error = stdout_error
        self.stdout_error_code = stdout_error_code
        self.lists_with_cli = lists_with_cli


CASES = [
    Case(
        "claude",
        ClaudeDriver,
        lambda text: _event(type="result", is_error=True, result=text),
        lists_with_cli=False,
    ),
    Case("codex", CodexDriver, lambda text: _event(type="error", message=text), 0),
    Case("omp", OmpDriver, lambda text: _event(errorMessage=text), 0),
    Case("agy", AntigravityDriver),
    Case("grok", GrokDriver, lambda text: _event(type="error", message=text)),
    Case("devin", DevinDriver, lambda text: _event(type="error", error=text)),
    Case("opencode", OpencodeDriver, lambda text: _event(type="error", error=text)),
    Case(
        "qwen",
        QwenDriver,
        lambda text: _event(type="result", is_error=True, error=text),
        lists_with_cli=False,
    ),
    Case("pi", PiDriver, lists_with_cli=True),
]
IDS = [case.name for case in CASES]


def _send_error(driver: Driver, binary: str, tmp_path: Path) -> str:
    request = SendRequest(prompt="hello", session_id="s1", cwd=tmp_path)
    with pytest.raises(ConfigError) as caught:
        list(driver.send(binary, request))
    return str(caught.value)


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_a_secret_on_stderr_does_not_reach_the_error(case: Case, tmp_path: Path) -> None:
    binary = _fake_cli(tmp_path / "bin", stderr=SECRET_LINE)
    message = _send_error(case.make(), binary, tmp_path)
    assert f"Harness '{case.name}'" in message or "Devin CLI exited" in message
    _assert_no_secret(message)


@pytest.mark.parametrize("case", [c for c in CASES if c.stdout_error], ids=lambda c: c.name)
def test_a_secret_in_a_stdout_error_does_not_reach_the_error(case: Case, tmp_path: Path) -> None:
    assert case.stdout_error is not None
    binary = _fake_cli(
        tmp_path / "bin",
        stderr="",
        stdout=case.stdout_error(SECRET_LINE),
        code=case.stdout_error_code,
    )
    message = _send_error(case.make(), binary, tmp_path)
    assert "[redacted]" in message
    _assert_no_secret(message)


@pytest.mark.parametrize("case", [c for c in CASES if c.lists_with_cli], ids=lambda c: c.name)
def test_a_secret_in_a_failed_model_list_does_not_reach_its_note(
    case: Case, tmp_path: Path
) -> None:
    binary = _fake_cli(tmp_path / "bin", stderr=SECRET_LINE)
    result = case.make().list_models(binary, refresh=True, cache_dir=tmp_path / "cache")
    assert result.note
    _assert_no_secret(result.note)


@pytest.mark.parametrize("case", [c for c in CASES if c.lists_with_cli], ids=lambda c: c.name)
def test_a_secret_cut_by_the_note_limit_is_not_left_in_pieces(case: Case, tmp_path: Path) -> None:
    # The secret starts just before the old 100 character cut of a list note.
    stderr = "e" * 85 + f" api_key={FAKE_KEY} {FAKE_TOKEN}"
    binary = _fake_cli(tmp_path / "bin", stderr=stderr)
    result = case.make().list_models(binary, refresh=True, cache_dir=tmp_path / "cache")
    assert result.note
    _assert_no_secret(result.note)
    assert "ZQ9" not in result.note


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_the_error_is_cut_after_the_redaction(case: Case, tmp_path: Path) -> None:
    # A secret that starts just before the 300 character cut is replaced whole, not cut.
    stderr = "e" * 285 + f" api_key={FAKE_KEY} {FAKE_TOKEN} " + "tail " * 400
    binary = _fake_cli(tmp_path / "bin", stderr=stderr)
    message = _send_error(case.make(), binary, tmp_path)
    _assert_no_secret(message)
    assert "ZQ9" not in message
    assert len(message) < 600


@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_an_ordinary_error_stays_readable(case: Case, tmp_path: Path) -> None:
    binary = _fake_cli(tmp_path / "bin", stderr="model not found: gpt-9\n")
    message = _send_error(case.make(), binary, tmp_path)
    assert "model not found: gpt-9" in message
    assert "[redacted]" not in message


#: Other spellings of a secret key and a Basic or cookie credential (NEXT-90). Each is a header
#: or a pair a CLI can print on stderr; the credential after it is made up.
HARDENED_SHAPES = {
    "basic": "authorization: Basic ZQ9fakeBASICvalue0123",
    "basic-title-case": "Authorization: Basic ZQ9fakeBASICvalue0123",
    "proxy-basic": "Proxy-Authorization: Basic ZQ9fakeBASICvalue0123",
    "basic-in-a-sentence": "sent Basic ZQ9fakeBASICvalue0123 to the server",
    "x-api-key-header": "x-api-key: ZQ9fakeXKEYvalue0123",
    "x-api-key-cased": "X-Api-Key=ZQ9fakeXKEYvalue0123",
    "apikey": "apikey=ZQ9fakeAPIKEYvalue0123",
    "api-key": "api-key: ZQ9fakeAPIKEYvalue0123",
    "passwd": "passwd=ZQ9fakePASSWDvalue0123",
    "pwd": "pwd=ZQ9fakePWDvalue0123",
    "access-key": "access_key=ZQ9fakeACCESSvalue0123",
    "private-key": "private_key: ZQ9fakePRIVATEvalue0123",
    "json-api-key": '{"x-api-key": "ZQ9fakeXKEYvalue0123"}',
    "cookie": "Cookie: session=ZQ9fakeCOOKIEvalue0123; theme=ZQ9fakeSECONDvalue",
    "set-cookie": "Set-Cookie: sid=ZQ9fakeSETCOOKIEvalue0123; Path=/; HttpOnly",
}
SHAPE_IDS = list(HARDENED_SHAPES)


@pytest.mark.parametrize("shape", SHAPE_IDS)
@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_a_hardened_shape_on_stderr_does_not_reach_the_error(
    case: Case, shape: str, tmp_path: Path
) -> None:
    binary = _fake_cli(tmp_path / "bin", stderr=HARDENED_SHAPES[shape] + "\n")
    message = _send_error(case.make(), binary, tmp_path)
    assert "ZQ9fake" not in message
    assert "[redacted]" in message


@pytest.mark.parametrize("shape", SHAPE_IDS)
@pytest.mark.parametrize("case", [c for c in CASES if c.stdout_error], ids=lambda c: c.name)
def test_a_hardened_shape_in_a_stdout_error_does_not_reach_the_error(
    case: Case, shape: str, tmp_path: Path
) -> None:
    assert case.stdout_error is not None
    binary = _fake_cli(
        tmp_path / "bin",
        stderr="",
        stdout=case.stdout_error(HARDENED_SHAPES[shape]),
        code=case.stdout_error_code,
    )
    message = _send_error(case.make(), binary, tmp_path)
    assert "ZQ9fake" not in message


ORDINARY_SENTENCES = [
    "the password was wrong, try again",
    "Basic authentication is required by the proxy",
    "Basic usage: vth chat send <text>",
    "cookie jar is empty and the cookies were not read",
    "the api key is not set; set an api key and an access key first",
    "no private key found in the keychain",
    "Authorization failed for the request",
    "pwd of the worker is the project folder",
    "request for token budget 42 failed: model not found",
]


@pytest.mark.parametrize("sentence", ORDINARY_SENTENCES)
@pytest.mark.parametrize("case", CASES, ids=IDS)
def test_ordinary_text_with_a_key_word_is_not_over_redacted(
    case: Case, sentence: str, tmp_path: Path
) -> None:
    binary = _fake_cli(tmp_path / "bin", stderr=sentence + "\n")
    message = _send_error(case.make(), binary, tmp_path)
    assert sentence in message
    assert "[redacted]" not in message


def test_the_shared_helper_hides_each_hardened_shape_and_keeps_the_key_name() -> None:
    from vector_trading.services.chat.redact import redact

    for line in HARDENED_SHAPES.values():
        cleaned = redact(line)
        assert "ZQ9fake" not in cleaned
        assert cleaned.count("[redacted]") >= 1
    assert redact("authorization: Basic ZQ9fakeBASICvalue0123") == "authorization: [redacted]"
    assert redact("x-api-key: ZQ9fakeXKEYvalue0123") == "x-api-key: [redacted]"
    # The whole cookie line goes, not only the first pair.
    assert redact("Cookie: a=ZQ9fakeONE; b=ZQ9fakeTWO") == "Cookie: [redacted]"
    # The text around a secret stays.
    assert redact("retry 3 of 5\npasswd=ZQ9fakeX\ndone") == "retry 3 of 5\npasswd=[redacted]\ndone"


def test_a_very_long_word_is_scanned_in_linear_time() -> None:
    import time

    from vector_trading.services.chat.redact import redact

    # The key pattern once re-scanned a long word from every character (quadratic): minutes.
    started = time.monotonic()
    redact("a-" * 50_000)
    redact("a" * 100_000)
    assert time.monotonic() - started < 5


def test_the_shared_helper_redacts_and_cuts_after_the_redaction() -> None:
    from vector_trading.services.chat.redact import error_detail, redact

    for secret in SECRET_VALUES:
        assert secret not in redact(f"x api_key={secret} y Bearer {secret}")
    assert redact(SECRET_LINE).count("[redacted]") >= 4
    assert redact("plain words stay") == "plain words stay"
    cut = error_detail("e" * 295 + f" {FAKE_TOKEN}", limit=300)
    assert len(cut) <= 300
    assert "ZQ9" not in cut
    assert error_detail("\x1b[31mred\x1b[0m\x00 text\n  \n", limit=300) == "red text"
    assert error_detail("") == ""
