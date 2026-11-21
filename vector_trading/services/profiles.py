"""Market profiles: the built-in ``binance_spot`` and user YAML files (Spec 07)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from vector_trading import _core
from vector_trading.errors import ConfigError, ProfileValidationError
from vector_trading.services.settings import Settings

BUILTIN_DIR = Path(__file__).resolve().parent.parent / "profiles"


def _problems(exc: Exception) -> list[str]:
    text = str(exc).splitlines()
    problems = [line.strip()[2:] for line in text if line.strip().startswith("- ")]
    return problems or [str(exc)]


def parse_profile(text: str) -> Any:
    """A ``MarketProfile`` from YAML text; raises ``ProfileValidationError`` with every problem."""
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ProfileValidationError(f"profile is not valid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise ProfileValidationError("profile must be a YAML mapping of field names to values.")
    return _core.MarketProfile.from_dict(data)


def _files(settings: Settings) -> dict[str, tuple[Path, bool]]:
    files: dict[str, tuple[Path, bool]] = {}
    for builtin in sorted(BUILTIN_DIR.glob("*.yaml")):
        files[builtin.stem] = (builtin, True)
    if settings.profiles_dir.is_dir():
        for path in sorted(settings.profiles_dir.glob("*.yaml")):
            files.setdefault(path.stem, (path, False))
    return files


def list_profiles(settings: Settings) -> list[dict[str, Any]]:
    """Every profile with its validity; an invalid file is listed with its problems."""
    out: list[dict[str, Any]] = []
    for profile_id, (path, builtin) in _files(settings).items():
        row: dict[str, Any] = {"id": profile_id, "builtin": builtin, "file": path.name}
        try:
            row["profile"] = parse_profile(path.read_text()).to_dict()
            row["valid"], row["problems"] = True, []
        except Exception as exc:
            row["profile"], row["valid"], row["problems"] = None, False, _problems(exc)
        out.append(row)
    return out


def get_profile(settings: Settings, profile_id: str) -> Any:
    """The ``MarketProfile`` ``profile_id``."""
    files = _files(settings)
    if profile_id not in files:
        raise ConfigError(
            f"profile '{profile_id}' was not found. Available: {', '.join(files) or 'none'}."
        )
    return parse_profile(files[profile_id][0].read_text())


def validate_yaml(text: str) -> dict[str, Any]:
    """``{valid, problems, profile}`` for YAML text (the UI shows every problem at once)."""
    try:
        return {"valid": True, "problems": [], "profile": parse_profile(text).to_dict()}
    except Exception as exc:
        return {"valid": False, "problems": _problems(exc), "profile": None}
