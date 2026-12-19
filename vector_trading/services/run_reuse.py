"""Which stored runs a later run with the same ``config_hash`` may reuse (Spec 12 section 5.2).

A run started with ``unsafe_imports`` is never reused: the modules its alpha imports are not
part of its ``config_hash``. It stores the never-reuse mark when it ends, and a stored run whose
request has ``unsafe_imports`` is refused even without the mark.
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
    """A stored run with the never-reuse mark, without readable diagnostics (fail closed) or
    whose request has ``unsafe_imports``."""
    diagnostics = (run or {}).get("diagnostics")
    if not isinstance(diagnostics, dict) or "reuse" in diagnostics:
        return True
    return unsafe_run((run or {}).get("request")) is not None
