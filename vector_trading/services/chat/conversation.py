"""The harness conversation of one chat turn: kept when the turn is stopped or fails.

A driver tells the id as soon as its harness names it (``SendRequest.on_conversation``).
``Conversation`` passes the driver's events on, and ``keep`` stores that id for a turn that did not
end well, so the next message resumes the conversation and not a new one without the history
(Spec 29 section 6).
"""

from __future__ import annotations

import contextlib
import dataclasses
from collections.abc import Iterator
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers.base import Driver, SendRequest
from vector_trading.services.chat.records import Session
from vector_trading.services.chat.store import ChatStore

__all__ = ["Conversation"]


class Conversation:
    """The conversation one turn of ``session`` opens or resumes."""

    def __init__(self, store: ChatStore, session: Session, driver: Driver) -> None:
        self._store = store
        self._session = session
        self._driver = driver
        self._resumed = session.conversation_id
        self._opened: str | None = None

    def _open(self, conversation_id: str) -> None:
        self._opened = conversation_id

    def events(self, binary_path: str, request: SendRequest) -> Iterator[dict[str, Any]]:
        """The driver's events of the turn.

        A harness may refuse the conversation of a cut-off turn. That reads as a failure before
        the harness named any conversation and before its first event. The message then goes to a
        new conversation, after a notice that says so. A conversation that once ended a turn well
        is never given up this way: its history is worth more than one failed turn.
        """
        request = dataclasses.replace(request, on_conversation=self._open)
        silent = True
        try:
            with self._send(binary_path, request) as sent:
                for event in sent:
                    silent = False
                    yield event
            return
        except ConfigError:
            refused = silent and self._opened is None and self._session.conversation_cut
            if not refused or request.conversation_id is None:
                raise
        # Said with the first event: a second try that fails at once had another cause.
        notice = {
            "event": "notice",
            "message": (
                f"{self._driver.display_name} did not open the conversation of the stopped turn, "
                "so this message starts a new conversation: it does not see the earlier messages"
            ),
        }
        request = dataclasses.replace(request, conversation_id=None)
        with self._send(binary_path, request) as sent:
            for event in sent:
                if self._resumed is not None:
                    self._resumed = None  # the old conversation is given up only once it is said
                    yield notice
                yield event

    def _send(self, binary_path: str, request: SendRequest) -> contextlib.closing[Any]:
        """The driver's events; leaving the block ends the driver, whoever stopped reading."""
        events: Any = self._driver.send(binary_path, request)
        return contextlib.closing(events)

    def keep(self) -> None:
        """Store the conversation a turn that was stopped or failed started.

        A turn that resumed one changes nothing: the session has its id already.
        """
        if self._resumed is None and self._opened is not None:
            self._store.keep_conversation(self._session, self._opened)
