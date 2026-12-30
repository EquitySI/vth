"""Profit and loss of a connector account (Spec 33 section 10.3, rules ``PNL-R1`` to ``PNL-R11``).

Every figure comes from the account's snapshot at the venue or from its fill journal. A figure
that cannot be known is ``None``, and ``unknown`` names the reason (``REASONS``); nothing is
guessed, converted or stored. Money is a ``Decimal`` of 50 digits, half-even. A sum is made from
parts that are not rounded, then rounded once to 12 decimals and written as a string.

``with_figures`` adds the figures of a snapshot; ``read_account`` reads the account, and with
``day`` its fills too, and adds the trading day. Both only read: no call here writes to a venue.
"""

from __future__ import annotations

import logging
import re
from asyncio import to_thread
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from typing import TYPE_CHECKING, Any, Final

from vector_trading.connectors import registry
from vector_trading.connectors.errors import ConnectorError
from vector_trading.connectors.fill_journal import _VENUE_DAY_OFFSET, FillState, _venue_day
from vector_trading.connectors.valuation import QUOTE_MAX_AGE
from vector_trading.services import drift_fills

if TYPE_CHECKING:
    from vector_trading.connectors.service import ConnectorService

__all__ = [
    "REASONS",
    "DayFills",
    "day_figures",
    "fill_venue",
    "newest_mark",
    "read_account",
    "total",
    "unrounded",
    "with_figures",
    "written",
]

logger = logging.getLogger(__name__)

NO_MARK: Final = "no_mark"
BAD_MARK: Final = "bad_mark"
STALE_MARK: Final = "stale_mark"
NO_AVERAGE: Final = "no_average_price"
OTHER_VALUE: Final = "other_value"
NOT_COMPLETE: Final = "fills_not_complete"
OLDER_POSITION: Final = "older_position"
OPEN_AT_START: Final = "open_at_day_start"
FEE_IN_ASSET: Final = "fee_in_asset"
OTHER_CURRENCY: Final = "other_currency"
MOVING: Final = "moving"
DIFFERENT_VENUES: Final = "different_venues"

#: Why a figure is null.
REASONS: Final = (
    NO_MARK,
    BAD_MARK,
    STALE_MARK,
    NO_AVERAGE,
    OTHER_VALUE,
    NOT_COMPLETE,
    OLDER_POSITION,
    OPEN_AT_START,
    FEE_IN_ASSET,
    OTHER_CURRENCY,
    MOVING,
    DIFFERENT_VENUES,
)

#: The fill venues whose connector gives a cost, and names a position and its fills alike, in the
#: account's currency. Another venue joins in an issue of its own, with a recorded answer.
_GIVES_COST: Final = frozenset({"fake", "dnse"})
_MAX_PAGES: Final = 50
_CONTEXT: Final = Context(prec=50, rounding=ROUND_HALF_EVEN)
_PLACES: Final = 12
_ZERO: Final = Decimal(0)

#: A figure and, when it is ``None``, the reason.
Figure = tuple[Decimal | None, str | None]


def fill_venue(key: str) -> str:
    """The venue whose rules the account ``<connector>:<account>`` follows."""
    return registry.fill_venue(key.partition(":")[0])


def _money(value: Decimal) -> str:
    """``value`` rounded to 12 decimals, without an exponent and without ``-0``."""
    with localcontext(_CONTEXT):
        exponent = value.as_tuple().exponent
        if isinstance(exponent, int) and exponent < -_PLACES:
            value = value.quantize(Decimal(1).scaleb(-_PLACES))
        return "0" if value == 0 else format(value.normalize(), "f")


def written(figures: Mapping[str, Figure]) -> dict[str, Any]:
    """The figures as strings, and ``unknown`` with the reason of each null one."""
    return {
        **{name: None if value is None else _money(value) for name, (value, _) in figures.items()},
        "unknown": {name: why for name, (value, why) in figures.items() if value is None},
    }


def total(parts: Iterable[Figure]) -> Figure:
    """The sum of the parts, not rounded; null with the first reason when a part is null."""
    result = _ZERO
    with localcontext(_CONTEXT):
        for value, why in parts:
            if value is None:
                return None, why
            result += value
    return result, None


# -- the figures of a snapshot ---------------------------------------------------------------------


def _number(raw: Any) -> Decimal | None:
    """A finite number of the snapshot, or ``None``."""
    value = None if raw is None else Decimal(str(raw))
    return value if value is not None and value.is_finite() else None


@dataclass(frozen=True)
class _Held:
    """What one position of a snapshot says, not rounded."""

    symbol: str
    qty: Decimal | None
    #: Why there is no mark at all; a mark that is only old has its time.
    no_mark: str | None
    notional: Figure
    unrealized: Figure
    #: The value at the mark as ``qty`` x mark: null when the mark cannot be used for it.
    value: Figure
    average: Decimal | None


def _held(venue: str, position: Mapping[str, Any], fresh: bool) -> _Held:
    qty = _number(position["qty"])
    mark = _number(position["market_price"])
    worth = _number(position["market_value"])
    average = _number(position["avg_price"]) if venue in _GIVES_COST else None
    if average is not None and average <= 0:
        average = None
    with localcontext(_CONTEXT):
        value: Figure
        no_mark = None if mark is not None and mark > 0 else BAD_MARK
        if position["market_price"] is None:
            no_mark = NO_MARK
        problem = no_mark if fresh else no_mark or STALE_MARK
        if problem is not None or mark is None:
            notional: Figure = (None, problem)
            value = (None, problem)
        elif worth is None:
            notional = value = (None, OTHER_VALUE)
        else:
            notional = (abs(worth), None)
            fits = qty is not None and qty * mark == +worth
            value = (qty * mark, None) if qty is not None and fits else (None, OTHER_VALUE)
        if average is None:
            unrealized: Figure = (None, NO_AVERAGE)
        elif value[0] is None or qty is None or mark is None:
            unrealized = (None, value[1])
        else:
            unrealized = (qty * (mark - average), None)
    return _Held(str(position["symbol"]), qty, no_mark, notional, unrealized, value, average)


def _fresh(snapshot: Mapping[str, Any], now: datetime) -> bool:
    """Whether the read is at most ``QUOTE_MAX_AGE`` from the clock, in either direction."""
    return abs(now - _time(snapshot["at"])) <= QUOTE_MAX_AGE


def _time(raw: str) -> datetime:
    return datetime.fromisoformat(raw)


def with_figures(key: str, snapshot: Mapping[str, Any], now: datetime) -> dict[str, Any]:
    """``snapshot`` with the figures of each position and the account's ``totals``.

    ``now`` is the clock right after the read. No field of the snapshot changes.
    """
    venue, fresh = fill_venue(key), _fresh(snapshot, now)
    rows, held = [], []
    for position in snapshot["positions"]:
        own = _held(venue, position, fresh)
        held.append(own)
        figures = written({"notional": own.notional, "unrealized_pnl": own.unrealized})
        unknown = figures.pop("unknown")
        if own.no_mark is not None:
            unknown |= {"mark_at": own.no_mark, "mark_source": own.no_mark}
        if own.average is None:
            unknown["average_source"] = NO_AVERAGE
        rows.append(
            {
                **position,
                **figures,
                "mark_at": None if own.no_mark else snapshot["at"],
                "mark_source": None if own.no_mark else "venue",
                "average_source": None if own.average is None else "venue",
                "unknown": unknown,
            }
        )
    totals = {
        "notional": total(own.notional for own in held),
        "unrealized_pnl": total(own.unrealized for own in held),
    }
    return {**snapshot, "positions": rows, "totals": written(totals)}


def unrounded(position: Mapping[str, Any], name: str) -> Figure:
    """The part ``name`` (``notional`` or ``unrealized_pnl``) of a sum over positions that
    ``with_figures`` wrote, from the numbers of the venue: a sum is rounded once, at its end."""
    if position[name] is None:
        return None, position["unknown"][name]
    with localcontext(_CONTEXT):
        if name == "notional":
            return abs(Decimal(position["market_value"])), None
        gain = Decimal(position["market_price"]) - Decimal(position["avg_price"])
        return Decimal(position["qty"]) * gain, None


def newest_mark(
    held: Sequence[tuple[str, Mapping[str, Any]]],
) -> tuple[str | None, str | None, str | None]:
    """The newest usable mark of one symbol, its time, and the reason when there is none.

    ``held`` has an account key and a position of ``with_figures`` each, in the order of the reads.
    """
    if len({fill_venue(key) for key, _ in held}) > 1:
        return None, None, DIFFERENT_VENUES
    problems = (NO_MARK, BAD_MARK, STALE_MARK)
    usable = [p for _, p in held if p["unknown"].get("notional") not in problems]
    if not usable:
        return None, None, held[0][1]["unknown"]["notional"]
    newest = max(enumerate(usable), key=lambda item: (_time(item[1]["mark_at"]), item[0]))[1]
    return newest["market_price"], newest["mark_at"], None


# -- the trading day -------------------------------------------------------------------------------


@dataclass(frozen=True)
class DayFills:
    """The lines of the fill journal and their claim: every fill with ``at`` in [``since``,
    ``read_through``] is there (``since`` ``None``: from the oldest). ``problem`` says why the
    fills cannot be used."""

    rows: Sequence[Mapping[str, Any]] = ()
    since: datetime | None = None
    read_through: datetime | None = None
    problem: str | None = None


@dataclass(frozen=True)
class _Fill:
    symbol: str
    signed: Decimal
    price: Decimal
    fee: Decimal
    paid: str
    at: datetime

    def in_asset(self, currency: str) -> bool:
        """Whether the fee was paid in what was traded: it changed the quantity too."""
        return self.fee != 0 and self.paid != currency and _name(self.symbol).startswith(self.paid)


@dataclass(frozen=True)
class _SymbolDay:
    realized: Figure
    fees: Figure
    included: bool | None
    total: Figure

    def written(self) -> dict[str, Any]:
        figures = {"realized_pnl": self.realized, "fees": self.fees, "total_pnl": self.total}
        document = written(figures)
        if self.included is None:
            document["unknown"]["fees_included"] = self.fees[1]
        return {
            "realized_pnl": document["realized_pnl"],
            "fees": document["fees"],
            "fees_included": self.included,
            "total_pnl": document["total_pnl"],
            "unknown": document["unknown"],
        }


def _name(symbol: str) -> str:
    return re.sub(r"[/_-]", "", symbol).upper()


def _nothing(why: str) -> _SymbolDay:
    return _SymbolDay((None, why), (None, why), None, (None, why))


def _fills(rows: Iterable[Mapping[str, Any]], since: datetime | None) -> list[_Fill]:
    """The claimed fills by time, then ``fill_id``."""
    timed = [(_time(row["at"]), str(row["fill_id"]), row) for row in rows]
    return [
        _Fill(
            symbol=row["symbol"],
            signed=Decimal(row["qty"]) * (1 if row["side"] == "BUY" else -1),
            price=Decimal(row["price"]),
            fee=Decimal(row["fee"]),
            paid=str(row["fee_currency"]).upper(),
            at=at,
        )
        for at, _, row in sorted(timed, key=lambda item: item[:2])
        if since is None or at >= since
    ]


def _other_money(
    venue: str, currency: str, symbol: str, held: Iterable[str], traded: Iterable[str]
) -> bool:
    """Whether the day's fills of ``symbol`` are not known to be in the account's currency.

    Outside ``_GIVES_COST`` a venue may name a position by its coin (``BTC``, valued in USD) and
    its fills by their pair (``BTC-USDT``, paid in USDT). Such a pair is no figure of the account,
    and the coin it moved has none either.
    """
    if venue in _GIVES_COST:
        return False
    name, bought = _name(symbol), symbol in traded
    if bought and re.split(r"[/_-]", symbol.upper())[1:2] != [currency]:
        return True
    return any(name in _name(other) for other in traded if other != symbol) or (
        bought and any(_name(other) in name for other in held if other != symbol)
    )


def _replayed(fills: Iterable[_Fill], opened: Decimal, start: datetime) -> Decimal | None:
    """What the fills from ``start`` on realized at the average cost, before fees.

    ``opened`` is the quantity before the first fill. The cost is known once the quantity was 0 or
    the position turned over; ``None`` when a fill of the day closed a part of unknown cost.
    """
    held, average, gross = opened, None, _ZERO
    for fill in fills:
        after = held + fill.signed
        if held * fill.signed < 0 and fill.at >= start:
            if average is None:
                return None
            closed = -fill.signed if abs(fill.signed) <= abs(held) else held
            gross += closed * (fill.price - average)
        if held == 0 or held * after < 0:
            average = fill.price
        elif held * fill.signed > 0 and average is not None:
            average = (held * average + fill.signed * fill.price) / after
        held = after
    return gross


def _symbol_day(
    currency: str, held: Sequence[_Held], fills: Sequence[_Fill], start: datetime
) -> _SymbolDay:
    """The day of one symbol: ``held`` are its positions now, ``fills`` its claimed fills."""
    today = [fill for fill in fills if fill.at >= start]
    if any(fill.in_asset(currency) for fill in today):
        fees: Figure = (None, FEE_IN_ASSET)
    elif any(fill.fee != 0 and fill.paid != currency for fill in today):
        fees = (None, OTHER_CURRENCY)
    else:
        fees = total((fill.fee, None) for fill in today)
    held = [own for own in held if own.qty != 0]
    qty, no_qty = total((own.qty, OTHER_VALUE) for own in held)

    def after_fees(gross: Decimal) -> Figure:
        return gross - (fees[0] or _ZERO), None

    def realized() -> Figure:
        if not today:
            return _ZERO, None
        if any(fill.in_asset(currency) for fill in fills):
            return None, FEE_IN_ASSET
        if qty is None or any(own.value[1] == OTHER_VALUE for own in held):
            return None, OTHER_VALUE
        opened = qty - sum((fill.signed for fill in fills), _ZERO)
        gross = _replayed(fills, opened, start)
        if gross is None and qty != 0 and all(fill.signed * qty < 0 for fill in today):
            # The day only made the position smaller, which leaves the venue's average as it was.
            average = held[0].average if len(held) == 1 else None
            if average is not None:
                gross = sum((-fill.signed * (fill.price - average) for fill in today), _ZERO)
        return (None, OLDER_POSITION) if gross is None else after_fees(gross)

    def whole() -> Figure:
        if any(fill.in_asset(currency) for fill in today):
            return None, FEE_IN_ASSET
        if qty is None:
            return None, no_qty
        if qty != sum((fill.signed for fill in today), _ZERO):
            return None, OPEN_AT_START
        value, why = total(own.value for own in held)
        if value is None:
            return None, why
        return after_fees(value - sum((fill.signed * fill.price for fill in today), _ZERO))

    with localcontext(_CONTEXT):
        return _SymbolDay(realized(), fees, fees[0] is not None, whole())


def _claims_day(fills: DayFills, start: datetime, at: datetime) -> bool:
    """Whether every fill from the start of the day to the snapshot is in the journal."""
    if fills.read_through is None or fills.read_through < at:
        return False
    return fills.since is None or fills.since <= start


def day_figures(
    key: str, snapshot: Mapping[str, Any], now: datetime, fills: DayFills
) -> dict[str, Any]:
    """The ``day`` of an account: what its fills realized and what the day brought (point 5 of
    Spec 33 section 10.3). The day is the one of the snapshot, whose quantities it starts from."""
    venue, at = fill_venue(key), _time(snapshot["at"])
    currency = str(snapshot["currency"]).upper()
    if venue == "dnse":
        zone, start = "Asia/Ho_Chi_Minh", _venue_day(at)
        date = (start + _VENUE_DAY_OFFSET).date()
    else:
        zone, start = "UTC", at.replace(hour=0, minute=0, second=0, microsecond=0)
        date = start.date()
    held = [_held(venue, position, _fresh(snapshot, now)) for position in snapshot["positions"]]
    problem = fills.problem or (None if _claims_day(fills, start, at) else NOT_COMPLETE)
    claimed = _fills(fills.rows, fills.since) if problem is None else []
    names = {own.symbol for own in held}
    traded = {fill.symbol for fill in claimed if fill.at >= start}
    days: dict[str, _SymbolDay] = {}
    for symbol in sorted(names | traded):
        if problem is not None:
            days[symbol] = _nothing(problem)
        elif _other_money(venue, currency, symbol, names, traded):
            days[symbol] = _nothing(OTHER_CURRENCY)
        else:
            own = [row for row in held if row.symbol == symbol]
            days[symbol] = _symbol_day(
                currency, own, [fill for fill in claimed if fill.symbol == symbol], start
            )
    parts = [*days.values(), *([_nothing(problem)] if problem is not None else [])]
    included = [part.included for part in parts]
    account = _SymbolDay(
        total(part.realized for part in parts),
        total(part.fees for part in parts),
        None if None in included else all(included),
        total(part.total for part in parts),
    ).written()
    unknown = account.pop("unknown")
    if fills.read_through is None:
        unknown["read_through"] = problem
    return {
        "date": date.isoformat(),
        "timezone": zone,
        "start": _iso(start),
        "read_through": None if fills.read_through is None else _iso(fills.read_through),
        **account,
        "symbols": [{"symbol": symbol, **day.written()} for symbol, day in days.items()],
        "unknown": unknown,
    }


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# -- the reads -------------------------------------------------------------------------------------


def _can_claim(connector: str, now: datetime) -> bool:
    """Whether a venue can claim its fills at all, asked with a claim that has everything."""
    whole = drift_fills.Snapshot(found=True, state=FillState(None, now, now))
    return drift_fills.claim(connector, whole)[0] is not None


async def _drain(service: ConnectorService, key: str) -> str | None:
    """Reads the fills from the journal's cursor to an empty page, and returns its cursor."""
    cursor = service.fill_journal(key).state().cursor
    for _ in range(_MAX_PAGES):
        page = await service.fills(key, cursor)
        if not page["fills"]:
            return cursor
        cursor = page["cursor"]
    raise _TooMany


class _TooMany(Exception):
    """The fills did not end within ``_MAX_PAGES`` pages."""


async def _read_day(
    service: ConnectorService, key: str, clock: Callable[[], datetime]
) -> tuple[dict[str, Any], datetime, DayFills]:
    """The fills, the snapshot, and one more page of fills, which must be empty: then no fill
    falls between the two. One that does repeats the whole read once."""
    connector, _, account = key.partition(":")
    lost = DayFills(problem=NOT_COMPLETE)
    if not _can_claim(connector, clock()):
        return await service.account_snapshot(key), clock(), lost
    for _ in range(2):
        cursor: str | None = None
        complete = False
        try:
            cursor = await _drain(service, key)
            complete = True
        except (ConnectorError, _TooMany) as exc:
            logger.warning("the fills of %s could not be read (%s)", key, type(exc).__name__)
        snapshot = await service.account_snapshot(key)
        read_at = clock()
        if not complete:
            return snapshot, read_at, lost
        try:
            last = await service.fills(key, cursor)
        except ConnectorError as exc:
            logger.warning("the fills of %s could not be read (%s)", key, type(exc).__name__)
            return snapshot, read_at, lost
        if last["fills"]:
            continue
        stored = await to_thread(drift_fills.read_snapshot, service.root, connector, account)
        claimed, _ = drift_fills.claim(connector, stored)
        if claimed is None:
            return snapshot, read_at, lost
        # Another process may have read on meanwhile, or the snapshot may be older than a fill.
        at = _time(snapshot["at"])
        if stored.state.cursor != cursor or any(_time(row["at"]) > at for row in stored.rows):
            continue
        return snapshot, read_at, DayFills(stored.rows, *claimed)
    return snapshot, read_at, DayFills(problem=MOVING)


async def read_account(
    service: ConnectorService, key: str, clock: Callable[[], datetime], *, day: bool = False
) -> dict[str, Any]:
    """The account with its figures, and with ``day`` the trading day; a failed fill read leaves
    the figures of the day null. A failed snapshot raises as ``account_snapshot`` does."""
    if not day:
        return with_figures(key, await service.account_snapshot(key), clock())
    snapshot, read_at, fills = await _read_day(service, key, clock)
    figures = with_figures(key, snapshot, read_at)
    return {**figures, "day": day_figures(key, snapshot, read_at, fills)}
