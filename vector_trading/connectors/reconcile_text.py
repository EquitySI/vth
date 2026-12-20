"""The reconcile step of a connector message after an order request whose outcome is unknown.

Spec 33 section 5.6: ``open_orders`` plus ``fills_since`` is the only reconciliation path, and an
intent goes out under a new id only once the venue shows no order for the old one. Every such
message, at a venue connector or at the connector service, ends with this one text, written as
``f"Reconcile at <venue> {RECONCILE_WITH}"`` (or ``reconcile`` after "then").
"""

from __future__ import annotations

__all__ = ["RECONCILE_WITH"]

RECONCILE_WITH = "with open_orders and fills_since before using a new id."
