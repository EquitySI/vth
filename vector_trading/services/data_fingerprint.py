"""The content hash of each dataset of a home, for the readiness of a worker (DIST-05).

The hash is the dataset fingerprint vth already records (Spec 14 section 5): ``vt1:`` and the
SHA-256 of the file, or of its size and both 64 MiB ends for a file over 256 MiB. A sidecar written
for the file's size and modification time gives it without reading the file
(``dataset_meta.current``); otherwise it is computed once per size and modification time and kept
in memory. A transfer between homes is checked with the SHA-256 of every byte
(:func:`content_sha256`), since the ``vt1`` hash of a large file does not cover its middle.
"""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from typing import Any

from vector_trading.services import data as data_service
from vector_trading.services import dataset_meta
from vector_trading.services.settings import Settings

SUFFIXES = (".parquet", ".csv")
CHUNK = 1 << 20

_LOCK = threading.Lock()
#: ``(path, size, mtime_ns) -> fingerprint`` of the files hashed by this process.
_SEEN: dict[tuple[str, int, int], str] = {}


def fingerprint(path: Path) -> str:
    """The ``vt1:`` fingerprint of a dataset file: its sidecar's when current, else computed."""
    status = path.stat()
    key = (str(path), status.st_size, status.st_mtime_ns)
    with _LOCK:
        found = _SEEN.get(key)
    if found is not None:
        return found
    meta = dataset_meta.current(path, status)
    value = str(meta["fingerprint"]) if meta else data_service.fingerprint_file(path)
    with _LOCK:
        if len(_SEEN) > 4096:
            _SEEN.clear()
        _SEEN[key] = value
    return value


def content_sha256(path: Path) -> str:
    """The SHA-256 of every byte of ``path`` (hex)."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dataset_file(settings: Settings, dataset_id: str) -> Path | None:
    """The file of a dataset of this home, or None when it has none."""
    if not data_service.ID_RE.match(dataset_id):
        return None
    for suffix in SUFFIXES:
        candidate = settings.data_dir / f"{dataset_id}{suffix}"
        if candidate.is_file():
            return candidate
    return None


def describe(dataset_id: str, path: Path) -> dict[str, Any]:
    return {
        "id": dataset_id,
        "file": path.name,
        "size_bytes": path.stat().st_size,
        "fingerprint": fingerprint(path),
    }


def datasets(settings: Settings) -> list[dict[str, Any]]:
    """Every dataset file of this home with its fingerprint, sorted by id."""
    folder = settings.data_dir
    if not folder.is_dir():
        return []
    found: dict[str, Path] = {}
    for path in sorted(folder.iterdir()):
        if path.suffix not in SUFFIXES or not path.is_file():
            continue
        if data_service.ID_RE.match(path.stem) and path.stem not in found:
            found[path.stem] = path
    items = []
    for dataset_id, path in sorted(found.items()):
        try:
            items.append(describe(dataset_id, path))
        except OSError:  # removed while listed
            continue
    return items


__all__ = ["content_sha256", "dataset_file", "datasets", "describe", "fingerprint"]
