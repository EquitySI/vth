"""Paths and limits of the application, read once from the environment (Spec 26 section 5)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    """Where things live. Every directory is created on first use."""

    home: Path
    data_dir: Path
    alphas_dir: Path
    profiles_dir: Path
    db_path: Path
    max_jobs: int
    max_upload_mb: int
    #: ``VT_DEMO_ONLY``: every venue call goes to a demo endpoint or none (``demo_only_from``).
    demo_only: bool = False

    def ensure(self) -> Settings:
        for directory in (self.data_dir, self.alphas_dir, self.profiles_dir, self.db_path.parent):
            directory.mkdir(parents=True, exist_ok=True)
        return self


def load_settings(env: dict[str, str] | None = None) -> Settings:
    """Settings from ``VT_*`` variables (defaults: the current directory)."""
    env = dict(os.environ if env is None else env)
    home = Path(env.get("VT_HOME", ".")).resolve()
    return Settings(
        home=home,
        data_dir=Path(env.get("VT_DATA_DIR", home / "data")).resolve(),
        alphas_dir=Path(env.get("VT_ALPHAS_DIR", home / "alphas")).resolve(),
        profiles_dir=Path(env.get("VT_PROFILES_DIR", home / "profiles")).resolve(),
        db_path=Path(env.get("VT_DB_PATH", home / "data" / "vt.sqlite")).resolve(),
        max_jobs=int(env.get("VT_MAX_JOBS", str(min(4, os.cpu_count() or 1)))),
        max_upload_mb=int(env.get("VT_MAX_UPLOAD_MB", "500")),
        demo_only=demo_only_from(env),
    )


#: The values of ``VT_DEMO_ONLY`` that leave demo-only mode off; every other value turns it on.
_DEMO_OFF = frozenset({"", "0", "false", "no", "off"})


def demo_only_from(env: Mapping[str, str] | None = None) -> bool:
    """Whether ``VT_DEMO_ONLY`` turns demo-only mode on (Spec 33 section 14.7).

    Unset, empty, ``0``, ``false``, ``no`` and ``off`` (any case) leave it off; any other value,
    a typo included, turns it on, because the mode only ever refuses.
    """
    source = os.environ if env is None else env
    return source.get("VT_DEMO_ONLY", "").strip().lower() not in _DEMO_OFF
