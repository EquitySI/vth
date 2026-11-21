"""Tests for model listing across all drivers: live, fallback, and cache."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest

from vector_trading.services.chat.drivers.agy import AntigravityDriver
from vector_trading.services.chat.drivers.base import ModelInfo
from vector_trading.services.chat.drivers.claude import (
    DEFAULT_CLAUDE_MODELS,
    ClaudeDriver,
)
from vector_trading.services.chat.drivers.codex import (
    DEFAULT_CODEX_MODELS,
    CodexDriver,
)
from vector_trading.services.chat.drivers.devin import (
    DEFAULT_DEVIN_MODELS,
    DevinDriver,
)
from vector_trading.services.chat.drivers.omp import (
    DEFAULT_OMP_MODELS,
    OmpDriver,
)
from vector_trading.services.chat.drivers.opencode import (
    DEFAULT_OPENCODE_MODELS,
    OpencodeDriver,
)
from vector_trading.services.chat.modelcache import (
    get_model_cache_path,
    make_cache_key,
    resolve_cache_dir,
    save_cached,
)


def _make_executable(path: Path, script: str) -> str:
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


# --- AntigravityDriver ---


def test_agy_list_models_live(tmp_path: Path) -> None:
    script = (
        "#!/bin/sh\n"
        'if [ "$1" = "models" ]; then\n'
        '  echo "gemini-3.8-flash-high\tGemini 3.8 Flash (High)"\n'
        '  echo "gemini-3.8-flash-low\tGemini 3.8 Flash (Low)"\n'
        "  exit 0\n"
        "fi\n"
        "exit 1\n"
    )
    fake_bin = _make_executable(tmp_path / "fake_agy", script)
    driver = AntigravityDriver()
    result = driver.list_models(fake_bin, refresh=True)
    assert result.source == "live"
    assert result.note is None
    assert len(result.items) == 2
    assert result.items[0].id == "gemini-3.8-flash-high"
    assert result.items[0].name == "Gemini 3.8 Flash (High)"
    assert any(m.is_default for m in result.items)
    # Test backward compatibility helper
    legacy = driver.models(fake_bin)
    assert len(legacy) == 2


def test_agy_list_models_fallback_on_failure(tmp_path: Path) -> None:
    script = "#!/bin/sh\nexit 1\n"
    fake_bin = _make_executable(tmp_path / "failing_agy", script)
    driver = AntigravityDriver()
    result = driver.list_models(fake_bin, refresh=True)
    assert result.source == "static"
    assert result.note is not None
    assert len(result.items) > 0


# --- ClaudeDriver ---


def test_claude_list_models_static(tmp_path: Path) -> None:
    driver = ClaudeDriver()
    result = driver.list_models("/bin/claude", refresh=True)
    assert result.source == "static"
    assert "non-interactive" in (result.note or "")
    assert len(result.items) == len(DEFAULT_CLAUDE_MODELS)


# --- CodexDriver ---


def test_codex_list_models_live(tmp_path: Path) -> None:
    catalog_json = (
        '{"models": ['
        '{"id": "gpt-5-preview", "display_name": "GPT-5 Preview", '
        '"default": true, "supported_reasoning_levels": ["low", "high"]},'
        '{"id": "gpt-4.1-mini", "display_name": "GPT-4.1 Mini", '
        '"default": false, "supported_reasoning_levels": ["low"]}'
        "]}"
    )
    script = (
        "#!/bin/sh\n"
        'if [ "$1" = "debug" ] && [ "$2" = "models" ]; then\n'
        f"  echo '{catalog_json}'\n"
        "  exit 0\n"
        "fi\n"
        "exit 1\n"
    )
    fake_bin = _make_executable(tmp_path / "fake_codex", script)
    driver = CodexDriver()
    result = driver.list_models(fake_bin, refresh=True)
    assert result.source == "live"
    assert result.note is None
    ids = {m.id for m in result.items}
    assert "gpt-5-preview" in ids
    assert "gpt-4.1-mini" in ids
    m_preview = next(m for m in result.items if m.id == "gpt-5-preview")
    assert m_preview.reasoning_levels == ["low", "high"]
    m_mini = next(m for m in result.items if m.id == "gpt-4.1-mini")
    assert m_mini.reasoning_levels == ["low"]


def test_codex_list_models_stale_cache_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Ensure home points to clean tmp_path so ~/.codex/models_cache.json is not present
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    c_dir = resolve_cache_dir(tmp_path / "chat")
    cache_path = get_model_cache_path(c_dir)
    fake_bin = _make_executable(tmp_path / "fail_codex", "#!/bin/sh\nexit 1\n")
    driver = CodexDriver()
    monkeypatch.setattr(driver, "detect", lambda _b: (fake_bin, "1.0"))
    monkeypatch.setattr(driver, "_probe_version", lambda _b: "1.0")

    key = make_cache_key("codex", fake_bin, "1.0")

    # Seed stale cache entry
    cached_items = [ModelInfo(id="cached-gpt-5", name="Cached GPT 5")]
    save_cached(
        cache_path,
        key,
        [m.to_dict() for m in cached_items],
        source="live",
        note=None,
    )

    # When live fails, stale cache is returned
    result = driver.list_models(fake_bin, refresh=True, cache_dir=c_dir)
    assert result.source == "live"
    assert "cached, refresh failed" in (result.note or "")
    assert result.items[0].id == "cached-gpt-5"


def test_codex_list_models_static_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    script = "#!/bin/sh\nexit 1\n"
    fake_bin = _make_executable(tmp_path / "fail_codex", script)
    driver = CodexDriver()
    result = driver.list_models(fake_bin, refresh=True, cache_dir=tmp_path / "chat")
    assert result.source == "static"
    assert len(result.items) >= len(DEFAULT_CODEX_MODELS)


# --- OmpDriver ---


def test_omp_list_models_live(tmp_path: Path) -> None:
    models_json = (
        '{"models": ['
        '{"name": "claude-3-7-sonnet", "provider": "anthropic"},'
        '{"name": "gpt-4o", "provider": "openai"}'
        "]}"
    )
    script = (
        f'#!/bin/sh\nif [ "$1" = "models" ]; then\n  echo \'{models_json}\'\n  exit 0\nfi\nexit 1\n'
    )
    fake_bin = _make_executable(tmp_path / "fake_omp", script)
    driver = OmpDriver()
    result = driver.list_models(fake_bin, refresh=True)
    assert result.source == "live"
    assert len(result.items) == 2
    assert result.items[0].id == "claude-3-7-sonnet"


def test_omp_list_models_fallback_on_empty(tmp_path: Path) -> None:
    # When omp returns empty models list (e.g. no provider key configured)
    script = (
        '#!/bin/sh\nif [ "$1" = "models" ]; then\n  echo \'{"models": []}\'\n  exit 0\nfi\nexit 1\n'
    )
    fake_bin = _make_executable(tmp_path / "empty_omp", script)
    driver = OmpDriver()
    result = driver.list_models(fake_bin, refresh=True)
    assert result.source == "static"
    assert result.note is not None
    assert len(result.items) == len(DEFAULT_OMP_MODELS)


# --- OpencodeDriver ---


def test_opencode_list_models_live(tmp_path: Path) -> None:
    script = (
        "#!/bin/sh\n"
        'if [ "$1" = "models" ]; then\n'
        '  echo "anthropic/claude-3-7-sonnet"\n'
        '  echo "openai/gpt-4o"\n'
        "  exit 0\n"
        "fi\n"
        "exit 1\n"
    )
    fake_bin = _make_executable(tmp_path / "fake_opencode", script)
    driver = OpencodeDriver()
    result = driver.list_models(fake_bin, refresh=True)
    assert result.source == "live"
    assert len(result.items) == 2
    assert result.items[0].id == "anthropic/claude-3-7-sonnet"


def test_opencode_list_models_fallback(tmp_path: Path) -> None:
    script = "#!/bin/sh\nexit 1\n"
    fake_bin = _make_executable(tmp_path / "fail_opencode", script)
    driver = OpencodeDriver()
    result = driver.list_models(fake_bin, refresh=True)
    assert result.source == "static"
    assert len(result.items) == len(DEFAULT_OPENCODE_MODELS)


# --- DevinDriver ---


def test_devin_list_models_live(tmp_path: Path) -> None:
    script = (
        "#!/bin/sh\n"
        'if [ "$1" = "models" ] && [ "$2" = "list" ]; then\n'
        '  echo \'[{"model_uid": "claude-sonnet-4", "label": "Claude Sonnet 4"}]\'\n'
        "  exit 0\n"
        "fi\n"
        "exit 1\n"
    )
    fake_bin = _make_executable(tmp_path / "fake_devin", script)
    driver = DevinDriver()
    result = driver.list_models(fake_bin, refresh=True)
    assert result.source == "live"
    assert len(result.items) == 1
    assert result.items[0].id == "claude-sonnet-4"


def test_devin_list_models_fallback(tmp_path: Path) -> None:
    script = "#!/bin/sh\nexit 1\n"
    fake_bin = _make_executable(tmp_path / "fail_devin", script)
    driver = DevinDriver()
    result = driver.list_models(fake_bin, refresh=True)
    assert result.source == "static"
    assert len(result.items) == len(DEFAULT_DEVIN_MODELS)


# --- Network Tests (Run only when VT_TEST_NETWORK=1) ---


@pytest.mark.network
def test_network_agy_live_models() -> None:
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("VT_TEST_NETWORK=1 required")
    path = shutil.which("agy")
    if not path:
        pytest.skip("agy binary not found")
    driver = AntigravityDriver()
    res = driver.list_models(path, refresh=True)
    assert res.source == "live"
    assert len(res.items) > 0


@pytest.mark.network
def test_network_claude_live_models() -> None:
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("VT_TEST_NETWORK=1 required")
    path = shutil.which("claude")
    if not path:
        pytest.skip("claude binary not found")
    driver = ClaudeDriver()
    res = driver.list_models(path, refresh=True)
    assert res.source == "static"
    assert len(res.items) > 0


@pytest.mark.network
def test_network_codex_live_models() -> None:
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("VT_TEST_NETWORK=1 required")
    path = shutil.which("codex")
    if not path:
        pytest.skip("codex binary not found")
    driver = CodexDriver()
    res = driver.list_models(path, refresh=True)
    assert res.source in ("live", "static")
    assert len(res.items) > 0


@pytest.mark.network
def test_network_omp_live_models() -> None:
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("VT_TEST_NETWORK=1 required")
    path = shutil.which("omp")
    if not path:
        pytest.skip("omp binary not found")
    driver = OmpDriver()
    res = driver.list_models(path, refresh=True)
    assert res.source in ("live", "static")
    assert len(res.items) > 0


@pytest.mark.network
def test_network_opencode_live_models() -> None:
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("VT_TEST_NETWORK=1 required")
    path = shutil.which("opencode")
    if not path:
        pytest.skip("opencode binary not found")
    driver = OpencodeDriver()
    res = driver.list_models(path, refresh=True)
    assert res.source == "live"
    assert len(res.items) > 0


@pytest.mark.network
def test_network_devin_live_models() -> None:
    if os.environ.get("VT_TEST_NETWORK") != "1":
        pytest.skip("VT_TEST_NETWORK=1 required")
    path = shutil.which("devin")
    if not path:
        pytest.skip("devin binary not found")
    driver = DevinDriver()
    res = driver.list_models(path, refresh=True)
    assert res.source in ("live", "static")
    assert len(res.items) > 0
