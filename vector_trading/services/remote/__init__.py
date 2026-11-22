"""Remote mode services: device store, pairing, token authentication, and scopes."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path


def remote_dir(home: Path) -> Path:
    """Return <home>/remote, ensuring the directory exists with mode 0700 (Spec 30 §3.8, §3.12)."""
    p = home.resolve() / "remote"
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            p.chmod(0o700)
    return p


__all__ = ["remote_dir"]
