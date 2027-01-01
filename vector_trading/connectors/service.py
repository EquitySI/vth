"""The connector service: the single module the CLI and the API call (Spec 33 D7, D8, D9).

It owns the account documents (through a ``CredentialStore``), the persisted auth machine, the
live guard and the order audit. A connector never sees a guard: it only receives the orders the
guard let through (C7, C12). The service never hands its connectors to a caller, so there is no
path to a venue write around the guard.

Live guard (C7). ``submit`` is a dry run unless the caller passes ``dry_run=False``. A real
submit needs: no halt file, ``max_order_value`` set and not exceeded, ``live_enabled`` when the
account is ``LIVE`` (a ``SANDBOX`` account needs only the cap), ``caps_currency`` set and equal to
the instrument's quote currency, an authenticated session (with a live order session where the
venue has one, such as DNSE's trading token: ``order_session``), a trusted price, a locally valid
request and the optional daily caps. A dry run evaluates the same
checks and returns ``would_submit``; a real submit raises the first failing guard, naming it in
``details``, before any venue write. The halt file, ``live_enabled``, the cap and the order
session are read again right before the write, after the venue round trips of the guard.

Caps currency (D8). The three caps are amounts in the account's ``caps_currency``. A real order
is sent only when ``connector.instrument(symbol).quote`` equals it exactly: a missing currency is
``CONNECTOR_CONFIG`` (field ``caps_currency``) and another quote currency is ``ORDER_CONSTRAINT``
(field ``caps_currency``). Nothing is converted: USDT, USDC and USD are three currencies. The
stored currency is read again right before the send.

Valuation (D8). The service values every order itself (``valuation``): a BUY LIMIT at its limit, a
SELL LIMIT at ``max(limit, bid)`` and a MARKET order at the ask (BUY) or the bid (SELL), read from
the venue after the account lock is held. The caller's ``reference_price`` is a floor: it can raise
a MARKET order's value, never lower it. That one price feeds the MARKET ``min_notional`` check,
``max_order_value``, the daily caps and the check right before the send, which reads the caps again
and never the touch. An order that needs a touch and has none that is usable is refused as
``CONNECTOR_CONFIG`` with ``details.field = "valuation"`` and a ``details.reason``; a dry run shows
check ``valuation`` false. A BUY MARKET can still cost more than its value (depth, movement), a SELL
can fill above it, and fees are not in it.

Limits of the caller (``caller_limits``). ``submit(..., limits=...)`` compares the order with the
smaller one of the caller's ``max_order_value`` and the account's; the refusal says whose it was.

Every ``submit`` and ``cancel`` appends one row to ``<home>/connectors/<stem>.orders.jsonl`` (0600;
``account_files.account_stem``). One lock per account serializes ``submit`` and ``cancel``: a file
lock under ``<home>/connectors/locks/`` across processes, and an ``asyncio.Lock`` inside one. A
submit that waits ``lock_wait`` seconds for both together, and a cancel that waits so long for the
file lock, is refused as ``CONNECTOR_RATE_LIMITED`` with nothing sent. Each change of the account
document (``enable_live``, ``disable``, the stamp of ``halt``, each save of ``auth``) holds the file
lock too (``document_lock``). A call cancelled or interrupted
mid-way still writes its row, as ``ORDER_UNKNOWN`` with ``sent`` as it was; before the send its text
says that nothing was sent. A submit whose caller
has left (``abandoned``, ``connectors.caller``) is refused as ``CANCELLED`` up to its last read
right before the send journal line; a cancel never asks.

One send per id (D9, ``send_journal``). Right before ``connector.submit``, under the lock, the
service writes the id to ``<home>/connectors/<stem>.sends.jsonl`` and syncs it to disk. An id
found there is never handed to the connector again: the same order gets the stored
acknowledgement with ``duplicate: true``, an id whose first send has no recorded acknowledgement
is ``ORDER_UNKNOWN`` and another order under it is ``ORDER_DUPLICATE``; both tell the person to
reconcile at the venue before using a new id. The daily caps count every send in the journal, so
an order whose sender was killed, or whose answer never came, still counts. A journal that cannot
be read, written or parsed stops every real submit (``CONNECTOR_CONFIG``, field
``send_journal``). A journal that is missing or empty while the order audit holds sent orders of
the account stops them too (``CONNECTOR_SEND_JOURNAL_MISSING``, field ``send_journal``), and no
new journal is started. A refusal inside ``connector.submit`` uses up the id too, and counts.

The journal line is the one point at which an order counts as sent. What ends before it is not
sent: the audit says ``sent: false``, no cap counts it and the id stays free. What ends after it
counts as sent, whatever the error is, and so does what may have ended after it. So that a
connector's own refusal comes before the line, a connector may offer ``check_order`` and
``check_cancel`` (``ChecksBeforeSending``). While one of them runs, the core's HTTP client sends
``GET`` only (``demo_guard.only_reads``). ``check_order`` runs after the caps and before the last
look at the halt file and the limits, for an id this home has not used; a dry run asks it too. A
dry run also looks at everything else that stops a real order, and says so when the id is used.

Demo-only mode (Spec 33 section 14.7, ``demo_guard``). With ``VT_DEMO_ONLY`` on, every venue call
goes to ``binance-demo`` at ``demo-api.binance.com``, ``binance-sandbox`` at
``testnet.binance.vision`` or ``dnse-sandbox`` at ``sb-openapi.dnse.com.vn``, or none: the service
checks the account before it builds a connector and before ``connect()``, gives the connector an
HTTP client that refuses any other scheme, host or port, and checks again in ``submit`` (check
``demo_endpoint``), right before the send, in ``cancel``, ``add_account`` and ``enable_live``. A
refusal is ``CONNECTOR_HALTED`` with ``details.reason = "demo_only"`` and ``details.guard =
"demo_endpoint"``; an ``add_account`` refusal is ``CONNECTOR_CONFIG``. Off, the default, nothing
here changes.

Who may order (Spec 33 section 14.11). ``demo_guard.require_order_right`` decides for each submit,
cancel and enable, from the core's own table and the proof of the connector's install, before the
account lock, the credentials and the connector's code are used, and for a submit again right
before the send. A refusal is ``CONNECTOR_HALTED`` with ``details.reason = "orders_refused"`` and
``details.guard = "order_right"``. Every connector gets the core's HTTP client: without the right
it sends ``GET`` only.

An account without its plugin (Spec 33 section 7.1). When no installed class serves a stored
account, its plugin was removed: ``accounts`` still lists it, with ``unavailable`` saying why and
which plugin to install, ``remove_account`` deletes it, and every other call is refused as
``CONNECTOR_ENVIRONMENT_UNAVAILABLE`` before a connector exists. ``<home>/connectors/plugins.json``
keeps which distribution shipped each installed connector id, and nothing else.

Reach: one home and one ``<connector>:<account>`` name, across its processes, restarts and kills.
Another home, another machine, a deleted or older restored home, or a second account name with
the same venue credentials each keeps its own ids and caps, so each can send the same id once.
The caps count a ``client_order_id`` once, at its first reserved value.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Any, Final, Protocol, TypeVar, cast, runtime_checkable

from vector_trading.connectors import (
    account_files,
    demo_guard,
    install_proof,
    registry,
    stream,
    trail,
    valuation,
)
from vector_trading.connectors.audit_scan import (
    DamagedLine,
    damage_refusal,
    read_audit,
    unchecked,
)
from vector_trading.connectors.auth import AccountAlert, AuthMachine, OnAlert, notify
from vector_trading.connectors.base import Connector, one_sentence
from vector_trading.connectors.caller import Gone, caller_left, cancel_left, queue
from vector_trading.connectors.caller_limits import (
    REFUSED_BY,
    RUN,
    RUN_CAP,
    SMALLEST_ORDER,
    CallerLimits,
    OrderCap,
    OverCap,
    name_guard,
    quote_age,
    smaller_cap,
    too_small,
)
from vector_trading.connectors.credentials import (
    AccountDocument,
    CredentialStore,
    FileStore,
    caps_currency_code,
    check_names,
)
from vector_trading.connectors.document_lock import DocumentLock
from vector_trading.connectors.errors import (
    AccountHalted,
    AuthFailed,
    AuthRequired,
    ChallengeExpired,
    ConnectorConfigError,
    ConnectorEnvironmentUnavailable,
    ConnectorError,
    ConnectorNotFound,
    ConstraintViolation,
    DuplicateOrder,
    RateLimited,
    UnknownOrderState,
    VenueUnavailable,
)
from vector_trading.connectors.fill_journal import FillJournal
from vector_trading.connectors.models import (
    ConnectorConfig,
    Environment,
    FieldKind,
    FillsPage,
    Instrument,
    OrderRequest,
    OrderState,
    OrderType,
    Quote,
    TimeInForce,
)
from vector_trading.connectors.order_session import require_order_session
from vector_trading.connectors.reconcile_text import RECONCILE_WITH
from vector_trading.connectors.send_journal import (
    Reservation,
    SendJournal,
    acknowledged,
    counted_sends,
    reservations,
    same_order,
    stored_ack,
)
from vector_trading.connectors.venues import KNOWN_LIVE
from vector_trading.services.bots._lock import FileLock
from vector_trading.services.bots.atomic import atomic_write
from vector_trading.services.bots.audit import format_audit_timestamp
from vector_trading.services.settings import demo_only_from

if TYPE_CHECKING:
    import httpx

__all__ = ["AccountRef", "ConnectorService", "OrderAudit", "utc_now"]

logger = logging.getLogger(__name__)

T = TypeVar("T")

AUDIT_ACTIONS: Final = frozenset({"submit", "cancel"})
_LOCK_POLL_SECONDS: Final = 0.05
_FILLS_LOCK_WAIT_SECONDS: Final = 2.0
_NOT_STORED: Final = "fills of %s were returned but not stored: %s"
_ORDER_KEYS: Final = frozenset(
    {
        "client_order_id",
        "symbol",
        "side",
        "type",
        "qty",
        "limit_price",
        "tif",
        "reduce_only",
        "note",
    }
)

#: What to do about each reason an order has no trusted price (Spec 33 D8).
_VALUATION_FIXES: Final = {
    "unsupported": "the connector reads no venue touch, so only a BUY LIMIT order can be valued.",
    "no_market_data": "only a LIMIT order can be valued there, at its own price.",
    "missing": "the venue returned no touch. Retry when the book has a bid and an ask.",
    "symbol": "the venue's touch is for another symbol. Fix the connector.",
    "inverted": (
        "the venue's touch is not a positive, finite bid below the ask. Retry when the book is "
        "normal."
    ),
    "stale": (
        f"the venue's touch is more than {valuation.QUOTE_MAX_AGE.seconds} s from the service "
        "clock. Check the clock and retry."
    ),
    "inexact": "the order value would need rounding. Use fewer digits in qty or the prices.",
}


def utc_now() -> datetime:
    """Wall-clock UTC; the CLI and the API pass it, tests pass a fake clock."""
    return datetime.now(UTC)


class MarketGap(Protocol):
    """What a connector says about a symbol it has no market data for."""

    @property
    def reason(self) -> str:
        """Why, for the order check: ``the sandbox has no market data``."""

    @property
    def band_known(self) -> bool:
        """Whether the day's price band is known all the same."""


@runtime_checkable
class MayLackMarketData(Protocol):
    """A connector whose sandbox may serve no market data (DNSE)."""

    async def market_gap(self, symbol: str) -> MarketGap | None:
        """The gap of ``symbol``; ``None`` when it has market data, and always on ``LIVE``.

        The service asks a ``SANDBOX`` account only (Spec 33 section 5.8)."""


@runtime_checkable
class RemembersOrders(Protocol):
    """A connector that cannot read the core's ids off the venue: it is told the orders this home
    sent. DNSE keeps no client id; Binance and OKX get a shortened one.

    One with ``names_by_client_id = True`` works the shortened id out of the core's id. It is told
    every order this home handed over, also one without an answer, whose venue id is then ``""``.
    Any other is told the orders the venue acknowledged, each venue id once.
    """

    def remember_orders(self, orders: Mapping[str, tuple[str, OrderRequest]]) -> None:
        """Client id -> (the venue's order id, the order as it was sent)."""


@runtime_checkable
class RemembersSendTimes(Protocol):
    """A ``RemembersOrders`` that also asks when each order was sent: a venue that uses an order
    number again names an order by its number, its day and its send time.

    Right before each ``remember_orders`` it gets the times. An order whose time cannot be read has
    none here, and the connector then goes by the number and the content. The core compares no
    times. One with ``names_by_client_id = True`` is not called.
    """

    def remember_send_times(self, times: Mapping[str, datetime]) -> None:
        """Client id -> the time of the venue's acknowledgement, aware, in UTC."""


@runtime_checkable
class FindsOrders(Protocol):
    """A connector that can say what became of an order it was handed, by reading only."""

    async def find_order(self, order: OrderRequest, sent_at: datetime) -> OrderState | None:
        """The order in any state; ``None`` when the venue has no such order.

        ``sent_at`` is the time of the send journal line. Every request is a ``GET``. An answer
        that cannot be read is an error, never ``None``. When the venue's answer does not settle
        it, ``UnknownOrderState`` says why in ``details.reason``: ``ambiguous`` (two or more
        orders fit), ``other_order`` (the id carries another order), ``archived`` (the order was
        there, its record is gone) or ``day_over`` (the venue lists its orders of today only).
        """


@runtime_checkable
class ChecksBeforeSending(Protocol):
    """A connector that can say, by reading only, whether it would send.

    Each method returns when the connector would send, and raises the refusal that ``submit`` or
    ``cancel`` would raise when it would not. The core lets only ``GET`` leave while one runs. A
    connector without both is called as before: what it refuses inside ``submit`` counts as sent.
    """

    async def check_order(self, order: OrderRequest) -> None:
        """Raise the refusal of ``submit(order)``; otherwise nothing."""

    async def check_cancel(self, client_order_id: str) -> None:
        """Raise the refusal of ``cancel(client_order_id)``; otherwise nothing."""


#: What a check raises when it could not ask: no answer about the order, so not a refusal of it.
_NO_ANSWER: Final = (VenueUnavailable, RateLimited, AuthRequired, AuthFailed, ChallengeExpired)


@dataclass(frozen=True)
class AccountRef:
    """A parsed ``<connector>:<account>`` target."""

    connector: str
    account: str

    @property
    def key(self) -> str:
        return f"{self.connector}:{self.account}"

    @classmethod
    def parse(cls, target: str) -> AccountRef:
        connector, sep, account = target.partition(":")
        if not sep or not connector or not account:
            raise ConnectorConfigError(
                f"account '{target}' must be written <connector>:<account>, for example fake:main.",
                field="account",
            )
        check_names(connector, account)
        return cls(connector, account)


class OrderAudit:
    """The append-only order log of one account, with explicitly selected fields.

    Like ``BotAudit``, the writer builds the row itself from named arguments, so a caller cannot
    persist a credential, a header or a raw venue response by passing a bigger dict.
    """

    def __init__(self, path: Path) -> None:
        self.path = path

    def write(
        self,
        *,
        at: datetime,
        action: str,
        account: str,
        environment: Environment,
        dry_run: bool,
        client_order_id: str,
        request: OrderRequest | None,
        risk: Mapping[str, Any],
        sent: bool,
        result: Mapping[str, Any] | None,
        error: ConnectorError | None,
        latency_ms: int,
        actor: str | None = None,
        turn: Mapping[str, str] | None = None,
    ) -> None:
        """Append one row; ``result`` and ``error`` are exclusive.

        ``actor`` is who sent the call (Spec 33 section 14.6); a row written before it reads as
        ``None``. ``turn`` names the ``schedule`` and the ``run`` of a bot's scheduled turn
        (``trail.scheduled_turn``); a row of any other call has neither key.
        """
        if action not in AUDIT_ACTIONS:
            raise ValueError(f"invalid order audit action '{action}'")
        entry: dict[str, Any] = {
            "at": format_audit_timestamp(at),
            "action": action,
            "actor": actor,
            "account": account,
            "environment": environment.value,
            "dry_run": bool(dry_run),
            "client_order_id": client_order_id,
            "request": None if request is None else request.to_dict(),
            "risk": {
                "ok": bool(risk.get("ok", False)),
                "cap": risk.get("cap"),
                "currency": risk.get("currency"),
                "order_value": risk.get("order_value"),
                "price": risk.get("price"),
                "price_source": risk.get("price_source"),
                "quote": None if risk.get("quote") is None else dict(risk["quote"]),
                "checks": [
                    {
                        "name": str(item["name"]),
                        "ok": bool(item["ok"]),
                        "detail": str(item["detail"]),
                    }
                    for item in risk.get("checks", ())
                ],
            },
            "sent": bool(sent),
            "latency_ms": int(latency_ms),
        }
        if error is not None:
            entry["error"] = {"code": error.code, "message": str(error)}
        else:
            entry["result"] = None if result is None else dict(result)
        entry.update(trail.turn_fields(turn))
        line = json.dumps(entry, separators=(",", ":"), ensure_ascii=False) + "\n"
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a", encoding="utf-8") as handle:
            handle.write(line)
        if os.name == "posix":
            with contextlib.suppress(OSError):
                self.path.chmod(0o600)

    def read(self) -> list[dict[str, Any]]:
        """Every row, oldest first; a malformed line is skipped."""
        if not self.path.is_file():
            return []
        rows: list[dict[str, Any]] = []
        # A row ends at a newline only: splitlines also cuts at U+2028 and others inside a note.
        for raw in self.path.read_text(encoding="utf-8", errors="replace").split("\n"):
            with contextlib.suppress(json.JSONDecodeError):
                row = json.loads(raw)
                if isinstance(row, dict):
                    rows.append(row)
        return rows


@dataclass
class _Attempt:
    """What a submit has learned so far, for the audit row of a failure."""

    risk: dict[str, Any] = field(
        default_factory=lambda: {
            "ok": False,
            "cap": None,
            "currency": None,
            "order_value": None,
            "price": None,
            "price_source": None,
            "quote": None,
            "checks": [],
        }
    )
    sent: bool = False
    #: The refusal by the caller's own cap. It counts only when no other guard refuses the order.
    over: OverCap | None = None
    #: The first other guard that refused.
    guard: str | None = None
    #: Nothing but the smallest order of the instrument is against the request.
    small: bool = False

    def refused_by(self) -> str | None:
        """The guard that refused before the send journal line (``caller_limits``), or ``None``."""
        if self.sent:
            return None
        if self.guard is None:
            return None if self.over is None else RUN_CAP
        return SMALLEST_ORDER if self.guard == "constraints" and self.small else self.guard


@dataclass(frozen=True)
class _Holdings:
    """What the guard reads under the account lock (section 5.6)."""

    held: dict[str, Reservation]
    sends: list[Reservation]
    damaged: list[DamagedLine]
    journal: dict[str, Reservation]


class _GuardFailed(Exception):
    """Internal: a real submit stops at its first failing guard."""

    def __init__(self, error: ConnectorError) -> None:
        super().__init__(error.code)
        self.error = error


def _foreign_records(key: str) -> ConnectorConfigError:
    """The refusal of a LIVE account over records that are not a live account's own."""
    return ConnectorConfigError(
        f"account '{key}' cannot be added as LIVE: this home already holds send journal or "
        "audit records or a fill journal under that name from a sandbox account, or records "
        "whose environment cannot be told. Pick another account name. No file was changed.",
        field="account",
    )


def _busy(who: str, key: str) -> RateLimited:
    """The refusal of a call that waited ``lock_wait`` for another ``who`` of the account."""
    return RateLimited(
        f"another {who} is sending or cancelling on account '{key}'. Retry in a second.",
        retry_after=1,
    )


def _interrupted(action: str, client_order_id: str, sent: bool) -> UnknownOrderState:
    """The audit error of a submit or cancel that was cancelled or interrupted mid-call."""
    if not sent:
        return UnknownOrderState(
            f"the {action} of order '{client_order_id}' was interrupted before anything left. "
            "Nothing was sent.",
            client_order_id=client_order_id,
        )
    return UnknownOrderState(
        f"the {action} of order '{client_order_id}' was interrupted; its venue state is "
        "unknown. Reconcile with open_orders and fills_since before retrying.",
        client_order_id=client_order_id,
    )


def _size(path: Path) -> int | None:
    """The bytes of a file, 0 when there is none; ``None`` when that cannot be told."""
    try:
        return path.stat().st_size
    except FileNotFoundError:
        return 0
    except OSError:
        return None


def _decimal_arg(name: str, value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, (bool, float)):
        raise ConnectorConfigError(
            f"{name} must be a decimal string such as '1000', never a float.", field=name
        )
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ConnectorConfigError(f"{name} must be a decimal number.", field=name) from None
    if not number.is_finite() or number <= 0:
        raise ConnectorConfigError(f"{name} must be greater than zero.", field=name)
    return number


def _unvalued(request: OrderRequest, reason: str, words: str | None = None) -> ConnectorConfigError:
    """The refusal of an order without a trusted price; ``details.reason`` names why, and
    ``words`` says it in the message."""
    return ConnectorConfigError(
        f"order {request.client_order_id} for {request.symbol} has no trusted price "
        f"({words or reason}): {_VALUATION_FIXES.get(reason, '')} Nothing was sent.",
        field="valuation",
        details={"reason": reason},
    )


def _currency_arg(value: Any) -> str | None:
    return None if value is None else caps_currency_code(value)


def _no_currency(key: str) -> ConnectorConfigError:
    """The refusal of a real order on an account whose caps name no currency."""
    return ConnectorConfigError(
        f"account '{key}' has no caps_currency, so its caps have no currency. Run 'vth "
        f"connectors enable {key} --max-order-value N --caps-currency C' with the currency the "
        "caps are amounts in. Nothing was sent.",
        field="caps_currency",
    )


def _other_currency(request: OrderRequest, quote: str, currency: str) -> ConstraintViolation:
    """The refusal of an order on a symbol quoted in another currency than the caps."""
    message = (
        f"{request.symbol} is quoted in {quote}, not in the caps currency {currency}; nothing "
        "is converted"
    )
    return ConstraintViolation(
        f"order {request.client_order_id} is refused: {message}. Nothing was sent.",
        problems=[{"field": "caps_currency", "message": message}],
    )


def _count_arg(name: str, value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConnectorConfigError(f"{name} must be a positive integer.", field=name)
    return value


def _order_and_reference(
    order: OrderRequest | Mapping[str, Any],
) -> tuple[OrderRequest, Any]:
    """Split an optional ``reference_price`` out of a JSON order.

    The key is a submit hint, not an ``OrderRequest`` field: it lets the ``--order`` file carry
    the price that values a ``MARKET`` order for the notional check. The explicit
    ``submit(..., reference_price=...)`` argument still wins.
    """
    if isinstance(order, Mapping) and "reference_price" in order:
        values = dict(order)
        hint = values.pop("reference_price")
        return _order_request(values), hint
    return _order_request(order), None


def _order_request(order: OrderRequest | Mapping[str, Any]) -> OrderRequest:
    """Coerce a JSON order into ``OrderRequest``; a float or an unknown key is refused."""
    if isinstance(order, OrderRequest):
        return order
    if not isinstance(order, Mapping):
        raise ConnectorConfigError("an order must be a JSON object.", field="order")
    unknown = sorted(set(order) - _ORDER_KEYS)
    if unknown:
        raise ConnectorConfigError(
            f"order has no field '{unknown[0]}'. Fields: {', '.join(sorted(_ORDER_KEYS))}.",
            field=unknown[0],
        )
    values = dict(order)
    for name in ("qty", "limit_price"):
        raw = values.get(name)
        if raw is None:
            continue
        if isinstance(raw, (bool, float)):
            raise ConnectorConfigError(
                f"order {name} must be a decimal string such as '0.01', never a float.",
                field=name,
            )
        try:
            values[name] = Decimal(str(raw))
        except InvalidOperation:
            raise ConnectorConfigError(f"order {name} is not a number.", field=name) from None
    try:
        return OrderRequest(**values)
    except (TypeError, ValueError) as exc:
        raise ConnectorConfigError(
            f"the order is invalid: {exc}. Send client_order_id, symbol, side, type and qty.",
            field="order",
        ) from None


class ConnectorService:
    """Accounts, auth, guard and audit over every registered connector.

    ``home`` is the application home (``Settings.home``); files live in ``home/connectors``.
    ``overrides`` maps a connector id to field values the caller resolved (the CLI reads
    ``VT_CONNECTORS_<ID>_<FIELD>``); they win over stored values and are never written. Use the
    service as an async context manager, or call ``aclose()``, to close the connectors it opened.
    ``lock_wait`` is how many seconds a ``submit``, a ``cancel`` or a document change waits for the
    account lock. ``abandoned`` is the default ``gone`` predicate of every ``submit``
    (``connectors.caller``). ``actor`` is who the calls of this service are for (``user``,
    ``export``, ``bot:<id>`` or ``device:<id>``, Spec 33 section 14.6): it is written in every audit
    row and in every account event (``trail``). Building the service first gives every account's
    files their own names (``account_files.migrate``) and refuses when that cannot be done;
    ``move_files=False`` builds it without the move, which only ``vth connectors halt`` does after
    the move refused. ``demo_only`` turns demo-only mode on (``demo_guard``); ``VT_DEMO_ONLY`` turns
    it on too, and ``demo_only=False`` cannot turn it off. ``demo_transport`` is the transport under
    the demo guard's HTTP client (the test seam), used only in that mode. ``on_alert`` is given when
    the service is built, like its clock, and the connector package imports nothing outside itself:
    ``halt`` calls it after the halt file is written and ``ensure_authenticated`` when an account
    needs a sign-in (Spec 30 section 14.5). An error inside it is logged and never stops a halt.
    """

    def __init__(
        self,
        home: Path,
        *,
        store: CredentialStore | None = None,
        clock: Callable[[], datetime] = utc_now,
        monotonic: Callable[[], float] = time.monotonic,
        overrides: Mapping[str, Mapping[str, str]] | None = None,
        connectors: Mapping[str, type[Connector]] | None = None,
        lock_wait: float = 30.0,
        abandoned: Gone | None = None,
        on_alert: OnAlert | None = None,
        actor: str = "user",
        move_files: bool = True,
        demo_only: bool = False,
        demo_transport: httpx.AsyncBaseTransport | None = None,
        order_proof: demo_guard.OrderProof = demo_guard.proof_problem,
    ) -> None:
        self.root = Path(home) / "connectors"
        self.demo_only = bool(demo_only) or demo_only_from()
        #: What every client of this service sends over; the network when ``None``.
        self._transport = demo_transport
        #: Whether a class serves its connector id (``require_order_right``). A test passes its
        #: own; no command, route, setting or variable does.
        self._order_proof = order_proof
        self._clients: dict[str, httpx.AsyncClient] = {}
        #: The open accounts whose client sends ``GET`` only.
        self._reading: set[str] = set()
        self.actor = trail.check_actor(actor)
        #: An agent sends on proved demo accounts only, whatever ``demo_only`` says (FINAL-54).
        self._agent = actor.startswith("bot:")
        self._home = Path(home)
        self.store = store if store is not None else FileStore(self.root)
        self._clock = clock
        self._monotonic = monotonic
        self._overrides = {key: dict(value) for key, value in (overrides or {}).items()}
        self._classes = dict(connectors) if connectors is not None else None
        self._on_alert = on_alert
        self._open: dict[str, Connector] = {}
        #: When the account of each open connector was added: one added again is another account.
        self._opened_for: dict[str, datetime] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._lock_wait = lock_wait
        self._documents = DocumentLock(
            self.root, lock_wait=lock_wait, monotonic=monotonic, tasks=self._locks
        )
        self._machine = AuthMachine(
            self.store, clock, on_alert, self._signed_in, self._documents.hold
        )
        self._abandoned = abandoned
        if move_files:
            account_files.migrate(
                self.root,
                lambda: [(item.connector, item.account) for item in self.store.list()],
                lock_wait=lock_wait,
                monotonic=monotonic,
            )

    async def __aenter__(self) -> ConnectorService:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close every watch and connector it opened; errors on close are logged, not raised."""
        await stream.close_all(self)
        opened, self._open = self._open, {}
        for key in sorted(opened):
            try:
                await opened[key].close()
            except Exception as exc:
                logger.warning("closing %s failed: %s", key, type(exc).__name__)
        clients, self._clients = self._clients, {}
        for key in sorted(clients):
            with contextlib.suppress(Exception):
                await clients[key].aclose()

    # ------------------------------------------------------------------ helpers

    def _source(self) -> dict[tuple[str, Environment], type[Connector]]:
        """The registry, or the injected classes expanded to one key per environment.

        ``connectors=`` is the test seam: a class map keyed by id is turned into the same
        ``(id, Environment)`` shape the registry uses, so both paths resolve identically.
        """
        if self._classes is None:
            return registry.discover()
        return {
            (cls.id, environment): cls
            for cls in self._classes.values()
            for environment in cls.capabilities.environments
        }

    def _connector_class(self, connector_id: str, environment: Environment) -> type[Connector]:
        """The class of a stored account: never the other environment's (C15).

        An account made before the sandbox connectors resolves to its venue's sandbox
        connector under its old id (``registry.resolve_account``). ``add_account`` and a call by
        connector id never come here.
        """
        return registry.resolve_account(connector_id, environment, self._source())

    def _account_class(self, document: AccountDocument) -> type[Connector]:
        """The class of a stored account. An account whose plugin was removed is refused as
        ``ConnectorEnvironmentUnavailable``, also when the whole connector id is gone: the id is
        known, from the account, and the error names the plugin to install."""
        try:
            return self._connector_class(document.connector, document.environment)
        except ConnectorNotFound:
            plugin = self._known_plugins().get(document.connector)
        install = f"Install the plugin '{plugin}'" if plugin else "Install the plugin that ships it"
        error = ConnectorEnvironmentUnavailable(
            document.connector, document.environment.value, served=()
        )
        error.args = (
            f"connector '{document.connector}' of account '{document.key}' is not installed. "
            f"{install} to use the account, or delete it with "
            f"'vth connectors remove {document.key}'.",
        )
        error.details["install"] = plugin
        raise error

    def _plugins_path(self) -> Path:
        return self.root / "plugins.json"

    def _known_plugins(self) -> dict[str, str]:
        """``{connector id: distribution}`` as last kept; a file that cannot be read is empty."""
        try:
            kept = json.loads(self._plugins_path().read_bytes())
        except (OSError, ValueError):
            return {}
        if not isinstance(kept, dict):
            return {}
        return {key: name for key, name in kept.items() if isinstance(name, str) and name}

    def _keep_plugins(self) -> dict[type[Connector], str]:
        """The distribution of each connector class an installed plugin ships, and keep its id.

        The names outlive the plugin, so an account can still say what to install. A name that
        cannot be written is logged and changes nothing else.
        """
        if self._classes is not None:
            return {}
        shipped = {
            cls: origin.package
            for cls in registry.discover().values()
            if (origin := install_proof.origin_of(cls)) is not None
        }
        known = self._known_plugins()
        names = {**known, **{cls.id: name for cls, name in shipped.items()}}
        if names != known:
            try:
                self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
                document = json.dumps(names, sort_keys=True) + "\n"
                atomic_write(self._plugins_path(), document.encode())
            except OSError as exc:
                logger.warning("the plugin names were not kept: %s", type(exc).__name__)
        return shipped

    def _env_fields(self, cls: type[Connector]) -> dict[str, str]:
        declared = {spec.name for spec in cls.fields}
        values = self._overrides.get(cls.id, {})
        return {name: values[name] for name in sorted(values) if name in declared}

    def _stored(self, ref: AccountRef) -> AccountDocument:
        """The document of an account, whether or not its connector is installed."""
        document = self.store.load(ref.connector, ref.account)
        if document is None:
            # An unknown connector id is CONNECTOR_NOT_FOUND, ahead of "account does not exist".
            available = self._source()
            installed = bool(registry.served_by(ref.connector, available))
            if not installed and ref.connector not in KNOWN_LIVE:
                raise ConnectorNotFound(ref.connector, sorted({known for known, _ in available}))
            use = ref.connector
            if not installed:
                use = registry.LEGACY_SANDBOX.get(ref.connector, ref.connector)
            raise ConnectorConfigError(
                f"account '{ref.key}' does not exist. Add it with "
                f"'vth connectors add {use} --account {ref.account}'.",
                field="account",
            )
        return document

    def _document(self, ref: AccountRef) -> AccountDocument:
        """The document of an account that an installed connector serves."""
        document = self._stored(ref)
        # The class chosen here is the one the whole read path must use.
        self._account_class(document)
        return document

    def _save(self, document: AccountDocument, **changes: Any) -> AccountDocument:
        updated = replace(document, updated_at=self._clock(), **changes)
        self.store.save(updated)
        return updated

    def _document_locked(self, ref: AccountRef) -> AbstractContextManager[None]:
        """The account lock for one load-change-save of the document (``document_lock``)."""
        return self._documents.hold(ref.connector, ref.account)

    def halt_path(self, ref: AccountRef) -> Path:
        """``<home>/connectors/<stem>.halt``; its presence stops every submit."""
        return account_files.account_file(self.root, ref.connector, ref.account, ".halt")

    def _secrets(self, document: AccountDocument) -> list[str]:
        """Every secret value of the account, stored or from the environment, to mask a reason."""
        cls = self._connector_class(document.connector, document.environment)
        values = {**document.fields, **self._env_fields(cls)}
        found = [
            values[spec.name]
            for spec in cls.fields
            if spec.kind is FieldKind.SECRET and spec.name in values
        ]
        kept = document.session.get("values")
        token = kept.get("token") if isinstance(kept, dict) else None
        return [*found, token] if isinstance(token, str) and token else found

    def _record(
        self,
        document: AccountDocument,
        kind: str,
        reason: str | None = None,
        caps: Mapping[str, Any] | None = None,
    ) -> None:
        """Append one event to the account's trail (``trail``), after the change is made.

        A trail that cannot be written is logged and goes no further: a halt happens, and an
        enable or a sign-in stands, even when its line is lost. The audit of the orders is
        separate and unchanged.
        """
        try:
            trail.append_event(
                self.root,
                document.connector,
                document.account,
                at=self._clock(),
                kind=kind,
                actor=self.actor,
                reason=reason,
                caps=caps,
                secrets=self._secrets(document),
                lock_wait=self._lock_wait,
                turn=trail.scheduled_turn(self._home, self.actor),
            )
        except OSError as exc:
            logger.warning(
                "the %s of %s was not recorded: %s", kind, document.key, type(exc).__name__
            )

    def _signed_in(self, document: AccountDocument) -> None:
        """A successful ``connectors auth`` (``AuthMachine`` calls it once the plan is done)."""
        self._record(document, "sign_in")

    def audit(self, target: str) -> OrderAudit:
        """The order audit of one account."""
        ref = AccountRef.parse(target)
        return OrderAudit(trail.orders_path(self.root, ref.connector, ref.account))

    def send_journal(self, target: str) -> SendJournal:
        """The send journal of one account: every id handed to its connector (D9)."""
        ref = AccountRef.parse(target)
        return SendJournal(
            account_files.account_file(self.root, ref.connector, ref.account, ".sends.jsonl")
        )

    def fill_journal(self, target: str) -> FillJournal:
        """The fill journal of one account: each fill a read got from its venue (section 5.7)."""
        ref = AccountRef.parse(target)
        return FillJournal.for_account(self.root, ref.connector, ref.account)

    def _holdings(self, ref: AccountRef) -> _Holdings:
        """The held ids, the sends the caps count, unchecked damaged audit lines, the journal.

        An id still readable in a damaged line is held too, checked or not (section 5.6).
        """
        journal = self.send_journal(ref.key).read()
        scan = read_audit(self.audit(ref.key).path)
        held = reservations(journal, scan.rows)
        for line in scan.damaged:
            for order_id in line.ids:
                held.setdefault(order_id, Reservation(order_id, "", None, None))
        damaged = unchecked(scan, self._checked_path(ref)) if scan.damaged else []
        return _Holdings(held, counted_sends(journal, scan.rows), damaged, journal)

    def _checked_path(self, ref: AccountRef) -> Path:
        """``<stem>.audit-checked.jsonl``: written by hand only, never by code."""
        return account_files.account_file(
            self.root, ref.connector, ref.account, ".audit-checked.jsonl"
        )

    def _lock(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = self._locks[key] = asyncio.Lock()
        return lock

    @contextlib.asynccontextmanager
    async def _hold(
        self, ref: AccountRef, gone: Gone | None, order_id: str
    ) -> AsyncIterator[ConnectorError | None]:
        """Hold the account lock for a submit: the in-process ``asyncio.Lock``, then the file lock.

        ``lock_wait`` counts from here and covers both waits together. When it runs out, the wait
        in either lock ends holding nothing and yields the ``RateLimited`` refusal. When ``gone()``
        turns true it ends the same way with the ``CANCELLED`` refusal; so does a caller found gone
        once both are held. A cancel does not come here: its wait in the process has no limit.
        """
        lock = self._lock(ref.key)
        deadline = self._monotonic() + self._lock_wait
        held = True
        if gone is None:  # it takes its place at once, before a cancel that is called after it
            try:
                async with asyncio.timeout(self._lock_wait):
                    await lock.acquire()
            except TimeoutError:
                held = False
        else:
            left = gone
            held = await queue(
                lock, lambda: left() or (lock.locked() and self._monotonic() >= deadline)
            )
        if not held:
            alone = gone is not None and gone()
            yield caller_left(ref.key, order_id) if alone else _busy("call", ref.key)
            return
        try:
            async with self._account_lock(ref, gone, order_id, deadline) as busy:
                if busy is None and gone is not None and gone():
                    busy = caller_left(ref.key, order_id)
                yield busy
        finally:
            lock.release()

    @contextlib.asynccontextmanager
    async def _account_lock(
        self,
        ref: AccountRef,
        gone: Gone | None = None,
        order_id: str = "",
        deadline: float | None = None,
    ) -> AsyncIterator[ConnectorError | None]:
        """Hold the account's file lock, shared with every process on this home.

        It polls every 50 ms on the injected monotonic clock, for up to ``lock_wait`` seconds or,
        for a submit, until its ``deadline``; a lock it gets after that it gives back. It
        yields ``None`` while it holds the lock. When the wait runs out, or ``gone()`` turns true,
        it holds nothing and yields the refusal (``RateLimited`` or ``CANCELLED``), which the
        caller audits and raises before any venue call.
        The operating system frees the lock of a process that dies holding it.
        """
        lock = FileLock(account_files.lock_file(self.root, ref.connector, ref.account))
        until = self._monotonic() + self._lock_wait if deadline is None else deadline
        while not lock.try_acquire():
            if gone is not None and gone():
                yield caller_left(ref.key, order_id)
                return
            if self._monotonic() >= until:
                yield _busy("process", ref.key)
                return
            await asyncio.sleep(_LOCK_POLL_SECONDS)
        if deadline is not None and self._monotonic() > deadline:
            lock.release()
            yield _busy("process", ref.key)
            return
        try:
            with self._documents.marked(ref.connector, ref.account):
                yield None
        finally:
            lock.release()

    def _view(self, document: AccountDocument) -> dict[str, Any]:
        """The redacted account. ``unavailable`` is ``None``, or ``{reason, plugin}`` when no
        installed connector serves it; its stored fields then all count as secret."""
        try:
            cls = self._account_class(document)
        except ConnectorEnvironmentUnavailable as gone:
            view = document.redacted()
            view["unavailable"] = {"reason": str(gone), "plugin": gone.details["install"]}
        else:
            view = document.redacted(cls.fields, self._env_fields(cls))
            view["unavailable"] = None
        view["halted"] = self.halt_path(AccountRef(document.connector, document.account)).exists()
        return view

    @staticmethod
    async def _venue(call: Awaitable[T], *, sending: bool = False) -> T:
        """Await a connector call; a non-connector exception becomes ``VenueUnavailable``.

        Only the exception class name is kept (``details.cause``): its text may carry a URL,
        a header or a token, so it never reaches a message, a log line or the audit. After an
        order send (``sending``) the outcome is unknown, so the message says to reconcile.
        """
        try:
            return await call
        except ConnectorError:
            raise
        except Exception as exc:
            cause = type(exc).__name__
            logger.warning("connector call failed with %s", cause)
            error = VenueUnavailable(
                f"the venue call failed ({cause}); the outcome is unknown. Reconcile at the venue "
                f"{RECONCILE_WITH} Run 'vth connectors doctor' if it keeps failing."
                if sending
                else f"the venue call failed ({cause}). Retry later; run 'vth connectors doctor' "
                "if it keeps failing."
            )
            error.details["cause"] = cause
            raise error from None

    def _config(self, document: AccountDocument, cls: type[Connector]) -> ConnectorConfig:
        fields = dict(document.fields)
        fields.update(self._env_fields(cls))
        return ConnectorConfig(
            connector_id=document.connector,
            account=document.account,
            environment=document.environment,
            fields=fields,
        )

    async def _connector(self, document: AccountDocument) -> Connector:
        cached = self._open.get(document.key)
        if cached is not None and (
            cached.environment is document.environment
            and self._opened_for.get(document.key) == document.created_at
            and not (document.key in self._reading and self._order_refusal(document) is None)
        ):
            if self.demo_only:
                demo_guard.require_demo_connector(document.connector, cached, self._order_proof)
            return cached
        if cached is not None:
            await self._drop(document.key)
        cls = self._connector_class(document.connector, document.environment)
        if self.demo_only or (self._agent and self._agent_problem(document) is None):
            connector = await self._demo_connector(document, cls)
        else:
            connector = await self._guarded_connector(document, cls)
        await self._venue(connector.connect())
        self._open[document.key] = connector
        self._opened_for[document.key] = document.created_at
        return connector

    async def _guarded_connector(
        self, document: AccountDocument, cls: type[Connector]
    ) -> Connector:
        """Build a connector on the core's HTTP client: ``GET`` to its hosts, and more only for an
        account with the order right (``demo_guard.client_rule``)."""
        environment = document.environment
        base_url = demo_guard.class_base_url(cls, environment)
        rule = demo_guard.client_rule(
            document.connector, environment, cls, base_url, proof=self._order_proof
        )
        client = demo_guard.account_client(document.connector, rule, base_url, self._transport)
        connector = await self._on_client(document, cls, client, demo=False)
        if not rule.writes:
            self._reading.add(document.key)
        return connector

    async def _on_client(
        self,
        document: AccountDocument,
        cls: type[Connector],
        client: httpx.AsyncClient,
        *,
        demo: bool,
    ) -> Connector:
        """Build a connector on ``client``, which the service closes when it drops it; with
        ``demo`` the built connector is proved a demo one too."""
        try:
            connector = cls(self._config(document, cls), http=client, clock=self._clock)
            if demo:
                demo_guard.require_demo_connector(document.connector, connector, self._order_proof)
        except BaseException:
            await client.aclose()
            raise
        stale = self._clients.pop(document.key, None)
        if stale is not None:
            with contextlib.suppress(Exception):
                await stale.aclose()
        self._clients[document.key] = client
        return connector

    async def _demo_connector(self, document: AccountDocument, cls: type[Connector]) -> Connector:
        """Build a connector in demo-only mode, or for an agent on a proved demo account: proved
        before it is built and before ``connect()``.

        It gets the demo guard's HTTP client (``demo_guard.demo_client``), which the service
        closes when it drops the connector. An agent's client asks for the stored account again
        before each write leaves: a connector may look something up after the service's last check.
        """
        environment = document.environment
        base_url = demo_guard.class_base_url(cls, environment)
        self._require_demo(document.connector, environment, cls, base_url)
        transport = self._transport
        if self._agent:
            from vector_trading.services.live_session_base import SendGate

            def refused() -> bool:
                problem = self._agent_problem(self.store.load(document.connector, document.account))
                if problem is not None:
                    raise problem
                return False

            transport = SendGate(refused, transport)
        client = demo_guard.demo_client(document.connector, transport)
        return await self._on_client(document, cls, client, demo=True)

    def _require_demo(
        self, connector_id: str, environment: Environment, cls: object, base_url: str | None
    ) -> None:
        """``demo_guard.require_demo_endpoint`` with this service's proof of the class."""
        demo_guard.require_demo_class(connector_id, environment, cls, self._order_proof)
        demo_guard.require_demo_url(connector_id, base_url)

    def _order_right(
        self, document: AccountDocument, connector: Connector | None = None
    ) -> demo_guard.OrderRight:
        """The right of an account to order, or ``AccountHalted`` (guard ``order_right``).

        Every submit, cancel and enable asks here. The class is the one that serves the account
        now, at its default URL; with ``connector`` it is the open connector's, at the URL it
        resolves now.
        """
        environment = document.environment
        if connector is None:
            cls = self._connector_class(document.connector, environment)
            base_url = demo_guard.class_base_url(cls, environment)
        else:
            cls = type(connector)
            base_url = connector.resolve_base_url(environment)
        return demo_guard.require_order_right(
            document.connector, environment, cls, base_url, proof=self._order_proof
        )

    @staticmethod
    def _needs_enable(document: AccountDocument, right: demo_guard.OrderRight | None) -> bool:
        """Whether a real order needs ``live_enabled``: on every ``LIVE`` account, and wherever
        the right is "after enable"."""
        return document.environment is Environment.LIVE or (
            right is not None and right.needs_enable
        )

    def _order_refusal(self, document: AccountDocument) -> AccountHalted | None:
        """Why the account may not order, or ``None``."""
        try:
            self._order_right(document)
        except AccountHalted as refusal:
            return refusal
        return None

    def _refuse_order(
        self,
        ref: AccountRef,
        document: AccountDocument,
        action: str,
        request: OrderRequest | None = None,
        client_order_id: str | None = None,
    ) -> None:
        """Raise the refusal of an account without the order right, with its audit row.

        It runs before the account lock, the credentials and the connector's code. A refused
        enable is a ``submit`` row that sent nothing and names no order: the readers of the audit
        know two actions, and a line with a third would count as damaged (section 5.6).
        """
        started = self._monotonic()
        refusal = self._order_refusal(document)
        if refusal is None:
            return
        attempt = _Attempt()
        detail = f"enable: {refusal}" if action == "enable" else str(refusal)
        attempt.risk["checks"].append({"name": "order_right", "ok": False, "detail": detail})
        row = "submit" if action == "enable" else action
        self._audit_row(
            ref,
            document,
            row,
            False,
            request,
            attempt,
            started,
            error=refusal,
            client_order_id=client_order_id,
        )
        raise refusal

    def _demo_problem(self, document: AccountDocument) -> AccountHalted | None:
        """The demo-only refusal of an account (its class's default URL), or ``None``."""
        try:
            cls: type[Connector] | None = self._connector_class(
                document.connector, document.environment
            )
        except ConnectorError:
            cls = None
        base_url = None if cls is None else demo_guard.class_base_url(cls, document.environment)
        try:
            self._require_demo(document.connector, document.environment, cls, base_url)
        except AccountHalted as refusal:
            return refusal
        return None

    @staticmethod
    def _agent_problem(document: AccountDocument | None) -> ConnectorError | None:
        """Why an agent may not send on this stored account, or ``None`` when it is proved demo.

        ``live_session_base`` builds on this module, so it is imported here and not above.
        """
        from vector_trading.services.live_session_base import SessionRefused, require_demo_account

        try:
            require_demo_account(document)
        except SessionRefused as refusal:
            return refusal
        return None

    async def _drop(self, key: str) -> None:
        self._reading.discard(key)
        connector = self._open.pop(key, None)
        if connector is not None:
            with contextlib.suppress(Exception):
                await connector.close()
        client = self._clients.pop(key, None)
        if client is not None:
            with contextlib.suppress(Exception):
                await client.aclose()

    async def _authenticated(self, ref: AccountRef) -> tuple[Connector, AccountDocument]:
        document = self._document(ref)
        connector = await self._connector(document)
        cls = self._connector_class(document.connector, document.environment)
        document = await self._venue(
            self._machine.ensure_authenticated(connector, document, overrides=self._env_fields(cls))
        )
        return connector, document

    def _remember_orders(
        self, connector: Connector, ref: AccountRef, *, settled: bool = True
    ) -> None:
        """Tell a connector that asks for them the orders this home sent (``RemembersOrders``).

        For a venue that keeps no client id the source is the order audit: a real submit with the
        venue's acknowledgement. A venue id that several client ids were acknowledged with belongs
        to the last of them (a sandbox may start its numbers again), and a row that is not an order
        is no evidence. The same rows give the send times (``RemembersSendTimes``), one for each
        acknowledged client id: of its last row, and none when that row has no time to be read.

        An order that was settled as ``at_venue`` is told too, with the time of its send journal
        line; an acknowledgement goes first (SEND-R12). Only a demo account has such lines.
        ``find_order`` runs without ``settled``: it asks what the venue has.
        """

        def time_of(ack: Mapping[str, Any]) -> datetime | None:
            try:
                at = datetime.fromisoformat(ack["submitted_at"])
                return None if at.utcoffset() is None else at.astimezone(UTC)
            except (KeyError, TypeError, ValueError, OverflowError):
                return None

        if not isinstance(connector, RemembersOrders):
            return
        if getattr(connector, "names_by_client_id", False):
            connector.remember_orders(self._handed_over_orders(ref, settled=settled))
            return
        owner: dict[str, tuple[str, OrderRequest]] = {}
        sent_at: dict[str, datetime | None] = {}
        rows = self.audit(ref.key).read()
        for row in rows:
            ack, request = row.get("result"), row.get("request")
            if row.get("action") != "submit" or not row.get("sent") or row.get("dry_run"):
                continue
            if not isinstance(ack, dict) or not isinstance(request, dict):
                continue
            venue_id = ack.get("venue_order_id")
            if row.get("environment") != connector.environment.value or not venue_id:
                continue
            try:
                order = _order_request(request)
            except ConnectorConfigError:
                continue
            owner[str(venue_id)] = (order.client_order_id, order)
            sent_at[order.client_order_id] = time_of(ack)
        demo = connector.environment is Environment.SANDBOX
        found = self._settled_orders(ref, rows) if settled and demo else {}
        for order_id, (venue_id, line) in found.items():
            with contextlib.suppress(ConnectorConfigError):
                order = _order_request(line.request or {})
                if order.client_order_id == order_id and order_id not in sent_at:
                    owner[venue_id] = (order_id, order)
                    sent_at[order_id] = datetime.fromisoformat(line.at)
        if isinstance(connector, RemembersSendTimes):
            connector.remember_send_times(
                {order_id: at for order_id, at in sent_at.items() if at is not None}
            )
        connector.remember_orders(
            {order_id: (venue_id, order) for venue_id, (order_id, order) in owner.items()}
        )

    def _names(self, ref: AccountRef, source: Callable[[], T], nothing: T) -> T:
        """What a file of the account says about the names of its orders; ``nothing`` when it cannot
        be read, which is logged and stops no read of the venue."""
        try:
            return source()
        except (ConnectorError, OSError, ValueError, RecursionError) as exc:
            logger.warning(
                "%s: the sent orders could not all be read (%s); an order id may show as the "
                "venue has it",
                ref.key,
                type(exc).__name__,
            )
            return nothing

    def _settled_orders(
        self, ref: AccountRef, rows: Iterable[Mapping[str, Any]]
    ) -> dict[str, tuple[str, Reservation]]:
        """The orders that the session journal settled as ``at_venue``: client id -> (the venue's
        id, the send journal line). ``rows`` is the order audit, whose names go first.

        ``live_journal`` builds on this module, so it is imported here and not above.
        """
        from vector_trading.services.live_journal import Journal, settled_at_venue

        nothing: dict[str, dict[str, Any]] = {}
        settled = self._names(ref, Journal(self._home, ref).settled, nothing)
        names = settled_at_venue(settled, acknowledged(rows))
        if not names:
            return {}
        sends: dict[str, Reservation] = self._names(ref, self.send_journal(ref.key).read, {})
        return {
            order_id: (venue_id, sends[order_id])
            for order_id, venue_id in names.items()
            if order_id in sends
        }

    def _handed_over_orders(
        self, ref: AccountRef, *, settled: bool
    ) -> dict[str, tuple[str, OrderRequest]]:
        """Every order this home handed over: client id -> (the venue's id or ``""``, the order).

        The send journal has an order before it is sent, so a fill that another process reads
        meanwhile has its name; the order audit has those from before the journal. Only names come
        from here: a file that cannot be read is logged and never stops a read or a cancel. The
        account lock is not taken: a read must not wait for a submit.
        """

        rows: list[dict[str, Any]] = self._names(ref, self.audit(ref.key).read, [])
        journal: dict[str, Reservation] = self._names(ref, self.send_journal(ref.key).read, {})
        acks = {
            str(row.get("client_order_id")): row["result"].get("venue_order_id")
            for row in rows
            if row.get("action") == "submit" and isinstance(row.get("result"), dict)
        }
        found = self._settled_orders(ref, rows) if settled else {}
        for order_id, (venue_id, _) in found.items():
            acks[order_id] = acks.get(order_id) or venue_id
        orders: dict[str, tuple[str, OrderRequest]] = {}
        for order_id, sent in reservations(journal, rows).items():
            with contextlib.suppress(ConnectorConfigError):
                order = _order_request(sent.request or {})
                if order.client_order_id == order_id:
                    orders[order_id] = (str(acks.get(order_id) or ""), order)
        return orders

    # ------------------------------------------------------------------ accounts

    def accounts(self) -> list[dict[str, Any]]:
        """Every account, redacted, sorted by ``<connector>:<account>``; one whose plugin was
        removed is listed too, with ``unavailable``."""
        return [self._view(document) for document in self.store.list()]

    def accounts_of_plugin(self, plugin: str) -> list[str]:
        """The keys of the accounts that become unavailable when the installed distribution
        ``plugin`` is removed. It also keeps the plugin's name for them. A plugin that does not
        load cannot say which ids it serves: ``ConnectorConfigError`` with its error."""
        wanted = install_proof.package_name(plugin)
        for lost in registry.broken() if self._classes is None and registry.discover() else ():
            if install_proof.package_name(lost.package) == wanted:
                raise ConnectorConfigError(f"the plugin '{plugin}' does not load: {lost.error}")
        shipped = {cls for cls, name in self._keep_plugins().items() if name == plugin}
        available = self._source()
        return [
            document.key
            for document in self.store.list()
            if available.get((document.connector, document.environment)) in shipped
        ]

    def get_account(self, target: str) -> dict[str, Any]:
        """One account, redacted."""
        return self._view(self._document(AccountRef.parse(target)))

    def add_account(
        self,
        target: str,
        *,
        environment: Environment | str | None = None,
        fields: Mapping[str, str] | None = None,
        max_order_value: Decimal | str | None = None,
        max_orders_per_day: int | None = None,
        max_notional_per_day: Decimal | str | None = None,
        caps_currency: str | None = None,
    ) -> dict[str, Any]:
        """Create an account; every given field and limit validates before anything is written.

        The account takes its connector's environment (Spec 34, section 12.2); a given
        ``environment`` must equal it. An account never uses the alias of the accounts made
        before the sandbox connectors, and a ``LIVE`` account is refused over a send journal,
        audit or fill journal another environment left under its name. Fields may be left out and
        entered at the credentials step instead. ``caps_currency`` names the currency of the caps;
        no real order is sent until it is set.
        """
        ref = AccountRef.parse(target)
        available = self._source()
        if environment is None:
            env = registry.default_environment(ref.connector, available)
        else:
            try:
                env = Environment(str(environment).upper())
            except ValueError:
                raise ConnectorConfigError(
                    f"environment '{environment}' must be SANDBOX or LIVE.", field="environment"
                ) from None
        if self.demo_only:
            self._refuse_demo_account(ref, env)
        # The class is chosen before any field is validated and before anything is written, so a
        # wrong environment is refused with zero network (Spec 34, section 12.2).
        cls = registry.resolve_in(available, ref.connector, env)
        if self.demo_only:
            self._refuse_demo_account(ref, env, cls)
        values = self._validate_fields(cls, dict(fields or {}))
        cap = _decimal_arg("max_order_value", max_order_value)
        per_day = _count_arg("max_orders_per_day", max_orders_per_day)
        notional = _decimal_arg("max_notional_per_day", max_notional_per_day)
        currency = _currency_arg(caps_currency)
        if self.store.load(ref.connector, ref.account) is not None:
            raise ConnectorConfigError(
                f"account '{ref.key}' already exists. Remove it first or pick another name.",
                field="account",
            )
        self._refuse_earlier_files(ref)
        if env is Environment.LIVE:
            self._refuse_foreign_records(ref)
        now = self._clock()
        document = AccountDocument(
            connector=ref.connector,
            account=ref.account,
            environment=env,
            created_at=now,
            updated_at=now,
            fields=values,
            max_order_value=cap,
            max_orders_per_day=per_day,
            max_notional_per_day=notional,
            caps_currency=currency,
        )
        # The constructor applies the environment and production-host checks (C9). Its client
        # sends nothing at all.
        sealed = demo_guard.account_client(ref.connector, demo_guard.ClientRule((), False), None)
        cls(self._config(document, cls), http=sealed, clock=self._clock)
        self._keep_plugins()
        self.store.save(document)
        logger.info("added connector account %s (%s)", ref.key, env.value)
        return self._view(document)

    def _refuse_demo_account(
        self, ref: AccountRef, env: Environment, cls: type[Connector] | None = None
    ) -> None:
        """Demo-only mode adds only a ``SANDBOX`` account of an allowlisted connector."""
        details = {"reason": "demo_only", "guard": "demo_endpoint"}
        if env is not Environment.SANDBOX:
            raise ConnectorConfigError(
                f"demo-only mode (VT_DEMO_ONLY) adds no {env.value} account: '{ref.key}' must be "
                "SANDBOX. Nothing was written.",
                field="environment",
                details=details,
            )
        try:
            if ref.connector not in demo_guard.DEMO_ENDPOINTS:
                raise demo_guard.demo_refusal(ref.connector, "it is not on the demo allowlist")
            if cls is not None:
                base_url = demo_guard.class_base_url(cls, env)
                self._require_demo(ref.connector, env, cls, base_url)
        except AccountHalted as refusal:
            raise ConnectorConfigError(
                str(refusal).replace("Nothing was sent.", "Nothing was written."),
                field="connector",
                details=details,
            ) from None

    def _refuse_earlier_files(self, ref: AccountRef) -> None:
        """Refuse a new account while files carry its name as it was before ``account_files``.

        No account owned them when the service was built, so they are a removed account's, and
        under that name they may be another pair's: the person decides where they go.
        """
        earlier = account_files.earlier_files(self.root, ref.connector, ref.account)
        if earlier:
            stem = account_files.account_stem(ref.connector, ref.account)
            raise ConnectorConfigError(
                f"account '{ref.key}' cannot be added: {self.root} holds "
                f"{', '.join(path.name for path in earlier)}, files of an earlier account under "
                f"that name. To keep them with this account, rename each to start with '{stem}' "
                "instead; otherwise move them out of the folder. No file was changed.",
                field="account",
            )

    def _refuse_foreign_records(self, ref: AccountRef) -> None:
        """Refuse a ``LIVE`` account whose name holds records that are not a live account's.

        ``remove_account`` keeps the send journal, the audit and the fill journal, so a live
        account under the name of a sandbox one would answer a repeated id with the sandbox
        acknowledgement and send nothing, and would report the sandbox's fills as its own. Every
        audit row must say ``LIVE``; every send journal id and every fill's ``client_order_id``
        (their lines name no environment) must have a real ``LIVE`` send in the audit. A file
        that cannot be read, a damaged line or a fill state with no fill cannot be told and
        refuses too. Nothing is moved or deleted.
        """
        fill_journal = self.fill_journal(ref.key)
        try:
            journal = self.send_journal(ref.key).read()
            scan = read_audit(self.audit(ref.key).path)
            fills, unreadable_fills = fill_journal.read()
        except (ConnectorConfigError, OSError):
            raise _foreign_records(ref.key) from None
        claim_alone = not fills and os.path.lexists(fill_journal.state_path)
        live = Environment.LIVE.value
        sent_live = {
            row.get("client_order_id")
            for row in scan.rows
            if row.get("action") == "submit" and row.get("sent") and not row.get("dry_run")
        }
        if (
            scan.damaged
            or any(row.get("environment") != live for row in scan.rows)
            or not set(journal) <= sent_live
            or unreadable_fills
            or any(fill["client_order_id"] not in sent_live for fill in fills)
            or claim_alone
        ):
            raise _foreign_records(ref.key)

    @staticmethod
    def _validate_fields(cls: type[Connector], fields: dict[str, str]) -> dict[str, str]:
        specs = {spec.name: spec for spec in cls.fields}
        for name in sorted(fields):
            spec = specs.get(name)
            if spec is None:
                raise ConnectorConfigError(
                    f"connector '{cls.id}' has no field '{name}'. "
                    f"Fields: {', '.join(sorted(specs)) or 'none'}.",
                    field=name,
                )
            value = fields[name]
            if not isinstance(value, str) or not value:
                raise ConnectorConfigError(
                    f"field '{name}' must be a non-empty string.", field=name
                )
            if spec.kind is FieldKind.SELECT and value not in spec.options:
                raise ConnectorConfigError(
                    f"field '{name}' must be one of {', '.join(spec.options)}.", field=name
                )
            if spec.pattern is not None and re.fullmatch(spec.pattern, value) is None:
                raise ConnectorConfigError(
                    f"field '{name}' does not match its pattern.", field=name
                )
        return dict(sorted(fields.items()))

    async def remove_account(self, target: str) -> dict[str, Any]:
        """Delete the credential document, and with it the stored session. The order audit and a
        halt file stay. The account lock is held, so a sign-in that is being saved does not bring
        the account back. The connector need not be installed, and no venue is called."""
        ref = AccountRef.parse(target)
        self._stored(ref)
        with self._document_locked(ref):
            removed = self.store.delete(ref.connector, ref.account)
        await self._drop(ref.key)
        if not removed:
            raise ConnectorConfigError(f"account '{ref.key}' does not exist.", field="account")
        logger.info("removed connector account %s", ref.key)
        return {"key": ref.key, "removed": True}

    def refuse_enable(self, target: str) -> None:
        """Raise when the account may not order, so that nothing can enable it (audited)."""
        ref = AccountRef.parse(target)
        self._refuse_order(ref, self._document(ref), "enable")

    def enable_live(
        self,
        target: str,
        *,
        max_order_value: Decimal | str,
        max_orders_per_day: int | None = None,
        max_notional_per_day: Decimal | str | None = None,
        caps_currency: str | None = None,
    ) -> dict[str, Any]:
        """Allow real submits: sets ``live_enabled``, the caps and their currency.

        The per-order cap and ``caps_currency`` are required every time: enabling states the caps
        again, and the currency they are amounts in with them. A stored currency is never kept
        silently. An account without the order right is refused. In demo-only mode only an
        account of a demo connector is enabled: a ``LIVE`` account (``--live``) is refused.
        """
        cap = _decimal_arg("max_order_value", max_order_value)
        if cap is None:
            raise ConnectorConfigError(
                "enabling an account needs max_order_value.", field="max_order_value"
            )
        currency = _currency_arg(caps_currency)
        if currency is None:
            raise ConnectorConfigError(
                "enabling an account needs caps_currency: the currency the caps are amounts in, "
                "such as USDT or VND.",
                field="caps_currency",
            )
        ref = AccountRef.parse(target)
        current = self._document(ref)
        self._refuse_order(ref, current, "enable")
        if self.demo_only:
            refusal = self._demo_problem(current)
            if refusal is not None:
                raise refusal
        with self._document_locked(ref):
            current = self._document(ref)
            self._order_right(current)
            document = self._save(
                current,
                live_enabled=True,
                max_order_value=cap,
                max_orders_per_day=_count_arg("max_orders_per_day", max_orders_per_day),
                max_notional_per_day=_decimal_arg("max_notional_per_day", max_notional_per_day),
                caps_currency=currency,
            )
        logger.warning("account %s: live submits enabled, cap %s %s", document.key, cap, currency)
        self._record(
            document,
            "enable",
            caps={
                "max_order_value": str(document.max_order_value),
                "max_orders_per_day": document.max_orders_per_day,
                "max_notional_per_day": (
                    None
                    if document.max_notional_per_day is None
                    else str(document.max_notional_per_day)
                ),
                "caps_currency": document.caps_currency,
            },
        )
        return self._view(document)

    def disable(self, target: str) -> dict[str, Any]:
        """Clear ``live_enabled``; caps are kept. A ``SANDBOX`` account with a cap still sends."""
        ref = AccountRef.parse(target)
        self._document(ref)
        with self._document_locked(ref):
            document = self._save(self._document(ref), live_enabled=False)
        logger.info("account %s: live submits disabled", document.key)
        self._record(document, "disable")
        return self._view(document)

    def halt(self, target: str, reason: str = "") -> dict[str, Any]:
        """Write the halt file; every submit is refused until ``resume``.

        The alert ``live_halted`` follows the write, through ``on_alert``; halting an account that
        is already halted raises none. A first halt also stamps the document's ``updated_at``
        with the halt time, which ``account.halted`` of the live export carries; a stamp that
        cannot be saved is logged and the halt stands.
        """
        ref = AccountRef.parse(target)
        document = self._document(ref)
        now = self._clock()
        at = format_audit_timestamp(now)
        already = account_files.write_halt(self.root, ref.connector, ref.account, at, reason)
        logger.warning("account %s halted", ref.key)
        if not already:
            try:  # read under the account lock: the stamp changes nothing else of the document
                with self._document_locked(ref):
                    current = self.store.load(ref.connector, ref.account)
                    if current is not None:
                        self.store.save(replace(current, updated_at=now))
            except Exception as exc:
                logger.warning("the halt time of %s was not saved: %s", ref.key, type(exc).__name__)
        self._record(document, "halt", reason)
        if not already:
            notify(
                self._on_alert,
                AccountAlert("live_halted", ref.key, document.environment, reason=reason),
            )
        return {"key": ref.key, "halted": True, "reason": reason}

    def halted(self, target: str) -> bool:
        """Whether the account's halt file is present; a local read, no venue call.

        Executors use this to skip a cancel while halted: the halt file stops every venue write,
        and a cancel is a write.
        """
        return self.halt_path(AccountRef.parse(target)).exists()

    def resume(self, target: str) -> dict[str, Any]:
        """Remove the halt file."""
        ref = AccountRef.parse(target)
        document = self._document(ref)
        with contextlib.suppress(FileNotFoundError):
            self.halt_path(ref).unlink()
        logger.info("account %s resumed", ref.key)
        self._record(document, "resume")
        return {"key": ref.key, "halted": False}

    # ------------------------------------------------------------------ auth

    async def auth(self, target: str, inputs: Mapping[str, str] | None = None) -> dict[str, Any]:
        """Advance the auth plan; ``step`` is the next descriptor, ``None`` once authenticated."""
        ref = AccountRef.parse(target)
        document = self._document(ref)
        cls = self._connector_class(document.connector, document.environment)
        connector = await self._connector(document)
        step, document = await self._venue(
            self._machine.advance(
                connector, document, dict(inputs or {}), overrides=self._env_fields(cls)
            )
        )
        return {
            "key": ref.key,
            "authenticated": step is None and connector.authenticated,
            "step": None if step is None else step.to_dict(),
            "account": self._view(document),
        }

    # ------------------------------------------------------------------ reads

    async def account_snapshot(self, target: str) -> dict[str, Any]:
        """Cash, equity and positions of the account."""
        connector, _ = await self._authenticated(AccountRef.parse(target))
        snapshot = await self._venue(connector.account())
        return snapshot.to_dict()

    async def instruments(self, target: str) -> list[dict[str, Any]]:
        """Instruments of ``<connector>:<account>``, or of ``<connector>`` when the source is
        static (no account needed)."""
        if ":" not in target:
            available = self._source()
            environment = registry.default_environment(target, available)
            cls = registry.resolve_in(available, target, environment)
            base_url = demo_guard.class_base_url(cls, environment)
            if self.demo_only:
                self._require_demo(target, environment, cls, base_url)
            if cls.capabilities.instrument_source != "static":
                raise ConnectorConfigError(
                    f"connector '{target}' lists instruments per account. Pass "
                    f"'{target}:<account>'.",
                    field="account",
                )
            hosts = demo_guard.client_rule(
                target, environment, cls, base_url, proof=self._order_proof
            ).hosts
            reads = demo_guard.ClientRule(hosts, writes=False)
            async with demo_guard.account_client(
                target, reads, base_url, self._transport
            ) as client:
                probe = cls(
                    ConnectorConfig(
                        connector_id=target, account="default", environment=environment
                    ),
                    http=client,
                    clock=self._clock,
                )
                await self._venue(probe.connect())
                try:
                    listed = await self._venue(probe.instruments())
                finally:
                    with contextlib.suppress(Exception):
                        await probe.close()
        else:
            connector = await self._connector(self._document(AccountRef.parse(target)))
            listed = await self._venue(connector.instruments())
        return [item.to_dict() for item in sorted(listed, key=lambda item: item.symbol)]

    async def instrument(self, target: str, symbol: str) -> dict[str, Any]:
        """One instrument of ``<connector>:<account>``, for a venue with or without a list of them.

        As with ``instruments`` it needs no sign-in and writes no audit row. An unknown symbol keeps
        the connector's error; an answer for another symbol is a config error.
        """
        document = self._document(AccountRef.parse(target))
        connector = await self._connector(document)
        return (await self._instrument_of(connector, document.connector, symbol)).to_dict()

    async def open_orders(self, target: str) -> list[dict[str, Any]]:
        """Orders still open at the venue, in the connector's deterministic order."""
        ref = AccountRef.parse(target)
        connector, _ = await self._authenticated(ref)
        self._remember_orders(connector, ref)
        return [state.to_dict() for state in await self._venue(connector.open_orders())]

    async def find_order(self, target: str, client_order_id: str) -> dict[str, Any] | None:
        """What became of an order this home handed over: its state, or ``None`` when the venue
        has no such order (Spec 33 section 14.9).

        The order and its time come from the send journal. It only reads: it works on a halted
        account, writes no audit row, and passes the checks of every other read. A connector
        without the read (``FindsOrders``) is ``CONNECTOR_CONFIG``, field ``find_order``.
        """
        ref = AccountRef.parse(target)
        cls = self._account_class(self._document(ref))
        if not issubclass(cls, FindsOrders):
            raise ConnectorConfigError(
                f"connector '{ref.connector}' cannot look an order up. Check "
                f"'vth connectors orders {ref.key}' and the venue's own order list.",
                field="find_order",
            )
        order, sent_at = await self._handed_over(ref, client_order_id)
        connector, _ = await self._authenticated(ref)
        self._remember_orders(connector, ref, settled=False)
        state = await self._venue(cast("FindsOrders", connector).find_order(order, sent_at))
        if state is None:
            return None
        if (
            not isinstance(state, OrderState)
            or state.client_order_id != client_order_id
            or not state.venue_order_id
        ):
            raise ConnectorConfigError(
                f"connector '{ref.connector}' answered find_order with something other than the "
                f"order '{client_order_id}' and its venue id. Fix the connector.",
                field="find_order",
            )
        return state.to_dict()

    async def _handed_over(
        self, ref: AccountRef, client_order_id: str
    ) -> tuple[OrderRequest, datetime]:
        """The order and the time of its send journal line, or ``ORDER_UNKNOWN``.

        The account lock is held for this one read, as for every read of that file: a submit that
        is still under way is waited for, and none is waiting while the venue is asked.
        """
        async with self._lock(ref.key), self._account_lock(ref) as busy:
            if busy is not None:
                raise busy
            sent = self.send_journal(ref.key).read().get(client_order_id)
        order: OrderRequest | None = None
        if sent is not None and sent.request is not None:
            with contextlib.suppress(ConnectorConfigError):
                order = _order_request(sent.request)
        if order is not None and not all(
            number is None or number.is_finite() for number in (order.qty, order.limit_price)
        ):
            order = None  # nothing equals NaN: a venue's own order would seem to be another one
        if sent is None or order is None or order.client_order_id != client_order_id:
            error = UnknownOrderState(
                f"the send journal of '{ref.key}' holds no order '{client_order_id}'"
                f"{'' if sent is None else ' with its content'}, so the venue cannot be asked for "
                "it. Reconcile with open_orders and fills_since.",
                client_order_id=client_order_id,
            )
            error.details["reason"] = "not_in_journal" if sent is None else "no_content"
            raise error
        return order, datetime.fromisoformat(sent.at)

    async def fills(self, target: str, cursor: str | None = None) -> dict[str, Any]:
        """The next page of fills after ``cursor`` (the resume token, C3).

        The page is kept in the account's fill journal (Spec 33 section 5.7) before it is
        returned; a journal failure is logged and the page is returned unchanged.
        """
        ref = AccountRef.parse(target)
        connector, _ = await self._authenticated(ref)
        self._remember_orders(connector, ref)
        read_at = self._clock()
        page = await self._venue(connector.fills_since(cursor))
        await self._keep_fills(ref, cursor, page, read_at)
        return page.to_dict()

    async def _keep_fills(
        self, ref: AccountRef, cursor: str | None, page: FillsPage, read_at: datetime
    ) -> None:
        """Store the page in the fill journal under its own lock; never raises.

        The lock is polled every 50 ms for up to ``_FILLS_LOCK_WAIT_SECONDS`` on the injected
        monotonic clock. A page with a fill whose price the venue did not give is not stored: the
        journal holds amounts only, and it must not claim to hold every fill. The write runs in a
        worker thread that releases the lock itself, so a
        caller cancelled meanwhile neither blocks the loop on a large journal nor cuts the write.
        """
        if any(fill.price is None for fill in page.fills):
            logger.warning(_NOT_STORED, ref.key, "the price of a fill is unknown")
            return
        journal = self.fill_journal(ref.key)
        try:
            deadline = self._monotonic() + _FILLS_LOCK_WAIT_SECONDS
            while not journal.lock.try_acquire():
                if self._monotonic() >= deadline:
                    raise TimeoutError
                await asyncio.sleep(_LOCK_POLL_SECONDS)
        except Exception as exc:
            logger.warning(_NOT_STORED, ref.key, type(exc).__name__)
            return

        def store() -> int:
            try:
                return journal.record_locked(cursor, page, read_at)
            finally:
                journal.lock.release()

        task = asyncio.ensure_future(asyncio.to_thread(store))
        task.add_done_callback(lambda done: done.cancelled() or done.exception())
        try:
            await asyncio.shield(task)
        except Exception as exc:
            logger.warning(_NOT_STORED, ref.key, type(exc).__name__)

    async def watch(self, target: str, on_change: stream.OnChange, *symbols: str) -> None:
        """Hold the venue's event stream until closed; an event only starts a read (``stream``)."""
        await stream.watch(self, AccountRef.parse(target), on_change, symbols)

    async def quote(self, target: str, symbol: str, *, at: datetime | None = None) -> Quote | None:
        """The venue's touch (Spec 35 C21): authenticated, read-only, **no audit row**.

        It is allowed while the account is halted: the halt file stops submits, not reads. A
        connector whose ``supports_quote`` is false is never asked; the answer is ``None`` and the
        executor refuses with ``EXEC_NO_QUOTE``. So it is for a sandbox that reports a gap for the
        symbol (Spec 33 section 5.8). A venue error keeps its own code, and a connector that answers
        with something other than ``Quote`` is a config error.

        ``at`` is the snapshot reading the caller is building. It is passed to the connector:
        a fresh touch is stamped at that reading, while a cached or venue-timestamped touch
        keeps its own older ``at`` so the executor can refuse it as stale.
        """
        ref = AccountRef.parse(target)
        document = self._document(ref)
        cls = self._connector_class(document.connector, document.environment)
        if not cls.capabilities.supports_quote:
            return None
        connector, _ = await self._authenticated(ref)
        if await self._market_gap(connector, document, symbol) is not None:
            return None
        return await self._read_touch(connector, document.connector, symbol, at)

    async def _market_gap(
        self, connector: Connector, document: AccountDocument, symbol: str
    ) -> MarketGap | None:
        """What a ``SANDBOX`` account's connector says of a symbol without market data; no other
        account is asked (Spec 33 section 5.8). A read that fails keeps its error."""
        return (
            await self._venue(connector.market_gap(symbol))
            if document.environment is Environment.SANDBOX
            and isinstance(connector, MayLackMarketData)
            else None
        )

    async def _read_touch(
        self, connector: Connector, connector_id: str, symbol: str, at: datetime | None
    ) -> Quote | None:
        """One touch read; a venue error keeps its code and a non-``Quote`` is a config error."""
        answer = await self._venue(connector.quote(symbol, at=at))
        if answer is None:
            return None
        if not isinstance(answer, Quote):
            raise ConnectorConfigError(
                f"connector '{connector_id}' declares supports_quote but returned "
                f"{type(answer).__name__}, not a Quote. Fix the connector.",
                field="quote",
            )
        return answer

    def supports_quote(self, target: str) -> bool:
        """Whether the account's connector declares a touch; no session and no venue call."""
        ref = AccountRef.parse(target)
        document = self._document(ref)
        cls = self._connector_class(document.connector, document.environment)
        return bool(cls.capabilities.supports_quote)

    def finds_orders(self, target: str, *, unanswered: bool = False) -> bool:
        """Whether the account's connector can look up an order that the venue has acknowledged
        (``find_order``); no session and no venue call. With ``unanswered`` also one without an
        answer, and at any time: it goes by the client id, so no other order can be taken for it.
        """
        cls = self._account_class(self._document(AccountRef.parse(target)))
        named = bool(getattr(cls, "names_by_client_id", False))
        return issubclass(cls, FindsOrders) and (named or not unanswered)

    def order_forms(self, target: str) -> tuple[tuple[OrderType, ...], tuple[TimeInForce, ...]]:
        """The order types and the times in force that the account's connector declares; no session
        and no venue call."""
        ref = AccountRef.parse(target)
        document = self._document(ref)
        capabilities = self._connector_class(document.connector, document.environment).capabilities
        return capabilities.order_types, capabilities.tifs

    # ------------------------------------------------------------------ doctor

    async def doctor(self, target: str) -> list[dict[str, Any]]:
        """``{name, ok, detail, fix}`` checks; never a field value, never raises for a check."""
        ref = AccountRef.parse(target)
        document = self._document(ref)
        cls = self._connector_class(document.connector, document.environment)
        env_values = self._env_fields(cls)
        checks: list[dict[str, Any]] = []

        def add(name: str, ok: bool, detail: str, fix: str = "") -> None:
            checks.append({"name": name, "ok": ok, "detail": detail, "fix": "" if ok else fix})

        add(*self._half_row(document, cls))

        missing = [
            spec.name
            for spec in cls.fields
            if spec.required and not (document.fields.get(spec.name) or env_values.get(spec.name))
        ]
        add(
            "fields",
            not missing,
            "every required field is present"
            if not missing
            else f"missing field(s): {', '.join(missing)}",
            f"Run 'vth connectors auth {ref.key}' and provide the missing fields.",
        )

        now = self._clock()
        expires = document.session_expires_at()
        if document.pending is not None:
            state = "expired" if document.pending.expired(now) else "waiting for the user"
            add(
                "session",
                False,
                f"step '{document.pending.step_id}' is {state}",
                f"Run 'vth connectors auth {ref.key}' to finish the step.",
            )
        elif document.authenticated_at is None:
            add("session", False, "never authenticated", f"Run 'vth connectors auth {ref.key}'.")
        elif expires is not None and now >= expires:
            add(
                "session",
                False,
                "the stored session expired",
                f"Run 'vth connectors auth {ref.key}'.",
            )
        else:
            add("session", True, "a stored session is present")

        try:
            connector = await self._connector(document)
            with contextlib.suppress(AuthRequired):
                await self._venue(
                    self._machine.ensure_authenticated(connector, document, overrides=env_values)
                )
            for item in await self._venue(connector.doctor()):
                checks.append(item.to_dict())
        except ConnectorError as error:
            add(
                "connector",
                False,
                f"{error.code}: {error}",
                f"Run 'vth connectors doctor {ref.key}' again after fixing the cause.",
            )

        halted = self.halt_path(ref).exists()
        add(
            "halt",
            not halted,
            "no halt file" if not halted else "the account is halted; submits are refused",
            f"Run 'vth connectors resume {ref.key}'.",
        )
        add(*self._guard_summary(document, ref))
        return checks

    def _half_row(
        self, document: AccountDocument, cls: type[Connector]
    ) -> tuple[str, bool, str, str]:
        """Which module serves the account's environment, and whether the surface agrees.

        The class is the one the service resolved, so ``ok`` is false only when the descriptor
        document reports a different module for the same key (one of the two paths is wrong) or
        the halves cannot be described at all: a missing half is never rendered as a healthy row
        (Spec 34, sections 2.2 and 5).
        """
        environment = document.environment
        module = cls.__module__
        detail = f"{module} serves {environment.value}"
        reported: str | None = None
        if self._classes is None:
            try:
                rows = registry.describe_all()
            except ConnectorError as error:
                return ("half", False, detail, f"Fix the connector package: {error.code}.")
            listed = document.connector
            if registry.is_legacy_account(listed, environment):
                listed = registry.LEGACY_SANDBOX[listed]
            row = next((item for item in rows if item["id"] == listed), None)
            if row is not None:
                reported = next(
                    (
                        half["module"]
                        for half in row["halves"]
                        if half["environment"] == environment.value
                    ),
                    None,
                )
        if reported is None or reported == module:
            return ("half", True, detail, "")
        return (
            "half",
            False,
            f"{module} serves {environment.value} but '{document.connector}' reports {reported}",
            f"Reinstall the package that ships the {environment.value} half of "
            f"'{document.connector}'.",
        )

    def _guard_summary(
        self, document: AccountDocument, ref: AccountRef
    ) -> tuple[str, bool, str, str]:
        """The doctor's live-guard row. A dry-run-only account is healthy, so ``ok`` is true;
        it is false only for an inconsistent state."""
        cap = document.max_order_value
        try:
            needs_enable = self._needs_enable(document, self._order_right(document))
        except AccountHalted as refusal:
            return ("live_guard", True, f"no orders: {refusal}", "")
        if document.live_enabled and cap is None:
            return (
                "live_guard",
                False,
                "live_enabled is set without max_order_value",
                f"Run 'vth connectors enable {ref.key} --max-order-value N --caps-currency C'.",
            )
        currency = document.caps_currency
        if cap is None:
            detail = "dry run only: no max_order_value is set"
        elif currency is None:
            return (
                "live_guard",
                False,
                f"cap {cap} has no caps_currency: no real order is sent",
                f"Run 'vth connectors enable {ref.key} --max-order-value N --caps-currency C'.",
            )
        elif needs_enable and not document.live_enabled:
            kind = document.environment.value
            detail = f"dry run only: {kind} account without live_enabled (cap {cap} {currency})"
        else:
            detail = f"real submits allowed up to {cap} {currency} per order"
        return ("live_guard", True, detail, "")

    # ------------------------------------------------------------------ orders

    def _sent_today(self, target: str, now: datetime) -> tuple[set[str], Decimal]:
        """Ids handed to the venue today (UTC) and their summed value, as the caps count them."""
        today = self._sends_today(self._holdings(AccountRef.parse(target)).sends, now)
        return {item.client_order_id for item in today}, self._sum(today)[0]

    def sent_today(self, target: str) -> tuple[int, Decimal | None]:
        """How many orders the daily caps have counted today (UTC) and their summed value, which
        is ``None`` when one of them has no recorded value or the sum would round."""
        ref = AccountRef.parse(target)
        today = self._sends_today(self._holdings(ref).sends, self._clock())
        try:
            total, unvalued = self._sum(today)
        except valuation.InexactValue:
            return len(today), None
        return len(today), None if unvalued else total

    @staticmethod
    def _sends_today(sends: list[Reservation], now: datetime) -> list[Reservation]:
        """The sends of today (UTC). Every send counts, whatever its outcome: one killed
        mid-send or never answered too, and each resend an older release made."""
        day = format_audit_timestamp(now)[:10]
        return [item for item in sends if item.at.startswith(day)]

    @staticmethod
    def _sum(sends: list[Reservation]) -> tuple[Decimal, bool]:
        """The summed value and whether a send has none; exact (``valuation.exact_sum``),
        ``InexactValue`` when it would round."""
        values = [item.order_value for item in sends if item.order_value is not None]
        return valuation.exact_sum(values), len(values) < len(sends)

    async def submit(
        self,
        target: str,
        order: OrderRequest | Mapping[str, Any],
        *,
        dry_run: bool = True,
        reference_price: Decimal | str | None = None,
        abandoned: Gone | None = None,
        limits: CallerLimits | None = None,
    ) -> dict[str, Any]:
        """Check the live guard and, only with ``dry_run=False``, send the order.

        The service values the order at a trusted price (its limit, or the venue touch it reads
        here). ``reference_price`` is a floor on the value of a ``MARKET`` order: it can raise
        it, never lower it, and a ``LIMIT`` order ignores it. The same decimal string may travel
        in the order mapping as ``reference_price``; the explicit argument wins. An order that
        needs a touch and has no usable one is refused, check ``valuation``. The result carries
        ``dry_run``, ``would_submit``, ``risk`` (with ``price``, ``price_source`` and ``quote``),
        ``problems`` and, after a send, ``ack``.

        ``abandoned`` (default: the service's own) tells whether the caller has left: such a
        submit is refused as ``CANCELLED`` and audited, with nothing sent and the id not used, up
        to its last read right before the send journal line (``connectors.caller``).

        ``limits`` can only tighten the caps of the account and the age of the touch
        (``connectors.caller_limits``). With it
        a refusal has ``details.refused_by`` and a dry run ``refused_by``, both the guard that
        refused; an order above the caller's cap is refused by that cap only when no other guard
        refuses it.
        """
        ref = AccountRef.parse(target)
        request, order_price = _order_and_reference(order)
        hint = reference_price if reference_price is not None else order_price
        price_hint = _decimal_arg("reference_price", hint)
        gone = abandoned if abandoned is not None else self._abandoned
        if not dry_run:
            self._refuse_order(ref, self._document(ref), "submit", request)
        async with self._hold(ref, gone, request.client_order_id) as busy:
            started = self._monotonic()
            document = self._document(ref)
            attempt = _Attempt()
            if busy is not None:
                self._audit_row(
                    ref, document, "submit", dry_run, request, attempt, started, error=busy
                )
                raise busy
            try:
                result = await self._submit_locked(
                    ref, document, request, dry_run, price_hint, attempt, gone, limits
                )
            except _GuardFailed as stop:
                self._audit_row(
                    ref, document, "submit", dry_run, request, attempt, started, error=stop.error
                )
                name_guard(stop.error, limits, attempt.refused_by())
                raise stop.error from None
            except ConnectorError as error:
                self._audit_row(
                    ref, document, "submit", dry_run, request, attempt, started, error=error
                )
                name_guard(error, limits, None)
                raise
            except BaseException:
                # Cancelled or interrupted, possibly after the venue write: the row must land
                # (it feeds the daily caps) and the order must be reconciled, never assumed.
                self._audit_row(
                    ref,
                    document,
                    "submit",
                    dry_run,
                    request,
                    attempt,
                    started,
                    error=_interrupted("submit", request.client_order_id, attempt.sent),
                )
                raise
            outcome = {"would_submit": result["would_submit"]} if dry_run else result["ack"]
            self._audit_row(
                ref, document, "submit", dry_run, request, attempt, started, result=outcome
            )
            return result

    async def _submit_locked(
        self,
        ref: AccountRef,
        document: AccountDocument,
        request: OrderRequest,
        dry_run: bool,
        price_hint: Decimal | None,
        attempt: _Attempt,
        gone: Gone | None = None,
        limits: CallerLimits | None = None,
    ) -> dict[str, Any]:
        checks: list[dict[str, Any]] = attempt.risk["checks"]
        cap = document.max_order_value
        smaller = smaller_cap(limits, cap)
        currency = document.caps_currency
        attempt.risk["cap"] = None if smaller is None else str(smaller.value)
        attempt.risk["currency"] = currency

        def check(name: str, ok: bool, detail: str, error: ConnectorError | None = None) -> None:
            checks.append({"name": name, "ok": ok, "detail": detail})
            if not ok and isinstance(error, OverCap) and error.of == RUN:
                error.details["guard"] = name
                attempt.over = error  # every other guard comes first
                return
            if not ok and attempt.guard is None:
                attempt.guard = name
            if not ok and not dry_run and error is not None:
                if "guard" not in error.details and not isinstance(error, AuthRequired):
                    error.details["guard"] = name
                attempt.risk["ok"] = False
                raise _GuardFailed(error)

        right: demo_guard.OrderRight | None = None
        refusal: ConnectorError | None = None
        try:
            right = self._order_right(document)
        except AccountHalted as error:
            refusal = error
        check(
            "order_right",
            refusal is None,
            f"{document.connector} may order ({right.right.value})"
            if right is not None
            else str(refusal),
            refusal,
        )
        demo_refusal: ConnectorError | None = None
        if self._agent:
            demo_refusal = self._agent_problem(document)
            check(
                "agent_demo_account",
                demo_refusal is None,
                "an agent trades demo accounts, and this is one"
                if demo_refusal is None
                else str(demo_refusal),
                demo_refusal,
            )
        if self.demo_only and demo_refusal is None:
            demo_refusal = self._demo_problem(document)
            host = demo_guard.DEMO_ENDPOINTS.get(document.connector)
            check(
                "demo_endpoint",
                demo_refusal is None,
                f"demo only: {document.connector} sends to https://{host}"
                if demo_refusal is None
                else str(demo_refusal),
                demo_refusal,
            )
        halted = self.halt_path(ref).exists()
        check(
            "halt",
            not halted,
            "no halt file" if not halted else "the halt file is present",
            AccountHalted(
                f"account '{ref.key}' is halted. Run 'vth connectors resume {ref.key}'.",
                reason="halt",
            ),
        )
        if self._needs_enable(document, right):
            check(
                "live_enabled",
                document.live_enabled,
                "live_enabled is set" if document.live_enabled else "live_enabled is not set",
                ConnectorConfigError(
                    f"account '{ref.key}' is {document.environment.value} and not enabled. Run "
                    f"'vth connectors enable {ref.key} --max-order-value N --caps-currency C' to "
                    "allow real orders.",
                    field="live_enabled",
                ),
            )
        else:
            check("live_enabled", True, "not required for a SANDBOX account")
        check(
            "max_order_value",
            cap is not None,
            f"cap {cap}" if cap is not None else "no max_order_value is set",
            ConnectorConfigError(
                f"account '{ref.key}' has no max_order_value; a real order needs a cap. Run "
                f"'vth connectors enable {ref.key} --max-order-value N --caps-currency C'.",
                field="max_order_value",
            ),
        )
        if currency is None and not dry_run:
            check("caps_currency", False, "no caps_currency is set", _no_currency(ref.key))
        if refusal is not None or demo_refusal is not None:
            # A dry run never builds a connector that may not order, nor, for an agent or in
            # demo-only mode, one that is not a demo one.
            attempt.risk["ok"] = False
            return {
                "key": ref.key,
                "environment": document.environment.value,
                "dry_run": dry_run,
                "would_submit": False,
                "request": request.to_dict(),
                "risk": dict(attempt.risk),
                "problems": [],
            }

        connector = await self._connector(document)
        cls = self._connector_class(document.connector, document.environment)
        authenticated = True
        try:
            document = await self._venue(
                self._machine.ensure_authenticated(
                    connector, document, overrides=self._env_fields(cls)
                )
            )
            require_order_session(connector)
        except AuthRequired as error:
            authenticated = False
            check("authenticated", False, "authentication is required", error)
        else:
            check("authenticated", True, "the session is authenticated")

        constraints = await self._venue(connector.constraints(request.symbol))
        quoted_in = await self._quote_currency(connector, document.connector, constraints.symbol)
        if currency is None:
            check(
                "caps_currency",
                False,
                f"no caps_currency is set ({request.symbol} is quoted in {quoted_in})",
                _no_currency(ref.key),
            )
        else:
            check(
                "caps_currency",
                quoted_in == currency,
                f"{request.symbol} is quoted in {quoted_in}; the caps are in {currency}",
                _other_currency(request, quoted_in, currency),
            )
        gap = await self._market_gap(connector, document, request.symbol)
        if gap is not None and not gap.band_known:
            check("price_band", True, f"price band not checked: {gap.reason}")
        quote: Quote | None = None
        reason: str | None = None
        # A LIMIT order without its price cannot be valued; the constraints refuse it (D10).
        unpriced = request.type is OrderType.LIMIT and request.limit_price is None
        if gap is not None:
            # No touch to read: a LIMIT order is valued at its own price, a MARKET one at none.
            reason = "no_market_data" if request.type is OrderType.MARKET else None
        elif not unpriced and valuation.needs_touch(request):
            if not cls.capabilities.supports_quote:
                reason = "unsupported"
            elif not authenticated:
                reason = "missing"
            else:
                now = self._clock()
                quote = await self._read_touch(connector, document.connector, request.symbol, now)
                reason = valuation.touch_problem(
                    quote, symbol=constraints.symbol, now=now, max_age=quote_age(limits)
                )
            if quote is not None:
                touch = quote.to_dict()
                attempt.risk["quote"] = {key: touch[key] for key in ("bid", "ask", "at")}
        price: Decimal | None = None
        source: str | None = None
        order_value: Decimal | None = None
        if not unpriced and reason is None:
            trusted = valuation.trusted_price(request, quote, price_hint)
            if trusted is None:
                reason = "missing"
            else:
                price, source = trusted
                attempt.risk.update(price=str(price), price_source=source)
                try:
                    order_value = valuation.order_value(request.qty, price)
                except valuation.InexactValue:
                    reason = "inexact"
        if not unpriced:
            valued = f"valued at {price} ({source})"
            unvalued = gap.reason if gap is not None and reason == "no_market_data" else reason
            check(
                "valuation",
                reason is None,
                valued if reason is None else f"no trusted price: {unvalued}",
                _unvalued(request, reason or "", unvalued),
            )

        not_applicable = constraints.not_applicable(request, market_price=price)
        violations = constraints.ok(request, market_price=price)
        problems = [item for violation in violations for item in violation.problems]
        attempt.small = limits is not None and too_small(constraints, request, price)
        meets = "the request meets the instrument constraints"
        detail = one_sentence(problems).removesuffix(".") if problems else meets
        if price is not None:
            detail += f" at price {price}"
        if not_applicable:
            detail += (
                f" (not applicable: {', '.join(not_applicable)}; "
                "the order has no trusted price to value it)"
            )
        if problems:
            detail += "."
        check(
            "constraints",
            not problems,
            detail,
            ConstraintViolation(
                f"order {request.client_order_id} for {request.symbol} is rejected locally. "
                "Fix the request or fetch the instrument constraints again.",
                problems=problems,
            ),
        )

        if unpriced:
            # The constraints raise first. This stays: no order without a value is ever sent.
            check(
                "valuation",
                False,
                "no trusted price: a LIMIT order has no limit_price",
                ConnectorConfigError(
                    f"order {request.client_order_id} is a LIMIT order without a limit_price, "
                    "so it has no trusted price. Nothing was sent.",
                    field="valuation",
                    details={"reason": "missing"},
                ),
            )
        attempt.risk["order_value"] = None if order_value is None else str(order_value)

        def run_exactly(step: Callable[[], T]) -> T | None:
            try:
                with valuation.exactly():
                    return step()
            except valuation.InexactValue:
                note = "no trusted price: inexact (a cap sum would need rounding)"
                check("valuation", False, note, _unvalued(request, "inexact"))
                return None

        holdings = run_exactly(
            lambda: self._check_caps(ref, document, request, order_value, price, smaller, check)
        )
        #: The first send of this id, when this home used it. Without the files nobody can say.
        first = None if holdings is None else holdings.held.get(request.client_order_id)
        if (
            isinstance(connector, ChecksBeforeSending)
            and authenticated
            and holdings is not None
            and first is None
        ):
            await self._check_venue_rules(ref, connector, document, request, dry_run, check)

        # The last look, with no await from here to ``connector.submit``. A dry run takes it too.
        def once(name: str, ok: bool, detail: str, error: ConnectorError | None = None) -> None:
            """Name each guard that failed once. A dry run gets here with one, and so does an order
            above the caller's cap: the account's cap may refuse it now, and that comes first."""
            mine = attempt.over is not None and attempt.guard is None
            changed = mine and isinstance(error, OverCap) and error.of != RUN
            if changed or not any(item["name"] == name and not item["ok"] for item in checks):
                check(name, ok, detail, error)

        run_exactly(
            lambda: self._recheck_at_send(
                ref, request, order_value, price, quoted_in, once, connector, limits
            )
        )
        try:
            require_order_session(connector)
        except AuthRequired as error:
            once("authenticated", False, "the order session lapsed before the send", error)
        repeated: dict[str, Any] | None = None
        if dry_run and holdings is not None and attempt.over is None:
            repeated = self._foresee_line(ref, request, first, once)

        ok = all(item["ok"] for item in checks)
        attempt.risk["ok"] = ok
        result: dict[str, Any] = {
            "key": ref.key,
            "environment": document.environment.value,
            "dry_run": dry_run,
            "would_submit": ok,
            "request": request.to_dict(),
            "risk": dict(attempt.risk),
            "problems": problems,
        }
        if dry_run:
            if repeated is not None:
                result["ack"] = {**repeated, "duplicate": True}
            if limits is not None:
                result[REFUSED_BY] = attempt.refused_by()
                over = [] if attempt.over is None else attempt.over.problems
                result["problems"] = [*problems, *over]
            return result
        # The point of no return: no await from this read to ``connector.submit``.
        if gone is not None and gone():
            raise _GuardFailed(caller_left(ref.key, request.client_order_id))
        if attempt.over is not None:
            raise _GuardFailed(attempt.over)
        stored = self._reserve(ref, request, order_value, check, attempt)
        if stored is not None:
            result["ack"] = {**stored, "duplicate": True}
            return result
        try:
            ack = await self._venue(connector.submit(request), sending=True)
        except AuthRequired:
            self._machine.forget_session(connector, document)
            raise
        logger.info(
            "account %s order %s sent: %s%s",
            ref.key,
            request.client_order_id,
            ack.status.value,
            " (duplicate)" if ack.duplicate else "",
        )
        result["ack"] = ack.to_dict()
        return result

    async def _before_sending(self, ref: AccountRef, asked: Callable[[], Awaitable[None]]) -> None:
        """Run one check of a connector (``ChecksBeforeSending``) while its client only reads.

        A check that asked for more than ``GET`` is refused, also when the connector hid that.
        """
        with demo_guard.only_reads(ref.connector, self._clients.get(ref.key)) as refused:
            try:
                await self._venue(asked())
            except ConnectorError:
                if not refused:
                    raise
        if refused:
            raise refused[0]

    async def _check_venue_rules(
        self,
        ref: AccountRef,
        connector: ChecksBeforeSending,
        document: AccountDocument,
        request: OrderRequest,
        dry_run: bool,
        check: Callable[[str, bool, str, ConnectorError | None], None],
    ) -> None:
        """Ask the connector whether it would send the order (check ``venue_rules``).

        A check without an answer, such as one that met no connection, is no refusal: its error
        ends the submit, or the dry run, as that of every other read does.
        """
        try:
            await self._before_sending(ref, lambda: connector.check_order(request))
        except _NO_ANSWER as error:
            if isinstance(error, AuthRequired) and not dry_run:
                self._machine.forget_session(cast("Connector", connector), document)
            raise
        except ConnectorError as error:
            check("venue_rules", False, str(error), error)
        else:
            check("venue_rules", True, "the connector would send the order", None)

    async def _quote_currency(self, connector: Connector, connector_id: str, symbol: str) -> str:
        """The quote currency of ``symbol``, the symbol the constraints named."""
        return (await self._instrument_of(connector, connector_id, symbol)).quote

    async def _instrument_of(
        self, connector: Connector, connector_id: str, symbol: str
    ) -> Instrument:
        """``connector.instrument(symbol)``. A venue error keeps its code. An answer that is not an
        ``Instrument`` of ``symbol`` is a config error: nothing is sent on a guess.
        """
        answer = await self._venue(connector.instrument(symbol))
        if not isinstance(answer, Instrument) or answer.symbol != symbol:
            got = type(answer).__name__ if not isinstance(answer, Instrument) else answer.symbol
            raise ConnectorConfigError(
                f"connector '{connector_id}' answered instrument('{symbol}') with {got!r}, not "
                f"the Instrument of {symbol}. Fix the connector. Nothing was sent.",
                field="instrument",
            )
        return answer

    def _check_caps(
        self,
        ref: AccountRef,
        document: AccountDocument,
        request: OrderRequest,
        order_value: Decimal | None,
        price: Decimal | None,
        cap: OrderCap | None,
        check: Callable[[str, bool, str, ConnectorError | None], None],
    ) -> _Holdings | None:
        """``max_order_value`` (``cap``: the smaller one of the caller's and the account's) and the
        daily caps on the trusted ``order_value``, the quantity at ``price``.

        The caller runs it in ``valuation.exactly()``: the sums and the differences are exact. It
        returns what the files hold, or ``None`` when they cannot be read.
        """
        if order_value is not None and price is not None and cap is not None:
            check(
                "order_value",
                order_value <= cap.value,
                f"order value {order_value} against cap {cap.value}",
                OverCap(request, order_value, price, cap, ref.key),
            )

        try:
            holdings = self._holdings(ref)
        except ConnectorConfigError as error:
            check(error.field or "send_journal", False, str(error), error)
            return None
        held, damaged, journal = holdings.held, holdings.damaged, holdings.journal
        today = self._sends_today(holdings.sends, self._clock())
        sent_value, unvalued = self._sum(today)
        repeat = request.client_order_id in held
        if damaged and request.client_order_id not in journal:
            refusal = damage_refusal(
                self.audit(ref.key).path, self._checked_path(ref), request.client_order_id, damaged
            )
            check("order_audit", False, f"{len(damaged)} damaged audit line(s)", refusal)
        if document.max_orders_per_day is not None:
            count = len(today) + (0 if repeat else 1)
            check(
                "max_orders_per_day",
                count <= document.max_orders_per_day,
                f"{count} of {document.max_orders_per_day} orders today",
                ConstraintViolation(
                    f"account '{ref.key}' reached max_orders_per_day "
                    f"{document.max_orders_per_day}. Wait for the next UTC day.",
                    problems=[
                        {
                            "field": "max_orders_per_day",
                            "message": (
                                f"{count} orders today, above max_orders_per_day "
                                f"{document.max_orders_per_day} by "
                                f"{count - document.max_orders_per_day}"
                            ),
                        }
                    ],
                ),
            )
        if document.max_notional_per_day is not None and unvalued:
            check(
                "max_notional_per_day",
                False,
                "an order handed to the venue today has no recorded value",
                ConstraintViolation(
                    f"account '{ref.key}' has an order today without a recorded value, so "
                    "max_notional_per_day cannot be checked. Reconcile it and repair its send "
                    "journal line (Spec 33 section 5.6).",
                    problems=[
                        {
                            "field": "max_notional_per_day",
                            "message": "an order handed to the venue today has no recorded value",
                        }
                    ],
                ),
            )
        if document.max_notional_per_day is not None and order_value is not None:
            total = sent_value + (Decimal("0") if repeat else order_value)
            check(
                "max_notional_per_day",
                total <= document.max_notional_per_day,
                f"{total} of {document.max_notional_per_day} today",
                ConstraintViolation(
                    f"account '{ref.key}' would exceed max_notional_per_day "
                    f"{document.max_notional_per_day}. Wait for the next UTC day.",
                    problems=[
                        {
                            "field": "max_notional_per_day",
                            "message": (
                                f"today's notional would be {total}, above "
                                f"max_notional_per_day {document.max_notional_per_day} by "
                                f"{total - document.max_notional_per_day}"
                            ),
                        }
                    ],
                ),
            )
        return holdings

    def _reserve(
        self,
        ref: AccountRef,
        request: OrderRequest,
        order_value: Decimal | None,
        check: Callable[[str, bool, str, ConnectorError | None], None],
        attempt: _Attempt,
    ) -> dict[str, Any] | None:
        """Reserve the id in the send journal, or answer a repeat without a venue call.

        The journal line is the point at which an order counts as sent: ``attempt.sent`` turns
        true here and nowhere else in a submit, and never back. A write that ends in an error or
        an interruption counts as sent too, unless the file surely holds no byte of the line.
        """
        order_id = request.client_order_id
        try:
            holdings = self._holdings(ref)
        except ConnectorConfigError as error:
            check(error.field or "send_journal", False, str(error), error)
            return None
        damaged = holdings.damaged
        if damaged and order_id not in holdings.journal:
            refusal = damage_refusal(
                self.audit(ref.key).path, self._checked_path(ref), order_id, damaged
            )
            check("order_audit", False, f"{len(damaged)} damaged audit line(s)", refusal)
            return None
        first = holdings.held.get(order_id)
        if first is None:
            journal = self.send_journal(ref.key)
            before = _size(journal.path)
            try:
                journal.reserve(order_id, self._clock(), order_value, request.to_dict())
                attempt.sent = True
            except BaseException as error:
                if before is None or _size(journal.path) != before:
                    attempt.sent = True
                if not isinstance(error, ConnectorConfigError):
                    raise
                if attempt.sent:
                    error.args = (
                        f"{error} Order '{order_id}' counts as sent all the same: its line may be "
                        "in the journal. Its id is never sent again.",
                    )
                check("send_journal", False, str(error), error)
            return None
        # A repeat is the connector's answer in D9, not a risk check: it adds none to the row.
        try:
            return self._repeat(ref, request, first)
        except ConnectorError as error:
            raise _GuardFailed(error) from None

    def _repeat(self, ref: AccountRef, request: OrderRequest, first: Reservation) -> dict[str, Any]:
        """The answer to an id this home has used; no venue call.

        A repeat of the same order returns the venue's first acknowledgement from the audit.
        A repeat whose first send has no acknowledgement is ``ORDER_UNKNOWN`` and one with
        another order ``ORDER_DUPLICATE``; neither is ever sent again.
        """
        order_id = request.client_order_id
        reconcile = (
            "Reconcile at the venue first with open_orders and fills_since. Only once the venue "
            "shows no order for this id, send the intent again under a new client_order_id."
        )
        if first.request is not None and not same_order(first.request, request):
            raise DuplicateOrder(
                f"client_order_id '{order_id}' was handed to the venue at {first.at} for a "
                f"different order. Nothing was sent. {reconcile}",
                client_order_id=order_id,
            )
        ack = stored_ack(self.audit(ref.key).read(), order_id)
        if first.request is None or not ack:
            raise UnknownOrderState(
                f"order '{order_id}' was handed to the venue at {first.at} and its outcome "
                f"is not recorded, so it is never sent again. Nothing was sent. {reconcile}",
                client_order_id=order_id,
            )
        return ack

    def _foresee_line(
        self,
        ref: AccountRef,
        request: OrderRequest,
        first: Reservation | None,
        check: Callable[[str, bool, str, ConnectorError | None], None],
    ) -> dict[str, Any] | None:
        """What ``_reserve`` would do with the order of a dry run; it writes nothing.

        A used id is the failed check ``order_id``, with the answer that a real submit gives; the
        first acknowledgement is returned. A new id needs a journal that can take its line.
        """
        if first is not None:
            try:
                ack = self._repeat(ref, request, first)
            except ConnectorError as error:
                check("order_id", False, f"{error.code}: {error}", None)
                return None
            check(
                "order_id",
                False,
                f"the id was sent at {first.at}: a real submit gets the first acknowledgement "
                "again (duplicate) and sends nothing",
                None,
            )
            return ack
        journal = self.send_journal(ref.key)
        try:
            journal._require_journal()  # what ``reserve`` asks first
        except ConnectorConfigError as error:
            check("send_journal", False, str(error), error)
            return None
        there = journal.path.exists()
        if not os.access(journal.path if there else journal.path.parent, os.R_OK | os.W_OK):
            check("send_journal", False, f"{journal.path.name} cannot be written", None)
        return None

    def _recheck_at_send(
        self,
        ref: AccountRef,
        request: OrderRequest,
        order_value: Decimal | None,
        price: Decimal | None,
        quoted_in: str,
        check: Callable[[str, bool, str, ConnectorError | None], None],
        connector: Connector,
        limits: CallerLimits | None = None,
    ) -> None:
        """Read the kill switch and the guard limits again right before the venue write.

        The early checks ran before the auth, constraints and account round trips; a halt or
        ``disable`` written meanwhile (from another process) must still stop the order. Only a
        failure is recorded, so the risk checks are not listed twice. The order right of the stored
        account and the open connector (its class and its base URL as it resolves now) is asked
        again first. Then, for an agent and in demo-only mode, both are proved demo again.

        The smaller cap is read again and compared with ``order_value``, the value that the first
        check used. The touch is not read again: that would be a venue call after this look.
        """
        right: demo_guard.OrderRight | None = None
        stored = self.store.load(ref.connector, ref.account)
        if stored is not None:
            try:
                right = self._order_right(stored, connector)
            except AccountHalted as refusal:
                check("order_right", False, f"before the send: {refusal}", refusal)
        if self._agent:
            self._recheck_agent(ref, connector, check)
        if self.demo_only:
            self._recheck_demo(ref, connector, check)
        if self.halt_path(ref).exists():
            check(
                "halt",
                False,
                "the halt file appeared before the send",
                AccountHalted(
                    f"account '{ref.key}' was halted before order {request.client_order_id} "
                    f"was sent. Run 'vth connectors resume {ref.key}'.",
                    reason="halt",
                ),
            )
        latest = self._document(ref)
        if self._needs_enable(latest, right) and not latest.live_enabled:
            check(
                "live_enabled",
                False,
                "live_enabled was cleared before the send",
                ConnectorConfigError(
                    f"account '{ref.key}' was disabled before order {request.client_order_id} "
                    f"was sent. Run 'vth connectors enable {ref.key} --max-order-value N "
                    "--caps-currency C'.",
                    field="live_enabled",
                ),
            )
        if latest.caps_currency is None:
            check(
                "caps_currency",
                False,
                "caps_currency was removed before the send",
                _no_currency(ref.key),
            )
        elif latest.caps_currency != quoted_in:
            check(
                "caps_currency",
                False,
                f"caps_currency changed to {latest.caps_currency} before the send",
                _other_currency(request, quoted_in, latest.caps_currency),
            )
        cap = smaller_cap(limits, latest.max_order_value)
        if cap is None:
            check(
                "max_order_value",
                False,
                "max_order_value was removed before the send",
                ConnectorConfigError(
                    f"account '{ref.key}' has no max_order_value any more; a real order needs "
                    "a cap.",
                    field="max_order_value",
                ),
            )
        elif order_value is not None and price is not None and order_value > cap.value:
            check(
                "order_value",
                False,
                f"order value {order_value} is above the new cap {cap.value}",
                OverCap(request, order_value, price, cap, ref.key),
            )

    def _recheck_agent(
        self,
        ref: AccountRef,
        connector: Connector,
        check: Callable[[str, bool, str, ConnectorError | None], None],
    ) -> None:
        """The proof of an agent's order right before the send: the account stored now, and the
        open connector (its class and its base URL as it resolves now)."""
        latest = self.store.load(ref.connector, ref.account)
        refusal = self._agent_problem(latest)
        if refusal is None:
            try:
                demo_guard.require_demo_connector(ref.connector, connector, self._order_proof)
            except AccountHalted as changed:
                refusal = changed
        if refusal is not None:
            check("agent_demo_account", False, f"before the send: {refusal}", refusal)

    def _recheck_demo(
        self,
        ref: AccountRef,
        connector: Connector,
        check: Callable[[str, bool, str, ConnectorError | None], None],
    ) -> None:
        """The demo-only proof right before the send, on the stored account and the connector."""
        latest = self.store.load(ref.connector, ref.account)
        if latest is None:
            return
        try:
            demo_guard.require_demo_class(
                latest.connector, latest.environment, type(connector), self._order_proof
            )
            demo_guard.require_demo_connector(latest.connector, connector, self._order_proof)
        except AccountHalted as refusal:
            check("demo_endpoint", False, f"before the send: {refusal}", refusal)

    async def cancel(
        self, target: str, client_order_id: str, *, abandoned: Gone | None = None
    ) -> dict[str, Any]:
        """Cancel one open order. A halted or disabled account may still cancel: it only reduces
        risk. An account without the order right may not.

        ``abandoned`` is for a caller that must write nothing once something has happened, such as
        a run after a halt: read right before the cancel goes out, it refuses it as ``CANCELLED``
        with nothing sent. Without one a cancel never asks whether its caller is still there."""
        ref = AccountRef.parse(target)
        self._refuse_order(ref, self._document(ref), "cancel", client_order_id=client_order_id)
        async with self._lock(ref.key), self._account_lock(ref) as busy:
            started = self._monotonic()
            document = self._document(ref)
            attempt = _Attempt()
            if busy is not None:
                self._audit_row(
                    ref,
                    document,
                    "cancel",
                    False,
                    None,
                    attempt,
                    started,
                    error=busy,
                    client_order_id=client_order_id,
                )
                raise busy
            cap = document.max_order_value
            attempt.risk.update(ok=True, cap=None if cap is None else str(cap))
            try:
                self._cancel_right_check(document, None, attempt)
                if self._agent:
                    self._cancel_agent_check(document, None, attempt)
                if self.demo_only:
                    self._cancel_demo_check(document, attempt)
                connector, signed_in = await self._authenticated(ref)
                self._remember_orders(connector, ref)
                try:
                    if isinstance(connector, ChecksBeforeSending):
                        checking = connector
                        await self._before_sending(
                            ref, lambda: checking.check_cancel(client_order_id)
                        )
                except AuthRequired:
                    self._machine.forget_session(connector, signed_in)
                    raise
                # The account may have been removed or changed during the venue round trips.
                document = self._document(ref)
                self._cancel_right_check(document, connector, attempt)
                if self._agent:
                    self._cancel_agent_check(document, connector, attempt)
                if abandoned is not None and abandoned():
                    raise cancel_left(ref.key, client_order_id)
                attempt.sent = True
                try:
                    await self._venue(connector.cancel(client_order_id))
                except AuthRequired:
                    self._machine.forget_session(connector, signed_in)
                    raise
            except ConnectorError as error:
                self._audit_row(
                    ref,
                    document,
                    "cancel",
                    False,
                    None,
                    attempt,
                    started,
                    error=error,
                    client_order_id=client_order_id,
                )
                raise
            except BaseException:
                self._audit_row(
                    ref,
                    document,
                    "cancel",
                    False,
                    None,
                    attempt,
                    started,
                    error=_interrupted("cancel", client_order_id, attempt.sent),
                    client_order_id=client_order_id,
                )
                raise
            result = {"key": ref.key, "client_order_id": client_order_id, "canceled": True}
            self._audit_row(
                ref,
                document,
                "cancel",
                False,
                None,
                attempt,
                started,
                result=result,
                client_order_id=client_order_id,
            )
            return result

    def _cancel_right_check(
        self, document: AccountDocument, connector: Connector | None, attempt: _Attempt
    ) -> None:
        """The ``order_right`` check of a cancel under the account lock, before the first venue
        call and (with the open ``connector``) right before the cancel; raises its refusal."""
        try:
            self._order_right(document, connector)
        except AccountHalted as refusal:
            attempt.risk["checks"].append(
                {"name": "order_right", "ok": False, "detail": str(refusal)}
            )
            attempt.risk["ok"] = False
            raise

    def _cancel_agent_check(
        self, document: AccountDocument, connector: Connector | None, attempt: _Attempt
    ) -> None:
        """The ``agent_demo_account`` check of an agent's cancel, before the first venue call and
        (with the open ``connector``) right before the cancel; raises its refusal."""

        def check(name: str, ok: bool, detail: str, error: ConnectorError | None) -> None:
            attempt.risk["checks"].append({"name": name, "ok": ok, "detail": detail})
            attempt.risk["ok"] = False
            if error is not None:
                raise error

        if connector is not None:
            self._recheck_agent(AccountRef(document.connector, document.account), connector, check)
            return
        refusal = self._agent_problem(document)
        if refusal is not None:
            check("agent_demo_account", False, str(refusal), refusal)

    def _cancel_demo_check(self, document: AccountDocument, attempt: _Attempt) -> None:
        """The ``demo_endpoint`` check of a cancel in demo-only mode; raises its refusal."""
        refusal = self._demo_problem(document)
        host = demo_guard.DEMO_ENDPOINTS.get(document.connector)
        attempt.risk["checks"].append(
            {
                "name": "demo_endpoint",
                "ok": refusal is None,
                "detail": f"demo only: {document.connector} sends to https://{host}"
                if refusal is None
                else str(refusal),
            }
        )
        if refusal is not None:
            attempt.risk["ok"] = False
            raise refusal

    def _audit_row(
        self,
        ref: AccountRef,
        document: AccountDocument,
        action: str,
        dry_run: bool,
        request: OrderRequest | None,
        attempt: _Attempt,
        started: float,
        *,
        result: Mapping[str, Any] | None = None,
        error: ConnectorError | None = None,
        client_order_id: str | None = None,
    ) -> None:
        latency = max(0, round((self._monotonic() - started) * 1000))
        self.audit(ref.key).write(
            at=self._clock(),
            action=action,
            account=ref.key,
            environment=document.environment,
            dry_run=dry_run,
            client_order_id=client_order_id or (request.client_order_id if request else ""),
            request=request,
            risk=attempt.risk,
            sent=attempt.sent,
            result=result,
            error=error,
            latency_ms=latency,
            actor=self.actor,
            turn=trail.scheduled_turn(self._home, self.actor),
        )
