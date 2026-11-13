"""Utility functions for technical analysis and expression composition."""

__all__ = ["if_else", "ref", "ts_latch"]


def ref(s: object, n: int = 1) -> object:
    """Shift a Series by n periods into the past."""
    raise NotImplementedError("ref is not yet implemented")


def if_else(condition: object, true_value: object, false_value: object) -> object:
    """Conditional element-wise choice between two values or Series."""
    raise NotImplementedError("if_else is not yet implemented")


def ts_latch(s: object) -> object:
    """Forward-fill non-zero signals until the next signal."""
    raise NotImplementedError("ts_latch is not yet implemented")
