"""The trading time of a run by an execution profile, and what is due (Spec 44 section 9).

Trading time counts only inside the sessions of the profile and outside its pauses. A session is
what the clock of its time zone shows, its first moment included and its last one not, so on the day
of a clock change a session over the change is an hour shorter or longer. A run belongs to one
trading day and never crosses a night. With ``always`` trading time is clock time.

The module is pure: the caller hands in every moment, and the only thing read is the time zone by
its name, as the reader of the file does. Nothing is a float.
"""

from __future__ import annotations

import functools
import itertools
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Final, Literal
from zoneinfo import ZoneInfo

from vector_trading.services.execution.profiles.model import Hours, Span, Timing

__all__ = ["Closed", "Piece", "Schedule", "as_decimal", "due_qty", "look_back", "schedule", "times"]

#: A time from its first moment to its last one, which is not in it, both in UTC.
Piece = tuple[datetime, datetime]
#: The rule that closes a moment, by the name of its field in the file.
Closed = Literal["timing.hours", "timing.pauses", "timing.latest_end"]

_ZERO: Final = timedelta(0)
_HOUR: Final = timedelta(hours=1)
_SECOND: Final = timedelta(seconds=1)


# ---------------------------------------------------------------------- one day


@functools.lru_cache(maxsize=64)
def _offsets(timezone: str, day: date) -> tuple[tuple[datetime, datetime, timedelta], ...]:
    """The offsets of the local clock around ``day``, each with the UTC time in which it holds."""
    zone = ZoneInfo(timezone)

    def offset(at: datetime) -> timedelta:
        found = at.astimezone(zone).utcoffset()
        assert found is not None  # noqa: S101 - a zone always has one
        return found

    midnight = datetime(day.year, day.month, day.day, tzinfo=UTC)
    first, last = midnight - 15 * _HOUR, midnight + 40 * _HOUR
    held: list[tuple[datetime, datetime, timedelta]] = []
    since, at = first, first
    while at < last:
        now, later = offset(at), offset(at + _HOUR)
        if now != later:
            before, after = at, at + _HOUR
            while after - before > _SECOND:
                middle = before + (after - before) // 2 // _SECOND * _SECOND
                before, after = (middle, after) if offset(middle) == now else (before, middle)
            held.append((since, after, now))
            since = after
        at += _HOUR
    held.append((since, last, offset(last)))
    return tuple(held)


def _shown(hours: Hours, day: date, spans: Iterable[Span]) -> list[Piece]:
    """The UTC times at which the clock of ``hours`` shows a time of ``spans`` on ``day``."""
    midnight = datetime(day.year, day.month, day.day, tzinfo=UTC)
    found = []
    for since, until, offset in _offsets(hours.timezone, day):
        for span in spans:
            start = max(since, midnight + timedelta(minutes=span.start) - offset)
            end = min(until, midnight + timedelta(minutes=span.end) - offset)
            if start < end:
                found.append((start, end))
    return _joined(found)


def _joined(pieces: Iterable[Piece]) -> list[Piece]:
    """The same times in order; two that touch are one."""
    joined: list[Piece] = []
    for start, end in sorted(pieces):
        if joined and start <= joined[-1][1]:
            joined[-1] = (joined[-1][0], max(end, joined[-1][1]))
        else:
            joined.append((start, end))
    return joined


def _without(pieces: Iterable[Piece], holes: Iterable[Piece]) -> list[Piece]:
    """``pieces`` without ``holes``."""
    left = list(pieces)
    for start, end in holes:
        left = [
            part
            for piece in left
            for part in ((piece[0], min(piece[1], start)), (max(piece[0], end), piece[1]))
            if part[0] < part[1]
        ]
    return left


def _cut(pieces: Iterable[Piece], start: datetime, end: datetime) -> list[Piece]:
    """The part of ``pieces`` from ``start`` to ``end``."""
    cut = ((max(piece[0], start), min(piece[1], end)) for piece in pieces)
    return [piece for piece in cut if piece[0] < piece[1]]


def _day(hours: Hours, pauses: Iterable[Span], day: date) -> tuple[list[Piece], list[Piece]]:
    """The sessions of a trading day and its pauses; nothing on any other day."""
    if day.weekday() not in hours.days:
        return [], []
    return _shown(hours, day, hours.sessions), _shown(hours, day, pauses)


# ---------------------------------------------------------------------- one run


@dataclass(frozen=True)
class Schedule:
    """The trading time of one run. It is made once, at the decision; the start, the slices and the
    end stay, also when the order becomes another one."""

    #: The trading time of the run, in order. The last piece ends at the latest end.
    pieces: tuple[Piece, ...]
    pauses: tuple[Piece, ...]
    pace: timedelta
    #: The trading time in which the order is planned, and in how many slices.
    window: timedelta
    slices: int
    #: When the last order goes out; ``None`` when the run sends none.
    last_order_at: datetime | None

    @property
    def start(self) -> datetime:
        return self.pieces[0][0]

    @property
    def end(self) -> datetime:
        """The latest end: a moment that is already too late."""
        return self.pieces[-1][1]

    def closed(self, at: datetime) -> Closed | None:
        """Why no order may go out at ``at``; ``None`` when one may."""
        if at >= self.end:
            return "timing.latest_end"
        if any(start <= at < end for start, end in self.pieces):
            return None
        paused = any(start <= at < end for start, end in self.pauses)
        return "timing.pauses" if paused else "timing.hours"

    def opens(self, at: datetime) -> datetime | None:
        """The first moment from ``at`` on in which an order may go out; ``None`` after the end."""
        return next((max(start, at) for start, end in self.pieces if at < end), None)

    def closes(self, at: datetime) -> datetime:
        """The end of the open time that ``at`` is in, else of the next one."""
        return next((end for _, end in self.pieces if at < end), self.end)

    def elapsed(self, at: datetime) -> timedelta:
        """The trading time from the start to ``at``; 0 before the start."""
        return sum((min(end, at) - start for start, end in self.pieces if start < at), _ZERO)

    def moment(self, elapsed: timedelta) -> datetime:
        """The first moment at which so much trading time is over, the end at the latest."""
        left = elapsed
        for start, end in self.pieces:
            if left <= end - start:
                return start + left
            left -= end - start
        return self.end

    def slice_at(self, at: datetime) -> int:
        """The slice of now: the whole paces since the start and one more, at most the last."""
        return min(self.slices, self.elapsed(at) // self.pace + 1)

    def take_back_at(self, at: datetime) -> datetime:
        """When every own order is taken back: a second before the open time that ``at`` is in, or
        the next one, is over. No order rests from then on, and what a crossing order left goes
        too. Whoever looks less often than every second takes back at the look before it."""
        return self.closes(at) - _SECOND

    def wait_limit(self, at: datetime) -> datetime:
        """The latest moment a step may wait for: the next ``take_back_at`` after ``at``, and the
        end once there is none."""
        moments = (end - _SECOND for _, end in self.pieces)
        return next((moment for moment in moments if at < moment), self.end)

    def interval(self, at: datetime) -> Piece:
        """The interval of the pace that ``at`` is in. The intervals go on after the last slice, so
        the last order has room of its own. The slice number stays at the last one."""
        whole = self.elapsed(at) // self.pace
        return self.moment(whole * self.pace), self.moment((whole + 1) * self.pace)


def schedule(timing: Timing, decided: datetime) -> Schedule | None:
    """The run of a decision, or ``None`` when no trading time is left on its trading day.

    It starts at the decision when the hours are open, else at the next opening of the same day. It
    ends ``after`` in trading time, or ``before_close`` by the clock before the last close that
    takes place on that day, whichever comes first.
    """
    after, before_close = timing.latest_end.after, timing.latest_end.before_close
    if timing.hours is None:
        assert after is not None  # noqa: S101 - the reader refuses always without it
        pieces: list[Piece] = [(decided, decided + after)]
        pauses: list[Piece] = []
    else:
        day = decided.astimezone(ZoneInfo(timing.hours.timezone)).date()
        sessions, pauses = _day(timing.hours, timing.pauses, day)
        if not sessions:
            return None
        last = sessions[-1][1] - (before_close or _ZERO)
        pieces = list(_first(_cut(_without(sessions, pauses), decided, last), after))
    if not pieces:
        return None
    total = sum((end - start for start, end in pieces), _ZERO)
    kept = timing.last_order_before
    window = max(_ZERO, min(timing.window, total - (kept or _ZERO)))
    plan = Schedule(tuple(pieces), tuple(pauses), timing.pace, window, 1, None)
    return Schedule(
        plan.pieces,
        plan.pauses,
        timing.pace,
        window,
        max(1, -(-window // timing.pace)),
        None if kept is None else plan.moment(max(_ZERO, total - kept)),
    )


def _first(pieces: Iterable[Piece], length: timedelta | None) -> Iterator[Piece]:
    """The first ``length`` of ``pieces``; all of them for ``None``."""
    for start, end in pieces:
        if length is None:
            yield start, end
        elif length > _ZERO:
            yield start, min(end, start + length)
            length -= end - start


def look_back(
    timing: Timing, at: datetime, over: timedelta, oldest: datetime | None = None
) -> tuple[Piece, ...] | None:
    """The last ``over`` of trading time before ``at``, in order. It counts back into the trading
    days before; the hours know no holidays, so one counts as a trading day. ``None`` when it
    reaches back before ``oldest``, or before the calendar."""
    found: list[Piece] = []
    left = over
    try:
        for start, end in _back(timing, at, over):
            found.append((max(start, end - left), end))
            left -= end - start
            if oldest is not None and found[-1][0] < oldest:
                return None
            if left <= _ZERO:
                return tuple(reversed(found))
    except OverflowError:
        pass
    return None


def _back(timing: Timing, at: datetime, over: timedelta) -> Iterator[Piece]:
    """The open pieces before ``at``, the latest first."""
    if timing.hours is None:
        yield at - over, at
        return
    today = at.astimezone(ZoneInfo(timing.hours.timezone)).date()
    for back in itertools.count():
        open_ = _without(*_day(timing.hours, timing.pauses, today - timedelta(days=back)))
        for start, end in reversed(open_):
            if start < at:
                yield start, min(end, at)


# ---------------------------------------------------------------------- what is due


def times(step: Decimal, count: int) -> Decimal:
    """``count`` times ``step``, exactly: made from its digits, so no context can round it."""
    top, bottom = step.as_integer_ratio()
    places = max(0, -int(step.as_tuple().exponent))
    return Decimal(f"{top * count * 10**places // bottom}E-{places}")


def as_decimal(value: Fraction) -> Decimal:
    """A sum or a product of decimals, exactly as a ``Decimal``."""
    places = next(places for places in itertools.count() if not 10**places % value.denominator)
    return Decimal(f"{value.numerator * 10**places // value.denominator}E-{places}")


def due_qty(qty: Decimal, part: int | Fraction, whole: int | Fraction, step: Decimal) -> Decimal:
    """What is due at slice ``part`` of ``whole``: ``qty`` x ``part`` / ``whole`` rounded down to
    ``step``, and at the last slice the whole order. It counts whole steps, so nothing is rounded
    before that."""
    if part >= whole:
        return qty
    return times(step, Fraction(qty) * part // (Fraction(step) * whole))
