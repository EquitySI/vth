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
from vector_trading.services.settings import Settings
from vector_trading.services.sources import Http, get_source
from vector_trading.services.sources.base import DownloadRequest, Source, clean, parse_day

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
            f"{source.name} serves intraday bars for about the last month only; starting at "
            f"{request.extra['clamped_start'][:10]}."
        )
    total = len(chunks)
    rows: dict[str, list[Any]] = {k: [] for k in _SCHEMA}
    seen: dict[str, int] = {}
    skipped: list[str] = []
    began = time.monotonic()
    scale = request.scale or 1.0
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
    if mode == "merge" and target.is_file():
        old = _utc(data_service._read(target))
        frame = pl.concat([old.select(frame.columns), frame]).unique(
            subset=["symbol", "datetime"], keep="last", maintain_order=True
        )
    frame = frame.sort(["symbol", "datetime"])
    # the Rust panel validator is the authority: refuse to store a file it would reject
    data_service.to_panel(frame)
    frame.write_parquet(target)
    data_service._PANELS.clear()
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
        "engine": _core.version(),
    }
    meta_path(settings, dataset_id).write_text(json.dumps(meta, indent=2))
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
        "duration_ms": int((time.monotonic() - began) * 1000),
    }


def refresh_body(settings: Settings, dataset_id: str) -> dict[str, Any]:
    """The request that brings a downloaded dataset up to date (merge mode, from the last bar)."""
    meta = read_meta(settings, dataset_id)
    if meta is None:
        raise ConfigError(
            f"dataset '{dataset_id}' was not downloaded by this application, so it has no "
            "source to refresh from. Download it again with the Download page."
        )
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
    }
