"""The source interface and the HTTP layer shared by every vendor (Spec 27 section 3)."""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.intervals import INTERVAL_SECONDS as INTERVAL_SECONDS  # re-exported
from vector_trading.intervals import STORED as STORED  # re-exported
from vector_trading.lazy import httpx
from vector_trading.lazy import polars as pl
from vector_trading.product import PUBLIC_REPOSITORY
from vector_trading.version import __version__

USER_AGENT = f"vth/{__version__} (research; +https://github.com/{PUBLIC_REPOSITORY})"

#: The source contract this core implements (Spec 41 section 3). A package declares the revision
#: it was written against as ``Source.contract_revision``; core refuses one outside this range.
SOURCE_CONTRACT_REVISION = 1
SOURCE_MIN_CONTRACT_REVISION = 1

#: The one dataset format a download writes (Spec 27 sections 2 and 10.2): built by
#: :func:`dataset_schema` on first use, so importing this module does not import polars.
DATASET_SCHEMA: dict[str, Any]


def dataset_schema() -> dict[str, Any]:
    """``DATASET_SCHEMA``, built once."""
    if "DATASET_SCHEMA" not in globals():
        globals()["DATASET_SCHEMA"] = {
            "datetime": pl.Datetime("ns", "UTC"),
            "symbol": pl.String,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
        }
    schema: dict[str, Any] = globals()["DATASET_SCHEMA"]
    return schema


def __getattr__(name: str) -> Any:
    if name == "DATASET_SCHEMA":
        return dataset_schema()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


#: The Vietnamese markets: their time zone and the end of the last session of their profiles.
#: UPCOM trades until 15:00, the other markets until 14:45.
VN_TIMEZONE = "Asia/Ho_Chi_Minh"
VN_CLOSE, VN_UPCOM_CLOSE = "14:45", "15:00"


@dataclass(frozen=True)
class Market:
    """A group of instruments a source can serve."""

    id: str
    name: str
    kind: str  # "stock" | "etf" | "future" | "index" | "crypto" | "any"
    currency: str
    timezone: str
    intervals: tuple[str, ...]
    domestic: bool = False  # a Vietnamese market
    tradable: bool = True  # False: data only (an index cannot be traded)
    default_scale: float | None = None
    description: str = ""
    profile: str | None = None  # the built-in profile that fits this market
    suffix: str = ""  # added to a symbol to name its instrument when markets share symbols
    close: str = "24:00"  # when its trading day ends: ``HH:MM`` in ``timezone``

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "currency": self.currency,
            "timezone": self.timezone,
            "intervals": list(self.intervals),
            "domestic": self.domestic,
            "tradable": self.tradable,
            "default_scale": self.default_scale,
            "description": self.description,
            "profile": self.profile,
            "suffix": self.suffix,
        }


def daily_end(day: date, timezone: str, close: str) -> datetime:
    """The end in UTC of the daily bar of ``day``: the close of that day, ``HH:MM`` in
    ``timezone`` (``24:00`` is the midnight that ends the day)."""
    if close == "24:00":
        day, close = day + timedelta(days=1), "00:00"
    utc = _core.schedule_local_to_utc(f"{day.isoformat()}T{close}:00", timezone)
    return datetime.fromisoformat(utc.replace("Z", "+00:00"))


@dataclass(frozen=True)
class Group:
    """A named basket of symbols (for example VN30)."""

    id: str
    name: str
    count: int | None = None


@dataclass(frozen=True)
class SymbolInfo:
    symbol: str
    name: str = ""
    exchange: str = ""
    kind: str = "stock"
    tradable: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "name": self.name,
            "exchange": self.exchange,
            "kind": self.kind,
            "tradable": self.tradable,
        }


@dataclass(frozen=True)
class Ranked:
    """A symbol of a market's ranking, with its traded value of the last 24 hours in the quote
    currency, or ``None`` where the source serves none."""

    symbol: str
    name: str = ""
    value_per_day: float | None = None


def traded_value(*numbers: Any) -> float | None:
    """The product of a vendor's numbers, ``None`` when one is missing, not a number, negative
    or not finite."""
    value = 1.0
    for number in numbers:
        try:
            value *= float(number) if not isinstance(number, bool) else math.nan
        except (TypeError, ValueError, OverflowError):
            return None
        if not (math.isfinite(value) and value >= 0):
            return None
    return value


def by_value(listed: Iterable[SymbolInfo], values: Mapping[str, float | None]) -> list[Ranked]:
    """The tradable symbols of ``listed``, the largest traded value first; symbols without a
    value follow, by name. A symbol listed twice counts once."""
    found = {i.symbol: Ranked(i.symbol, i.name, values.get(i.symbol)) for i in listed if i.tradable}
    return sorted(
        found.values(),
        key=lambda r: (r.value_per_day is None, -(r.value_per_day or 0.0), r.symbol),
    )


@dataclass(frozen=True)
class Chunk:
    """One request of a download: the progress unit."""

    symbol: str
    start: datetime
    end: datetime


@dataclass(frozen=True)
class Bar:
    """A normalized bar; ``end`` is the bar **end** in UTC."""

    end: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class StreamBar:
    """One realtime update of a bar: the bar so far (``bar.end`` is its end, in UTC). A bar is
    re-sent on every trade until its period ends, and again if the vendor corrects it."""

    symbol: str
    interval: str
    bar: Bar


@dataclass(frozen=True)
class Quote:
    """The latest price of a symbol (realtime, from the vendor's snapshot)."""

    symbol: str
    price: float
    change_pct: float = 0.0
    volume: float = 0.0
    at: datetime | None = None
    session: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "price": self.price,
            "change_pct": self.change_pct,
            "volume": self.volume,
            "at": self.at.strftime("%Y-%m-%dT%H:%M:%SZ") if self.at else None,
            "session": self.session,
        }


@dataclass
class DownloadRequest:
    source: str
    market: str
    symbols: list[str]
    interval: str
    start: datetime
    end: datetime
    scale: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def parse_day(value: str | None, default: datetime) -> datetime:
    """A date or ISO datetime (UTC) as an aware datetime; ``None`` gives ``default``."""
    if not value:
        return default
    try:
        text = value.replace("Z", "+00:00")
        parsed = (
            datetime.fromisoformat(text)
            if "T" in text or " " in text
            else datetime.combine(date.fromisoformat(text), datetime.min.time())
        )
    except ValueError as exc:
        raise ConfigError(
            f"'{value}' is not a date. Use YYYY-MM-DD or an ISO datetime such as 2024-03-01T00:00:00Z."
        ) from exc
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def windows(start: datetime, end: datetime, span: timedelta) -> list[tuple[datetime, datetime]]:
    """Consecutive windows of at most ``span`` covering ``[start, end]``."""
    out: list[tuple[datetime, datetime]] = []
    cursor = start
    while cursor < end:
        out.append((cursor, min(end, cursor + span)))
        cursor += span
    return out or [(start, end)]


class Http:
    """A small client: retries 429 and 5xx with exponential back-off, honours ``Retry-After``,
    spaces requests, and lets a job's cancel token interrupt between requests."""

    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        min_delay: float = 0.0,
        retries: int = 4,
        cancel: Any = None,
        log: Callable[[str], None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(30.0, connect=10.0),
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            follow_redirects=True,
        )
        self._min_delay = min_delay
        self._retries = retries
        self._cancel = cancel
        self._log = log or (lambda message: None)
        self._sleep = sleep
        self._last = 0.0

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        retry_statuses: tuple[int, ...] = (429, 500, 502, 503, 504),
        stop_retry: Callable[[httpx.Response], bool] | None = None,
        min_delay: float = 0.0,
        rate_limit_delay: float = 0.0,
    ) -> Any:
        """Send an HTTP request and decode JSON; raises ``DataError`` when it keeps failing."""
        for attempt in range(self._retries + 1):
            if self._cancel is not None:
                self._cancel.check()
            wait = max(self._min_delay, min_delay) - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
            self._last = time.monotonic()
            try:
                response = self._client.request(method, url, params=params, json=json_body)
            except httpx.TransportError as exc:
                if attempt == self._retries:
                    raise DataError(
                        f"cannot reach {httpx.URL(url).host}: {exc}. Check the network and retry."
                    ) from exc
                self._pause(attempt, None, f"network error ({type(exc).__name__})")
                continue
            if response.status_code in retry_statuses and not (stop_retry and stop_retry(response)):
                if attempt == self._retries:
                    hint = (
                        "Wait a few minutes (rate limit) and retry."
                        if response.status_code == 429
                        else "The server returned a temporary error; retry later."
                    )
                    raise DataError(
                        f"{httpx.URL(url).host} answered {response.status_code} "
                        f"{self._retries + 1} times. {hint}"
                    )
                self._pause(
                    attempt,
                    response.headers.get("Retry-After"),
                    f"HTTP {response.status_code}",
                    rate_limit_delay * 2**attempt if response.status_code == 429 else 0.0,
                )
                continue
            if response.status_code == 404:
                raise NotFound(url)
            if response.status_code >= 400:
                raise DataError(
                    f"{httpx.URL(url).host} answered {response.status_code}: {response.text[:200]}"
                )
            try:
                return response.json()
            except ValueError as exc:
                raise DataError(
                    f"{httpx.URL(url).host} returned something that is not JSON."
                ) from exc
        raise DataError("unreachable")  # pragma: no cover

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        *,
        min_delay: float = 0.0,
        rate_limit_delay: float = 0.0,
    ) -> Any:
        """GET and decode JSON; raises ``DataError`` with the vendor's status when it keeps failing.

        A vendor with a strict limit sets ``min_delay`` (spacing for this request, even on a client
        shared with other sources) and ``rate_limit_delay`` (the first pause after a 429, doubled
        on each retry).
        """
        return self._request_json(
            "GET", url, params=params, min_delay=min_delay, rate_limit_delay=rate_limit_delay
        )

    def post_json(
        self,
        url: str,
        body: Any = None,
        *,
        params: dict[str, Any] | None = None,
        retry_statuses: tuple[int, ...] = (429, 500, 502, 503, 504),
        stop_retry: Callable[[httpx.Response], bool] | None = None,
    ) -> Any:
        """POST JSON and decode JSON; raises ``DataError`` with the vendor's status on failure."""
        return self._request_json(
            "POST",
            url,
            params=params,
            json_body=body,
            retry_statuses=retry_statuses,
            stop_retry=stop_retry,
        )

    def _pause(
        self, attempt: int, retry_after: str | None, reason: str, at_least: float = 0.0
    ) -> None:
        try:
            delay = float(retry_after) if retry_after else 0.0
        except ValueError:
            delay = 0.0
        delay = min(max(delay, 0.5 * 2**attempt, at_least), 30.0)
        self._log(f"{reason}; retrying in {delay:.1f}s")
        self._sleep(delay)

    def close(self) -> None:
        self._client.close()


class NotFound(DataError):  # type: ignore[misc]
    """The vendor does not know the symbol (HTTP 404)."""

    def __init__(self, url: str) -> None:
        super().__init__(f"{url} was not found.")


class Source:
    """A data vendor. Subclasses fill the class attributes and implement ``plan`` and ``fetch``."""

    #: The source contract the class was written against (Spec 41 section 3); omitted means 1.
    contract_revision: int = SOURCE_CONTRACT_REVISION

    id: str = ""
    name: str = ""
    description: str = ""
    notes: tuple[str, ...] = ()
    markets: tuple[Market, ...] = ()
    min_delay: float = 0.0

    def __init__(self, http: Http | None = None) -> None:
        self.http = http or Http(min_delay=self.min_delay)

    def market(self, market_id: str) -> Market:
        for m in self.markets:
            if m.id == market_id:
                return m
        known = ", ".join(m.id for m in self.markets)
        raise ConfigError(f"source '{self.id}' has no market '{market_id}'. Markets: {known}.")

    def normalize_symbol(self, symbol: str) -> str:
        """Normalize a caller-supplied symbol for this source (default: uppercase)."""
        return symbol.strip().upper()

    def groups(self, market: Market) -> list[Group]:
        return []

    def symbols(
        self, market: Market, group: str | None = None, query: str | None = None, limit: int = 200
    ) -> list[SymbolInfo]:
        return []

    def rank(self, market: Market, http: Http) -> list[Ranked]:
        """The market's symbols as a default symbol list takes them, best first, read over
        ``http``; ``[]`` for a source that ranks none (Spec 27 section 15.3)."""
        return []

    def check(self, request: DownloadRequest) -> Market:
        """Validate a request against the market's intervals and the period."""
        market = self.market(request.market)
        if request.interval not in market.intervals:
            raise ConfigError(
                f"{self.id}/{market.id} does not serve interval '{request.interval}'. "
                f"Intervals: {', '.join(market.intervals)}."
            )
        if request.start >= request.end:
            raise ConfigError("the start date must be before the end date.")
        if not request.symbols:
            raise ConfigError("choose at least one symbol.")
        return market

    def quotes(self, market: Market, symbols: list[str]) -> list[Quote]:
        """The latest price of each symbol. The default reads the close of the newest
        finest-interval bar of the last days; vendors with a snapshot endpoint override it."""
        now = datetime.now(UTC)
        interval = market.intervals[0]
        out: list[Quote] = []
        for symbol in symbols:
            request = DownloadRequest(
                self.id, market.id, [symbol], interval, now - timedelta(days=4), now
            )
            scale = market.default_scale or 1.0
            bars: list[Bar] = []
            try:
                for chunk in self.plan(request):
                    bars += self.fetch(chunk, request)
            except NotFound:
                continue
            bars = [b for b in clean(bars) if b.end <= now]
            if bars:
                first = bars[-2].close if len(bars) > 1 else bars[-1].open
                last = bars[-1]
                change = 100.0 * (last.close - first) / first if first else 0.0
                out.append(Quote(symbol, last.close * scale, change, last.volume, last.end, ""))
        return out

    #: Whether the vendor pushes bars (``stream``) instead of being polled.
    streams: bool = False

    def stream(
        self, market: Market, symbols: list[str], interval: str, cancel: Any
    ) -> Iterator[list[StreamBar]]:
        """Realtime bars of ``symbols`` as lists of updates (several per list when they arrive
        together), until ``cancel`` is set or the link breaks. Prices are in the units of a
        download (already multiplied by the market's factor, not by ``scale``)."""
        raise NotImplementedError

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        raise NotImplementedError

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list[Bar]:
        raise NotImplementedError

    def load(self, request: DownloadRequest, cancel: Any = None) -> pl.DataFrame:
        """The request as one dataset frame (Spec 41 section 2.1).

        The default runs ``plan`` and ``fetch``, drops the bars still forming, and gives the
        columns of ``DATASET_SCHEMA`` sorted by ``(symbol, datetime)`` with unique
        ``(symbol, datetime)``; prices are multiplied by ``request.scale`` (else the market's
        default scale). ``cancel`` is checked before every chunk. A source may override ``load``
        and must return the same frame."""
        market = self.check(request)
        scale = request.scale or market.default_scale or 1.0
        closed = datetime.now(UTC)
        rows: list[tuple[str, Bar]] = []
        for chunk in self.plan(request):
            if cancel is not None:
                cancel.check()
            bars = self.fetch(chunk, request)
            _require_aware(chunk.symbol, bars)
            rows += [(chunk.symbol, bar) for bar in bars if bar.end <= closed]
        return bars_frame(rows, scale)


def _require_aware(symbol: str, bars: Iterable[Bar]) -> None:
    if any(bar.end.tzinfo is None for bar in bars):
        raise DataError(f"a bar end of {symbol} is not timezone-aware; use UTC.")


def bars_frame(rows: Iterable[tuple[str, Bar]], scale: float = 1.0) -> pl.DataFrame:
    """The bars of ``(symbol, bar)`` pairs as the dataset format (``DATASET_SCHEMA``).

    Bars are made acceptable first (``clean``); two bars of one symbol and end keep the later one.
    Prices are multiplied by ``scale``, volume is not."""
    kept: dict[tuple[str, datetime], Bar] = {}
    for symbol, bar in rows:
        _require_aware(symbol, [bar])
        for good in clean([bar]):
            kept[symbol, good.end] = good
    ordered = sorted(kept)
    return pl.DataFrame(
        {
            "datetime": [end for _, end in ordered],
            "symbol": [symbol for symbol, _ in ordered],
            "open": [kept[k].open * scale for k in ordered],
            "high": [kept[k].high * scale for k in ordered],
            "low": [kept[k].low * scale for k in ordered],
            "close": [kept[k].close * scale for k in ordered],
            "volume": [kept[k].volume for k in ordered],
        },
        schema=dataset_schema(),
    )


def clean(bars: list[Bar]) -> list[Bar]:
    """Make bars acceptable to the panel validator: drop bars with a non-positive price (vendors
    send placeholders for halted days), widen ``high`` and ``low`` to contain open and close (float
    noise in adjusted data), sort by end time and drop duplicate times."""
    out: dict[datetime, Bar] = {}
    for b in bars:
        if min(b.open, b.high, b.low, b.close) <= 0:
            continue
        out[b.end] = Bar(
            b.end,
            b.open,
            max(b.high, b.open, b.close),
            min(b.low, b.open, b.close),
            b.close,
            max(b.volume, 0.0),
        )
    return [out[k] for k in sorted(out)]
