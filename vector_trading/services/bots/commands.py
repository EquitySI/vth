"""The command registry of a bot: programs a command schedule runs, pinned by hash (Spec 32
section 7.8).

A command is registered once per bot from the person's own terminal (the rule for every setting
that picks a program vth runs). Its record names an absolute program, its arguments, a working
directory, a timeout, the environment names it may read and the secret names it reads or stores.
Registering hashes the program and every pinned file and then the whole definition into ``pin``.
Before every run :meth:`CommandRegistry.verify` hashes them again: any difference is
:class:`CommandChanged` and nothing runs until the person registers the command again.

The registry is ``<home>/bots/.schedules/commands/<bot_id>.json``, outside the bot directory, so
nothing a bot's agent may write can change what runs.
"""

from __future__ import annotations

import builtins
import contextlib
import copy
import hashlib
import json
import os
import re
import shutil
import stat
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.errors import (
    BotForbidden,
    BotNotFound,
    CommandChanged,
    CommandInUse,
    CommandInvalid,
    CommandNotFound,
)
from vector_trading.services.bots.ids import ID_RE, check_bot_id
from vector_trading.services.bots.model import _looks_like_secret
from vector_trading.services.bots.paths import bots_root, commands_file, schedule_file
from vector_trading.services.bots.secrets import check_secret_name

#: The schema of ``commands/<bot_id>.json``.
SCHEMA: Final = "vt.bot.commands.v1"

MAX_COMMANDS_PER_BOT: Final = 20
MAX_ARGS: Final = 64
MAX_ARG_CHARS: Final = 4_096
MAX_PINNED_FILES: Final = 16
MAX_NAMES: Final = 16
MAX_FILE_BYTES: Final = 1024 * 1024
MIN_TIMEOUT_SECONDS: Final = 1
MAX_TIMEOUT_SECONDS: Final = 14_400
DEFAULT_TIMEOUT_SECONDS: Final = 300

#: Environment names a command always gets from the vth process when they are set.
ALLOWED_ENV: Final = (
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "TMPDIR",
    "TEMP",
    "TMP",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
)
#: Names the runner itself sets for a command run.
RUNNER_ENV: Final = ("VT_BOT_ID", "VT_RUN_ID", "VT_SECRET_OUT")
#: Names no command may declare: keys of vth and loader hooks.
_REFUSED_ENV: Final = ("VT_CONNECTORS_KEY", "VT_BOT_SECRETS_KEY", *RUNNER_ENV)
_REFUSED_PREFIXES: Final = ("LD_", "DYLD_")
_ENV_NAME_RE: Final = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]{0,63}\Z", re.ASCII)

COMMAND_FIELDS: Final = (
    "name",
    "program",
    "args",
    "cwd",
    "files",
    "timeout_seconds",
    "env",
    "secret_env",
    "secret_out",
    "pin",
    "registered_at",
    "registered_by",
)
_PINNED_FIELDS: Final = COMMAND_FIELDS[:9]
_TIMESTAMP_RE: Final = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", re.ASCII)
_HEX64_RE: Final = re.compile(r"\A[0-9a-f]{64}\Z", re.ASCII)


def _invalid(message: str, reason: str, **extra: str) -> CommandInvalid:
    return CommandInvalid(message, None, reason=reason, **extra)


def check_command_name(value: Any) -> str:
    """Validate a command name: 2 to 32 lower-case letters, digits and single hyphens."""
    if not isinstance(value, str) or ID_RE.match(value) is None:
        raise _invalid(
            f"invalid command name {value!r}: use 2 to 32 lower-case letters, digits and "
            "single hyphens",
            "name",
        )
    return value


def _check_args(values: Any) -> list[str]:
    if isinstance(values, str) or not isinstance(values, Sequence):
        raise _invalid("the arguments must be a list of text values", "args")
    if len(values) > MAX_ARGS:
        raise _invalid(f"a command takes at most {MAX_ARGS} arguments", "args")
    checked: list[str] = []
    for value in values:
        if not isinstance(value, str) or len(value) > MAX_ARG_CHARS or "\x00" in value:
            raise _invalid(
                f"an argument must be text of at most {MAX_ARG_CHARS} characters without NUL",
                "args",
            )
        if _looks_like_secret(value):
            raise _invalid(
                "an argument looks like a secret; store it with the bot's secrets and name it "
                "in secret_env",
                "secret",
            )
        checked.append(value)
    return checked


def _check_env_names(values: Any, field: str) -> list[str]:
    if isinstance(values, str) or not isinstance(values, Sequence):
        raise _invalid(f"{field} must be a list of names", field)
    if len(values) > MAX_NAMES:
        raise _invalid(f"{field} holds at most {MAX_NAMES} names", field)
    checked: list[str] = []
    for value in values:
        if field == "env":
            if not isinstance(value, str) or _ENV_NAME_RE.match(value) is None:
                raise _invalid(f"invalid environment name {value!r}", field)
        else:
            check_secret_name(value, field=field)
        if value in _REFUSED_ENV or value.startswith(_REFUSED_PREFIXES):
            raise _invalid(f"the environment name '{value}' cannot be declared", field)
        if value in checked:
            raise _invalid(f"{field} repeats '{value}'", field)
        checked.append(value)
    return sorted(checked)


def _check_timeout(value: Any) -> int:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not MIN_TIMEOUT_SECONDS <= value <= MAX_TIMEOUT_SECONDS
    ):
        raise _invalid(
            f"the timeout must be {MIN_TIMEOUT_SECONDS} to {MAX_TIMEOUT_SECONDS} seconds",
            "timeout",
        )
    return value


def _absolute(value: Any, field: str) -> str:
    if not isinstance(value, str) or value == "" or "\x00" in value:
        raise _invalid(f"{field} must be a path", field)
    if not os.path.isabs(value):
        raise _invalid(f"{field} must be an absolute path: {value}", field)
    return os.path.normpath(value)


def file_sha256(path: str) -> str | None:
    """The SHA-256 of a regular file (links followed), or ``None`` when it is not one."""
    try:
        info = os.stat(path)
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    digest = hashlib.sha256()
    try:
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def pin_of(record: Mapping[str, Any]) -> str:
    """The pin of a definition: SHA-256 of its pinned fields, file hashes included."""
    payload = {key: record[key] for key in _PINNED_FIELDS}
    text = json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def resolve_program(program: str, path: str | None = None) -> str:
    """An absolute program path: kept as given when absolute, else found on ``path``."""
    if not isinstance(program, str) or program == "" or "\x00" in program:
        raise _invalid("the program must be a path or a name", "program")
    if os.path.isabs(program):
        return os.path.normpath(program)
    if os.sep in program or (os.altsep is not None and os.altsep in program):
        raise _invalid(f"the program must be absolute or a bare name: {program}", "program")
    found = shutil.which(program, path=path)
    if found is None:
        raise _invalid(f"program '{program}' was not found on PATH", "program")
    return os.path.abspath(found)


def _check_record(value: Any) -> dict[str, Any]:
    """Validate one stored command record (closed, all keys present)."""
    if not isinstance(value, dict):
        raise _invalid("a command must be an object", "file")
    unknown = sorted(set(value) - set(COMMAND_FIELDS))
    missing = [key for key in COMMAND_FIELDS if key not in value]
    if unknown or missing:
        field = (unknown or missing)[0]
        raise _invalid(f"field '{field}': unknown or missing", "file", field=field)
    files = value["files"]
    if not isinstance(files, list) or not files or len(files) > MAX_PINNED_FILES + 1:
        raise _invalid("field 'files': must list the pinned files", "file", field="files")
    for item in files:
        if (
            not isinstance(item, dict)
            or set(item) != {"path", "sha256"}
            or not isinstance(item["sha256"], str)
            or _HEX64_RE.match(item["sha256"]) is None
        ):
            raise _invalid("field 'files': each file is a path and a sha256", "file")
        _absolute(item["path"], "files")
    program = _absolute(value["program"], "program")
    if files[0]["path"] != program:
        raise _invalid("field 'files': the program is the first pinned file", "file")
    cwd = value["cwd"]
    record = {
        "name": check_command_name(value["name"]),
        "program": program,
        "args": _check_args(value["args"]),
        "cwd": None if cwd is None else _absolute(cwd, "cwd"),
        "files": [{"path": item["path"], "sha256": item["sha256"]} for item in files],
        "timeout_seconds": _check_timeout(value["timeout_seconds"]),
        "env": _check_env_names(value["env"], "env"),
        "secret_env": _check_env_names(value["secret_env"], "secret_env"),
        "secret_out": _check_env_names(value["secret_out"], "secret_out"),
        "pin": value["pin"],
        "registered_at": value["registered_at"],
        "registered_by": value["registered_by"],
    }
    if not isinstance(record["pin"], str) or _HEX64_RE.match(record["pin"]) is None:
        raise _invalid("field 'pin': must be a sha256", "file", field="pin")
    stamp = record["registered_at"]
    if not isinstance(stamp, str) or _TIMESTAMP_RE.match(stamp) is None:
        raise _invalid("field 'registered_at': must be a UTC time", "file")
    if record["registered_by"] != "user":
        raise _invalid("field 'registered_by': must be 'user'", "file")
    return record


def load_commands_file(raw: bytes, *, bot_id: str) -> list[dict[str, Any]]:
    """Parse and validate the command registry of one bot."""
    if len(raw) > MAX_FILE_BYTES:
        raise _invalid(f"the commands file is larger than {MAX_FILE_BYTES} bytes", "file")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _invalid(f"the commands file is not valid JSON: {exc}", "file") from None
    if not isinstance(payload, dict):
        raise _invalid("the commands file must hold an object", "file")
    if payload.get("schema") != SCHEMA:
        raise _invalid(
            f"the commands file has schema {payload.get('schema')!r}; expected {SCHEMA!r}",
            "version",
        )
    if set(payload) != {"schema", "bot_id", "commands"} or payload["bot_id"] != bot_id:
        raise _invalid(f"the commands file is not the registry of bot '{bot_id}'", "file")
    commands = payload["commands"]
    if not isinstance(commands, list) or len(commands) > MAX_COMMANDS_PER_BOT:
        raise _invalid(f"the commands file must list at most {MAX_COMMANDS_PER_BOT}", "file")
    checked = [_check_record(item) for item in commands]
    names = [item["name"] for item in checked]
    if len(set(names)) != len(names):
        raise _invalid("the commands file repeats a name", "file")
    return checked


def dump_commands_file(bot_id: str, commands: Sequence[Mapping[str, Any]]) -> bytes:
    """Serialise one registry with the key order of :data:`COMMAND_FIELDS`."""
    payload = {
        "schema": SCHEMA,
        "bot_id": bot_id,
        "commands": [{key: item[key] for key in COMMAND_FIELDS} for item in commands],
    }
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def command_info(record: Mapping[str, Any]) -> dict[str, Any]:
    """A command as clients show it: the record without the file hashes."""
    shown = {key: copy.deepcopy(record[key]) for key in COMMAND_FIELDS}
    shown["files"] = [item["path"] for item in record["files"]]
    return shown


class CommandRegistry:
    """The registered commands of every bot of one home."""

    def __init__(
        self,
        home: Path,
        clock: Callable[[], datetime],
        *,
        actor: str = "user",
        origin: str = "local",
    ) -> None:
        self.home = Path(home)
        self.root = bots_root(self.home)
        self._clock = clock
        self.actor = actor
        self.origin = origin
        self.audit = BotAudit(self.root, clock)

    def _require_bot(self, bot_id: str) -> None:
        check_bot_id(bot_id, creating=False)
        directory = self.root / bot_id
        if not directory.is_dir() or not (directory / "bot.json").is_file():
            raise BotNotFound(f"bot '{bot_id}' not found")

    def _read(self, bot_id: str) -> builtins.list[dict[str, Any]]:
        path = commands_file(self.root, bot_id)
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return []
        except OSError as exc:
            raise _invalid(f"the commands of bot '{bot_id}' cannot be read", "file") from exc
        return load_commands_file(raw, bot_id=bot_id)

    def _write(self, bot_id: str, commands: Sequence[Mapping[str, Any]]) -> None:
        path = commands_file(self.root, bot_id)
        for directory in (path.parent.parent, path.parent):
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            if os.name == "posix":
                with contextlib.suppress(OSError):
                    directory.chmod(0o700)
        atomic_write(path, dump_commands_file(bot_id, commands))

    def _audit(self, command: str, bot_id: str) -> None:
        self.audit.write(
            kind="mutation",
            actor=self.actor,
            origin=self.origin,
            command=command,
            target=bot_id,
            ok=True,
            code=None,
            exit=None,
            duration_ms=0,
        )

    def _schedules_using(self, bot_id: str, name: str) -> builtins.list[str]:
        path = schedule_file(self.root, bot_id)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        schedules = payload.get("schedules") if isinstance(payload, dict) else None
        if not isinstance(schedules, list):
            return []
        return sorted(
            str(item.get("id"))
            for item in schedules
            if isinstance(item, dict)
            and item.get("kind") == "command"
            and item.get("command") == name
        )

    # -- reads ---------------------------------------------------------------------------------

    def list(self, bot_id: str) -> builtins.list[dict[str, Any]]:
        """The registered commands of one bot, sorted by name."""
        self._require_bot(bot_id)
        return sorted(self._read(bot_id), key=lambda item: item["name"])

    def get(self, bot_id: str, name: str) -> dict[str, Any]:
        """One command record, or :class:`CommandNotFound`."""
        check_command_name(name)
        self._require_bot(bot_id)
        for record in self._read(bot_id):
            if record["name"] == name:
                return copy.deepcopy(record)
        raise CommandNotFound(name, bot_id)

    def verify(self, bot_id: str, name: str) -> dict[str, Any]:
        """The record when every pinned file and the definition still match its pin.

        A changed or missing file, or a definition edited by hand, raises :class:`CommandChanged`
        naming what changed.
        """
        record = self.get(bot_id, name)
        for item in record["files"]:
            current = file_sha256(item["path"])
            if current != item["sha256"]:
                state = "is missing" if current is None else "changed"
                raise CommandChanged(
                    f"command '{name}' of bot '{bot_id}': {item['path']} {state} since it was "
                    "registered; check it and register the command again from a terminal",
                    reason="file",
                    file=item["path"],
                )
        if pin_of(record) != record["pin"]:
            raise CommandChanged(
                f"command '{name}' of bot '{bot_id}' was changed outside vth; register it again "
                "from a terminal",
                reason="definition",
            )
        return record

    # -- mutations -----------------------------------------------------------------------------

    def register(
        self,
        bot_id: str,
        name: str,
        *,
        program: str,
        args: Sequence[str] = (),
        cwd: str | None = None,
        files: Sequence[str] = (),
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        env: Sequence[str] = (),
        secret_env: Sequence[str] = (),
        secret_out: Sequence[str] = (),
        replace: bool = False,
        search_path: str | None = None,
    ) -> dict[str, Any]:
        """Register (or with ``replace`` re-register and so re-pin) one command of a bot.

        Only the person registers a command: an actor other than ``user`` is refused with
        ``BOT_FORBIDDEN``. The caller checks that the person typed it on a terminal.
        """
        if self.actor != "user":
            raise BotForbidden(
                "only the person registers a command, from a terminal", reason="actor"
            )
        self._require_bot(bot_id)
        record: dict[str, Any] = {
            "name": check_command_name(name),
            "program": resolve_program(program, search_path),
            "args": _check_args(args),
            "cwd": None if cwd is None else _absolute(cwd, "cwd"),
            "timeout_seconds": _check_timeout(timeout_seconds),
            "env": _check_env_names(env, "env"),
            "secret_env": _check_env_names(secret_env, "secret_env"),
            "secret_out": _check_env_names(secret_out, "secret_out"),
        }
        overlap = sorted(set(record["env"]) & set(record["secret_env"]))
        if overlap:
            raise _invalid(f"'{overlap[0]}' is both in env and in secret_env", "secret_env")
        shadowed = sorted(set(record["secret_env"]) & set(ALLOWED_ENV))
        if shadowed:
            raise _invalid(f"secret_env cannot replace '{shadowed[0]}'", "secret_env")
        if record["cwd"] is not None and not os.path.isdir(record["cwd"]):
            raise _invalid(f"the working directory {record['cwd']} does not exist", "cwd")
        if isinstance(files, str) or len(files) > MAX_PINNED_FILES:
            raise _invalid(f"pin at most {MAX_PINNED_FILES} files", "files")
        paths = [record["program"]]
        for path in files:
            checked = _absolute(path, "files")
            if checked not in paths:
                paths.append(checked)
        pinned: builtins.list[dict[str, str]] = []
        for path in paths:
            digest = file_sha256(path)
            if digest is None:
                raise _invalid(f"{path} is not a readable regular file", "files", file=path)
            pinned.append({"path": path, "sha256": digest})
        if os.name == "posix" and not os.access(record["program"], os.X_OK):
            raise _invalid(f"{record['program']} is not executable", "program")
        record["files"] = pinned
        record["pin"] = pin_of(record)
        record["registered_at"] = self._clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        record["registered_by"] = "user"
        record = {key: record[key] for key in COMMAND_FIELDS}
        with bots_lock(self.root):
            self._require_bot(bot_id)
            commands = self._read(bot_id)
            index = next((i for i, item in enumerate(commands) if item["name"] == name), None)
            if index is not None and not replace:
                raise _invalid(
                    f"command '{name}' of bot '{bot_id}' is already registered; replace it to "
                    "pin it again",
                    "exists",
                )
            if index is None:
                if len(commands) >= MAX_COMMANDS_PER_BOT:
                    raise _invalid(
                        f"bot '{bot_id}' already has {MAX_COMMANDS_PER_BOT} commands", "limit"
                    )
                commands.append(record)
            else:
                commands[index] = record
            self._write(bot_id, commands)
            self._audit("bots commands add", bot_id)
        return copy.deepcopy(record)

    def remove(self, bot_id: str, name: str) -> dict[str, Any]:
        """Remove a command no schedule of the bot runs; else :class:`CommandInUse`."""
        check_command_name(name)
        self._require_bot(bot_id)
        with bots_lock(self.root):
            commands = self._read(bot_id)
            kept = [item for item in commands if item["name"] != name]
            if len(kept) == len(commands):
                raise CommandNotFound(name, bot_id)
            users = self._schedules_using(bot_id, name)
            if users:
                raise CommandInUse(
                    f"command '{name}' of bot '{bot_id}' is run by schedule '{users[0]}'; "
                    "delete or change that schedule first",
                    schedule=users[0],
                )
            self._write(bot_id, kept)
            self._audit("bots commands remove", bot_id)
        return {"bot_id": bot_id, "name": name, "removed": True}


__all__ = [
    "ALLOWED_ENV",
    "COMMAND_FIELDS",
    "DEFAULT_TIMEOUT_SECONDS",
    "MAX_COMMANDS_PER_BOT",
    "MAX_TIMEOUT_SECONDS",
    "RUNNER_ENV",
    "SCHEMA",
    "CommandRegistry",
    "check_command_name",
    "command_info",
    "dump_commands_file",
    "file_sha256",
    "load_commands_file",
    "pin_of",
    "resolve_program",
]
