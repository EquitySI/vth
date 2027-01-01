"""The custom provider of a harness and the model that is not offered (Spec 29 section 2.4).

The made-up program reads the provider from the one variable that its plugin declares, and calls an
OpenAI-compatible server on loopback with the key it finds in its own environment. Every key here
is made up.
"""

from __future__ import annotations

import json
import stat
import sys
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers import SendRequest
from vector_trading.services.chat.drivers.base import ModelNotOffered, ProviderEndpoint
from vector_trading.services.chat.harness_contract import KEY_VARIABLE
from vector_trading.services.chat.harnesses import (
    get_config_path,
    get_driver,
    list_harnesses,
    load_config,
)
from vector_trading.services.chat.provider import (
    CustomProvider,
    check_base_url,
    check_secret_ref,
    provider_endpoint,
    set_harness_provider,
)

__all__ = ["made_harnesses"]

pytestmark = pytest.mark.usefixtures("made_harnesses")

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the fake opencode is a script")

#: Not token-shaped, so only the driver's own masking can hide it.
FAKE_KEY = "fake-provider-key-7f3a9c"
WRONG_KEY = "wrong-provider-key-4d2e1b"
MODEL = "ollama/tiny-model"
#: The name of the key in the secret store.
KEY_REF = "OLLAMA_API_KEY"

#: ``run`` in the log is a turn. The plugin gives the address and the name of the key's variable.
FAKE_PROGRAM = """#!{python}
import json, os, sys, time, urllib.error, urllib.request

argv = sys.argv[1:]
with open({log!r}, "a", encoding="utf-8") as log:
    seen = {{"argv": argv, "key_in_env": {key_var!r} in os.environ,
            "config": os.environ.get("MADE_CONFIG")}}
    log.write(json.dumps(seen) + "\\n")
if argv[:1] == ["--version"]:
    print("2.5.1")
    sys.exit(0)
if argv[:1] == ["models"]:
    print("opencode/big-pickle")
    sys.exit(0)


def emit(event):
    print(json.dumps(event), flush=True)


model = argv[argv.index("--model") + 1].split("#")[0] if "--model" in argv else ""
emit({{"type": "system", "session_id": argv[argv.index("--resume") + 1]
      if "--resume" in argv else "ses_fake1"}})
provider, _, model_id = model.partition("/")
if provider == "opencode":
    emit({{"type": "text", "text": "OK"}})
    sys.exit(0)
config = json.loads(os.environ.get("MADE_CONFIG") or "null")
if config is None:
    emit({{"type": "error", "kind": "exit", "message": "Model unavailable: " + model}})
    sys.exit(1)
key = os.environ.get(config["key"] or "", "")
body = json.dumps({{"model": model_id, "messages": [{{"role": "user", "content": argv[1]}}]}})
request = urllib.request.Request(
    config["url"].rstrip("/") + "/chat/completions", data=body.encode(),
    headers={{"Authorization": "Bearer " + key, "Content-Type": "application/json"}},
)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({{}}))
try:
    with opener.open(request, timeout=60) as response:
        answer = json.load(response)
except urllib.error.HTTPError as exc:
    message = json.loads(exc.read().decode())["error"]["message"]
    emit({{"type": "error", "message": message}})
    sys.exit(1)
emit({{"type": "text", "text": answer["choices"][0]["message"]["content"]}})
if answer.get("more"):  # the rest of the answer does not come
    time.sleep(60)
"""


def fake_opencode(folder: Path) -> tuple[Path, Path]:
    """The program and the log of what each start saw (never a key value)."""
    folder.mkdir(parents=True, exist_ok=True)
    log = folder / "runs.log"
    binary = folder / "opencode"
    binary.write_text(
        FAKE_PROGRAM.format(python=sys.executable, log=str(log), key_var=KEY_VARIABLE),
        encoding="utf-8",
    )
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    return binary, log


def runs(log: Path) -> list[dict[str, Any]]:
    """What each turn of the program saw."""
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return [r for r in map(json.loads, lines) if r["argv"][:1] == ["-p"]]


class FakeProvider:
    """An OpenAI-compatible ``/v1/chat/completions`` on loopback that takes one bearer key.

    ``mode``: ``ok`` answers PONG; ``echo`` answers 401 and repeats the key it got, as a careless
    proxy does; ``slow`` holds the request until ``release`` is set; ``half`` answers the first
    words, and the program then waits a minute for the rest.
    """

    def __init__(self, key: str) -> None:
        self.key = key
        self.mode = "ok"
        self.requests: list[dict[str, Any]] = []
        self.arrived = threading.Event()
        self.release = threading.Event()
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or b"{}")
                sent = self.headers.get("Authorization", "")
                provider.requests.append({"path": self.path, "model": body.get("model")})
                provider.arrived.set()
                if provider.mode == "slow":
                    provider.release.wait(30)
                if sent != f"Bearer {provider.key}" or provider.mode == "echo":
                    shown = sent.removeprefix("Bearer ")
                    self._send(401, {"error": {"message": f"invalid key {shown}"}})
                    return
                half = provider.mode == "half"
                content = "PO" if half else "PONG"
                self._send(200, {"choices": [{"message": {"content": content}}], "more": half})

            def _send(self, status: int, data: dict[str, Any]) -> None:
                raw = json.dumps(data).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def provider() -> Iterator[FakeProvider]:
    fake = FakeProvider(FAKE_KEY)
    yield fake
    fake.close()


def send(binary: Path, endpoint: ProviderEndpoint | None, model: str = MODEL) -> list[Any]:
    request = SendRequest(
        prompt="Reply with exactly PONG", session_id="s_1", model=model, provider=endpoint
    )
    return list(get_driver("opencode").send(str(binary), request))


# -- the model that is not offered --------------------------------------------------------------


@posix_only
def test_a_named_model_the_program_does_not_list_runs_nothing(tmp_path: Path) -> None:
    binary, log = fake_opencode(tmp_path / "bin")

    with pytest.raises(ModelNotOffered) as caught:
        send(binary, None)

    assert "'ollama/tiny-model' is not offered by OpenCode" in str(caught.value)
    assert isinstance(caught.value, ConfigError)
    assert runs(log) == []


@posix_only
def test_a_provider_model_without_the_provider_set_is_not_offered(tmp_path: Path) -> None:
    binary, _log = fake_opencode(tmp_path / "bin")
    other = ProviderEndpoint("lmstudio", "http://127.0.0.1:1/v1")

    with pytest.raises(ModelNotOffered):
        send(binary, other)


@posix_only
def test_no_model_named_still_takes_the_default(tmp_path: Path) -> None:
    binary, log = fake_opencode(tmp_path / "bin")

    events = send(binary, None, model="")

    assert events[-1]["model"] == "opencode/big-pickle"
    assert not [e for e in events if e["event"] == "notice"]
    assert runs(log)[0]["config"] is None


def test_a_named_model_that_is_not_listed_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    driver = get_driver("agy")
    monkeypatch.setattr(driver, "live_model_ids", lambda *a, **k: ["gemini-9-xenon-low"])

    with pytest.raises(ModelNotOffered, match=r"'gemini-3\.8-flash-low' is not offered by"):
        driver.resolve_model("agy", "gemini-3.8-flash-low")
    assert driver.resolve_model("agy", None) == driver.default_model_for("agy")


def test_a_named_model_missing_from_an_old_list_is_asked_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The server keeps the list for its life: a model added since then is not refused."""
    driver = get_driver("agy")
    asked: list[bool] = []

    def listed(*args: Any, fresh: bool = False, **kwargs: Any) -> list[str]:
        asked.append(fresh)
        return ["gemini-9-xenon-low", "gemini-new"] if fresh else ["gemini-9-xenon-low"]

    monkeypatch.setattr(driver, "live_model_ids", listed)

    assert driver.resolve_model("agy", "gemini-new") == "gemini-new"
    assert asked == [False, True]


# -- the provider block, the key and the run ----------------------------------------------------


def test_the_key_is_kept_out_of_every_repr() -> None:
    endpoint = ProviderEndpoint("ollama", "https://llm.example/v1", FAKE_KEY)
    request = SendRequest(
        prompt="hi", session_id="s", provider=endpoint, env={KEY_VARIABLE: FAKE_KEY}
    )

    assert FAKE_KEY not in repr(endpoint)
    assert FAKE_KEY not in repr(request)


@posix_only
def test_the_provider_answers_with_the_key_in_the_environment_only(
    tmp_path: Path, provider: FakeProvider
) -> None:
    binary, log = fake_opencode(tmp_path / "bin")

    events = send(binary, ProviderEndpoint("ollama", provider.base_url, FAKE_KEY))

    assert events[-1]["response"] == "PONG"
    assert events[-1]["model"] == MODEL
    assert provider.requests == [{"path": "/v1/chat/completions", "model": "tiny-model"}]
    seen = runs(log)[0]
    assert json.loads(seen["config"]) == {"url": provider.base_url, "key": KEY_VARIABLE}
    assert seen["key_in_env"] is True
    assert FAKE_KEY not in json.dumps(seen)
    assert FAKE_KEY not in json.dumps(events)


@posix_only
def test_a_key_the_provider_echoes_is_masked(tmp_path: Path, provider: FakeProvider) -> None:
    binary, _log = fake_opencode(tmp_path / "bin")
    provider.mode = "echo"

    with pytest.raises(ConfigError) as caught:
        send(binary, ProviderEndpoint("ollama", provider.base_url, FAKE_KEY))

    assert str(caught.value).startswith("Harness 'opencode' exited with code 1")
    assert "invalid key [redacted]" in str(caught.value)
    assert FAKE_KEY not in str(caught.value)


# -- the settings ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://llm.example/v1",
        "https://llm.example:8443/v1/",
        "http://127.0.0.1:11434/v1",
        "http://localhost:11434/v1",
        "http://[::1]:11434/v1",
    ],
)
def test_a_provider_url_that_is_taken(url: str) -> None:
    assert check_base_url(url) == url


@pytest.mark.parametrize(
    ("url", "why"),
    [
        ("http://llm.example/v1", "must use https"),
        ("ftp://llm.example/v1", "must start with https://"),
        ("https://user:pass@llm.example/v1", "must not hold a user"),
        ("https://llm.example/v1?key=abc", "query or a fragment"),
        ("https://llm.example/v1#x", "query or a fragment"),
        ("https://llm.example/v1\nx", "one line"),
        ("https://llm.example:99999/v1", "not a valid URL"),
        ("https:///v1", "name a host"),
    ],
)
def test_a_provider_url_that_is_refused_without_repeating_it(url: str, why: str) -> None:
    with pytest.raises(ConfigError, match=why) as caught:
        check_base_url(url)
    assert url not in str(caught.value)


@pytest.mark.parametrize("ref", ["OLLAMA_API_KEY", "father/OLLAMA_API_KEY", "ops-bot/K1"])
def test_a_key_secret_reference_that_is_taken(ref: str) -> None:
    assert check_secret_ref(ref) == ref


@pytest.mark.parametrize("ref", [FAKE_KEY, "sk-abc", "../KEY", "father/key", "a/b/KEY"])
def test_a_key_secret_that_is_not_a_reference_is_refused_unrepeated(ref: str) -> None:
    with pytest.raises(ConfigError, match="names a secret of the store") as caught:
        check_secret_ref(ref)
    assert ref not in str(caught.value)


def test_the_provider_is_set_shown_and_removed(tmp_path: Path) -> None:
    path = get_config_path(tmp_path)
    set_harness_provider(path, "opencode", "ollama", "https://llm.example/v1", KEY_REF)
    expected = {
        "name": "ollama",
        "base_url": "https://llm.example/v1",
        "key_secret": "OLLAMA_API_KEY",
    }
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored["harnesses"]["opencode"]["custom_provider"] == expected
    assert rows(tmp_path)["opencode"] == expected
    assert rows(tmp_path)["agy"] is None

    set_harness_provider(path, "opencode", None, None, "")
    assert rows(tmp_path)["opencode"]["key_secret"] is None
    set_harness_provider(path, "opencode", None, "http://127.0.0.1:11434/v1", None)
    assert rows(tmp_path)["opencode"]["name"] == "ollama"
    set_harness_provider(path, "opencode", "", None, None)
    assert rows(tmp_path)["opencode"] is None
    assert "custom_provider" not in json.loads(path.read_text())["harnesses"]["opencode"]


def rows(home: Path) -> dict[str, Any]:
    """The ``custom_provider`` of each row of ``chat harnesses list``."""
    config = load_config(get_config_path(home))
    return {h.name: h.to_dict()["custom_provider"] for h in list_harnesses(config, home=home)}


def test_the_provider_needs_a_name_and_a_url_and_a_harness_that_takes_it(tmp_path: Path) -> None:
    path = get_config_path(tmp_path)

    with pytest.raises(ConfigError, match="needs both --provider-name NAME and --provider-url"):
        set_harness_provider(path, "opencode", None, "https://llm.example/v1", None)
    with pytest.raises(ConfigError, match="harness 'agy' takes no custom provider; opencode"):
        set_harness_provider(path, "agy", "ollama", "https://x/v1", None)
    with pytest.raises(ConfigError, match="provider name"):
        set_harness_provider(path, "opencode", "Bad Name", "https://x", None)
    assert not path.exists()


def test_a_hand_edited_provider_with_a_bad_url_is_refused(tmp_path: Path) -> None:
    path = get_config_path(tmp_path)
    path.parent.mkdir(parents=True)
    bad = {"name": "ollama", "base_url": "http://llm.example/v1", "key_secret": None}
    path.write_text(json.dumps({"harnesses": {"opencode": {"custom_provider": bad}}}))

    with pytest.raises(ConfigError, match="must use https"):
        load_config(path)


def _seeded_secret(home: Path, value: str) -> None:
    from datetime import UTC, datetime

    from vector_trading.services.bots.secrets import BotSecrets
    from vector_trading.services.bots.store import BotStore

    BotStore(home, lambda: datetime.now(UTC), departments=None).ensure_father()
    BotSecrets(home, lambda: datetime.now(UTC)).set("father", "OLLAMA_API_KEY", value)


def test_the_key_is_read_from_the_secret_store_for_the_provider_models_only(
    tmp_path: Path,
) -> None:
    provider = CustomProvider("ollama", "https://llm.example/v1", KEY_REF)
    _seeded_secret(tmp_path, FAKE_KEY)

    endpoint = provider_endpoint(tmp_path, provider, MODEL, {})

    assert endpoint == ProviderEndpoint("ollama", "https://llm.example/v1", FAKE_KEY)
    assert provider_endpoint(tmp_path, provider, "opencode/big-pickle", {}) is None
    assert provider_endpoint(tmp_path, None, MODEL, {}) is None


def test_a_missing_secret_is_secret_missing(tmp_path: Path) -> None:
    from vector_trading.services.bots.errors import SecretMissing

    provider = CustomProvider("ollama", "https://llm.example/v1", "father/NOT_SET")

    with pytest.raises(SecretMissing, match="secret 'NOT_SET' of bot 'father' is not stored"):
        provider_endpoint(tmp_path, provider, MODEL, {})
