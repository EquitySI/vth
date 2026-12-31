"""Finds the program of a harness plugin and reads its settings file for it (Spec 29 section 10).

The plugin names its programs, a few more places and one settings file with the fields it needs.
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
    names_secret,
)
from vector_trading.services.chat.harness_run import ask
from vector_trading.services.chat.redact import redact

__all__ = [
    "SETTINGS_BYTES",
    "candidates",
    "fields_of",
    "find_program",
    "models_text",
    "own_folder",
    "parse_settings",
    "program_named",
    "program_there",
    "read_settings",
]

logger = logging.getLogger(__name__)

#: The largest settings file that is read.
SETTINGS_BYTES = 1024 * 1024
_VERSION_SECONDS = 2.0
_MODELS_SECONDS = 20.0
#: The longest value of a field, and how many a ``*`` may give.
_VALUE_MAX = 200
_VALUES_MAX = 500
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
    harness: ChatHarness, path: str, stopped: Callable[[], bool] = lambda: False
) -> tuple[str | None, str]:
    """``(what the program printed, why there is nothing)`` for its list of models."""
    answer = ask([path, *harness.models_words], _MODELS_SECONDS, stopped=stopped)
    if answer is None:
        return None, "the program did not answer"
    if answer.code != 0:
        return None, f"the program ended with code {answer.code}"
    return answer.output, ""


# ---- the settings file -------------------------------------------------------------------------


def own_folder(
    harness: type[ChatHarness], home: Path | None, environment: Mapping[str, str] | None = None
) -> Path | None:
    """The program's own settings folder: ``home`` (``--harness-home``), else what its
    ``home_variable`` names, else its folder in the person's home."""
    if harness.settings is None:
        return None
    if home is not None and harness.home_variable is not None:
        return home
    named = os.environ if environment is None else environment
    if harness.home_variable and (value := named.get(harness.home_variable, "").strip()):
        return Path(value)
    return Path.home() / harness.settings.folder


def _word(value: Any) -> str | int | float | bool | None:
    """A value a plugin may have: a short word that ``redact`` finds nothing secret in."""
    if isinstance(value, (bool, int, float)):
        return value
    if not isinstance(value, str) or not value or len(value) > _VALUE_MAX or "://" in value:
        return None
    text = value.strip()
    return text if text and text.isprintable() and redact(text) == text else None


def _values(data: Any, names: list[str]) -> list[Any]:
    if not names:
        word = _word(data)
        return [] if word is None else [word]
    name, rest = names[0], names[1:]
    if name == "*":
        inner: Any = data if isinstance(data, list) else ()
        if isinstance(data, dict) and rest:  # the plain values of a table need their names
            inner = [item for key, item in data.items() if not names_secret(str(key))]
        return [value for item in inner for value in _values(item, rest)]
    return _values(data[name], rest) if isinstance(data, dict) and name in data else []


def fields_of(data: Any, settings: Settings) -> dict[str, Any]:
    """The declared fields of a read file, and nothing else of it."""
    found: dict[str, Any] = {}
    for name in settings.fields:
        values = _values(data, name.split("."))[:_VALUES_MAX]
        if "*" in name.split("."):
            found[name] = values
        elif values:
            found[name] = values[0]
    return found


def read_settings(harness: type[ChatHarness], folder: Path | None) -> dict[str, Any]:
    """The declared fields of the program's settings file in ``folder``; empty when there is no
    such file, or it is too large or cannot be read."""
    settings = harness.settings
    if settings is None or folder is None:
        return {}
    try:
        path = folder / PurePosixPath(settings.file)
        if not path.is_file():
            return {}
        with path.open("rb") as handle:
            raw = handle.read(SETTINGS_BYTES + 1)
    except OSError as exc:
        logger.debug("harness %s: its settings were not read (%s)", harness.name, _kind(exc))
        return {}
    return parse_settings(raw, settings)


def parse_settings(raw: bytes, settings: Settings) -> dict[str, Any]:
    """The declared fields in the bytes of a settings file; empty for one that cannot be read."""
    if len(raw) > SETTINGS_BYTES:
        return {}
    try:
        text = raw.decode("utf-8-sig")
        data = (
            tomllib.loads(text)
            if settings.file.endswith(".toml")
            else json.loads(_COMMENT.sub(lambda m: m.group(1) or " ", text))
        )
    except (ValueError, RecursionError) as exc:
        logger.debug("the settings file %s was not read (%s)", settings.file, _kind(exc))
        return {}
    return fields_of(data, settings)
