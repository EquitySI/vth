"""Rules of the act store (Spec 38 section 7.4): the field formats, the buy limit body and its
digest, the grant values, and the checks that run inside one write transaction.

An order is always a buy limit: ``side``, ``type`` and ``reduce_only`` are set here, never taken
from the caller. Money is ``Decimal`` in ``valuation.EXACT``; a value that would round is refused.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final

from vector_trading.connectors import valuation
from vector_trading.connectors.models import TimeInForce
from vector_trading.services.export.act_model import (
    ActRefused,
    GrantSymbol,
    GrantValues,
    KeyCheck,
    Proposal,
    RevokeResult,
    Tx,
    decimal_text,
    format_time,
    parse_time,
)
from vector_trading.services.export.act_sql import (
    COUNT_PENDING,
    COUNT_RECENT_CALLS,
    EXPIRE_PENDING,
    MOVE,
    RECOVER_STALE,
    SELECT_PAIR_OPEN,
    SELECT_PROPOSAL,
    SELECT_SENT_CANCELS,
    TODAYS_ORDERS,
)
from vector_trading.services.export_keys import KEY_PREFIX

GRANT_MAX_HOURS: Final = 720
MAX_PENDING_LIMIT: Final = 20
MAX_SYMBOLS: Final = 10


STATES: Final = (
    "PENDING",
    "WITHDRAWN",
    "DENIED",
    "EXPIRED",
    "VOIDED",
    "CONFIRMED",
    "CHECKED",
    "SENT",
    "FAILED",
    "UNKNOWN",
)


MODES: Final = ("dry-run", "send")


FINISH_STATES: Final = frozenset({"CHECKED", "SENT", "FAILED", "UNKNOWN"})


STALE_CODE: Final = "STALE_CONFIRMED"


OUTCOME_KEYS: Final = frozenset(
    {"code", "message", "would_submit", "problems", "status", "duplicate", "venue_order_id"}
)


CALL_DETAIL_KEYS: Final = frozenset(
    {"action", "account", "grant_id", "limit", "field", "state", "max", "used", "asked", "mode"}
)


ORDER_FIELDS: Final = frozenset({"symbol", "qty", "limit_price", "tif"})


#: The field names a refusal may name; any other key a caller sends is ``fields``.
NAMED_FIELDS: Final = ORDER_FIELDS | {"side", "type", "reference_price", "reduce_only", "note"}


#: Longer than any value the store itself puts in a ``calls`` detail.
MAX_DETAIL_TEXT: Final = 128


CANCEL_FIELDS: Final = frozenset({"target"})


RESTING_TIFS: Final = frozenset({"GTC", "DAY"})


SYMBOL_RE: Final = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,39}$")
DECIMAL_RE: Final = re.compile(r"^(0|[1-9][0-9]{0,17})(\.[0-9]{1,18})?$")
#: Spec 38's retry key, less any text that holds an export key: stored and listed as sent.
REQUEST_ID_RE: Final = re.compile(rf"^(?!.*{KEY_PREFIX})[A-Za-z0-9_-]{{8,64}}$")
PROPOSAL_ID_RE: Final = re.compile(r"^p[0-9a-f]{12}$")
GRANT_ID_RE: Final = re.compile(r"^g_[0-9a-f]{10}$")
ACCOUNT_RE: Final = re.compile(r"^[a-z0-9][a-z0-9_-]*:[A-Za-z0-9][A-Za-z0-9._-]*$")
CURRENCY_RE: Final = re.compile(r"^[A-Za-z0-9]{1,20}$")
PEER_RE: Final = re.compile(r"^[A-Za-z0-9.:_\[\]-]{1,64}$")


_ONE_QUOTE = "list symbols of one quote currency; the value limits are in it"


def canonical(body: Mapping[str, Any]) -> str:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest_of(body: str) -> str:
    return hashlib.sha256(body.encode("ascii")).hexdigest()


def code_of(digest: str) -> str:
    return digest[:4].upper() + "-" + digest[4:8].upper()


def invalid(message: str, **details: Any) -> ActRefused:
    return ActRefused("ACT_INVALID", message, details)


def decimal_field(name: str, value: Any) -> Decimal:
    """A positive decimal written as the field rule allows; a float is never accepted."""
    if not isinstance(value, str) or not DECIMAL_RE.fullmatch(value):
        raise invalid(
            f"{name} must be a decimal string such as '0.5', with at most 18 decimals",
            field=name,
        )
    number = Decimal(value)
    if number <= 0:
        raise invalid(f"{name} must be greater than 0", field=name)
    return number


def limit_decimal(name: str, value: Decimal | str) -> Decimal:
    """A grant limit or a ``max_qty``: a positive finite decimal, held exactly."""
    if isinstance(value, str):
        return decimal_field(name, value)
    if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
        raise invalid(f"{name} must be a positive decimal", field=name)
    try:
        return Decimal(decimal_text(value))
    except (ArithmeticError, InvalidOperation):
        raise invalid(f"{name} must be a positive decimal", field=name) from None


def account_cap(caps: Mapping[str, Any], name: str) -> Decimal | None:
    raw = caps.get(name)
    if raw is None:
        return None
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        raise invalid(f"the account's {name} is not a number", field=name) from None
    if not value.is_finite():
        raise invalid(f"the account's {name} is not a number", field=name)
    return value


def call_detail(details: Mapping[str, Any]) -> dict[str, Any]:
    """The fixed-key part of refusal details that a ``calls`` row keeps."""
    kept: dict[str, Any] = {}
    for key in sorted(CALL_DETAIL_KEYS):
        value = details.get(key)
        if isinstance(value, str) and (len(value) > MAX_DETAIL_TEXT or KEY_PREFIX in value):
            continue
        if isinstance(value, str | int | bool) and not isinstance(value, float):
            kept[key] = value
    return kept


def row_proposal_id(proposal_id: str | None) -> str | None:
    """The id a ``calls`` row keeps: only text with a proposal id's shape, never other text."""
    if isinstance(proposal_id, str) and PROPOSAL_ID_RE.fullmatch(proposal_id):
        return proposal_id
    return None


def no_grant(grant_id: str) -> ActRefused:
    """``ACT_NOT_FOUND``; the text is repeated only when it has a grant id's shape."""
    named = f" '{grant_id}'" if GRANT_ID_RE.fullmatch(grant_id) else " with this id"
    return ActRefused("ACT_NOT_FOUND", f"no grant{named}")


def clean_peer(peer: str) -> str:
    return peer if PEER_RE.fullmatch(peer) else "invalid"


def client_part(body: Mapping[str, Any]) -> dict[str, Any]:
    """The part of a body that a ``request_id`` replay must match."""
    return {k: v for k, v in body.items() if k not in ("nonce", "client_order_id")}


def limit_refused(name: str, maximum: Any, used: Any, asked: Any) -> ActRefused:
    return ActRefused(
        "ACT_LIMIT",
        f"the grant's {name} would be exceeded",
        {"limit": name, "max": str(maximum), "used": str(used), "asked": str(asked)},
    )


def above_cap(name: str, asked: Any, cap: Any) -> ActRefused:
    return ActRefused(
        "ACT_ABOVE_ACCOUNT_CAP",
        f"{name} {asked} is above the account's {name} {cap}",
        {"limit": name, "max": str(cap), "asked": str(asked)},
    )


def int_in(name: str, value: Any, low: int, high: int) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise invalid(f"{name} must be an integer from {low} to {high}", field=name)


def not_above(value: Decimal, cap: Decimal, name: str) -> None:
    if value > cap:
        raise above_cap(name, decimal_text(value), decimal_text(cap))


def check_symbols(
    symbols: Mapping[str, GrantSymbol],
) -> tuple[dict[str, dict[str, str]], str]:
    if not 1 <= len(symbols) <= MAX_SYMBOLS:
        raise invalid(f"list 1 to {MAX_SYMBOLS} symbols", field="symbol")
    checked: dict[str, dict[str, str]] = {}
    quotes: set[str] = set()
    for name, item in symbols.items():
        if not isinstance(name, str) or not SYMBOL_RE.fullmatch(name):
            raise invalid("a symbol is not valid", field="symbol")
        if not isinstance(item, GrantSymbol):
            raise invalid("a symbol needs its base, quote and max_qty", field="symbol")
        if not CURRENCY_RE.fullmatch(item.base) or not CURRENCY_RE.fullmatch(item.quote):
            raise invalid("a symbol's base or quote is not valid", field="symbol")
        max_qty = limit_decimal("max_qty", item.max_qty)
        checked[name] = {"base": item.base, "quote": item.quote, "max_qty": decimal_text(max_qty)}
        quotes.add(item.quote)
    if len(quotes) != 1:
        raise invalid(_ONE_QUOTE, field="symbol")
    return checked, quotes.pop()


def check_tifs(tifs: Sequence[str]) -> tuple[str, ...]:
    allowed = {item.value for item in TimeInForce}
    if not tifs:
        raise invalid("the connector declares no time in force", field="tifs")
    checked: list[str] = []
    for tif in tifs:
        value = str(tif)
        if value not in allowed:
            raise invalid("a time in force is not valid", field="tifs")
        if value not in checked:
            checked.append(value)
    return tuple(checked)


def build_body(
    action: str, account: str, fields: Mapping[str, Any], grant: sqlite3.Row | None
) -> dict[str, Any]:
    """The canonical body without ``client_order_id`` and ``nonce``, after the field rules.

    With ``grant`` ``None`` (a replay) only the shape is checked, so an equal request rebuilds
    an equal body.
    """
    if not isinstance(fields, Mapping):
        raise invalid("fields must be an object", field="fields")
    if action == "cancel":
        if set(fields) != CANCEL_FIELDS:
            raise invalid("a cancel takes exactly: target", field="fields")
        target = fields["target"]
        if not isinstance(target, str) or not PROPOSAL_ID_RE.fullmatch(target):
            raise invalid("target must be a proposal id", field="target")
        return {"v": 1, "action": "cancel", "account": account, "target": target}
    keys = set(fields)
    if keys != ORDER_FIELDS:
        unknown = sorted(keys - ORDER_FIELDS)
        name = unknown[0] if unknown else sorted(ORDER_FIELDS - keys)[0]
        raise invalid(
            "an order takes exactly symbol, qty, limit_price and tif; it is always a buy limit",
            field=name if name in NAMED_FIELDS else "fields",
        )
    symbol = fields["symbol"]
    if not isinstance(symbol, str) or not SYMBOL_RE.fullmatch(symbol):
        raise invalid("symbol is not valid", field="symbol")
    qty = decimal_field("qty", fields["qty"])
    limit_price = decimal_field("limit_price", fields["limit_price"])
    tif = fields["tif"]
    if not isinstance(tif, str):
        raise invalid("tif must be a string", field="tif")
    if grant is not None:
        symbols = json.loads(grant["symbols"])
        if symbol not in symbols:
            raise ActRefused(
                "ACT_SYMBOL_NOT_GRANTED",
                f"the grant does not list '{symbol}'",
                {"allowed": {name: item["max_qty"] for name, item in sorted(symbols.items())}},
            )
        tifs = json.loads(grant["tifs"])
        if tif not in tifs:
            raise invalid(
                "tif must be one the grant holds; there is no default",
                field="tif",
                allowed=list(tifs),
            )
    return {
        "v": 1,
        "action": "order",
        "account": account,
        "symbol": symbol,
        "side": "BUY",
        "type": "LIMIT",
        "qty": decimal_text(qty),
        "limit_price": decimal_text(limit_price),
        "tif": tif,
        "reduce_only": False,
    }


def grant_values(
    caps: Mapping[str, Any],
    symbols: Mapping[str, GrantSymbol],
    tifs: Sequence[str],
    *,
    mode: str,
    expires_hours: int,
    max_pending: int,
    max_order_value: Any,
    max_orders_per_day: int,
    max_notional_per_day: Any,
) -> GrantValues:
    """Check a grant's values against the field rules and the account caps."""
    if caps.get("environment") not in ("LIVE", "SANDBOX"):
        raise invalid("the account's environment is not SANDBOX", field="environment")
    account_value = account_cap(caps, "max_order_value")
    if account_value is None:
        raise invalid(
            "the account has no max_order_value; set one with 'vth connectors add' first",
            field="max_order_value",
        )
    if mode not in MODES:
        raise invalid("mode must be dry-run or send", field="mode")
    int_in("expires_hours", expires_hours, 1, GRANT_MAX_HOURS)
    int_in("max_pending", max_pending, 1, MAX_PENDING_LIMIT)
    int_in("max_orders_per_day", max_orders_per_day, 1, 10**9)
    order_value = limit_decimal("max_order_value", max_order_value)
    notional = limit_decimal("max_notional_per_day", max_notional_per_day)
    not_above(order_value, account_value, "max_order_value")
    per_day = caps.get("max_orders_per_day")
    if per_day is not None and max_orders_per_day > int(per_day):
        raise above_cap("max_orders_per_day", max_orders_per_day, per_day)
    account_notional = account_cap(caps, "max_notional_per_day")
    if account_notional is not None:
        not_above(notional, account_notional, "max_notional_per_day")
    checked_symbols, quote = check_symbols(symbols)
    return GrantValues(order_value, notional, checked_symbols, quote, check_tifs(tifs))


def find_proposal(tx: Tx, proposal_id: str) -> sqlite3.Row | None:
    """The proposal row; ``None`` for an unknown or malformed id (never echoed)."""
    if not isinstance(proposal_id, str) or not PROPOSAL_ID_RE.fullmatch(proposal_id):
        return None
    row: sqlite3.Row | None = tx.conn.execute(SELECT_PROPOSAL, (proposal_id,)).fetchone()
    return row


def sweep(tx: Tx, stale_after: timedelta) -> None:
    """Expire ``PENDING`` past ``expires_at``; recover ``CONFIRMED`` older than ``stale_after``."""
    tx.conn.execute(EXPIRE_PENDING, (tx.at,))
    stale = format_time(tx.now - stale_after)
    outcome = json.dumps(
        {
            "code": STALE_CODE,
            "message": "the confirm did not finish within 120 s; reconcile at the venue",
        },
        sort_keys=True,
    )
    tx.conn.execute(RECOVER_STALE, (outcome, stale))


def grant_state(keys: KeyCheck, row: sqlite3.Row, now: datetime) -> str:
    """``revoked``, ``expired``, ``key inactive`` or ``active``."""
    if row["revoked_at"] is not None:
        return "revoked"
    if now >= parse_time(row["expires_at"]):
        return "expired"
    if not keys.is_active(str(row["key_id"]), now):
        return "key inactive"
    return "active"


def active_grant(keys: KeyCheck, tx: Tx, key_id: str, account: str) -> sqlite3.Row:
    for row in tx.conn.execute(SELECT_PAIR_OPEN, (key_id, account)).fetchall():
        if grant_state(keys, row, tx.now) == "active":
            return row  # type: ignore[no-any-return]
    named = "this account" if KEY_PREFIX in account else f"account '{account}'"
    raise ActRefused(
        "ACT_NOT_GRANTED",
        f"this key has no active act grant for {named}",
        {} if KEY_PREFIX in account else {"account": account},
    )


def proposal_row(tx: Tx, proposal_id: str) -> sqlite3.Row:
    row = find_proposal(tx, proposal_id)
    if row is None:
        raise ActRefused("ACT_NOT_FOUND", "no such proposal")
    return row


def day_usage(tx: Tx, grant_id: str) -> tuple[int, Decimal]:
    start = tx.now.replace(hour=0, minute=0, second=0)
    end = start + timedelta(days=1)
    rows = tx.conn.execute(
        TODAYS_ORDERS, (grant_id, format_time(start), format_time(end))
    ).fetchall()
    try:
        notional = valuation.exact_sum(Decimal(row["order_value"]) for row in rows)
    except valuation.InexactValue:
        raise invalid("today's notional cannot be summed exactly") from None
    return len(rows), notional


def pending_count(tx: Tx, grant_id: str) -> int:
    return int(tx.conn.execute(COUNT_PENDING, (grant_id, tx.at)).fetchone()[0])


def check_limits(
    tx: Tx, grant: sqlite3.Row, body: Mapping[str, Any], *, count_pending: bool
) -> Decimal | None:
    """The order value, after every grant limit holds; ``ACT_LIMIT`` names the first that
    does not. The limits apply to orders only, so a cancel is never refused here. A pending
    cancel still takes a place: ``max_pending`` counts every pending proposal of the grant."""
    if body["action"] != "order":
        return None
    grant_id = str(grant["id"])
    symbols = json.loads(grant["symbols"])
    qty = Decimal(body["qty"])
    max_qty = Decimal(symbols[body["symbol"]]["max_qty"])
    if qty > max_qty:
        raise limit_refused("max_qty", decimal_text(max_qty), "0", body["qty"])
    try:
        value = valuation.order_value(qty, Decimal(body["limit_price"]))
    except valuation.InexactValue:
        raise invalid("qty x limit_price cannot be held exactly", field="qty") from None
    if value > Decimal(grant["max_order_value"]):
        raise limit_refused("max_order_value", grant["max_order_value"], "0", decimal_text(value))
    if count_pending:
        pending = pending_count(tx, grant_id)
        if pending + 1 > int(grant["max_pending"]):
            raise limit_refused("max_pending", grant["max_pending"], pending, 1)
    orders, notional = day_usage(tx, grant_id)
    if orders + 1 > int(grant["max_orders_per_day"]):
        raise limit_refused("max_orders_per_day", grant["max_orders_per_day"], orders, 1)
    try:
        total = valuation.exact_sum([notional, value])
    except valuation.InexactValue:
        raise invalid("today's notional cannot be summed exactly") from None
    if total > Decimal(grant["max_notional_per_day"]):
        raise limit_refused(
            "max_notional_per_day",
            grant["max_notional_per_day"],
            decimal_text(notional),
            decimal_text(value),
        )
    return value


def target_account(tx: Tx, key_id: str, fields: Mapping[str, Any]) -> str:
    target = fields.get("target")
    if not isinstance(target, str) or not PROPOSAL_ID_RE.fullmatch(target):
        raise invalid("target must be a proposal id", field="target")
    row = tx.conn.execute(SELECT_PROPOSAL, (target,)).fetchone()
    if row is None or row["key_id"] != key_id:
        raise ActRefused("ACT_NOT_FOUND", f"no order proposal '{target}' of this key")
    return str(row["account"])


def check_cancel(
    tx: Tx, grant: sqlite3.Row, key_id: str, account: str, body: Mapping[str, Any]
) -> None:
    if not grant["allow_cancel"]:
        raise ActRefused(
            "ACT_NOT_GRANTED",
            "this grant does not allow cancels; grant again with --allow-cancel",
            {"account": account},
        )
    row = tx.conn.execute(SELECT_PROPOSAL, (body["target"],)).fetchone()
    if (
        row is None
        or row["key_id"] != key_id
        or row["account"] != account
        or row["action"] != "order"
        or row["state"] != "SENT"
    ):
        raise ActRefused(
            "ACT_NOT_FOUND",
            f"'{body['target']}' is not a sent order proposal of this key and account",
        )


def move_pending(tx: Tx, row: sqlite3.Row, state: str, *, decided_by: str) -> None:
    if row["state"] != "PENDING":
        raise ActRefused(
            "ACT_STATE", f"the proposal is {row['state']}, not PENDING", {"state": row["state"]}
        )
    tx.conn.execute(MOVE, (state, tx.at, decided_by, None, row["id"], "PENDING"))


def check_rate(tx: Tx, key_id: str, per_minute: int) -> None:
    """``ACT_RATE_LIMITED`` when the key has ``per_minute`` ``calls`` rows in the last 60 s.

    Every row of the key counts, a person's confirm or deny too. ``at`` is whole seconds, so
    the row of the second 60 s ago still counts: never shorter than 60 s, at most 61 s.
    """
    recent = format_time(tx.now - timedelta(seconds=60))
    count = int(tx.conn.execute(COUNT_RECENT_CALLS, (key_id, recent)).fetchone()[0])
    if count >= per_minute:
        raise ActRefused(
            "ACT_RATE_LIMITED",
            f"this key has {per_minute} or more calls in the last 60 s; wait and retry",
            {"limit": "calls_per_minute", "max": per_minute, "used": count},
        )


def same_request(stored: sqlite3.Row, account: str, action: str, fields: Mapping[str, Any]) -> bool:
    """Whether a retried request carries the stored proposal's client fields."""
    if stored["account"] != account or stored["action"] != action:
        return False
    try:
        candidate = build_body(action, account, fields, None)
    except ActRefused:
        return False
    return client_part(candidate) == client_part(json.loads(stored["body"]))


def check_outcome(state: str, outcome: Mapping[str, Any]) -> None:
    """A finish state and outcome keys ``finish`` accepts."""
    if state not in FINISH_STATES:
        raise invalid("state must be CHECKED, SENT, FAILED or UNKNOWN", field="state")
    if set(outcome) - OUTCOME_KEYS:
        raise invalid("the outcome has keys it may not hold", field="outcome")


def check_finish(row: sqlite3.Row, state: str) -> str:
    """The proposal's current state when ``finish`` may move it to ``state``; else a refusal."""
    current = str(row["state"])
    recovered = current == "UNKNOWN" and (
        json.loads(row["outcome"] or "{}").get("code") == STALE_CODE
    )
    if current != "CONFIRMED" and not recovered:
        raise ActRefused(
            "ACT_STATE", f"the proposal is {current}, not CONFIRMED", {"state": current}
        )
    if state == "CHECKED" and row["mode"] != "dry-run":
        raise ActRefused("ACT_STATE", "only a dry-run grant ends CHECKED", {"state": current})
    if state == "SENT" and row["mode"] != "send":
        raise ActRefused("ACT_STATE", "a dry-run grant never sends", {"state": current})
    return current


def check_code(row: sqlite3.Row, code: str) -> None:
    """``ACT_CODE_MISMATCH`` unless ``code`` is the proposal's code, compared in constant time."""
    typed = code.replace("-", "").upper().encode("utf-8", "replace")
    expected = str(row["digest"])[:8].upper().encode("ascii")
    if not hmac.compare_digest(typed, expected):
        raise ActRefused("ACT_CODE_MISMATCH", "the code does not match the proposal")


def sent_cancel_targets(tx: Tx) -> frozenset[str]:
    """The order proposals with a ``SENT`` cancel, whichever grant the cancel was under."""
    rows = tx.conn.execute(SELECT_SENT_CANCELS).fetchall()
    return frozenset(str(json.loads(row["body"])["target"]) for row in rows)


def revoke_result(
    revoked: Sequence[str],
    voided: Sequence[str],
    proposals: Sequence[Proposal],
    cancelled: frozenset[str],
) -> RevokeResult:
    """What a revoke did and, of the revoked grants' proposals, what is beyond its reach."""
    in_flight = tuple(p for p in proposals if p.state == "CONFIRMED")
    maybe_open = tuple(
        p
        for p in proposals
        if p.action == "order"
        and p.state == "SENT"
        and p.tif in RESTING_TIFS
        and p.id not in cancelled
    )
    return RevokeResult(tuple(revoked), tuple(voided), in_flight, maybe_open)
