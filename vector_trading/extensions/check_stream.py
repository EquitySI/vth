"""``CON-STREAM`` of the community checker (``check_contract``, Spec 41 section 2.2).

A data source that pushes bars (``streams = True``) records what its ``stream`` yields in
``tests/fixtures/check.json``, next to the fixture request and responses::

    "stream": [[{"symbol", "interval", "end", "open", "high", "low", "close", "volume"}, ...], ...]

one list per batch, as ``stream`` yields them, ``end`` an ISO datetime (UTC when it names no zone).
After the fixture load passes ``CON-FRAME``, the checker writes its frame as a dataset in a
temporary home, never the person's, and replays the batches through the core's ``append_bars``, one
call per batch with ``now`` at the latest ``end`` seen so far, as a running stream appends. The
recorded updates are data: the source's ``stream`` is never called, so the check opens no link.
A source with ``streams = False`` may record a stream too, and it is replayed the same way.

``CON-POLL`` (:func:`poll_problems`) is the other half: a source that polls instead of pushing says
how long it waits between two polls.
"""

from __future__ import annotations

import math
import tempfile
from datetime import UTC, datetime
from typing import Any, Final

from vector_trading.errors import VectorTradingError
from vector_trading.extensions.contracts import (
    Bar,
    DownloadRequest,
    Source,
    StreamBar,
    append_bars,
)
from vector_trading.services.sources.base import POLL_MAX_SECONDS, POLL_MIN_SECONDS

__all__ = ["STREAM_DATASET", "poll_problems", "replay_stream"]

#: The id of the temporary dataset the replay writes into.
STREAM_DATASET: Final = "check-stream"
_FIELDS: Final = ("symbol", "interval", "end", "open", "high", "low", "close", "volume")
_PRICES: Final = ("open", "high", "low", "close", "volume")
_PROBLEMS_MAX: Final = 10


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _update(raw: Any, where: str, request: DownloadRequest) -> StreamBar | str:
    """One recorded update, or the problem that keeps it out."""
    if not isinstance(raw, dict) or sorted(raw) != sorted(_FIELDS):
        return f"{where} is not an object of exactly {', '.join(_FIELDS)}."
    if raw["symbol"] not in request.symbols:
        return f"{where} is for {raw['symbol']!r}, a symbol the request does not name."
    if raw["interval"] != request.interval:
        return f"{where} has interval {raw['interval']!r}; the request's is {request.interval}."
    try:
        end = datetime.fromisoformat(str(raw["end"]))
    except ValueError:
        return f"{where} has end {raw['end']!r}, which is not an ISO datetime."
    numbers = [_number(raw[key]) for key in _PRICES]
    if any(n is None for n in numbers):
        return f"{where} has a price or volume that is not a number."
    values = [n for n in numbers if n is not None]
    end = end if end.tzinfo else end.replace(tzinfo=UTC)
    bar = Bar(end.astimezone(UTC), values[0], values[1], values[2], values[3], values[4])
    return StreamBar(str(raw["symbol"]), str(raw["interval"]), bar)


def _batches(stream: Any, request: DownloadRequest) -> tuple[list[list[StreamBar]], list[str]]:
    if not isinstance(stream, list) or not stream:
        return [], ["stream is not a non-empty list of update lists."]
    out: list[list[StreamBar]] = []
    problems: list[str] = []
    for n, batch in enumerate(stream):
        if not isinstance(batch, list) or not batch:
            problems.append(f"stream[{n}] is not a non-empty list of updates.")
            continue
        updates = []
        for m, raw in enumerate(batch):
            found = _update(raw, f"stream[{n}][{m}]", request)
            if isinstance(found, str):
                problems.append(found)
            else:
                updates.append(found)
        out.append(updates)
    return out, problems


def _replay(frame: Any, batches: list[list[StreamBar]]) -> list[str]:
    from vector_trading.extensions import testing
    from vector_trading.services import data as data_service
    from vector_trading.services.settings import load_settings

    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="vth-check-stream-") as home:
        settings = load_settings({"VT_HOME": home}).ensure()
        target = settings.data_dir / f"{STREAM_DATASET}.parquet"
        frame.write_parquet(target)
        written = 0
        now: datetime | None = None
        for n, batch in enumerate(batches):
            latest = max(update.bar.end for update in batch)
            now = latest if now is None else max(now, latest)
            try:
                written += append_bars(STREAM_DATASET, batch, settings=settings, now=now)
            except VectorTradingError as exc:
                problems.append(f"append_bars refused stream[{n}]: {type(exc).__name__}: {exc}")
        if problems:
            return problems
        if not written:
            return [
                "the replay wrote no row: append_bars dropped every update (a bar before the "
                "fixture load's first bar, or a non-positive, NaN or infinite price)."
            ]
        after = data_service._read(target).sort("symbol", "datetime")
    return [f"after the replay, the dataset {p}" for p in testing.check_frame(after)]


def replay_stream(stream: Any, request: DownloadRequest, frame: Any, *, streams: bool) -> list[str]:
    """The problems of replaying ``stream`` (the ``stream`` of ``check.json``, ``None`` when it
    has none) on ``frame``, the fixture load of ``request``; ``streams`` is the source's flag."""
    if stream is None:
        if not streams:
            return []
        return [
            "streams is True but tests/fixtures/check.json records no stream: add what stream "
            "yields as a list of update lists."
        ]
    batches, problems = _batches(stream, request)
    if problems:
        return problems[:_PROBLEMS_MAX]
    return _replay(frame, batches)[:_PROBLEMS_MAX]


def poll_problems(source: Source, modes: tuple[str, ...] | None) -> list[str]:
    """What breaks ``CON-POLL``: ``modes`` are the manifest's, ``None`` when it declares none (a
    package released before the field, which core polls at its own pace)."""
    if modes is None:
        return []
    if set(modes) != set(source.modes):
        return [
            f"the manifest declares modes {', '.join(sorted(modes))} and the source class "
            f"{', '.join(sorted(source.modes))}; name the same modes in both."
        ]
    if "realtime" not in modes or source.streams:
        return []
    problems = []
    for interval in dict.fromkeys(i for market in source.markets for i in market.intervals):
        try:
            seconds = source.poll_seconds(interval)
        except Exception as exc:  # the author's code: any failure is a finding
            problems.append(f"poll_seconds({interval!r}) raised {type(exc).__name__}: {exc}")
            continue
        number = _number(seconds)
        if number is None or not (
            math.isfinite(number) and POLL_MIN_SECONDS <= number <= POLL_MAX_SECONDS
        ):
            problems.append(
                f"poll_seconds({interval!r}) gives {seconds!r}: a source that is polled declares "
                f"the seconds between two polls, {POLL_MIN_SECONDS:g} to {POLL_MAX_SECONDS:g}."
            )
    return problems[:_PROBLEMS_MAX]
