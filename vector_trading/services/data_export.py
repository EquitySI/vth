"""A dataset taken out of the home and brought into another one (Spec 27 section 11.7).

:func:`to_folder` writes the data file and its sidecar into a folder; :func:`as_base64` gives the
data file alone, for a browser to save. :func:`read_beside` and :func:`kept` are the import side:
the sidecar that came with a file is input from outside the home, so everything taken from it is
checked first.
"""

from __future__ import annotations

import base64
import contextlib
import errno
import io
import json
import math
import os
import shutil
import stat
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import polars as pl

from vector_trading.errors import ConfigError, DataError
from vector_trading.services import data as data_service
from vector_trading.services import dataset_meta, markets
from vector_trading.services.settings import Settings

__all__ = ["FORMATS", "SIDECAR_LIMIT", "as_base64", "kept", "read_beside", "to_folder"]

FORMATS = ("parquet", "csv")
#: What a file system without hard links answers to ``os.link``.
_NO_LINKS = frozenset({errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.ENOSYS, errno.EXDEV})
#: The most a sidecar that comes with an imported file may weigh, in bytes.
SIDECAR_LIMIT = 8 << 20
#: Times of an exported CSV: UTC with ``Z``, with a fraction only when there is one.
_CSV_TIME = "%Y-%m-%dT%H:%M:%S%.fZ"


# ---- export -----------------------------------------------------------------------------------


def _source(settings: Settings, dataset_id: str, fmt: str | None) -> tuple[Path, str]:
    """The dataset's file and the format to write it in (by default the stored one)."""
    path = data_service._path(settings, dataset_id)
    stored = path.suffix.lstrip(".")
    wanted = fmt or stored
    if wanted not in FORMATS:
        raise ConfigError(f"--format must be {' or '.join(FORMATS)}, got '{wanted}'.")
    if stored == "csv" and wanted == "parquet":
        raise ConfigError(
            f"'{dataset_id}' is stored as CSV and is exported as it is. Leave --format out."
        )
    _check_dataset(path)
    return path, wanted


def _check_dataset(path: Path) -> None:
    """Refuse a file that is not a dataset: its bytes leave the home, so a link in the data
    folder must not send some other file."""
    try:
        if path.suffix == ".parquet":
            names = list(pl.read_parquet_schema(path))
        else:
            names = pl.read_csv(path, n_rows=0).columns
    except Exception as exc:
        raise DataError(f"cannot read {path.name}. Check that it is a valid file.") from exc
    missing = [name for name in data_service.REQUIRED if name not in names]
    if missing:
        raise DataError(
            f"{path.name} has no column '{missing[0]}', so it is not a dataset. "
            "Import it again before you export it."
        )


def _sidecar_bytes(path: Path) -> bytes:
    """The sidecar as stored; for a file without a ``vt.dataset.v2`` one, what it would hold."""
    sidecar = dataset_meta.sidecar_path(path)
    raw = dataset_meta.load_raw(sidecar)
    if raw is not None and "schema" in raw:
        dataset_meta.load(path)  # the same checks every reader makes
        return sidecar.read_bytes()
    return dataset_meta.encode(dataset_meta.load(path)).encode()


def _as_csv(path: Path) -> bytes:
    frame = data_service._read(path)
    nanoseconds = data_service._utc_ns_column(frame["datetime"])
    times = nanoseconds.cast(pl.Datetime("ns", "UTC")).dt.strftime(_CSV_TIME)
    buffer = io.BytesIO()
    frame.with_columns(times.alias("datetime")).write_csv(buffer)
    return buffer.getvalue()


def _document(
    dataset_id: str, fmt: str, files: list[dict[str, Any]], fingerprint: str
) -> dict[str, Any]:
    return {"id": dataset_id, "format": fmt, "files": files, "fingerprint": fingerprint}


def _fingerprint(path: Path) -> str:
    """The dataset's own fingerprint: from its sidecar while that matches the file."""
    recorded = dataset_meta.current(path, path.stat())
    return str(recorded["fingerprint"]) if recorded else data_service.fingerprint_file(path)


def as_base64(settings: Settings, dataset_id: str, fmt: str | None = None) -> dict[str, Any]:
    """The data file of a dataset as base64 ``content``, up to ``VT_MAX_UPLOAD_MB``."""
    path, wanted = _source(settings, dataset_id, fmt)
    limit = settings.max_upload_mb * 1_000_000
    with data_service.locked(path):  # one version of the file and its fingerprint
        fingerprint = _fingerprint(path)
        if wanted == path.suffix.lstrip("."):
            with path.open("rb") as handle:
                content = handle.read(limit + 1)
        else:
            content = _as_csv(path)
    if len(content) > limit:
        raise DataError(
            f"'{dataset_id}' as {wanted} is larger than {settings.max_upload_mb} MB "
            "(VT_MAX_UPLOAD_MB). Export it to a folder in a terminal: "
            f"vth data export {dataset_id} --to <folder>."
        )
    files = [{"name": f"{dataset_id}.{wanted}", "bytes": len(content)}]
    return {
        **_document(dataset_id, wanted, files, fingerprint),
        "content": base64.b64encode(content).decode("ascii"),
    }


def to_folder(
    settings: Settings,
    dataset_id: str,
    folder: Path,
    fmt: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Write the data file and ``<id>.meta.json`` into ``folder``, which must exist.

    Both are written beside their targets first and renamed into place, so a link found at a
    target is replaced, never written through, and a failed export leaves no part of a file."""
    path, wanted = _source(settings, dataset_id, fmt)
    if not folder.is_dir():
        raise ConfigError(f"'{folder}' is not a folder. Create it first, or name another one.")
    if folder.resolve() == path.parent.resolve():
        raise ConfigError("--to names the data folder itself. Export into another folder.")
    targets = [folder / f"{dataset_id}.{wanted}", folder / f"{dataset_id}.meta.json"]
    _check_targets(targets, force)
    temps = [_temporary(target) for target in targets]
    try:
        with data_service.locked(path):  # the file and its sidecar of one version
            fingerprint = _fingerprint(path)
            if wanted == path.suffix.lstrip("."):
                _write_new(temps[0], path)
            else:
                _write_new(temps[0], _as_csv(path))
            _write_new(temps[1], _sidecar_bytes(path))
        files = [
            {"name": target.name, "bytes": temp.stat().st_size}
            for temp, target in zip(temps, targets, strict=True)
        ]
        _publish(temps, targets, force)
    except OSError as exc:
        raise DataError(f"cannot write into '{folder}': {exc.strerror}.") from exc
    finally:
        for temp in temps:
            temp.unlink(missing_ok=True)
    return _document(dataset_id, wanted, files, fingerprint)


def _check_targets(targets: list[Path], force: bool) -> None:
    for target in targets:
        if not os.path.lexists(target):
            continue
        if target.is_dir() and not target.is_symlink():
            raise ConfigError(f"'{target}' is a folder. Move it, or name another folder.")
        if not force:
            raise ConfigError(f"'{target}' exists. Give --force to replace it.")


def _temporary(target: Path) -> Path:
    return target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")


def _write_new(temp: Path, content: bytes | Path) -> None:
    """Create ``temp``, which must not exist (a link there is not followed), and fill it."""
    temp.unlink(missing_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(temp, flags | getattr(os, "O_BINARY", 0), 0o666), "wb") as handle:
        if isinstance(content, bytes):
            handle.write(content)
        else:
            with content.open("rb") as source:
                shutil.copyfileobj(source, handle)
        handle.flush()
        os.fsync(handle.fileno())


def _publish(temps: list[Path], targets: list[Path], force: bool) -> None:
    """Rename both files into place; if the second cannot be, take back a new first one."""
    _check_targets(targets, force)  # again: the copy may have taken a while
    new = [target for target in targets if not os.path.lexists(target)]
    done: list[Path] = []
    try:
        for temp, target in zip(temps, targets, strict=True):
            _put(temp, target, force)
            done.append(target)
    except OSError:
        for target in done:
            if target in new:
                with contextlib.suppress(OSError):
                    target.unlink()
        raise


def _put(temp: Path, target: Path, force: bool) -> None:
    """Move ``temp`` to ``target``. Without ``force`` a file that appeared meanwhile is kept:
    a hard link is made only where there is nothing, and a file system without links falls back
    to a rename."""
    if not force:
        try:
            os.link(temp, target)
        except FileExistsError:
            raise ConfigError(f"'{target}' exists. Give --force to replace it.") from None
        except OSError as exc:
            if exc.errno not in _NO_LINKS:
                raise
        else:
            temp.unlink()
            return
    os.replace(temp, target)


# ---- import: the sidecar that came with a file ------------------------------------------------


def read_beside(data_file: Path) -> dict[str, Any] | None:
    """What an import keeps of ``<name>.meta.json`` beside ``data_file``: ``kind``, ``source``,
    ``market``, ``market_id``, ``instruments`` and ``skipped``; ``None`` when there is none.

    Raises:
        DataError: the sidecar is a link or not a regular file, too large, or not a whole
            ``vt.dataset.v2`` whose values fit each other.
    """
    sidecar = dataset_meta.sidecar_path(data_file)
    if not os.path.lexists(sidecar):
        return None
    try:
        text = _read_regular(sidecar).decode("utf-8-sig")
        # parse_constant: NaN and Infinity are not JSON
        return _carried(json.loads(text, parse_constant=_refuse_constant))
    except (OSError, ValueError, RecursionError) as exc:
        if isinstance(exc, OSError):
            reason = str(exc.strerror)
        elif isinstance(exc, RecursionError):
            reason = "it is nested too deeply"
        else:
            reason = str(exc).splitlines()[0][:200]
        raise DataError(
            f"cannot use {sidecar.name}: {reason}. Remove that file to import the data alone."
        ) from exc


def _read_regular(path: Path) -> bytes:
    """The bytes of a regular file of at most :data:`SIDECAR_LIMIT`, never through a link."""
    if path.is_symlink():  # O_NOFOLLOW does not exist everywhere
        raise ValueError("it is a symbolic link")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags | getattr(os, "O_BINARY", 0)), "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError("it is not a regular file")
        content = handle.read(SIDECAR_LIMIT + 1)
    if len(content) > SIDECAR_LIMIT:
        raise ValueError(f"it is larger than {SIDECAR_LIMIT >> 20} MB")
    return content


def _refuse_constant(name: str) -> None:
    raise ValueError(f"{name} is not a JSON number")


def _carried(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("it is not a JSON object")
    if value.get("schema") != dataset_meta.SCHEMA:
        raise ValueError(f"it is not a {dataset_meta.SCHEMA}")
    kind = value.get("kind")
    if kind not in dataset_meta.KINDS:
        raise ValueError(f"its kind is not one of {', '.join(dataset_meta.KINDS)}")
    found = value.get("instruments")
    if not isinstance(found, list):
        raise ValueError("its instruments are not a list")
    origin = value.get("origin")
    if not isinstance(origin, dict):
        raise ValueError("its origin is not an object")
    skipped = origin.get("skipped", [])
    if not isinstance(skipped, list) or not all(isinstance(name, str) for name in skipped):
        raise ValueError("origin.skipped is not a list of names")
    carried = {
        "kind": kind,
        "source": _venue_id(value, "source"),
        "market": _venue_id(value, "market"),
        "market_id": _venue_id(value, "market_id"),
        "instruments": [_carried_instrument(entry) for entry in found],
        "skipped": skipped,
    }
    _check_venues(carried)
    return carried


def _check_venues(carried: Mapping[str, Any]) -> None:
    """The venue of the dataset and those of its instruments must say the same."""
    kind, top = carried["kind"], (carried["source"], carried["market"])
    venues = {(i["source"], i["market"]) for i in carried["instruments"]}
    if kind != "market" and carried["market_id"] is not None:
        raise ValueError("it has a market_id but is not of kind market")
    if kind in ("venue", "import"):
        if (top[0] is None) != (top[1] is None):
            raise ValueError("it states only half of its venue")
        if kind == "venue" and top[0] is None:
            raise ValueError("it is of kind venue and names none")
        if venues - {top}:
            raise ValueError("its instruments are not of its venue")
    elif kind in ("panel", "sample"):
        if top != (None, None):
            raise ValueError(f"a {kind} has no venue of its own")
        if kind == "sample" and venues - {(None, None)}:
            raise ValueError("a sample has instruments of a venue")
    else:
        market = next((m for m in markets.MARKETS if m.id == carried["market_id"]), None)
        if market is None:
            raise ValueError("its market_id is not a broker market")
        if top != (market.broker, market.source_market):
            raise ValueError(f"its venue is not that of {market.id}")
        if venues - {(market.broker, name) for name in market.source_markets}:
            raise ValueError(f"its instruments are not of {market.id}")


def _carried_instrument(entry: Any) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise ValueError("an instrument is not an object")
    name = _label(entry, "name")
    if name is None:
        raise ValueError("an instrument has no name")
    source, market = _venue_id(entry, "source"), _venue_id(entry, "market")
    if (source is None) != (market is None):
        raise ValueError("an instrument states only half of its venue")
    scale = entry.get("scale")
    if isinstance(scale, bool) or not isinstance(scale, int | float) or not 0 < scale < math.inf:
        raise ValueError("an instrument's scale is not a positive number")
    return {
        "name": name,
        "source": source,
        "market": market,
        "vendor_symbol": _label(entry, "vendor_symbol"),
        "unit": _label(entry, "unit"),
        "scale": float(scale),
    }


def _venue_id(record: Mapping[str, Any], key: str) -> str | None:
    value = record.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not dataset_meta.VENUE_RE.fullmatch(value):
        raise ValueError(f"{key} is not an id")
    return value


def _label(record: Mapping[str, Any], key: str) -> str | None:
    """A short printable text, or ``None``: it is shown in tables and never used as a path."""
    value = record.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not 0 < len(value) <= 128 or not value.isprintable():
        raise ValueError(f"{key} is not a short text")
    return value


def kept(
    carried: Mapping[str, Any],
    file_name: str,
    symbols: list[str],
    *,
    interval: str | None,
    source: str | None = None,
    market: str | None = None,
) -> dict[str, Any]:
    """``dataset_meta.imported`` with the kind, venues and instruments of the sidecar that came
    with the file. A venue the caller states (``--source`` and ``--market``) wins over it.

    Raises:
        DataError: the sidecar's instruments are not the symbols of the file.
    """
    described = dataset_meta.imported(
        file_name, symbols, interval=interval, source=source, market=market
    )
    if source is not None:
        return described
    held = set(symbols)
    names = {found["name"] for found in carried["instruments"]}
    unnamed = sorted(held - names)
    # a download records the symbols it asked for and got no bar of
    absent = sorted(names - held - set(carried["skipped"]))
    if unnamed or absent:
        how = "has no instrument for" if unnamed else "names symbols the file does not hold:"
        raise DataError(
            f"the sidecar of '{file_name}' {how} {', '.join((unnamed or absent)[:5])}. It "
            "describes other data: remove it, or state the venue with --source and --market."
        )
    described.update(
        kind=carried["kind"],
        source=carried["source"],
        market=carried["market"],
        instruments=sorted(
            (i for i in carried["instruments"] if i["name"] in held),
            key=lambda i: (i["name"], i["source"] or "", i["market"] or ""),
        ),
    )
    if carried["market_id"] is not None:
        described["market_id"] = carried["market_id"]
    return described
