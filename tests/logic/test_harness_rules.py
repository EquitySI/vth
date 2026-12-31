"""The rules of a chat harness (Spec 29 section 10): ``HAR-R1`` where the key of a custom provider
is, ``HAR-R2`` which package serves a harness name, ``HAR-R3`` which turn has the person's own
provider, and the rules of a harness package, ``PKG-HAR-R1`` to ``PKG-HAR-R3``. A failure starts with
the rule.

What a rule expects is worked out here from the drawn case, never with the code under test. No
drawn case starts a process: the program is a list of lines.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple
from unittest import mock

import pytest

import vector_trading
from logic.every import Drawn, drawn, every
from vector_trading.connectors import install_proof
from vector_trading.errors import CancelledError, ConfigError
from vector_trading.extensions.logic.harness import RULES, check, not_stated
from vector_trading.extensions.logic.report import BROKEN, HOLDS
from vector_trading.services import plugin_starter
from vector_trading.services.chat import harness_registry, harnesses
from vector_trading.services.chat.drivers.base import ProviderEndpoint, SendRequest
from vector_trading.services.chat.harness_contract import (
    Agent,
    Answer,
    ChatHarness,
    Conversation,
    End,
    Event,
    Failure,
    Notice,
    Start,
    Text,
    Thinking,
    Tool,
    Turn,
    Usage,
)
from vector_trading.services.chat.harness_driver import PluginDriver
from vector_trading.services.chat.harness_run import cut_lines

FIXTURES = Path(vector_trading.__file__).parent / "extensions/logic/fixtures/harness"
VARIABLE = "VT_PROVIDER_API_KEY"

# ------------------------------------------------------------------- HAR-R1: where the key is

KEYS = ("mk-9f3Q_marker.key", "Zq7/Zq7+Zq8==", "aab\\nab-aabab")
_COLOUR = re.compile(r"\x1b\[[0-9;]*m")


def shows(text: str, key: str) -> bool:
    """Whether a person can read the key in ``text``: also over a line end, through a colour code,
    or in the JSON form of a text."""
    seen = "".join(_COLOUR.sub("", text).split())
    return key in seen or json.dumps(key)[1:-1] in seen


#: How a program may write a text that holds the key.
WRITTEN = {
    "whole": lambda key, at: key,
    "wrapped": lambda key, at: f"{key[:at]}\n{key[at:]}",
    "coloured": lambda key, at: f"{key[:at]}\x1b[31m{key[at:]}\x1b[0m",
    "in-a-word": lambda key, at: f"x{key}y",
    "twice": lambda key, at: key + key,
    "start-again": lambda key, at: key[:at] + key,
}
#: Where a program or its plugin puts it.
PLACES = (
    "text", "thinking", "tool", "tool-name", "agent", "notice", "conversation", "usage", "end",
    "errors", "answer", "failure", "raise-in-line", "raise-in-end", "raise-in-start", "word",
    "two-words", "variable", "undeclared", "message", "extra-word", "own-variable",
)  # fmt: skip


class Leak(NamedTuple):
    key: str
    place: str
    written: str
    at: int
    #: Text and output are cut into pieces of this many characters.
    piece: int
    code: int


def _leak(draw: Drawn) -> Leak:
    key = draw.choice(KEYS)
    return Leak(
        key,
        draw.choice(PLACES),
        draw.choice(tuple(WRITTEN)),
        draw.randint(1, len(key) - 1),
        draw.choice((1, 2, 3, 5, 8, 1000)),
        draw.choice((0, 0, 1)),
    )


class _Leaky:
    """A reader that hands on what the program says, in the place the case names."""

    def __init__(self, case: Leak, seen: list[str]) -> None:
        self._case, self._seen = case, seen
        self._usage: dict[str, Any] = {"input_tokens": 1}

    def line(self, text: str) -> Iterator[Event]:
        self._seen.append(text)
        try:
            said = json.loads(text)
        except ValueError:
            said = text
        if not isinstance(said, str):
            return
        match self._case.place:
            case "text":
                yield Text(said)
            case "thinking":
                yield Thinking(said, said)
            case "tool":
                yield Tool("t1", "shell", said)
                yield Tool("t1", state="done", output=said)
            case "tool-name":
                yield Tool(said, said, "x")
            case "agent":
                yield Agent("a1", said, said, "done", said)
            case "notice":
                yield Notice(said)
            case "conversation":
                yield Conversation(said)
            case "usage":
                self._usage[said] = said
                yield Usage(dict(self._usage))
            case "end":
                yield End(Failure("failed", said))
            case "raise-in-line":
                raise type(said[:40], (Exception,), {})(said)
            case _:
                yield Text("ok")

    def end(self, code: int, errors: str) -> Answer | Failure:
        self._seen.append(errors)
        match self._case.place:
            case "answer":
                return Answer(errors, {"input_tokens": 1, "note": errors}, conversation=errors)
            case "raise-in-end":
                raise ValueError(errors)
            case "failure":
                return Failure("said", errors)
        return Answer() if code == 0 else Failure("exit", errors)


def _leaky(case: Leak, seen: list[Any]) -> type[ChatHarness]:
    secret = WRITTEN[case.written](case.key, case.at)

    class Leaky(ChatHarness):
        name = "leaky"
        display_name = "Leaky"
        programs = ("leaky",)
        accepts_provider = True
        environment = ("LEAKY_CONFIG",)

        def start(self, turn: Turn) -> Start:
            seen.append(repr(turn))
            words = ["run", turn.message, *turn.extra_words]
            match case.place:
                case "raise-in-start":
                    raise ValueError(secret)
                case "word":
                    return Start([*words, secret])
                case "two-words":
                    return Start([*words, case.key[: case.at], case.key[case.at :]])
                case "variable":
                    return Start(words, {"LEAKY_CONFIG": secret})
                case "undeclared":
                    return Start(words, {"LEAKY_OTHER": "x"})
            assert turn.provider is not None
            return Start(words, {"LEAKY_CONFIG": f"{{env:{turn.provider.key_variable}}}"})

        def reader(self, turn: Turn) -> _Leaky:
            return _Leaky(case, seen)

    return Leaky


class _Lines:
    """A program that is not there: it printed these bytes and ended."""

    ended = None

    def __init__(self, output: bytes, errors: str, code: int, piece: int) -> None:
        self._output, self._errors, self._code, self._piece = output, errors, code, piece

    def __enter__(self) -> _Lines:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def lines(self) -> Iterator[bytes]:
        out, piece = self._output, self._piece
        yield from cut_lines(out[at : at + piece] for at in range(0, len(out), piece))

    def end(self) -> tuple[int, str]:
        return self._code, self._errors


class _Heard(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage() + str(record.exc_info or ""))


def _texts(value: Any) -> list[str]:
    """Every text in an event, the names of a table too."""
    if isinstance(value, dict):
        return [text for pair in value.items() for part in pair for text in _texts(part)]
    if isinstance(value, (list, tuple)):
        return [text for part in value for text in _texts(part)]
    return [str(value)]


REFUSED = frozenset({"word", "two-words", "variable", "undeclared", "message", "extra-word"})


@every(
    drawn(_leak),
    *(Leak(KEYS[0], place, "whole", 4, 1000, 1) for place in PLACES),
    *(Leak(KEYS[0], place, "wrapped", 4, 3, 1) for place in ("text", "errors", "failure", "end")),
    *(Leak(key, "usage", "coloured", 6, 1000, 0) for key in KEYS),
    parts=4,
)
def test_har_r1_the_key_is_in_one_variable_and_nowhere_else(case: Leak) -> None:
    secret = WRITTEN[case.written](case.key, case.at)
    said = f"see {secret} there"
    cut = [said[at : at + case.piece] for at in range(0, len(said), case.piece)]
    # Once as records of pieces, once as plain lines, as a program that prints text does.
    output = "\n".join([*(json.dumps(piece) for piece in cut), said, ""]).encode()
    seen: list[Any] = []
    started: list[tuple[list[str], dict[str, str]]] = []

    def start(words: list[str], environment: dict[str, str], **_: Any) -> _Lines:
        started.append((words, environment))
        return _Lines(output, said, case.code, case.piece)

    heard, log = _Heard(), logging.getLogger("vector_trading")
    level = log.level
    log.addHandler(heard)
    log.setLevel(logging.DEBUG)
    shown: list[str] = []
    text = ""
    failure = None
    opened: list[str] = []
    try:
        driver = PluginDriver(_leaky(case, seen), start=start)
        request = SendRequest(
            prompt=f"hi {secret}" if case.place == "message" else "hi",
            session_id="s",
            model="own/m",
            extra_args=[secret] if case.place == "extra-word" else [],
            provider=ProviderEndpoint("own", "https://llm.example.com/v1", case.key),
            on_conversation=opened.append,
            env={"OWN_NOTE": secret} if case.place == "own-variable" else None,
        )
        for event in driver.send("/bin/leaky", request):
            shown += _texts(event)
            text += event["text"] if event["event"] == "delta" else ""
    except (ConfigError, CancelledError) as error:
        failure = str(error)
        shown += [failure, repr(error), repr(error.__cause__), repr(error.__context__)]
        shown.append(harnesses.failed_reply("leaky", failure, "CONFIG_ERROR", "/bin/leaky"))
    finally:
        log.removeHandler(heard)
        log.setLevel(level)
    told = f"HAR-R1: {case}"
    if case.place in REFUSED:
        assert started == [], f"{told}: the program was started"
        assert failure is not None, told
    elif case.place != "raise-in-start":
        ((words, environment),) = started
        assert not shows("\n".join(words), case.key), f"{told}: in the words"
        holding = {name for name, value in environment.items() if shows(value, case.key)}
        assert holding == {VARIABLE}, f"{told}: in the variables {holding}"
        assert environment[VARIABLE] == case.key, told
    for part in (*shown, text, *opened, *heard.lines):
        assert not shows(part, case.key), f"{told}: shown in {part!r}"
    if case.place not in ("message", "extra-word"):  # what the person wrote is in the turn
        for part in seen:
            assert not shows(part, case.key), f"{told}: the plugin got it in {part!r}"


# ------------------------------------------------------------------- HAR-R2: who serves a name

#: The rule's own copy of the table: name -> (the package of its row, whether core has a driver).
TABLE: dict[str, tuple[str | None, bool]] = {
    "claude": ("equitysi/claude-code", True),
    "codex": ("equitysi/codex", True),
    "pi": (None, True),
    "acme": ("kimnt93/acme", False),
    "demo": (None, False),
}
PACKAGES = (
    "equitysi.claude-code", "kimnt93.claude-code", "equitysi.codex", "kimnt93.acme",
    "equitysi.acme", "kimnt93.demo",
)  # fmt: skip


class Offer(NamedTuple):
    """One installed package that has a class for ``name``."""

    package: str
    name: str
    proved: bool
    broken: bool = False


def _offers(draw: Drawn) -> tuple[Offer, ...]:
    found: dict[tuple[str, str], Offer] = {}
    for _ in range(draw.randint(0, 5)):
        name = draw.choice(tuple(TABLE))
        row = TABLE[name][0]
        package = draw.choice(PACKAGES)
        if row is not None and draw.randint(0, 1):
            package = row.replace("/", ".")
        offer = Offer(package, name, draw.randint(0, 1) == 1, draw.randint(0, 4) == 0)
        found[(package, name)] = offer
    return tuple(found.values())


def _serves(offers: tuple[Offer, ...]) -> dict[str, Offer]:
    """name -> the offer that serves it; a name the core answers, or nobody, is not in it."""
    serves = {}
    for name, (row, core) in TABLE.items():
        here = [offer for offer in offers if offer.name == name]
        if row is not None:
            here = [offer for offer in here if offer.package == row.replace("/", ".")]
        elif core:
            here = []
        if len(here) == 1 and not here[0].broken and (here[0].proved or not core):
            serves[name] = here[0]
    return serves


def _harness(offer: Offer) -> type[ChatHarness]:
    def start(self: ChatHarness, turn: Turn) -> Start:
        return Start([turn.message])

    body = {
        "name": offer.name,
        "display_name": offer.package,
        "programs": () if offer.broken else (offer.name,),
        "start": start,
        "reader": lambda self, turn: None,
    }
    return type("Offered", (ChatHarness,), body)


def _driver(name: str) -> tuple[Any, str]:
    try:
        return harnesses.get_driver(name), ""
    except ConfigError as error:
        return None, str(error)


@every(
    drawn(_offers),
    (),
    (Offer("equitysi.claude-code", "claude", True),),
    (Offer("equitysi.claude-code", "claude", False),),
    (Offer("kimnt93.claude-code", "claude", True),),
    (Offer("equitysi.claude-code", "claude", True, True),),
    (Offer("kimnt93.demo", "demo", False), Offer("equitysi.acme", "demo", True)),
    (Offer("kimnt93.acme", "acme", False), Offer("equitysi.acme", "acme", True)),
)
def test_har_r2_one_package_serves_a_name_and_no_other_harness_takes_a_turn(
    offers: tuple[Offer, ...],
) -> None:
    classes = {(o.package, o.name): _harness(o) for o in offers}
    proved = {classes[(o.package, o.name)] for o in offers if o.proved}
    loaded: list[str] = []

    def load(offer: Offer) -> type[ChatHarness]:
        loaded.append(offer.name)
        return classes[(offer.package, offer.name)]

    entries = [
        SimpleNamespace(
            name=o.name,
            value=f"{o.package}:Harness",
            dist=SimpleNamespace(name=o.package, version="1.0.0", files=None),
            load=lambda o=o: load(o),
        )
        for o in offers
    ]
    rows = tuple(
        plugin_starter.Row(row, "harness", (name,), None, "A test row.")
        for name, (row, _) in TABLE.items()
        if row is not None
    )
    core = {name: SimpleNamespace(name=name) for name, (_, has) in TABLE.items() if has}
    with (
        mock.patch.object(harnesses, "KNOWN_DRIVERS", core),
        mock.patch.object(plugin_starter, "rows", return_value=rows),
        mock.patch.object(plugin_starter, "listed", return_value=True),
        mock.patch.object(harness_registry, "entry_points", return_value=entries),
        mock.patch.object(harness_registry, "source_problem", return_value=None),
        mock.patch.object(install_proof, "record_origin", return_value=None),
        mock.patch.object(
            install_proof, "problem", lambda cls, _: None if cls in proved else "no proof"
        ),
        mock.patch.object(harness_registry.logger, "warning"),
    ):
        harness_registry.forget()
        serves = _serves(offers)
        for name, (row, has) in TABLE.items():
            loaded.clear()
            told = f"HAR-R2: {name} of {offers}"
            driver, refusal = _driver(name)
            if driver is None:
                assert name not in serves, f"{told}: {refusal}"
                assert not has, f"{told}: {refusal}"
                assert name in refusal, told
                if row is not None and not any(o.name == name for o in offers):
                    assert f"vth plugins install {row}" in refusal, f"{told}: {refusal}"
            else:
                assert driver.name == name, f"{told}: {driver.name} takes the turn"
                if name in serves:
                    want = classes[(serves[name].package, name)]
                    assert isinstance(driver, PluginDriver), told
                    assert type(driver.harness) is want, told
                else:
                    assert driver is core.get(name), f"{told}: a refused plugin serves it"
            assert set(loaded) <= {name}, f"{told}: it also loads {loaded}"
        listed = {(p.package, p.name) for p in harness_registry.problems()}
    good = {(o.package, o.name) for o in serves.values()}
    refused = {(o.package, o.name) for o in offers} - good
    assert listed == refused, f"HAR-R2: refused by name, {offers}"
    harness_registry.forget()


# ------------------------------------------------------------------- HAR-R3: whose turn it is

#: Names of a provider that begin alike, differ in a capital letter or are that of a listed group.
PROVIDERS = ("own", "own2", "ow", "Own", "vendor")
IDS = ("", "#low", "m", "m/x", "local-one", "local-one#low")
LISTED = ("vendor/m", "own", "plain")
ADDRESS = "https://llm.example.com/v1"


class Asked(NamedTuple):
    """The provider of a chat, and the model of this turn."""

    provider: str | None
    has_key: bool
    model: str | None
    takes_one: bool = True
    live: bool = True


def _asked(draw: Drawn) -> Asked:
    before = draw.choice(PROVIDERS)
    model = draw.choice((None, before, *[f"{before}/{draw.choice(IDS)}"] * 5, "/m", *LISTED))
    provider = draw.choice((None, *PROVIDERS, before, before, before))
    has_key, takes_one = draw.randint(0, 3) > 0, draw.randint(0, 3) > 0
    return Asked(provider, has_key, model, takes_one, live=draw.randint(0, 1) == 1)


@every(
    drawn(_asked),
    Asked("own", True, "own/local-one"),
    Asked("own", False, "own/local-one#low"),
    Asked("own", True, "own2/m1"),
    Asked("own", True, "own2/m1", live=False),
    Asked("own", True, None),
    Asked("own", True, "own/", live=False),
    Asked("own", True, "own/m", takes_one=False, live=False),
)
def test_har_r3_only_a_turn_on_a_model_of_the_provider_has_it(case: Asked) -> None:
    name, slash, id_ = (case.model or "").partition("/")
    its = case.takes_one and name == case.provider and slash == "/"
    its = its and id_.partition("#")[0] != ""
    turns: list[Turn] = []
    children: list[dict[str, str]] = []

    class Shows(ChatHarness):
        name = "shows"
        display_name = "Shows"
        programs = ("shows",)
        models_words = ("models",)
        live_default = case.live
        accepts_provider = case.takes_one

        def start(self, turn: Turn) -> Start:
            turns.append(turn)
            return Start([turn.message])

        def reader(self, turn: Turn) -> Any:
            turns.append(turn)
            return SimpleNamespace(line=lambda text: (), end=lambda code, errors: Answer())

    def start(words: list[str], environment: dict[str, str], **_: Any) -> _Lines:
        children.append(environment)
        return _Lines(b"", "", 0, 1000)

    endpoint = None
    if case.provider is not None:
        endpoint = ProviderEndpoint(case.provider, ADDRESS, KEYS[0] if case.has_key else None)
    request = SendRequest("hi", "s", model=case.model, provider=endpoint)
    told = f"HAR-R3: {case}"
    refused = ""
    with mock.patch.object(PluginDriver, "live_model_ids", return_value=list(LISTED)) as asked:
        try:
            list(PluginDriver(Shows, start=start).send("/bin/shows", request))
        except ConfigError as error:
            refused = str(error)
    assert not (its and asked.called), f"{told}: its model is looked up in the list"
    unknown = case.live and not its and case.model not in (None, *LISTED)
    assert bool(refused) == unknown, f"{told}: {refused or 'it ran'}"
    assert (len(children), len(turns)) == ((0, 0) if unknown else (1, 2)), told
    for turn in turns:
        assert (turn.provider is not None) == its, f"{told}: the plugin sees {turn.provider}"
        assert its or ADDRESS not in repr(turn), told
    for environment in children:
        has = {variable for variable, value in environment.items() if shows(value, KEYS[0])}
        want = {VARIABLE} if its and case.has_key else set()
        assert has == want, f"{told}: the key is in {has}"
        assert its or VARIABLE not in environment, told


# ------------------------------------------------------------------- the rules of a package

SEED = 20261231


def verdicts(name: str) -> dict[str, str]:
    report = check(FIXTURES / name, count=1000 if name == "good" else 60, seed=SEED)
    return {rule: report.state(rule) for rule in RULES}


def broken(rule: str) -> dict[str, str]:
    return dict.fromkeys(RULES, HOLDS) | {rule: BROKEN}


def test_a_harness_package_that_keeps_every_rule_passes() -> None:
    assert verdicts("good") == dict.fromkeys(RULES, HOLDS)


def test_pkg_har_r1_the_same_turn_has_the_same_words_in_two_processes() -> None:
    got = verdicts("set-order")
    assert got == broken("PKG-HAR-R1"), f"PKG-HAR-R1: set-order, expected it broken, got {got}"


@pytest.mark.parametrize("name", ["raises", "no-end"])
def test_pkg_har_r2_a_reader_that_raises_or_never_ends_is_refused(name: str) -> None:
    got = verdicts(name)
    assert got == broken("PKG-HAR-R2"), f"PKG-HAR-R2: {name}, expected it broken, got {got}"


def test_pkg_har_r3_a_class_that_asks_for_more_than_its_manifest_is_refused() -> None:
    got = verdicts("asks-more")
    assert got == broken("PKG-HAR-R3"), f"PKG-HAR-R3: asks-more, expected it broken, got {got}"


FILE = {"folder": ".demo", "file": "a.json", "fields": ["a", "b.*.c"]}


@pytest.mark.parametrize("which", ["settings", "models_file"])
@pytest.mark.parametrize(
    ("stated", "missing"),
    [
        (FILE, []),
        ({**FILE, "fields": ["b.*.c", "a", "d"]}, []),
        ({**FILE, "fields": ["a"]}, ["'b.*.c'"]),
        ({**FILE, "fields": []}, ["'a'", "'b.*.c'"]),
        ({**FILE, "file": "b.json"}, [".demo/a.json"]),
        ({**FILE, "folder": ".other"}, [".demo/a.json"]),
        (None, [".demo/a.json"]),
    ],
)
def test_pkg_har_r3_each_file_that_is_read_is_in_the_manifest(
    which: str, stated: dict[str, Any] | None, missing: list[str]
) -> None:
    other = "settings" if which == "models_file" else "models_file"
    good = {**FILE, "file": "other.json"}
    asks = {"programs": [], "environment": [], which: FILE, other: good}
    table = {other: good} if stated is None else {other: good, which: stated}
    found = not_stated(asks, table)
    told = f"PKG-HAR-R3: {which}, stated {stated}: {found}"
    assert len(found) == len(missing), told
    assert all(part in line for part, line in zip(missing, found, strict=True)), told
    assert not_stated({**asks, which: None}, table) == [], f"PKG-HAR-R3: {which} is not read"


# PKG-HAR-R2 on the side of the core: whatever a reader gives, the turn ends once.

SAID = (
    Text("one "), Text(""), Tool("t", "shell", "ls"), Tool("t", state="done"), Notice("again"),
    Conversation("c-1"), Conversation("-c"), Usage({"n": 1}), End(Failure("failed", "over")),
    End(Failure("stopped")), "no event", None, Text(5),  # type: ignore[arg-type]
)  # fmt: skip
ENDS = (
    Answer(), Answer("all"), Failure("exit", "bad"), Failure("stopped"), Failure("failed"),
    Failure("exit", sentence="not declared"), None, "done",
)  # fmt: skip


class Said(NamedTuple):
    events: tuple[tuple[int, ...], ...]
    end: int
    raises: int
    code: int


def _said(draw: Drawn) -> Said:
    lines = tuple(
        tuple(draw.randint(0, len(SAID) - 1) for _ in range(draw.randint(0, 3)))
        for _ in range(draw.randint(0, 4))
    )
    return Said(lines, draw.randint(0, len(ENDS) - 1), draw.randint(0, 20), draw.randint(0, 1))


#: Those of ``SAID`` that a turn goes on after, and those of ``ENDS`` that are an answer.
GOES_ON, ANSWERS = range(8), range(2)


@every(drawn(_said), Said(((0,), (8, 0)), 0, 20, 0), Said(((0,),), 6, 20, 0))
def test_pkg_har_r2_a_turn_ends_with_one_answer_or_one_error(case: Said) -> None:
    class Reads:
        def __init__(self) -> None:
            self._at = -1

        def line(self, text: str) -> Iterator[Any]:
            self._at += 1
            for number in case.events[self._at]:
                yield SAID[number]
            if self._at == case.raises:
                raise RuntimeError("a plugin's fault")

        def end(self, code: int, errors: str) -> Any:
            return ENDS[case.end]

    class Plays(ChatHarness):
        name = "plays"
        display_name = "Plays"
        programs = ("plays",)

        def start(self, turn: Turn) -> Start:
            return Start([turn.message])

        def reader(self, turn: Turn) -> Any:
            return Reads()

    output = b"x\n" * len(case.events)
    driver = PluginDriver(Plays, start=lambda *_a, **_k: _Lines(output, "", case.code, 1000))
    results, errors, after = 0, 0, 0
    try:
        for event in driver.send("/bin/plays", SendRequest("hi", "s")):
            after += results
            results += event["event"] == "result"
    except (ConfigError, CancelledError):
        errors = 1
    well = all(number in GOES_ON for line in case.events for number in line)
    well = well and case.raises >= len(case.events) and case.end in ANSWERS
    want = (1, 0, 0) if well else (0, 1, 0)
    assert (results, errors, after) == want, f"PKG-HAR-R2: {case}: {results} and {errors}"


# ------------------------------------------------------------------- HAR-R1: the real way


def test_har_r1_no_file_of_the_home_holds_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One turn with a real process, a real home and the stored key: the program prints the key in
    pieces, and ends badly. Every file is read, the encrypted store of the secret too."""
    import stat
    import sys
    from datetime import UTC, datetime

    from typer.testing import CliRunner

    from vector_trading.cli.main import app
    from vector_trading.services.bots.secrets import BotSecrets
    from vector_trading.services.bots.store import BotStore
    from vector_trading.services.chat.harnesses import (
        ChatConfig,
        HarnessConfig,
        get_config_path,
        save_config,
    )
    from vector_trading.services.chat.provider import CustomProvider

    key = KEYS[0]
    home = tmp_path / "home"
    program = tmp_path / "leaky"
    program.write_text(
        f"#!{sys.executable} -IS\nimport os, sys\n"
        "if '--version' in sys.argv: print('1.0.0'); sys.exit(0)\n"
        f"key = os.environ['{VARIABLE}']\n"
        f"open({str(tmp_path / 'got')!r}, 'w').write(key)\n"
        "print('\"see ' + key[:5] + '\"', flush=True)\nprint('\"' + key[5:] + ' there\"')\n"
        "print(key[:7]); print(key[7:])\nsys.stderr.write('bad key ' + key); sys.exit(3)\n",
        encoding="utf-8",
    )
    program.chmod(program.stat().st_mode | stat.S_IEXEC)
    cls = _leaky(Leak(key, "text", "whole", 4, 1000, 1), [])
    provider = CustomProvider("own", "https://llm.example.com/v1", "OWN_KEY")
    config = HarnessConfig(path=str(program), default_model="own/m", custom_provider=provider)
    save_config(get_config_path(home), ChatConfig({"leaky": config}))
    monkeypatch.setattr(harness_registry, "serving", lambda name: cls if name == "leaky" else None)
    BotStore(home, lambda: datetime.now(UTC), departments=None).ensure_father()
    secrets = BotSecrets(home, lambda: datetime.now(UTC), env={})
    secrets.set("father", "OWN_KEY", key)
    args = ["chat", "send", "--home", str(home), "--harness", "leaky", "--json", "hello"]
    out = CliRunner().invoke(app, args)
    assert (tmp_path / "got").read_text(encoding="utf-8") == key, out.output
    assert "exited with code 3" in out.output, out.output
    assert not shows(out.output, key), "HAR-R1: in the output"
    files = [path for path in home.rglob("*") if path.is_file()]
    assert any(path.name == "chat.sqlite3" for path in files), files
    for path in files:
        held = path.read_bytes().decode("latin-1")
        assert not shows(held, key), f"HAR-R1: in {path.relative_to(home)}"
