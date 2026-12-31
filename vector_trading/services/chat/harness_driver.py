"""The ``Driver`` interface of the app over a harness plugin (Spec 29 section 10).

``Translation`` is one turn without a process: it asks the plugin for the words, refuses those that
hold the key, gives the plugin the lines of its program and turns what it says into the events of
the app. ``PluginDriver`` is the driver: it finds the program, lists the models and runs a
``Translation`` over a process of ``harness_run``.

The key of a custom provider is in one variable of the child process, and only in a turn on a model
of that provider. What the program prints is cleaned before the plugin reads it, and what the plugin
says before anybody else does.
"""

from __future__ import annotations

import logging
import os
import tempfile
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat import harness_find, harness_models
from vector_trading.services.chat.drivers.base import (
    Driver,
    ListResult,
    ModelInfo,
    ProviderEndpoint,
    SendRequest,
    conversation_id,
    opened_conversation,
)
from vector_trading.services.chat.drivers.connection import ConnectionClock
from vector_trading.services.chat.harness_contract import (
    KEY_VARIABLE,
    Agent,
    Answer,
    ChatHarness,
    Connection,
    Conversation,
    End,
    Failure,
    Model,
    Notice,
    Provider,
    Settings,
    Start,
    Text,
    Thinking,
    Tool,
    Turn,
    Usage,
)
from vector_trading.services.chat.harness_run import KeyGuard, Run
from vector_trading.services.chat.items import _reasoning
from vector_trading.services.chat.modelcache import (
    get_model_cache_path,
    load_cached,
    make_cache_key,
    resolve_cache_dir,
    save_cached,
)
from vector_trading.services.chat.redact import error_detail

__all__ = ["PluginDriver", "PluginFault", "Translation", "child_environment"]

logger = logging.getLogger(__name__)

_STOPPED: Final = "Chat send was cancelled"
_DONE: Final = object()
_STATES: Final = frozenset({"running", "done", "failed"})
#: What a person's own environment always keeps: no turn runs without them.
_KEPT: Final = frozenset({"PATH", "HOME"})


# The Rust error class is ``Any`` to mypy, so subclassing it needs the ignore.
class PluginFault(ConfigError):  # type: ignore[misc]
    """The turn ended because the plugin broke its contract, not because the program failed."""


def _fine(text: str) -> str:
    """``text`` as every reader of an event can write it: half of a sign becomes a question mark."""
    if text.isascii():
        return text
    return text.encode("utf-8", errors="replace").decode("utf-8")


class Translation:
    """One turn of a harness plugin, without its process.

    ``start`` gives the words and variables, ``line`` the events of one line of output, ``end``
    the last events. A turn that has no answer raises: ``CancelledError`` when it was stopped, else
    ``ConfigError`` with a sentence of the core."""

    def __init__(
        self,
        harness: ChatHarness,
        turn: Turn,
        key: str | None = None,
        *,
        opened: Callable[[str], str | None] = lambda value: value,
        clock: ConnectionClock | None = None,
        model: str | None = None,
    ) -> None:
        self._harness, self._turn = harness, turn
        self._guard = KeyGuard(key)
        #: The key cut over two lines of output, and over two pieces of the answer.
        self._raw, self._answer = KeyGuard(key), KeyGuard(key)
        self._part = ""
        self._opened, self._clock, self._model = opened, clock, model
        self._reader: Any = None
        self._said: list[str] = []
        self._conversation = turn.conversation_id
        self._usage: dict[str, Any] | None = None

    @property
    def name(self) -> str:
        return type(self._harness).name

    # -- faults of the plugin

    def _failed(self, what: str) -> Any:
        return PluginFault(f"Harness '{self.name}' failed: its plugin {what}")

    def _call(self, method: Callable[..., Any], *args: Any) -> Any:
        """What the plugin's ``method`` gives. Its error is raised again as one of the core, which
        keeps neither its text nor the name of its class: a plugin may put output there."""
        try:
            return method(*args)
        except KeyboardInterrupt:
            raise
        except BaseException as exc:
            known = type(exc).__name__ if type(exc).__module__ == "builtins" else "an error"
        logger.warning("harness %s: its plugin raised %s", self.name, known)
        raise self._failed(f"raised {known}")

    # -- the start

    def start(self) -> tuple[list[str], dict[str, str]]:
        """The words after the program's name, and the variables the plugin sets."""
        asked = self._call(self._harness.start, self._turn)
        if isinstance(asked, Failure):
            raise self._error(asked, 0)
        if not isinstance(asked, Start):
            raise self._failed("gave no words")
        words, extra = asked.words, asked.environment
        if isinstance(words, str) or not isinstance(words, Sequence):
            raise self._failed("gave no list of words")
        if not all(isinstance(word, str) for word in words) or not isinstance(extra, Mapping):
            raise self._failed("gave a word that is no text")
        if not set(extra) <= set(type(self._harness).environment):
            raise self._failed("set a variable that it does not declare")
        if not all(isinstance(value, str) for value in extra.values()):
            raise self._failed("set a variable to something that is no text")
        # Two words that stand side by side are read as one text too: half a key each is a key.
        if self._guard.holds("\n".join(words)) or any(map(self._guard.holds, extra.values())):
            raise ConfigError(
                f"Harness '{self.name}' was not started: the key of the custom provider would be "
                "in its command line. Take it out of the message and the extra arguments; a key "
                "that is an ordinary word, such as the name of the provider, must be changed."
            )
        self._reader = self._call(self._harness.reader, self._turn)
        return list(words), dict(extra)

    # -- the output

    def line(self, raw: bytes) -> Iterator[dict[str, Any]]:
        """The events of one line of output, without its line feed."""
        text = raw.decode("utf-8", errors="replace").removesuffix("\r")
        yield from self._lines(self._raw.feed(text + "\n"))

    def _lines(self, shown: str) -> Iterator[dict[str, Any]]:
        *whole, self._part = (self._part + shown).split("\n")
        for text in whole:
            yield from self._read(text)

    def _read(self, text: str) -> Iterator[dict[str, Any]]:
        found = self._call(lambda: iter(self._reader.line(text) or ()))
        while (event := self._call(next, found, _DONE)) is not _DONE:
            made = self._event(event)
            if made is not None:
                yield made

    def _text(self, value: Any) -> str:
        if not isinstance(value, str):
            raise self._failed("gave an event that is not one of the contract")
        return self._guard.clean(_fine(value))

    def _fields(self, event: Any, *names: str) -> dict[str, Any]:
        """The text fields of an event that are set."""
        given = {name: getattr(event, name) for name in names}
        return {name: self._text(value) for name, value in given.items() if value is not None}

    def _event(self, event: Any) -> dict[str, Any] | None:
        """The event of the app for ``event``, or ``None`` when there is nothing to show."""
        match event:
            case Text():
                self._text(event.text)
                return self._delta(self._answer.feed(_fine(event.text)))
            case Thinking():
                fields = self._fields(event, "key", "text")
                return {**_reasoning(fields["text"]), **fields}
            case Tool() | Agent():
                if event.state is not None and event.state not in _STATES:
                    raise self._failed("gave an event that is not one of the contract")
                kind = "tool" if isinstance(event, Tool) else "agent"
                text = "input" if isinstance(event, Tool) else "text"
                fields = self._fields(event, "key", "name", text, "state", "output")
                return {"event": kind, **fields}
            case Notice():
                return {"event": "notice", **self._fields(event, "key", "message")}
            case Conversation():
                named = self._opened(event.id) if self._text(event.id) == event.id else None
                self._conversation = named or self._conversation
            case Usage():
                self._usage = self._tokens(event.tokens)
            case Connection():
                self._reached(event)
            case End():
                raise self._error(self._failure(event.failure), 0)
            case _:
                raise self._failed("gave an event that is not one of the contract")
        return None

    def _delta(self, shown: str) -> dict[str, Any] | None:
        if not shown:
            return None
        self._said.append(shown)
        return {"event": "delta", "text": shown}

    def _tokens(self, value: Any) -> dict[str, Any] | None:
        if value is None:
            return None
        if not isinstance(value, Mapping):
            raise self._failed("gave a usage that is no table")
        cleaned = self._guard.deep(value)
        assert isinstance(cleaned, dict)  # noqa: S101 - a Mapping above
        return cleaned

    def _reached(self, event: Connection) -> None:
        if self._clock is None:
            return
        if event.reached:
            self._clock.clear()
        else:
            self._clock.fail(self._text(event.reason))

    # -- the end

    def _failure(self, value: Any) -> Failure:
        if not isinstance(value, Failure):
            raise self._failed("gave neither an answer nor an error")
        return value

    def reason(self, failure: Any, code: int) -> str:
        """The sentence of a ``Failure`` that the plugin gave outside a turn."""
        if isinstance(error := self._error(self._failure(failure), code), PluginFault):
            raise error
        return str(error)

    def _error(self, failure: Failure, code: int) -> Any:
        """The one error of a turn: a sentence of the core or a declared one, then the cleaned text
        of the program."""
        if failure.kind == "stopped":
            return CancelledError(_STOPPED)
        # Cleaned of the key first: the cut of a long text must not leave a part of it.
        detail = error_detail(self._text(failure.detail))
        name = f"Harness '{self.name}'"
        if failure.sentence is not None:
            if failure.sentence not in type(self._harness).sentences:
                return self._failed("named a sentence that it does not declare")
            head = failure.sentence.replace("{code}", str(code))
        elif failure.kind == "said":
            return ConfigError(detail or f"{name} failed")
        elif failure.kind in ("exit", "failed", "error"):
            told = {"exit": f"exited with code {code}"}.get(failure.kind, failure.kind)
            head = f"{name} {told}"
        else:
            return self._failed("gave an error of an unknown kind")
        return ConfigError(f"{head}: {detail}" if detail else head)

    def end(self, code: int, errors: str) -> Iterator[dict[str, Any]]:
        """What is left of the output, and the answer; or it raises the one error."""
        rest = self._part + self._raw.flush()
        self._part = ""
        for text in rest.split("\n") if rest else ():
            yield from self._read(text)
        clean = self._guard.clean(errors)
        ended = self._call(lambda: self._reader.end(code, clean))
        if not isinstance(ended, Answer):
            raise self._error(self._failure(ended), code)
        whole = None if ended.response is None else self._text(ended.response)
        usage = self._tokens(ended.usage) or self._usage
        total = self._tokens(ended.thread_usage)
        status = self._text(ended.status)
        named = ended.conversation  # one that is no id, or holds the key, is not taken
        if isinstance(named, str) and self._guard.clean(named) == named:
            self._conversation = conversation_id(named) or self._conversation
        # Nothing may fail from here on: an answer and an error would be two ends.
        held = self._delta(self._answer.flush())
        if held is not None:
            yield held
        if not self._said and whole and (only := self._delta(whole)) is not None:
            yield only
        result: dict[str, Any] = {
            "event": "result",
            "conversation_id": self._conversation,
            "response": "".join(self._said) if whole is None else whole,
            "usage": usage,
            "status": status,
        }
        if total is not None:
            result["thread_usage"] = total
        if self._model is not None:
            result["model"] = self._model
        yield result


def child_environment(
    given: Mapping[str, str], extra: Mapping[str, str], key: str | None, own: bool = True
) -> dict[str, str]:
    """The variables of the program: ``given`` (those of today), then the plugin's. No variable
    holds the ``key`` but ``VT_PROVIDER_API_KEY``, and that one is only there in a turn that runs on
    a model of the person's ``own`` provider."""
    held = {**given, **extra}
    held.pop(KEY_VARIABLE, None)  # that of a turn that started this vth
    if not key:
        return held
    guard = KeyGuard(key)
    kept = {n: value for n, value in held.items() if n in _KEPT or not guard.holds(value)}
    return {**kept, KEY_VARIABLE: key} if own else kept


class PluginDriver(Driver):
    """The driver of one harness plugin."""

    def __init__(
        self,
        cls: type[ChatHarness],
        *,
        home: Path | None = None,
        start: Callable[..., Any] = Run,
    ) -> None:
        self.harness = cls()
        self.home = home
        self._class, self._run = cls, start
        self.name = cls.name
        self.display_name = cls.display_name
        self.binary_names = list(cls.programs)
        self.instruction_file = cls.instruction_file
        self.live_default = cls.live_default
        self.accepts_files = cls.accepts_files
        self.accepts_provider = cls.accepts_provider
        self._lock = threading.Lock()
        self._cancel: threading.Event | None = None

    # -- the program and its models

    def detect(self, configured_path: str | None = None) -> tuple[str | None, str | None]:
        found = harness_find.find_program(self.harness, configured_path)
        return found if found is not None else (None, None)

    def at_home(self, home: Path | None) -> Driver:
        if home is None:
            return self
        return PluginDriver(self._class, home=home, start=self._run)

    def _read(self, file: Settings | None) -> bytes:
        """The bytes of a declared file. ``harness_check`` puts saved ones in their place."""
        return harness_find.read_file(self._class, self.home, file)

    def _configured(self) -> tuple[str | None, list[Model]]:
        """The default model and the models of the program's own settings file."""
        file = self._class.settings
        if file is None:
            return None, []
        try:
            fields = harness_find.parse_settings(self._read(file), file)
            default, models = self.harness.models_of(fields)
            return default if isinstance(default, str) else None, harness_models.checked(models)
        except Exception as exc:
            self._warn("the settings", exc)
            return None, []

    def _warn(self, what: str, exc: Exception) -> None:
        logger.warning("harness %s: its plugin could not read %s", self.name, what)
        logger.debug("harness %s: %s", self.name, type(exc).__name__)

    @property
    def default_model(self) -> str:  # type: ignore[override]
        """The model of the program's own settings, else the declared one."""
        return self._configured()[0] or self._class.default_model

    def models(self, binary_path: str) -> list[ModelInfo]:
        return self.list_models(binary_path).items

    def _kind(self) -> str:
        """The name of the list: each settings folder of the program has its own."""
        folder = harness_find.own_folder(self._class, self.home)
        usual = harness_find.own_folder(self._class, None, {})
        return "models" if folder == usual else f"models@{folder}"

    def models_cache_key(self, binary_path: str, version: str | None) -> str:
        return make_cache_key(self.name, binary_path, version, kind=self._kind())

    @property
    def static_models(self) -> bool:
        """The models are known without starting the program."""
        return not self._class.models_words

    def list_models(
        self, binary_path: str, refresh: bool = False, cache_dir: Path | None = None
    ) -> ListResult:
        """The models of the program's command, else of its own file, else the last kept ones, else
        those of its settings, else the declared ones (Spec 29 section 10.8)."""
        cls, (own, configured) = self._class, self._configured()
        why: str | None = None
        if cls.models_words:
            path = get_model_cache_path(resolve_cache_dir(cache_dir))
            key = self.models_cache_key(binary_path, self.detect(binary_path)[1])
            kept, stale = load_cached(path, key)
            if kept and not stale and not refresh and (items := harness_models.cached(kept)):
                return ListResult(items, "live", kept.get("note"))
            models, why, told = self._asked(binary_path)
            if models:
                prefers = self.prefers_model if self.live_default else None
                items = harness_models.shown(cls, models, own, prefers)
                save_cached(path, key, [item.to_dict() for item in items], source="live")
                return ListResult(items, "live")
            if told:  # an answer for now: it is not kept, and no older list hides it
                return ListResult([], "live", why)
            if file := cls.models_file:  # empty text gives no models
                text = harness_find.parse_models_file(self._read(file), file)
                models = harness_models.parsed(self.harness, text)
            if models:
                note = f"the list that {self.display_name} keeps: {why}"
                return ListResult(harness_models.shown(cls, models, own), "live", note)
            old, _ = load_cached(path, key, ttl=float("inf"))
            if old and (items := harness_models.cached(old)):
                return ListResult(items, "live", f"cached, refresh failed: {why}")
        if configured:
            note = f"from the settings of {self.display_name}" + (f": {why}" if why else "")
            return ListResult(harness_models.shown(cls, configured, own), "live", note)
        return ListResult(harness_models.shown(cls, cls.models, own), "static", why)

    def _asked(
        self, binary_path: str, stop: Callable[[], bool] = lambda: False
    ) -> tuple[list[Model], str, bool]:
        """``(models, why there are none, whether that is the answer of the program)`` of the
        command that lists them."""
        given = harness_find.models_text(self.harness, binary_path, stop, self.home, self._run)
        if given is None:
            return [], "the program did not answer", False
        well = given.code == 0
        if well and (models := harness_models.parsed(self.harness, given.output)):
            return models, "", False
        try:
            told = self.harness.no_models(given.output, given.errors)
            if told is not None:
                return [], Translation(self.harness, Turn("")).reason(told, given.code), well
        except Exception as exc:
            self._warn("why there is no list of models", exc)
        if well:
            return [], "the program listed no model", False
        said = error_detail(given.errors.strip() or given.output, limit=100)
        why = f"the program ended with code {given.code}"
        return [], f"{why}: {said}" if said else why, False

    def live_model_ids(self, *path: Any, **how: Any) -> list[str] | None:
        """``Driver`` remembers a list by a name, so the settings folder is a part of it here."""
        name, ask = f"{self.name}:{self._kind()}", self._ask_model_ids
        named: Any = SimpleNamespace(name=name, live_default=self.live_default, _ask_model_ids=ask)
        return Driver.live_model_ids(named, *path, **how)

    def _ask_model_ids(
        self, binary_path: str, stop: Callable[[], bool] | None = None
    ) -> list[str] | None:
        models, *_ = self._asked(binary_path, stop or (lambda: False))
        return [model.id for model in models] or None

    def reasoning_levels(
        self,
        binary_path: str,
        model: str | None = None,
        refresh: bool = False,
        cache_dir: Path | None = None,
    ) -> ListResult:
        """The efforts of ``model``, none when it takes none, and those of the class when it is not
        listed. No model: those of the one a turn gets then."""
        if not model and not self.live_default:
            model = self.default_model
        if model and self._class.lists_efforts:
            listed = self.list_models(binary_path, refresh, cache_dir)
            if (item := harness_models.called(listed.items, model)) is not None:
                return ListResult(item.reasoning_levels, listed.source, listed.note)
        return ListResult(list(self._class.efforts), "static")

    def prefers_model(self, model: str) -> bool:
        try:
            return bool(self.harness.prefers_model(model))
        except Exception as exc:
            self._warn("a model's name", exc)
            return False

    # -- one turn

    def _own(self, request: SendRequest) -> ProviderEndpoint | None:
        """The person's own provider, in a turn on one of its models: ``<name>/<id>``."""
        named, model = request.provider, (request.model or "").partition("#")[0]
        if named is None or not self.accepts_provider:
            return None
        name, _, id_ = model.partition("/")
        return named if name == named.name and id_.strip() else None

    def turn_of(self, request: SendRequest, model: str | None) -> Turn:
        """What the plugin gets of a request: no key, no environment, no folder of vth."""
        provider = None
        if (own := self._own(request)) is not None:
            provider = Provider(own.name, own.base_url, KEY_VARIABLE if own.key else None)
        return Turn(
            message=request.prompt,
            model=model,
            default_model=self.default_model,
            effort=request.reasoning,
            conversation_id=request.conversation_id,
            files=tuple(str(path) for path in request.files) if self.accepts_files else (),
            provider=provider,
            extra_words=tuple(request.extra_args),
            thread_usage=request.thread_usage,
        )

    def _folder(self, request: SendRequest) -> Path | None:
        if request.cwd is not None or self._class.folder is None:
            return request.cwd
        folder = Path.home() / self._class.folder
        with suppress(OSError):
            folder.mkdir(parents=True, exist_ok=True)
        return folder if folder.is_dir() else Path(tempfile.gettempdir())

    def send(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """The events of one turn; closing the generator ends the program and its children."""
        cancelled = threading.Event()
        with self._lock:
            self._cancel = cancelled

        def stopped() -> bool:
            file = os.environ.get("VT_CANCEL_FILE")
            return (
                cancelled.is_set()
                or bool(getattr(request.cancel_token, "cancelled", False))
                or bool(file and os.path.exists(file))
            )

        try:
            yield from self._turn(binary_path, request, stopped)
        finally:
            with self._lock:
                if self._cancel is cancelled:  # a newer send keeps its own
                    self._cancel = None

    def _turn(
        self, binary_path: str, request: SendRequest, stopped: Callable[[], bool]
    ) -> Iterator[dict[str, Any]]:
        model, own = request.model, self._own(request) is not None
        if self.live_default and not own:  # no program lists the models of a person's provider
            model = self.resolve_model(binary_path, request.model, stopped)
        key = request.provider.key if request.provider is not None else None
        clock = ConnectionClock(self._class.connect_limit)
        spoken = Translation(
            self.harness,
            self.turn_of(request, model),
            key,
            opened=lambda value: opened_conversation(request, value),
            clock=clock,
            model=model if self.live_default else None,
        )
        words, extra = spoken.start()
        with self._run(
            [binary_path, *words],
            folder=self._folder(request),
            environment=child_environment({**os.environ, **(request.env or {})}, extra, key, own),
            stopped=stopped,
            clock=clock,
        ) as run:
            for line in run.lines():
                yield from spoken.line(line)
            code, errors = run.end()
            if run.ended == "connection":
                raise ConfigError(clock.message(self.name))
            if run.ended is not None:
                raise CancelledError(_STOPPED)
            yield from spoken.end(code, errors)

    def cancel(self) -> None:
        with self._lock:
            if self._cancel is not None:
                self._cancel.set()
