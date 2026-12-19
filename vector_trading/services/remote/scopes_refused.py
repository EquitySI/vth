"""Commands of distributed mode that no paired phone runs (Spec 30 section 4.2, Spec 28 3.2).

Kept apart from ``scopes.py`` so that module stays within its size and imports nothing new.
"""

from __future__ import annotations

#: Pairing workers, naming devices and the job registry stay at the main's own console;
#: ``jobs list`` and ``jobs show`` are open to an ``operator`` laptop, not to a phone.
DISTRIBUTED_REFUSED: frozenset[str] = frozenset(
    {
        "jobs list",
        "jobs show",
        "jobs cancel",
        "jobs retry",
        "jobs import",
        "nodes pair-code",
        "nodes add",
        "nodes list",
        "nodes status",
        "nodes revoke",
        "nodes ready",
        "nodes rename",
        "nodes reset-id",
        "nodes self",
        "remote rename",
    }
)

__all__ = ["DISTRIBUTED_REFUSED"]
