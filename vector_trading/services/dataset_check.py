"""Whether a dataset file still matches its sidecar (Spec 27 section 10.5).

Every writer of vth writes the file and its sidecar together, so a file whose content differs
from the one its sidecar describes was changed outside vth: the sidecar's facts (its source, its
instruments, its period) may no longer hold. ``data list`` marks such a row ``stale`` with the
reason.

No file is read here. ``data list`` takes the fingerprint from the sidecar only while the file's
size and time are the ones it records, and computes it from the file otherwise; that fingerprint
is compared with the one the sidecar records.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from vector_trading.errors import DataError
from vector_trading.services import dataset_meta

#: The fields of a row that is not stale.
FRESH: dict[str, Any] = {"stale": False, "stale_reason": None}


def _short(fingerprint: str) -> str:
    return fingerprint[: len("vt1:") + 12]


def staleness(path: Path, fingerprint: str | None) -> dict[str, Any]:
    """``{stale, stale_reason}`` of the dataset file ``path`` whose fingerprint is
    ``fingerprint``. A file without a sidecar, or with one that cannot be read or records no
    fingerprint, is not stale: there is nothing to match, and an unreadable sidecar is a problem
    of the row already."""
    try:
        meta = dataset_meta.load_raw(dataset_meta.sidecar_path(path))
    except DataError:
        return dict(FRESH)
    recorded = meta.get("fingerprint") if meta else None
    if not isinstance(recorded, str) or not isinstance(fingerprint, str):
        return dict(FRESH)
    if recorded == fingerprint:
        return dict(FRESH)
    written = meta.get("updated") if meta else None
    when = f" on {written}" if isinstance(written, str) else ""
    return {
        "stale": True,
        "stale_reason": (
            f"{path.name} changed after its sidecar was written{when}: its fingerprint is "
            f"{_short(fingerprint)}..., the sidecar records {_short(recorded)}.... The facts shown "
            "are read from the file; the source and instruments are the sidecar's. Write the "
            "dataset again through vth (import, download or refresh) to record it."
        ),
    }
