"""The records of the chat store: sessions, messages and the defaults of a Home session."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

__all__ = ["HOME_TITLE", "HomeDefaults", "Message", "Session", "parse_stamp", "stamp"]

HOME_TITLE = "Home"


def stamp(moment: datetime) -> str:
    """A UTC second-resolution timestamp, ``YYYY-MM-DDTHH:MM:SSZ``."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_stamp(value: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


@dataclass(frozen=True)
class HomeDefaults:
    """The harness, model and reasoning a new Home session starts with."""

    harness: str
    model: str
    reasoning: str | None = None


@dataclass(frozen=True)
class Session:
    """A chat session with an agent CLI harness."""

    id: str
    harness: str
    model: str
    conversation_id: str | None
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0
    reasoning: str | None = None
    bot_id: str | None = None
    schedule_id: str | None = None
    home: bool = False
    home_until: str | None = None
    #: The conversation was left by a turn that was stopped or failed, and no turn on it has
    #: ended well since. vth's own mark, never shown (Spec 29 section 6).
    conversation_cut: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "harness": self.harness,
            "model": self.model,
            "reasoning": self.reasoning,
            "conversation_id": self.conversation_id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "message_count": self.message_count,
            "bot_id": self.bot_id,
            "home": self.home,
            "home_until": self.home_until,
            "schedule_id": self.schedule_id,
        }


@dataclass(frozen=True)
class Message:
    """A single message within a chat session."""

    id: str
    session_id: str
    role: str
    content: str
    created_at: str
    usage: dict[str, Any] | None = None
    harness: str | None = None
    model: str | None = None
    context: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "session_id": self.session_id,
            "role": self.role,
            "content": self.content,
            "created_at": self.created_at,
            "usage": self.usage,
            "harness": self.harness,
            "model": self.model,
            "context": self.context,
        }
