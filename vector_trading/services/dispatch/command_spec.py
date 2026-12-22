"""The job spec of a bot's registered command that runs on a worker (FINAL-09, Spec 42 section 4.1).

The main builds the spec with :func:`command_spec` from a command it has just verified; the worker
checks it again with :func:`check_command_spec` before it writes one byte. The spec is closed:

``kind`` (``bots command``), ``bot_id``, ``command_id`` (the command's name), ``run_id`` (the
schedule run), ``program`` (a file name the worker looks up on its own ``PATH``), ``args``,
``files`` (each pinned file as ``name``, ``sha256`` and base64 ``content``; at most
:data:`MAX_FILES` of :data:`MAX_FILE_BYTES`), ``env`` (name to value) and ``timeout_s`` (at most
:data:`MAX_TIMEOUT_SECONDS`).

A spec never holds a credential: a command with ``secret_env``, ``secret_out`` or ``cwd`` stays on
the main (:func:`stays_on_main`), and so does one whose declared environment or arguments look like
they carry one. An argument that is the path of a pinned file, alone or after ``=``, travels as
that file's name; the program runs in the folder the files are written to.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import hashlib
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Final

from vector_trading.errors import ConfigError
from vector_trading.services.bots.commands import (
    _REFUSED_PREFIXES,
    ALLOWED_ENV,
    MAX_ARG_CHARS,
    MAX_ARGS,
    MAX_NAMES,
)
from vector_trading.services.bots.errors import CommandChanged
from vector_trading.services.bots.ids import ID_RE
from vector_trading.services.bots.model import _looks_like_secret
from vector_trading.services.bots.schedule_model import _RUN_ID_RE

COMMAND_KIND: Final = "bots command"
MAX_FILES: Final = 16
MAX_FILE_BYTES: Final = 1 << 20
MAX_TIMEOUT_SECONDS: Final = 6 * 3600
MAX_ENV_CHARS: Final = 4096

SPEC_FIELDS: Final = (
    "kind",
    "bot_id",
    "command_id",
    "run_id",
    "program",
    "args",
    "files",
    "env",
    "timeout_s",
)
_FILE_FIELDS: Final = frozenset({"name", "sha256", "content"})
#: A program or file name: no separator, no leading dot or hyphen.
_NAME_RE: Final = re.compile(r"\A[A-Za-z0-9_][A-Za-z0-9_.+-]{0,127}\Z", re.ASCII)
_ENV_NAME_RE: Final = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]{0,63}\Z", re.ASCII)
_SHA_RE: Final = re.compile(r"\A[0-9a-f]{64}\Z", re.ASCII)
_SECRET_NAME_RE: Final = re.compile(
    r"(?i)(key|secret|token|passw|passphrase|credential|private|cookie|session|auth|(\A|_)pin(\Z|_))"
)
#: A login before the host of a URL in a value.
_URL_LOGIN_RE: Final = re.compile(r"://[^/\s@]+@")
#: Names the worker sets itself, whatever a spec says.
_WORKER_NAMES: Final = frozenset(name.upper() for name in ALLOWED_ENV)


def _secret_value(value: str) -> bool:
    return _looks_like_secret(value) or _URL_LOGIN_RE.search(value) is not None


def _refused_env_name(name: str) -> bool:
    """True for a name no spec may set: the worker's own, vth's and the loader's."""
    upper = name.upper()
    return upper in _WORKER_NAMES or upper.startswith(("VT_", *_REFUSED_PREFIXES))


# -- at the main ----------------------------------------------------------------------------------


def stays_on_main(record: Mapping[str, Any]) -> str | None:
    """Why the registered command ``record`` may not run on a worker, or ``None``."""
    name = record["name"]
    if record["secret_env"] or record["secret_out"]:
        return f"command '{name}' uses secrets of the bot; it runs on the main only"
    if record["cwd"] is not None:
        return f"command '{name}' has a working directory of the main; it runs on the main only"
    for env_name in record["env"]:
        if env_name in ALLOWED_ENV:
            continue
        if _refused_env_name(env_name):
            return f"command '{name}' reads {env_name}, which is not sent to a worker"
        if _SECRET_NAME_RE.search(env_name):
            return (
                f"command '{name}' reads {env_name}, which looks like a credential; it runs on "
                "the main only (a secret belongs in secret_env)"
            )
    if any(_secret_value(arg) for arg in record["args"]):
        return f"an argument of command '{name}' looks like a credential; it runs on the main only"
    program = os.path.basename(record["program"])
    if _NAME_RE.match(program) is None:
        return f"the program name '{program}' cannot be sent to a worker"
    names: set[str] = set()
    for item in record["files"][1:]:
        file_name = os.path.basename(item["path"])
        if _NAME_RE.match(file_name) is None:
            return f"the file name '{file_name}' cannot be sent to a worker"
        if file_name.lower() in names:
            return f"two pinned files are named '{file_name}'; a worker needs distinct names"
        with contextlib.suppress(OSError):
            if os.path.getsize(item["path"]) > MAX_FILE_BYTES:
                return f"{item['path']} is over 1 MiB; a worker takes no larger file"
        names.add(file_name.lower())
    return None


def _travels(arg: str, names: Mapping[str, str]) -> str:
    """The argument as the worker gets it: a pinned file's path becomes its name there."""
    if arg in names:
        return names[arg]
    option, separator, value = arg.partition("=")
    if separator and value in names:
        return f"{option}={names[value]}"
    return arg


def _content(record: Mapping[str, Any], item: Mapping[str, str]) -> bytes:
    """The bytes of one pinned file, read once and checked against its pin."""
    path = item["path"]
    try:
        with open(path, "rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        data = None
    if data is not None and len(data) > MAX_FILE_BYTES:
        raise ConfigError(f"{path} is over 1 MiB; a worker takes no larger file")
    if data is None or hashlib.sha256(data).hexdigest() != item["sha256"]:
        raise CommandChanged(
            f"command '{record['name']}': {path} changed since it was registered; check it and "
            "register the command again from a terminal",
            reason="file",
            file=path,
        )
    return data


def command_spec(
    record: Mapping[str, Any], *, bot_id: str, run_id: str, environ: Mapping[str, str]
) -> dict[str, Any]:
    """The spec of the verified command ``record`` for run ``run_id``.

    :class:`CommandChanged` when a pinned file no longer has its hash; ``ConfigError`` when the
    command may not leave the main."""
    why = stays_on_main(record)
    if why is not None:
        raise ConfigError(why)
    env: dict[str, str] = {}
    for name in record["env"]:
        value = environ.get(name)
        if value is None or name in ALLOWED_ENV:  # the worker gives its own of these
            continue
        if _secret_value(value):
            raise ConfigError(
                f"the value of {name} looks like a credential; the command runs on the main only"
            )
        env[name] = value
    pinned = record["files"][1:]
    names = {item["path"]: os.path.basename(item["path"]) for item in pinned}
    spec = {
        "kind": COMMAND_KIND,
        "bot_id": bot_id,
        "command_id": record["name"],
        "run_id": run_id,
        "program": os.path.basename(record["program"]),
        "args": [_travels(arg, names) for arg in record["args"]],
        "files": [
            {
                "name": names[item["path"]],
                "sha256": item["sha256"],
                "content": base64.b64encode(_content(record, item)).decode("ascii"),
            }
            for item in pinned
        ],
        "env": env,
        "timeout_s": int(record["timeout_seconds"]),
    }
    check_command_spec(spec)
    return spec


# -- at the worker --------------------------------------------------------------------------------


def _text(value: Any, limit: int) -> bool:
    return isinstance(value, str) and len(value) <= limit and "\x00" not in value


def _check_files(files: Any) -> list[dict[str, str]]:
    if not isinstance(files, list) or len(files) > MAX_FILES:
        raise ConfigError(f"files is a list of at most {MAX_FILES} files")
    seen: set[str] = set()
    checked: list[dict[str, str]] = []
    for item in files:
        if not isinstance(item, dict) or set(item) != _FILE_FIELDS:
            raise ConfigError("a file is a name, a sha256 and a content")
        name, sha, content = item["name"], item["sha256"], item["content"]
        if not isinstance(name, str) or _NAME_RE.match(name) is None:
            raise ConfigError(f"{name!r} is not a file name")
        if name.lower() in seen:
            raise ConfigError(f"file '{name}' is given twice")
        if not isinstance(sha, str) or _SHA_RE.match(sha) is None:
            raise ConfigError(f"the sha256 of file '{name}' is not 64 hex digits")
        if not isinstance(content, str) or len(content) > (MAX_FILE_BYTES + 2) // 3 * 4:
            raise ConfigError(f"file '{name}' is over 1 MiB")
        try:
            data = base64.b64decode(content, validate=True)
        except (binascii.Error, ValueError):
            raise ConfigError(f"the content of file '{name}' is not base64") from None
        if len(data) > MAX_FILE_BYTES:
            raise ConfigError(f"file '{name}' is over 1 MiB")
        if hashlib.sha256(data).hexdigest() != sha:
            raise ConfigError(f"file '{name}' does not match its sha256")
        seen.add(name.lower())
        checked.append({"name": name, "sha256": sha, "content": content})
    return checked


def _check_env(env: Any) -> dict[str, str]:
    if not isinstance(env, dict) or len(env) > MAX_NAMES:
        raise ConfigError(f"env is a map of at most {MAX_NAMES} names")
    for name, value in env.items():
        if not isinstance(name, str) or _ENV_NAME_RE.match(name) is None:
            raise ConfigError(f"{name!r} is not an environment name")
        if _refused_env_name(name) or _SECRET_NAME_RE.search(name):
            raise ConfigError(f"a job may not set the environment name '{name}'")
        if not _text(value, MAX_ENV_CHARS) or _secret_value(value):
            raise ConfigError(f"the value of '{name}' is not text a job may carry")
    return dict(env)


def check_command_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    """The worker's own check of a command's spec; returns the clean spec or raises."""
    unknown = sorted(str(key) for key in set(spec) - set(SPEC_FIELDS))
    missing = [key for key in SPEC_FIELDS if key not in spec]
    if unknown or missing or spec["kind"] != COMMAND_KIND:
        raise ConfigError(f"the job of a command holds exactly: {', '.join(SPEC_FIELDS)}")
    for key in ("bot_id", "command_id"):
        if not isinstance(spec[key], str) or ID_RE.match(spec[key]) is None:
            raise ConfigError(f"{key} is not an id")
    run_id = spec["run_id"]
    if not isinstance(run_id, str) or _RUN_ID_RE.match(run_id) is None:
        raise ConfigError("run_id is not the id of a schedule run")
    program = spec["program"]
    if not isinstance(program, str) or _NAME_RE.match(program) is None:
        raise ConfigError("program is a file name the worker finds on its PATH, not a path")
    args = spec["args"]
    if (
        not isinstance(args, list)
        or len(args) > MAX_ARGS
        or not all(_text(a, MAX_ARG_CHARS) for a in args)
    ):
        raise ConfigError(f"args is a list of at most {MAX_ARGS} texts")
    if any(_secret_value(a) for a in args):
        raise ConfigError("an argument looks like a credential")
    timeout = spec["timeout_s"]
    if (
        not isinstance(timeout, int)
        or isinstance(timeout, bool)
        or not 1 <= timeout <= MAX_TIMEOUT_SECONDS
    ):
        raise ConfigError(f"timeout_s is 1 to {MAX_TIMEOUT_SECONDS} seconds")
    return {
        "kind": COMMAND_KIND,
        "bot_id": spec["bot_id"],
        "command_id": spec["command_id"],
        "run_id": run_id,
        "program": program,
        "args": list(args),
        "files": _check_files(spec["files"]),
        "env": _check_env(spec["env"]),
        "timeout_s": timeout,
        "datasets": [],
        "plugins": [],
    }


def write_files(spec: Mapping[str, Any], folder: Path) -> None:
    """Write the files of a checked spec into the new private directory ``folder``."""
    folder.mkdir(mode=0o700)
    for item in spec["files"]:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        with os.fdopen(os.open(folder / item["name"], flags, 0o600), "wb") as handle:
            handle.write(base64.b64decode(item["content"]))


__all__ = [
    "COMMAND_KIND",
    "MAX_FILES",
    "MAX_FILE_BYTES",
    "MAX_TIMEOUT_SECONDS",
    "SPEC_FIELDS",
    "check_command_spec",
    "command_spec",
    "stays_on_main",
    "write_files",
]
