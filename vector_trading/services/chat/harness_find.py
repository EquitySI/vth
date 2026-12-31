"""Finds the program of a harness plugin and reads its files for it (Spec 29 section 10).

The plugin names its programs, a few more places, and at most two files with the fields it needs:
the settings of the program and the list of models that the program keeps.
Everything is read here: the plugin gets the version text to judge, the text of the model list to
parse and the declared fields, and never a path or the file.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sys
import tomllib
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from vector_trading.services.chat.harness_contract import (
    ChatHarness,
    Settings,
)
from vector_trading.services.chat.harness_run import Asked, Run, ask
from vector_trading.services.chat.redact import may_be_key, redact

__all__ = [
    "MODELS_BYTES",
    "SETTINGS_BYTES",
    "candidates",
    "fields_of",
    "find_program",
    "models_text",
    "own_folder",
    "parse_models_file",
    "parse_settings",
    "program_named",
    "program_there",
    "read_file",
]

logger = logging.getLogger(__name__)

#: The largest settings file that is read, and the largest list of models.
SETTINGS_BYTES = 1024 * 1024
MODELS_BYTES = 8 * 1024 * 1024
_VERSION_SECONDS = 2.0
#: The longest value of a field.
_VALUE_MAX = 200
#: The name of a model: one word, and no option of a command line.
_MODEL = re.compile(r"[A-Za-z0-9@~][A-Za-z0-9._:/@+-]{0,199}")
#: A string, which stays, or a comment, which a JSON settings file may have.
_COMMENT = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.DOTALL)


# ---- the program -------------------------------------------------------------------------------


def _windows(home: Path, name: str) -> list[Path]:
    found = []
    if local := os.environ.get("LOCALAPPDATA"):
        found.append(Path(local) / "Programs" / name / f"{name}.exe")
    if roaming := os.environ.get("APPDATA"):
        found.append(Path(roaming) / "npm" / f"{name}.cmd")
    return [*found, home / ".cargo" / "bin" / f"{name}.exe"]


def candidates(harness: type[ChatHarness]) -> list[Path]:
    """The files that may be the program: on ``PATH``, in the places the class names, then in the
    folders the installers of such programs use."""
    return _files(harness.programs, harness.places)


def _files(programs: Iterable[str], places: Iterable[str] = ()) -> list[Path]:
    home = Path.home()
    names = tuple(programs)
    found = [Path(path) for name in names if (path := shutil.which(name))]
    for place in places:
        found.append(home / place[2:] if place.startswith("~/") else Path(place))
    for name in names:
        found += [
            home / ".local" / "bin" / name,
            home / ".cargo" / "bin" / name,
            home / ".npm-global" / "bin" / name,
            Path("/usr/local/bin") / name,
            Path("/opt/homebrew/bin") / name,
        ]
        if sys.platform == "win32":
            found += _windows(home, name)
    return list(dict.fromkeys(path.resolve() for path in found))


def _runs(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def program_there(harness: type[ChatHarness]) -> bool:
    """Whether a file with the name of the program is on this computer. Nothing is started."""
    return any(_runs(path) for path in candidates(harness))


def program_named(names: Iterable[str]) -> bool:
    """Whether one of these programs is on this computer: on ``PATH`` or in a folder its installer
    uses. For a plugin that is not installed, so no class names its places. Nothing is started."""
    return any(_runs(path) for path in _files(names))


def _version(harness: ChatHarness, path: Path) -> str | None:
    answer = ask([str(path), *harness.version_words], _VERSION_SECONDS)
    if answer is None or answer.code != 0:
        return None
    try:
        found = harness.parse_version(answer.output if answer.output.strip() else answer.errors)
    except Exception as exc:  # the plugin's code: a fault of it is no program found
        logger.warning("harness %s: its version was not read (%s)", harness.name, _kind(exc))
        return None
    return found if isinstance(found, str) and found else None


def _kind(exc: BaseException) -> str:
    return type(exc).__name__


def find_program(harness: ChatHarness, configured: str | None = None) -> tuple[str, str] | None:
    """``(path, version)`` of the program. A ``configured`` path is the only one tried."""
    paths = [Path(configured).resolve()] if configured else candidates(type(harness))
    for path in paths:
        if _runs(path) and (version := _version(harness, path)) is not None:
            return str(path), version
    return None


def models_text(
    harness: ChatHarness,
    path: str,
    stopped: Callable[[], bool] = lambda: False,
    home: Path | None = None,
    start: Callable[..., Any] = Run,
) -> Asked | None:
    """What the program printed for its list of models; ``None`` when it did not answer. With a
    ``home`` (``--harness-home``) it lists those of that settings folder, as a turn uses them."""
    environment = None
    if home is not None and harness.home_variable is not None:
        environment = {**os.environ, harness.home_variable: str(home)}
    return ask(
        [path, *harness.models_words],
        harness.models_limit,
        environment=environment,
        stopped=stopped,
        start=start,
    )


# ---- the files of the program -------------------------------------------------------------------


def own_folder(
    harness: type[ChatHarness], home: Path | None, environment: Mapping[str, str] | None = None
) -> Path | None:
    """The program's own settings folder: ``home`` (``--harness-home``), else what its
    ``home_variable`` names, else its folder in the person's home; ``None`` when the class names
    none."""
    if harness.home_variable is not None:
        if home is not None:
            return home
        named = os.environ if environment is None else environment
        if value := named.get(harness.home_variable, "").strip():
            return Path(value)
    file = harness.settings or harness.models_file
    return None if file is None else Path.home() / file.folder


def _word(value: Any, model: bool = False) -> str | int | float | bool | None:
    """A value a plugin may have: a short word that ``redact`` finds nothing secret in. The name of
    a ``model`` may be as long as a key, but not look like one."""
    if isinstance(value, (bool, int, float)):
        return value
    if not isinstance(value, str) or not value or len(value) > _VALUE_MAX or "://" in value:
        return None
    text = value.strip()
    if model:
        return text if _MODEL.fullmatch(text) and not may_be_key(text) else None
    return text if text and text.isprintable() and redact(text) == text else None


def _values(data: Any, names: list[str], model: bool, table: bool = True) -> list[Any]:
    """The values of one field. ``table``: a ``*`` of it may still stand for those of a table."""
    if not names:
        word = _word(data, model)
        return [] if word is None else [word]
    name, rest = names[0], names[1:]
    inner: list[Any] = []
    if name != "*":
        inner = [data[name]] if isinstance(data, dict) and name in data else []
    elif isinstance(data, list):
        inner = data
    elif isinstance(data, dict) and rest and table:  # the plain values of a table need their names
        inner, table = list(data.values()), False
    return [value for item in inner for value in _values(item, rest, model, table)]


def fields_of(data: Any, settings: Settings) -> dict[str, Any]:
    """The declared fields of a read file, and nothing else of it."""
    found: dict[str, Any] = {}
    for name in settings.fields:
        values = _values(data, name.split("."), name in settings.models)
        if "*" in name.split("."):
            found[name] = values
        elif values:
            found[name] = values[0]
    return found


def read_file(harness: type[ChatHarness], home: Path | None, file: Settings | None) -> bytes:
    """The bytes of ``file``, one of the two a class declares, in the program's own folder; none
    when it is not there, is too large or cannot be read."""
    folder = own_folder(harness, home)
    if file is None or folder is None:
        return b""
    limit = MODELS_BYTES if file is harness.models_file else SETTINGS_BYTES
    try:
        path = folder / PurePosixPath(file.file)
        if not path.is_file():
            return b""
        with path.open("rb") as handle:
            raw = handle.read(limit + 1)
    except OSError as exc:
        logger.debug("harness %s: %s was not read (%s)", harness.name, file.file, _kind(exc))
        return b""
    return raw if len(raw) <= limit else b""


def _data(raw: bytes, file: Settings) -> Any:
    """What is in the bytes of a file; ``None`` for one that cannot be read."""
    if not raw:
        return None
    try:
        text = raw.decode("utf-8-sig")
        if file.file.endswith(".toml"):
            return tomllib.loads(text)
        return json.loads(_COMMENT.sub(lambda m: m.group(1) or " ", text))
    except (ValueError, RecursionError) as exc:
        logger.debug("the file %s was not read (%s)", file.file, _kind(exc))
        return None


def parse_settings(raw: bytes, settings: Settings) -> dict[str, Any]:
    """The declared fields in the bytes of a settings file; empty for one that cannot be read."""
    data = _data(raw, settings)
    return {} if data is None else fields_of(data, settings)


def _named(key: str) -> bool:
    """Whether a plugin may have this name of a table: a short one that may be no key."""
    fine = 0 < len(key) <= _VALUE_MAX and key.isprintable() and "://" not in key
    return fine and not may_be_key(key)


def _kept(data: Any, paths: list[tuple[list[str], bool, bool]]) -> Any:
    """``data`` with the declared fields only, each in its place; ``None`` when none is there. A
    path is what is left of the names of a field, whether it holds the name of a model, and whether
    a ``*`` of it may still stand for the entries of a table."""
    for names, model, _ in paths:
        if not names and (word := _word(data, model)) is not None:
            return word
    paths = [path for path in paths if path[0]]
    if isinstance(data, list):
        inner = [(names[1:], model, table) for names, model, table in paths if names[0] == "*"]
        items = [kept for item in data if inner and (kept := _kept(item, inner)) is not None]
        return (
            items if items or (inner and not data) else None
        )  # an empty list says: there are none
    found = {}
    for key, value in data.items() if isinstance(data, dict) else ():
        inner = [(n[1:], model, table) for n, model, table in paths if n[0] == key]
        if _named(key):  # the plugin gets this name too
            inner += [(n[1:], m, False) for n, m, table in paths if n[0] == "*" and n[1:] and table]
        if inner and (item := _kept(value, inner)) is not None:
            found[key] = item
    return found or None


def parse_models_file(raw: bytes, file: Settings) -> str:
    """The declared fields in the bytes of the program's own list of models, as the JSON text that
    ``parse_models`` reads; empty when there are none."""
    kept = _kept(_data(raw, file), [(n.split("."), n in file.models, True) for n in file.fields])
    return json.dumps(kept) if kept else ""
