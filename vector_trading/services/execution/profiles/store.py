"""The versions of the execution profiles on this computer (Spec 44 section 6).

``<home>/execution-profiles/<owner>/<name>/<version>.yaml`` is the file, byte for byte, and
``<version>.json`` beside it the record: where it came from, its commit, its SHA-256 and the time.
**A stored version never changes.** ``publish`` writes the file first and then the record, each in
one step: a version is stored when it has a record, so a crash leaves the old state or the new one.
The same version with the same content changes nothing, with other content it is refused. ``load``
compares the hash and reads the file again each time, so a file that was changed is refused with
``EXEC_PROFILE_INVALID`` and nothing takes its place; ``listing`` names it with its problem.

An own profile has the owner ``local``, which no plugin can have. The owner, the name and the
version are checked before they become a path, and no link below the folder is followed. Changes of
two processes wait for each other at one lock file.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal, TypeVar, cast

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import version_key
from vector_trading.extensions.release import VERSION
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.execution.profiles.model import ExecutionProfile
from vector_trading.services.execution.profiles.read import MAX_BYTES, read_profile, refusal
from vector_trading.services.settings import Settings, load_settings

__all__ = [
    "FOLDER",
    "LOCAL",
    "RECORD_SCHEMA",
    "Stored",
    "Use",
    "current",
    "discard",
    "exact_text",
    "find",
    "in_home",
    "listing",
    "load",
    "names",
    "newest",
    "owners_of",
    "pinned",
    "plugins",
    "publish",
    "root",
    "set_pin",
    "split",
    "stored",
    "text_of",
    "uses",
    "versions",
    "within",
]

FOLDER: Final = "execution-profiles"
#: The owner of the profiles a person saved here.
LOCAL: Final = "local"
RECORD_SCHEMA: Final = "vt.exec.profile.record.v1"
PIN_SCHEMA: Final = "vt.exec.profile.pin.v1"
_PIN: Final = "pin.json"
_RECORD_BYTES: Final = 20_000
_LOCK_SECONDS: Final = 10.0
_HASH = re.compile(r"[0-9a-f]{64}")
#: Each byte as it is, no link followed, no wait at a pipe; not every system has each of them.
_PLAIN: Final = sum(getattr(os, flag, 0) for flag in ("O_NOFOLLOW", "O_NONBLOCK", "O_BINARY"))

_HOME: ContextVar[Path | None] = ContextVar("vth_execution_profiles", default=None)


@contextlib.contextmanager
def within(settings: Settings | None) -> Iterator[None]:
    """While it runs, the home of ``settings`` is the one whose profiles are read: for a look at
    everything that is installed, which gets no settings."""
    if settings is None:
        yield
        return
    token = _HOME.set(settings.home)
    try:
        yield
    finally:
        _HOME.reset(token)


_F = TypeVar("_F", bound=Callable[..., Any])


def in_home(work: _F) -> _F:
    """``work`` runs ``within`` its keyword argument ``settings``."""

    @functools.wraps(work)
    def run(*args: Any, **kwargs: Any) -> Any:
        with within(kwargs.get("settings")):
            return work(*args, **kwargs)

    return cast(_F, run)


def root(settings: Settings | None = None) -> Path:
    """The folder of the profiles, of ``settings`` or of the home in use."""
    home = settings.home if settings is not None else _HOME.get() or load_settings().home
    return home / FOLDER


@dataclass(frozen=True)
class Stored:
    """One stored version by its record. ``source`` is ``{"kind": "file"}`` for an own profile,
    else where the plugin came from; ``commit`` is ``None`` without one."""

    owner: str
    name: str
    version: str
    sha256: str
    source: Mapping[str, Any]
    commit: str | None
    stored_at: str
    folder: Path

    @property
    def id(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def path(self) -> Path:
        return self.folder / f"{self.version}.yaml"


# ---------------------------------------------------------------------- names


def _owner(owner: str) -> str:
    return owner if owner == LOCAL else ids.check_owner(owner, maintainer=True)


def _place(base: Path, owner: str, name: str) -> Path:
    """The folder of a profile below ``base``, for checked names only."""
    return base / _owner(owner) / ids.check_js_name(name)


def _version(version: str) -> str:
    if not isinstance(version, str) or VERSION.fullmatch(version) is None:
        raise ConfigError(f"version {str(version)[:40]!r} must look like 1.0.0 or 1.0.0-rc.1")
    return version


def split(text: str) -> tuple[str | None, str, str | None]:
    """``(owner, name, version)`` of ``[<owner>/]<name>[@<version>]`` as a person writes it."""
    head, at, version = text.partition("@")
    owner, slash, name = head.rpartition("/")
    if at:
        _version(version)
    return (_owner(owner) if slash else None), ids.check_js_name(name), version if at else None


def names(settings: Settings) -> list[tuple[str, str]]:
    """``(owner, name)`` of every profile with a stored version, sorted."""
    return _profiles(root(settings))


def owners_of(settings: Settings, name: str) -> list[str]:
    """The owners of the stored profiles that are called ``name``, sorted."""
    return [who for who, what in names(settings) if what == name]


def find(settings: Settings, text: str) -> tuple[str, str, str | None]:
    """``split``, with the owner of the one stored profile that has the name when ``text`` names
    none. ``ConfigError`` when nothing or more than one profile has it."""
    owner, name, version = split(text)
    owners = owners_of(settings, name)
    if owner is None:
        if len(owners) > 1:
            named = " or ".join(f"{who}/{name}" for who in owners)
            raise ConfigError(f"more than one execution profile is called {name}: write {named}")
        owner = owners[0] if owners else None
    if owner is None or owner not in owners:
        shown = name if owner is None else f"{owner}/{name}"
        raise ConfigError(
            f"no execution profile {shown} is on this computer; see: vth exec profiles list"
        )
    return owner, name, version


# ---------------------------------------------------------------------- reading


def _bytes(path: Path, limit: int) -> bytes | None:
    """The bytes of a plain file, at most ``limit`` + 1 of them; ``None`` when there is none. A
    link is not followed."""
    try:
        fd = os.open(path, os.O_RDONLY | _PLAIN)
    except OSError:
        return None
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        return None
    with os.fdopen(fd, "rb") as file:
        return file.read(limit + 1)


def exact_text(data: bytes, filename: str) -> str:
    """The text whose bytes are ``data``: nothing is replaced, what is not UTF-8 is refused."""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ConfigError(f"{filename} is not UTF-8 text") from None


def _object(path: Path) -> dict[str, Any] | None:
    data = _bytes(path, _RECORD_BYTES)
    try:
        found = json.loads(data) if data is not None else None
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


def _record(folder: Path, owner: str, name: str, version: str) -> Stored | None:
    """The record of a version. ``None`` when there is none; one that cannot be read has no hash,
    so no file fits it."""
    path = folder / f"{version}.json"
    if not os.path.lexists(path):
        return None
    found = _object(path) or {}
    source, commit = found.get("source"), found.get("commit")
    good = (
        found.get("schema") == RECORD_SCHEMA
        and (found.get("id"), found.get("version")) == (f"{owner}/{name}", version)
        and isinstance(found.get("sha256"), str)
        and _HASH.fullmatch(found["sha256"]) is not None
        and isinstance(source, dict)
        and (commit is None or isinstance(commit, str))
        and isinstance(found.get("stored_at"), str)
    )
    if not good:
        return Stored(owner, name, version, "", {}, None, "", folder)
    return Stored(
        owner, name, version, found["sha256"], source or {}, commit, found["stored_at"], folder
    )


def _names(folder: Path) -> list[str]:
    """The names in a folder that is no link, sorted."""
    if folder.is_symlink() or not folder.is_dir():
        return []
    try:
        return sorted(os.listdir(folder))
    except OSError:
        return []


def _profiles(base: Path) -> list[tuple[str, str]]:
    """``(owner, name)`` of every profile with a stored version, sorted."""
    found = []
    for owner in _names(base):
        for name in _names(base / owner):
            with contextlib.suppress(ConfigError):
                if _versions(_place(base, owner, name)):
                    found.append((owner, name))
    return found


def plugins(settings: Settings | None) -> list[str]:
    """The ids ``<owner>/<name>`` of the profiles that a plugin brought, sorted."""
    return [f"{owner}/{name}" for owner, name in _profiles(root(settings)) if owner != LOCAL]


def _versions(folder: Path) -> list[str]:
    """The versions with a record in ``folder``, the newest first; none below a link."""
    if folder.parent.is_symlink():
        return []
    found = [name.removesuffix(".json") for name in _names(folder) if name.endswith(".json")]
    good = [version for version in found if VERSION.fullmatch(version)]
    return sorted(good, key=lambda version: (version_key(version), version), reverse=True)


def versions(settings: Settings | None, owner: str, name: str) -> list[str]:
    """The stored versions of a profile, the newest first; a changed one is among them."""
    return _versions(_place(root(settings), owner, name))


def newest(found: list[str]) -> str | None:
    """The highest version that is no pre-release, else the highest one."""
    return next((version for version in found if "-" not in version), found[0] if found else None)


def current(settings: Settings | None, owner: str, name: str) -> str | None:
    """The version that is meant when none is named: the one a plugin is pinned at, else the
    highest that is stored (``newest``). An order never asks this: it names its version."""
    held = versions(settings, owner, name)
    return pinned(settings, owner, name) or newest(held)


def stored(settings: Settings | None, owner: str, name: str, version: str) -> Stored | None:
    """The record of one version, or ``None``. It says nothing about the file: ``load`` does."""
    if version not in versions(settings, owner, name):
        return None
    return _record(_place(root(settings), owner, name), owner, name, version)


def load(
    settings: Settings | None, owner: str, name: str, version: str
) -> tuple[Stored, ExecutionProfile]:
    """The stored version for use: its record and the profile, read from the file again. A file
    that was changed after it was stored is refused, and no other version takes its place."""
    record = stored(settings, owner, name, version)
    if record is None:
        raise ConfigError(
            f"version {version} of the execution profile {owner}/{name} is not on this computer; "
            "see: vth exec profiles list"
        )
    return record, _checked(record)


def text_of(record: Stored) -> str:
    """The text of a stored version, byte for byte what its hash says."""
    return exact_text(_data(record), record.path.name)


def _data(record: Stored) -> bytes:
    where = f"{record.id}@{record.version}"
    data = _bytes(record.path, MAX_BYTES)
    if data is None:
        raise refusal("file", f"the stored file of {where} is missing", _AGAIN)
    if hashlib.sha256(data).hexdigest() != record.sha256:
        raise refusal("file", f"{where} was changed after it was stored", _AGAIN)
    return data


def _checked(record: Stored) -> ExecutionProfile:
    profile = read_profile(_data(record))
    if (profile.id, profile.version) != (record.name, record.version):
        where = f"{record.id}@{record.version}"
        raise refusal("file", f"{where} holds {profile.id} {profile.version}", _AGAIN)
    return profile


_AGAIN: Final = "the file as it was stored; remove this version and store it again"


def listing(settings: Settings) -> list[tuple[Stored, ExecutionProfile | None, str | None]]:
    """Every stored version, sorted by id, the newest first: the record, and the profile or the
    problem of a file that cannot be used."""
    out: list[tuple[Stored, ExecutionProfile | None, str | None]] = []
    base = root(settings)
    for owner, name in _profiles(base):
        folder = _place(base, owner, name)
        for version in _versions(folder):
            record = _record(folder, owner, name, version)
            if record is None:  # it was removed while this ran
                continue
            try:
                out.append((record, _checked(record), None))
            except ConfigError as exc:
                out.append((record, None, str(exc)))
    return out


# ---------------------------------------------------------------------- changing


@contextlib.contextmanager
def _locked(base: Path) -> Iterator[None]:
    base.mkdir(parents=True, exist_ok=True)
    lock = FileLock(base / ".lock")
    until = time.monotonic() + _LOCK_SECONDS
    while not lock.try_acquire():
        if time.monotonic() >= until:
            raise ConfigError("another vth process is changing execution profiles; try again")
        time.sleep(0.05)
    try:
        yield
    finally:
        lock.release()


def _scratch(folder: Path, data: bytes) -> Path:
    """A new file of ``folder`` with ``data``, on the disk before anything names it."""
    fd, name = tempfile.mkstemp(prefix=".new-", dir=folder)
    with os.fdopen(fd, "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    return Path(name)


def _sync(folder: Path) -> None:
    """The names of ``folder`` are on the disk. Not every system can do it for a folder."""
    with contextlib.suppress(OSError):
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _put(folder: Path, name: str, data: bytes) -> None:
    scratch = _scratch(folder, data)
    try:
        os.replace(scratch, folder / name)
    finally:
        scratch.unlink(missing_ok=True)
    _sync(folder)


def _open_folder(base: Path, owner: str, name: str) -> Path:
    """The folder of a profile, made when it is missing, without what a crash left in it."""
    folder = _place(base, owner, name)
    folder.mkdir(parents=True, exist_ok=True)
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ConfigError(f"the folder of the execution profile {owner}/{name} is a link")
    for left in folder.glob(".new-*"):
        left.unlink(missing_ok=True)
    return folder


def publish(
    settings: Settings,
    owner: str,
    data: bytes,
    *,
    source: Mapping[str, Any],
    commit: str | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
) -> tuple[Stored, ExecutionProfile, bool]:
    """Store the file ``data`` as the version it states: ``(record, profile, whether anything
    changed)``. The version that is stored with this content stays as it is, its record too; with
    other content it is refused. A stored file that is missing or was changed gets back the content
    of its record, and no other. ``dry_run`` checks all of it and writes nothing."""
    if (owner == LOCAL) != (source.get("kind") == "file"):
        raise ConfigError(f"the owner {LOCAL} is for the execution profiles you save yourself")
    profile = read_profile(data)
    base = root(settings)
    folder = _place(base, owner, profile.id)
    digest = hashlib.sha256(data).hexdigest()
    at = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    new = Stored(owner, profile.id, profile.version, digest, dict(source), commit, at, folder)
    if dry_run:
        held = stored(settings, owner, profile.id, profile.version)
        _refuse_other(held, digest)
        return held or new, profile, held is None or _bytes(held.path, MAX_BYTES) != data
    with _locked(base):
        _open_folder(base, owner, profile.id)
        held = _record(folder, owner, profile.id, profile.version)
        _refuse_other(held, digest)
        if held is not None:
            if _bytes(held.path, MAX_BYTES) == data:
                return held, profile, False
            _put(folder, held.path.name, data)
            return held, profile, True
        _put(folder, new.path.name, data)
        _commit(folder, new)
    return new, profile, True


def _refuse_other(held: Stored | None, digest: str) -> None:
    if held is not None and held.sha256 != digest:
        raise refusal(
            "version",
            f"{held.id} {held.version} is stored with other content, and a stored version never "
            "changes",
            "a new version beside it",
        )


def _commit(folder: Path, record: Stored) -> None:
    """Put the record in its place: from here on the version is stored."""
    text = json.dumps(
        {
            "schema": RECORD_SCHEMA, "id": record.id, "version": record.version,
            "sha256": record.sha256, "source": record.source, "commit": record.commit,
            "stored_at": record.stored_at,
        },
        indent=1,
    )  # fmt: skip
    _put(folder, f"{record.version}.json", text.encode("utf-8"))


def discard(settings: Settings, owner: str, name: str, version: str | None) -> list[str]:
    """Remove one version, or every version without one, and give the versions that were removed.
    The record goes first, so a crash leaves a version that is stored or one that is not."""
    base = root(settings)
    folder = _place(base, owner, name)
    if not _versions(folder):
        return []
    with _locked(base):
        gone = [found for found in _versions(folder) if version in (None, found)]
        if pinned(settings, owner, name) in gone:
            (folder / _PIN).unlink(missing_ok=True)
        for found in gone:
            (folder / f"{found}.json").unlink(missing_ok=True)
            _sync(folder)
            (folder / f"{found}.yaml").unlink(missing_ok=True)
        if gone and not _versions(folder):
            for left in (folder / _PIN, *folder.glob(".new-*"), *folder.glob("*.yaml")):
                left.unlink(missing_ok=True)
            with contextlib.suppress(OSError):
                folder.rmdir()
                folder.parent.rmdir()
    return gone


# ---------------------------------------------------------------------- the pin of a plugin


def pinned(settings: Settings | None, owner: str, name: str) -> str | None:
    """The version ``vth plugins pin`` holds the plugin at, while that version is stored."""
    folder = _place(root(settings), owner, name)
    found = _object(folder / _PIN) or {}
    version = found.get("version")
    if found.get("schema") != PIN_SCHEMA or not isinstance(version, str):
        return None
    return version if version in _versions(folder) else None


def set_pin(settings: Settings | None, owner: str, name: str, version: str | None) -> None:
    """Pin the plugin at a stored ``version``, or take the pin off. No stored version changes."""
    base = root(settings)
    with _locked(base):
        folder = _place(base, owner, name)
        if version is None:
            (folder / _PIN).unlink(missing_ok=True)
        elif version not in _versions(folder):
            raise ConfigError(f"{owner}/{name} {version} is not on this computer")
        else:
            text = json.dumps({"schema": PIN_SCHEMA, "version": version})
            _put(folder, _PIN, text.encode("utf-8"))


# ---------------------------------------------------------------------- what uses a profile


@dataclass(frozen=True)
class Use:
    """An account or a strategy that follows an execution profile, at one version of it."""

    kind: Literal["account", "strategy"]
    name: str
    version: str


def uses(settings: Settings, owner: str, name: str, version: str | None = None) -> tuple[Use, ...]:
    """The accounts and strategies that use this version of the profile, or any version without
    one: the one place that is asked before a removal. A strategy is named with its account, for
    the assignment in force and for the one that waits for its bar. ``StoreError`` when that
    cannot be read."""
    from vector_trading.services.execution import profile_choice
    from vector_trading.services.strategies import db as strategy_db

    wanted = f"{owner}/{name}"
    found = [
        Use("account", choice.account, choice.version)
        for choice in profile_choice.choices(settings)
        if choice.id == wanted and version in (None, choice.version)
    ]
    for row in strategy_db.chosen_profiles(settings, strategy_db.now()):
        told = row["execution_profile"]
        if told["id"] == wanted and version in (None, told["version"]):
            runs = f"{row['strategy']}@{row['version']} on {row['account']}"
            found.append(Use("strategy", runs, told["version"]))
    return tuple(found)
