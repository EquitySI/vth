"""The typed execution profile of a ``vt.exec.profile.v1`` file (Spec 44 section 2).

Every value is what the file says: durations are ``timedelta``, amounts are ``Decimal``, a time of
the day is a count of minutes from midnight in the time zone of the hours, and ``None`` stands for a
written ``none``. The kind of each rule (``KIND_OF``) is fixed here; no file can change it. The
module is pure: no disk, no network, no clock.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any, Final, Literal

__all__ = [
    "KIND_OF",
    "SCHEMA",
    "SLICES_MAX",
    "WEEK",
    "Algorithm",
    "AtEnd",
    "ExecutionProfile",
    "First",
    "Hours",
    "Kind",
    "LatestEnd",
    "OptionValue",
    "Price",
    "Size",
    "Span",
    "Timing",
    "VolumeShare",
]

SCHEMA: Final = "vt.exec.profile.v1"
#: The most slices a window may have.
SLICES_MAX: Final = 1000
#: The days of the week as a file writes them, Monday first.
WEEK: Final = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

Kind = Literal["hard", "aim"]
AtEnd = Literal["last-order", "cancel", "leave"]
First = Literal["passive", "cross"]
OptionValue = int | Decimal | str

#: The kind of every rule, in the order in which the rules are shown. ``hard``: the order waits, or
#: the run is refused or ends with a named code. ``aim``: the report shows planned against actual.
KIND_OF: Final[Mapping[str, Kind]] = {
    "algorithm": "hard",
    "timing.hours": "hard",
    "timing.window": "aim",
    "timing.pace": "aim",
    "timing.latest_end": "hard",
    "timing.pauses": "hard",
    "timing.at_end": "hard",
    "timing.last_order_before": "aim",
    "price.first": "aim",
    "price.rest_for": "aim",
    "price.cross_when_behind": "aim",
    "size.largest_slice": "hard",
    "size.volume_share": "hard",
    "data.max_quote_age": "hard",
}


@dataclass(frozen=True)
class Algorithm:
    """The algorithm by its name, its major version and its options, as the file writes them. That
    the algorithm is installed and takes the options is checked when an order uses the profile."""

    name: str
    version: str
    options: Mapping[str, OptionValue]


@dataclass(frozen=True, order=True)
class Span:
    """A part of one day in minutes from midnight, ``0 <= start < end <= 1440``; ``end`` is not in
    it."""

    start: int
    end: int

    def holds(self, other: Span) -> bool:
        return self.start <= other.start and other.end <= self.end

    def __str__(self) -> str:
        return "-".join(f"{at // 60:02d}:{at % 60:02d}" for at in (self.start, self.end))


@dataclass(frozen=True)
class Hours:
    """When an order may work: the IANA time zone, the days (0 is Monday) and the sessions, both in
    order. It knows no holidays."""

    timezone: str
    days: tuple[int, ...]
    sessions: tuple[Span, ...]


@dataclass(frozen=True)
class LatestEnd:
    """The longest run in trading time and the time before the last close of the day; the earlier
    counts. With both ``None`` the run ends at the last close."""

    after: timedelta | None
    before_close: timedelta | None


@dataclass(frozen=True)
class Timing:
    """``hours`` is ``None`` for ``always``; ``pauses`` is empty for ``none``."""

    hours: Hours | None
    window: timedelta
    pace: timedelta
    latest_end: LatestEnd
    pauses: tuple[Span, ...]
    at_end: AtEnd
    last_order_before: timedelta | None


@dataclass(frozen=True)
class Price:
    first: First
    rest_for: timedelta | None
    cross_when_behind: int | None


@dataclass(frozen=True)
class VolumeShare:
    share: Decimal
    over: timedelta


@dataclass(frozen=True)
class Size:
    """The largest slice as a share of the order and as a value in the currency of the caps."""

    share_of_order: Decimal
    value: Decimal | None
    volume_share: VolumeShare | None


@dataclass(frozen=True)
class ExecutionProfile:
    """One version of an execution profile. ``values`` holds the fields nested as in the file, for a
    document: durations and times as written, numbers as exact text, whole numbers as numbers."""

    id: str
    version: str
    title: str
    summary: str
    algorithm: Algorithm
    timing: Timing
    price: Price
    size: Size
    max_quote_age: timedelta
    values: Mapping[str, Any] = field(repr=False)

    @property
    def slices(self) -> int:
        """The number of slices of the whole window: the window divided by the pace, rounded up."""
        return -(-self.timing.window // self.timing.pace)
