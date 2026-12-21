"""The file names of one connector account, and the one-time move to them (Spec 33 D7).

Every file of ``<connector>:<account>`` under ``<home>/connectors`` (its credential document,
halt file, send journal, order audit, events, fill journal, execution journal, doctor record, the
fake venue's order book and the account locks) is named
``<stem><suffix>``, with ``stem = escape(connector) + "-" + escape(account)``. ``escape`` keeps
``a-z``, ``0-9`` and ``_`` and writes every other UTF-8 byte as ``%XX`` (upper-case hex), so:

- two different ``(connector, account)`` pairs never share a stem: ``-`` appears only as the
  separator, and ``%XX`` decodes back to one byte;
- two stems never differ only in letter case, so a case-insensitive file system keeps them apart;
- a stem holds no ``/``, ``\\``, ``.`` or NUL, so ``<stem><suffix>`` is one file name inside the
  directory, and the first ``.`` of a name starts its suffix;
- a stem longer than :data:`MAX_STEM` keeps its first 100 characters, then ``%%`` and the
  SHA-256 of the whole stem; ``%%`` never occurs in a shorter stem.

An account whose ids hold only ``a-z``, ``0-9`` and ``_`` keeps the name ``<connector>-<account>``.

:func:`migrate` moves the files an account had under ``<connector>-<account>`` to its stem and
raises :class:`MoveRefused` when it cannot. :func:`write_halt` writes the halt file from the
account key alone, which ``vth connectors halt`` does while the move is refused.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Final

from vector_trading.connectors.errors import ConnectorConfigError, RateLimited
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.atomic import atomic_write

__all__ = [
    "ACCOUNT_SUFFIXES",
    "MAX_STEM",
    "MoveRefused",
    "account_file",
    "account_stem",
    "earlier_files",
    "lock_file",
    "migrate",
    "write_halt",
]

logger = logging.getLogger(__name__)

#: The suffixes of the files :func:`migrate` moves, the halt file first and the credential
#: document last: an interrupted move leaves the account halted and listed.
ACCOUNT_SUFFIXES: Final = (
    ".halt",
    ".sends.jsonl",
    ".orders.jsonl",
    ".audit-checked.jsonl",
    ".events.jsonl",
    ".fills.jsonl",
    ".fills.state.json",
    ".exec.jsonl",
    ".health.json",
    ".fake.json",
    ".enc",
)

#: The suffixes of the account's lock files under ``locks/``.
LOCK_SUFFIXES: Final = (".lock", ".fills-lock")

#: The longest stem written out in full; longer stems end in ``%%`` and a SHA-256.
MAX_STEM: Final = 180
_LONG_PREFIX: Final = 100
_KEPT: Final = frozenset(b"abcdefghijklmnopqrstuvwxyz0123456789_")
_PART: Final = r"(?:[a-z0-9_]|%[0-9A-F]{2})+"
_STEM: Final = re.compile(rf"{_PART}-{_PART}|[a-zA-Z0-9_%-]{{{_LONG_PREFIX}}}%%[0-9a-f]{{64}}")
_POLL: Final = 0.05
_LINK_UNSUPPORTED: Final = frozenset(
    {errno.EPERM, errno.EXDEV, errno.EMLINK, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS}
)


def _escape(text: str) -> str:
    return "".join(
        chr(byte) if byte in _KEPT else f"%{byte:02X}"
        for byte in text.encode("utf-8", "surrogatepass")
    )


def account_stem(connector: str, account: str) -> str:
    """The stem of every file of ``<connector>:<account>``; distinct pairs never share one."""
    stem = f"{_escape(connector)}-{_escape(account)}"
    if len(stem) <= MAX_STEM:
        return stem
    digest = hashlib.sha256(stem.encode("ascii")).hexdigest()
    return f"{stem[:_LONG_PREFIX]}%%{digest}"


def account_file(root: Path, connector: str, account: str, suffix: str) -> Path:
    """``<root>/<stem><suffix>``: one file of the account."""
    return root / f"{account_stem(connector, account)}{suffix}"


def lock_file(root: Path, connector: str, account: str, suffix: str = ".lock") -> Path:
    """``<root>/locks/<stem><suffix>``: the account lock (``.lock``) or its fill lock."""
    return root / "locks" / f"{account_stem(connector, account)}{suffix}"


def _earlier_stem(connector: str, account: str) -> str:
    return f"{connector}-{account}"


def earlier_files(root: Path, connector: str, account: str) -> list[Path]:
    """The files under ``root`` that carry the account's earlier name and not its own."""
    earlier = _earlier_stem(connector, account)
    if earlier == account_stem(connector, account):
        return []
    return [
        root / f"{earlier}{suffix}"
        for suffix in ACCOUNT_SUFFIXES
        if os.path.lexists(root / f"{earlier}{suffix}")
    ]


def _split(name: str) -> tuple[str, str] | None:
    """``(stem, suffix)`` of a name with an account suffix whose stem is not a current stem."""
    if name.startswith("."):
        return None
    for suffix in ACCOUNT_SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            stem = name[: -len(suffix)]
            return None if _STEM.fullmatch(stem) else (stem, suffix)
    return None


def _candidates(root: Path) -> list[tuple[str, str]]:
    try:
        names = sorted(os.listdir(root))
    except FileNotFoundError:
        return []
    found = []
    for name in names:
        split = _split(name)
        if split is not None and not (root / name).is_dir():
            found.append(split)
    return found


class MoveRefused(ConnectorConfigError):
    """:func:`migrate` refused: two accounts had one earlier name, or a new name is taken."""


def _refused(message: str) -> MoveRefused:
    return MoveRefused(
        f"the connector account files were not renamed: {message} No file was changed.",
        field="account",
    )


_Move = tuple[tuple[str, str], int, Path, Path]


def _plan(root: Path, accounts: list[tuple[str, str]]) -> list[_Move]:
    """Each ``(account, order, earlier path, new path)`` to move; refuses before any move."""
    owners: dict[str, list[tuple[str, str]]] = {}
    for pair in accounts:
        owners.setdefault(_earlier_stem(*pair), []).append(pair)
    moves = []
    for stem, suffix in _candidates(root):
        found = owners.get(stem, [])
        if len(found) > 1:
            keys = " and ".join(f"'{c}:{a}'" for c, a in found)
            raise _refused(
                f"{stem}{suffix} could belong to {keys}. Move it out of {root}, or rename it to "
                "the file name of the account it belongs to, and retry."
            )
        if not found:
            continue
        pair = found[0]
        earlier = root / f"{stem}{suffix}"
        target = account_file(root, *pair, suffix)
        if os.path.lexists(target) and not _same(earlier, target):
            raise _refused(
                f"{earlier.name} and {target.name} both exist for account "
                f"'{pair[0]}:{pair[1]}'. Keep one of them and retry."
            )
        moves.append((pair, ACCOUNT_SUFFIXES.index(suffix), earlier, target))
    return sorted(moves)


def _same(first: Path, second: Path) -> bool:
    try:
        one, two = os.lstat(first), os.lstat(second)
    except FileNotFoundError:
        return False
    return (one.st_dev, one.st_ino) == (two.st_dev, two.st_ino)


def _move(earlier: Path, target: Path) -> None:
    """Give ``earlier`` the name ``target`` without ever replacing another file.

    A hard link then an unlink keeps the inode, so the mode, the owner and the content stay. A
    run cut between the two leaves both names on one inode, and the next run removes the earlier.
    """
    try:
        os.link(earlier, target, follow_symlinks=False)
    except FileExistsError:
        if not _same(earlier, target):
            raise _refused(f"{target.name} appeared while {earlier.name} was moved.") from None
    except OSError as exc:
        if exc.errno not in _LINK_UNSUPPORTED:
            raise
        if os.path.lexists(target):
            raise _refused(f"{target.name} appeared while {earlier.name} was moved.") from None
        os.rename(earlier, target)
        return
    os.unlink(earlier)


@contextlib.contextmanager
def _held(locks: list[FileLock], wait: float, monotonic: Callable[[], float]) -> Iterator[None]:
    deadline = monotonic() + wait
    try:
        for lock in locks:
            while not lock.try_acquire():
                if monotonic() >= deadline:
                    raise RateLimited(
                        "another process is using a connector account whose files are being "
                        "renamed. Retry in a second.",
                        retry_after=1,
                    )
                time.sleep(_POLL)
        yield
    finally:
        for lock in reversed(locks):
            lock.release()


def _locks(root: Path, accounts: Iterable[tuple[str, str]]) -> list[FileLock]:
    """The earlier and the current account and fill locks of each account, in one order."""
    paths: set[Path] = set()
    for connector, account in accounts:
        for stem in (_earlier_stem(connector, account), account_stem(connector, account)):
            paths.update(root / "locks" / f"{stem}{suffix}" for suffix in LOCK_SUFFIXES)
    return [FileLock(path) for path in sorted(paths)]


def _sync(root: Path) -> None:
    if os.name != "posix":
        return
    descriptor = os.open(root, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def migrate(
    root: Path,
    accounts: Callable[[], Iterable[tuple[str, str]]],
    *,
    lock_wait: float = 30.0,
    monotonic: Callable[[], float] = time.monotonic,
) -> list[tuple[str, str]]:
    """Rename each account's files from ``<connector>-<account><suffix>`` to its own names.

    ``accounts`` lists the ``(connector, account)`` pairs of the home; it is called only when a
    file under ``root`` has a name that is not a current one. A file is given to the one account
    whose earlier name it has; a file no account had stays where it is. Every move happens under
    the account's earlier and current locks, and the plan is checked again once they are held.

    It refuses, renaming nothing, when two accounts had the same earlier name and a file still
    carries it, or when an account's new name is already taken by another file
    (``ConnectorConfigError``). A run cut short is finished by the next run; a second run renames
    nothing. Returns the ``(earlier, new)`` names it renamed.
    """
    if not _candidates(root):
        return []
    moves = _plan(root, sorted(set(accounts())))
    if not moves:
        return []
    locked = {move[0] for move in moves}
    with _held(_locks(root, sorted(locked)), lock_wait, monotonic):
        moves = _plan(root, sorted(set(accounts())))
        if not {move[0] for move in moves} <= locked:
            raise RateLimited(
                "connector account files changed while they were being renamed. Retry.",
                retry_after=1,
            )
        done = []
        for pair, _, earlier, target in moves:
            _move(earlier, target)
            done.append((earlier.name, target.name))
            logger.info("renamed %s to %s (%s:%s)", earlier.name, target.name, *pair)
        _sync(root)
    return done


def write_halt(root: Path, connector: str, account: str, at: str, reason: str) -> bool:
    """Write ``<root>/<stem>.halt`` as ``{"at": at, "reason": reason}``; ``True`` when it was there.

    The halt file needs the account key only: no credential document is read.
    """
    path = account_file(root, connector, account, ".halt")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    already = path.exists()
    atomic_write(path, (json.dumps({"at": at, "reason": reason}) + "\n").encode())
    return already
