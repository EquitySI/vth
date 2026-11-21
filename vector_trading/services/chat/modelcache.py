"""Persistent cache for live model and reasoning lists (Spec 29).

Live model and reasoning lists are cached under ``<home>/chat/models_cache.json``
with atomic writes, a configurable TTL (default 10 minutes), and stale-on-failure
fallback semantics.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

__all__ = [
    "DEFAULT_CACHE_TTL",
    "get_model_cache_path",
    "load_cached",
    "make_cache_key",
    "resolve_cache_dir",
    "save_cached",
]

logger = logging.getLogger(__name__)

DEFAULT_CACHE_TTL: float = 600.0  # 10 minutes in seconds


def resolve_cache_dir(cache_dir: Path | None = None) -> Path:
    """Resolve the chat directory for caching."""
    if cache_dir is not None:
        return cache_dir
    vt_home = os.environ.get("VT_HOME")
    if vt_home:
        return Path(vt_home) / "chat"
    return Path.home() / ".vector-trading" / "chat"


def get_model_cache_path(cache_dir: Path) -> Path:
    """Return the path to models_cache.json."""
    return cache_dir / "models_cache.json"


def make_cache_key(
    harness: str,
    binary_path: str,
    version: str | None = None,
    kind: str = "models",
    model: str | None = None,
) -> str:
    """Generate a stable cache key incorporating harness, path, version and kind."""
    resolved_path = str(Path(binary_path).resolve()) if binary_path else ""
    ver = version.strip() if version else "unknown"
    key_parts = [harness.strip().lower(), resolved_path, ver, kind]
    if model:
        key_parts.append(model.strip())
    return ":".join(key_parts)


def load_cached(
    cache_path: Path,
    key: str,
    ttl: float = DEFAULT_CACHE_TTL,
    now: float | None = None,
) -> tuple[dict[str, Any] | None, bool]:
    """Load an entry from cache.

    Returns ``(entry, is_stale)``. If no entry exists or JSON is invalid, returns ``(None, False)``.
    """
    if not cache_path.is_file():
        return (None, False)

    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return (None, False)
        entry = data.get(key)
        if not isinstance(entry, dict):
            return (None, False)

        timestamp = float(entry.get("timestamp", 0.0))
        current_time = now if now is not None else time.time()
        age = current_time - timestamp
        is_stale = age > ttl or age < 0.0
        return (entry, is_stale)
    except Exception as exc:
        logger.debug("Failed to read cache file %s: %s", cache_path, exc)
        return (None, False)


def save_cached(
    cache_path: Path,
    key: str,
    items: list[Any],
    source: str = "live",
    note: str | None = None,
    now: float | None = None,
) -> None:
    """Save an entry atomically to the cache JSON file."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    current_time = now if now is not None else time.time()

    data: dict[str, Any] = {}
    if cache_path.is_file():
        try:
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}

    data[key] = {
        "timestamp": current_time,
        "items": items,
        "source": source,
        "note": note,
    }

    tmp_path = cache_path.with_name(f"{cache_path.name}.tmp.{os.getpid()}")
    try:
        tmp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp_path.replace(cache_path)
    except Exception as exc:
        logger.debug("Failed to write cache atomically to %s: %s", cache_path, exc)
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except Exception:
            logger.debug(
                "Failed to remove temporary cache file %s",
                tmp_path,
                exc_info=True,
            )
