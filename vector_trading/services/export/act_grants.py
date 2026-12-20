"""Grants of the act store (Spec 38 section 7.4.1): the bounds of a grant, the check of its
values against the field rules and the account caps, and the write of a new grant row.

Money is ``Decimal`` in ``valuation.EXACT``; a value that would round is refused. No clock, no
venue call and no printing.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final

from vector_trading.connectors.models import TimeInForce
from vector_trading.services.export.act_model import (
    ActRefused,
    Grant,
    GrantSymbol,
    GrantValues,
    KeyCheck,
    Tx,
    decimal_text,
    format_time,
    grant_of,
    parse_time,
)
from vector_trading.services.export.act_rules import (
    ACCOUNT_RE,
    SYMBOL_RE,
    decimal_field,
    grant_state,
    invalid,
    no_grant,
)
from vector_trading.services.export.act_sql import (
    INSERT_GRANT,
    REVOKE_GRANT,
    SELECT_GRANTS,
    SELECT_PAIR_OPEN,
)

GRANT_MAX_HOURS: Final = 720
MAX_PENDING_LIMIT: Final = 20
MAX_SYMBOLS: Final = 10


MODES: Final = ("dry-run", "send")


CURRENCY_RE: Final = re.compile(r"^[A-Za-z0-9]{1,20}$")


_ONE_QUOTE = "list symbols of one quote currency; the value limits are in it"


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


def caps_currency(caps: Mapping[str, Any]) -> str:
    """The currency the account caps are amounts in (Spec 33 D8). The caps of an account
    without one have no currency, so no grant limit can be checked against them."""
    currency = caps.get("caps_currency")
    if not isinstance(currency, str) or not CURRENCY_RE.fullmatch(currency):
        raise invalid(
            "the account has no caps_currency, so its caps have no currency; set it with "
            "'vth connectors enable <account> --max-order-value N --caps-currency C' first",
            field="caps_currency",
        )
    return currency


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


def check_account(account: str, caps: Mapping[str, Any], *, live_allowed: bool) -> None:
    """The account of a new grant: ``<connector>:<account>``, the view is of it, and a LIVE
    account only while ``live_allowed``."""
    if not ACCOUNT_RE.fullmatch(account):
        raise invalid("the account must be '<connector>:<account>'", field="account")
    if caps.get("key") != account:
        raise invalid("the account view is not of this account", field="account")
    if caps.get("environment") == "LIVE" and not live_allowed:
        raise ActRefused(
            "ACT_LIVE_REFUSED",
            "acting on a LIVE account is not allowed in this version",
            {"account": account},
        )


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
            "the account has no max_order_value; set one with 'vth connectors enable' first",
            field="max_order_value",
        )
    currency = caps_currency(caps)
    if mode not in MODES:
        raise invalid("mode must be dry-run or send", field="mode")
    int_in("expires_hours", expires_hours, 1, GRANT_MAX_HOURS)
    int_in("max_pending", max_pending, 1, MAX_PENDING_LIMIT)
    int_in("max_orders_per_day", max_orders_per_day, 1, 10**9)
    order_value = limit_decimal("max_order_value", max_order_value)
    notional = limit_decimal("max_notional_per_day", max_notional_per_day)
    checked_symbols, quote = check_symbols(symbols)
    if quote != currency:
        raise invalid(
            f"the symbols are quoted in {quote}, not in the account's caps currency "
            f"{currency}; nothing is converted, so the caps cannot bound this grant",
            field="caps_currency",
        )
    not_above(order_value, account_value, "max_order_value")
    per_day = caps.get("max_orders_per_day")
    if per_day is not None and max_orders_per_day > int(per_day):
        raise above_cap("max_orders_per_day", max_orders_per_day, per_day)
    account_notional = account_cap(caps, "max_notional_per_day")
    if account_notional is not None:
        not_above(notional, account_notional, "max_notional_per_day")
    return GrantValues(order_value, notional, checked_symbols, quote, check_tifs(tifs))


def insert_grant(
    tx: Tx,
    key: str,
    account: str,
    values: GrantValues,
    *,
    mode: str,
    allow_cancel: bool,
    max_orders_per_day: int,
    max_pending: int,
    expires_hours: int,
) -> str:
    """Write a new grant of the pair and return its id. An expired open grant of the pair is
    marked revoked first; an active one is ``ACT_STATE``."""
    for row in tx.conn.execute(SELECT_PAIR_OPEN, (key, account)).fetchall():
        if tx.now >= parse_time(row["expires_at"]):
            tx.conn.execute(REVOKE_GRANT, (tx.at, row["id"]))
            continue
        raise ActRefused(
            "ACT_STATE",
            f"the key already has an active grant for '{account}' ({row['id']}); revoke it first",
            {"state": "active", "grant_id": str(row["id"])},
        )
    grant_id = "g_" + secrets.token_hex(5)
    expires_at = format_time(tx.now + timedelta(hours=expires_hours))
    tx.conn.execute(
        INSERT_GRANT,
        (
            grant_id,
            key,
            account,
            mode,
            int(bool(allow_cancel)),
            decimal_text(values.max_order_value),
            max_orders_per_day,
            decimal_text(values.max_notional_per_day),
            max_pending,
            json.dumps(values.symbols, sort_keys=True),
            values.quote,
            json.dumps(list(values.tifs)),
            tx.at,
            expires_at,
        ),
    )
    return grant_id


def listed_grants(
    keys: KeyCheck, tx: Tx, key_id: str | None, include_inactive: bool
) -> list[Grant]:
    """Grants, newest first: the active ones, or every one with ``include_inactive``."""
    found: list[Grant] = []
    for row in tx.conn.execute(SELECT_GRANTS).fetchall():
        if key_id is not None and row["key_id"] != key_id:
            continue
        state = grant_state(keys, row, tx.now)
        if state == "active" or include_inactive:
            found.append(grant_of(row, state))
    return found


def chosen_grants(tx: Tx, grant_id: str | None, key_id: str | None) -> list[sqlite3.Row]:
    """The grant rows a revoke names: one grant (``ACT_NOT_FOUND`` when there is none), every
    grant of a key, or every grant when both are ``None``."""
    rows: list[sqlite3.Row] = tx.conn.execute(SELECT_GRANTS).fetchall()
    if grant_id is not None:
        rows = [row for row in rows if row["id"] == grant_id]
        if not rows:
            raise no_grant(grant_id)
    elif key_id is not None:
        rows = [row for row in rows if row["key_id"] == key_id]
    return rows
