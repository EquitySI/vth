"""The alerts of a live session: it waits, it is back, it stopped (Spec 30 section 14, LIV-R20).

:class:`LiveAlerts` is the ``on_change`` of a runner (Spec 33 section 14.9). It turns each
:class:`~vector_trading.services.live_session_base.Change` into at most one alert and never fails
its caller. It decides nothing, asks no venue and sends nothing: the alert is a row of the home's
store.

A wait for the venue or for the feed is told once it has lasted :data:`TOLD_AFTER`. A change comes
only when a wait begins, so a thread looks at the clock meanwhile. A wait for a sign-in is told at
once by ``needs_sign_in``, which the store raises once per lost sign-in, whoever finds it lost.

The texts are fixed sentences. The one that is not, the message of a stop, is the session's own
(``services.live_session`` keeps every word of a venue out of it).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final, NamedTuple

from vector_trading.connectors.auth import AccountAlert
from vector_trading.connectors.credentials import AccountDocument
from vector_trading.connectors.service import AccountRef
from vector_trading.services.alert_check import connector_alerts
from vector_trading.services.alerts import MESSAGE_LIMIT, AlertStore, clean
from vector_trading.services.live_session_base import STOPPED, Change, Files

__all__ = ["LOOK_SECONDS", "TOLD_AFTER", "LiveAlerts"]

log = logging.getLogger(__name__)

#: How long a session waits for its venue or its feed before the person is told.
TOLD_AFTER: Final = timedelta(minutes=5)
#: How often a wait is looked at.
LOOK_SECONDS: Final = 5.0
#: What a wait is for. An order is settled by asking the venue, so both are one wait for it.
_FOR: Final = {"VENUE": "venue", "SETTLING": "venue", "FEED": "feed"}
_NOBODY: Final = (
    "Its process was ended, or its request cannot be read; nobody asked vth to stop it."
)


class _Wait(NamedTuple):
    """What the session waits for, and the change it began with."""

    what: str
    began: Change


class LiveAlerts:
    """Tells the person of each change of one account's session, once.

    ``asked`` says whether a person or a bot asked for the stop that just happened; ``document``
    reads the stored account.
    """

    def __init__(
        self,
        alerts: AlertStore,
        home: Path,
        ref: AccountRef,
        clock: Callable[[], datetime],
        *,
        asked: Callable[[], bool],
        document: Callable[[], AccountDocument | None],
        look_every: float = LOOK_SECONDS,
    ) -> None:
        self._alerts, self._clock, self._ref = alerts, clock, ref
        self._files = Files(home, ref)
        self._asked, self._document, self._look_every = asked, document, look_every
        self._lock = threading.Lock()
        self._over = threading.Event()
        self._thread: threading.Thread | None = None
        #: The wait that nobody was told of yet.
        self._wait: _Wait | None = None
        #: What the session waits for now, told or not.
        self._what: str | None = None
        #: Whether the person knows that the session waits: then its return is news too.
        self._told = False

    def __call__(self, change: Change) -> None:
        """One change. Whatever goes wrong here is logged and stays here."""
        try:
            with self._lock:
                if change.kind == "waiting":
                    self._waits(change)
                elif change.kind == "back":
                    self._back(change)
                else:
                    self._stopped(change)
        except Exception as exc:
            log.warning("a change of %s raised no alert: %s", self._ref.key, type(exc).__name__)

    # -- the wait --

    def _waits(self, change: Change) -> None:
        what = _FOR.get(change.reason or "")
        if what is not None and what == self._what:
            return  # the same wait goes on under its other name
        self._what, self._wait = what, None
        if what is not None:
            self._wait = _Wait(what, change)
            if self._thread is None:
                self._thread = threading.Thread(target=self._watch, name="live-alerts", daemon=True)
                self._thread.start()
        elif change.reason == "SIGN_IN":
            self._told = True
            self._needs_sign_in(change)

    def _watch(self) -> None:
        while not self._over.wait(self._look_every):
            self.look()

    def look(self) -> None:
        """Tell of the wait once it has lasted long enough."""
        try:
            with self._lock:
                wait = self._wait
                if wait is None or self._clock() - wait.began.at < TOLD_AFTER:
                    return
                self._wait, self._told = None, True
                self._waiting(wait)
        except Exception as exc:
            log.warning("the wait of %s raised no alert: %s", self._ref.key, type(exc).__name__)

    def _waiting(self, wait: _Wait) -> None:
        state = self._state()
        since = f"{wait.began.at.astimezone(UTC):%H:%M} UTC"
        if wait.what == "feed":
            of = f" of {state['dataset']}" if state.get("dataset") else ""
            message = f"No new bar{of} since {since}. Check: vth data follow --list"
        else:
            message = (
                f"The venue has not answered since {since}. Nothing is sent. The session goes on "
                "by itself when it answers, and ends after 24 hours."
            )
        reason = {"reason": wait.began.reason}
        self._record("live_session_waiting", "warning", "waits", message, reason, state)

    def _needs_sign_in(self, change: Change) -> None:
        document = self._document()
        if document is None:
            return
        live = document.has_live_session(change.at)
        connector_alerts(self._alerts)(
            AccountAlert(
                "needs_sign_in",
                self._ref.key,
                document.environment,
                cause="required" if live else "expired",
                signed_in_at=document.authenticated_at,
            )
        )

    # -- the return and the end --

    def _back(self, change: Change) -> None:
        told = self._told or change.reason == "RESTART"
        self._what, self._wait, self._told = None, None, False
        if told:
            message = (
                f"The session came back at {change.at.astimezone(UTC):%H:%M} UTC. Bars that closed "
                "meanwhile were not traded."
            )
            reason = {"reason": change.reason}
            self._record("live_session_back", "info", "trades again", message, reason)

    def _stopped(self, change: Change) -> None:
        self._what, self._wait, self._told = None, None, False
        self._over.set()
        said = change.message
        if change.code == STOPPED:
            if self._asked():
                return
            said = _NOBODY
        how = f"Code {change.code}. Start it again with vth live start {self._ref.key}"
        room = max(MESSAGE_LIMIT - len(how) - 1, 0)
        message = f"{clean(said, room)} {how}" if room > 3 else how
        code = {"code": change.code}
        self._record("live_session_stopped", "critical", "stopped", message, code)

    # -- the alert --

    def _state(self) -> Mapping[str, Any]:
        """The session's state file; an alert goes out without it when it cannot be read."""
        try:
            return self._files.read() or {}
        except Exception:
            return {}

    def _record(
        self,
        kind: str,
        severity: str,
        did: str,
        message: str,
        why: Mapping[str, str | None],
        state: Mapping[str, Any] | None = None,
    ) -> None:
        key = self._ref.key
        state = self._state() if state is None else state
        details = {
            "account": key,
            "session": state.get("session"),
            **why,
            "bar": (state.get("bar") or {}).get("at"),
        }
        link = f"/live/accounts?account={key}"
        self._alerts.record(kind, severity, key, key, link, f"{key} {did}", message, details)
