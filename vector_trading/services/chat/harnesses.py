"""Harness registry, detection and configuration for agent CLIs.

Manages persistent JSON configuration in ``<home>/chat/harnesses.json`` with atomic writes,
discovers installed binaries on the host system, and routes commands to appropriate drivers.
"""

from __future__ import annotations

import contextlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vector_trading.errors import ConfigError
from vector_trading.services.chat.drivers import (
    AntigravityDriver,
    ClaudeDriver,
    CodexDriver,
    DevinDriver,
    Driver,
    GrokDriver,
    OmpDriver,
    OpencodeDriver,
    PlannedDriver,
    QwenDriver,
)

__all__ = [
    "ChatConfig",
    "HarnessConfig",
    "HarnessInfo",
    "get_chat_dir",
    "get_config_path",
    "get_db_path",
    "get_driver",
    "list_harnesses",
    "load_config",
    "save_config",
    "update_harness_config",
]

KNOWN_DRIVERS: dict[str, Driver] = {
    "agy": AntigravityDriver(),
    "claude": ClaudeDriver(),
    "codex": CodexDriver(),
    "devin": DevinDriver(),
    "grok": GrokDriver(),
    "omp": OmpDriver(),
    "opencode": OpencodeDriver(),
    "qwen": QwenDriver(),
}


def get_chat_dir(home: Path) -> Path:
    """The directory where chat databases and configuration live."""
    return home / "chat"


def get_config_path(home: Path) -> Path:
    """The path to harnesses.json."""
    return get_chat_dir(home) / "harnesses.json"


def get_db_path(home: Path) -> Path:
    """The path to chat.sqlite3."""
    return get_chat_dir(home) / "chat.sqlite3"


@dataclass
class HarnessConfig:
    """Configuration for an individual agent harness."""

    path: str | None = None
    enabled: bool = True
    default_model: str = ""
    extra_args: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "enabled": self.enabled,
            "default_model": self.default_model,
            "extra_args": self.extra_args,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HarnessConfig:
        return cls(
            path=data.get("path"),
            enabled=bool(data.get("enabled", True)),
            default_model=str(data.get("default_model", "")),
            extra_args=list(data.get("extra_args") or []),
        )


@dataclass
class ChatConfig:
    """Overall chat configuration file structure."""

    harnesses: dict[str, HarnessConfig] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "harnesses": {k: v.to_dict() for k, v in self.harnesses.items()},
        }


@dataclass(frozen=True)
class HarnessInfo:
    """Discovered and configured state of a harness."""

    name: str
    display_name: str
    status: str  # ready | not_detected | disabled | planned
    detected: bool
    path: str | None
    version: str | None
    enabled: bool
    default_model: str
    extra_args: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "status": self.status,
            "detected": self.detected,
            "path": self.path,
            "version": self.version,
            "enabled": self.enabled,
            "default_model": self.default_model,
            "extra_args": self.extra_args,
        }


def load_config(config_path: Path) -> ChatConfig:
    """Load harnesses.json, raising ConfigError on invalid JSON."""
    if not config_path.exists():
        return ChatConfig()

    try:
        content = config_path.read_text(encoding="utf-8")
        if not content.strip():
            return ChatConfig()
        raw = json.loads(content)
    except Exception as exc:
        raise ConfigError(
            f"Invalid harness configuration file: {config_path}. Fix or remove the file."
        ) from exc

    if not isinstance(raw, dict):
        raise ConfigError(
            f"Invalid harness configuration file: {config_path}. Expected a JSON object."
        )

    harnesses_raw = raw.get("harnesses", {})
    if not isinstance(harnesses_raw, dict):
        raise ConfigError(
            f"Invalid harness configuration file: {config_path}. 'harnesses' must be a JSON object."
        )

    parsed: dict[str, HarnessConfig] = {}
    for name, item in harnesses_raw.items():
        if isinstance(item, dict):
            parsed[name] = HarnessConfig.from_dict(item)

    return ChatConfig(harnesses=parsed)


def save_config(config_path: Path, config: ChatConfig) -> None:
    """Save harnesses.json atomically."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = config_path.with_name(f"{config_path.name}.tmp.{os.getpid()}")
    try:
        tmp_path.write_text(json.dumps(config.to_dict(), indent=2), encoding="utf-8")
        tmp_path.replace(config_path)
    except Exception as exc:
        if tmp_path.exists():
            with contextlib.suppress(Exception):
                tmp_path.unlink()
        raise ConfigError(f"Failed to save harness config to {config_path}: {exc}") from exc


def get_driver(name: str) -> Driver:
    """Retrieve driver by harness name."""
    driver = KNOWN_DRIVERS.get(name)
    if driver is None:
        raise ConfigError(
            f"Unknown harness '{name}'. Available: {', '.join(sorted(KNOWN_DRIVERS))}."
        )
    return driver


def list_harnesses(config: ChatConfig) -> list[HarnessInfo]:
    """List all known harnesses with detection and configuration status."""
    result: list[HarnessInfo] = []
    for name, driver in KNOWN_DRIVERS.items():
        h_cfg = config.harnesses.get(name)
        cfg_path = h_cfg.path if h_cfg else None
        enabled = h_cfg.enabled if h_cfg else True
        extra_args = h_cfg.extra_args if h_cfg else []
        default_model = (
            h_cfg.default_model
            if (h_cfg and h_cfg.default_model)
            else getattr(driver, "default_model", "")
        )

        is_planned = isinstance(driver, PlannedDriver)
        path, version = driver.detect(configured_path=cfg_path)
        detected = path is not None

        if is_planned:
            status = "planned"
        elif not detected:
            status = "not_detected"
        elif not enabled:
            status = "disabled"
        else:
            status = "ready"

        result.append(
            HarnessInfo(
                name=name,
                display_name=driver.display_name,
                status=status,
                detected=detected,
                path=path,
                version=version,
                enabled=enabled,
                default_model=default_model,
                extra_args=extra_args,
            )
        )
    return result


def update_harness_config(
    config_path: Path,
    name: str,
    path: str | None = None,
    model: str | None = None,
    enabled: bool | None = None,
    extra_args: list[str] | None = None,
) -> HarnessInfo:
    """Update settings for a harness and persist to harnesses.json."""
    driver = get_driver(name)
    cfg = load_config(config_path)
    h_cfg = cfg.harnesses.get(name, HarnessConfig())

    if path is not None:
        h_cfg.path = path.strip() if path.strip() else None
    if model is not None:
        h_cfg.default_model = model.strip()
    if enabled is not None:
        h_cfg.enabled = enabled
    if extra_args is not None:
        h_cfg.extra_args = extra_args

    cfg.harnesses[name] = h_cfg
    save_config(config_path, cfg)

    # Re-evaluate status
    resolved_path, version = driver.detect(configured_path=h_cfg.path)
    detected = resolved_path is not None
    is_planned = isinstance(driver, PlannedDriver)

    if is_planned:
        status = "planned"
    elif not detected:
        status = "not_detected"
    elif not h_cfg.enabled:
        status = "disabled"
    else:
        status = "ready"

    return HarnessInfo(
        name=name,
        display_name=driver.display_name,
        status=status,
        detected=detected,
        path=resolved_path,
        version=version,
        enabled=h_cfg.enabled,
        default_model=h_cfg.default_model or getattr(driver, "default_model", ""),
        extra_args=h_cfg.extra_args,
    )
