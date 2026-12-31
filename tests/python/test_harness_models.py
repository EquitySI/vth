"""The models of a harness plugin: which list is shown, of which settings folder, with which default
and efforts, and what is read of the program's own files (Spec 29 section 10.8); and the turns on a
model of the person's own provider (section 10.4).

The program is a script that prints what the test put into its settings folder.
"""

from __future__ import annotations

import json
import logging
import os
import random
import stat
import string
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat import harness_find, modelcache
from vector_trading.services.chat.drivers.base import (
    ListResult,
    ModelNotOffered,
    ProviderEndpoint,
    SendRequest,
)
from vector_trading.services.chat.harness_contract import (
    KEY_VARIABLE,
    Answer,
    ChatHarness,
    Conversation,
    End,
    Event,
    Failure,
    Model,
    Settings,
    Start,
    Text,
    Turn,
)
from vector_trading.services.chat.harness_driver import PluginDriver, child_environment
from vector_trading.services.chat.harness_find import parse_models_file, parse_settings, read_file
from vector_trading.services.chat.redact import REDACTED, may_be_key, redact

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the made-up program is a script")

KEY = "made-up-key-0123456789"
#: Made up, and written as a key is: 41 signs, and their kind changes at almost every one.
LIKE_A_KEY = "q7Rk2ZpX/9vLm4TgB8nWc3YhD-6sJf1QaE5uKxM0Vt"

#: ``models`` prints ``list.json`` of the settings folder, or does what ``fails.json`` there says:
#: ``[exit code, output, error output]``. Any other start prints its words and the key it has. Each
#: start is a line of ``starts``.
PROGRAM = """#!{python} -IS
import json, os, sys, time
with open(os.path.join(os.environ["HOME"], "starts"), "a") as starts:
    starts.write(" ".join(sys.argv[1:]) + "\\n")
here = os.environ.get("DEMO_HOME") or os.path.join(os.environ["HOME"], ".demo")
if sys.argv[1:] == ["--version"]:
    print("1.0.0")
elif sys.argv[1:] == ["models"]:
    if os.path.exists(os.path.join(here, "fails.json")):
        code, out, errors = json.load(open(os.path.join(here, "fails.json")))
        sys.stdout.write(out); sys.stderr.write(errors); sys.stderr.flush(); sys.stdout.flush()
        time.sleep(60 if code == "sleep" else 0)
        sys.exit(code)
    sys.stdout.write(open(os.path.join(here, "list.json")).read())
else:
    print(json.dumps([sys.argv[1:], os.environ.get("VT_PROVIDER_API_KEY")]))
"""


class Lines:
    def line(self, text: str) -> Iterator[Event]:
        yield Text(text)

    def end(self, code: int, errors: str) -> Answer | Failure:
        return Answer() if code == 0 else Failure("exit", errors)


class Demo(ChatHarness):
    name = "demo"
    display_name = "Demo"
    programs = ("demo-agent",)
    models_words = ("models",)
    home_variable = "DEMO_HOME"
    settings = Settings(".demo", "settings.json", ("model", "mine.*", "theme"), ("model", "mine.*"))
    default_model = "m-1"
    efforts = ("low", "high")
    accepts_provider = True
    models = (Model("m-1"), Model("m-2"))

    def models_of(self, settings: Mapping[str, Any]) -> tuple[str | None, Sequence[Model]]:
        return settings.get("model"), [Model(name) for name in settings.get("mine.*", ())]

    def parse_models(self, output: str) -> Sequence[Model]:
        return [
            Model(
                m["id"],
                m.get("name", ""),
                efforts=None if m.get("efforts") is None else tuple(m["efforts"]),
                is_default=m.get("default", False),
            )
            for m in json.loads(output)["models"]
        ]

    def start(self, turn: Turn) -> Start:
        named = [] if turn.provider is None else [turn.provider.name]
        return Start(["run", turn.model or "none", *named])

    def reader(self, turn: Turn) -> Any:
        return Lines()


class Keeps(Demo):
    """Its program keeps a copy of its list."""

    models_file = Settings(".demo", "kept.json", ("models.*.id",), ("models.*.id",))


@pytest.fixture
def program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("HOME", str(tmp_path))
    for name in ("DEMO_HOME", KEY_VARIABLE):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "bin" / "demo-agent"
    path.parent.mkdir()
    path.write_text(PROGRAM.format(python=sys.executable), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    folder(tmp_path / ".demo", "m-1", "m-2")
    return str(path)


def catalog(*models: Any) -> str:
    return json.dumps({"models": [m if isinstance(m, dict) else {"id": m} for m in models]})


def folder(at: Path, *models: Any, fails: list[Any] | None = None, **settings: Any) -> Path:
    """A settings folder of the program: its list, how it fails, and its settings."""
    at.mkdir(parents=True, exist_ok=True)
    (at / "list.json").write_text(catalog(*models), encoding="utf-8")
    (at / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    if fails is not None:
        (at / "fails.json").write_text(json.dumps(fails), encoding="utf-8")
    return at


def shown(found: ListResult) -> list[str]:
    return [f"*{m.id}" if m.is_default else m.id for m in found.items]


def starts(tmp_path: Path, words: str = "models") -> int:
    file = tmp_path / "starts"
    return file.read_text().splitlines().count(words) if file.exists() else 0


def made(cls: type[ChatHarness] = Demo, **changed: Any) -> type[ChatHarness]:
    return type("Made", (cls,), changed)


# ------------------------------------------------------------------ a turn and the own provider


def ask(driver: PluginDriver, program: str, model: str | None, **more: Any) -> Any:
    """``[the words, the key]`` that the program had in one turn of a chat with a provider."""
    endpoint = ProviderEndpoint("own", "http://127.0.0.1:1/v1", KEY)
    request = SendRequest("hi", "s", model=model, provider=endpoint, **more)
    clean = [event for event in driver.send(program, request) if event["event"] == "delta"]
    return json.loads(clean[0]["text"])


@pytest.mark.parametrize("live", [True, False])
@pytest.mark.parametrize("model", ["own/local-one", "own/a/b", "own/local-one#low"])
def test_a_turn_on_a_model_of_the_own_provider_has_it_and_asks_for_no_list(
    live: bool, model: str, program: str, tmp_path: Path
) -> None:
    driver = PluginDriver(made(live_default=live))
    words, key = ask(driver, program, model)
    assert words == ["run", model, "own"]
    assert key == REDACTED, "the program had it, and what it prints is cleaned"
    assert starts(tmp_path) == 0


@pytest.mark.parametrize(
    "model", [None, "m-2", "own", "own/", "own/#low", "own2/m", "ow/m", "Own/m", "/m", "x/own/m"]
)
def test_any_other_turn_has_nothing_of_the_provider(model: str | None, program: str) -> None:
    turns: list[Turn] = []

    def start(self: Demo, turn: Turn) -> Start:
        turns.append(turn)
        return Demo.start(self, turn)

    driver = PluginDriver(made(start=start))
    assert ask(driver, program, model) == [["run", model or "none"], None]
    assert [turn.provider for turn in turns] == [None]
    assert "127.0.0.1" not in repr(turns)


def test_a_class_that_takes_no_provider_never_gets_one(program: str) -> None:
    driver = PluginDriver(made(accepts_provider=False))
    assert ask(driver, program, "own/m") == [["run", "own/m"], None]
    live = PluginDriver(made(accepts_provider=False, live_default=True))
    with pytest.raises(ModelNotOffered, match="'own/m' is not offered"):
        ask(live, program, "own/m")


@pytest.mark.parametrize("model", ["m-9", "own2/m", "own/", "Own/m"])
def test_a_live_default_still_refuses_what_is_not_listed(model: str, program: str) -> None:
    with pytest.raises(ModelNotOffered, match=f"'{model}' is not offered"):
        ask(PluginDriver(made(live_default=True)), program, model)


def test_a_turn_that_does_not_use_the_key_guards_it_all_the_same(program: str) -> None:
    given = {"OWN_NOTE": f"x{KEY}", KEY_VARIABLE: "that of another turn", "PLAIN": "1"}
    assert child_environment(given, {}, KEY, own=False) == {"PLAIN": "1"}
    assert child_environment(given, {}, KEY) == {"PLAIN": "1", KEY_VARIABLE: KEY}
    assert KEY_VARIABLE not in child_environment(given, {}, None)
    with pytest.raises(ConfigError, match="would be in its command line"):
        ask(PluginDriver(Demo), program, f"m-{KEY}")


# ------------------------------------------------------------------ the conversation of an answer


def conversation(end: Any, *said: Event, asked: str | None = "c-1") -> tuple[list[str], Any]:
    """The ids told while the turn ran, and that of its result; ``None`` for a turn without one."""

    class Reader:
        def line(self, text: str) -> Sequence[Event]:
            return said

        def end(self, code: int, errors: str) -> Any:
            return end

    class Played:
        ended = None

        def __enter__(self) -> Played:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def lines(self) -> list[bytes]:
            return [b"x"]

        def end(self) -> tuple[int, str]:
            return 0, ""

    opened: list[str] = []
    endpoint = ProviderEndpoint("own", "http://127.0.0.1:1/v1", KEY)
    request = SendRequest(
        "hi", "s", model="own/m", conversation_id=asked, on_conversation=opened.append,
        provider=endpoint,
    )  # fmt: skip
    driver = PluginDriver(
        made(reader=lambda self, turn: Reader()), start=lambda *_words, **_more: Played()
    )
    try:
        (result,) = [e for e in driver.send("/bin/demo", request) if e["event"] == "result"]
    except (ConfigError, CancelledError):
        return opened, None
    return opened, result["conversation_id"]


def test_an_answer_names_the_conversation_of_the_next_turn() -> None:
    assert conversation(Answer(conversation="c-2")) == ([], "c-2"), "nothing is told before the end"
    assert conversation(Answer(conversation="c-2"), asked=None) == ([], "c-2")
    assert conversation(Answer()) == ([], "c-1")
    early = Conversation("c-3")
    assert conversation(Answer(), early) == (["c-3"], "c-3")
    assert conversation(Answer(conversation="c-4"), early) == (["c-3"], "c-4")


@pytest.mark.parametrize(
    "value", ["", "-c", "two words", "a\nb", "a/b", "x" * 129, KEY, f"x{KEY}", 5, ["c-2"]]
)
def test_a_value_that_is_no_id_leaves_the_conversation(value: Any) -> None:
    assert conversation(Answer(conversation=value)) == ([], "c-1")


def test_a_turn_without_an_answer_names_none() -> None:
    for failure in (Failure("exit", "bad"), Failure("stopped")):
        assert conversation(failure) == ([], None)
        assert conversation(Answer(conversation="c-2"), End(failure)) == ([], None)


# ------------------------------------------------------------------ the settings folder in use


@pytest.fixture
def folders(program: str, tmp_path: Path) -> dict[str, Path]:
    return {name: folder(tmp_path / name, f"of-{name}", model=f"of-{name}") for name in ("a", "b")}


def test_the_list_is_that_of_the_folder_in_use_and_each_has_its_own(
    program: str, folders: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kept, plain = tmp_path / "cache", PluginDriver(Demo)

    def listed(driver: Any) -> list[str]:
        return shown(driver.list_models(program, cache_dir=kept))

    for _again in range(2):
        assert listed(plain.at_home(folders["a"])) == ["*of-a"]
        assert listed(plain.at_home(folders["b"])) == ["*of-b"]
        assert listed(plain) == ["*m-1", "m-2"]
        monkeypatch.setenv("DEMO_HOME", str(folders["b"]))
        assert listed(plain) == ["*of-b"], "the person's own variable"
        assert listed(plain.at_home(folders["a"])) == ["*of-a"], "--harness-home wins"
        monkeypatch.setenv("DEMO_HOME", str(folders["a"]))
        assert listed(plain) == ["*of-a"], "it changed between two calls"
        monkeypatch.delenv("DEMO_HOME")
    assert starts(tmp_path) == 3, "one list for each folder"
    names = {key.rsplit(":", 1)[1] for key in json.loads((kept / "models_cache.json").read_text())}
    assert names == {"models", f"models@{folders['a']}", f"models@{folders['b']}"}


def test_the_usual_folder_by_its_name_is_the_usual_one(program: str, tmp_path: Path) -> None:
    plain = PluginDriver(Demo)
    assert plain.at_home(tmp_path / ".demo").models_cache_key(program, "1") == (
        plain.models_cache_key(program, "1")
    )
    fixed = PluginDriver(made(home_variable=None))
    assert fixed.at_home(tmp_path / "a").models_cache_key(program, "1") == (
        fixed.models_cache_key(program, "1")
    ), "no variable moves the folder of this program"


@pytest.mark.parametrize("files", [True, False], ids=["with-settings", "without"])
def test_a_live_default_is_chosen_from_the_list_of_the_folder_in_use(
    files: bool,
    program: str,
    folders: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ids are remembered for the life of the process, so they are remembered by the folder."""
    cls = made(live_default=True, **({} if files else {"settings": None}))
    plain = PluginDriver(cls)
    for _again in range(2):
        assert ask(plain, program, None)[0] == ["run", "m-1"]
        assert ask(plain.at_home(folders["a"]), program, None)[0] == ["run", "of-a"]
        monkeypatch.setenv("DEMO_HOME", str(folders["b"]))
        assert ask(plain, program, None)[0] == ["run", "of-b"]
        monkeypatch.delenv("DEMO_HOME")
    with pytest.raises(ModelNotOffered):
        ask(plain, program, "of-a")


# ------------------------------------------------------------------ what is read of the settings

LEGAL = (
    "accounts/fireworks/models/qwen3-coder-480b-a35b-instruct",
    "Qwen/Qwen3-Coder-480B-A35B-Instruct-Turbo",
    "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "~own/model", "a" * 200, "gpt-6.1-sol", "m:7b",
    "vendor/model+tools@2026-12-31",
)  # fmt: skip
NOT_TAKEN = (
    LIKE_A_KEY, "sk-my-model", "vendor/sk-abc", "ghp_abcdef", "Bearer abc", "api_key=abc",
    "my-token:abc", "-m", "--help", ".m", "/m", "two words", "a\nb", "a" * 201, "m,x", "$(m)",
    "https://llm.example.com/v1", "é", "",
)  # fmt: skip


def named(value: Any, model: bool) -> Any:
    settings = Settings(".demo", "a.json", ("f",), ("f",) if model else ())
    return parse_settings(json.dumps({"f": value}).encode(), settings).get("f")


def test_a_field_that_holds_the_name_of_a_model_takes_a_long_one_and_no_key() -> None:
    assert [value for value in LEGAL if named(value, True) != value] == []
    assert [value for value in NOT_TAKEN if named(value, True) is not None] == []
    assert named("  m-1 ", True) == "m-1"


def test_every_other_field_keeps_the_filter_it_had() -> None:
    """The same values through both: a field that is not declared as a model is judged by
    ``redact`` alone, as before."""
    drawn = random.Random(7621)  # noqa: S311 - repeatable cases, no secret
    signs = string.ascii_letters + string.digits + "/+=_-. :@~#"
    values = [*LEGAL, *NOT_TAKEN]
    values += ["".join(drawn.choices(signs, k=drawn.randint(1, 80))) for _ in range(3000)]
    differs = 0
    for value in values:
        text = value.strip()
        fine = bool(text) and len(value) <= 200 and "://" not in value and text.isprintable()
        want = text if fine and redact(text) == text else None
        assert named(value, False) == want, value
        differs += named(value, True) != want
    assert differs > 100, "the drawn values tell the two filters apart"


#: The three kinds of key that are drawn: how a service writes 30, 32 or 36 random bytes, or signs.
DRAWN = {
    "base64": (string.ascii_letters + string.digits + "+/", 40),
    "base64 for an address": (string.ascii_letters + string.digits + "-_", 43),
    "letters and digits": (string.ascii_letters + string.digits, 48),
}


@pytest.mark.parametrize("kind", DRAWN)
def test_of_2000_drawn_keys_at_most_20_pass_as_the_name_of_a_model(kind: str) -> None:
    signs, length = DRAWN[kind]
    drawn = random.Random(f"FINAL-7621 {kind}")  # noqa: S311 - repeatable cases
    keys = ["".join(drawn.choices(signs, k=length)) for _ in range(2000)]
    passed = [key for key in keys if named(key, True) is not None]
    print(f"{kind}, {length} signs: {len(passed)} of {len(keys)} pass")
    assert len(passed) <= 20
    assert not any(named(key, False) for key in keys), "another field takes none"


def test_a_run_is_like_a_key_when_the_kind_of_sign_changes_more_than_once_in_five() -> None:
    eight, nine = "aaa1" * 4 + "a" * 24, "aaa1" * 5 + "a" * 20
    assert (len(eight), len(nine)) == (40, 40)
    assert not may_be_key(eight), "8 changes in 40 signs are once in five"
    assert may_be_key(nine)
    assert not may_be_key(nine[1:]), "39 signs are no long run"
    assert not may_be_key("Abcde" * 10), "a capital letter before a small one is no change"
    assert may_be_key("abcA" * 10), "a small one before a capital is"


def test_a_star_stands_for_one_table_and_the_names_in_between_are_not_judged() -> None:
    data = {
        "groups": {
            "auth-proxy": [{"id": "a", "api_key": "no"}], "my-token": [{"id": "b"}],
            "table": {"x": {"id": "never"}}, "word": "never", LIKE_A_KEY: [{"id": "c"}],
        },
        "list": [{"t": {"p": {"id": "d"}}}, {"t": [{"id": "e"}]}],
        "plain": {"a": "never"},
        "many": list(range(1200)),
    }  # fmt: skip
    fields = ("groups.*.*.id", "list.*.t.*.id", "plain.*", "many.*")
    got = parse_settings(json.dumps(data).encode(), Settings(".demo", "a.json", fields))
    assert got == {
        "groups.*.*.id": ["a", "b", "c"],
        "list.*.t.*.id": ["d", "e"],
        "plain.*": [],
        "many.*": list(range(1200)),
    }


def test_a_value_like_a_key_is_nowhere(
    program: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """In the place of a model's name, in the settings and as the name of a table in the program's
    own list: no list, no kept list, no note, no log line, no word and no variable has it."""
    seen: list[str] = []

    class Shows(Keeps):
        models_file = Settings(".demo", "kept.json", ("models.*.id",), ("models.*.id",))

        def models_of(self, settings: Mapping[str, Any]) -> tuple[str | None, Sequence[Model]]:
            seen.append(repr(settings))
            return super().models_of(settings)

        def parse_models(self, output: str) -> Sequence[Model]:
            seen.append(output)
            return [Model(m["id"]) for m in json.loads(output)["models"].values()]

        def start(self, turn: Turn) -> Start:
            seen.append(repr(turn))
            return super().start(turn)

    here = folder(tmp_path / ".demo", model=LIKE_A_KEY, mine=[LIKE_A_KEY, "m-3"], fails=[1, "", ""])
    kept = {"models": {LIKE_A_KEY: {"id": "x"}, "a": {"id": LIKE_A_KEY}, "b": {"id": "m-4"}}}
    (here / "kept.json").write_text(json.dumps(kept), encoding="utf-8")
    caplog.set_level(logging.DEBUG)
    driver, cache = PluginDriver(Shows), tmp_path / "cache"
    results = [driver.list_models(program, cache_dir=cache)]
    assert shown(results[0]) == ["m-4"]
    (here / "kept.json").unlink()
    results.append(driver.list_models(program, cache_dir=cache))
    assert shown(results[1]) == ["m-3"]
    (here / "fails.json").unlink()
    (here / "list.json").write_text(json.dumps({"models": {"a": {"id": "m-1"}}}), encoding="utf-8")
    results.append(driver.list_models(program, cache_dir=cache))
    assert shown(results[2]) == ["*m-1"]
    words, _key = ask(driver, program, None)
    said = [json.dumps(result.to_dict()) for result in results] + seen + words
    said += [record.getMessage() + str(record.args) for record in caplog.records]
    said += [path.read_text() for path in cache.iterdir()] + [(tmp_path / "starts").read_text()]
    assert len(seen) > 6
    assert not [text for text in said if LIKE_A_KEY in text]


# ------------------------------------------------------------------ the program's own list

FILE = Settings(
    ".demo", "kept.json", ("models.*.id", "models.*.levels.*.name", "models.*.window", "at"),
    ("models.*.id",),
)  # fmt: skip


def test_the_plugin_gets_the_declared_fields_each_in_its_place() -> None:
    raw = {
        "models": [
            {"id": LEGAL[0], "secret": "s", "window": 5, "levels": [{"name": "low", "x": 1}]},
            {"id": "b", "levels": [], "url": "https://llm.example.com"},
            {"other": 1},
        ],
        "account": {"email": "a person"},
    }
    assert json.loads(parse_models_file(json.dumps(raw).encode(), FILE)) == {
        "models": [
            {"id": LEGAL[0], "window": 5, "levels": [{"name": "low"}]},
            {"id": "b", "levels": []},
        ]
    }
    both = Settings(".demo", "kept.json", ("a", "a.b"))
    assert json.loads(parse_models_file(b'{"a": {"b": 1, "c": 2}}', both)) == {"a": {"b": 1}}
    assert json.loads(parse_models_file(b'{"a": "x"}', both)) == {"a": "x"}
    # An empty list says that there are none, and that is not the same as saying nothing.
    levels = Settings(".demo", "m.json", ("m.*.id", "m.*.levels.*.effort"))
    some = {"m": [{"id": "x", "levels": []}, {"id": "y"}, {"id": "z", "levels": [{"n": 1}]}]}
    assert json.loads(parse_models_file(json.dumps(some).encode(), levels)) == {
        "m": [{"id": "x", "levels": []}, {"id": "y"}, {"id": "z"}]
    }


def test_the_names_of_a_table_come_too_but_none_that_may_be_a_key() -> None:
    entry = {"id": "m"}
    names = {
        LEGAL[0]: entry, "auth-proxy": entry, "Two Words": entry,
        LIKE_A_KEY: entry, "sk-abc": entry, "https://a:b@host": entry, "x" * 201: entry, "": entry,
        "a\nb": entry,
    }  # fmt: skip
    text = parse_models_file(json.dumps({"models": names}).encode(), FILE)
    assert json.loads(text) == {
        "models": {LEGAL[0]: entry, "auth-proxy": entry, "Two Words": entry}
    }
    twice = Settings(".demo", "kept.json", ("a.*.*.id",))
    raw = {"a": {"t": {"u": entry}, "l": [entry]}}
    assert json.loads(parse_models_file(json.dumps(raw).encode(), twice)) == {"a": {"l": [entry]}}


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b"5", b"null", b"\xff\xfe", b"[" * 100_000])
def test_a_file_that_is_no_list_gives_no_text(raw: bytes) -> None:
    assert parse_models_file(raw, FILE) == ""


def kept_file(program: str, tmp_path: Path) -> Path:
    folder(tmp_path / ".demo", fails=[1, "", "boom"])
    file = tmp_path / ".demo" / "kept.json"
    file.write_text(catalog("k-1"), encoding="utf-8")
    return file


def of_the_file(program: str, tmp_path: Path) -> list[str]:
    return shown(PluginDriver(Keeps).list_models(program, cache_dir=tmp_path / "cache"))


FIXED = ["*m-1", "m-2"]


def test_a_file_of_8_mib_is_read_and_a_larger_one_is_not(program: str, tmp_path: Path) -> None:
    file = kept_file(program, tmp_path)
    text = file.read_bytes()
    file.write_bytes(text + b" " * (8 * 1024 * 1024 - len(text)))
    began = time.monotonic()
    assert of_the_file(program, tmp_path) == ["k-1"]
    assert time.monotonic() - began < 20
    with file.open("ab") as more:
        more.write(b" ")
    assert of_the_file(program, tmp_path) == FIXED


@pytest.mark.parametrize("kind", ["not-there", "no-json", "a-folder", "no-right", "a-pipe", "loop"])
def test_a_file_that_cannot_be_read_gives_no_list(kind: str, program: str, tmp_path: Path) -> None:
    file = kept_file(program, tmp_path)
    if kind == "no-right":
        if os.geteuid() == 0:
            pytest.skip("root may read every file")
        file.chmod(0)
    else:
        file.unlink()
    match kind:
        case "no-json":
            file.write_text('{"models": [{"id": "k-1"}', encoding="utf-8")
        case "a-folder":
            file.mkdir()
        case "a-pipe":
            os.mkfifo(file)
        case "loop":
            file.symlink_to(file)
    assert of_the_file(program, tmp_path) == FIXED


def test_a_link_that_the_person_made_is_followed(program: str, tmp_path: Path) -> None:
    file = kept_file(program, tmp_path)
    file.rename(tmp_path / "elsewhere.json")
    file.symlink_to(tmp_path / "elsewhere.json")
    assert of_the_file(program, tmp_path) == ["k-1"]


def test_a_file_that_changes_while_it_is_read_is_the_old_the_new_or_none(tmp_path: Path) -> None:
    """It is read once, and never in parts that belong to two states."""
    file = folder(tmp_path / ".demo") / "kept.json"
    texts = [catalog(*(f"{name}-{n}" for n in range(3000))) for name in ("old", "new")]
    file.write_text(texts[0], encoding="utf-8")
    over = threading.Event()

    def write() -> None:
        while not over.is_set():
            for text in reversed(texts):
                file.write_text(text, encoding="utf-8")

    writer = threading.Thread(target=write)
    writer.start()
    found = set()
    try:
        for _ in range(150):
            raw = read_file(Keeps, tmp_path / ".demo", Keeps.models_file)
            text = parse_models_file(raw, FILE)
            found.add(frozenset(m["id"][:3] for m in json.loads(text)["models"]) if text else None)
    finally:
        over.set()
        writer.join()
    assert found <= {None, frozenset({"old"}), frozenset({"new"})}


def test_the_plugin_never_gets_a_path_or_the_text_of_the_file(program: str, tmp_path: Path) -> None:
    got: list[str] = []

    def parse(self: Demo, output: str) -> Sequence[Model]:
        got.append(output)
        return Demo.parse_models(self, output)

    file = kept_file(program, tmp_path)
    file.write_text('{"models": [{"id": "k-1", "note": "private"}], "who": "me"} ', "utf-8")
    driver = PluginDriver(made(Keeps, parse_models=parse))
    assert shown(driver.list_models(program, cache_dir=tmp_path / "cache")) == ["k-1"]
    assert got == ['{"models": [{"id": "k-1"}]}']


# ------------------------------------------------------------------ the mark and the efforts


def marks(program: str, cls: type[ChatHarness], tmp_path: Path) -> list[str]:
    return shown(PluginDriver(cls).list_models(program, True, tmp_path / "cache"))


def test_the_mark_is_on_the_model_that_a_turn_without_a_model_gets(
    program: str, tmp_path: Path
) -> None:
    here, own = tmp_path / ".demo", {"id": "m-3", "default": True}
    folder(here, "m-1", "m-2", own, model="m-2")
    assert marks(program, Demo, tmp_path) == ["m-1", "*m-2", "m-3"], "the settings"
    folder(here, "m-1", "m-2", own, model="mine")
    assert marks(program, Demo, tmp_path) == ["*mine", "m-1", "m-2", "m-3"], "it was not listed"
    assert marks(program, made(models_words=()), tmp_path) == ["*mine", "m-1", "m-2"], "nor fixed"
    folder(here, "m-1", "m-2", own)
    assert marks(program, Demo, tmp_path) == ["*m-1", "m-2", "m-3"], "the class"
    folder(here, "m-2", own)
    assert marks(program, Demo, tmp_path) == ["m-2", "*m-3"], "the program"
    folder(here, "m-2", "m-4")
    assert marks(program, Demo, tmp_path) == ["m-2", "m-4"], "none"
    assert ask(PluginDriver(Demo), program, None) == [["run", "none"], None], "it changes no turn"


def test_a_live_default_is_one_of_the_list(program: str, tmp_path: Path) -> None:
    cls = made(live_default=True, prefers_model=lambda self, model: model == "m-4")
    here, own = tmp_path / ".demo", {"id": "m-3", "default": True}
    folder(here, "m-2", own, "m-1", model="not-listed")
    assert marks(program, cls, tmp_path) == ["*m-2", "m-3", "m-1"]
    folder(here, "m-2", own, "m-4", "m-1")
    assert marks(program, cls, tmp_path) == ["m-2", "m-3", "m-4", "*m-1"]
    folder(here, "m-2", own, "m-4")
    assert marks(program, cls, tmp_path) == ["m-2", "m-3", "*m-4"]


def test_a_model_has_its_own_efforts_none_or_those_of_the_class(
    program: str, tmp_path: Path
) -> None:
    folder(
        tmp_path / ".demo",
        {"id": "a", "efforts": ["max"], "name": "same"},
        {"id": "b", "efforts": []},
        {"id": "c"},
        {"id": "d", "efforts": ["x", "y"], "name": "same"},
        {"id": "same-2", "efforts": [], "name": "b"},
    )
    cache = tmp_path / "cache"

    def levels(cls: type[ChatHarness], model: str | None) -> list[str]:
        return PluginDriver(cls).reasoning_levels(program, model, cache_dir=cache).items

    both = ["low", "high"]
    listed = PluginDriver(Demo).list_models(program, cache_dir=cache).items
    assert [m.reasoning_levels for m in listed] == [["max"], [], both, ["x", "y"], []]
    assert [levels(Demo, m) for m in ("a", "b", "c", "typed")] == [["max"], [], both, both]
    assert levels(Demo, "same") == ["x", "y"], "of several with this name, the most"
    assert levels(Demo, None) == both, "a turn gets m-1, which is not listed"
    assert levels(made(default_model="b"), None) == [], "that model takes none"
    assert levels(made(default_model=""), None) == both, "no model is known"
    assert levels(made(default_model="b", live_default=True), None) == both


def test_a_class_whose_list_names_no_efforts_starts_nothing_to_ask(
    program: str, tmp_path: Path
) -> None:
    folder(tmp_path / ".demo", {"id": "a", "efforts": ["max"]})
    driver, cache = PluginDriver(made(lists_efforts=False)), tmp_path / "cache"
    for model in ("a", "typed", None):
        found = driver.reasoning_levels(program, model, True, cache)
        assert (found.items, found.source) == (["low", "high"], "static")
    assert starts(tmp_path) == 0
    (model,) = driver.list_models(program, cache_dir=cache).items
    assert model.reasoning_levels == ["low", "high"]


# ------------------------------------------------------------------ why there is no list


def why(program: str, tmp_path: Path, fails: list[Any], cls: type[ChatHarness] = Demo) -> Any:
    folder(tmp_path / ".demo", fails=fails)
    found = PluginDriver(cls).list_models(program, True, tmp_path / "cache")
    return found.source, shown(found), found.note


def test_the_note_says_why_there_is_no_list(program: str, tmp_path: Path) -> None:
    def fixed(note: str) -> Any:
        return "static", FIXED, note

    ended = "the program ended with code 1"
    assert why(program, tmp_path, [0, "", ""]) == fixed("the program listed no model")
    assert why(program, tmp_path, [0, '{"models": []}', "x"]) == fixed(
        "the program listed no model"
    )
    assert why(program, tmp_path, [0, "no json", ""]) == fixed("the program listed no model")
    assert why(program, tmp_path, [1, "", ""]) == fixed(ended)
    assert why(program, tmp_path, [1, "out", "\x1b[31mbad\x1b[0m"]) == fixed(f"{ended}: bad")
    assert why(program, tmp_path, [1, "said here", " \n"]) == fixed(f"{ended}: said here")
    long = why(program, tmp_path, [1, "", "token=abc " + "why " * 40])[2]
    assert long.startswith(f"{ended}: token={REDACTED} why why ")
    assert len(long) - len(f"{ended}: ") <= 100
    slow = made(models_limit=0.5)
    began = time.monotonic()
    assert why(program, tmp_path, ["sleep", "", ""], slow) == fixed("the program did not answer")
    assert time.monotonic() - began < 15


SIGN_IN = "Nobody is signed in ({code}). Run 'demo-agent login'."


def no_models(self: Any, output: str, errors: str) -> Failure | None:
    if "login" in output + errors:
        return Failure(sentence=SIGN_IN)
    return Failure("said", errors) if "said" in errors else None


def test_the_program_itself_may_say_why(program: str, tmp_path: Path) -> None:
    cls = made(no_models=no_models, sentences=(SIGN_IN,))
    told = SIGN_IN.replace("{code}", "0")
    assert why(program, tmp_path, [0, "please login", ""], cls) == ("live", [], told)
    told = SIGN_IN.replace("{code}", "1")
    assert why(program, tmp_path, [1, "", "please login"], cls) == ("static", FIXED, told)
    cleaned = why(program, tmp_path, [0, "", "said token=abc"], cls)
    assert cleaned == ("live", [], f"said token={REDACTED}")
    assert why(program, tmp_path, [0, "", "other"], cls)[2] == "the program listed no model"


def _raises(self: Any, output: str, errors: str) -> Failure:
    raise ValueError(output + errors)


@pytest.mark.parametrize(
    "wrong", [_raises, lambda s, o, e: "text", lambda s, o, e: Failure(sentence="not declared")]
)
def test_a_reason_that_breaks_the_contract_is_that_of_the_core(
    wrong: Callable[..., Any], program: str, tmp_path: Path
) -> None:
    got = why(program, tmp_path, [0, "marker", "marker"], made(no_models=wrong))
    assert got == ("static", FIXED, "the program listed no model")


# ------------------------------------------------------------------ the order


def test_the_first_list_there_is_counts_with_all_later_ones_there(
    program: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    here, cache = tmp_path / ".demo", tmp_path / "cache"
    cls = made(Keeps, no_models=no_models, sentences=(SIGN_IN,))
    driver, now = PluginDriver(cls), [1_000_000.0]
    monkeypatch.setattr(modelcache.time, "time", lambda: now[0])

    def state(models: Any, fails: Any, file: str | None, mine: list[str]) -> None:
        for name in ("fails.json", "kept.json"):
            (here / name).unlink(missing_ok=True)
        folder(here, *models, fails=fails, mine=mine)
        if file is not None:
            (here / "kept.json").write_text(catalog(file), encoding="utf-8")

    def listed(refresh: bool = False) -> tuple[list[str], str, str | None]:
        found = driver.list_models(program, refresh, cache)
        return shown(found), found.source, found.note

    def kept() -> list[str]:
        held = json.loads((cache / "models_cache.json").read_text())
        return [item["id"] for entry in held.values() for item in entry["items"]]

    boom = "the program ended with code 1: boom"
    # 2: the command, and it is kept.
    state(["c-1"], None, "f-1", ["s-1"])
    assert listed() == (["c-1"], "live", None)
    assert kept() == ["c-1"]
    # 1: what was kept less than 10 minutes ago, though the command has another list.
    state(["c-2"], None, "f-1", ["s-1"])
    now[0] += 599
    assert listed() == (["c-1"], "live", None)
    assert starts(tmp_path) == 1
    # 3: the program says why, and ended well: an empty list, which is not kept.
    state(["c-2"], [0, "login", ""], "f-1", ["s-1"])
    assert listed(refresh=True) == ([], "live", SIGN_IN.replace("{code}", "0"))
    assert kept() == ["c-1"]
    # 4: the file of the program, which is not kept either.
    state(["c-2"], [1, "", "boom"], "f-1", ["s-1"])
    assert listed(refresh=True) == (["f-1"], "live", f"the list that Demo keeps: {boom}")
    assert kept() == ["c-1"]
    # 5: the last kept one, however old it is.
    state(["c-2"], [1, "", "boom"], None, ["s-1"])
    now[0] += 10_000_000
    assert listed() == (["c-1"], "live", f"cached, refresh failed: {boom}")
    assert starts(tmp_path) == 4, "an old one is asked again"
    # 6: the models of the settings.
    (cache / "models_cache.json").unlink()
    assert listed() == (["s-1"], "live", f"from the settings of Demo: {boom}")
    # 7: the fixed list of the class.
    state(["c-2"], [1, "", "boom"], None, [])
    assert listed() == (FIXED, "static", boom)
    assert not (cache / "models_cache.json").exists(), "none of these is kept"
    # And the command again.
    state(["c-2"], None, None, [])
    assert listed() == (["c-2"], "live", None)


def test_the_time_of_the_command_is_that_of_the_class(
    program: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    given: list[float] = []
    asked = harness_find.ask

    def ask_(words: Any, seconds: float, **more: Any) -> Any:
        given.append(seconds)
        return asked(words, seconds, **more)

    monkeypatch.setattr(harness_find, "ask", ask_)
    for limit in (None, 20):
        cls = made(**({} if limit is None else {"models_limit": limit}))
        PluginDriver(cls).list_models(program, True, tmp_path / "cache")
    assert [seconds for seconds in given if seconds != 2.0] == [10.0, 20]
