"""Parts of the Qwen Code driver: the models of its settings, and the errors it sends as text."""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

__all__ = ["QwenReply", "QwenSettings", "is_error_text", "read_settings"]

logger = logging.getLogger(__name__)

#: How Qwen Code begins the text it sends when the service refused the turn.
ERROR_PREFIX = "[API Error:"

_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")
#: A string, which stays, or a comment, which the settings file may have.
_COMMENT = re.compile(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/', re.DOTALL)


class QwenSettings:
    """The model ids of ``settings.json``. No other value of the file is kept: it can hold
    addresses and keys."""

    def __init__(self, listed: list[str], chosen: str | None, readable: bool = True) -> None:
        #: The model ``model.name`` names, else the first one of the providers.
        self.default = chosen or (listed[0] if listed else None)
        self.models = [chosen, *listed] if chosen and chosen not in listed else listed
        self.readable = readable


def _model_id(value: Any) -> str | None:
    """``value`` as a model id: one word, never an address and never an option."""
    if not isinstance(value, str) or "://" in value:
        return None
    word = value.strip()
    return word if _MODEL_ID.fullmatch(word) else None


def read_settings() -> QwenSettings:
    """The models a person set up in ``~/.qwen/settings.json``."""
    path = Path.home() / ".qwen" / "settings.json"
    try:
        text = path.read_text(encoding="utf-8-sig")
        data = json.loads(_COMMENT.sub(lambda m: m.group(1) or " ", text))
    except FileNotFoundError:
        return QwenSettings([], None)
    except (OSError, ValueError, RecursionError) as exc:
        logger.debug("Could not read Qwen Code's settings: %s", type(exc).__name__)
        return QwenSettings([], None, readable=False)
    if not isinstance(data, dict):
        return QwenSettings([], None, readable=False)
    providers = data.get("modelProviders")
    entries = [
        entry
        for group in (providers.values() if isinstance(providers, dict) else [])
        if isinstance(group, list)
        for entry in group
    ]
    found = [_model_id(entry.get("id")) for entry in entries if isinstance(entry, dict)]
    model = data.get("model")
    chosen = _model_id(model.get("name")) if isinstance(model, dict) else None
    return QwenSettings(list(dict.fromkeys(m for m in found if m)), chosen)


def is_error_text(text: str) -> bool:
    """True for the text Qwen Code sends in place of a reply when the service refused the turn."""
    return text.lstrip().startswith(ERROR_PREFIX)


class QwenReply:
    """The reply of one turn, without the errors Qwen Code first sends as text.

    A text block that starts with ``[API Error:`` waits, with all that follows it, until the turn's
    ``result`` says whether it was an error. The start may come in pieces, so a block is sent on
    as soon as it can no longer be one.
    """

    def __init__(self) -> None:
        self.text = ""
        #: The start of the current block, while it may still become an error.
        self._start: str | None = ""
        self._held: list[str] = []

    @property
    def held(self) -> str:
        """The text that waits for the end of the turn."""
        return "".join(self._held)

    def _send(self, text: str) -> Iterator[dict[str, Any]]:
        if text:
            self.text += text
            yield {"event": "delta", "text": text}

    def block(self) -> Iterator[dict[str, Any]]:
        """A new text block begins."""
        start, self._start = self._start, ""
        if self._held:
            self._held.append(start or "")
        else:
            yield from self._send(start or "")

    def delta(self, text: str) -> Iterator[dict[str, Any]]:
        """A piece of the current block."""
        if self._held:
            self._held.append(text)
        elif self._start is None:
            yield from self._send(text)
        else:
            self._start += text
            begun = self._start.lstrip()
            if begun.startswith(ERROR_PREFIX):
                self._held, self._start = [self._start], None
            elif not ERROR_PREFIX.startswith(begun):
                start, self._start = self._start, None
                yield from self._send(start)

    def whole(self, text: str) -> Iterator[dict[str, Any]]:
        """The text of a CLI that sent no pieces."""
        yield from self._send(text)

    def retry(self) -> None:
        """Qwen Code tries again: what waits belongs to the attempt that failed."""
        self._held, self._start = [], ""

    def done(self) -> Iterator[dict[str, Any]]:
        """The turn ended well: what waits was a reply after all."""
        held, self._held = self.held, []
        yield from self._send(held)
        yield from self.block()
