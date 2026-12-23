"""The persisted authentication step machine of the connector service (Spec 33 D4, C4, C8).

A connector instance lives for one process; the account document outlives it. ``AuthMachine``
joins the two: it restores the pending step into a fresh connector, validates the inputs against
that step, calls ``connector.auth``, and stores the result (the next pending step with its
expiry, or ``authenticated_at``) in the encrypted document. A client may start a plan on one
surface and finish it on another.

``ensure_authenticated`` never prompts. It uses a live stored session, calls ``refresh()``, or
raises ``AuthRequired`` with the step to render; it never replays an interactive step (C8).

A session that is more than its credentials (DNSE's 8-hour trading token) is stored too, in the
same encrypted document (Spec 33 D7). A connector that has one offers :class:`KeptSession`: the
machine stores what ``export_session`` gives when a plan finishes and hands it back with
``restore_session`` before the next call, in this process or another. The document decides: a
session that it no longer holds is dropped from an open connector as well. A code is never in it.

Alerts (Spec 30 section 14.5). The package imports nothing outside itself, so a caller that wants
the alerts of an account hands the service an ``on_alert`` callable. ``ensure_authenticated``
calls it with a ``needs_sign_in`` event when it raises ``AuthRequired`` (``required``) or when the
stored credentials raise ``AuthFailed`` (``failed``). The callable never changes what the call
does: :func:`notify` swallows its errors, and the error the caller was going to see goes on.

Trying credentials without keeping them (UX11-14). :func:`try_sign_in` presents fields at a fresh
connector's credentials step once and stores nothing; ``connectors test`` uses it. A step whose
code fields are all optional asks the venue for a code when it is submitted without one (DNSE's
``email_otp``): :func:`resend_inputs` builds that submission, and any other step raises
``RESEND_UNSUPPORTED``.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, runtime_checkable

from vector_trading.connectors.base import Connector
from vector_trading.connectors.credentials import AccountDocument, CredentialStore, PendingStep
from vector_trading.connectors.errors import (
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    ConnectorError,
)
from vector_trading.connectors.models import AuthKind, AuthStep, Environment, FieldKind, FieldSpec

__all__ = [
    "AccountAlert",
    "AuthMachine",
    "KeptSession",
    "OnAlert",
    "ResendUnsupported",
    "can_resend",
    "credential_only_plan",
    "notify",
    "resend_inputs",
    "try_sign_in",
]

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AccountAlert:
    """One event of an account that a person must hear about (Spec 30 section 14.2).

    ``kind`` is ``live_halted`` (with ``reason``, the text of the halt) or ``needs_sign_in`` (with
    ``cause``: ``required``, ``failed`` or ``expired``, and ``signed_in_at``, the account's last
    sign-in, which decides whether the account was already asked since).
    """

    kind: Literal["live_halted", "needs_sign_in"]
    account: str
    environment: Environment
    reason: str = ""
    cause: str = ""
    signed_in_at: datetime | None = None


@runtime_checkable
class KeptSession(Protocol):
    """A connector whose session outlives the process: a token with its own expiry."""

    def export_session(self) -> tuple[dict[str, str], datetime] | None:
        """The session's secret values and its expiry; ``None`` when there is none."""

    def restore_session(self, values: Mapping[str, Any], expires_at: datetime) -> bool:
        """Take the stored session without a venue call; ``False`` when it cannot be used."""

    def drop_session(self) -> None:
        """Forget the session held in memory."""


#: What a caller gives the service to hear about an account event; it is called after the change.
OnAlert = Callable[[AccountAlert], None]


def notify(on_alert: OnAlert | None, alert: AccountAlert) -> None:
    """Hand ``alert`` to ``on_alert``; a failure is logged and never reaches the producer.

    A halt happens, and a sign-in error is raised, even when the alert cannot be written. Only the
    exception class is logged: its text could carry a path or a value.
    """
    if on_alert is None:
        return
    try:
        on_alert(alert)
    except Exception as exc:
        logger.warning(
            "the %s alert of %s was not raised: %s", alert.kind, alert.account, type(exc).__name__
        )


def credential_only_plan(connector: Connector | type[Connector]) -> bool:
    """Whether the plan is one ``credentials`` step (plus an optional ``complete`` marker).

    For such a venue the stored credentials *are* the session: presenting them again prompts no
    human and sends no challenge, so it is how a stored session is restored in a new process.
    The plan belongs to the class, so the class answers too: no instance, no venue call.
    """
    steps = [step for step in connector.auth_steps if step.kind is not AuthKind.COMPLETE]
    return len(steps) == 1 and steps[0].kind is AuthKind.CREDENTIALS


class ResendUnsupported(ConnectorError):
    """The step has no code the venue sends on request, so no new code can be asked for."""

    code = "RESEND_UNSUPPORTED"

    def __init__(self, step: AuthStep) -> None:
        super().__init__(
            f"auth step '{step.id}' cannot send a new code. Wait for the code to end, then run "
            "'vth connectors auth' again to start over.",
            details={"step": step.id},
        )


def _code_fields(step: AuthStep) -> tuple[FieldSpec, ...]:
    return tuple(spec for spec in step.fields if spec.kind is FieldKind.OTP)


def can_resend(step: AuthStep) -> bool:
    """Whether submitting ``step`` without its code asks the venue to send one.

    That is a challenge step whose code fields are all optional, the venue's own declaration
    (DNSE's ``otp`` step: ``email_otp`` with no passcode sends the email).
    """
    codes = _code_fields(step)
    return step.kind is AuthKind.CHALLENGE and bool(codes) and not any(c.required for c in codes)


def resend_inputs(step: AuthStep, inputs: Mapping[str, str]) -> dict[str, str]:
    """The inputs that ask the venue for a new code: the step's other fields, never a code.

    A select left out takes its default, so the way the code comes by need not be typed. Raises
    ``ResendUnsupported`` for a step that cannot send, and ``CONNECTOR_CONFIG`` naming a code
    field that was given (its value is not echoed).
    """
    if not can_resend(step):
        raise ResendUnsupported(step)
    codes = {spec.name for spec in _code_fields(step)}
    for name in sorted(inputs):
        if name in codes:
            raise ConnectorConfigError(
                f"--resend asks the venue for a new code and sends none: leave out '{name}'.",
                field=name,
            )
    values = dict(inputs)
    for spec in step.fields:
        if spec.name not in codes and spec.name not in values and spec.default:
            values[spec.name] = spec.default
    return values


async def try_sign_in(connector: Connector, inputs: Mapping[str, str]) -> AuthStep | None:
    """Present ``inputs`` at the connector's credentials step once; nothing is stored.

    The connector starts over at its first step even if it was signed in, so the venue checks
    these inputs. Returns ``None`` once signed in, else the step the venue asks for next. The
    inputs are exactly that step's fields (``validate_inputs``).
    """
    connector.reset_pending()
    step = connector.next_step()
    if step is None or step.kind is not AuthKind.CREDENTIALS:
        raise ConnectorConfigError(
            f"connector '{connector.id}' does not start with a credentials step.",
            field="connector",
        )
    values = validate_inputs(step, inputs)
    next_step = await connector.auth(values)
    if next_step is None or (next_step.kind is AuthKind.COMPLETE and connector.authenticated):
        return None
    return next_step


def _stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _descriptor(connector: Connector, step_id: str) -> AuthStep | None:
    for step in connector.auth_steps:
        if step.id == step_id:
            return step
    return None


def validate_inputs(step: AuthStep, inputs: Mapping[str, str]) -> dict[str, str]:
    """Exactly the step's fields: an extra key, a missing required field, a select value outside
    ``options`` or a value off ``pattern`` is ``CONNECTOR_CONFIG`` naming the field.

    Messages name fields only, never a value.
    """
    known = {spec.name for spec in step.fields}
    for key in sorted(inputs):
        if key not in known:
            raise ConnectorConfigError(
                f"auth step '{step.id}' has no field '{key}'. "
                f"Send only: {', '.join(sorted(known)) or 'nothing'}.",
                field=key,
            )
    values: dict[str, str] = {}
    for spec in step.fields:
        raw = inputs.get(spec.name)
        if raw is not None and not isinstance(raw, str):
            raise ConnectorConfigError(
                f"field '{spec.name}' of step '{step.id}' must be a string.", field=spec.name
            )
        if not raw:
            if spec.required:
                raise ConnectorConfigError(
                    f"auth step '{step.id}' needs the field '{spec.name}'. "
                    "Provide it from a fields file or stdin.",
                    field=spec.name,
                )
            continue
        if spec.kind is FieldKind.SELECT and raw not in spec.options:
            raise ConnectorConfigError(
                f"field '{spec.name}' must be one of {', '.join(spec.options)}.",
                field=spec.name,
            )
        if spec.pattern is not None and re.fullmatch(spec.pattern, raw) is None:
            raise ConnectorConfigError(
                f"field '{spec.name}' does not match the pattern of step '{step.id}'.",
                field=spec.name,
            )
        values[spec.name] = raw
    return values


class AuthMachine:
    """Advances and restores the authentication of one account document.

    It writes every state change to ``store`` itself, including the cleared ``pending`` before
    ``ChallengeExpired`` is raised, so the caller never persists half a transition. ``on_sign_in``
    is called with the document once a plan has finished, that is a successful ``connectors auth``
    (Spec 33 section 14.6); a session restored or refreshed by ``ensure_authenticated`` is not one.
    ``locked(connector, account)`` holds the account lock for one save: the save reads the stored
    document under it and applies its change to that one, never across a venue call.
    """

    def __init__(
        self,
        store: CredentialStore,
        clock: Callable[[], datetime],
        on_alert: OnAlert | None = None,
        on_sign_in: Callable[[AccountDocument], None] | None = None,
        locked: Callable[[str, str], AbstractContextManager[None]] | None = None,
    ) -> None:
        self._store = store
        self._clock = clock
        self._on_alert = on_alert
        self._on_sign_in = on_sign_in
        self._locked = locked

    def _save(self, document: AccountDocument, **changes: Any) -> AccountDocument:
        """Apply ``changes`` to the stored document and save it, as one step under the account
        lock. With that lock (the service gives it), an account that was removed meanwhile is
        not written back."""
        lock = self._locked(document.connector, document.account) if self._locked else nullcontext()
        with lock:
            current = self._store.load(document.connector, document.account)
            gone = current is None or current.created_at != document.created_at
            if gone and self._locked is not None:
                raise ConnectorConfigError(
                    f"account '{document.key}' was removed meanwhile. Nothing was stored.",
                    field="account",
                )
            updated = replace(current or document, updated_at=self._clock(), **changes)
            self._store.save(updated)
        return updated

    def _restore_session(self, connector: Connector, document: AccountDocument) -> bool:
        """Make ``connector`` hold exactly the session ``document`` stores; no venue call.

        ``True`` when it now holds one. A document without a usable session (signed in again
        elsewhere, removed and added again, refused by the venue) takes it from the connector too.
        """
        if not isinstance(connector, KeptSession):
            return False
        values = document.session.get("values")
        expires = document.session_expires_at()
        if (
            document.pending is None
            and document.authenticated_at is not None
            and isinstance(values, dict)
            and expires is not None
        ):
            return connector.restore_session(values, expires)
        connector.drop_session()
        return False

    def forget_session(self, connector: Connector, document: AccountDocument) -> None:
        """Delete the stored session that the venue refused; a newer one is kept.

        Called after an operation raised ``AuthRequired``: a connector that dropped its session
        then holds none, and ``document`` is the one that session came from. The account then
        reads as one whose session expired now.
        """
        if not isinstance(connector, KeptSession) or connector.export_session() is not None:
            return
        lock = self._locked(document.connector, document.account) if self._locked else nullcontext()
        with lock:
            current = self._store.load(document.connector, document.account)
            if current is None or not current.session or current.session != document.session:
                return
            now = self._clock()
            kept = {name: value for name, value in current.session.items() if name != "values"}
            if current.has_live_session(now):
                kept["expires_at"] = _stamp(now)
            self._store.save(replace(current, updated_at=now, session=kept))
        logger.info("account %s: the stored session was refused and deleted", document.key)

    def _restore_pending(self, connector: Connector, pending: PendingStep) -> AuthStep | None:
        """Put the stored pending step into a fresh connector; ``None`` if the plan changed."""
        descriptor = _descriptor(connector, pending.step_id)
        if descriptor is None:
            return None
        current = connector.next_step()
        if current is None or current.id != pending.step_id:
            connector.set_pending(replace(descriptor, expires_at=pending.expires_at))
        return replace(descriptor, expires_at=pending.expires_at)

    def pending_step(self, connector: Connector, document: AccountDocument) -> AuthStep | None:
        """The step to render for ``document``: the stored pending one, else the connector's."""
        if document.pending is not None:
            descriptor = _descriptor(connector, document.pending.step_id)
            if descriptor is not None:
                return replace(descriptor, expires_at=document.pending.expires_at)
        return connector.next_step()

    async def advance(
        self,
        connector: Connector,
        document: AccountDocument,
        inputs: Mapping[str, str],
        *,
        overrides: Mapping[str, str] | None = None,
    ) -> tuple[AuthStep | None, AccountDocument]:
        """Complete the pending step with ``inputs``; return ``(next_step | None, document)``.

        A ``credentials`` step falls back on the stored fields and the caller's ``overrides``
        (``inputs`` win, then overrides, then the store), so a stored account authenticates with
        no input at all. Values that the venue accepted on a ``credentials`` step are stored;
        override values and challenge answers are never stored.
        """
        now = self._clock()
        step: AuthStep | None = None
        if document.pending is not None:
            if document.pending.expired(now):
                connector.reset_pending()
                self._save(document, pending=None)
                raise ChallengeExpired(
                    f"the '{document.pending.step_id}' step of account '{document.key}' "
                    "expired. Start the authentication again."
                )
            step = self._restore_pending(connector, document.pending)
            if step is None:
                connector.reset_pending()
                document = self._save(document, pending=None)
        if step is None:
            self._restore_session(connector, document)
            if connector.authenticated:
                expires = document.session_expires_at()
                if not inputs and (expires is None or now < expires):
                    return None, document
                # New inputs on an authenticated session mean "authenticate again".
                connector.reset_pending()
            step = connector.next_step()
        if step is None:
            return None, document

        env_values = dict(overrides or {})
        merged: dict[str, str] = {}
        if step.kind is AuthKind.CREDENTIALS:
            names = {spec.name for spec in step.fields}
            merged.update({k: v for k, v in document.fields.items() if k in names})
            merged.update({k: v for k, v in env_values.items() if k in names})
        merged.update(inputs)
        values = validate_inputs(step, merged)

        try:
            next_step = await connector.auth(values)
        except ChallengeExpired:
            connector.reset_pending()
            self._save(document, pending=None)
            raise
        except AuthFailed:
            logger.info("account %s: step '%s' was rejected", document.key, step.id)
            raise

        changes: dict[str, Any] = {}
        if step.kind is AuthKind.CREDENTIALS:
            stored = dict(document.fields)
            for name, value in values.items():
                if name in inputs or name not in env_values:
                    stored[name] = value
            changes["fields"] = stored

        finished = next_step is None or (
            next_step.kind is AuthKind.COMPLETE and connector.authenticated
        )
        if finished:
            exported = connector.export_session() if isinstance(connector, KeptSession) else None
            kept: dict[str, Any] = {"expires_at": None}
            if exported is not None:
                kept = {"expires_at": _stamp(exported[1]), "values": exported[0]}
            changes.update(
                pending=None,
                authenticated_at=now,
                session={**kept, "method": step.kind.value, "step_id": step.id},
            )
            logger.info("account %s authenticated", document.key)
            signed_in = self._save(document, **changes)
            if self._on_sign_in is not None:
                self._on_sign_in(signed_in)
            return None, signed_in
        assert next_step is not None  # noqa: S101 - finished covers None
        changes.update(
            pending=PendingStep(
                step_id=next_step.id, started_at=now, expires_at=next_step.expires_at
            ),
            authenticated_at=None,
            session={},
        )
        logger.info("account %s waits on step '%s'", document.key, next_step.id)
        return next_step, self._save(document, **changes)

    async def ensure_authenticated(
        self,
        connector: Connector,
        document: AccountDocument,
        *,
        overrides: Mapping[str, str] | None = None,
    ) -> AccountDocument:
        """Make ``connector`` authenticated without a human, or raise ``AuthRequired``.

        1. Already authenticated, or a kept session (``KeptSession``) restored from the document:
           nothing to do.
        2. A live stored session on a credentials-only plan: present the stored credentials.
        3. Otherwise ``refresh()``; ``True`` records a new ``authenticated_at``.
        4. Otherwise ``AuthRequired`` with the pending step (or the first step).

        ``AuthRequired`` raises a ``needs_sign_in`` alert (``required``) and stored credentials that
        raise ``AuthFailed`` raise it too (``failed``), both through ``on_alert`` and once per lost
        session (the alert store's rule). ``document.authenticated_at`` is the sign-in that was
        lost, read before a failure clears it.
        """
        try:
            return await self._ensure(connector, document, overrides)
        except AuthRequired:
            self._needs_sign_in(document, "required")
            raise
        except AuthFailed:
            self._needs_sign_in(document, "failed")
            raise

    def _needs_sign_in(self, document: AccountDocument, cause: str) -> None:
        notify(
            self._on_alert,
            AccountAlert(
                "needs_sign_in",
                document.key,
                document.environment,
                cause=cause,
                signed_in_at=document.authenticated_at,
            ),
        )

    async def _ensure(
        self,
        connector: Connector,
        document: AccountDocument,
        overrides: Mapping[str, str] | None,
    ) -> AccountDocument:
        self._restore_session(connector, document)
        if connector.authenticated:
            return document
        now = self._clock()
        if document.has_live_session(now) and credential_only_plan(connector):
            step = connector.next_step()
            if step is not None and step.kind is AuthKind.CREDENTIALS:
                names = {spec.name for spec in step.fields}
                values = {k: v for k, v in document.fields.items() if k in names}
                values.update({k: v for k, v in (overrides or {}).items() if k in names})
                try:
                    values = validate_inputs(step, values)
                except ConnectorConfigError:
                    values = {}
                if values:
                    try:
                        await connector.auth(values)
                    except AuthFailed:
                        self._save(document, authenticated_at=None, session={})
                        raise
                    if connector.authenticated:
                        return document
        if await connector.refresh() and connector.authenticated:
            logger.info("account %s session refreshed", document.key)
            return self._save(
                document,
                pending=None,
                authenticated_at=now,
                session={**document.session, "expires_at": None, "method": "refresh"},
            )
        if document.pending is not None:
            if not document.pending.expired(now):
                raise AuthRequired(self.pending_step(connector, document))
            self._save(document, pending=None)
        connector.reset_pending()
        raise AuthRequired(connector.next_step())
