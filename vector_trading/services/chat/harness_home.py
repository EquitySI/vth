"""The home folder of a harness: where it is installed or keeps its settings (Spec 29 section 3
rule 6), and the variables its process gets for it."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from vector_trading.services.chat import harness_registry
from vector_trading.services.chat.drivers.base import Driver

if TYPE_CHECKING:
    from vector_trading.services.chat.harnesses import HarnessConfig

__all__ = [
    "HOME_VARIABLES",
    "driver_at_home",
    "harness_environment",
    "harness_home",
    "home_candidates",
    "home_variable_name",
]

#: The variable each harness reads for its own settings folder.
HOME_VARIABLES: dict[str, str] = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}
#: Where, inside a harness home, its program may be (the first existing file wins).
_HOME_SUBFOLDERS = (
    "bin",
    "local",
    ".local/bin",
    "local/node_modules/.bin",
    "node_modules/.bin",
    "",
)


def home_variable_name(harness: str) -> str:
    """``VT_<NAME>_HOME``: the variable that sets a harness home, for claude."""
    return "VT_" + re.sub(r"[^A-Za-z0-9]", "_", harness).upper() + "_HOME"


def harness_home(harness: str, h_cfg: HarnessConfig | None) -> Path | None:
    """The home folder of a harness: ``VT_<NAME>_HOME`` wins over ``home`` in harnesses.json."""
    raw = os.environ.get(home_variable_name(harness), "").strip()
    if not raw and h_cfg is not None and h_cfg.home:
        raw = h_cfg.home.strip()
    return Path(raw).expanduser() if raw else None


def home_candidates(binary_names: list[str], home: Path) -> list[Path]:
    """The files inside ``home`` that may be the program, most specific folder first."""
    names = list(binary_names)
    if sys.platform == "win32":
        names += [f"{n}{ext}" for n in binary_names for ext in (".exe", ".cmd")]
    return [home / sub / name if sub else home / name for sub in _HOME_SUBFOLDERS for name in names]


def harness_environment(harness: str, h_cfg: HarnessConfig | None) -> dict[str, str]:
    """The variables a harness process gets for its home folder (none when no home is set)."""
    home = harness_home(harness, h_cfg)
    cls = harness_registry.serving(harness)
    variable = cls.home_variable if cls is not None else HOME_VARIABLES.get(harness)
    if home is None or variable is None:
        return {}
    return {variable: str(home)}


def driver_at_home(driver: Driver, h_cfg: HarnessConfig | None) -> Driver:
    """The driver whose models, default model and cache are those of the harness's home."""
    return driver.at_home(harness_home(driver.name, h_cfg))
