"""The contract of a chat harness, revision 1 (Spec 29 section 10, Spec 41 section 4).

A harness is the program of a coding agent. A plugin has one class, a ``ChatHarness``, that says
how the program is called and what its output means. It declares, and it translates without side
effects: it starts nothing, reads nothing and keeps nothing between two turns. The core finds the
program (``harness_find``), starts and stops it (``harness_run``), and guards the keys
(``harness_driver``).

A plugin gets the turn (``Turn``) and the lines of its own program. It never gets the value of a
key, the environment, an account, the chat store or the path of the home: for a custom provider it
gets the *name* of the variable that holds the key. A settings file of the program is read by the
core, and the plugin gets the fields it declared.

This module is pure: no I/O, no clock, no environment.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal, Protocol

__all__ = [
    "CONTRACT_REVISION",
    "KEY_VARIABLE",
    "Agent",
    "Answer",
    "ChatHarness",
    "Connection",
    "Conversation",
    "End",
    "Event",
    "Failure",
    "Model",
    "Notice",
    "Provider",
    "Reader",
    "Settings",
    "Start",
    "Text",
    "Thinking",
    "Tool",
    "Turn",
    "Usage",
    "agent_of",
    "contract_problems",
    "is_harness_name",
    "is_program_name",
    "names_secret",
    "same_folder",
    "settings_problems",
    "variable_problem",
    "word_of",
]

CONTRACT_REVISION = 1
#: The variable of the child process that holds the key of a custom provider, and nothing else does.
KEY_VARIABLE = "VT_PROVIDER_API_KEY"

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def is_harness_name(value: object) -> bool:
    """Whether ``value`` has the form of a harness name; not whether anything serves it."""
    return isinstance(value, str) and _NAME.fullmatch(value) is not None


# ---- what goes in ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Provider:
    """An OpenAI-compatible endpoint of the person, for the models ``<name>/<id>``.

    ``key_variable`` is the name of the environment variable that holds its key, or ``None`` when
    it has no key. The value is in the child process only."""

    name: str
    base_url: str
    key_variable: str | None = None


@dataclass(frozen=True)
class Turn:
    """One message to the program.

    ``model`` is the model a person named, or, for a harness with ``live_default``, the one the
    core chose from the program's list; ``None`` when nobody named one. ``default_model`` is what
    this harness calls its default. ``thread_usage`` is the token total of the conversation after
    its last turn, for a program that counts the conversation and not the turn."""

    message: str
    model: str | None = None
    default_model: str = ""
    effort: str | None = None
    conversation_id: str | None = None
    files: tuple[str, ...] = ()
    provider: Provider | None = None
    extra_words: tuple[str, ...] = ()
    thread_usage: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class Start:
    """How the program is started: the words after its name, and variables the class declares in
    ``environment``."""

    words: Sequence[str]
    environment: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Model:
    """A model of the program.

    ``efforts`` are those it takes: ``()`` when it takes none, and ``None`` when the program does
    not say, which means those of the class. ``is_default``: the program itself calls it its
    default. It is marked so when neither the settings nor the class name a listed model."""

    id: str
    name: str = ""
    description: str = ""
    efforts: tuple[str, ...] | None = None
    context_window: int | None = None
    is_default: bool = False


@dataclass(frozen=True)
class Settings:
    """The fields of one file of the program that the core reads for the plugin.

    ``folder`` is the program's own folder in the person's home (``.demo``) and ``file`` a file in
    it, JSON (comments allowed) or TOML by its ending, at most 1 MiB (8 MiB as ``models_file``). A
    field is a path of names with dots (``model.name``). ``*`` stands for every entry of a list and
    gives a list; one ``*`` of a field, before another name, may stand for those of a table. Only
    short words come back, and none that looks like a secret. ``models`` are those of ``fields``
    that hold the name of a model: it may be long, as long as it does not look like a key."""

    folder: str
    file: str
    fields: tuple[str, ...]
    models: tuple[str, ...] = ()


# ---- what comes out ----------------------------------------------------------------------------


@dataclass(frozen=True)
class Text:
    """The next piece of the answer."""

    text: str


@dataclass(frozen=True)
class Thinking:
    """A thinking block. The same ``key`` again is the same block, written anew."""

    text: str
    key: str | None = None


@dataclass(frozen=True)
class Tool:
    """A tool call: first with its ``name`` and ``input``, later with its ``state`` and
    ``output``, under one ``key``."""

    key: str
    name: str | None = None
    input: str | None = None
    state: Literal["running", "done", "failed"] | None = None
    output: str | None = None


@dataclass(frozen=True)
class Agent:
    """A message to another agent, and its reply, under one ``key``."""

    key: str
    name: str | None = None
    text: str | None = None
    state: Literal["running", "done", "failed"] | None = None
    output: str | None = None


@dataclass(frozen=True)
class Notice:
    """One line the person should read, such as that the program tries again."""

    message: str
    key: str | None = None


@dataclass(frozen=True)
class Conversation:
    """The id the program gives this conversation. The next turn gets it, also when this one fails
    or is stopped, so it is for a program that can go on with a turn that was cut off. Any other
    names its conversation in ``Answer``."""

    id: str


@dataclass(frozen=True)
class Usage:
    """The tokens so far. A later one takes its place."""

    tokens: Mapping[str, Any]


@dataclass(frozen=True)
class Connection:
    """Whether the program reaches its model service. From the first ``Connection(False)`` the
    program has ``connect_limit`` seconds until a ``Connection(True)``; then the core ends the
    turn."""

    reached: bool
    reason: str = ""


@dataclass(frozen=True)
class Failure:
    """Why the turn has no answer.

    ``kind`` chooses the sentence of the core: ``exit`` (exited with code N), ``failed``,
    ``error``, ``said``, which is ``detail`` alone, or ``stopped``, which reads as a Stop.
    ``sentence`` is instead one of the class's own ``sentences``. ``detail`` is text of the
    program: the core cleans it, shows it once and never stores it."""

    kind: Literal["exit", "failed", "error", "said", "stopped"] = "exit"
    detail: str = ""
    sentence: str | None = None


@dataclass(frozen=True)
class Answer:
    """The turn ended well.

    ``response`` is the whole answer when it is not the joined ``Text`` pieces; the core sends it
    as one piece when there was none. ``usage`` takes the place of the last ``Usage``.
    ``conversation`` is the id for the next turn. A turn that fails or is stopped has no answer, so
    the chat stays on the conversation it had."""

    response: str | None = None
    usage: Mapping[str, Any] | None = None
    status: str = "SUCCESS"
    thread_usage: Mapping[str, Any] | None = None
    conversation: str | None = None


@dataclass(frozen=True)
class End:
    """The turn ends here, before the program does: the core stops the program and its children."""

    failure: Failure


Event = Text | Thinking | Tool | Agent | Notice | Conversation | Usage | Connection | End


class Reader(Protocol):
    """Reads the output of one turn. A new one is made for every turn."""

    def line(self, text: str) -> Iterable[Event]:
        """What one line of the program's output means; nothing for a line it does not know."""

    def end(self, code: int, errors: str) -> Answer | Failure:
        """The program ended with ``code``; ``errors`` is the end of its error output."""


# ---- the class ---------------------------------------------------------------------------------


class ChatHarness:
    """One chat harness. A plugin subclasses it and names the class in its entry point, whose name
    is ``name``."""

    #: The name in chats, bots and settings: ``[a-z0-9][a-z0-9-]{0,63}``.
    name: ClassVar[str]
    display_name: ClassVar[str]
    #: The number, not the constant: a later revision must not change what this class says.
    contract_revision: ClassVar[int] = 1

    #: The names the program may have. The core looks on ``PATH`` and in the usual folders.
    programs: ClassVar[tuple[str, ...]]
    #: Other files it may be: ``~/`` and a path in the person's home, or below ``/opt/``.
    places: ClassVar[tuple[str, ...]] = ()
    #: The words that print the version.
    version_words: ClassVar[tuple[str, ...]] = ("--version",)

    #: The models that are always there, or that are shown when the list cannot be read.
    models: ClassVar[tuple[Model, ...]] = ()
    #: The words that print the models (``parse_models`` reads them); empty: there is no command.
    models_words: ClassVar[tuple[str, ...]] = ()
    #: The seconds the program may take to print the models; at most 60.
    models_limit: ClassVar[float] = 10.0
    settings: ClassVar[Settings | None] = None
    #: Where the program keeps its own copy of what ``models_words`` prints, in the folder of
    #: ``settings``. It is read when the command gives no list: ``parse_models`` gets the declared
    #: fields, each in its place, as JSON text.
    models_file: ClassVar[Settings | None] = None
    #: The model of a turn that names none, when neither the settings nor the live list says it.
    default_model: ClassVar[str] = ""
    #: The efforts of a model that does not say its own (``Model.efforts`` is ``None``).
    efforts: ClassVar[tuple[str, ...]] = ()
    #: Whether the list of models says which efforts one takes. ``False``: every model takes
    #: ``efforts``, and the program is not started to ask for them.
    lists_efforts: ClassVar[bool] = True
    #: The default is chosen from the program's own list at run time, and a model that is not in
    #: it is refused.
    live_default: ClassVar[bool] = False

    #: The file the program reads in its work folder by its own rules; a plain file name.
    instruction_file: ClassVar[str] = "AGENTS.md"
    #: The variable that names the program's own settings folder (``--harness-home`` sets it).
    home_variable: ClassVar[str | None] = None
    #: The work folder of a turn that has none, in the person's home (``.local/share/demo``).
    folder: ClassVar[str | None] = None
    #: Seconds the program may try to connect; at most 60.
    connect_limit: ClassVar[float] = 60.0

    accepts_files: ClassVar[bool] = False
    accepts_provider: ClassVar[bool] = False
    #: The variables ``start`` may set.
    environment: ClassVar[tuple[str, ...]] = ()

    #: The command a person runs to sign in. It is shown and never run.
    login_hint: ClassVar[str | None] = None
    #: The fixed sentences a ``Failure`` may name; ``{code}`` is the exit code.
    sentences: ClassVar[tuple[str, ...]] = ()
    #: Those of ``sentences`` that mean that nobody is signed in.
    sign_in_sentences: ClassVar[tuple[str, ...]] = ()
    #: The colour of the row: ``#`` and six hexadecimal digits.
    colour: ClassVar[str] = "#808080"

    def start(self, turn: Turn) -> Start | Failure:
        """The words and the variables of ``turn``, or why it cannot run."""
        raise NotImplementedError

    def reader(self, turn: Turn) -> Reader:
        """A new reader for the output of ``turn``."""
        raise NotImplementedError

    def parse_version(self, output: str) -> str | None:
        """The version in what ``version_words`` printed; ``None``: this is another program."""
        lines = output.strip().splitlines()
        return lines[0].strip() if lines else None

    def parse_models(self, output: str) -> Sequence[Model]:
        """The models in what ``models_words`` printed."""
        return ()

    def no_models(self, output: str, errors: str) -> Failure | None:
        """Why ``models_words`` listed no model, when the program says so in what it printed, such
        as that nobody is signed in. ``None``: the core says it."""
        return None

    def models_of(self, settings: Mapping[str, Any]) -> tuple[str | None, Sequence[Model]]:
        """``(default model, models)`` of the fields of ``settings``. A field that is not in the
        file is not in ``settings``."""
        return None, ()

    def prefers_model(self, model: str) -> bool:
        """A model to take as the default when ``default_model`` is no longer listed."""
        return False


def word_of(message: str) -> str:
    """The message as a bare word of the command line: one that starts with ``-`` gets a leading
    line feed, so the program reads it as text and not as an option."""
    return "\n" + message if message.startswith("-") else message


def agent_of(command: str) -> str | None:
    """The bot a shell command sends a message to (``vth chat send --bot ID``), else ``None``: a
    reader gives an ``Agent`` for such a call and a ``Tool`` for any other."""
    from vector_trading.services.chat.items import _vth_agent

    return _vth_agent(command)


# ---- whether a class keeps the contract --------------------------------------------------------

_PROGRAM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_INSTRUCTIONS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}\.md")
_FOLDER = re.compile(r"[A-Za-z0-9._-]{1,64}")
_FIELD = re.compile(r"(?:\*|[A-Za-z0-9_-]{1,64})(?:\.(?:\*|[A-Za-z0-9_-]{1,64})){0,7}")
_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")
_SECRET_FIELD = re.compile(
    r"token|secret|passw|pwd|api[-_]?key|access[-_]?key|private[-_]?key|credential|auth|cookie"
    r"|bearer",
    re.IGNORECASE,
)
#: The files of a bot folder that belong to the person or to vth.
_BOT_FILES = frozenset({"agent.md", "soul.md", "memory.md"})
#: Variables a plugin never sets: those of vth, and those that change which code runs.
_KEPT_PREFIXES = ("VT_", "LD_", "DYLD_", "PYTHON")
_KEPT_VARIABLES = frozenset({"PATH", "HOME"})
_LINE_MAX = 200


def is_program_name(value: object) -> bool:
    """Whether ``value`` is a plain file name that a program may have."""
    return isinstance(value, str) and _PROGRAM.fullmatch(value) is not None


def variable_problem(name: object) -> str | None:
    """Why a plugin may not set the variable ``name``, or ``None``."""
    if not isinstance(name, str) or _VARIABLE.fullmatch(name) is None:
        return "is not the name of a variable"
    if name.upper() in _KEPT_VARIABLES or name.upper().startswith(_KEPT_PREFIXES):
        return "is a variable that a plugin never sets"
    return None


def names_secret(field: str) -> bool:
    """Whether a name of a settings file says that its value is a secret."""
    return _SECRET_FIELD.search(field) is not None


def _line(value: object, limit: int = _LINE_MAX) -> bool:
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable()


def _below(value: object) -> bool:
    """Whether ``value`` is a relative path that stays below its folder."""
    if not isinstance(value, str) or len(value) > _LINE_MAX:
        return False
    parts = value.split("/")
    return all(_FOLDER.fullmatch(part) and part not in (".", "..") for part in parts)


def _place(value: object) -> bool:
    if not isinstance(value, str):
        return False
    return any(value.startswith(top) and _below(value[len(top) :]) for top in ("~/", "/opt/"))


def _all(value: object, good: Any, least: int = 0, most: int = 32) -> bool:
    return isinstance(value, tuple) and least <= len(value) <= most and all(map(good, value))


def settings_problems(
    folder: object, file: object, fields: object, what: str = "settings"
) -> list[str]:
    """What is wrong with a file that a plugin asks for; ``what``: its ``settings`` or its
    ``models_file``."""
    found = []
    if not _below(folder) or not str(folder).startswith("."):
        found.append("the folder must be the program's own, such as .demo, in the home")
    if not _below(file) or not str(file).endswith((".json", ".toml")):
        found.append("the file must be a .json or .toml file below that folder")
    if not _all(fields, lambda name: isinstance(name, str) and _FIELD.fullmatch(name), 1):
        found.append("the fields must be 1 to 32 names such as model.name")
    elif any(names_secret(name) for name in fields):  # type: ignore[attr-defined]
        found.append("a field that names a secret is never read")
    elif any(set(name.split(".")) == {"*"} for name in fields):  # type: ignore[attr-defined]
        found.append("a field must name something, not only '*'")
    return [f"{what}: {problem}" for problem in found]


def same_folder(settings: Any, models_file: Any) -> bool:
    """Whether the files that are declared are in one folder, the one ``--harness-home`` moves."""
    return None in (settings, models_file) or settings.folder == models_file.folder


def _model(value: object) -> bool:
    return (
        isinstance(value, Model)
        and _line(value.id)
        and not value.id.startswith("-")
        and (value.efforts is None or _all(value.efforts, _line))
        and isinstance(value.is_default, bool)
    )


def _identity(cls: Any) -> Iterator[str]:
    if not is_harness_name(getattr(cls, "name", None)):
        yield "name must be 1 to 64 lower-case letters, digits and '-', and start with no '-'"
    if not _line(getattr(cls, "display_name", None), 60):
        yield "display_name must be one line of at most 60 characters"
    revision = cls.contract_revision
    if type(revision) is not int or revision != CONTRACT_REVISION:
        yield f"contract_revision is {revision!r}; this vth knows {CONTRACT_REVISION}"
    if not isinstance(cls.colour, str) or _COLOUR.fullmatch(cls.colour) is None:
        yield "colour must be '#' and six hexadecimal digits"


def _finding(cls: Any) -> Iterator[str]:
    programs = getattr(cls, "programs", None)
    if not _all(programs, is_program_name, 1, 8):
        yield "programs must be 1 to 8 plain file names"
    if not _all(cls.places, _place, 0, 16):
        yield "places must be files below '~/' or '/opt/'"
    if not _all(cls.version_words, _line, 1) or not _all(cls.models_words, _line):
        yield "version_words and models_words must be words of a command line"
    if not _all(cls.models, _model, 0, 500):
        yield "models must be a tuple of Model with an id that does not start with '-'"
    if not _all(cls.efforts, _line) or not (cls.default_model == "" or _line(cls.default_model)):
        yield "default_model and efforts must be short words"
    if cls.live_default and not cls.models_words:
        yield "live_default needs models_words, the command that prints the models"
    if type(cls.models_limit) not in (int, float) or not 0 < cls.models_limit <= 60:
        yield "models_limit must be more than 0 and at most 60 seconds"
    yield from _reading(cls)


def _reading(cls: Any) -> Iterator[str]:
    files = {"settings": cls.settings, "models_file": cls.models_file}
    for what, file in files.items():
        if file is None:
            continue
        if not isinstance(file, Settings):
            yield f"{what} must be a Settings"
            return
        yield from settings_problems(file.folder, file.file, file.fields, what)
        if not _all(file.models, lambda name, of=file.fields: name in of):
            yield f"{what}: models must be some of its fields"
    if cls.models_file is not None and not cls.models_words:
        yield "models_file needs models_words, the command whose list it stands in for"
    if not same_folder(cls.settings, cls.models_file):
        yield "models_file must be in the folder of settings"


def _starting(cls: Any) -> Iterator[str]:
    file = cls.instruction_file
    if (
        not isinstance(file, str)
        or _INSTRUCTIONS.fullmatch(file) is None
        or file.lower() in _BOT_FILES
    ):
        yield "instruction_file must be a plain .md file name that no bot file has"
    if cls.folder is not None and not _below(cls.folder):
        yield "folder must be a path below the person's home"
    limit = cls.connect_limit
    if type(limit) not in (int, float) or not 0 < limit <= 60:
        yield "connect_limit must be more than 0 and at most 60 seconds"
    names = cls.environment
    if not _all(names, lambda name: isinstance(name, str), 0, 16):
        yield "environment must be a tuple of names"
        names = ()
    if cls.home_variable is not None:
        if cls.home_variable in names:
            yield "environment must not name home_variable: the core sets it"
        names = (*names, cls.home_variable)
    for name in names:
        why = variable_problem(name)
        if why is not None:
            yield f"environment: {str(name)[:64]!r} {why}"


def _telling(cls: Any) -> Iterator[str]:
    if cls.login_hint is not None and not _line(cls.login_hint):
        yield "login_hint must be one line"

    def fixed(text: object) -> bool:
        plain = str(text).replace("{code}", "", 1)
        return _line(text, 150) and "{" not in plain and "}" not in plain

    if not _all(cls.sentences, fixed):
        yield "sentences must be single lines; only {code} may stand in one, once"
    elif not _all(cls.sign_in_sentences, lambda text: text in cls.sentences):
        yield "sign_in_sentences must be some of sentences"
    for name in ("live_default", "lists_efforts", "accepts_files", "accepts_provider"):
        if not isinstance(getattr(cls, name), bool):
            yield f"{name} must be True or False"


def contract_problems(cls: object) -> list[str]:
    """What breaks the contract in the declarations of a harness class; empty for a good one."""
    if not isinstance(cls, type) or not issubclass(cls, ChatHarness) or cls is ChatHarness:
        return ["the entry point must name a subclass of ChatHarness"]
    found = [
        f"{name} is not written"
        for name in ("start", "reader")
        if getattr(cls, name) is getattr(ChatHarness, name)
    ]
    for check in (_identity, _finding, _starting, _telling):
        found += check(cls)
    return found
