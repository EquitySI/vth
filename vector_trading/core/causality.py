"""Causality and Look-Ahead Bias Prevention Engine."""

import contextvars
from contextlib import contextmanager

_current_phase: contextvars.ContextVar[str] = contextvars.ContextVar(
    "current_phase", default="SIGNAL"
)


class LookaheadBiasError(RuntimeError):
    """Raised when an operation peeks into future data during signal generation."""

    pass


class CausalityContext:
    """Manages execution phases for look-ahead protection."""

    @classmethod
    def get_phase(cls) -> str:
        return _current_phase.get()

    @classmethod
    def set_phase(cls, phase: str):
        _current_phase.set(phase)

    @classmethod
    def is_signal_phase(cls) -> bool:
        return _current_phase.get() == "SIGNAL"


@contextmanager
def target_context():
    """Context manager allowing forward shifts (e.g. shift(-1)) for label/target creation.

    Example:
        with target_context():
            df['fwd_ret'] = df['close'].shift(-1) / df['close'] - 1.0
    """
    token = _current_phase.set("LABEL")
    try:
        yield
    finally:
        _current_phase.reset(token)
