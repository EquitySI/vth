"""Read-only drift report of one live account: decision price against arrival price (issue 250).

The report joins three stores that already exist and changes none:

- the connector service's order audit, ``<home>/connectors/<connector>-<account>.orders.jsonl``,
  read with :meth:`OrderAudit.read` (a plain file read);
- the paper state, ``paper.sqlite3``, opened with SQLite ``mode=ro``. It never goes through
  :func:`vector_trading.services.paper.connect`, which creates the schema and a control row;
- the fill journal of the connector service (Spec 33 section 5.7), read through
  :mod:`vector_trading.services.drift_fills`, which defines the fill metrics.

It calls no venue and builds no ``ConnectorService``. An account with no fill journal has every
fill-based metric ``None`` with the reason :data:`FILLS_UNKNOWN`, never zero.

Definitions (one order is one ``client_order_id`` of a real submit, ``dry_run: false``):

- **decision price**: the close of the decision bar for the order's symbol. The bar comes from the
  ``vth live run`` id ``<connector>-<account>-<bar_epoch>-<symbol>-<n>``, and the close is read
  from the paper ``bars`` table. When the paper store has no such bar and the service valued the
  order at ``price_source: reference_price``, that recorded floor (the run's decision close) is
  used instead. Otherwise the decision price is unknown.
- **arrival price**: the venue touch the service read at submit (``risk.quote``): the ask for a
  BUY, the bid for a SELL.
- **arrival slippage (bps)**: ``side x (arrival - decision) / decision x 10_000``, with side +1
  for a BUY and -1 for a SELL. A positive value is a cost. It is unknown when either price is
  unknown or not positive, so nothing is divided by zero.
- **weighted slippage (bps)**: the mean slippage weighted by the decision notional
  ``qty x decision price``.
- **latency (ms)**: the service's ``latency_ms`` of a submit that reached the venue
  (``sent: true``). That covers the guard, the touch read and the venue write, and stops at the
  acknowledgement. It is not the time until the order filled.
- **alert**: a symbol is in alert when its weighted slippage is above ``threshold_bps``. The
  report is ``alert`` when any symbol is, ``unknown`` when no order could be measured, and
  ``ok`` otherwise.
"""

from __future__ import annotations

import contextlib
import math
import sqlite3
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from vector_trading.connectors.service import AccountRef, OrderAudit, utc_now
from vector_trading.connectors.trail import orders_path
from vector_trading.errors import ConfigError
from vector_trading.services import drift_fills
from vector_trading.services.settings import Settings

__all__ = [
    "DEFAULT_LIMIT",
    "DEFAULT_THRESHOLD_BPS",
    "FILLS_UNKNOWN",
    "MAX_LIMIT",
    "audit_path",
    "drift_report",
]

#: Arrival slippage above this many bps puts a symbol in alert, unless the caller sets another.
DEFAULT_THRESHOLD_BPS = 25.0

#: How many of the newest orders the report lists by default, and at most.
DEFAULT_LIMIT = 50
MAX_LIMIT = 500

#: The reason every fill-based metric is unknown when the account has no fill journal.
FILLS_UNKNOWN = "unknown: fills not stored"

_BPS = Decimal(10_000)
_FILL_METRICS = ("implementation_shortfall_bps", "fill_rate", "fee_delta", "tracking_error_bps")
_NO_FILLS: dict[str, Any] = dict.fromkeys(
    (
        *("filled_qty", "fill_price", "fill_state", "shortfall_bps", "fee_bps"),
        *("expected_fee_bps", "fee_delta_bps", "fill_unknown_reason"),
    )
)
_NO_SYMBOL_FILLS: dict[str, Any] = {"shortfall_bps": None, "fill_rate": None}


def audit_path(home: Path, reference: AccountRef) -> Path:
    """The connector service's order audit of one account (the same path the service writes)."""
    return orders_path(Path(home) / "connectors", reference.connector, reference.account)


def _decimal(value: Any) -> Decimal | None:
    """A positive finite Decimal from an audit string, else ``None``."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number <= 0:
        return None
    return number


def _mapping(value: Any) -> dict[str, Any]:
    """An audit object, or an empty one for a missing or malformed field."""
    return value if isinstance(value, dict) else {}


def _at(text: Any) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _bar_of(reference: AccountRef, client_order_id: str, symbol: str) -> datetime | None:
    """The decision bar of a ``vth live run`` id, or ``None`` for any other id."""
    prefix = f"{reference.connector}-{reference.account}-"
    if not client_order_id.startswith(prefix):
        return None
    epoch, _, rest = client_order_id[len(prefix) :].partition("-")
    middle, _, index = rest.rpartition("-")
    if not epoch.isdigit() or not index.isdigit() or middle != symbol:
        return None
    try:
        return datetime.fromtimestamp(int(epoch), tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


class _PaperBars:
    """Closes from the paper ``bars`` table, opened read-only; a missing file reads nothing."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.found = False
        self.problem: str | None = None
        self._conn: sqlite3.Connection | None = None
        if path is None or not path.is_file():
            return
        try:
            uri = path.resolve().as_uri() + "?mode=ro"
            self._conn = sqlite3.connect(uri, uri=True, timeout=5)
            self._conn.execute("SELECT 1 FROM bars LIMIT 1").fetchall()
            self.found = True
        except sqlite3.Error as exc:
            self.problem = f"the paper state could not be read ({type(exc).__name__})"
            self.close()

    def close(self) -> None:
        if self._conn is not None:
            with contextlib.suppress(sqlite3.Error):
                self._conn.close()
            self._conn = None

    def close_at(self, bar: datetime, symbol: str) -> Decimal | None:
        if self._conn is None:
            return None
        try:
            row = self._conn.execute(
                "SELECT close FROM bars WHERE datetime = ? AND symbol = ?", (_iso(bar), symbol)
            ).fetchone()
        except sqlite3.Error:
            return None
        return None if row is None else _decimal(row[0])


@dataclass
class _Order:
    """One measured order; every unknown carries its reason."""

    at: str
    client_order_id: str
    symbol: str
    side: str
    qty: Decimal | None
    bar: datetime | None
    sent: bool
    status: str | None
    error_code: str | None
    latency_ms: int | None
    decision: Decimal | None = None
    decision_source: str | None = None
    arrival: Decimal | None = None
    slippage: Decimal | None = None
    unknown: str | None = None
    order_type: str | None = None
    resent: bool = False
    fill: dict[str, Any] | None = None

    def facts(self) -> drift_fills.OrderFacts:
        return drift_fills.OrderFacts(
            client_order_id=self.client_order_id,
            symbol=self.symbol,
            side=self.side,
            order_type=self.order_type,
            qty=self.qty,
            at=_at(self.at),
            bar=self.bar,
            sent=self.sent,
            decision=self.decision,
            resent=self.resent,
        )

    def weight(self) -> Decimal | None:
        if self.qty is None or self.decision is None:
            return None
        return self.qty * self.decision

    def to_dict(self) -> dict[str, Any]:
        return {
            "at": self.at,
            "client_order_id": self.client_order_id,
            "symbol": self.symbol,
            "side": self.side,
            "qty": None if self.qty is None else str(self.qty),
            "bar": None if self.bar is None else _iso(self.bar),
            "sent": self.sent,
            "status": self.status,
            "error_code": self.error_code,
            "latency_ms": self.latency_ms,
            "decision_price": None if self.decision is None else str(self.decision),
            "decision_source": self.decision_source,
            "arrival_price": None if self.arrival is None else str(self.arrival),
            "arrival_slippage_bps": _number(self.slippage),
            "unknown_reason": self.unknown,
            **(self.fill or _NO_FILLS),
        }


def _number(value: Decimal | None) -> float | None:
    """A rounded finite float for the JSON document; ``None`` stays ``None``."""
    if value is None:
        return None
    number = float(round(value, 4))
    return number if math.isfinite(number) else None


def _measure(order: _Order, row: dict[str, Any], bars: _PaperBars) -> None:
    risk = _mapping(row.get("risk"))
    if order.bar is not None:
        order.decision = bars.close_at(order.bar, order.symbol)
        if order.decision is not None:
            order.decision_source = "paper_bar"
    if order.decision is None and risk.get("price_source") == "reference_price":
        order.decision = _decimal(risk.get("price"))
        if order.decision is not None:
            order.decision_source = "reference_price"
    quote = _mapping(risk.get("quote"))
    if order.side == "BUY":
        order.arrival = _decimal(quote.get("ask"))
    elif order.side == "SELL":
        order.arrival = _decimal(quote.get("bid"))
    if not order.sent:
        order.unknown = "not sent"
    elif order.decision is None:
        order.unknown = "no decision price: not a live run order or its bar is not stored"
    elif order.arrival is None:
        order.unknown = "no venue quote recorded at submit"
    else:
        sign = Decimal(1) if order.side == "BUY" else Decimal(-1)
        order.slippage = sign * (order.arrival - order.decision) / order.decision * _BPS


def _order(reference: AccountRef, row: dict[str, Any]) -> _Order | None:
    request = row.get("request")
    if not isinstance(request, dict):
        return None
    symbol = str(request.get("symbol") or "")
    client_order_id = str(row.get("client_order_id") or request.get("client_order_id") or "")
    if not symbol or not client_order_id:
        return None
    result = _mapping(row.get("result"))
    error = _mapping(row.get("error"))
    latency = row.get("latency_ms")
    return _Order(
        at=str(row.get("at") or ""),
        client_order_id=client_order_id,
        symbol=symbol,
        side=str(request.get("side") or ""),
        qty=_decimal(request.get("qty")),
        bar=_bar_of(reference, client_order_id, symbol),
        sent=bool(row.get("sent")),
        status=None if result.get("status") is None else str(result.get("status")),
        error_code=None if error.get("code") is None else str(error.get("code")),
        latency_ms=latency if isinstance(latency, int) and not isinstance(latency, bool) else None,
        order_type=None if request.get("type") is None else str(request.get("type")),
    )


def _fills(
    home: Path,
    reference: AccountRef,
    orders: list[_Order],
    paper_db: Path | None,
    settings: Settings | None,
    known_ids: frozenset[str],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """The ``fills`` block and the fill keys per symbol; each order gets its own keys."""
    root = Path(home) / "connectors"
    snap = drift_fills.read_snapshot(root, reference.connector, reference.account)
    if not snap.found:
        for order in orders:
            order.fill = {**_NO_FILLS, "fill_unknown_reason": FILLS_UNKNOWN}
        block = {"state": "unknown", "reason": FILLS_UNKNOWN}
        return {**block, **dict.fromkeys(_FILL_METRICS)}, {}
    profile, profile_id, why = drift_fills.expected_profile(paper_db, settings)
    report = drift_fills.measure_fills(
        [order.facts() for order in orders],
        snap,
        profile,
        account=reference.key,
        profile_id=profile_id,
        profile_reason=why,
        known_ids=known_ids,
    )
    for order in orders:
        order.fill = report.orders[order.client_order_id]
    return report.block, report.symbols


def _slippage_stats(orders: Iterable[_Order]) -> dict[str, float | int | None]:
    measured = [o for o in orders if o.slippage is not None]
    values = [o.slippage for o in measured if o.slippage is not None]
    weighted: Decimal | None = None
    pairs = [(o.slippage, o.weight()) for o in measured]
    total = sum((w for _, w in pairs if w is not None), Decimal(0))
    if pairs and all(w is not None for _, w in pairs) and total > 0:
        weighted = sum((s * w for s, w in pairs if s is not None and w is not None), Decimal(0))
        weighted = weighted / total
    return {
        "measured": len(values),
        "mean_bps": _number(sum(values, Decimal(0)) / len(values)) if values else None,
        "weighted_bps": _number(weighted),
        "worst_bps": _number(max(values)) if values else None,
    }


def _latency_stats(orders: Iterable[_Order]) -> dict[str, int | None]:
    values = sorted(o.latency_ms for o in orders if o.sent and o.latency_ms is not None)
    if not values:
        return {"median_ms": None, "p95_ms": None, "max_ms": None}
    middle = len(values) // 2
    median = values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) // 2
    rank = max(1, math.ceil(0.95 * len(values)))
    return {"median_ms": median, "p95_ms": values[rank - 1], "max_ms": values[-1]}


def _in_alert(weighted: float | None, threshold: float) -> bool | None:
    return None if weighted is None else weighted > threshold


def drift_report(
    home: Path,
    target: str,
    *,
    paper_db: Path | None,
    threshold_bps: float = DEFAULT_THRESHOLD_BPS,
    since: datetime | None = None,
    limit: int = DEFAULT_LIMIT,
    clock: Callable[[], datetime] | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """The ``vt.live.drift.v1`` document of one account; it reads and never writes.

    ``settings`` resolves the expected fee's profile id; without it fee delta is unknown.
    """
    if not math.isfinite(threshold_bps) or threshold_bps < 0:
        raise ConfigError("--threshold-bps must be a finite number of 0 or more. Example: 25.")
    if not 1 <= limit <= MAX_LIMIT:
        raise ConfigError(f"--limit must be between 1 and {MAX_LIMIT}.")
    reference = AccountRef.parse(target)
    path = audit_path(home, reference)
    rows = OrderAudit(path).read()
    submits = [row for row in rows if row.get("action") == "submit"]
    known_ids = frozenset(str(row.get("client_order_id") or "") for row in submits)
    sends = Counter(
        str(row.get("client_order_id") or "")
        for row in submits
        if row.get("dry_run") is False
        and row.get("sent")
        and _mapping(row.get("result")).get("duplicate") is not True
    )
    if since is not None:
        submits = [row for row in submits if (_at(row.get("at")) or since) >= since]
    real = [row for row in submits if row.get("dry_run") is False]
    statuses: Counter[str] = Counter()
    errors: Counter[str] = Counter()
    duplicates = 0
    by_id: dict[str, tuple[_Order, dict[str, Any]]] = {}
    for row in real:
        order = _order(reference, row)
        if order is None:
            continue
        if order.status is not None:
            statuses[order.status] += 1
        if order.error_code is not None:
            errors[order.error_code] += 1
        result = row.get("result")
        if isinstance(result, dict) and result.get("duplicate") is True:
            duplicates += 1
        known = by_id.get(order.client_order_id)
        if known is None or (order.sent and not known[0].sent):
            by_id[order.client_order_id] = (order, row)
    bars = _PaperBars(paper_db)
    try:
        orders = []
        for order, row in by_id.values():
            _measure(order, row, bars)
            orders.append(order)
    finally:
        bars.close()
    orders.sort(key=lambda o: (o.at, o.client_order_id))
    for order in orders:
        order.resent = sends[order.client_order_id] > 1
    fills, fill_symbols = _fills(home, reference, orders, paper_db, settings, known_ids)
    sent = [o for o in orders if o.sent]
    symbols = []
    for symbol in sorted({o.symbol for o in orders}):
        own = [o for o in orders if o.symbol == symbol]
        stats = _slippage_stats(own)
        symbols.append(
            {
                "symbol": symbol,
                "orders": len(own),
                "sent": sum(1 for o in own if o.sent),
                **stats,
                "latency_median_ms": _latency_stats(own)["median_ms"],
                "alert": _in_alert(stats["weighted_bps"], threshold_bps),
                **fill_symbols.get(symbol, _NO_SYMBOL_FILLS),
            }
        )
    alerting = [row["symbol"] for row in symbols if row["alert"]]
    summary = _slippage_stats(orders)
    if alerting:
        state = "alert"
    elif summary["measured"] == 0:
        state = "unknown"
    else:
        state = "ok"
    notes: list[str] = []
    if not path.is_file():
        notes.append("no order audit for this account: no real order was recorded")
    if not bars.found:
        notes.append(bars.problem or "no paper state: decision prices come only from the audit")
    now = utc_now() if clock is None else clock()
    return {
        "account": reference.key,
        "since": None if since is None else _iso(since),
        "threshold_bps": threshold_bps,
        "audit_found": path.is_file(),
        "paper_found": bars.found,
        "alert": {"state": state, "threshold_bps": threshold_bps, "symbols": alerting},
        "summary": {
            "orders": len(orders),
            "sent": len(sent),
            "arrival_slippage_bps": summary,
            "latency": _latency_stats(orders),
        },
        "outcomes": {
            "submits": len(real),
            "dry_run": len(submits) - len(real),
            "sent": sum(1 for row in real if row.get("sent")),
            "not_sent": sum(1 for row in real if not row.get("sent")),
            "duplicate": duplicates,
            "statuses": dict(sorted(statuses.items())),
            "errors": dict(sorted(errors.items())),
        },
        "fills": fills,
        "symbols": symbols,
        "orders": [o.to_dict() for o in reversed(orders[-limit:])],
        "notes": notes,
        "at": _iso(now),
    }
