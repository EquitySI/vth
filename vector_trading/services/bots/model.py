"""The ``bot.json`` model, validation and serialisation (Spec 31 section 2.3)."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from vector_trading.services.bots.errors import BotInvalid, BotNotFound
from vector_trading.services.bots.ids import check_bot_id
from vector_trading.services.chat.harness_contract import is_harness_name
from vector_trading.services.chat.harness_registry import choosable, is_choosable

SCHEMA: Final = "vt.bot.v1"
FATHER_ID: Final = "father"

MAX_NAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 500
MAX_MODEL_LENGTH = 200
MAX_REASONING_LENGTH = 32
MAX_EXTRA_ARGS = 16
MAX_EXTRA_ARG_LENGTH = 256

_TOP_LEVEL_FIELDS = frozenset(
    {
        "schema",
        "id",
        "name",
        "description",
        "kind",
        "enabled",
        "harness",
        "platform_access",
        "created_at",
        "updated_at",
    }
)
_HARNESS_FIELDS = frozenset({"name", "model", "reasoning", "extra_args"})
_TIMESTAMP_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z", re.ASCII)
_SECRET_RE = re.compile(r"(?i)(api[_-]?key|secret|password|passwd|token)\s*=")
_SECRET_PREFIXES = ("sk-", "xoxb-", "xoxp-", "ghp_", "github_pat_", "AKIA")
_SECRET_MESSAGE = (
    "extra arguments must not carry secrets; configure keys in the harness's own settings"  # noqa: S105
)


@dataclass
class HarnessSettings:
    """The harness choice of a bot (Spec 31 section 2.3)."""

    name: str | None = None
    model: str | None = None
    reasoning: str | None = None
    extra_args: list[str] = field(default_factory=list)


@dataclass
class Bot:
    """A loaded ``bot.json`` (Spec 31 section 2.3)."""

    id: str
    name: str
    description: str
    kind: str
    enabled: bool
    harness: HarnessSettings
    platform_access: str
    created_at: str
    updated_at: str


def _field_error(message: str, key: str) -> BotInvalid:
    return BotInvalid(message, reason="field", field=key)


def check_name(value: object) -> str:
    """Validate a display name and return it trimmed (Spec 31 section 2.2)."""
    if not isinstance(value, str):
        raise _field_error("a bot name must be text", "name")
    name = value.strip()
    if not 1 <= len(name) <= MAX_NAME_LENGTH:
        raise _field_error(
            f"invalid bot name: use 1 to {MAX_NAME_LENGTH} characters after trimming", "name"
        )
    if any(unicodedata.category(char) == "Cc" for char in name):
        raise _field_error("invalid bot name: control characters are not allowed", "name")
    return name


def check_description(value: object) -> str:
    """Validate a description (Spec 31 section 2.2)."""
    if not isinstance(value, str):
        raise _field_error("a bot description must be text", "description")
    if len(value) > MAX_DESCRIPTION_LENGTH:
        raise _field_error(
            f"invalid description: use at most {MAX_DESCRIPTION_LENGTH} characters", "description"
        )
    if any(unicodedata.category(char) == "Cc" and char != "\n" for char in value):
        raise _field_error(
            "invalid description: control characters other than newlines are not allowed",
            "description",
        )
    return value


def check_harness_name(value: object) -> str | None:
    """Validate a new ``harness.name``: an installed harness or one of the list of the core (Spec 31
    sections 2.3 and 29)."""
    if value is None:
        return None
    if isinstance(value, str) and is_choosable(value):
        return value
    available = ", ".join(choosable())
    raise BotInvalid(f"unknown harness {value!r}; use one of {available}", reason="harness")


def _stored_harness_name(value: object) -> str | None:
    """A stored ``harness.name``. One whose plugin is not installed is read and kept."""
    if value is None or is_harness_name(value):
        return value  # type: ignore[return-value]
    raise BotInvalid("harness name must be lower-case letters, digits and '-'", reason="harness")


def check_harness_model(value: object) -> str | None:
    """Validate ``harness.model`` (Spec 31 section 2.3)."""
    if value is None:
        return None
    if isinstance(value, str) and 1 <= len(value) <= MAX_MODEL_LENGTH and not value.startswith("-"):
        return value
    raise _field_error(
        f"invalid harness model: use 1 to {MAX_MODEL_LENGTH} characters not starting with '-'",
        "model",
    )


def check_harness_reasoning(value: object) -> str | None:
    """Validate ``harness.reasoning`` (Spec 31 section 2.3)."""
    if value is None:
        return None
    if (
        isinstance(value, str)
        and 1 <= len(value) <= MAX_REASONING_LENGTH
        and not value.startswith("-")
    ):
        return value
    raise _field_error(
        f"invalid harness reasoning: use 1 to {MAX_REASONING_LENGTH} characters "
        "not starting with '-'",
        "reasoning",
    )


def _looks_like_secret(value: str) -> bool:
    return _SECRET_RE.search(value) is not None or value.startswith(_SECRET_PREFIXES)


def check_extra_args(values: Sequence[object] | None) -> list[str]:
    """Validate ``harness.extra_args`` (Spec 31 sections 2.3 and 12.2)."""
    if values is None:
        return []
    if isinstance(values, str) or not isinstance(values, Sequence):
        raise _field_error("extra arguments must be a list of text values", "extra_args")
    if len(values) > MAX_EXTRA_ARGS:
        raise _field_error(
            f"too many extra arguments: at most {MAX_EXTRA_ARGS} are allowed", "extra_args"
        )
    checked: list[str] = []
    for value in values:
        if not isinstance(value, str) or len(value) > MAX_EXTRA_ARG_LENGTH:
            raise _field_error(
                f"invalid extra argument: use text of at most {MAX_EXTRA_ARG_LENGTH} characters",
                "extra_args",
            )
        if _looks_like_secret(value):
            raise BotInvalid(_SECRET_MESSAGE, reason="secret")
        checked.append(value)
    return checked


def check_platform_access(value: object) -> str:
    """Validate ``platform_access`` (Spec 31 section 2.3)."""
    if isinstance(value, str) and value in ("read", "none"):
        return value
    raise _field_error("invalid platform access: use 'read' or 'none'", "platform_access")


def check_timestamp(value: object, key: str) -> str:
    """Validate a UTC ``YYYY-MM-DDTHH:MM:SSZ`` timestamp (Spec 31 section 2.3)."""
    if isinstance(value, str) and _TIMESTAMP_RE.match(value) is not None:
        try:
            datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        except ValueError:
            pass
        else:
            return value
    raise _field_error(f"invalid {key}: use UTC YYYY-MM-DDTHH:MM:SSZ", key)


def _require(payload: dict[str, Any], key: str, bot_id: str) -> Any:
    if key not in payload:
        raise _field_error(f"bot '{bot_id}' is missing the field '{key}'", key)
    return payload[key]


def _parse_harness(bot_id: str, value: object) -> HarnessSettings:
    if not isinstance(value, dict):
        raise _field_error(f"bot '{bot_id}' has an invalid 'harness' field", "harness")
    harness: dict[str, Any] = value
    unknown = sorted(set(harness) - _HARNESS_FIELDS)
    if unknown:
        raise _field_error(f"bot '{bot_id}' has an unknown field '{unknown[0]}'", unknown[0])
    for key in ("name", "model", "reasoning", "extra_args"):
        if key not in harness:
            raise _field_error(f"bot '{bot_id}' is missing the field '{key}'", key)
    return HarnessSettings(
        name=_stored_harness_name(harness["name"]),
        model=check_harness_model(harness["model"]),
        reasoning=check_harness_reasoning(harness["reasoning"]),
        extra_args=check_extra_args(harness["extra_args"]),
    )


def _bot_from_payload(bot_id: str, payload: dict[str, Any]) -> Bot:
    schema = payload.get("schema")
    if schema != SCHEMA:
        shown = schema if isinstance(schema, str) else json.dumps(schema)
        raise BotInvalid(
            f"bot '{bot_id}' was written by a newer Vector Trading Harness (schema {shown})",
            reason="version",
        )
    unknown = sorted(set(payload) - _TOP_LEVEL_FIELDS)
    if unknown:
        raise _field_error(f"bot '{bot_id}' has an unknown field '{unknown[0]}'", unknown[0])

    stored_id = _require(payload, "id", bot_id)
    if stored_id != bot_id:
        raise BotInvalid(
            f"bot.json id {stored_id!r} does not match the directory '{bot_id}'", reason="id"
        )
    name = check_name(_require(payload, "name", bot_id))
    description = check_description(_require(payload, "description", bot_id))
    expected_kind = "father" if bot_id == FATHER_ID else "bot"
    kind = _require(payload, "kind", bot_id)
    if kind != expected_kind:
        raise _field_error(f"bot '{bot_id}' must have kind '{expected_kind}'", "kind")
    enabled = _require(payload, "enabled", bot_id)
    if not isinstance(enabled, bool):
        raise _field_error(f"bot '{bot_id}' must have a true or false 'enabled' field", "enabled")
    if bot_id == FATHER_ID and not enabled:
        raise _field_error("the chief of staff is always enabled", "enabled")
    harness = _parse_harness(bot_id, _require(payload, "harness", bot_id))
    platform_access = check_platform_access(payload.get("platform_access", "read"))
    if bot_id == FATHER_ID and platform_access != "read":
        raise _field_error(
            "the chief of staff always has platform access 'read'", "platform_access"
        )
    created_at = check_timestamp(_require(payload, "created_at", bot_id), "created_at")
    updated_at = check_timestamp(_require(payload, "updated_at", bot_id), "updated_at")
    return Bot(
        id=bot_id,
        name=name,
        description=description,
        kind=expected_kind,
        enabled=enabled,
        harness=harness,
        platform_access=platform_access,
        created_at=created_at,
        updated_at=updated_at,
    )


def load_bot(directory: Path) -> Bot:
    """Load and validate ``<directory>/bot.json`` (Spec 31 section 2.3).

    ``directory`` is the bot directory; its name is the bot id. A missing file is
    :class:`BotNotFound`; unreadable or invalid content is :class:`BotInvalid`.
    """
    bot_id = directory.name
    check_bot_id(bot_id, creating=False)
    path = directory / "bot.json"
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise BotNotFound(f"bot '{bot_id}' not found") from None
    except OSError as exc:
        raise BotInvalid(f"bot '{bot_id}' has an unreadable bot.json", reason="json") from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BotInvalid(f"bot '{bot_id}' has an invalid bot.json", reason="json") from exc
    if not isinstance(payload, dict):
        raise BotInvalid(f"bot '{bot_id}' has an invalid bot.json", reason="json")
    return _bot_from_payload(bot_id, payload)


def dump_bot(bot: Bot) -> bytes:
    """Serialise a bot with the key order of Spec 31 section 2.3."""
    payload = {
        "schema": SCHEMA,
        "id": bot.id,
        "name": bot.name,
        "description": bot.description,
        "kind": bot.kind,
        "enabled": bot.enabled,
        "harness": {
            "name": bot.harness.name,
            "model": bot.harness.model,
            "reasoning": bot.harness.reasoning,
            "extra_args": list(bot.harness.extra_args),
        },
        "platform_access": bot.platform_access,
        "created_at": bot.created_at,
        "updated_at": bot.updated_at,
    }
    return (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


__all__ = [
    "FATHER_ID",
    "MAX_DESCRIPTION_LENGTH",
    "MAX_EXTRA_ARGS",
    "MAX_EXTRA_ARG_LENGTH",
    "MAX_MODEL_LENGTH",
    "MAX_NAME_LENGTH",
    "MAX_REASONING_LENGTH",
    "SCHEMA",
    "Bot",
    "HarnessSettings",
    "check_description",
    "check_extra_args",
    "check_harness_model",
    "check_harness_name",
    "check_harness_reasoning",
    "check_name",
    "check_platform_access",
    "check_timestamp",
    "dump_bot",
    "load_bot",
]
