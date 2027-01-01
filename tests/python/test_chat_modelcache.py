"""Tests for the chat model and reasoning cache module (modelcache.py)."""

from __future__ import annotations

import json
from pathlib import Path

from vector_trading.services.chat.drivers.base import ModelInfo
from vector_trading.services.chat.modelcache import (
    DEFAULT_CACHE_TTL,
    get_model_cache_path,
    load_cached,
    make_cache_key,
    resolve_cache_dir,
    save_cached,
)


def test_make_cache_key_deterministic() -> None:
    k1 = make_cache_key("agy", "/usr/bin/agy", "1.0.0")
    k2 = make_cache_key("agy", "/usr/bin/agy", "1.0.0")
    k3 = make_cache_key("agy", "/usr/bin/agy", "1.0.1")
    assert k1 == k2
    assert k1 != k3
    assert "agy" in k1
    assert "1.0.0" in k1


def test_save_and_load_cache_hit(tmp_path: Path) -> None:
    cache_path = get_model_cache_path(tmp_path / "chat")
    key = make_cache_key("agy", "/bin/agy", "1.0")
    items = [
        ModelInfo(
            id="m1",
            name="Model 1",
            is_default=True,
            reasoning_levels=["low", "high"],
        )
    ]

    save_cached(
        cache_path,
        key,
        [m.to_dict() for m in items],
        source="live",
        note=None,
    )
    assert cache_path.exists()

    entry, is_stale = load_cached(cache_path, key, ttl=DEFAULT_CACHE_TTL)
    assert entry is not None
    assert is_stale is False
    assert entry["source"] == "live"
    assert entry["note"] is None
    loaded_items = entry["items"]
    assert len(loaded_items) == 1
    assert loaded_items[0]["id"] == "m1"
    assert loaded_items[0]["reasoning_levels"] == ["low", "high"]


def test_load_cache_miss_on_different_key(tmp_path: Path) -> None:
    cache_path = get_model_cache_path(tmp_path / "chat")
    k1 = make_cache_key("agy", "/bin/agy", "1.0")
    k2 = make_cache_key("claude", "/bin/claude", "1.0")
    items = [ModelInfo(id="m1", name="Model 1")]

    save_cached(
        cache_path,
        k1,
        [m.to_dict() for m in items],
        source="live",
        note=None,
    )
    entry, is_stale = load_cached(cache_path, k2, ttl=DEFAULT_CACHE_TTL)
    assert entry is None
    assert is_stale is False


def test_load_cache_expiry_and_stale_detection(tmp_path: Path, monkeypatch: object) -> None:
    cache_path = get_model_cache_path(tmp_path / "chat")
    key = make_cache_key("agy", "/bin/agy", "1.0")
    items = [ModelInfo(id="m1", name="Model 1")]

    # Save with current timestamp
    save_cached(
        cache_path,
        key,
        [m.to_dict() for m in items],
        source="live",
        note=None,
    )

    # Fast-forward time past TTL
    import time

    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + DEFAULT_CACHE_TTL + 50)

    # Entry is returned as stale
    entry, is_stale = load_cached(cache_path, key, ttl=DEFAULT_CACHE_TTL)
    assert entry is not None
    assert is_stale is True
    assert entry["source"] == "live"


def test_save_cached_atomic_write(tmp_path: Path) -> None:
    cache_path = get_model_cache_path(tmp_path / "chat")
    key = make_cache_key("codex", "/bin/codex", "0.1")
    items = ["low", "medium", "high"]

    save_cached(cache_path, key, items, source="live", note=None)

    with open(cache_path, encoding="utf-8") as f:
        data = json.load(f)
    assert key in data
    assert data[key]["source"] == "live"
    assert data[key]["items"] == ["low", "medium", "high"]


def test_load_cached_corrupt_file_returns_none(tmp_path: Path) -> None:
    cache_path = get_model_cache_path(tmp_path / "chat")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text("invalid json content {{{", encoding="utf-8")

    key = make_cache_key("agy", "/bin/agy", "1.0")
    entry, is_stale = load_cached(cache_path, key, ttl=DEFAULT_CACHE_TTL)
    assert entry is None
    assert is_stale is False


def test_without_a_folder_the_cache_is_in_the_home_folder_of_the_person() -> None:
    """``tests/test_run_home.py`` runs this file, and looks at what it left there."""
    path = get_model_cache_path(resolve_cache_dir())
    assert path.is_relative_to(Path.home())
    save_cached(path, make_cache_key("agy", "/bin/agy", "1.0"), [{"id": "m1"}], "live")
    assert path.is_file()
