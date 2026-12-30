"""Fill metrics of the drift report, from the fill journal (Spec 33 sections 5.7 and 10.2).

The report reads the journal with :meth:`FillJournal.read` and its claim only through
:meth:`FillJournal.state`: every fill the venue reports with ``at`` in [``since``,
``read_through``] is in the journal. ``fake``, ``okx``, ``bybit`` and ``dnse`` can claim;
``since`` ``null`` is the whole history on ``fake`` only. A core sandbox connector claims as its
venue does (``registry.fill_venue``). ``binance`` and every other connector never claim. The
state is read before and after the fills and must be the same, so a claim never
covers fills this read did not load. When ``state()`` is empty although a state file exists
(a damaged, cut or edited journal), no stored fill is used. Nothing is written and no venue is
called.

Definitions (one order is one ``client_order_id`` of a real submit, as in drift.py). Arithmetic is
``Decimal`` with 50 digits, rounded half-even. Bps values and rates are rounded to 4 places and
then written as JSON numbers; quantities and prices are decimal strings, the fill price rounded
to 12 places.

- **fills of an order**: the journal lines with its ``client_order_id``, one per ``fill_id``
  (the first line is kept). **filled qty** is their summed qty; **fill price** is
  ``sum(qty x price) / filled qty``.
- **fill state** of a sent order (``null`` for an order not sent):
  ``filled`` when the filled qty equals the order qty; else, when the claim covers the order and
  is settled, ``partial`` (filled qty above 0) or ``unfilled``; else ``not_read`` with the reason.
  The claim covers an order when the order and all its fills are at or after ``since``; it is
  settled when ``read_through`` is at least ``SETTLE_SECONDS`` after the order's audit time.
  An order whose fills exceed its qty, have another symbol or side, or whose id was sent more
  than once is ``not_read``: its fills cannot be told apart.
- **implementation shortfall (bps)**: ``side x (fill price - decision) / decision x 10000``,
  side +1 for a BUY and -1 for a SELL, over the filled part; positive is a cost. A summary or
  symbol value is the mean weighted by ``filled qty x decision``.
- **fill rate**: ``sum(min(filled, qty)) / sum(qty)`` over the sent orders, all of them filled,
  partial or unfilled.
- **fee in the account currency** (the newest paper session's profile ``currency``), per fill:
  ``fee`` when paid in that currency, ``fee x price`` when paid in the base asset (the symbol
  without ``/``, ``-`` and ``_`` is the fee currency followed by the account currency), 0 when the
  fee is 0, else unknown (``fee paid in <currency>``): no other conversion is made.
- **fee delta (bps)**: ``sum(fee) / sum(qty x price) x 10000`` minus the expected rate
  (``taker_fee_bps`` for ``MARKET``, ``maker_fee_bps`` for ``LIMIT``); the summary is the mean
  weighted by the fill notional.
- **tracking error (bps)**: the sample standard deviation (n - 1) across decision bars of each
  bar's weighted shortfall; ``null`` below 2 bars.

A summary or symbol value is ``null`` with a reason when any of its sent orders is ``not_read``
or any filled order lacks the value: never a mean over the rest. The ``fills`` state is ``read``
only when the claim holds, is settled for the newest sent order and leaves no sent order
``not_read``; else ``stale``.
"""

from __future__ import annotations

import os
import re
import shlex
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from pathlib import Path
from typing import Any

from vector_trading.connectors import registry
from vector_trading.connectors.fill_journal import FillJournal, FillState
from vector_trading.errors import VectorTradingError
from vector_trading.services.settings import Settings

__all__ = [
    "MAX_JOURNAL_BYTES",
    "SETTLE_SECONDS",
    "FillReport",
    "OrderFacts",
    "Snapshot",
    "claim",
    "expected_profile",
    "measure_fills",
    "read_snapshot",
]

#: How long after a submit a complete read must reach before an order is partial or unfilled.
SETTLE_SECONDS = 60
#: A larger journal is not read: the report is not the place to load it.
MAX_JOURNAL_BYTES = 64 << 20

_TRIES = 3
_CLAIMING = frozenset({"fake", "okx", "bybit", "dnse"})
_WHOLE_HISTORY = frozenset({"fake"})
_CONTEXT = Context(prec=50, rounding=ROUND_HALF_EVEN)
_BPS = Decimal(10_000)
_FOUR = Decimal("0.0001")
_PRICE = Decimal("1e-12")
_METRICS = ("implementation_shortfall_bps", "fill_rate", "fee_delta", "tracking_error_bps")
_READ = ("filled", "partial", "unfilled")
_EMPTY = FillState(None, None)
_DAMAGED = (
    "the fill state does not match the journal (cut, edited or unreadable), so no stored fill"
    " is used; see Recovery in Spec 33 section 5.7"
)


@dataclass(frozen=True)
class Snapshot:
    """The journal's fills and claim, taken together; ``problem`` voids the claim."""

    found: bool
    rows: list[dict[str, Any]] = field(default_factory=list)
    unreadable: int = 0
    state: FillState = _EMPTY
    problem: str | None = None
    damaged: bool = False


@dataclass(frozen=True)
class OrderFacts:
    """What the report knows of one order before its fills."""

    client_order_id: str
    symbol: str
    side: str
    order_type: str | None
    qty: Decimal | None
    at: datetime | None
    bar: datetime | None
    sent: bool
    decision: Decimal | None
    resent: bool = False


@dataclass
class _Measured:
    facts: OrderFacts
    state: str | None = None
    filled: Decimal | None = None
    price: Decimal | None = None
    notional: Decimal | None = None
    shortfall: Decimal | None = None
    fee_bps: Decimal | None = None
    expected: Decimal | None = None
    fee_delta: Decimal | None = None
    reasons: list[str] = field(default_factory=list)

    def why(self, text: str) -> None:
        if text not in self.reasons:
            self.reasons.append(text)

    def to_dict(self) -> dict[str, Any]:
        return {
            "filled_qty": _text(self.filled),
            "fill_price": _text(self.price),
            "fill_state": self.state,
            "shortfall_bps": _number(self.shortfall),
            "fee_bps": _number(self.fee_bps),
            "expected_fee_bps": _number(self.expected),
            "fee_delta_bps": _number(self.fee_delta),
            "fill_unknown_reason": "; ".join(self.reasons) or None,
        }


@dataclass(frozen=True)
class FillReport:
    """The new keys per order (by id) and per symbol, and the ``fills`` block."""

    orders: dict[str, dict[str, Any]]
    symbols: dict[str, dict[str, Any]]
    block: dict[str, Any]


def _number(value: Decimal | None) -> float | None:
    if value is None:
        return None
    with localcontext(_CONTEXT):
        return float(value.quantize(_FOUR))


def _text(value: Decimal | None) -> str | None:
    if value is None:
        return None
    with localcontext(_CONTEXT):
        return format(value.normalize(), "f")


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _time(raw: str) -> datetime:
    """A journal time; ``FillJournal.read`` returns only lines with an aware ``at``."""
    return datetime.fromisoformat(raw)


def read_snapshot(root: Path, connector: str, account: str) -> Snapshot:
    """The fills and the claim of one account, read without a lock and without writing.

    ``state()`` is read before and after the fills; when they differ (a reader racing an
    append), the read is retried, and after ``_TRIES`` the claim is void.
    """
    journal = FillJournal.for_account(root, connector, account)
    if not (os.path.lexists(journal.path) or os.path.lexists(journal.state_path)):
        return Snapshot(found=False)
    try:
        if os.path.lexists(journal.path) and journal.path.lstat().st_size > MAX_JOURNAL_BYTES:
            return Snapshot(True, problem=f"the fill journal is over {MAX_JOURNAL_BYTES} bytes")
        rows: list[dict[str, Any]] = []
        unreadable = 0
        for _ in range(_TRIES):
            before = journal.state()
            rows, unreadable = journal.read()
            after = journal.state()
            if before == after:
                if after == _EMPTY and os.path.lexists(journal.state_path):
                    return Snapshot(True, rows, unreadable, after, _DAMAGED, damaged=True)
                return Snapshot(True, rows, unreadable, after)
        return Snapshot(True, rows, unreadable, problem="the fill journal changed while read")
    except OSError as exc:
        return Snapshot(True, problem=f"the fill journal could not be read ({type(exc).__name__})")


def expected_profile(
    paper_db: Path | None, settings: Settings | None
) -> tuple[Any | None, str | None, str | None]:
    """The newest paper session's profile, its id and the reason when there is none.

    The paper state is opened with ``mode=ro``. Only a profile id is resolved: a file path
    stored in a session is never opened.
    """
    if paper_db is None or not paper_db.is_file():
        return None, None, "no paper session to take the expected fee from"
    try:
        uri = paper_db.resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as conn:
            row = conn.execute(
                "SELECT profile FROM sessions ORDER BY started_at DESC, id DESC LIMIT 1"
            ).fetchone()
    except sqlite3.Error as exc:
        return None, None, f"the paper sessions could not be read ({type(exc).__name__})"
    if row is None or not isinstance(row[0], str) or not row[0]:
        return None, None, "no paper session to take the expected fee from"
    from vector_trading.services import profiles

    reference = row[0]
    if profiles.is_path(reference):
        return None, None, "the paper session's profile is a file path, which is not read"
    if settings is None:
        return None, reference, f"profile '{reference}' was not resolved: no settings"
    try:
        return profiles.get_profile(settings, reference), reference, None
    except (VectorTradingError, OSError, ValueError) as exc:
        return None, reference, f"profile '{reference}' did not resolve ({type(exc).__name__})"


def claim(connector: str, snap: Snapshot) -> tuple[tuple[datetime | None, datetime] | None, str]:
    """``(since, read_through)`` of a claim this report may use, or ``None`` and why."""
    state = snap.state
    if snap.problem is not None:
        return None, snap.problem
    rules = registry.fill_venue(connector)
    if rules not in _CLAIMING:
        return None, f"{connector} fills are never claimed complete"
    if state.read_through is None:
        return None, "the fills were not read to the end"
    if state.since is None and rules not in _WHOLE_HISTORY:
        return None, "the fill state has no since"
    return (state.since, state.read_through), ""


def _fee(fill: dict[str, Any], currency: str) -> Decimal | None:
    """The fee in the account currency, or ``None`` when it would need a conversion."""
    fee = Decimal(fill["fee"])
    paid = fill["fee_currency"].upper()
    compact = re.sub(r"[/_-]", "", fill["symbol"]).upper()
    if paid == currency:
        return fee
    if compact == paid + currency:
        return fee * Decimal(fill["price"])
    return Decimal(0) if fee == 0 else None


def _expected(order_type: str | None, profile: Any) -> Decimal | None:
    name = {"MARKET": "taker_fee_bps", "LIMIT": "maker_fee_bps"}.get(order_type or "")
    return None if name is None else Decimal(str(getattr(profile, name)))


def _settled(m: _Measured, fills: list[dict[str, Any]], claim: Any, why: str) -> str | None:
    """Why the order's missing fills cannot be ruled out, or ``None`` when they can."""
    facts = m.facts
    if claim is None:
        return why
    since, through = claim
    if facts.at is None:
        return "the order time is unknown"
    if since is not None:
        if facts.at < since:
            return f"the order is before the fill journal's since {_iso(since)}"
        if any(_time(f["at"]) < since for f in fills):
            return f"a fill of the order is before the fill journal's since {_iso(since)}"
    if through < facts.at + timedelta(seconds=SETTLE_SECONDS):
        return f"fills read through {_iso(through)}, less than {SETTLE_SECONDS} s after the order"
    return None


def _measure(
    m: _Measured,
    fills: list[dict[str, Any]],
    claim: Any,
    why: str,
    profile: Any,
    profile_reason: str | None,
) -> None:
    facts = m.facts
    if not facts.sent:
        m.why("not sent")
        return
    m.state = "not_read"
    if facts.resent:
        m.why("the client_order_id was sent more than once: its fills cannot be told apart")
        return
    if facts.qty is None:
        m.why("the order quantity is unknown")
        return
    if any(f["symbol"] != facts.symbol or f["side"] != facts.side for f in fills):
        m.why("a fill of this client_order_id has another symbol or side")
        return
    if any(Decimal(f["qty"]) <= 0 or Decimal(f["price"]) < 0 for f in fills):
        m.why("a fill of this client_order_id has a quantity or price out of range")
        return
    filled = sum((Decimal(f["qty"]) for f in fills), Decimal(0))
    if filled > facts.qty:
        m.why(f"the fills ({_text(filled)}) exceed the order quantity ({_text(facts.qty)})")
        return
    if filled < facts.qty:
        reason = _settled(m, fills, claim, why)
        if reason is not None:
            m.why(reason)
            return
    m.state = "filled" if filled == facts.qty else ("partial" if filled > 0 else "unfilled")
    m.filled = filled
    if filled == 0:
        m.why("not filled")
        return
    m.notional = sum((Decimal(f["qty"]) * Decimal(f["price"]) for f in fills), Decimal(0))
    m.price = (m.notional / filled).quantize(_PRICE)
    sign = {"BUY": Decimal(1), "SELL": Decimal(-1)}.get(facts.side)
    if facts.decision is None or sign is None:
        m.why("no decision price")
    else:
        m.shortfall = sign * (m.notional / filled - facts.decision) / facts.decision * _BPS
    if profile is None:
        m.why(profile_reason or "no profile")
        return
    fees = [_fee(f, str(profile.currency).upper()) for f in fills]
    unpaid = sorted({f["fee_currency"] for f, fee in zip(fills, fees, strict=True) if fee is None})
    m.expected = _expected(facts.order_type, profile)
    if unpaid:
        m.why(f"fee paid in {', '.join(unpaid)}")
    elif m.notional <= 0:
        m.why("the fill notional is not positive")
    else:
        m.fee_bps = sum(fee for fee in fees if fee is not None) / m.notional * _BPS
        if m.expected is None:
            m.why(f"no expected fee for a {facts.order_type} order")
        else:
            m.fee_delta = m.fee_bps - m.expected


def _weighted(pairs: list[tuple[Decimal, Decimal]]) -> Decimal | None:
    total = sum((w for _, w in pairs), Decimal(0))
    if total <= 0:
        return None
    return sum((v * w for v, w in pairs), Decimal(0)) / total


def _shortfall_weight(m: _Measured) -> Decimal:
    return (m.filled or Decimal(0)) * (m.facts.decision or Decimal(0))


def _strict(
    filled: list[_Measured], value: str, weight: Any, name: str
) -> tuple[Decimal | None, str | None]:
    """The weighted mean of ``value`` over every filled order, or ``None`` and why."""
    if not filled:
        return None, "no filled order whose fills were read"
    missing = [m for m in filled if getattr(m, value) is None]
    if missing:
        first = missing[0]
        why = "; ".join(first.reasons) or "unknown"
        return None, f"{name} unknown for {len(missing)} filled orders ({why})"
    result = _weighted([(getattr(m, value), weight(m)) for m in filled])
    return result, None if result is not None else "no positive weight"


def _unread(own: list[_Measured]) -> str | None:
    """Why no value over ``own`` may be shown: a sent order whose fills were not read."""
    missing = [m for m in own if m.state == "not_read"]
    if not missing:
        return None
    return f"{len(missing)} sent orders not read ({'; '.join(missing[0].reasons)})"


def _rates(own: list[_Measured]) -> tuple[Decimal | None, str | None, Decimal | None, str | None]:
    """Fill rate and weighted shortfall of the sent orders ``own``, each with its reason."""
    unread = _unread(own)
    if unread is not None:
        return None, unread, None, unread
    qty = sum((m.facts.qty or Decimal(0) for m in own), Decimal(0))
    done = sum((min(m.filled or Decimal(0), m.facts.qty or Decimal(0)) for m in own), Decimal(0))
    rate = done / qty if qty > 0 else None
    filled = [m for m in own if m.filled is not None and m.filled > 0]
    shortfall, why = _strict(filled, "shortfall", _shortfall_weight, "shortfall")
    return rate, None if rate is not None else "no sent order", shortfall, why


def _tracking(filled: list[_Measured]) -> tuple[Decimal | None, str | None]:
    bars: dict[datetime, list[_Measured]] = {}
    for m in filled:
        if m.facts.bar is not None:
            bars.setdefault(m.facts.bar, []).append(m)
    known = []
    for own in bars.values():
        value = _weighted([(m.shortfall or Decimal(0), _shortfall_weight(m)) for m in own])
        if value is not None:
            known.append(value)
    if len(known) < 2:
        return None, "fewer than 2 decision bars with filled orders"
    mean = sum(known, Decimal(0)) / len(known)
    variance = sum(((v - mean) ** 2 for v in known), Decimal(0)) / (len(known) - 1)
    return variance.sqrt(), None


def measure_fills(
    orders: list[OrderFacts],
    snap: Snapshot,
    profile: Any,
    *,
    account: str,
    profile_id: str | None = None,
    profile_reason: str | None = None,
    known_ids: frozenset[str] = frozenset(),
) -> FillReport:
    """The fill metrics of ``orders`` against one snapshot of the journal."""
    connector = account.partition(":")[0]
    claimed, why = claim(connector, snap)
    by_order: dict[str, list[dict[str, Any]]] = {}
    for row in [] if snap.damaged else snap.rows:
        by_order.setdefault(row["client_order_id"], []).append(row)
    with localcontext(_CONTEXT):
        measured = [_Measured(facts) for facts in orders]
        for m in measured:
            fills = by_order.get(m.facts.client_order_id, [])
            _measure(m, fills, claimed, why, profile, profile_reason)
        sent = [m for m in measured if m.facts.sent]
        rate, rate_why, shortfall, short_why = _rates(sent)
        filled = [m for m in sent if m.filled is not None and m.filled > 0]
        fee, fee_why = _strict(filled, "fee_delta", lambda m: m.notional, "fee delta")
        if _unread(sent) is not None:
            fee, fee_why = None, _unread(sent)
        if shortfall is None:
            tracking, track_why = None, short_why
        else:
            tracking, track_why = _tracking(filled)
        symbols = {}
        for symbol in sorted({m.facts.symbol for m in measured}):
            own_rate, _, own_short, _ = _rates([m for m in sent if m.facts.symbol == symbol])
            symbols[symbol] = {"shortfall_bps": _number(own_short), "fill_rate": _number(own_rate)}
    not_read = [m for m in sent if m.state == "not_read"]
    newest = max((m.facts.at for m in sent if m.facts.at is not None), default=None)
    if claimed is None:
        state, reason = "stale", why
    elif newest is not None and claimed[1] < newest + timedelta(seconds=SETTLE_SECONDS):
        state = "stale"
        reason = (
            f"fills read through {_iso(claimed[1])},"
            f" less than {SETTLE_SECONDS} s after the newest order"
        )
    elif not_read:
        state = "stale"
        reason = f"{len(not_read)} sent orders not read ({'; '.join(not_read[0].reasons)})"
    else:
        state, reason = "read", None
    cursor = snap.state.cursor
    command = None
    if state != "read" and not snap.damaged and registry.fill_venue(connector) in _CLAIMING:
        command = f"vth connectors fills {account}"
        if cursor is not None:
            command += f" --since {shlex.quote(cursor)}"
    values = {
        "implementation_shortfall_bps": (shortfall, short_why),
        "fill_rate": (rate, rate_why),
        "fee_delta": (fee, fee_why),
        "tracking_error_bps": (tracking, track_why),
    }
    block = {
        "state": state,
        "reason": reason,
        **{name: _number(values[name][0]) for name in _METRICS},
        "reasons": {name: values[name][1] for name in _METRICS},
        "read_through": None if snap.state.read_through is None else _iso(snap.state.read_through),
        "since": None if snap.state.since is None else _iso(snap.state.since),
        "cursor": cursor,
        "stored": len(snap.rows),
        "unreadable_lines": snap.unreadable,
        "unmatched": sum(1 for row in snap.rows if row["client_order_id"] not in known_ids),
        "orders_read": sum(1 for m in sent if m.state in _READ),
        "orders_not_read": len(not_read),
        "profile": profile_id,
        "next": command,
    }
    return FillReport({m.facts.client_order_id: m.to_dict() for m in measured}, symbols, block)
