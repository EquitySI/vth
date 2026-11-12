"""Reconciler turning target weights into discrete executable orders."""

from collections.abc import Mapping

__all__ = ["reconcile"]


def reconcile(
    account: object,
    target_weights: Mapping[str, float],
    prices: Mapping[str, float],
) -> list[object]:
    """Reconcile target portfolio weights with current positions into order intents."""
    raise NotImplementedError("reconcile is not yet implemented")
