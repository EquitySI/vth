"""Encrypted account documents of the connector service (Spec 33 D7).

One ``AccountDocument`` per ``<connector>:<account>`` holds the credential field values, the
session, the pending auth step and the live-guard limits. ``FileStore`` keeps it AES-GCM encrypted
at ``<root>/<stem>.enc`` (``account_files.account_stem``) with a key at ``<root>/key`` (or
``VT_CONNECTORS_KEY``);
``MemoryStore`` is the test backend. Nothing in this module reads the process environment: the
caller passes an explicit ``env`` mapping (Spec 19 section 3).

No secret ever leaves through ``repr``, ``to_dict()`` or ``redacted()``: those show field names,
``present`` and, for non-secret fields only, a masked last-4 fingerprint.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import json
import logging
import os
import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from vector_trading.connectors.account_files import account_file
from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.models import SECRET_MASK, Environment, FieldSpec
from vector_trading.services.bots.atomic import atomic_write

__all__ = [
    "DOCUMENT_VERSION",
    "KEY_ENV",
    "READABLE_VERSIONS",
    "AccountDocument",
    "CredentialStore",
    "FileStore",
    "MemoryStore",
    "PendingStep",
    "caps_currency_code",
    "check_names",
    "env_field_overrides",
    "fingerprint",
]

logger = logging.getLogger(__name__)

#: The stored document layout; a file with another version is refused, never guessed. Version 2
#: added ``caps_currency``: an older build refuses it instead of ignoring a currency it cannot
#: check.
DOCUMENT_VERSION: Final = 2

#: The versions ``from_storage`` reads. A version 1 document has no caps currency (``None``) and
#: is written back as version 2.
READABLE_VERSIONS: Final = (1, 2)

#: The variable holding a base64 32-byte key; it wins over the key file.
KEY_ENV: Final = "VT_CONNECTORS_KEY"

#: Prefix of the per-field override ``VT_CONNECTORS_<CONNECTOR>_<FIELD>``.
FIELD_ENV_PREFIX: Final = "VT_CONNECTORS_"

_MAGIC: Final = b"VTC1"
_NONCE_BYTES: Final = 12
_KEY_BYTES: Final = 32
_AAD: Final = b"vector-trading/connectors/v1"
_FINGERPRINT_MIN: Final = 8
_CONNECTOR_ID: Final = re.compile(r"^[a-z0-9-]+$")
_ACCOUNT_ID: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_CURRENCY: Final = re.compile(r"[A-Z0-9]{2,10}")


def check_names(connector: str, account: str) -> None:
    """Refuse ids that are not ``ConnectorConfig`` ids; they become file names."""
    if not _CONNECTOR_ID.fullmatch(connector):
        raise ConnectorConfigError(
            f"connector id '{connector}' must match [a-z0-9-]+.", field="connector"
        )
    if not _ACCOUNT_ID.fullmatch(account):
        raise ConnectorConfigError(
            f"account name '{account}' must match [A-Za-z0-9_.-]+ and start with a letter or "
            "digit.",
            field="account",
        )


def caps_currency_code(value: Any) -> str:
    """The caps currency as stored: 2 to 10 ASCII letters or digits, upper case.

    Lower case is upper-cased. Anything else is refused, never cleaned up: spaces, punctuation
    and non-ASCII letters (a Cyrillic or full-width look-alike, or a character that upper-cases
    to ASCII such as the dotless i) are a ``ConnectorConfigError``. There is no alias: USDT,
    USDC and USD are three currencies.
    """
    if not isinstance(value, str) or not value.isascii():
        raise ConnectorConfigError(
            "caps_currency must be 2 to 10 ASCII letters or digits, such as USDT or VND.",
            field="caps_currency",
        )
    code = value.upper()
    if _CURRENCY.fullmatch(code) is None:
        raise ConnectorConfigError(
            f"caps_currency {value!r} must be 2 to 10 ASCII letters or digits, such as USDT or "
            "VND.",
            field="caps_currency",
        )
    return code


def _iso(value: datetime | None) -> str | None:
    """Write an aware datetime as exact ISO-8601 with ``Z``; None stays None."""
    if value is None:
        return None
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_time(name: str, value: Any) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ConnectorConfigError(f"stored {name} is not a timestamp.", field=name)
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ConnectorConfigError(f"stored {name} is not a timestamp.", field=name) from None
    if parsed.tzinfo is None:
        raise ConnectorConfigError(f"stored {name} has no timezone.", field=name)
    return parsed.astimezone(UTC)


def _parse_decimal(name: str, value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        raise ConnectorConfigError(f"stored {name} is not a decimal.", field=name) from None


def _parse_int(name: str, value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ConnectorConfigError(f"stored {name} is not an integer.", field=name)
    return value


def fingerprint(value: str) -> str:
    """A masked display of a non-secret value: the mask plus the last four characters.

    A value shorter than eight characters is masked completely, so the fingerprint never shows
    most of it.
    """
    if len(value) < _FINGERPRINT_MIN:
        return SECRET_MASK
    return f"{SECRET_MASK}{value[-4:]}"


def env_field_overrides(
    env: Mapping[str, str], connector_id: str, field_names: Iterable[str]
) -> dict[str, str]:
    """The ``VT_CONNECTORS_<CONNECTOR>_<FIELD>`` values for the declared fields of a connector.

    ``env`` is passed by the caller (the CLI passes the process environment). The connector id
    is upper-cased with ``-`` written as ``_``: ``fake-otp`` field ``api_key`` is
    ``VT_CONNECTORS_FAKE_OTP_API_KEY``. Only declared field names are looked up, and an empty
    value is ignored. The result is never written to disk by the service.
    """
    prefix = FIELD_ENV_PREFIX + connector_id.upper().replace("-", "_") + "_"
    found: dict[str, str] = {}
    for name in sorted(set(field_names)):
        value = env.get(prefix + name.upper())
        if value:
            found[name] = value
    return found


@dataclass(frozen=True)
class PendingStep:
    """The auth step the account is waiting on; persisted so any client can resume it."""

    step_id: str
    started_at: datetime
    expires_at: datetime | None = None

    def expired(self, now: datetime) -> bool:
        """Whether the challenge is past its expiry at ``now``."""
        return self.expires_at is not None and now > self.expires_at

    def to_dict(self) -> dict[str, Any]:
        """The pending document; step ids and times are not secret."""
        return {
            "step_id": self.step_id,
            "started_at": _iso(self.started_at),
            "expires_at": _iso(self.expires_at),
        }

    @classmethod
    def from_dict(cls, data: Any) -> PendingStep | None:
        """Parse the stored ``pending`` object; ``None`` stays ``None``."""
        if data is None:
            return None
        if not isinstance(data, dict) or not isinstance(data.get("step_id"), str):
            raise ConnectorConfigError("stored pending step is malformed.", field="pending")
        started = _parse_time("pending.started_at", data.get("started_at"))
        if started is None:
            raise ConnectorConfigError("stored pending step has no start.", field="pending")
        return cls(
            step_id=data["step_id"],
            started_at=started,
            expires_at=_parse_time("pending.expires_at", data.get("expires_at")),
        )


@dataclass(frozen=True, repr=False)
class AccountDocument:
    """The stored state of one ``<connector>:<account>``.

    ``fields`` and ``session`` hold secrets and never serialize except through
    ``to_storage()``, which only a ``CredentialStore`` calls before encrypting.
    """

    connector: str
    account: str
    environment: Environment
    created_at: datetime
    updated_at: datetime
    fields: Mapping[str, str] = field(default_factory=dict)
    session: Mapping[str, Any] = field(default_factory=dict)
    pending: PendingStep | None = None
    authenticated_at: datetime | None = None
    live_enabled: bool = False
    max_order_value: Decimal | None = None
    max_orders_per_day: int | None = None
    max_notional_per_day: Decimal | None = None
    caps_currency: str | None = None
    version: int = DOCUMENT_VERSION

    def __post_init__(self) -> None:
        object.__setattr__(self, "environment", Environment(self.environment))
        object.__setattr__(self, "fields", dict(self.fields))
        object.__setattr__(self, "session", dict(self.session))
        if any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in self.fields.items()
        ):
            raise TypeError("fields must map str names to str values.")
        for name in ("max_order_value", "max_notional_per_day"):
            value = getattr(self, name)
            if value is not None and (isinstance(value, float) or not isinstance(value, Decimal)):
                raise TypeError(f"{name} must be Decimal or None, never float.")
        if self.caps_currency is not None and caps_currency_code(self.caps_currency) != (
            self.caps_currency
        ):
            raise ConnectorConfigError(
                "caps_currency must be stored upper case.", field="caps_currency"
            )

    @property
    def key(self) -> str:
        """The addressable unit ``<connector>:<account>``."""
        return f"{self.connector}:{self.account}"

    def session_expires_at(self) -> datetime | None:
        """The stored session expiry, when the session carries one."""
        return _parse_time("session.expires_at", self.session.get("expires_at"))

    def has_live_session(self, now: datetime) -> bool:
        """An authentication completed, nothing is pending and the session has not expired."""
        if self.authenticated_at is None or self.pending is not None:
            return False
        expires = self.session_expires_at()
        return expires is None or now < expires

    # ------------------------------------------------------------------ views

    def redacted(
        self,
        specs: Iterable[FieldSpec] = (),
        overrides: Mapping[str, str] | None = None,
    ) -> dict[str, Any]:
        """The API view: names, ``present`` and a fingerprint for non-secret fields only.

        A field without a spec is treated as secret. ``overrides`` (the env values the caller
        resolved) count as present with ``source: "env"``; their values are never shown either.
        """
        declared = {spec.name: spec for spec in specs}
        env_values = dict(overrides or {})
        names = sorted(set(declared) | set(self.fields) | set(env_values))
        rows: list[dict[str, Any]] = []
        for name in names:
            spec = declared.get(name)
            secret = spec is None or spec.secret
            if name in env_values:
                value: str | None = env_values[name]
                source: str | None = "env"
            elif name in self.fields:
                value = self.fields[name]
                source = "store"
            else:
                value = None
                source = None
            rows.append(
                {
                    "name": name,
                    "present": bool(value),
                    "secret": secret,
                    "required": bool(spec.required) if spec is not None else False,
                    "fingerprint": None if secret or not value else fingerprint(value),
                    "source": source,
                }
            )
        expires = self.session.get("expires_at")
        return {
            "key": self.key,
            "connector": self.connector,
            "account": self.account,
            "environment": self.environment.value,
            "version": self.version,
            "fields": rows,
            "session": {
                "present": bool(self.session),
                "expires_at": expires if isinstance(expires, str) else None,
            },
            "pending": None if self.pending is None else self.pending.to_dict(),
            "authenticated_at": _iso(self.authenticated_at),
            "live_enabled": self.live_enabled,
            "max_order_value": None if self.max_order_value is None else str(self.max_order_value),
            "max_orders_per_day": self.max_orders_per_day,
            "max_notional_per_day": (
                None if self.max_notional_per_day is None else str(self.max_notional_per_day)
            ),
            "caps_currency": self.caps_currency,
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
        }

    def to_dict(self) -> dict[str, Any]:
        """The redacted document; never a field or session value."""
        return self.redacted()

    def __repr__(self) -> str:
        names = ",".join(sorted(self.fields))
        return (
            f"AccountDocument(key={self.key!r}, environment={self.environment.value}, "
            f"fields=[{names}] (values redacted), session={'present' if self.session else 'none'}, "
            f"pending={None if self.pending is None else self.pending.step_id!r}, "
            f"live_enabled={self.live_enabled})"
        )

    # ------------------------------------------------------------------ storage

    def to_storage(self) -> dict[str, Any]:
        """The plaintext document a store encrypts. Holds secrets: never log or return it."""
        return {
            "version": self.version,
            "connector": self.connector,
            "account": self.account,
            "environment": self.environment.value,
            "fields": dict(sorted(self.fields.items())),
            "session": dict(self.session),
            "pending": None if self.pending is None else self.pending.to_dict(),
            "authenticated_at": _iso(self.authenticated_at),
            "live_enabled": self.live_enabled,
            "max_order_value": None if self.max_order_value is None else str(self.max_order_value),
            "max_orders_per_day": self.max_orders_per_day,
            "max_notional_per_day": (
                None if self.max_notional_per_day is None else str(self.max_notional_per_day)
            ),
            "caps_currency": self.caps_currency,
            "created_at": _iso(self.created_at),
            "updated_at": _iso(self.updated_at),
        }

    @classmethod
    def from_storage(cls, data: Any) -> AccountDocument:
        """Parse a decrypted document; an unknown version or a malformed value is refused."""
        if not isinstance(data, dict):
            raise ConnectorConfigError("stored account document is malformed.", field="document")
        version = data.get("version")
        if type(version) is not int or version not in READABLE_VERSIONS:
            raise ConnectorConfigError(
                f"stored account document has version {version!r}; this build reads versions "
                f"{', '.join(map(str, READABLE_VERSIONS))}. Upgrade vector-trading or add the "
                "account again.",
                field="version",
            )
        currency = data.get("caps_currency") if version == DOCUMENT_VERSION else None
        if currency is not None:
            currency = caps_currency_code(currency)
            if currency != data.get("caps_currency"):
                raise ConnectorConfigError(
                    "stored caps_currency is not upper case.", field="caps_currency"
                )
        fields = data.get("fields") or {}
        session = data.get("session") or {}
        if not isinstance(fields, dict) or not isinstance(session, dict):
            raise ConnectorConfigError("stored account document is malformed.", field="document")
        created = _parse_time("created_at", data.get("created_at"))
        updated = _parse_time("updated_at", data.get("updated_at"))
        if created is None or updated is None:
            raise ConnectorConfigError("stored account document has no dates.", field="document")
        try:
            environment = Environment(str(data.get("environment")))
        except ValueError:
            raise ConnectorConfigError(
                "stored account environment is not SANDBOX or LIVE.", field="environment"
            ) from None
        return cls(
            connector=str(data.get("connector")),
            account=str(data.get("account")),
            environment=environment,
            created_at=created,
            updated_at=updated,
            fields={str(key): str(value) for key, value in fields.items()},
            session=session,
            pending=PendingStep.from_dict(data.get("pending")),
            authenticated_at=_parse_time("authenticated_at", data.get("authenticated_at")),
            live_enabled=bool(data.get("live_enabled", False)),
            max_order_value=_parse_decimal("max_order_value", data.get("max_order_value")),
            max_orders_per_day=_parse_int("max_orders_per_day", data.get("max_orders_per_day")),
            max_notional_per_day=_parse_decimal(
                "max_notional_per_day", data.get("max_notional_per_day")
            ),
            caps_currency=currency,
            version=DOCUMENT_VERSION,
        )


def _encode(document: AccountDocument) -> bytes:
    return json.dumps(document.to_storage(), sort_keys=True, separators=(",", ":")).encode()


def _decode(raw: bytes) -> AccountDocument:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ConnectorConfigError(
            "stored account document is not valid JSON.", field="document"
        ) from None
    return AccountDocument.from_storage(data)


class CredentialStore(ABC):
    """Where account documents live. ``save`` replaces atomically or not at all."""

    @abstractmethod
    def load(self, connector: str, account: str) -> AccountDocument | None:
        """The document of ``<connector>:<account>``, or ``None`` when there is none."""

    @abstractmethod
    def save(self, document: AccountDocument) -> None:
        """Write the whole document; a failure leaves the previous version intact."""

    @abstractmethod
    def delete(self, connector: str, account: str) -> bool:
        """Remove the document; ``False`` when there was none."""

    @abstractmethod
    def list(self) -> list[AccountDocument]:
        """Every document, sorted by ``<connector>:<account>``."""


class MemoryStore(CredentialStore):
    """An in-process store for tests; documents are kept serialized, so callers cannot alias."""

    def __init__(self) -> None:
        self._items: dict[tuple[str, str], bytes] = {}

    def load(self, connector: str, account: str) -> AccountDocument | None:
        raw = self._items.get((connector, account))
        return None if raw is None else _decode(raw)

    def save(self, document: AccountDocument) -> None:
        self._items[(document.connector, document.account)] = _encode(document)

    def delete(self, connector: str, account: str) -> bool:
        return self._items.pop((connector, account), None) is not None

    def list(self) -> list[AccountDocument]:
        return [_decode(self._items[key]) for key in sorted(self._items)]

    def __repr__(self) -> str:
        return f"MemoryStore(accounts={len(self._items)})"


class FileStore(CredentialStore):
    """AES-GCM encrypted documents under ``root`` (normally ``$VT_HOME/connectors``).

    The key is ``env[VT_CONNECTORS_KEY]`` (base64 of 32 bytes) when the caller passes one,
    otherwise ``root/key``, created ``0600`` on first save. Files are ``0600`` and the directory
    ``0700``; every write goes through ``atomic_write``.
    """

    def __init__(
        self,
        root: Path,
        *,
        env: Mapping[str, str] | None = None,
        random_bytes: Callable[[int], bytes] = os.urandom,
    ) -> None:
        self.root = Path(root)
        self.key_path = self.root / "key"
        self._env_key = (env or {}).get(KEY_ENV) or None
        self._random_bytes = random_bytes
        self._key: bytes | None = None

    def __repr__(self) -> str:
        source = "env" if self._env_key else "file"
        return f"FileStore(root={str(self.root)!r}, key={source})"

    def path(self, connector: str, account: str) -> Path:
        """The encrypted file of one account: ``<root>/<stem>.enc``, its own and no other's."""
        check_names(connector, account)
        return account_file(self.root, connector, account, ".enc")

    # ------------------------------------------------------------------ key

    def _ensure_root(self) -> None:
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                self.root.chmod(0o700)

    @staticmethod
    def _decode_key(text: str, origin: str) -> bytes:
        try:
            key = base64.b64decode(text.strip(), validate=True)
        except (binascii.Error, ValueError):
            key = b""
        if len(key) != _KEY_BYTES:
            raise ConnectorConfigError(
                f"the connector key from {origin} is not base64 of {_KEY_BYTES} bytes. "
                f"Fix {KEY_ENV} or restore the key file.",
                field="key",
            )
        return key

    def _read_key(self, *, create: bool) -> bytes | None:
        if self._key is not None:
            return self._key
        if self._env_key:
            self._key = self._decode_key(self._env_key, KEY_ENV)
            return self._key
        if self.key_path.is_file():
            self._key = self._decode_key(self.key_path.read_text(encoding="ascii"), "the key file")
            return self._key
        if not create:
            return None
        self._ensure_root()
        self._create_key_file(base64.b64encode(self._random_bytes(_KEY_BYTES)) + b"\n")
        self._key = self._decode_key(self.key_path.read_text(encoding="ascii"), "the key file")
        return self._key

    def _create_key_file(self, data: bytes) -> None:
        """Create the key file exactly once: write a 0600 temporary file, then hard-link it.

        ``os.link`` fails when another process created the key first; its key then wins and
        this temporary file is removed. A reader never sees a half-written key.

        Not ``atomic_write``: it ends in ``os.replace``, so two first-time processes would each
        overwrite the other's key and the loser's ``.enc`` would become undecryptable. Creating
        the key must be exclusive, which ``link`` is.
        """
        tmp = self.root / f".key.tmp.{os.getpid()}.{id(self)}"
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
        logger.info("created the connector key file under %s", self.root)

    # ------------------------------------------------------------------ documents

    def load(self, connector: str, account: str) -> AccountDocument | None:
        path = self.path(connector, account)
        if not path.is_file():
            return None
        document = self._read(path)
        if (document.connector, document.account) != (connector, account):
            # A file given this name by hand belongs to the account its payload names.
            return None
        return document

    def _read(self, path: Path) -> AccountDocument:
        blob = path.read_bytes()
        key = self._read_key(create=False)
        if key is None:
            raise ConnectorConfigError(
                f"{path.name} exists but the connector key is missing. Restore {self.key_path} "
                f"or set {KEY_ENV}.",
                field="key",
            )
        header = len(_MAGIC) + _NONCE_BYTES
        if len(blob) <= header or not blob.startswith(_MAGIC):
            raise ConnectorConfigError(
                f"{path.name} is not a connector credential file.", field="document"
            )
        nonce = blob[len(_MAGIC) : header]
        try:
            raw = AESGCM(key).decrypt(nonce, blob[header:], _AAD)
        except InvalidTag:
            raise ConnectorConfigError(
                f"{path.name} cannot be decrypted: the key changed or the file was modified. "
                "Restore the key, or remove the account and add it again.",
                field="key",
            ) from None
        return _decode(raw)

    def save(self, document: AccountDocument) -> None:
        payload = _encode(document)
        path = self.path(document.connector, document.account)
        if path.is_file():
            existing = self._read(path)
            if (existing.connector, existing.account) != (document.connector, document.account):
                raise ConnectorConfigError(
                    f"account '{document.key}' would share the file {path.name} with "
                    f"'{existing.key}'. Choose another account name.",
                    field="account",
                )
        key = self._read_key(create=True)
        assert key is not None  # noqa: S101 - create=True always returns a key
        nonce = self._random_bytes(_NONCE_BYTES)
        blob = _MAGIC + nonce + AESGCM(key).encrypt(nonce, payload, _AAD)
        self._ensure_root()
        atomic_write(path, blob)
        logger.debug("saved connector account %s", document.key)

    def delete(self, connector: str, account: str) -> bool:
        if self.load(connector, account) is None:
            return False
        self.path(connector, account).unlink()
        logger.info("removed connector account %s:%s", connector, account)
        return True

    def list(self) -> list[AccountDocument]:
        if not self.root.is_dir():
            return []
        documents = [self._read(path) for path in sorted(self.root.glob("*.enc"))]
        return sorted(documents, key=lambda item: (item.connector, item.account))
