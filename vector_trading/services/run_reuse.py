"""Which stored runs a later run with the same ``config_hash`` may reuse (Spec 12 section 5.2).

A run started with ``unsafe_imports`` (a backtest or an optimization) is never reused: the
modules its alpha imports are not part of its ``config_hash``. It stores the never-reuse mark when
it ends (:func:`unsafe_run` gives the reason) and takes no stored result.
"""

from __future__ import annotations

from typing import Any

UNSAFE_IMPORTS = (
    "it was started with --unsafe-imports, and the modules its alpha imports are not part of "
    "its config_hash, so it is never reused"
)


def unsafe_run(request: Any) -> str | None:
    """Why a run with this ``request`` is never reused, when it was started with
    ``unsafe_imports``; ``None`` otherwise."""
    if isinstance(request, dict) and request.get("unsafe_imports") is True:
        return UNSAFE_IMPORTS
    return None


def never_reuse(run: dict[str, Any] | None) -> bool:
    """A stored run with the never-reuse mark or without readable diagnostics (fail closed)."""
    diagnostics = (run or {}).get("diagnostics")
    return not isinstance(diagnostics, dict) or "reuse" in diagnostics
