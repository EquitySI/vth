"""What a download would do, before it runs: ``vth data download --check`` (UX11-08).

``plan`` takes the body of ``downloads.run_download`` and answers, from this machine only, what the
dataset already ``held`` of the requested symbols (with each one's first and last bar and its
rows), what is ``missing``, the ``requests`` the download would make (one per leg, with its chunks:
the progress unit of the job), an upper bound of the ``rows`` it would fetch (one bar per interval
of each chunk, before closed days) and every ``refusal`` the download would meet, by field. It
writes nothing: no dataset, no sidecar, no symbol list, no bar store and no job state. Its sources
get an HTTP client that refuses every request, so a step that would need the network (a market
whose symbol list is not on this machine yet) is a refusal, never a request.

``missing_only`` keeps the symbols the dataset does not hold; ``missing_body`` gives the body of
the download that fetches just those, merged into the dataset (``--missing-only``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import polars as pl

from vector_trading.errors import ConfigError, DataError
from vector_trading.intervals import INTERVAL_SECONDS
from vector_trading.services import data as data_service
from vector_trading.services import data_read, downloads, markets, symbol_lists
from vector_trading.services.settings import Settings
from vector_trading.services.sources import Http, get_source

__all__ = ["missing_body", "offline_http", "plan"]

_LEG_FIELDS = ("source", "market", "symbols", "symbol_map", "symbol_template", "scale", "start")


def offline_http() -> Http:
    """An HTTP client that sends nothing: every request fails with a ``DataError``."""

    def refuse(request: httpx.Request) -> httpx.Response:
        raise DataError(
            f"the check reads this machine only; the download would ask {request.url.host}"
        )

    return Http(transport=httpx.MockTransport(refuse), retries=0)


def _stamp(value: datetime) -> str:
    moment = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def held(settings: Settings, dataset_id: str) -> dict[str, dict[str, Any]]:
    """Each symbol the dataset's file holds: ``{symbol, start, end, rows}``, by symbol."""
    target = settings.data_dir / f"{dataset_id}.parquet"
    if not target.is_file():
        return {}
    try:
        with target.open("rb") as handle:
            scan = data_read.scanned(target, handle)
        frame = (
            scan.group_by("symbol")
            .agg(
                pl.col("datetime").min().alias("start"),
                pl.col("datetime").max().alias("end"),
                pl.len().alias("rows"),
            )
            .sort("symbol")
            .collect()
        )
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise DataError(f"cannot read the dataset {dataset_id}: {exc}") from exc
    return {
        str(symbol): {"symbol": str(symbol), "start": _stamp(a), "end": _stamp(b), "rows": n}
        for symbol, a, b, n in frame.iter_rows()
    }


def _by_list(settings: Settings, body: dict[str, Any]) -> dict[str, Any]:
    """The legs of a market's dataset from its symbol list on this machine (never ranked here)."""
    dataset_id = body["dataset_id"]
    market_id, bar = markets.parse_dataset_id(dataset_id)
    if body.get("interval") not in (None, bar):
        raise ConfigError(f"'{dataset_id}' holds {bar} bars. Leave the interval out or give {bar}.")
    market = markets.get(market_id)
    entries = symbol_lists.entries(settings, market_id, None)
    if not entries:
        raise ConfigError(
            f"the symbol list of {market_id} is not on this machine yet: open the market's list "
            "once (vth data lists show) or download without --check."
        )
    legs = [
        {"source": market.broker, "market": source_market, "symbols": symbols}
        for source_market in market.source_markets
        if (symbols := [e["symbol"] for e in entries if e["source_market"] == source_market])
    ]
    rest = {k: body.get(k) for k in ("dataset_id", "start", "end", "mode")}
    return {**rest, "interval": bar, "legs": legs, "market_id": market_id}


class _Plan:
    """The document being built, with the refusals as they are met."""

    def __init__(self, body: dict[str, Any], missing_only: bool) -> None:
        self.doc: dict[str, Any] = {
            "check": True,
            "dataset_id": body.get("dataset_id") or "",
            "mode": "merge" if missing_only else (body.get("mode") or "replace"),
            "missing_only": missing_only,
            "interval": body.get("interval") or "1d",
            "held": [],
            "missing": [],
            "requests": [],
            "chunks": 0,
            "rows": 0,
            "warnings": [],
            "refusals": [],
        }

    def refuse(self, field: str, exc: Exception | str) -> dict[str, Any]:
        self.doc["refusals"].append({"field": field, "message": str(exc)})
        return self.doc


def _legs(
    body: dict[str, Any], http: Http, now: datetime, out: _Plan
) -> tuple[list[tuple[Any, Any, dict[str, str], dict[str, Any]]], dict[str, Any]]:
    """Each leg as the download reads it: its source, request, names and body; and the feeds it
    claims by name. A refusal stops at the leg that has it."""
    interval = out.doc["interval"]
    legs: list[tuple[Any, Any, dict[str, str], dict[str, Any]]] = []
    claimed: dict[str, Any] = {}
    for leg in downloads._leg_bodies(body):
        source = get_source(str(leg.get("source") or ""), http)
        request = downloads._request(
            source,
            {
                "market": leg.get("market"), "symbols": leg.get("symbols"),
                "scale": leg.get("scale"), "interval": interval,
                "start": leg.get("start") or body.get("start"), "end": body.get("end"),
            },
            now,
        )  # fmt: skip
        normalize = downloads._normalizer(source)
        names = downloads._names(leg, request.symbols, source.id, request.market, normalize)
        fresh = [
            symbol
            for symbol in request.symbols
            if downloads._claim(
                claimed,
                downloads._Feed(source.id, request.market, symbol, names[symbol], request.scale),
            )
        ]
        request.symbols = fresh
        legs.append((source, request, names, leg))
    if len(claimed) > downloads.MAX_SYMBOLS:
        raise ConfigError(
            f"at most {downloads.MAX_SYMBOLS} symbols per download, got {len(claimed)}."
        )
    return legs, claimed


def plan(
    settings: Settings,
    body: dict[str, Any],
    *,
    missing_only: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The plan of the download ``body`` (``run_download``'s), read from this machine only."""
    out = _Plan(body, missing_only)
    dataset_id = out.doc["dataset_id"]
    if not data_service.ID_RE.match(dataset_id):
        return out.refuse("dataset_id", f"dataset id '{dataset_id}' is invalid.")
    if out.doc["mode"] not in ("replace", "merge"):
        return out.refuse("mode", "mode must be 'replace' or 'merge'.")
    try:
        have = held(settings, dataset_id)
        if body.get("by_list"):
            body = _by_list(settings, body)
            out.doc["interval"] = body["interval"]
    except (ConfigError, DataError) as exc:
        return out.refuse("dataset_id", exc)
    moment = now or datetime.now(UTC)
    try:
        legs, claimed = _legs(body, offline_http(), moment, out)
        downloads._present(settings, dataset_id, out.doc["mode"], claimed, out.doc["interval"])
    except (ConfigError, DataError) as exc:
        return out.refuse("legs" if body.get("legs") is not None else "symbols", exc)
    out.doc["held"] = [have[name] for name in claimed if name in have]
    out.doc["missing"] = [name for name in claimed if name not in have]
    seconds = INTERVAL_SECONDS.get(out.doc["interval"], 86_400)
    for source, request, names, _leg in legs:
        if missing_only:
            request.symbols = [s for s in request.symbols if names[s] not in have]
        if not request.symbols:
            continue
        try:
            chunks = source.plan(request)
        except (ConfigError, DataError) as exc:
            return out.refuse("source", exc)
        if "clamped_start" in request.extra:
            out.doc["warnings"].append(
                f"{source.name} keeps {request.interval} bars of these symbols back to "
                f"{request.extra['clamped_start'][:10]} only; starting there."
            )
        out.doc["requests"].append(
            {
                "source": source.id, "market": request.market,
                "symbols": [names[s] for s in request.symbols],
                "start": _stamp(request.start), "end": _stamp(request.end), "chunks": len(chunks),
            }
        )  # fmt: skip
        out.doc["chunks"] += len(chunks)
        out.doc["rows"] += sum(int((c.end - c.start).total_seconds() // seconds) for c in chunks)
    return out.doc


def missing_body(settings: Settings, body: dict[str, Any]) -> dict[str, Any] | None:
    """The body that downloads only what the dataset does not hold, merged into it; ``None`` when
    it holds every requested symbol. A refusal of the plan is raised as ``ConfigError``."""
    found = plan(settings, body, missing_only=True)
    if found["refusals"]:
        raise ConfigError(found["refusals"][0]["message"])
    if not found["requests"]:
        return None
    have = {row["symbol"] for row in found["held"]}
    expanded = _by_list(settings, body) if body.get("by_list") else body
    legs = []
    for leg in downloads._leg_bodies(expanded):
        source = get_source(str(leg.get("source") or ""), offline_http())
        normalize = downloads._normalizer(source)
        symbols = downloads._symbols(leg.get("symbols"), normalize)
        names = downloads._names(leg, symbols, source.id, str(leg.get("market") or ""), normalize)
        wanted = [s for s in symbols if names[s] not in have]
        if not wanted:
            continue
        given = {normalize(str(k)): v for k, v in (leg.get("symbol_map") or {}).items()}
        kept = {k: v for k, v in given.items() if k in wanted}
        legs.append(
            {
                **{k: leg[k] for k in _LEG_FIELDS if leg.get(k) is not None},
                "symbols": wanted,
                "symbol_map": kept or None,
            }
        )
    one_source = ("source", "market", "symbols", "symbol_map", "scale", "legs", "by_list")
    rest = {k: v for k, v in expanded.items() if k not in one_source}
    return {**rest, "mode": "merge", "legs": legs}
