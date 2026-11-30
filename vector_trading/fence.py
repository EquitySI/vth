"""The run-time half of the alpha fence (Spec 11 section 4.2): is alpha code on the stack?

Every alpha source runs in a module whose name starts with :data:`ALPHA_MODULE`
(``registry.load_source``), so every frame of alpha code, and of every function or class it
made, has that name in its globals. The import check refuses source that rebinds
``__name__``. The command runner, the store and the unchecked load ask :func:`alpha_on_stack`
(or :func:`refuse_alpha_code`) and refuse while it is True. This module imports nothing heavy,
so the command runner can ask it without loading the engine.
"""

from __future__ import annotations

import sys
from types import FrameType

#: The name prefix of the module each alpha source runs in.
ALPHA_MODULE = "_alpha_"


def alpha_on_stack() -> bool:
    """True when a frame of alpha code is on the calling thread's stack."""
    frame: FrameType | None = sys._getframe(1)
    while frame is not None:
        if str(frame.f_globals.get("__name__", "")).startswith(ALPHA_MODULE):
            return True
        frame = frame.f_back
    return False


def refuse_alpha_code(what: str) -> None:
    """Raise ``ConfigError`` naming ``what`` when alpha code is on the stack (Spec 11 section
    4.2). The error class is imported only then: alpha code runs with the engine loaded."""
    if not alpha_on_stack():
        return
    from vector_trading.errors import ConfigError

    raise ConfigError(
        f"{what} cannot be used from alpha code: an alpha computes weights from the df it is "
        "given, runs no vth command and opens no store."
    )
