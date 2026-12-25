"""The alerts of the live accounts: their words, and the check the server runs every 60 s.

Two producers of Spec 30 section 14.5 live in the connector package, which imports nothing
outside itself: ``ConnectorService.halt`` (``live_halted``) and ``ensure_authenticated``
(``needs_sign_in``, causes ``required`` and ``failed``). Each calls the ``on_alert`` it was given
when the service was built. :func:`connector_alerts` makes that callable: it words the alert and
hands it to :class:`~vector_trading.services.alerts.AlertStore`, which never raises into its
producer.

:func:`scheduled_sign_in` is the alert of a scheduled ``vth connectors auth`` that ends waiting for
a code (Spec 33 section 5.1): one per scheduled run, "DNSE needs your code".
:func:`scheduled_order_refused` is the alert of an agent's scheduled turn with an order command
that was refused or failed, and :func:`scheduled_turn_lost` that of a turn that did not start: one
per run too.

The third producer is :func:`check_sessions`, run by :class:`AlertCheckThread` while ``vth serve``
runs: an account that signed in before, whose stored session has expired and whose connector
cannot sign in again without a person, raises ``needs_sign_in`` (cause ``expired``). It reads the
local account files and calls no venue: no connector is opened, only its class is read.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path

from vector_trading.connectors import registry
from vector_trading.connectors.auth import AccountAlert, OnAlert, credential_only_plan
from vector_trading.connectors.credentials import AccountDocument, FileStore
from vector_trading.services.alerts import REASON_LIMIT, TIME_FORMAT, AlertStore, clean

__all__ = [
    "CHECK_SECONDS",
    "AlertCheckThread",
    "check_sessions",
    "connector_alerts",
    "scheduled_order_refused",
    "scheduled_sign_in",
    "scheduled_turn_lost",
]

logger = logging.getLogger(__name__)

#: How often the server's check runs (Spec 30 section 14.5).
CHECK_SECONDS = 60.0
_STOP_TIMEOUT_SECONDS = 5.0

_HALTED = "New orders are refused until someone resumes the account on the PC."
_SIGN_IN_WORDS = {
    "required": "A call needed a sign-in and its step is waiting.",
    "failed": "Its stored credentials were refused.",
    "expired": "Its stored session expired.",
}


_NOT_DEMO = "The account is not proved to be a demo account, and an agent trades nothing else."
_ORDER_WORDS = {
    "BOT_FORBIDDEN": _NOT_DEMO,
    "BOT_CONFIRM_REQUIRED": _NOT_DEMO,
    "LIVE_SESSION_DEMO_ONLY": _NOT_DEMO,
    "CONNECTOR_HALTED": "The account is halted, or demo-only mode refused it.",
    "CONNECTOR_AUTH_REQUIRED": "The account needs a sign-in.",
    "ORDER_CONSTRAINT": "The order breaks a limit of the account or a rule of the venue.",
}


def _link(account: str) -> str:
    return f"/connectors?account={account}"


def _signed_in(when: datetime | None) -> str | None:
    return None if when is None else when.astimezone(UTC).strftime(TIME_FORMAT)


def _halted(alerts: AlertStore, alert: AccountAlert) -> None:
    """``live_halted``: ``critical`` for a ``LIVE`` account, ``warning`` for a ``SANDBOX`` one."""
    reason = clean(alert.reason, REASON_LIMIT)
    message = _HALTED
    if reason:
        message = f"{message} Reason: {reason}{'' if reason.endswith('.') else '.'}"
    alerts.record(
        "live_halted",
        "critical" if alert.environment.value == "LIVE" else "warning",
        alert.account,
        alert.account,
        _link(alert.account),
        f"{alert.account} halted",
        message,
        {
            "account": alert.account,
            "environment": alert.environment.value,
            "reason": reason,
        },
    )


def _needs_sign_in(alerts: AlertStore, alert: AccountAlert) -> None:
    """``needs_sign_in``: ``warning``, once per lost session (the store's rule)."""
    alerts.record(
        "needs_sign_in",
        "warning",
        alert.account,
        alert.account,
        _link(alert.account),
        f"{alert.account} needs a sign-in",
        f"{_SIGN_IN_WORDS.get(alert.cause, _SIGN_IN_WORDS['required'])} "
        f"Sign in again on the PC: Accounts, {alert.account}.",
        {
            "account": alert.account,
            "environment": alert.environment.value,
            "cause": alert.cause,
        },
        signed_in_at=_signed_in(alert.signed_in_at),
    )


def scheduled_sign_in(
    alerts: AlertStore, account: str, environment: str, venue: str, run: str
) -> str | None:
    """The one alert of the scheduled run ``run``, whose sign-in waits for a one-time code.

    ``venue`` is the venue's short name. The link opens the account, where the code is entered.
    """
    return alerts.record(
        "needs_sign_in",
        "warning",
        account,
        account,
        _link(account),
        f"{venue} needs your code",
        f"The scheduled sign-in of {account} waits for your one-time code. Open the account on the "
        "PC and enter it; orders are refused until then.",
        {"account": account, "environment": environment, "cause": "required"},
        run=run,
    )


def scheduled_order_refused(
    alerts: AlertStore, bot: str, schedule: str, command: str, code: str | None, run: str
) -> str:
    """The one alert of the scheduled run ``run`` whose order command was refused or failed.

    It names the bot, the schedule, the command and the reason, and no account. The message is
    returned: it is the run's error too.
    """
    reason = _ORDER_WORDS.get(code or "", f"The error is {code}." if code else "It ended in error.")
    message = f"'{command}' of bot {bot} did not go through in schedule {schedule}. {reason}"
    alerts.record(
        "run_failed",
        "warning",
        f"{bot}/{schedule}",
        run,
        "/bots/schedules",
        f"{bot}: a scheduled order was refused",
        message,
        {"run_kind": "schedule", "bot": bot, "schedule": schedule, "code": code},
        run=run,
    )
    return message


def scheduled_turn_lost(
    alerts: AlertStore, bot: str, schedule: str, code: str | None, run: str
) -> None:
    """The one alert of the scheduled run ``run`` that failed because its turn did not start."""
    reason = (
        "Other vth processes kept the bots busy." if code == "BOT_BUSY" else f"The error is {code}."
    )
    alerts.record(
        "run_failed",
        "warning",
        f"{bot}/{schedule}",
        run,
        "/bots/schedules",
        f"{bot}: a scheduled turn did not start",
        f"The turn of bot {bot} in schedule {schedule} did not start, so it did nothing. {reason}",
        {"run_kind": "schedule", "bot": bot, "schedule": schedule, "code": code},
        run=run,
    )


def connector_alerts(alerts: AlertStore) -> OnAlert:
    """The ``on_alert`` of a :class:`~vector_trading.connectors.service.ConnectorService`."""

    def on_alert(alert: AccountAlert) -> None:
        if alert.kind == "live_halted":
            _halted(alerts, alert)
        else:
            _needs_sign_in(alerts, alert)

    return on_alert


def _cannot_sign_in_alone(document: AccountDocument) -> bool:
    """Whether the connector of the account needs a person to sign in again.

    A credentials-only plan restores its session from the stored credentials, so an expired
    session there is not a lost one. The class answers, so no connector is built or opened.
    """
    cls = registry.resolve_account(document.connector, document.environment)
    return not credential_only_plan(cls)


def expired_accounts(
    home: Path, now: datetime, env: Mapping[str, str] | None = None
) -> list[AccountDocument]:
    """The accounts that signed in before, whose stored session expired and need a person.

    Reads the account files of ``home`` and the classes of the registry; a document or a
    connector that cannot be read is logged and skipped, so one damaged account hides no other.
    """
    store = FileStore(home / "connectors", env=env if env is not None else os.environ)
    found: list[AccountDocument] = []
    for document in store.list():
        try:
            if (
                document.authenticated_at is not None
                and not document.has_live_session(now)
                and _cannot_sign_in_alone(document)
            ):
                found.append(document)
        except Exception as exc:
            logger.warning(
                "the session of %s was not checked: %s", document.key, type(exc).__name__
            )
    return found


def check_sessions(
    home: Path,
    alerts: AlertStore,
    clock: Callable[[], datetime],
    env: Mapping[str, str] | None = None,
) -> int:
    """One pass of the check: record ``needs_sign_in`` (``expired``) for each lost session.

    Returns how many accounts it handed to the store; the store raises none for an account it
    already asked since the account's last sign-in.
    """
    expired = expired_accounts(home, clock(), env)
    for document in expired:
        _needs_sign_in(
            alerts,
            AccountAlert(
                "needs_sign_in",
                document.key,
                document.environment,
                cause="expired",
                signed_in_at=document.authenticated_at,
            ),
        )
    return len(expired)


class AlertCheckThread:
    """The loop ``vth serve`` starts beside the bot scheduler: one pass, then one every 60 s.

    A pass that fails is logged and the loop goes on; :meth:`stop` ends it within the join
    timeout. The loop never sleeps: it waits on the stop event.
    """

    def __init__(
        self,
        home: Path,
        alerts: AlertStore,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        interval: float = CHECK_SECONDS,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._home = home
        self._alerts = alerts
        self._clock = clock
        self._interval = interval
        self._env = env
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._last_failure = ""

    @property
    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        """Start the loop once; a call while it runs does nothing."""
        with self._lock:
            if self.running:
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="vt-alert-check", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = _STOP_TIMEOUT_SECONDS) -> None:
        """Stop the loop and wait up to ``timeout`` seconds for it."""
        self._stop.set()
        with self._lock:
            thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                logger.warning("the alert check did not stop within %s seconds", timeout)

    def _run(self) -> None:
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(self._interval)

    def tick(self) -> None:
        """One pass; an error is logged once per distinct message, never raised."""
        try:
            check_sessions(self._home, self._alerts, self._clock, self._env)
        except Exception as exc:
            text = f"{type(exc).__name__}: {exc}"
            if text != self._last_failure:
                logger.warning("the alert check failed: %s", text)
            self._last_failure = text
        else:
            self._last_failure = ""
