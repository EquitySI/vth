"""The execution market source (Spec 35 section 5): constraints, history and one snapshot.

``CoreSource`` is the production source. It reads through ``ConnectorService`` only: one instrument
for the constraints, ``service.quote`` for the touch (C21) and ``services.ohlcv`` for closed
bars. Bars become ``Decimal(repr(x))`` exactly here; no float reaches a model.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Final, Protocol

from vector_trading.connectors.errors import ConnectorConfigError
from vector_trading.connectors.models import Constraints, Quote
from vector_trading.connectors.service import ConnectorService
from vector_trading.errors import DataError
from vector_trading.services import ohlcv
from vector_trading.services.execution.errors import ExecutionParam
from vector_trading.services.execution.models import Bar, History, Snapshot, iso_z
from vector_trading.services.execution.plan import quantize_tick
from vector_trading.services.settings import Settings

__all__ = ["CoreSource", "MarketSource", "ProfileSource", "max_quote_age", "quote_error_reason"]

logger = logging.getLogger(__name__)

_MINUTE: Final = timedelta(minutes=1)


class MarketSource(Protocol):
    """What the runtime needs from the market, and nothing else."""

    async def constraints(self, target: str, symbol: str) -> Constraints:
        """The normalized constraints of one symbol."""

    async def history(self, target: str, symbol: str, *, before: datetime) -> tuple[Bar, ...]:
        """Closed bars strictly before ``before``, oldest first."""

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Snapshot:
        """One immutable decision input at ``at``."""


class ProfileSource(Protocol):
    """What a run by an execution profile needs from the market (Spec 44 section 13)."""

    async def instrument(self, target: str, symbol: str) -> tuple[Constraints, str]:
        """The constraints of the symbol and the unit of its prices."""

    async def quote(self, target: str, symbol: str, at: datetime) -> Quote | None:
        """The touch, read for ``at``."""

    def kept_since(self, symbol: str) -> datetime | None:
        """Since when 1-minute bars of the symbol are kept here; ``None`` without any."""

    def minutes(self, symbol: str, since: datetime, until: datetime) -> History:
        """Those bars, by their ends."""


def _parse_bar_time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ExecutionParam(
            f"the OHLCV store returned a non-string bar time ({type(value).__name__}).",
            details={"field": "history"},
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ExecutionParam(
            f"the OHLCV store returned an unreadable bar time ({exc}).",
            details={"field": "history", "value": str(value)},
        ) from None
    if parsed.tzinfo is None:
        raise ExecutionParam(
            "the OHLCV store returned a naive bar time.", details={"field": "history"}
        )
    return parsed.astimezone(UTC)


def _decimal_from_float(name: str, value: Any) -> Decimal:
    """A store float becomes a ``Decimal`` here and nowhere else (``repr`` round trip)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ExecutionParam(
            f"the OHLCV store returned {type(value).__name__} for {name}, not a number.",
            details={"field": "history"},
        )
    return Decimal(repr(value))


class CoreSource:
    """The production ``MarketSource`` over one ``ConnectorService`` and the OHLCV store."""

    def __init__(
        self,
        service: ConnectorService,
        settings: Settings,
        *,
        bar_interval: str = "1m",
        max_points: int = 1_000_000,
        max_quote_age_seconds: int | timedelta = 5,
    ) -> None:
        self.service = service
        self.settings = settings
        self.bar_interval = bar_interval
        self.max_points = max_points
        self.max_quote_age = max_quote_age(max_quote_age_seconds)

    async def constraints(self, target: str, symbol: str) -> Constraints:
        """The instrument's normalized constraints through the one derivation helper."""
        return (await self.instrument(target, symbol))[0]

    async def instrument(self, target: str, symbol: str) -> tuple[Constraints, str]:
        """The instrument's constraints and the unit of its prices, its ``quote``, in one read."""
        try:
            item = await self.service.instrument(target, symbol)
        except ConnectorConfigError as error:
            if error.details.get("field") != "symbol":
                raise
            raise ExecutionParam(
                f"symbol '{symbol}' is not an instrument of '{target}': {error}",
                details={"field": "symbol", "value": symbol},
            ) from None
        try:
            return Constraints.from_document(item), str(item.get("quote") or "")
        except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
            raise ExecutionParam(
                f"connector returned invalid constraints for {symbol} ({exc}).",
                details={"field": "instrument", "value": symbol},
            ) from None

    async def quote(self, target: str, symbol: str, at: datetime) -> Quote | None:
        """The touch of the venue as ``snapshot`` reads it."""
        return await self.service.quote(target, symbol, at=at)

    def kept_since(self, symbol: str) -> datetime | None:
        """The start of the first 1-minute bar of the symbol that is kept here, or ``None``."""
        firsts = [
            _parse_bar_time(series["first"])
            for series in ohlcv.catalog(self.settings)["series"]
            if (series["instrument"], series["interval"]) == (symbol, "1m") and series["rows"]
        ]
        return max(firsts) - _MINUTE if firsts else None

    def minutes(self, symbol: str, since: datetime, until: datetime) -> History:
        """The closed 1-minute bars that are kept here, from ``since`` to ``until``, unthinned."""
        try:
            frame = ohlcv.bars(
                self.settings,
                symbol,
                "1m",
                max_points=self.max_points,
                start=iso_z(since),
                end=iso_z(until),
            )
        except DataError:
            return ()
        return tuple(
            (at, _decimal_from_float("close", close), _decimal_from_float("volume", volume))
            for value, close, volume in zip(
                frame["datetime"], frame["close"], frame["volume"], strict=True
            )
            if (at := _parse_bar_time(value)) <= until
        )

    async def history(self, target: str, symbol: str, *, before: datetime) -> tuple[Bar, ...]:
        """Closed bars strictly before ``before``; an empty store is an empty profile."""
        try:
            frame = ohlcv.bars(
                self.settings,
                symbol,
                self.bar_interval,
                max_points=self.max_points,
                end=iso_z(before),
            )
        except DataError:
            return ()
        times = frame.get("datetime", [])
        closes = frame.get("close", [])
        volumes = frame.get("volume", [])
        if not (len(times) == len(closes) == len(volumes)):
            raise ExecutionParam(
                "the OHLCV store returned columns of different lengths.",
                details={"field": "history"},
            )
        bars: list[Bar] = []
        for at_value, close_value, volume_value in zip(times, closes, volumes, strict=True):
            bar_at = _parse_bar_time(at_value)
            if bar_at >= before:
                continue
            bars.append(
                (
                    bar_at,
                    _decimal_from_float("close", close_value),
                    _decimal_from_float("volume", volume_value),
                )
            )
        return tuple(bars)

    async def snapshot(self, target: str, symbol: str, at: datetime) -> Snapshot:
        """Constraints, the touch and the one reference price of that reading.

        The touch is read *for* ``at``: the service passes the reading to the connector, so a
        fresh touch is stamped at ``at`` instead of a second clock read (which would be
        milliseconds later and make ``Snapshot`` refuse a future quote). A cached touch keeps
        its older ``at``, so ``max_quote_age`` still refuses a stale quote; a quote stamped
        after ``at`` is still refused by ``Snapshot``.
        """
        constraints = await self.constraints(target, symbol)
        quote = await self.service.quote(target, symbol, at=at)
        reference: Decimal | None = None
        if _touch_is_valid(quote, at, self.max_quote_age):
            assert quote is not None  # noqa: S101 - _touch_is_valid proves it
            reference = quantize_tick((quote.bid + quote.ask) / Decimal("2"), constraints.tick_size)
        else:
            reference = await self._last_close(symbol, at)
        return Snapshot(
            at=at,
            constraints=constraints,
            quote=quote,
            history=(),
            reference_price=reference,
        )

    async def _last_close(self, symbol: str, at: datetime) -> Decimal | None:
        """The last closed bar's close before ``at``, or ``None`` when the store has none."""
        try:
            frame = ohlcv.bars(
                self.settings, symbol, self.bar_interval, max_points=10, end=iso_z(at)
            )
        except DataError:
            return None
        times = frame.get("datetime", [])
        closes = frame.get("close", [])
        if not times or len(times) != len(closes):
            return None
        bar_at = _parse_bar_time(times[-1])
        if bar_at >= at:
            return None
        return _decimal_from_float("close", closes[-1])


def max_quote_age(value: int | timedelta) -> timedelta:
    """The quote age as a ``timedelta``; an int is seconds and a float is refused."""
    if isinstance(value, (bool, float)):
        raise TypeError("max_quote_age_seconds must be an int or timedelta; floats are refused.")
    if isinstance(value, timedelta):
        age = value
    elif isinstance(value, int):
        age = timedelta(seconds=value)
    else:
        raise TypeError(
            f"max_quote_age_seconds must be an int or timedelta, got {type(value).__name__}."
        )
    if age <= timedelta(0):
        raise ValueError(f"max_quote_age_seconds must be > 0, got {age!r}.")
    return age


def _touch_is_valid(quote: Quote | None, at: datetime, max_age: timedelta) -> bool:
    """A usable touch: present, positive, not inverted and not older than the runtime allows."""
    return (
        quote is not None
        and quote.bid > 0
        and quote.ask > 0
        and quote.bid < quote.ask
        and (at - quote.at) <= max_age
    )


def quote_error_reason(quote: Quote | None, at: datetime, max_age: timedelta) -> str | None:
    """Why a snapshot has no usable touch, or ``None`` when it has one (Spec 35 section 9)."""
    if quote is None:
        return "missing"
    if quote.bid <= 0 or quote.ask <= 0 or quote.bid >= quote.ask:
        return "inverted"
    if (at - quote.at) > max_age:
        return "stale"
    return None
