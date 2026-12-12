"""``vt.dataset.v2``: the one reader and writer of a dataset's sidecar (Spec 27 section 10.5).

``{id}.meta.json`` lies next to ``{id}.parquet`` (or ``{id}.csv``) and says what kind of dataset
it is, which venue each instrument comes from and how the file was made. :func:`save` writes the
Parquet file and then its sidecar; :func:`write` writes the sidecar of a file that is already
there. Both replace a file atomically and hold the dataset's writer lock (section 11.5).

A sidecar without ``schema`` is one of the older shapes (a download, a merge, a saved selection of
the OHLCV store); the reader maps it, and the next write replaces it. A data file without a
sidecar reads as an import of unknown venue. A sidecar that cannot be read is a ``DataError``: it
is never taken for a missing one.
"""

from __future__ import annotations

import json
import os
import re
import threading
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

from vector_trading import _core
from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data as data_service

SCHEMA = "vt.dataset.v2"
KINDS = ("venue", "panel", "import", "sample", "market")
#: A source or market id as ``data import`` takes it (it need not be one vth downloads from).
VENUE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
_FINGERPRINT = re.compile(r"vt1:[0-9a-f]{64}")
#: ``(source, market, instrument)`` of the OHLCV store to its ``(vendor symbol, scale)``.
Series = Mapping[tuple[str, str, str], tuple[str, float | None]]


def sidecar_path(data_file: Path) -> Path:
    return data_file.with_name(f"{data_file.stem}.meta.json")


def stamp(when: datetime) -> str:
    """UTC with ``Z``, to the second."""
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def stamp_text(value: Any) -> str | None:
    """An ISO time as an older sidecar spells it, as ``stamp`` does."""
    if not value:
        return None
    when = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return stamp(when if when.tzinfo else when.replace(tzinfo=UTC))


def load_raw(path: Path) -> dict[str, Any] | None:
    """The sidecar file ``path`` as it is, or ``None`` when there is none."""
    if not path.is_file():
        return None
    try:
        # a file edited by hand may start with a byte order mark and end its lines with CRLF
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        data_service.log.info("cannot read %s: %s", path, exc)
        raise DataError(
            f"cannot read {path.name}: {data_service.plain(exc)}. Repair or delete that file."
        ) from exc
    if not isinstance(value, dict):
        raise DataError(f"cannot read {path.name}: it is not a JSON object. Repair or delete it.")
    return value


# ---- what a dataset is ------------------------------------------------------------------------


def unit_of(source: str | None, market: str | None, scale: float | None) -> str | None:
    """The price unit of an instrument (Spec 27 section 10.3), or ``None`` when unknown."""
    from vector_trading.services.sources import SOURCES

    cls = SOURCES.get(source or "")
    found = next((m for m in cls.markets if m.id == market), None) if cls else None
    if found is None:
        return None
    if found.kind == "index":
        return "points"
    if found.default_scale:  # a futures market quoted in points
        if scale is None:
            return None
        return "points" if scale == 1.0 else found.currency
    return found.currency


def instrument(
    name: str,
    source: str | None = None,
    market: str | None = None,
    vendor_symbol: str | None = None,
    scale: float | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "source": source,
        "market": market,
        "vendor_symbol": vendor_symbol,
        "unit": unit_of(source, market, scale),
        "scale": float(scale) if scale else 1.0,
    }


def check_venue(source: str | None, market: str | None) -> None:
    if source is None and market is None:
        return
    if source is None or market is None:
        raise ConfigError("state both the source and the market of the venue, or neither.")
    for what, value in (("source", source), ("market", market)):
        if not VENUE_RE.fullmatch(value):
            raise ConfigError(
                f"{what} '{value}' is not an id. Use lowercase letters, digits, '_', '-' or '.'."
            )


def _described(
    kind: str,
    origin: dict[str, Any],
    instruments: Iterable[dict[str, Any]],
    interval: str | None,
    source: str | None = None,
    market: str | None = None,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "source": source,
        "market": market,
        "interval": interval,
        "instruments": sorted(
            instruments,
            key=lambda i: (i["name"], i["source"] or "", i["market"] or ""),
        ),
        "origin": origin,
    }


def download(
    legs: list[dict[str, Any]],
    *,
    interval: str,
    request: dict[str, Any],
    skipped: list[str],
    live: bool,
    starts: Mapping[tuple[str, str], str] | None = None,
) -> dict[str, Any]:
    """A dataset downloaded from sources. A leg has ``source``, ``market``, ``scale``,
    ``symbols`` (the vendor's) and ``assigned_symbols`` (the names in the file). One leg is a
    ``venue`` dataset; several make a ``panel``."""
    instruments = []
    recorded = []
    for leg in legs:
        pairs = list(zip(leg["symbols"], leg["assigned_symbols"], strict=True))
        instruments += [
            instrument(name, leg["source"], leg["market"], vendor, leg.get("scale"))
            for vendor, name in pairs
        ]
        recorded.append(
            {
                "source": leg["source"],
                "market": leg["market"],
                "symbols": list(leg["symbols"]),
                "symbol_map": {vendor: name for vendor, name in pairs if vendor != name},
                "scale": leg.get("scale"),
                "start": (starts or {}).get((leg["source"], leg["market"])),
            }
        )
    origin = {
        "type": "download",
        "request": request,
        "legs": recorded,
        "skipped": skipped,
        "live": live,
    }
    if len(legs) == 1:
        one = legs[0]
        return _described("venue", origin, instruments, interval, one["source"], one["market"])
    return _described("panel", origin, instruments, interval)


def merge(
    inputs: list[str],
    *,
    mode: str,
    prefer: str,
    rename_map: dict[str, Any] | None,
    instruments: Iterable[dict[str, Any]],
    interval: str | None,
) -> dict[str, Any]:
    origin = {
        "type": "merge",
        "inputs": inputs,
        "mode": mode,
        "prefer": prefer,
        "rename_map": rename_map or None,
    }
    return _described("panel", origin, instruments, interval)


def selection_panel(
    selection: dict[str, Any],
    summary: list[dict[str, Any]],
    series: Series,
    *,
    interval: str | None,
    alpha: str | None = None,
    recipe_key: str | None = None,
) -> dict[str, Any]:
    """A saved selection of the OHLCV store; ``summary`` is the panel's row per instrument."""
    instruments = []
    for row in summary:
        key = (row["source"], row["market"], row["instrument"])
        vendor, scale = series.get(key, (None, None))
        instruments.append(
            instrument(row["instrument"], row["source"], row["market"], vendor, scale)
        )
    origin = {
        "type": "panel",
        "selection": selection,
        "alpha": alpha,
        "recipe_key": recipe_key,
    }
    return _described("panel", origin, instruments, interval)


def imported(
    file_name: str,
    symbols: list[str],
    *,
    interval: str | None,
    source: str | None = None,
    market: str | None = None,
) -> dict[str, Any]:
    origin = {"type": "import", "file": file_name}
    instruments = [instrument(name, source, market) for name in symbols]
    return _described("import", origin, instruments, interval, source, market)


def sample(generator: str, seed: int, symbols: list[str], *, interval: str) -> dict[str, Any]:
    origin = {"type": "sample", "generator": generator, "seed": seed}
    return _described("sample", origin, [instrument(s) for s in symbols], interval)


def symbols_of(frame: pl.DataFrame) -> list[str]:
    if "symbol" not in frame.columns:
        return []
    return sorted(frame["symbol"].cast(pl.String).drop_nulls().unique().to_list())


# ---- reading ----------------------------------------------------------------------------------


def identity(
    data_file: Path,
    frame: pl.DataFrame | None = None,
    *,
    series: Series | None = None,
    seen: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """What the dataset is (``kind``, ``source``, ``market``, ``interval``, ``instruments``,
    ``origin``), without the facts of the file. ``frame`` is its content, when already read."""
    sidecar = sidecar_path(data_file)
    raw = load_raw(sidecar)
    if raw is not None and "schema" in raw:
        return _checked(raw, sidecar.name)
    if frame is None:
        frame = data_service._read(data_file)
    if raw is None:
        return imported(data_file.name, symbols_of(frame), interval=data_service.interval_of(frame))
    from vector_trading.services import data_migrate

    try:
        described = data_migrate.older(raw, data_file, frame, series or {}, seen | {data_file.stem})
        times = {key: stamp_text(raw.get(key)) for key in ("created", "updated")}
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise DataError(
            f"cannot read {sidecar.name}: it is not a sidecar vth wrote ({exc!r}). "
            "Repair or delete it."
        ) from exc
    return {**described, **{k: v for k, v in times.items() if v}}


def _checked(raw: dict[str, Any], name: str) -> dict[str, Any]:
    if raw["schema"] != SCHEMA:
        raise DataError(f"{name} has the schema '{raw['schema']}'. This version reads {SCHEMA}.")
    origin = raw.get("origin")
    instruments = raw.get("instruments")
    whole = (
        raw.get("kind") in KINDS
        and isinstance(origin, dict)
        and "type" in origin
        and isinstance(instruments, list)
        and all(isinstance(i, dict) and "name" in i for i in instruments)
    )
    if not whole:
        raise DataError(f"cannot read {name}: it is not a whole {SCHEMA}. Repair or delete it.")
    return raw


def load(
    data_file: Path, frame: pl.DataFrame | None = None, *, series: Series | None = None
) -> dict[str, Any]:
    """The ``vt.dataset.v2`` object of a dataset file."""
    raw = load_raw(sidecar_path(data_file))
    if raw is not None and "schema" in raw:
        return _checked(raw, sidecar_path(data_file).name)
    if frame is None:
        frame = data_service._read(data_file)
    described = identity(data_file, frame, series=series)
    written = stamp(datetime.fromtimestamp(data_file.stat().st_mtime, UTC))
    return build(
        data_file.stem,
        data_file,
        frame,
        described,
        created=described.get("created") or described.get("updated") or written,
        updated=described.get("updated") or written,
    )


def venues(meta: dict[str, Any]) -> list[dict[str, Any]]:
    """Every venue of a dataset: ``[]`` for a sample or when none is known."""
    found = {(i.get("source"), i.get("market")) for i in meta["instruments"]}
    if meta.get("source") and (meta.get("market") or meta.get("kind") != "market"):
        found = {(meta["source"], meta.get("market"))}
    return [
        {"source": source, "market": market}
        for source, market in sorted((s, m or "") for s, m in found if s)
    ]


def current(data_file: Path, status: os.stat_result) -> dict[str, Any] | None:
    """The sidecar of ``data_file`` when it was written for the file ``status`` describes and its
    facts are whole, else ``None``. A reader never rewrites it (Spec 27 section 11.6)."""
    sidecar = sidecar_path(data_file)
    try:
        raw = load_raw(sidecar)
        meta = _checked(raw, sidecar.name) if raw and "schema" in raw else None
    except DataError:
        return None
    if meta is None or meta.get("file_size") != status.st_size:
        return None
    columns = meta.get("columns")
    whole = (
        meta.get("file_mtime_ns") == str(status.st_mtime_ns)
        and type(meta.get("rows")) is int
        and all(_TIME.fullmatch(str(meta.get(key))) for key in ("first", "last"))
        and _FINGERPRINT.fullmatch(str(meta.get("fingerprint")))
        and isinstance(meta.get("interval"), str | None)
        and all(isinstance(i["name"], str) for i in meta["instruments"])
        and isinstance(columns, list)
        and all(isinstance(c, dict) and "name" in c for c in columns)
    )
    return meta if whole else None


def provenance(
    path: Path, frame: pl.DataFrame | None, described: dict[str, Any] | None
) -> dict[str, Any]:
    """Source facts of a dataset from its sidecar. ``problem`` is set
    when the sidecar cannot be read: the dataset is then listed without them."""
    out: dict[str, Any] = {
        "source": None,
        "market": None,
        "refreshable": False,
        "live": False,
        "kind": None,
        "venues": [],
    }
    try:
        meta = described or identity(path, frame)
        origin = meta["origin"]
        out["kind"] = meta["kind"]
        out["venues"] = venues(meta)
        if origin["type"] == "download":
            legs = origin["legs"]
            several = len(legs) > 1
            out.update(
                source="composite" if several else legs[0]["source"],
                market="multi" if several else legs[0]["market"],
                refreshable=True,
                live=bool(origin.get("live")),
            )
        elif origin["type"] == "merge":
            out["source"] = "merge of " + ", ".join(origin["inputs"])
        elif origin["type"] == "panel":
            markets = {i["market"] for i in meta["instruments"] if i.get("market")}
            out.update(source="ohlcv store", market=", ".join(sorted(markets)))
        else:
            out.update(source=meta.get("source"), market=meta.get("market"))
    except (DataError, KeyError, IndexError, TypeError) as exc:
        out["problem"] = str(exc)
    return out


def read(data_file: Path) -> dict[str, Any]:
    """:func:`load` with ``venues``, the list ``data list`` shows."""
    meta = load(data_file)
    return {**meta, "venues": venues(meta)}


def recipe(sidecar: Path) -> dict[str, Any] | None:
    """How a dataset was made, with the keys that refresh, the live feed and the dataset routes
    read: ``source``, ``market``, ``symbols`` (and ``legs``) of a download, ``merged_from`` of a
    merge, ``ohlcv`` of a saved selection. ``None`` for an import, a sample or no sidecar."""
    raw = load_raw(sidecar)
    if raw is None or "schema" not in raw:
        return raw  # an older sidecar has these keys itself
    meta = _checked(raw, sidecar.name)
    origin = meta["origin"]
    written = {key: meta.get(key) for key in ("created", "updated")}
    if origin["type"] == "download":
        return {
            "id": meta.get("id"),
            **_recipe_legs(origin["legs"], meta.get("interval")),
            **written,
            "request": origin.get("request"),
            "skipped": origin.get("skipped"),
            "live": origin.get("live"),
            "engine": meta.get("engine"),
        }
    if origin["type"] == "merge":
        renames = origin.get("rename_map")
        return {
            "id": meta.get("id"),
            "merged_from": origin["inputs"],
            "mode": origin.get("mode"),
            **({"rename_map": renames} if renames else {}),
            "updated": meta.get("updated"),
        }
    if origin["type"] == "panel":
        return {
            "id": meta.get("id"),
            "ohlcv": origin["selection"],
            "instruments": [
                {"instrument": i["name"], "source": i["source"], "market": i["market"]}
                for i in meta["instruments"]
            ],
            **written,
            "engine": meta.get("engine"),
            **{k: origin[k] for k in ("recipe_key", "alpha") if origin.get(k)},
        }
    return None


def _recipe_legs(legs: list[dict[str, Any]], interval: str | None) -> dict[str, Any]:
    full = []
    for leg in legs:
        names = {s: leg["symbol_map"].get(s, s) for s in leg["symbols"]}
        full.append(
            {
                "source": leg["source"],
                "market": leg["market"],
                "interval": interval,
                "scale": leg["scale"],
                "symbols": leg["symbols"],
                "symbol_map": names,
                "assigned_symbols": list(names.values()),
            }
        )
    if len(full) > 1:
        return {
            "source": "composite",
            "market": "multi",
            "interval": interval,
            "symbols": sorted(name for leg in full for name in leg["assigned_symbols"]),
            "scale": None,
            "legs": full,
        }
    one = full[0]
    renamed = one["symbols"] != one["assigned_symbols"]
    return {
        "source": one["source"],
        "market": one["market"],
        "interval": interval,
        "symbols": one["symbols"],
        **({"symbol_map": one["symbol_map"]} if renamed else {}),
        "scale": one["scale"],
    }


# ---- writing ----------------------------------------------------------------------------------


def build(
    dataset_id: str,
    content: Path,
    frame: pl.DataFrame,
    described: dict[str, Any],
    *,
    created: str | None = None,
    updated: str | None = None,
    column_from: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The sidecar of the dataset ``dataset_id`` whose file is (or is about to be) ``content``."""
    now = stamp(datetime.now(UTC))
    first, last = (
        data_service.iso_range(frame["datetime"]) if "datetime" in frame.columns else (None, None)
    )
    units = {i["unit"] for i in described["instruments"]}
    status = content.stat()
    # file_size and file_mtime_ns let a reader take these facts instead of reading the file, so a
    # sidecar whose instruments are not exactly the symbols of the file records neither
    exact = {i["name"] for i in described["instruments"]} == set(symbols_of(frame))
    return {
        "schema": SCHEMA,
        "id": dataset_id,
        "kind": described["kind"],
        "source": described["source"],
        "market": described["market"],
        "market_id": described.get("market_id"),
        "interval": described["interval"],
        "timezone": "UTC",
        "unit": units.pop() if len(units) == 1 else None,
        "instruments": described["instruments"],
        "columns": [
            {"name": name, "type": str(dtype), "from": (column_from or {}).get(name)}
            for name, dtype in frame.schema.items()
        ],
        "rows": frame.height,
        "first": first,
        "last": last,
        "fingerprint": data_service.fingerprint_file(content),
        "file_size": status.st_size if exact else None,
        "file_mtime_ns": str(status.st_mtime_ns) if exact else None,
        "origin": described["origin"],
        "created": created or now,
        "updated": updated or now,
        "engine": _core.version(),
    }


def temporary(path: Path) -> Path:
    return path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")


def encode(meta: dict[str, Any]) -> str:
    return json.dumps(meta, indent=2)


def save(
    target: Path,
    frame: pl.DataFrame,
    described: dict[str, Any],
    *,
    created: str | None = None,
    column_from: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Write ``frame`` to the Parquet file ``target``, then its sidecar.

    Both are written as temporaries first, so a write that fails leaves the old file and the old
    sidecar as they were; then each is renamed into place, the Parquet file first."""
    with data_service.locked(target):
        sidecar = sidecar_path(target)
        data_temp, meta_temp = temporary(target), temporary(sidecar)
        try:
            frame.write_parquet(data_temp)
            meta = build(
                target.stem,
                data_temp,  # a rename keeps its size and its modification time
                frame,
                described,
                created=created,
                column_from=column_from,
            )
            meta_temp.write_text(encode(meta), encoding="utf-8")
            os.replace(data_temp, target)
            os.replace(meta_temp, sidecar)
        finally:
            data_temp.unlink(missing_ok=True)
            meta_temp.unlink(missing_ok=True)
    return meta


def write(
    data_file: Path,
    frame: pl.DataFrame,
    described: dict[str, Any],
    *,
    created: str | None = None,
    updated: str | None = None,
    column_from: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Write the sidecar of a data file that is already in place."""
    with data_service.locked(data_file):
        meta = build(
            data_file.stem,
            data_file,
            frame,
            described,
            created=created,
            updated=updated,
            column_from=column_from,
        )
        data_service.write_text_atomic(sidecar_path(data_file), encode(meta))
    return meta
