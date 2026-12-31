"""Plays the saved answers of a harness plugin, for the check of its package (Spec 29 section 10.7).

No program is started: ``_Played`` takes the place of the process and "prints" the saved lines, and
the saved files of the home take the place of those of the person. ``turn`` plays one saved turn and
``listed`` one saved list of models, through the driver a plugin always runs in. Each gives what
came out, in the form of the file, and ``differences`` names all that is not as it is saved.
"""

from __future__ import annotations

import itertools
import json
import os
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import CancelledError, ConfigError
from vector_trading.services.chat.drivers.base import ProviderEndpoint, SendRequest
from vector_trading.services.chat.harness_contract import ChatHarness, Settings
from vector_trading.services.chat.harness_driver import PluginDriver
from vector_trading.services.chat.harness_run import cut_lines, error_text

__all__ = ["differences", "listed", "turn"]

_TURN: Final = ("words", "environment", "folder", "opened", "events", "failure")
_LIST: Final = ("words", "environment", "source", "items", "efforts")
_HOME: Final = "{home}/"
#: A path of its own for each play: a list of models is remembered by the program's path.
_PLAYS = itertools.count(1)


class _Played:
    """A program that is not started: it "prints" the saved lines."""

    ended = None

    def __init__(self, output: str, errors: str = "", code: int = 0) -> None:
        self._output, self._errors, self._code = output.encode("utf-8"), errors, code
        self.words: list[str] | None = None
        self.added: dict[str, str] = {}

    def __call__(
        self, words: list[str], *, environment: Mapping[str, str] | None = None, **_: Any
    ) -> _Played:
        self.words = words[1:]
        self.added = {k: v for k, v in (environment or {}).items() if os.environ.get(k) != v}
        return self

    def __enter__(self) -> _Played:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def lines(self) -> Iterator[bytes]:
        yield from cut_lines(iter([self._output]))

    def end(self) -> tuple[int, str]:
        return self._code, error_text(self._errors.encode("utf-8"))


def _text(saved: Mapping[str, Any], name: str, key: str, end: str = "\n") -> str:
    """The lines of ``saved`` as the program prints them: a record as JSON, a string as it is."""
    lines: Sequence[Any] = saved.get(name) or ()
    shown = [line if isinstance(line, str) else json.dumps(line) for line in lines]
    return ("\n".join(shown) + (end if shown else "")).replace("{key}", key)


def _driver(
    cls: type[ChatHarness], saved: Mapping[str, Any], start: Callable[..., _Played]
) -> PluginDriver:
    """The driver of ``cls`` with the files of ``saved``, and with ``start`` for its program."""
    files, home = saved.get("home") or {}, saved.get("harness_home")

    class Player(PluginDriver):
        def _read(self, file: Settings | None) -> bytes:
            if file is None:
                return b""
            folder = home if home and cls.home_variable else file.folder
            return str(files.get(f"{folder}/{file.file}", "")).encode("utf-8")

        def _folder(self, request: SendRequest) -> Path | None:
            return None  # a check makes no folder

    return Player(cls, home=Path(_HOME + home) if home else None, start=start)


def turn(cls: type[ChatHarness], saved: Mapping[str, Any], key: str) -> dict[str, Any]:
    """What a harness class makes of one saved turn; ``key`` is what ``{key}`` stands for."""
    models = _text(saved, "models", key)
    listing = _Played(models, code=0 if models else 1)
    output = _text(saved, "output", key, saved.get("last_line_end", "\n"))
    program = _Played(output, _text(saved, "errors", key), int(saved.get("exit_code", 0)))

    def start(words: list[str], **options: Any) -> _Played:
        lists = cls.models_words and words[1:] == [*cls.models_words]
        return (listing if lists else program)(words, **options)

    asked = saved["turn"]
    endpoint = None
    if own := asked.get("provider"):
        endpoint = ProviderEndpoint(own["name"], own["base_url"], key if own["key"] else None)
    opened: list[str] = []
    request = SendRequest(
        prompt=asked["message"],
        session_id="s_1",
        model=asked.get("model"),
        reasoning=asked.get("effort"),
        conversation_id=asked.get("conversation_id"),
        extra_args=list(asked.get("extra_words") or ()),
        files=[Path("{files}") / name for name in asked.get("files") or ()],
        provider=endpoint,
        on_conversation=opened.append,
        thread_usage=asked.get("thread_usage"),
    )
    events: list[dict[str, Any]] = []
    failure = None
    try:
        for event in _driver(cls, saved, start).send(f"saved-turn-{next(_PLAYS)}", request):
            events.append(event)
    except (ConfigError, CancelledError) as error:
        failure = {"error": type(error).__name__, "message": str(error)}
    started = program.words is not None
    return {
        "words": program.words,
        "environment": program.added,
        "folder": f"{_HOME}{cls.folder}" if started and cls.folder else None,
        "opened": opened,
        "events": events,
        "failure": failure,
    }


def listed(cls: type[ChatHarness], saved: Mapping[str, Any], key: str) -> dict[str, Any]:
    """The models that a harness class shows for one saved list, the efforts of each model of
    ``efforts_of``, and the ``note``, which says why it is not the list of the program."""
    code = int(saved.get("exit_code", 0))
    program = _Played(_text(saved, "models", key), _text(saved, "errors", key), code)
    driver, path = _driver(cls, saved, program), f"saved-list-{next(_PLAYS)}"
    with tempfile.TemporaryDirectory(prefix="vth-list-") as folder:
        found = driver.list_models(path, cache_dir=Path(folder))
        efforts = [
            driver.reasoning_levels(path, model, cache_dir=Path(folder)).items
            for model in saved.get("efforts_of") or ()
        ]
    return {
        "words": program.words,
        "environment": program.added,
        "source": found.source,
        "items": [model.to_dict() for model in found.items],
        "efforts": efforts,
        "note": found.note,
    }


def _plain(value: Any, key: str) -> Any:
    """``value`` as the saved answers have it: the key as a name, and no field that says nothing."""
    if isinstance(value, str):
        return value.replace(key, "{key}")
    if isinstance(value, Mapping):
        return {name: _plain(item, key) for name, item in value.items() if item is not None}
    if isinstance(value, (list, tuple)):
        return [_plain(item, key) for item in value]
    return value


def differences(cls: type[ChatHarness], document: Mapping[str, Any], key: str) -> list[str]:
    """What a harness class does another way than its saved turns and lists; empty: nothing."""
    found = []
    for kind, play, names in (("turn", turn, _TURN), ("list", listed, _LIST)):
        for saved in document.get(f"{kind}s") or ():
            told = f"{kind} {saved.get('name')!r}"
            # A turn that tells no conversation while it runs may leave ``opened`` out.
            got, wanted = _plain(play(cls, saved, key), key), _plain({"opened": [], **saved}, key)
            for name in names:
                if got.get(name) != wanted.get(name):
                    shown = f"{str(got.get(name))[:600]}, not the saved"
                    found.append(f"{told}: {name} is {shown} {str(wanted.get(name))[:600]}")
            if (says := saved.get("says") or "") not in (note := str(got.get("note", ""))):
                found.append(f"{told}: its note is {note!r}, which does not say {says!r}")
    return found
