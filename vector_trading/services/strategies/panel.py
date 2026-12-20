"""The rows a fit reads: its panel, the UTC day of every bar, calendar periods and the
``rows_fingerprint`` of Spec 40 section 8.1."""

from __future__ import annotations

import calendar
import hashlib
import struct
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from vector_trading import _core
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings
from vector_trading.services.strategies.errors import invalid

EPOCH = date(1970, 1, 1)
DAY_NS = 86_400_000_000_000
MISSING = b"\xff" * 8
_NUMERIC = ("f", "i", "u")


def day_of(ns: int) -> date:
    """The UTC day of a bar that ends at ``ns``: a bar that ends at midnight belongs to the
    day before it (the engine's rule)."""
    return EPOCH + timedelta(days=(ns - 1) // DAY_NS)


def midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def start_after(day: date) -> datetime:
    """A ``BacktestConfig.start`` that trades from the first bar of ``day``."""
    return midnight(day) + timedelta(microseconds=1)


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last))


def period(days: Sequence[date]) -> dict[str, Any] | None:
    """``{start, end, days}`` of a run of dataset days, both ends included."""
    if not days:
        return None
    return {"start": days[0].isoformat(), "end": days[-1].isoformat(), "days": len(days)}


@dataclass(frozen=True)
class Bars:
    """A panel cut at the fit's end, with every earlier bar kept as warm-up."""

    df: Any
    ns: list[int]
    symbols: list[str]
    columns: dict[str, list[Any]]
    row_days: list[date]
    #: The dataset's days from the fit's start to its end, in order.
    days: list[date]
    interval: str

    def frame(self, extra: Mapping[str, list[float]], last: date | None = None) -> Any:
        """A panel of the same rows, up to ``last``, with the ``extra`` columns."""
        keep = None
        if last is not None:
            keep = [i for i, day in enumerate(self.row_days) if day <= last]

        def cut(values: list[Any]) -> list[Any]:
            return values if keep is None else [values[i] for i in keep]

        columns: dict[str, list[Any]] = {"datetime": cut(self.ns), "symbol": cut(self.symbols)}
        for name, values in {**self.columns, **extra}.items():
            columns[name] = cut(values)
        return _core._panel_from_columns(columns, interval=self.interval)

    def day_of_bar(self, index: int) -> date:
        """The day of the ``index``-th distinct bar time of the panel, 0 for the first."""
        times = sorted(set(self.ns))
        return day_of(times[min(index, len(times) - 1)])


def load(
    settings: Settings, dataset: str, start: str | None, end: str | None, profile: Any = None
) -> Bars:
    """The dataset up to the day ``end`` (its last day when ``None``). No later row is read
    into the panel. The alphas see it on the trading day of the fit's ``profile``."""
    to = None
    if end is not None:
        to = midnight(date.fromisoformat(end) + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    df = data_service.load_panel(settings, dataset, None, None, to, profile=profile)
    ns = [int(v) for v in _core._datetime_ns(df) if v is not None]
    symbols = df["symbol"].to_list()
    columns = {
        name: df[name].to_list()
        for name in df.columns
        if name not in ("datetime", "symbol") and df.dtypes[name].lower().startswith(_NUMERIC)
    }
    row_days = [day_of(value) for value in ns]
    first = date.fromisoformat(start) if start else None
    days = sorted({day for day in row_days if first is None or day >= first})
    if len(days) < 2:
        raise invalid([("start", f"{dataset} has no days to fit on in this period.")])
    return Bars(df, ns, symbols, columns, row_days, days, str(df.interval))


def rows_fingerprint(bars: Bars) -> str:
    """``vt1r:`` and the sha256 of every row, ordered by symbol and then time: the symbol and a
    zero byte, the time in nanoseconds and each number column as little-endian binary."""
    digest = hashlib.sha256()
    order = sorted(range(len(bars.ns)), key=lambda i: (bars.symbols[i], bars.ns[i]))
    columns = list(bars.columns.values())
    for i in order:
        digest.update(bars.symbols[i].encode("utf-8") + b"\0")
        digest.update(struct.pack("<q", bars.ns[i]))
        for values in columns:
            value = values[i]
            digest.update(MISSING if value is None else struct.pack("<d", float(value)))
    return "vt1r:" + digest.hexdigest()


def days_up_to(days: Sequence[date], last: date) -> list[date]:
    return list(days[: bisect_right(days, last)])
