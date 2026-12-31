"""``[tool.vth.harness]``: what a chat harness plugin may do on this computer (Spec 41 section 5.4).

The table names the ``programs`` the plugin starts, the ``environment`` variables it sets for them
and the ``settings`` the core reads for it: one file below the program's own folder in the person's
home, and the fields of it. A person reads these before they say yes, so the check refuses a class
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
_KEYS: Final = frozenset({"programs", "environment", "settings"})
_SETTINGS_KEYS: Final = frozenset({"folder", "file", "fields"})
_PROGRAMS_MAX: Final = 8
_ENVIRONMENT_MAX: Final = 16


def _reject(message: str) -> ConfigError:
    return ConfigError(f"{TABLE}: {message}")


@dataclass(frozen=True)
class HarnessSettings:
    """The one settings file of the program that is read: ``~/<folder>/<file>``, and its
    ``fields``."""

    folder: str
    file: str
    fields: tuple[str, ...]

    @property
    def path(self) -> str:
        """The file as a person reads it."""
        return f"~/{self.folder}/{self.file}"


@dataclass(frozen=True)
class HarnessManifest:
    """The table, parsed. ``settings`` is ``None`` when no settings file is read."""

    programs: tuple[str, ...]
    environment: tuple[str, ...] = ()
    settings: HarnessSettings | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "programs": list(self.programs),
            "environment": list(self.environment),
        }
        if self.settings is not None:
            out["settings"] = {
                "folder": self.settings.folder,
                "file": self.settings.file,
                "fields": list(self.settings.fields),
            }
        return out

    def sentences(self) -> list[str]:
        """What a person reads before the yes: the program that is started, with whose rights, and
        what is read and set for it. What the program sends stands in ``sends``."""
        programs = " or ".join(self.programs)
        out = [
            f"starts: the program {programs} on this PC, with your rights: it can do there what "
            "you can do"
        ]
        if self.settings is None:
            out.append("reads: no settings file of that program")
        else:
            fields = ", ".join(self.settings.fields)
            out.append(f"reads: {self.settings.path}, only the fields {fields}")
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


def _settings(rules: Any, value: Any) -> HarnessSettings:
    if not isinstance(value, Mapping):
        raise _reject("settings must be a table with folder, file and fields.")
    _unknown(value, _SETTINGS_KEYS, "settings: ")
    fields = value.get("fields")
    fields = tuple(fields) if isinstance(fields, list) else ()
    folder, file = value.get("folder"), value.get("file")
    problems = rules.settings_problems(folder, file, fields)
    if problems:
        raise _reject(f"{'; '.join(problems)}.")
    return HarnessSettings(str(folder), str(file), fields)


def parse_harness_table(table: object) -> HarnessManifest:
    """The table as ``tomllib`` read it. ``ConfigError`` when it is missing, holds another key,
    names no program, a variable that a plugin never sets (one of vth, ``PATH``, ...) or a settings
    file outside the program's own folder."""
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
    settings = _settings(rules, table["settings"]) if "settings" in table else None
    return HarnessManifest(programs, environment, settings)
