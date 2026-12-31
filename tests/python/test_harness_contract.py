"""The contract of a chat harness, revision 1 (Spec 29 section 10): what a class may declare, what
the plugin gets of a turn, and what the app gets of the plugin."""

from __future__ import annotations

import importlib.util
import json
import re
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

import pytest

import vector_trading
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.extensions.logic import harness as package_check
from vector_trading.extensions.manifest import parse_package_manifest
from vector_trading.extensions.testing import ExtensionCheckError, check_harness
from vector_trading.services.chat import harness_contract
from vector_trading.services.chat.drivers.base import ProviderEndpoint, SendRequest
from vector_trading.services.chat.harness_contract import (
    KEY_VARIABLE,
    Answer,
    ChatHarness,
    Connection,
    Conversation,
    End,
    Event,
    Failure,
    Model,
    Provider,
    Settings,
    Start,
    Text,
    Tool,
    Turn,
    Usage,
    agent_of,
    contract_problems,
    is_harness_name,
    settings_problems,
    variable_problem,
    word_of,
)
from vector_trading.services.chat.harness_driver import PluginDriver, PluginFault
from vector_trading.services.chat.harness_find import own_folder, parse_settings, read_file
from vector_trading.services.chat.harness_lint import lint_harness
from vector_trading.services.chat.harness_run import cut_lines

KEY = "mk-9f3Q_marker.key"
GOOD = Path(vector_trading.__file__).parent / "extensions/logic/fixtures/harness/good/0.1.0"


class Says:
    """A reader whose lines are the numbers of what it says."""

    def __init__(self, said: tuple[Any, ...]) -> None:
        self._said = said

    def line(self, text: str) -> Iterable[Event]:
        return self._said[int(text)]  # type: ignore[no-any-return]

    def end(self, code: int, errors: str) -> Answer | Failure:
        return Answer() if code == 0 else Failure("exit", errors)


class Demo(ChatHarness):
    name = "demo"
    display_name = "Demo Agent"
    programs = ("demo-agent",)
    environment = ("DEMO_CONFIG",)

    def start(self, turn: Turn) -> Start | Failure:
        return Start(["run", word_of(turn.message)])

    def reader(self, turn: Turn) -> Any:
        return Says(())


class Program:
    """Stands in for a started program."""

    def __init__(self, *said: Any, code: int = 0, errors: str = "", ended: str | None = None):
        self.said = said
        self._out = "\n".join(map(str, range(len(said)))).encode()
        self._code, self._errors, self.ended = code, errors, ended
        self.words: list[str] = []
        self.given: dict[str, Any] = {}

    def __call__(self, words: list[str], **given: Any) -> Program:
        self.words, self.given = words, given
        return self

    def __enter__(self) -> Program:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def lines(self) -> Iterator[bytes]:
        return cut_lines(iter([self._out]))

    def end(self) -> tuple[int, str]:
        return self._code, self._errors


def play(cls: type[ChatHarness], program: Program, **asked: Any) -> list[dict[str, Any]]:
    request = SendRequest(**{"prompt": "hi", "session_id": "s", **asked})
    says = type("Plays", (cls,), {"reader": lambda self, turn: Says(program.said)})
    return list(PluginDriver(says, start=program).send("/bin/demo-agent", request))


# ---------------------------------------------------------------------------- what a class declares


def test_a_good_class_has_no_problem() -> None:
    assert contract_problems(Demo) == []


@pytest.mark.parametrize(
    ("name", "value", "said"),
    [
        ("name", "Demo", "name must be"),
        ("name", "../demo", "name must be"),
        ("display_name", "two\nlines", "display_name"),
        ("contract_revision", 2, "contract_revision is 2"),
        ("contract_revision", True, "contract_revision is True"),
        ("programs", (), "programs"),
        ("programs", ("/bin/sh",), "programs"),
        ("programs", ["demo"], "programs"),
        ("places", ("/etc/demo",), "places"),
        ("places", ("~/../x",), "places"),
        ("version_words", (), "version_words"),
        ("models", ("m",), "models"),
        ("models", (Model("-m"),), "models"),
        ("models", (Model("m", efforts=("a\nb",)),), "models"),
        ("models", (Model("m", is_default=1),), "models"),  # type: ignore[arg-type]
        ("models_limit", 0, "models_limit"),
        ("models_limit", 61, "models_limit"),
        ("models_limit", True, "models_limit"),
        ("models_limit", float("nan"), "models_limit"),
        ("lists_efforts", None, "lists_efforts"),
        ("live_default", True, "live_default needs models_words"),
        ("instruction_file", "x/AGENTS.md", "instruction_file"),
        ("instruction_file", "SOUL.md", "instruction_file"),
        ("home_variable", "HOME", "never sets"),
        ("folder", "/opt/demo", "folder"),
        ("folder", "../demo", "folder"),
        ("connect_limit", 61, "connect_limit"),
        ("connect_limit", 0, "connect_limit"),
        ("environment", ("VT_HOME",), "never sets"),
        ("environment", (KEY_VARIABLE,), "never sets"),
        ("environment", ("LD_PRELOAD",), "never sets"),
        ("environment", ("DYLD_LIBRARY_PATH",), "never sets"),
        ("environment", ("PYTHONPATH",), "never sets"),
        ("environment", ("PATH",), "never sets"),
        ("environment", ("A=B",), "not the name of a variable"),
        ("login_hint", "a\nb", "login_hint"),
        ("sentences", ("{key} is bad",), "sentences"),
        ("sign_in_sentences", ("Sign in.",), "sign_in_sentences"),
        ("colour", "red", "colour"),
        ("accepts_files", 1, "accepts_files"),
        ("settings", Settings("demo", "a.json", ("m",)), "the program's own"),
        ("settings", Settings(".demo/../.ssh", "a.json", ("m",)), "the program's own"),
        ("settings", Settings(".demo", "../a.json", ("m",)), "below that folder"),
        ("settings", Settings(".demo", "/etc/a.json", ("m",)), "below that folder"),
        ("settings", Settings(".demo", "a.txt", ("m",)), "below that folder"),
        ("settings", Settings(".demo", "a.json", ()), "1 to 32 names"),
        ("settings", Settings(".demo", "a.json", ("provider.api_key",)), "secret"),
        ("settings", Settings(".demo", "a.json", ("*",)), "must name something"),
        ("settings", Settings(".demo", "a.json", ("m",), ("n",)), "some of its fields"),
        ("settings", Settings(".demo", "a.json", ("m",), "m"), "some of its fields"),  # type: ignore[arg-type]
        ("settings", ".demo/a.json", "settings must be a Settings"),
    ],
)
def test_a_declaration_that_breaks_the_contract_is_named(name: str, value: Any, said: str) -> None:
    found = contract_problems(type("Broken", (Demo,), {name: value}))
    assert len(found) == 1, found
    assert said in found[0]


LIST = Settings(".demo", "list.json", ("models.*.id",), ("models.*.id",))


@pytest.mark.parametrize(
    ("changed", "said"),
    [
        ({}, None),
        ({"settings": Settings(".demo", "a.json", ("m",))}, None),
        ({"models_words": ()}, "models_file needs models_words"),
        ({"settings": Settings(".other", "a.json", ("m",))}, "in the folder of settings"),
        ({"models_file": "list.json"}, "models_file must be a Settings"),
        ({"models_file": Settings(".demo", "/etc/a.json", ("m",))}, "models_file: the file must"),
        ({"models_file": Settings(".demo", "a.json", ("api_key",))}, "models_file: a field that"),
        ({"models_file": Settings(".demo", "a.json", ("m",), ("n",))}, "models_file: models must"),
    ],
)
def test_the_file_with_the_programs_own_list_is_a_second_one_in_the_same_folder(
    changed: dict[str, Any], said: str | None
) -> None:
    body = {"models_words": ("models",), "models_file": LIST, **changed}
    found = contract_problems(type("Keeps", (Demo,), body))
    assert len(found) == (said is not None), found
    assert said is None or said in found[0]


def test_what_a_class_of_an_earlier_vth_says_keeps_its_meaning() -> None:
    """Every field that came later has a default, and the revision is a number of its own."""
    assert contract_problems(Demo) == []
    assert ChatHarness.contract_revision == 1
    assert (Demo.models_file, Demo.models_limit, Demo.lists_efforts) == (None, 10, True)
    assert Demo().no_models("nobody", "is signed in") is None
    model = Model("m", "M", "about", ("low",), 5)
    assert (model.efforts, model.context_window, model.is_default) == (("low",), 5, False)
    assert Model("m").efforts is None
    assert Settings(".demo", "a.json", ("m",)).models == ()
    assert Answer("all", {"n": 1}, "SUCCESS", {"n": 2}).conversation is None
    assert settings_problems("demo", "a.json", ("m",))[0].startswith("settings: the folder")


def test_a_later_revision_changes_nothing_of_what_a_class_says(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The next vth reads this class as one of revision 1, not as one of its own."""
    monkeypatch.setattr(harness_contract, "CONTRACT_REVISION", 2)
    assert contract_problems(Demo) == ["contract_revision is 1; this vth knows 2"]


def test_a_class_without_its_two_methods_and_a_thing_that_is_no_class() -> None:
    class Empty(ChatHarness):
        name = "empty"
        display_name = "Empty"
        programs = ("empty",)

    assert contract_problems(Empty) == ["start is not written", "reader is not written"]
    for thing in (Demo(), ChatHarness, dict, None):
        assert contract_problems(thing) == ["the entry point must name a subclass of ChatHarness"]


def test_the_form_of_a_harness_name_and_of_a_variable() -> None:
    assert all(map(is_harness_name, ("a", "0-x", "a" * 64)))
    assert not any(map(is_harness_name, ("", "-a", "A", "a_b", "a/b", "a b", "a\n", "a" * 65, 1)))
    assert variable_problem("DEMO_HOME") is None
    assert variable_problem("vt_home") is not None


# ------------------------------------------------------------------------------ what a plugin gets


def test_a_plugin_gets_the_turn_and_neither_the_key_nor_a_folder() -> None:
    got: list[Turn] = []

    class Asks(Demo):
        accepts_provider = True
        accepts_files = True

        def start(self, turn: Turn) -> Start:
            got.append(turn)
            assert turn.provider is not None
            return Start(["run"], {"DEMO_CONFIG": f"{{env:{turn.provider.key_variable}}}"})

    program = Program()
    play(
        Asks,
        program,
        model="own/m",
        reasoning="high",
        conversation_id="c-1",
        extra_args=["--fast"],
        files=[Path("/data/a.csv")],
        provider=ProviderEndpoint("own", "https://llm.example.com/v1", KEY),
        env={"VT_BOT": "scout", "COPY": f"x{KEY}"},
        cwd=Path("/srv"),
    )
    assert got == [
        Turn(
            message="hi",
            model="own/m",
            effort="high",
            conversation_id="c-1",
            files=("/data/a.csv",),
            provider=Provider("own", "https://llm.example.com/v1", KEY_VARIABLE),
            extra_words=("--fast",),
        )
    ]
    assert program.words == ["/bin/demo-agent", "run"]
    given = program.given["environment"]
    assert {n for n, value in given.items() if KEY in value} == {KEY_VARIABLE}
    assert given["DEMO_CONFIG"] == "{env:VT_PROVIDER_API_KEY}"
    assert given["VT_BOT"] == "scout"
    assert program.given["folder"] == Path("/srv")


def test_a_provider_without_a_key_names_no_variable_and_files_go_to_who_takes_them() -> None:
    got: list[Turn] = []

    class Asks(Demo):
        accepts_provider = True

        def start(self, turn: Turn) -> Start:
            got.append(turn)
            return Start(["run"])

    program = Program()
    endpoint = ProviderEndpoint("own", "http://127.0.0.1:1/v1", None)
    play(Asks, program, model="own/m", provider=endpoint, files=[Path("/data/a.csv")])
    assert got[0].provider == Provider("own", "http://127.0.0.1:1/v1", None)
    assert got[0].files == ()
    assert KEY_VARIABLE not in program.given["environment"]


def test_a_settings_file_gives_the_declared_fields_and_nothing_else(tmp_path: Path) -> None:
    class Reads(Demo):
        home_variable = "DEMO_HOME"
        settings = Settings(".demo", "config/a.json", ("model.name", "all.*.id", "list.*", "no.x"))

    raw = """{ // the person's own
      "model": {"name": "m-1", "key": "secret"}, "token": "abc",
      "all": {"a": {"id": "a-1"}, "b": {"id": "b-1", "url": "x"}, "api_key": {"id": "c-1"}},
      "list": ["x", "https://host/path", "two\\nlines", 5]
    }"""
    want = {"model.name": "m-1", "all.*.id": ["a-1", "b-1", "c-1"], "list.*": ["x", 5]}
    folder = tmp_path / "own"
    (folder / "config").mkdir(parents=True)
    file = folder / "config" / "a.json"
    file.write_text(raw, encoding="utf-8")
    assert own_folder(Reads, None, {"DEMO_HOME": str(folder)}) == folder
    assert own_folder(Reads, folder, {}) == folder
    assert own_folder(Reads, None, {}) == Path.home() / ".demo"

    def read(folder: Path) -> dict[str, Any]:
        return parse_settings(read_file(Reads, folder, Reads.settings), Reads.settings)

    assert read(folder) == want
    file.write_bytes(b" " * (1024 * 1024) + raw.encode())
    assert read(folder) == {}, "a file over 1 MiB is not read"
    file.write_text("{not json", encoding="utf-8")
    assert read(folder) == {}
    assert read(tmp_path / "nothing") == {}
    toml = Settings(".demo", "a.toml", ("model",))
    assert parse_settings(b'model = "m-2"\nsecret = "s"\n', toml) == {"model": "m-2"}


def test_a_message_that_starts_with_a_dash_is_no_option() -> None:
    assert word_of("--help me") == "\n--help me"
    assert word_of("help") == "help"
    assert agent_of("vth chat send --bot scout 'go'") == "scout"
    assert agent_of("vth data list") is None


# ------------------------------------------------------------------------------- what the app gets


def test_the_events_of_a_turn_become_those_of_the_app() -> None:
    program = Program(
        [Conversation("c-9"), Text("one "), Tool("t", "shell", "ls")],
        [Tool("t", state="done", output="a"), Usage({"n": 1}), Text(""), Text("two")],
    )
    events = play(Demo, program)
    assert events == [
        {"event": "delta", "text": "one "},
        {"event": "tool", "key": "t", "name": "shell", "input": "ls"},
        {"event": "tool", "key": "t", "state": "done", "output": "a"},
        {"event": "delta", "text": "two"},
        {
            "event": "result",
            "conversation_id": "c-9",
            "response": "one two",
            "usage": {"n": 1},
            "status": "SUCCESS",
        },
    ]


def test_an_early_end_a_bad_exit_and_a_stop_are_one_error_each() -> None:
    cases: list[tuple[Program, type[Exception], str]] = [
        (Program([End(Failure("failed", "no plan"))]), ConfigError, "'demo' failed: no plan"),
        (Program(code=3, errors="bad"), ConfigError, "Harness 'demo' exited with code 3: bad"),
        (Program([End(Failure("said", "as it is"))]), ConfigError, "^as it is$"),
        (Program([End(Failure("stopped"))]), CancelledError, "cancelled"),
        (Program(ended="stop"), CancelledError, "cancelled"),
        (
            Program([Connection(False, "no route")], ended="connection"),
            ConfigError,
            "could not reach the model service",
        ),
    ]
    for program, kind, said in cases:
        with pytest.raises(kind, match=said):
            play(Demo, program)


def _raises() -> Iterator[Event]:
    raise ValueError("a fault of the plugin")
    yield Text("")


@pytest.mark.parametrize(
    "said",
    [
        [1],
        [Text(5)],  # type: ignore[arg-type]
        [Tool("t", state="maybe")],  # type: ignore[arg-type]
        [Usage([1])],  # type: ignore[arg-type]
        [End(None)],  # type: ignore[arg-type]
        _raises(),
        5,
    ],
    ids=["number", "text", "state", "usage", "end", "raises", "no-list"],
)
def test_a_plugin_that_breaks_the_contract_ends_the_turn_and_is_named(said: Any) -> None:
    with pytest.raises(PluginFault, match="Harness 'demo' failed: its plugin"):
        play(Demo, Program(said))


def test_the_words_and_variables_are_checked_before_the_start() -> None:
    bad: list[Any] = [
        "run",
        Start("run"),
        Start([1]),  # type: ignore[list-item]
        Start(["run"], {"OTHER": "x"}),
        Start(["run"], {"DEMO_CONFIG": 1}),  # type: ignore[dict-item]
        None,
    ]
    for given in bad:
        program = Program()
        cls = type("Bad", (Demo,), {"start": lambda self, turn, given=given: given})
        with pytest.raises(PluginFault):
            play(cls, program)
        assert program.words == []


# ------------------------------------------------------------------------------- the saved answers


def _good() -> type[ChatHarness]:
    spec = importlib.util.spec_from_file_location("good_fixture", next(GOOD.rglob("__init__.py")))
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    found = module.Harness
    assert issubclass(found, ChatHarness)
    return found


def test_the_check_plays_the_saved_answers_and_names_a_turn_that_differs() -> None:
    cls, file = _good(), GOOD / "tests/harness_answers.json"
    check_harness(cls, file)
    check_harness(cls)
    answers = json.loads(file.read_text(encoding="utf-8"))
    answers["turns"][0]["words"] = ["other"]
    answers["turns"][1]["failure"] = None
    with pytest.raises(ExtensionCheckError) as caught:
        check_harness(cls, answers)
    assert [p.partition(" is ")[0] for p in caught.value.problems] == [
        "turn 'an-answer': words",
        "turn 'a-failure': failure",
    ]
    for wrong, said in (
        ({}, "with some turns"),
        ({**answers, "schema": "x"}, "vt.harness.answers.v1"),
        ({**answers, "harness": "other"}, "those of 'other'"),
    ):
        with pytest.raises(ExtensionCheckError, match=said):
            check_harness(cls, wrong)
    with pytest.raises(ExtensionCheckError, match="subclass of ChatHarness"):
        check_harness(dict)


class Lists(Demo):
    """A class with a list of models, for the check of saved lists."""

    models_words = ("models",)
    home_variable = "DEMO_HOME"
    settings = Settings(".demo", "a.json", ("model",), ("model",))
    efforts = ("low", "high")

    def reader(self, turn: Turn) -> Any:
        return Says(((),))

    def models_of(self, settings: Any) -> Any:
        return settings.get("model"), ()

    def parse_models(self, output: str) -> list[Model]:
        return [Model(name, efforts=()) for name in output.split()]


def _saved_lists() -> dict[str, Any]:
    told = {"name": "m-1", "description": "", "is_default": False, "reasoning_levels": []}
    mine = {**told, "id": "mine", "name": "mine", "is_default": True}
    words = {"words": ["models"], "environment": {}}
    good = {
        "name": "its-list", "harness_home": "work", "home": {"work/a.json": '{"model": "mine"}'},
        "models": ["m-1"], "efforts_of": ["m-1", None], **words,
        "environment": {"DEMO_HOME": "{home}/work"}, "source": "live",
        "items": [{**mine, "reasoning_levels": ["low", "high"]}, {**told, "id": "m-1"}],
        "efforts": [[], ["low", "high"]],
    }  # fmt: skip
    away = {
        "name": "no-list", "errors": ["starting\rit is away"], "exit_code": 3, **words,
        "source": "static", "items": [], "efforts": [], "says": "starting\nit is away",
    }  # fmt: skip
    turn = {
        "name": "a-turn", "turn": {"message": "hi"}, "output": ["0"], "words": ["run", "hi"],
        "environment": {}, "folder": None, "events": [
            {"event": "result", "conversation_id": None, "response": "", "status": "SUCCESS"}
        ],
    }  # fmt: skip
    schema = {"schema": "vt.harness.answers.v1", "harness": "demo"}
    return {**schema, "turns": [turn], "lists": [good, away]}


def _found(cls: Any, answers: dict[str, Any]) -> list[str]:
    try:
        check_harness(cls, answers)
    except ExtensionCheckError as error:
        return [problem.partition(" is ")[0] for problem in error.problems]
    return []


def test_the_check_plays_the_saved_lists_and_names_one_that_differs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEMO_HOME", "/of/who/runs/the/check")
    document = _saved_lists()
    assert _found(Lists, document) == []
    good, away = document["lists"]

    def changed(**lists: Any) -> list[str]:
        return _found(Lists, {**document, "lists": [{**good, **lists}, away]})

    assert changed(items=good["items"][1:]) == ["list 'its-list': items"]
    assert changed(environment={}, efforts=[[], []]) == [
        "list 'its-list': environment", "list 'its-list': efforts",
    ]  # fmt: skip
    assert changed(words=None, source="static") == [
        "list 'its-list': words", "list 'its-list': source",
    ]  # fmt: skip
    no_reason = {**document, "lists": [good, {**away, "says": "nobody is signed in"}]}
    assert _found(Lists, no_reason) == ["list 'no-list': its note"]
    old = {key: value for key, value in document.items() if key != "lists"}
    assert _found(Lists, old) == [], "a file without lists"


def test_the_check_names_a_conversation_that_is_told_too_early() -> None:
    document = _saved_lists()
    early = type("Early", (Lists,), {"reader": lambda self, turn: Says(([Conversation("c-1")],))})
    assert _found(early, document) == ["turn 'a-turn': opened", "turn 'a-turn': events"]
    turn = document["turns"][0]
    turn["events"][0]["conversation_id"] = "c-1"
    assert _found(early, document) == ["turn 'a-turn': opened"], "it is no longer only a word"
    turn["opened"] = ["c-1"]
    assert _found(early, document) == []


# ----------------------------------------------------------------------------------- the guide


def test_the_package_of_the_guide_keeps_every_rule(tmp_path: Path) -> None:
    """The manifest, the class and the saved turns that ``docs/extending/harness.md`` prints."""
    guide = Path(__file__).resolve().parents[2] / "docs" / "extending" / "harness.md"
    printed = re.findall(
        r"^```(toml|python|json)\n(.*?)^```", guide.read_text("utf-8"), re.MULTILINE | re.DOTALL
    )
    kinds = ["toml", "python", "python", "toml", "json", "json"]
    assert [kind for kind, _ in printed] == kinds
    manifest, code, its_list, its_file, answers, lists = (text for _, text in printed)
    _keeps_every_rule(tmp_path / "first", manifest, code, answers)
    # With the lines about a program that lists its models, which end the class and the manifest.
    both = json.dumps({**json.loads(answers), **json.loads(lists)})
    _keeps_every_rule(tmp_path / "second", f"{manifest}\n{its_file}", code + its_list, both)


def _keeps_every_rule(tmp_path: Path, manifest: str, code: str, answers: str) -> None:
    file = tmp_path / "src/vth/community_alice/demo/__init__.py"
    for path, text in (
        (tmp_path / "pyproject.toml", manifest),
        (file, code),
        (tmp_path / package_check.ANSWERS_FILE, answers),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert parse_package_manifest(manifest).kind == "harness"
    assert lint_harness(file, "vth.community_alice.demo") == []
    spec = importlib.util.spec_from_file_location("guide_demo", file)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    check_harness(module.DemoAgent, tmp_path / package_check.ANSWERS_FILE)
    report = package_check.check(tmp_path, count=50, seed=1)
    assert (report.findings, report.cases, report.exit_code) == ([], 50, 0)
