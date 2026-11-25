"""Download jobs: plan, fetch with progress, write Parquet and a provenance sidecar (Spec 27)."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data as data_service
from vector_trading.services import ohlcv
from vector_trading.services.settings import Settings
from vector_trading.services.sources import Http, get_source
from vector_trading.services.sources.base import (
    INTERVAL_SECONDS,
    STORED,
    DownloadRequest,
    Quote,
    Source,
    StreamBar,
    clean,
    parse_day,
)

Progress = Callable[[float, str, dict[str, Any]], None]
MAX_SYMBOLS = 500
_SCHEMA: dict[str, Any] = {
    "datetime": pl.Datetime("us", "UTC"),
    "symbol": pl.String,
    "open": pl.Float64,
    "high": pl.Float64,
    "low": pl.Float64,
    "close": pl.Float64,
    "volume": pl.Float64,
}


def meta_path(settings: Settings, dataset_id: str) -> Path:
    if not data_service.ID_RE.match(dataset_id):
        raise ConfigError(f"dataset id '{dataset_id}' is invalid.")
    return settings.data_dir / f"{dataset_id}.meta.json"


def read_meta(settings: Settings, dataset_id: str) -> dict[str, Any] | None:
    """The provenance sidecar of a dataset, or ``None`` for a file that was not downloaded."""
    path = meta_path(settings, dataset_id)
    return json.loads(path.read_text()) if path.is_file() else None


def _source_meta(settings: Settings, dataset_id: str, what: str) -> dict[str, Any]:
    """The sidecar of a dataset that came from a source, or an error that says what to do."""
    meta = read_meta(settings, dataset_id)
    if meta is None or "source" not in meta:
        raise ConfigError(
            f"dataset '{dataset_id}' was not downloaded from a source (it is an upload, a merge "
            f"or a saved selection of the OHLCV store), so it has no source {what}. Download it "
            "again with the Download page."
        )
    return meta


def _utc(frame: pl.DataFrame) -> pl.DataFrame:
    """The ``datetime`` column as UTC microsecond datetimes (any stored form)."""
    column = frame["datetime"]
    if column.dtype == pl.String:
        column = column.str.to_datetime(time_zone="UTC")
    elif isinstance(column.dtype, pl.Datetime):
        column = (
            column.dt.replace_time_zone("UTC")
            if column.dtype.time_zone is None
            else column.dt.convert_time_zone("UTC")
        )
    elif column.dtype.is_integer():
        column = column.cast(pl.Datetime("ns")).dt.replace_time_zone("UTC")
    return frame.with_columns(column.cast(pl.Datetime("us", "UTC")).alias("datetime"))


def _request(source: Source, body: dict[str, Any]) -> DownloadRequest:
    symbols = list(dict.fromkeys(s.strip().upper() for s in body.get("symbols") or [] if s.strip()))
    if len(symbols) > MAX_SYMBOLS:
        raise ConfigError(f"at most {MAX_SYMBOLS} symbols per download, got {len(symbols)}.")
    now = datetime.now(UTC)
    market = source.market(body.get("market") or source.markets[0].id)
    scale = body.get("scale")
    if scale is not None and (not isinstance(scale, (int, float)) or scale <= 0):
        raise ConfigError(f"scale must be a positive number, got {scale!r}.")
    return DownloadRequest(
        source=source.id,
        market=market.id,
        symbols=symbols,
        interval=body.get("interval") or "1d",
        start=parse_day(body.get("start"), now - timedelta(days=365)),
        end=parse_day(body.get("end"), now),
        scale=float(scale) if scale else market.default_scale,
    )


def run_download(
    settings: Settings,
    body: dict[str, Any],
    cancel: Any = None,
    progress: Progress | None = None,
    log: Callable[[str], None] | None = None,
    http: Http | None = None,
) -> dict[str, Any]:
    """Download ``body`` (see Spec 27 section 4) into ``{dataset_id}.parquet``."""
    report: Progress = progress or (lambda percent, label, info: None)
    say = log or (lambda message: None)
    dataset_id = body.get("dataset_id") or ""
    if not data_service.ID_RE.match(dataset_id):
        raise ConfigError(
            f"dataset id '{dataset_id}' is invalid. Use letters, digits, '_', '-' or '.', "
            "starting with a letter or digit."
        )
    mode = body.get("mode", "replace")
    if mode not in ("replace", "merge"):
        raise ConfigError("mode must be 'replace' or 'merge'.")
    http = http or Http(cancel=cancel, log=say)
    source = get_source(body.get("source") or "", http)
    request = _request(source, body)
    chunks = source.plan(request)
    if "clamped_start" in request.extra:
        say(
            f"{source.name} keeps {request.interval} bars of these symbols back to "
            f"{request.extra['clamped_start'][:10]} only; starting there."
        )
    total = len(chunks)
    rows: dict[str, list[Any]] = {k: [] for k in _SCHEMA}
    seen: dict[str, int] = {}
    skipped: list[str] = []
    began = time.monotonic()
    scale = request.scale or 1.0
    closed = datetime.now(UTC)
    for done, chunk in enumerate(chunks):
        if cancel is not None:
            cancel.check()
        label = f"{chunk.symbol} {chunk.start:%Y-%m-%d}"
        report(
            100.0 * done / total * 0.95,
            label,
            {
                "chunks_done": done,
                "chunks_total": total,
                "rows": len(rows["close"]),
                "symbol": chunk.symbol,
            },
        )
        for bar in clean(source.fetch(chunk, request)):
            if bar.end > closed:
                continue  # a bar still forming is not data yet: its close would change (look-ahead)
            rows["datetime"].append(bar.end)
            rows["symbol"].append(chunk.symbol)
            rows["open"].append(bar.open * scale)
            rows["high"].append(bar.high * scale)
            rows["low"].append(bar.low * scale)
            rows["close"].append(bar.close * scale)
            rows["volume"].append(bar.volume)
            seen[chunk.symbol] = seen.get(chunk.symbol, 0) + 1
    for symbol in request.symbols:
        if symbol not in seen:
            skipped.append(symbol)
            say(f"{symbol}: no data for this period (unknown symbol, or not traded). Skipped.")
    if not seen:
        raise DataError(
            f"{source.name} returned no bars for {', '.join(request.symbols[:5])} between "
            f"{request.start:%Y-%m-%d} and {request.end:%Y-%m-%d}. Check the symbols, the market "
            "and the period."
        )
    report(
        96.0, "writing", {"chunks_done": total, "chunks_total": total, "rows": len(rows["close"])}
    )
    # Adjacent request windows can both return the boundary bar; keep one per (symbol, bar end).
    frame = pl.DataFrame(rows, schema=_SCHEMA).unique(
        subset=["symbol", "datetime"], keep="last", maintain_order=True
    )
    target = settings.data_dir / f"{dataset_id}.parquet"
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    previous = read_meta(settings, dataset_id)
    old: pl.DataFrame | None = None
    if mode == "merge" and target.is_file():
        old = _utc(data_service._read(target)).select(frame.columns).sort(["symbol", "datetime"])
        frame = pl.concat([old, frame]).unique(
            subset=["symbol", "datetime"], keep="last", maintain_order=True
        )
    frame = frame.sort(["symbol", "datetime"])
    changed = old is None or not frame.equals(old)
    if changed:
        # the Rust panel validator is the authority: refuse to store a file it would reject
        data_service.to_panel(frame)
        data_service.write_parquet_atomic(frame, target)
        data_service._PANELS.clear()
        ohlcv.ingest(
            settings,
            frame,
            source=source.id,
            market=request.market,
            interval=request.interval,
            suffix=source.market(request.market).suffix,
            scale=request.scale,
        )
    info = data_service.dataset_info(settings, dataset_id)
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta = {
        "id": dataset_id,
        "source": source.id,
        "market": request.market,
        "interval": request.interval,
        "symbols": sorted(
            set(request.symbols) - set(skipped) | set((previous or {}).get("symbols", []))
        )
        if mode == "merge"
        else sorted(seen),
        "scale": request.scale,
        "created": (previous or {}).get("created", now) if mode == "merge" else now,
        "updated": now,
        "request": {
            "start": request.start.isoformat(),
            "end": request.end.isoformat(),
            "symbols": request.symbols,
        },
        "skipped": skipped,
        "live": bool(body.get("live", (previous or {}).get("live", False))),
        "engine": _core.version(),
    }
    if changed or previous is None:
        data_service.write_text_atomic(meta_path(settings, dataset_id), json.dumps(meta, indent=2))
    report(100.0, "done", {"chunks_done": total, "chunks_total": total, "rows": frame.height})
    return {
        "dataset_id": dataset_id,
        "rows": info["rows"],
        "downloaded_rows": len(rows["close"]),
        "symbols": info["symbols"],
        "start": info["start"],
        "end": info["end"],
        "skipped": skipped,
        "size_bytes": info["size_bytes"],
        "live": meta["live"],
        "duration_ms": int((time.monotonic() - began) * 1000),
    }


def refresh_body(settings: Settings, dataset_id: str) -> dict[str, Any]:
    """The request that brings a downloaded dataset up to date (merge mode, from the last bar)."""
    meta = _source_meta(settings, dataset_id, "to refresh from")
    info = data_service.dataset_info(settings, dataset_id)
    last = parse_day(info["end"], datetime.now(UTC))
    return {
        "source": meta["source"],
        "market": meta["market"],
        "interval": meta["interval"],
        "symbols": meta["symbols"],
        "start": (last - timedelta(days=2)).isoformat(),
        "end": None,
        "scale": meta.get("scale"),
        "dataset_id": dataset_id,
        "mode": "merge",
        "live": meta.get("live", False),
    }


def _keys(settings: Settings, dataset_id: str) -> pl.DataFrame:
    return _utc(data_service._read(settings.data_dir / f"{dataset_id}.parquet"))


def poll_seconds(interval: str) -> float:
    """How often a live dataset is checked: four times per bar, between 15 s and 5 min."""
    return float(min(300, max(15, INTERVAL_SECONDS.get(interval, 60) // 4)))


def quotes(settings: Settings, dataset_id: str, http: Http | None = None) -> list[dict[str, Any]]:
    """The latest prices of the symbols of a downloaded dataset (the vendor's realtime snapshot)."""
    meta = _source_meta(settings, dataset_id, "for realtime prices")
    source = get_source(meta["source"], http)
    market = source.market(meta["market"])
    return [q.to_dict() for q in source.quotes(market, list(meta["symbols"])[:100])]


def _append_to_dataset(settings: Settings, dataset_id: str, frame: pl.DataFrame) -> int:
    """Merge bars (``datetime, symbol, open..volume``) into the file of a downloaded dataset
    (last write wins) and return the number of rows that were new or changed."""
    target = settings.data_dir / f"{dataset_id}.parquet"
    old = _utc(data_service._read(target)).select(frame.columns).sort(["symbol", "datetime"])
    merged = (
        pl.concat([old, frame])
        .unique(subset=["symbol", "datetime"], keep="last", maintain_order=True)
        .sort(["symbol", "datetime"])
    )
    if merged.equals(old):
        return 0
    data_service.to_panel(merged)  # the Rust panel validator is the authority
    data_service.write_parquet_atomic(merged, target)
    data_service._PANELS.clear()
    return merged.height - old.height or 1


def run_stream(
    settings: Settings,
    dataset_id: str,
    meta: dict[str, Any],
    source: Source,
    cancel: Any,
    emit: Callable[[str, dict[str, Any]], None],
    log: Callable[[str], None] | None = None,
    flush_every: float = 1.0,
    quote_every: float = 5.0,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
    max_batches: int | None = None,
) -> dict[str, Any]:
    """Keep a downloaded dataset current from the vendor's realtime stream (Spec 27 section 5.2).

    Updates arrive as a list (the buffer): a bar is re-sent on every trade of its period, so the
    buffer keeps the latest update per bar. Once a bar's period is over it is **closed**: closed
    bars go to the Rust store in one call (a late correction of an older bar replaces it there)
    and into the dataset file, and a ``bar`` event reports them; a bar still forming is never
    stored. ``quote`` events carry the latest prices. A broken link is retried; five failures in
    a row end the feed."""
    from vector_trading.services.sources.mqtt import MqttError

    say = log or (lambda message: None)
    market = source.market(meta["market"])
    interval = meta["interval"]
    symbols = list(meta["symbols"])
    scale = meta.get("scale") or 1.0
    buffer: dict[tuple[str, datetime], StreamBar] = {}
    latest: dict[str, StreamBar] = {}
    first_prices: dict[str, float] = {}
    total_new = 0
    failures = 0
    batches = 0
    last_flush = last_quote = time.monotonic()

    def flush() -> None:
        nonlocal total_new
        now = clock()
        done = [k for k, u in buffer.items() if u.bar.end <= now]
        if not done:
            return
        rows: dict[str, list[Any]] = {k: [] for k in _SCHEMA}
        for key in sorted(done, key=lambda k: (k[1], k[0])):
            update = buffer.pop(key)
            for bar in clean([update.bar]):
                rows["datetime"].append(bar.end)
                rows["symbol"].append(update.symbol)
                rows["open"].append(bar.open * scale)
                rows["high"].append(bar.high * scale)
                rows["low"].append(bar.low * scale)
                rows["close"].append(bar.close * scale)
                rows["volume"].append(bar.volume)
        if not rows["close"]:
            return
        frame = pl.DataFrame(rows, schema=_SCHEMA)
        stored = ohlcv.ingest_columns(
            settings,
            {"datetime": rows["datetime"], **{k: rows[k] for k in _SCHEMA if k != "datetime"}},
            source=meta["source"],
            market=meta["market"],
            interval=interval,
            suffix=market.suffix,
            scale=meta.get("scale"),
        )
        added = _append_to_dataset(settings, dataset_id, frame)
        if not (stored or added):
            return
        total_new += added
        newest = frame["datetime"].max()
        emit(
            "bar",
            {
                "dataset_id": dataset_id,
                "new_bars": added,
                "last": newest.strftime("%Y-%m-%dT%H:%M:%SZ"),  # type: ignore[union-attr]
                "bars": [
                    {**r, "datetime": r["datetime"].strftime("%Y-%m-%dT%H:%M:%SZ")}
                    for r in frame.tail(200).to_dicts()
                ],
            },
        )

    def quote() -> None:
        out = []
        for symbol, update in sorted(latest.items()):
            opened = first_prices.get(symbol) or update.bar.open
            change = 100.0 * (update.bar.close - opened) / opened if opened else 0.0
            out.append(
                Quote(
                    symbol,
                    update.bar.close * scale,
                    change,
                    update.bar.volume,
                    clock(),
                    "",
                ).to_dict()
            )
        if out:
            emit("quote", {"dataset_id": dataset_id, "quotes": out})

    while True:
        cancel.check()
        try:
            for batch in source.stream(market, symbols, interval, cancel):
                failures = 0
                batches += 1
                for update in batch:
                    buffer[(update.symbol, update.bar.end)] = update
                    if (
                        update.symbol not in latest
                        or update.bar.end >= latest[update.symbol].bar.end
                    ):
                        latest[update.symbol] = update
                    first_prices.setdefault(update.symbol, update.bar.open)
                if time.monotonic() - last_flush >= flush_every:
                    flush()
                    last_flush = time.monotonic()
                if time.monotonic() - last_quote >= quote_every:
                    quote()
                    last_quote = time.monotonic()
                if max_batches is not None and batches >= max_batches:
                    flush()
                    return {"dataset_id": dataset_id, "batches": batches, "new_bars": total_new}
            raise MqttError("the stream ended.")
        except (MqttError, DataError) as exc:
            failures += 1
            say(f"live stream failed ({failures}/5): {exc}")
            if failures >= 5:
                raise
            for _ in range(min(30, 2**failures)):
                cancel.check()
                sleep(1.0)


def run_live(
    settings: Settings,
    dataset_id: str,
    cancel: Any,
    emit: Callable[[str, dict[str, Any]], None],
    log: Callable[[str], None] | None = None,
    http: Http | None = None,
    poll: float | None = None,
    max_polls: int | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Keep a downloaded dataset current until cancelled (Spec 27 section 5.1).

    Each poll merges the bars that closed since the last one into the Parquet file and emits a
    ``bar`` event with them, then a ``quote`` event with the latest prices. A network error is
    logged and retried at the next poll; five in a row end the feed."""
    say = log or (lambda message: None)
    meta = _source_meta(settings, dataset_id, "to keep live")
    pushed = get_source(meta["source"], http)
    if pushed.streams:
        return run_stream(settings, dataset_id, meta, pushed, cancel, emit, say)
    wait = max(1.0, poll if poll is not None else poll_seconds(meta["interval"]))
    failures = 0
    polls = 0
    total_new = 0
    while True:
        cancel.check()
        try:
            before = _keys(settings, dataset_id).select("symbol", "datetime")
            body = refresh_body(settings, dataset_id)
            run_download(settings, body, cancel=cancel, log=say, http=http)
            after = _keys(settings, dataset_id)
            new = after.join(before, on=["symbol", "datetime"], how="anti").sort("datetime")
            if new.height:
                total_new += new.height
                emit(
                    "bar",
                    {
                        "dataset_id": dataset_id,
                        "new_bars": new.height,
                        "last": new["datetime"].max().strftime("%Y-%m-%dT%H:%M:%SZ"),  # type: ignore[union-attr]
                        "bars": [
                            {**r, "datetime": r["datetime"].strftime("%Y-%m-%dT%H:%M:%SZ")}
                            for r in new.tail(200).to_dicts()
                        ],
                    },
                )
            emit("quote", {"dataset_id": dataset_id, "quotes": quotes(settings, dataset_id, http)})
            failures = 0
        except DataError as exc:
            failures += 1
            say(f"live update failed ({failures}/5): {exc}")
            if failures >= 5:
                raise
        polls += 1
        if max_polls is not None and polls >= max_polls:
            return {"dataset_id": dataset_id, "polls": polls, "new_bars": total_new}
        remaining = wait
        while remaining > 0:
            cancel.check()
            sleep(min(1.0, remaining))
            remaining -= 1.0


def sync_ohlcv(settings: Settings) -> dict[str, Any]:
    """Put every downloaded dataset into the OHLCV store (for files downloaded before the store
    existed). Safe to repeat: a bar already stored is replaced by itself."""
    added = 0
    done: list[str] = []
    skipped: list[str] = []
    for sidecar in sorted(settings.data_dir.glob("*.meta.json")):
        meta = json.loads(sidecar.read_text())
        dataset_id = sidecar.name.removesuffix(".meta.json")
        target = settings.data_dir / f"{dataset_id}.parquet"
        if "source" not in meta or not target.is_file():
            continue
        if meta["interval"] not in STORED:
            skipped.append(dataset_id)  # the store keeps 1m and 1d only
            continue
        market = get_source(meta["source"]).market(meta["market"])
        added += ohlcv.ingest(
            settings,
            _utc(data_service._read(target)).select(list(_SCHEMA)),
            source=meta["source"],
            market=meta["market"],
            interval=meta["interval"],
            suffix=market.suffix,
            scale=meta.get("scale"),
        )
        done.append(dataset_id)
    return {"datasets": done, "rows_added": added, "skipped": skipped}
