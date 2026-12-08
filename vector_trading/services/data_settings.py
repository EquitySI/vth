"""``data/settings.json``: the memory budget of the data cache and the limits of dataset SQL
(Spec 27 section 12.7). The environment wins over the file, and the file over the defaults."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError

SCHEMA = "vt.data.settings.v1"
FILE_NAME = "settings.json"
LOCK_WAIT_S = 10.0


@dataclass(frozen=True)
class Limit:
    """One setting: its key in the file, its variable, its option and its range."""

    key: str
    variable: str
    option: str
    low: int
    high: int
    default: int

    def check(self, value: int, named: str) -> int:
        if self.low <= value <= self.high:
            return value
        raise self.refusal(f"{named} must be from {self.low} to {self.high}, got {value}.", named)

    def refusal(self, message: str, named: str) -> ConfigError:
        error = ConfigError(message)
        error.details = {"option": named, "min": self.low, "max": self.high}
        return error


LIMITS = (
    Limit("cache_budget_mb", "VT_DATA_CACHE_MB", "--budget-mb", 0, 65536, 500),
    Limit("sql_memory_mb", "VT_SQL_MEMORY_MB", "--sql-memory-mb", 64, 4096, 256),
    Limit("sql_timeout_s", "VT_SQL_TIMEOUT_S", "--sql-timeout-s", 1, 300, 10),
)


@dataclass(frozen=True)
class DataSettings:
    """The values in force and where each came from: ``env``, ``file`` or ``default``."""

    cache_budget_mb: int
    sql_memory_mb: int
    sql_timeout_s: int
    sources: Mapping[str, str]
    #: When the file was last written, or ``None`` without a file.
    updated: str | None = None
    #: Why the file was ignored, or ``None``.
    notice: str | None = None


#: The parsed file by path, with the size and times it was parsed at.
_FILES: dict[Path, tuple[tuple[int, int, int, int], dict[str, Any], str | None]] = {}
_FILES_LOCK = threading.Lock()


def _data_dir(data_dir: Path | None) -> Path:
    if data_dir is not None:
        return data_dir
    from vector_trading.services.settings import load_settings

    return load_settings().data_dir


def _parse(path: Path) -> tuple[dict[str, Any], str | None]:
    """The values of the file, or none of them and why when it cannot be used whole."""
    ignored = f"{path.name} is ignored and the defaults apply"
    try:
        raw = json.loads(path.read_bytes())
    except (OSError, ValueError, RecursionError):
        return {}, f"{ignored}: it does not parse. Write it again with 'vth data cache set'."
    if not isinstance(raw, dict) or raw.get("schema") != SCHEMA:
        return (
            {},
            f"{ignored}: it is not a {SCHEMA} file. Write it again with 'vth data cache set'.",
        )
    values: dict[str, Any] = {}
    for limit in LIMITS:
        if limit.key not in raw:
            continue
        value = raw[limit.key]
        if type(value) is not int or not limit.low <= value <= limit.high:
            return {}, f"{ignored}: {limit.key} must be from {limit.low} to {limit.high}."
        values[limit.key] = value
    if isinstance(raw.get("updated"), str):
        values["updated"] = raw["updated"]
    return values, None


def _file(path: Path) -> tuple[dict[str, Any], str | None]:
    """The parsed file, read again only when its size or times changed."""
    try:
        status = path.stat()
    except OSError:
        return {}, None
    seen = (status.st_size, status.st_mtime_ns, status.st_ctime_ns, status.st_ino)
    with _FILES_LOCK:
        held = _FILES.get(path)
        if held is None or held[0] != seen:
            held = _FILES[path] = (seen, *_parse(path))
        return held[1], held[2]


def _from_env(limit: Limit, env: Mapping[str, str]) -> int | None:
    text = env.get(limit.variable, "").strip()
    if not text:
        return None
    try:
        value = int(text)
    except ValueError:
        message = f"{limit.variable} must be a whole number from {limit.low} to {limit.high}."
        raise limit.refusal(message, limit.variable) from None
    return limit.check(value, limit.variable)


def load(data_dir: Path | None = None, env: Mapping[str, str] | None = None) -> DataSettings:
    """The settings in force for the data folder (by default the one of this process)."""
    env = os.environ if env is None else env
    stored, notice = _file(_data_dir(data_dir) / FILE_NAME)
    values: dict[str, int] = {}
    sources: dict[str, str] = {}
    for limit in LIMITS:
        value = _from_env(limit, env)
        source = "env"
        if value is None:
            value, source = stored.get(limit.key), "file"
        if value is None:
            value, source = limit.default, "default"
        values[limit.key], sources[limit.key] = value, source
    return DataSettings(**values, sources=sources, updated=stored.get("updated"), notice=notice)


def save(changes: Mapping[str, int], data_dir: Path | None = None) -> dict[str, Any]:
    """Write the file with ``changes`` over what it holds, and return what it now holds."""
    from vector_trading import _core
    from vector_trading.services.data import write_text_atomic

    unknown = sorted(set(changes) - {limit.key for limit in LIMITS})
    if unknown:
        raise ConfigError(f"unknown data setting: {', '.join(unknown)}.")
    for limit in LIMITS:
        if limit.key in changes:
            limit.check(changes[limit.key], limit.option)
    folder = _data_dir(data_dir)
    path = folder / FILE_NAME
    (folder / ".lock").mkdir(parents=True, exist_ok=True)
    # a dataset id cannot start with '.', so no dataset's lock has this name
    with _core.FileLock(str(folder / ".lock" / ".settings.lock"), LOCK_WAIT_S):
        stored, _notice = _parse(path) if path.exists() else ({}, None)
        written: dict[str, Any] = {"schema": SCHEMA}
        for limit in LIMITS:
            kept = stored.get(limit.key, limit.default)
            written[limit.key] = changes.get(limit.key, kept)
        written["updated"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        write_text_atomic(path, json.dumps(written, indent=2) + "\n")
    return written
