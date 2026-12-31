"""``[tool.vth.harness]``: what a chat harness plugin may do on this computer (Spec 41 section 5.4).

The table names the ``programs`` the plugin starts, the ``environment`` variables it sets for them
and what the core reads for it below the program's own folder in the person's home: the
``settings``, and the ``models_file``, where the program keeps its own list of models; each is one
file and the fields of it. A person reads these before they say yes, so the check refuses a class
that asks for more than its table says (``PKG-HAR-R3``).

The rules of a name are those of the contract, ``services.chat.harness_contract``. It is loaded by
its name only: a connector package is checked with this folder and has no part in the chat.
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.errors import ConfigError

__all__ = ["TABLE", "HarnessManifest", "HarnessSettings", "parse_harness_table"]

TABLE: Final = "pyproject.toml [tool.vth.harness]"
_KEYS: Final = frozenset({"programs", "environment", "settings", "models_file"})
_SETTINGS_KEYS: Final = frozenset({"folder", "file", "fields"})
_PROGRAMS_MAX: Final = 8
_ENVIRONMENT_MAX: Final = 16


def _reject(message: str) -> ConfigError:
    return ConfigError(f"{TABLE}: {message}")


@dataclass(frozen=True)
class HarnessSettings:
    """One file of the program that is read: ``~/<folder>/<file>``, and its ``fields``."""

    folder: str
    file: str
    fields: tuple[str, ...]

    @property
    def path(self) -> str:
        """The file as a person reads it."""
        return f"~/{self.folder}/{self.file}"

    def to_dict(self) -> dict[str, Any]:
        return {"folder": self.folder, "file": self.file, "fields": list(self.fields)}


@dataclass(frozen=True)
class HarnessManifest:
    """The table, parsed. A file that is not read is ``None``."""

    programs: tuple[str, ...]
    environment: tuple[str, ...] = ()
    settings: HarnessSettings | None = None
    models_file: HarnessSettings | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "programs": list(self.programs),
            "environment": list(self.environment),
        }
        if self.settings is not None:
            out["settings"] = self.settings.to_dict()
        if self.models_file is not None:
            out["models_file"] = self.models_file.to_dict()
        return out

    def sentences(self) -> list[str]:
        """What a person reads before the yes: the program that is started, with whose rights, and
        what is read and set for it. What the program sends stands in ``sends``."""
        programs = " or ".join(self.programs)
        out = [
            f"starts: the program {programs} on this PC, with your rights: it can do there what "
            "you can do"
        ]
        read = [file for file in (self.settings, self.models_file) if file is not None]
        for file in read:
            out.append(f"reads: {file.path}, only the fields {', '.join(file.fields)}")
        if not read:
            out.append("reads: no settings file of that program")
        if self.environment:
            out.append(f"sets for that program: {', '.join(self.environment)}")
        return out


def _names(table: Mapping[str, Any], key: str, limit: int) -> tuple[str, ...]:
    value = table.get(key, [])
    if (
        not isinstance(value, list)
        or len(value) > limit
        or not all(isinstance(item, str) for item in value)
        or len(set(value)) != len(value)
    ):
        raise _reject(f"{key} must be a list of at most {limit} different names.")
    return tuple(value)


def _unknown(table: Mapping[str, Any], known: frozenset[str], where: str) -> None:
    extra = sorted(set(table) - known)
    if extra:
        raise _reject(f"{where}unknown key {', '.join(extra)}; known: {', '.join(sorted(known))}.")


def _file(rules: Any, table: Mapping[str, Any], name: str) -> HarnessSettings | None:
    if name not in table:
        return None
    value = table[name]
    if not isinstance(value, Mapping):
        raise _reject(f"{name} must be a table with folder, file and fields.")
    _unknown(value, _SETTINGS_KEYS, f"{name}: ")
    fields = value.get("fields")
    fields = tuple(fields) if isinstance(fields, list) else ()
    folder, file = value.get("folder"), value.get("file")
    problems = rules.settings_problems(folder, file, fields, name)
    if problems:
        raise _reject(f"{'; '.join(problems)}.")
    return HarnessSettings(str(folder), str(file), fields)


def parse_harness_table(table: object) -> HarnessManifest:
    """The table as ``tomllib`` read it. ``ConfigError`` when it is missing, holds another key,
    names no program, a variable that a plugin never sets (one of vth, ``PATH``, ...) or a file
    outside the program's own folder."""
    rules: Any = importlib.import_module("vector_trading.services.chat.harness_contract")
    if not isinstance(table, Mapping):
        raise _reject("the table is missing; a harness package names its programs there.")
    _unknown(table, _KEYS, "")
    programs = _names(table, "programs", _PROGRAMS_MAX)
    if not programs or not all(map(rules.is_program_name, programs)):
        raise _reject(f"programs must be 1 to {_PROGRAMS_MAX} plain file names.")
    environment = _names(table, "environment", _ENVIRONMENT_MAX)
    for name in environment:
        why = rules.variable_problem(name)
        if why is not None:
            raise _reject(f"environment: {name[:64]!r} {why}.")
    settings, models_file = _file(rules, table, "settings"), _file(rules, table, "models_file")
    if not rules.same_folder(settings, models_file):
        raise _reject("models_file must be in the folder of settings.")
    return HarnessManifest(programs, environment, settings, models_file)
