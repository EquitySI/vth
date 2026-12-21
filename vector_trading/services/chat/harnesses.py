"""Harness registry, detection and configuration for agent CLIs.

Manages persistent JSON configuration in ``<home>/chat/harnesses.json`` with atomic writes,
discovers installed binaries on the host system, and routes commands to appropriate drivers.
The outcome of each harness's last turn is kept in ``<home>/chat/harness_status.json`` (Spec 29
section 4.1).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import sys
import tempfile
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from ipaddress import ip_address
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers import (
    AntigravityDriver,
    ClaudeDriver,
    CodexDriver,
    DevinDriver,
    Driver,
    GrokDriver,
    OmpDriver,
    OpencodeDriver,
    PiDriver,
    PlannedDriver,
    QwenDriver,
)
from vector_trading.services.chat.drivers.base import ProviderEndpoint

__all__ = [
    "LOGIN_HINTS",
    "ChatConfig",
    "CustomProvider",
    "HarnessConfig",
    "HarnessInfo",
    "failed_reply",
    "get_chat_dir",
    "get_config_path",
    "get_db_path",
    "get_driver",
    "get_status_path",
    "list_harnesses",
    "load_config",
    "load_turns",
    "provider_endpoint",
    "record_turn",
    "save_config",
    "turn_message",
    "update_harness_config",
]

logger = logging.getLogger(__name__)

KNOWN_DRIVERS: dict[str, Driver] = {
    "agy": AntigravityDriver(),
    "claude": ClaudeDriver(),
    "codex": CodexDriver(),
    "devin": DevinDriver(),
    "grok": GrokDriver(),
    "omp": OmpDriver(),
    "opencode": OpencodeDriver(),
    "pi": PiDriver(),
    "qwen": QwenDriver(),
}


def get_chat_dir(home: Path) -> Path:
    """The directory where chat databases and configuration live."""
    return home / "chat"


def get_config_path(home: Path) -> Path:
    """The path to harnesses.json."""
    return get_chat_dir(home) / "harnesses.json"


def get_db_path(home: Path) -> Path:
    """The path to chat.sqlite3."""
    return get_chat_dir(home) / "chat.sqlite3"


def get_status_path(home: Path) -> Path:
    """The path to harness_status.json, the outcome of each harness's last turn."""
    return get_chat_dir(home) / STATUS_FILE


#: The command a person runs on the PC to sign a harness in. Shown only; vth never runs it.
LOGIN_HINTS: dict[str, str] = {
    "codex": "codex login",
    "grok": "grok login --device-code",
    "devin": "devin auth login",
}

STATUS_FILE = "harness_status.json"
_STATUS_MAX_BYTES = 1024 * 1024
_MESSAGE_MAX = 200
_STATUS_LOCK = threading.Lock()
_AT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_CODE = re.compile(r"[A-Z][A-Z_]{0,39}")
_NUMBER = r"-?[0-9]{1,6}"
_SECONDS = r"[0-9]{1,6}(?:\.[0-9]{1,3})?"
_DEVIN_LOGIN = "Devin is not logged in. Run 'devin auth login' to authenticate."


def _sentences(harness: str) -> list[tuple[str, str]]:
    """The vth sentences a failed turn of ``harness`` can store, as (pattern, template).

    A pattern matches the start of an error text and is followed by ``:`` or the end; the
    stored text is the template filled with the harness id and the matched number only.
    """
    quoted = re.escape(f"'{harness}'")
    found = [
        (
            rf"Harness {quoted} exited with code (?P<n>{_NUMBER})",
            "Harness '{h}' exited with code {n}",
        ),
        (
            rf"Harness {quoted} timed out after (?P<n>{_SECONDS})s",
            "Harness '{h}' timed out after {n}s",
        ),
        (rf"Harness {quoted} failed", "Harness '{h}' failed"),
        (rf"Harness {quoted} error", "Harness '{h}' error"),
    ]
    if harness == "devin":
        found.append(
            (rf"Devin CLI exited with code (?P<n>{_NUMBER})", "Devin CLI exited with code {n}")
        )
    return found


def turn_message(harness: str, error_text: str, binary_path: str | None = None) -> str | None:
    """The stored message of a failed turn: a vth sentence built again, else None.

    ``error_text`` only chooses the sentence; no character of it is copied except the bounded
    number. A text that matches no sentence of this harness gives None.
    """
    if harness not in KNOWN_DRIVERS:
        return None
    if harness == "devin" and error_text == _DEVIN_LOGIN:
        return _DEVIN_LOGIN
    if binary_path and error_text.startswith(f"Failed to start harness '{binary_path}': "):
        return f"Failed to start harness '{harness}'"
    for pattern, template in _sentences(harness):
        match = re.match(rf"{pattern}(?::|\Z)", error_text)
        if match is not None:
            message = template.format(h=harness, n=match.groupdict().get("n", ""))
            return message if len(message) <= _MESSAGE_MAX else None
    return None


def failed_reply(harness: str, error_text: str, code: str, binary_path: str | None = None) -> str:
    """The text stored as the reply of a turn that failed.

    It says the reply failed and why, in a vth sentence (``turn_message``) or else the error code.
    It never repeats the stop text of a user who pressed Stop, and never copies the harness's own
    error text.
    """
    sentence = turn_message(harness, error_text, binary_path)
    if sentence is None:
        return f"The reply failed ({code})."
    return f"The reply failed. {sentence.rstrip('.')}."


def _is_vth_message(harness: str, message: str) -> bool:
    """True when ``message`` is exactly a sentence ``turn_message`` can build for ``harness``."""
    if len(message) > _MESSAGE_MAX or harness not in KNOWN_DRIVERS:
        return False
    if message == f"Failed to start harness '{harness}'":
        return True
    if harness == "devin" and message == _DEVIN_LOGIN:
        return True
    return any(re.fullmatch(pattern, message) for pattern, _ in _sentences(harness))


def _turn_of(harness: str, raw: Any) -> dict[str, Any] | None:
    """A stored last turn checked as strictly as a new one, else None."""
    if not isinstance(raw, dict) or set(raw) != {"ok", "at", "code", "message"}:
        return None
    ok, at, code, message = raw["ok"], raw["at"], raw["code"], raw["message"]
    if not isinstance(ok, bool) or not isinstance(at, str) or not _AT.fullmatch(at):
        return None
    if code is not None and not (isinstance(code, str) and _CODE.fullmatch(code)):
        return None
    if not (isinstance(message, str) and _is_vth_message(harness, message)):
        message = None
    return {"ok": ok, "at": at, "code": code, "message": message}


def _read_turns(path: Path) -> dict[str, dict[str, Any]]:
    try:
        if path.stat().st_size > _STATUS_MAX_BYTES:
            return {}
        raw = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    if not isinstance(raw, dict):
        return {}
    turns: dict[str, dict[str, Any]] = {}
    for name, item in raw.items():
        turn = _turn_of(name, item) if name in KNOWN_DRIVERS else None
        if turn is None:
            return {}
        turns[name] = turn
    return turns


def load_turns(home: Path) -> dict[str, dict[str, Any]]:
    """The last turn of each harness. A missing, unreadable or malformed file reads as empty."""
    return _read_turns(get_status_path(home))


def record_turn(home: Path, harness: str, ok: bool, code: str | None, message: str | None) -> bool:
    """Store the outcome of ``harness``'s last turn; False when it could not be stored.

    It never raises, so the record never changes a turn. A message that is not a vth sentence
    of this harness (``turn_message``) is stored as null.
    """
    at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    turn = _turn_of(harness, {"ok": ok, "at": at, "code": code, "message": None})
    if turn is None:
        return False
    if message is not None and _is_vth_message(harness, message):
        turn["message"] = message
    path = get_status_path(home)
    try:
        with _STATUS_LOCK:
            turns = _read_turns(path)
            turns[harness] = turn
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix=f"{STATUS_FILE}.tmp.", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(turns, handle, indent=2, sort_keys=True)
                os.replace(tmp_name, path)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(tmp_name)
                raise
    except Exception:
        logger.debug("could not store the last turn of %s", harness, exc_info=True)
        return False
    return True


_PROVIDER_NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,39}")
_SECRET_REF = re.compile(r"(?:(?P<bot>[a-z0-9][a-z0-9-]{1,31})/)?(?P<name>[A-Z][A-Z0-9_]{0,63})")
_URL_MAX = 2048


def check_provider_name(value: str) -> str:
    """A custom provider name: the part of a model id before ``/`` (``ollama``)."""
    if _PROVIDER_NAME.fullmatch(value) is None:
        raise ConfigError(
            "the provider name must be 1 to 40 lower-case letters, digits, '.', '_' or '-', "
            "starting with a letter or digit"
        )
    return value


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def check_base_url(value: str) -> str:
    """A provider base URL: https, or http to this computer only; no user, query or fragment.

    The message never repeats the value, which a person may have pasted with a key in it.
    """
    if len(value) > _URL_MAX or any(ch.isspace() or ord(ch) < 32 for ch in value):
        raise ConfigError("the provider URL must be one line of at most 2048 characters")
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        parts.port  # noqa: B018 - a bad port raises here
    except ValueError:
        raise ConfigError("the provider URL is not a valid URL") from None
    if parts.scheme not in ("https", "http") or not host:
        raise ConfigError("the provider URL must start with https:// and name a host")
    if parts.scheme == "http" and not _loopback(host):
        raise ConfigError(
            "the provider URL must use https; plain http is taken only for this computer "
            "(localhost, 127.0.0.1 or ::1)"
        )
    if "@" in parts.netloc:
        raise ConfigError(
            "the provider URL must not hold a user or a password; store the key in the secret "
            "store and give --provider-key-secret"
        )
    if parts.query or parts.fragment or "?" in value or "#" in value:
        raise ConfigError("the provider URL must not have a query or a fragment")
    return value


def check_secret_ref(value: str) -> str:
    """A secret-store reference: ``NAME`` (a secret of the father bot) or ``BOT/NAME``."""
    if _SECRET_REF.fullmatch(value) is None:
        raise ConfigError(
            "--provider-key-secret names a secret of the store, not a key: NAME or BOT/NAME, "
            "such as OLLAMA_API_KEY (stored with: vth bots secrets set father OLLAMA_API_KEY)"
        )
    return value


@dataclass(frozen=True)
class CustomProvider:
    """The OpenAI-compatible endpoint a harness uses for the models ``<name>/<id>``.

    ``key_secret`` names a secret of the bot secret store (``NAME`` or ``BOT/NAME``); the key
    itself is never in ``harnesses.json``.
    """

    name: str
    base_url: str
    key_secret: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "base_url": self.base_url, "key_secret": self.key_secret}

    @classmethod
    def from_dict(cls, data: Any) -> CustomProvider:
        if not isinstance(data, dict):
            raise ConfigError("custom_provider must be a JSON object")
        name, url, ref = data.get("name"), data.get("base_url"), data.get("key_secret")
        if not isinstance(name, str) or not isinstance(url, str):
            raise ConfigError("custom_provider needs a name and a base_url")
        if ref is not None and not isinstance(ref, str):
            raise ConfigError("custom_provider key_secret must be text")
        return cls(
            check_provider_name(name),
            check_base_url(url),
            check_secret_ref(ref) if ref else None,
        )


@dataclass
class HarnessConfig:
    """Configuration for an individual agent harness."""

    path: str | None = None
    enabled: bool = True
    default_model: str = ""
    extra_args: list[str] = field(default_factory=list)
    #: The folder the harness is installed in or keeps its settings in (Spec 29 section 3 rule 6).
    home: str | None = None
    #: The effort (reasoning level) a new chat session starts with; empty: the harness's own.
    default_effort: str = ""
    #: The endpoint of the models ``<name>/<id>`` (Spec 29 section 2.4); None: none.
    custom_provider: CustomProvider | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "path": self.path,
            "enabled": self.enabled,
            "default_model": self.default_model,
            "extra_args": self.extra_args,
        }
        if self.default_effort:
            data["default_effort"] = self.default_effort
        if self.home is not None:
            data["home"] = self.home
        if self.custom_provider is not None:
            data["custom_provider"] = self.custom_provider.to_dict()
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HarnessConfig:
        return cls(
            path=data.get("path"),
            enabled=bool(data.get("enabled", True)),
            default_model=str(data.get("default_model", "")),
            extra_args=list(data.get("extra_args") or []),
            home=str(data["home"]) if data.get("home") else None,
            default_effort=str(data.get("default_effort") or ""),
            custom_provider=(
                CustomProvider.from_dict(data["custom_provider"])
                if data.get("custom_provider") is not None
                else None
            ),
        )


@dataclass
class ChatConfig:
    """Overall chat configuration file structure."""

    harnesses: dict[str, HarnessConfig] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "harnesses": {k: v.to_dict() for k, v in self.harnesses.items()},
        }


@dataclass(frozen=True)
class HarnessInfo:
    """Discovered and configured state of a harness."""

    name: str
    display_name: str
    status: str  # ready | not_detected | disabled | planned
    detected: bool
    path: str | None
    version: str | None
    enabled: bool
    default_model: str
    extra_args: list[str]
    login_hint: str | None = None
    last_turn: dict[str, Any] | None = None
    meta: dict[str, Any] = field(default_factory=dict)  # harness_meta.meta
    custom_provider: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "status": self.status,
            "detected": self.detected,
            "path": self.path,
            "version": self.version,
            "enabled": self.enabled,
            "default_model": self.default_model,
            "extra_args": self.extra_args,
            "custom_provider": self.custom_provider,
            "login_hint": self.login_hint,
            "last_turn": self.last_turn,
            **self.meta,
        }


def load_config(config_path: Path) -> ChatConfig:
    """Load harnesses.json, raising ConfigError on invalid JSON."""
    if not config_path.exists():
        return ChatConfig()

    try:
        content = config_path.read_text(encoding="utf-8")
        if not content.strip():
            return ChatConfig()
        raw = json.loads(content)
    except Exception as exc:
        raise ConfigError(
            f"Invalid harness configuration file: {config_path}. Fix or remove the file."
        ) from exc

    if not isinstance(raw, dict):
        raise ConfigError(
            f"Invalid harness configuration file: {config_path}. Expected a JSON object."
        )

    harnesses_raw = raw.get("harnesses", {})
    if not isinstance(harnesses_raw, dict):
        raise ConfigError(
            f"Invalid harness configuration file: {config_path}. 'harnesses' must be a JSON object."
        )

    parsed: dict[str, HarnessConfig] = {}
    for name, item in harnesses_raw.items():
        if isinstance(item, dict):
            parsed[name] = HarnessConfig.from_dict(item)

    return ChatConfig(harnesses=parsed)


def save_config(config_path: Path, config: ChatConfig) -> None:
    """Save harnesses.json atomically."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = config_path.with_name(f"{config_path.name}.tmp.{os.getpid()}")
    try:
        tmp_path.write_text(json.dumps(config.to_dict(), indent=2), encoding="utf-8")
        tmp_path.replace(config_path)
    except Exception as exc:
        if tmp_path.exists():
            with contextlib.suppress(Exception):
                tmp_path.unlink()
        raise ConfigError(f"Failed to save harness config to {config_path}: {exc}") from exc


#: The variable each harness reads for its own settings folder.
HOME_VARIABLES: dict[str, str] = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}
#: Where, inside a harness home, its program may be (the first existing file wins).
_HOME_SUBFOLDERS = (
    "bin",
    "local",
    ".local/bin",
    "local/node_modules/.bin",
    "node_modules/.bin",
    "",
)


def home_variable_name(harness: str) -> str:
    """``VT_<NAME>_HOME``: the variable that sets a harness home, for claude."""
    return "VT_" + re.sub(r"[^A-Za-z0-9]", "_", harness).upper() + "_HOME"


def harness_home(harness: str, h_cfg: HarnessConfig | None) -> Path | None:
    """The home folder of a harness: ``VT_<NAME>_HOME`` wins over ``home`` in harnesses.json."""
    raw = os.environ.get(home_variable_name(harness), "").strip()
    if not raw and h_cfg is not None and h_cfg.home:
        raw = h_cfg.home.strip()
    return Path(raw).expanduser() if raw else None


def home_candidates(binary_names: list[str], home: Path) -> list[Path]:
    """The files inside ``home`` that may be the program, most specific folder first."""
    names = list(binary_names)
    if sys.platform == "win32":
        names += [f"{n}{ext}" for n in binary_names for ext in (".exe", ".cmd")]
    return [home / sub / name if sub else home / name for sub in _HOME_SUBFOLDERS for name in names]


def detect_harness(driver: Driver, h_cfg: HarnessConfig | None) -> tuple[str | None, str | None]:
    """Path and version of a harness: its own detection first, then the program inside its home.

    A configured ``path`` still wins. The home is only searched when nothing else found the
    program, so a person with the program on ``PATH`` sees no change.
    """
    path, version = driver.detect(configured_path=h_cfg.path if h_cfg else None)
    if path is not None:
        return path, version
    home = harness_home(driver.name, h_cfg)
    if home is None or not home.is_dir():
        return None, None
    for candidate in home_candidates(list(driver.binary_names), home):
        if candidate.is_file():
            found, found_version = driver.detect(configured_path=str(candidate))
            if found is not None:
                return found, found_version
    return None, None


def harness_environment(harness: str, h_cfg: HarnessConfig | None) -> dict[str, str]:
    """The variables a harness process gets for its home folder (none when no home is set)."""
    home = harness_home(harness, h_cfg)
    variable = HOME_VARIABLES.get(harness)
    if home is None or variable is None:
        return {}
    return {variable: str(home)}


def get_driver(name: str) -> Driver:
    """Retrieve driver by harness name."""
    driver = KNOWN_DRIVERS.get(name)
    if driver is None:
        raise ConfigError(
            f"Unknown harness '{name}'. Available: {', '.join(sorted(KNOWN_DRIVERS))}."
        )
    return driver


def list_harnesses(
    config: ChatConfig, turns: dict[str, dict[str, Any]] | None = None, home: Path | None = None
) -> list[HarnessInfo]:
    """List all known harnesses with detection and configuration status.

    ``turns`` (from ``load_turns``) fills each row's ``last_turn``; without it every one is null.
    ``home`` adds the fields of ``harness_meta`` (models from its cache).
    """
    turns = turns or {}
    result: list[HarnessInfo] = []
    for name, driver in KNOWN_DRIVERS.items():
        h_cfg = config.harnesses.get(name)
        enabled = h_cfg.enabled if h_cfg else True
        extra_args = h_cfg.extra_args if h_cfg else []
        is_planned = isinstance(driver, PlannedDriver)
        path, version = detect_harness(driver, h_cfg)
        detected = path is not None
        if h_cfg and h_cfg.default_model:
            default_model = h_cfg.default_model
        elif path is not None and driver.live_default:
            default_model = driver.default_model_for(path, ask=False)
        else:
            default_model = getattr(driver, "default_model", "")

        if is_planned:
            status = "planned"
        elif not detected:
            status = "not_detected"
        elif not enabled:
            status = "disabled"
        else:
            status = "ready"

        result.append(
            HarnessInfo(
                name=name,
                display_name=driver.display_name,
                status=status,
                detected=detected,
                path=path,
                version=version,
                enabled=enabled,
                default_model=default_model,
                extra_args=extra_args,
                login_hint=LOGIN_HINTS.get(name),
                last_turn=turns.get(name),
                meta=_meta(driver, status, path, version, turns.get(name), h_cfg, home),
                custom_provider=_provider_row(h_cfg),
            )
        )
    return result


def _provider_row(h_cfg: HarnessConfig | None) -> dict[str, Any] | None:
    if h_cfg is None or h_cfg.custom_provider is None:
        return None
    return h_cfg.custom_provider.to_dict()


def provider_endpoint(
    home: Path, h_cfg: HarnessConfig | None, model: str | None, environ: Mapping[str, str]
) -> ProviderEndpoint | None:
    """The custom provider of a turn on ``model``, its key read from the secret store.

    None unless the harness has a custom provider and ``model`` is one of its (``<name>/<id>``),
    so a turn on another model reads no secret. A missing secret, or one that does not decrypt,
    is ``SECRET_MISSING`` before the harness runs. ``environ`` gives ``VT_BOT_SECRETS_KEY`` when
    the key is not in its file.
    """
    if h_cfg is None or h_cfg.custom_provider is None:
        return None
    provider = h_cfg.custom_provider
    if not (model or "").startswith(f"{provider.name}/"):
        return None
    if provider.key_secret is None:
        return ProviderEndpoint(provider.name, provider.base_url)
    from vector_trading.services.bots.model import FATHER_ID
    from vector_trading.services.bots.secrets import BotSecrets

    bot, _, name = provider.key_secret.rpartition("/")
    secrets = BotSecrets(home, lambda: datetime.now(UTC), env=environ)
    key = secrets.get(bot or FATHER_ID, name)
    return ProviderEndpoint(provider.name, provider.base_url, key)


def _set_provider(
    driver: Driver,
    h_cfg: HarnessConfig,
    name: str | None,
    url: str | None,
    key_secret: str | None,
) -> None:
    """Apply ``--provider-name``, ``--provider-url`` and ``--provider-key-secret``.

    An empty name removes the provider; an empty key secret removes the reference.
    """
    if name is None and url is None and key_secret is None:
        return
    if not driver.accepts_provider:
        takers = sorted(n for n, d in KNOWN_DRIVERS.items() if d.accepts_provider)
        raise ConfigError(
            f"harness '{driver.name}' takes no custom provider; {', '.join(takers)} does"
        )
    if name is not None and not name.strip():
        if url or key_secret:
            raise ConfigError("an empty --provider-name removes the provider; give no URL or key")
        h_cfg.custom_provider = None
        return
    current = h_cfg.custom_provider
    new_name = name.strip() if name is not None else (current.name if current else None)
    new_url = url.strip() if url is not None else (current.base_url if current else None)
    if key_secret is not None:
        new_ref: str | None = key_secret.strip() or None
    else:
        new_ref = current.key_secret if current else None
    if not new_name or not new_url:
        raise ConfigError(
            "a custom provider needs both --provider-name NAME and --provider-url URL"
        )
    h_cfg.custom_provider = CustomProvider(
        check_provider_name(new_name),
        check_base_url(new_url),
        check_secret_ref(new_ref) if new_ref else None,
    )


def _meta(*args: Any) -> dict[str, Any]:
    from vector_trading.services.chat import harness_meta  # it imports this module

    return harness_meta.row_meta(*args)


def check_argv_value(value: str | None, label: str) -> None:
    """Refuse a model or reasoning value that a harness would read as one of its own flags.

    The value becomes a word of the harness's command line (``--model VALUE``), so it must not
    start with ``-``, the rule bots and schedules already have (Spec 31 section 2.3). The message
    does not repeat the value.
    """
    if value is not None and value.startswith("-"):
        raise ConfigError(
            f"{label} must not start with '-': the harness would read it as one of its own flags"
        )


def update_harness_config(
    config_path: Path,
    name: str,
    path: str | None = None,
    model: str | None = None,
    enabled: bool | None = None,
    extra_args: list[str] | None = None,
    home: str | None = None,
    effort: str | None = None,
    provider_name: str | None = None,
    provider_url: str | None = None,
    provider_key_secret: str | None = None,
) -> HarnessInfo:
    """Update settings for a harness and persist to harnesses.json.

    An empty ``home`` or ``effort`` removes the setting; an empty ``provider_name`` removes the
    custom provider (``_set_provider``)."""
    check_argv_value(model, "--model")
    check_argv_value(effort, "--effort")
    driver = get_driver(name)
    cfg = load_config(config_path)
    h_cfg = cfg.harnesses.get(name, HarnessConfig())

    if path is not None:
        h_cfg.path = path.strip() if path.strip() else None
    if model is not None:
        h_cfg.default_model = model.strip()
    if enabled is not None:
        h_cfg.enabled = enabled
    if extra_args is not None:
        h_cfg.extra_args = extra_args
    if home is not None:
        h_cfg.home = home.strip() or None
    if effort is not None:
        h_cfg.default_effort = effort.strip()
    _set_provider(driver, h_cfg, provider_name, provider_url, provider_key_secret)

    cfg.harnesses[name] = h_cfg
    save_config(config_path, cfg)

    # Re-evaluate status
    resolved_path, version = detect_harness(driver, h_cfg)
    detected = resolved_path is not None
    is_planned = isinstance(driver, PlannedDriver)

    if is_planned:
        status = "planned"
    elif not detected:
        status = "not_detected"
    elif not h_cfg.enabled:
        status = "disabled"
    else:
        status = "ready"

    return HarnessInfo(
        name=name,
        display_name=driver.display_name,
        status=status,
        detected=detected,
        path=resolved_path,
        version=version,
        enabled=h_cfg.enabled,
        default_model=h_cfg.default_model
        or (
            driver.default_model_for(resolved_path, ask=False)
            if resolved_path is not None and driver.live_default
            else getattr(driver, "default_model", "")
        ),
        extra_args=h_cfg.extra_args,
        login_hint=LOGIN_HINTS.get(name),
        last_turn=(turn := _read_turns(config_path.with_name(STATUS_FILE)).get(name)),
        meta=_meta(driver, status, resolved_path, version, turn, h_cfg, config_path.parent.parent),
        custom_provider=_provider_row(h_cfg),
    )
