"""The encrypted secrets of a bot (Spec 32 section 7.9).

A secret is a named text value a registered command reads from its environment (``secret_env``) or
stores when it ends (``secret_out``). Each value is one AES-GCM file
``<home>/bots/<bot_id>/.secrets/<NAME>.enc``; the key is ``<home>/bots/.schedules/secrets.key``
(base64 of 32 bytes, mode 0600, made on the first write), outside every bot directory. The
associated data binds a file to its bot and name, so a file copied to another bot or renamed does
not decrypt.

A value is never logged, never written to an audit line and never returned by :meth:`names`.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import logging
import os
import re
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from vector_trading.services.bots._lock import bots_lock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.audit import BotAudit
from vector_trading.services.bots.errors import BotNotFound, CommandInvalid, SecretMissing
from vector_trading.services.bots.ids import check_bot_id
from vector_trading.services.bots.paths import (
    bots_root,
    secret_file,
    secrets_dir,
    secrets_key_file,
)

_LOG = logging.getLogger("vector_trading.schedules")

#: Environment variable that may hold the key instead of the key file (base64 of 32 bytes).
KEY_ENV: Final = "VT_BOT_SECRETS_KEY"
#: A secret name: an upper-case environment variable name.
NAME_RE: Final = re.compile(r"\A[A-Z][A-Z0-9_]{0,63}\Z", re.ASCII)
MAX_VALUE_BYTES: Final = 16 * 1024
MAX_SECRETS_PER_BOT: Final = 32

_MAGIC: Final = b"VTBS1"
_KEY_BYTES: Final = 32
_NONCE_BYTES: Final = 12


def check_secret_name(value: object, *, field: str = "name") -> str:
    """Validate a secret name: ``[A-Z][A-Z0-9_]{0,63}``."""
    if not isinstance(value, str) or NAME_RE.match(value) is None:
        raise CommandInvalid(
            f"invalid secret name {value!r}: use 1 to 64 upper-case letters, digits and "
            "underscores, starting with a letter",
            reason=field,
        )
    return value


def check_secret_value(value: object) -> str:
    """Validate a secret value: UTF-8 text, 1 to 16 KiB, no NUL and no line break."""
    if not isinstance(value, str) or value == "":
        raise CommandInvalid("a secret value must be non-empty text", reason="value")
    if "\x00" in value or "\n" in value or "\r" in value:
        raise CommandInvalid("a secret value must not hold NUL or a line break", reason="value")
    if len(value.encode("utf-8")) > MAX_VALUE_BYTES:
        raise CommandInvalid(
            f"a secret value must be at most {MAX_VALUE_BYTES} bytes", reason="value"
        )
    return value


def _aad(bot_id: str, name: str) -> bytes:
    return b"vt.bot.secret.v1\x00" + bot_id.encode("ascii") + b"\x00" + name.encode("ascii")


class BotSecrets:
    """The encrypted secret store of every bot of one home."""

    def __init__(
        self,
        home: Path,
        clock: Callable[[], datetime],
        *,
        env: Mapping[str, str] | None = None,
        actor: str = "user",
        origin: str = "local",
        random_bytes: Callable[[int], bytes] = os.urandom,
    ) -> None:
        self.home = Path(home)
        self.root = bots_root(self.home)
        self.key_path = secrets_key_file(self.root)
        self._env_key = (env or {}).get(KEY_ENV) or None
        self._random_bytes = random_bytes
        self._key: bytes | None = None
        self.actor = actor
        self.origin = origin
        self.audit = BotAudit(self.root, clock)

    def __repr__(self) -> str:
        source = "env" if self._env_key else "file"
        return f"BotSecrets(root={str(self.root)!r}, key={source})"

    # -- key -----------------------------------------------------------------------------------

    @staticmethod
    def _decode_key(text: str, origin: str) -> bytes:
        try:
            key = base64.b64decode(text.strip(), validate=True)
        except (binascii.Error, ValueError):
            key = b""
        if len(key) != _KEY_BYTES:
            raise CommandInvalid(
                f"the bot secrets key from {origin} is not base64 of {_KEY_BYTES} bytes; "
                f"restore the key file or fix {KEY_ENV}",
                reason="key",
            )
        return key

    def _read_key(self, *, create: bool) -> bytes | None:
        if self._key is not None:
            return self._key
        if self._env_key:
            self._key = self._decode_key(self._env_key, KEY_ENV)
            return self._key
        if self.key_path.is_file():
            text = self.key_path.read_text(encoding="ascii")
            self._key = self._decode_key(text, "the key file")
            return self._key
        if not create:
            return None
        self._create_key_file(base64.b64encode(self._random_bytes(_KEY_BYTES)) + b"\n")
        text = self.key_path.read_text(encoding="ascii")
        self._key = self._decode_key(text, "the key file")
        return self._key

    def _create_key_file(self, data: bytes) -> None:
        """Create the key exactly once: a 0600 temporary file hard-linked into place."""
        directory = self.key_path.parent
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = directory / f".secrets.key.tmp.{os.getpid()}.{id(self)}"
        try:
            descriptor = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            with contextlib.suppress(FileExistsError):
                os.link(tmp, self.key_path)
        finally:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        _LOG.info("created the bot secrets key")

    # -- helpers -------------------------------------------------------------------------------

    def _require_bot(self, bot_id: str) -> None:
        check_bot_id(bot_id, creating=False)
        directory = self.root / bot_id
        if not directory.is_dir() or not (directory / "bot.json").is_file():
            raise BotNotFound(f"bot '{bot_id}' not found")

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

    def _encrypt(self, bot_id: str, name: str, value: str) -> bytes:
        key = self._read_key(create=True)
        if key is None:  # create=True always returns a key
            raise CommandInvalid("the bot secrets key cannot be made", reason="key")
        nonce = self._random_bytes(_NONCE_BYTES)
        sealed = AESGCM(key).encrypt(nonce, value.encode("utf-8"), _aad(bot_id, name))
        return _MAGIC + nonce + sealed

    def _decrypt(self, bot_id: str, name: str, blob: bytes) -> str:
        key = self._read_key(create=False)
        if key is None:
            raise SecretMissing(
                f"secret '{name}' of bot '{bot_id}' exists but the bot secrets key is missing; "
                f"restore {self.key_path.name} or set {KEY_ENV}",
                reason="key",
            )
        header = len(_MAGIC) + _NONCE_BYTES
        if len(blob) <= header or not blob.startswith(_MAGIC):
            raise SecretMissing(
                f"secret '{name}' of bot '{bot_id}' is not a secret file; set it again",
                reason="file",
            )
        nonce = blob[len(_MAGIC) : header]
        try:
            raw = AESGCM(key).decrypt(nonce, blob[header:], _aad(bot_id, name))
        except InvalidTag:
            raise SecretMissing(
                f"secret '{name}' of bot '{bot_id}' cannot be decrypted: the key changed or "
                "the file was modified; set it again",
                reason="key",
            ) from None
        return raw.decode("utf-8")

    # -- operations ----------------------------------------------------------------------------

    def names(self, bot_id: str) -> list[str]:
        """The names of the stored secrets of one bot, sorted; never their values."""
        directory = secrets_dir(self.root, bot_id)
        if not directory.is_dir():
            return []
        found: list[str] = []
        for path in directory.iterdir():
            if path.suffix == ".enc" and path.is_file() and NAME_RE.match(path.stem):
                found.append(path.stem)
        return sorted(found)

    def has(self, bot_id: str, name: str) -> bool:
        return secret_file(self.root, bot_id, check_secret_name(name)).is_file()

    def get(self, bot_id: str, name: str) -> str:
        """The value of one secret, or :class:`SecretMissing`."""
        check_secret_name(name)
        path = secret_file(self.root, bot_id, name)
        try:
            blob = path.read_bytes()
        except FileNotFoundError:
            raise SecretMissing(
                f"secret '{name}' of bot '{bot_id}' is not stored", reason="missing", name=name
            ) from None
        return self._decrypt(bot_id, name, blob)

    def set(self, bot_id: str, name: str, value: str, *, audit: bool = True) -> None:
        """Store or replace one secret of a bot."""
        self._require_bot(bot_id)
        self.set_many(bot_id, {check_secret_name(name): value}, audit=audit)

    def set_many(self, bot_id: str, values: Mapping[str, str], *, audit: bool = True) -> None:
        """Store or replace several secrets of a bot under one lock."""
        self._require_bot(bot_id)
        checked = {
            check_secret_name(name): check_secret_value(value) for name, value in values.items()
        }
        if not checked:
            return
        with bots_lock(self.root):
            existing = set(self.names(bot_id))
            if len(existing | set(checked)) > MAX_SECRETS_PER_BOT:
                raise CommandInvalid(
                    f"bot '{bot_id}' would hold more than {MAX_SECRETS_PER_BOT} secrets",
                    reason="limit",
                )
            directory = secrets_dir(self.root, bot_id)
            directory.mkdir(mode=0o700, exist_ok=True)
            if os.name == "posix":
                with contextlib.suppress(OSError):
                    directory.chmod(0o700)
            for name in sorted(checked):
                blob = self._encrypt(bot_id, name, checked[name])
                atomic_write(secret_file(self.root, bot_id, name), blob)
            if audit:
                self._audit("bots secrets set", bot_id)

    def delete(self, bot_id: str, name: str) -> bool:
        """Remove one secret; ``False`` when it was not stored."""
        self._require_bot(bot_id)
        path = secret_file(self.root, bot_id, check_secret_name(name))
        with bots_lock(self.root):
            try:
                path.unlink()
            except FileNotFoundError:
                return False
            self._audit("bots secrets delete", bot_id)
        return True

    def values(self, bot_id: str, names: Iterable[str]) -> dict[str, str]:
        """The values of the named secrets; a name not stored raises :class:`SecretMissing`."""
        return {name: self.get(bot_id, name) for name in names}


def any_bot_secrets(home: Path) -> bool:
    """True when a bot directory of ``home``, a trashed one included, holds a secret file or the
    bot secrets key exists (a worker home must hold none)."""
    root = bots_root(Path(home))
    if secrets_key_file(root).is_file():
        return True
    if not root.is_dir():
        return False
    patterns = ("*/.secrets/*.enc", ".trash/*/.secrets/*.enc")
    return any(any(root.glob(pattern)) for pattern in patterns)


__all__ = [
    "KEY_ENV",
    "MAX_SECRETS_PER_BOT",
    "MAX_VALUE_BYTES",
    "NAME_RE",
    "BotSecrets",
    "any_bot_secrets",
    "check_secret_name",
    "check_secret_value",
]
