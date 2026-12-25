"""Parts of the Codex driver: the messages of a turn, and the settings folder codex reads."""

from __future__ import annotations

import json
import logging
import os
import tomllib
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

__all__ = ["CodexReply", "cached_catalog", "codex_home", "configured_model"]

logger = logging.getLogger(__name__)


class CodexReply:
    """The reply of one turn: its messages, each after a blank line.

    A message may come as deltas, as one finished item, or both. A finished item is compared only
    with the text that was streamed for the same item, so nothing is sent twice and a later
    message is never taken for a repeat of an earlier one.
    """

    def __init__(self) -> None:
        self.text = ""
        #: The text streamed for a message that is not finished, by item id ("" without one).
        self._open: dict[str, str] = {}
        self._finished: set[str] = set()

    def _send(self, text: str) -> dict[str, Any]:
        self.text += text
        return {"event": "delta", "text": text}

    def delta(self, text: str, item: str = "") -> Iterator[dict[str, Any]]:
        """A piece of a message."""
        before = self._open.get(item, "")
        self._open[item] = before + text
        yield self._send(f"\n\n{text}" if self.text and not before else text)

    def finished(self, text: str, item: str = "") -> Iterator[dict[str, Any]]:
        """The whole text of a message."""
        if not text or (item and item in self._finished):
            return
        if item:
            self._finished.add(item)
        own = self._open.pop(item, "") if item else ""
        streamed = own or self._open.pop("", "")
        if text.startswith(streamed) and streamed:
            if len(text) > len(streamed):
                yield self._send(text[len(streamed) :])
        elif not own and text.strip() != streamed.strip():
            # Nothing was streamed for it, or pieces without an id that were another message.
            yield self._send(f"\n\n{text}" if self.text else text)


def codex_home(home: Path | None = None, env: Mapping[str, str] | None = None) -> Path:
    """Codex's settings folder: ``home``, else ``CODEX_HOME``, else ``~/.codex``."""
    if home is not None:
        return home
    named = (os.environ if env is None else env).get("CODEX_HOME", "").strip()
    return Path(named) if named else Path.home() / ".codex"


def configured_model(home: Path) -> str | None:
    """The ``model`` of ``config.toml`` in codex's ``home``, when it names one."""
    try:
        data = tomllib.loads((home / "config.toml").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as exc:
        logger.debug("Could not read codex's config.toml: %s", exc)
        return None
    model = data.get("model")
    return model.strip() or None if isinstance(model, str) else None


def cached_catalog(home: Path) -> list[Any]:
    """The models codex itself cached in ``models_cache.json``; empty when there are none."""
    try:
        raw = json.loads((home / "models_cache.json").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError) as exc:
        logger.debug("Could not read codex's models_cache.json: %s", exc)
        return []
    models = raw.get("models") if isinstance(raw, dict) else None
    return models if isinstance(models, list) else []
