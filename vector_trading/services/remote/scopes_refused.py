"""Commands of distributed mode that no paired phone runs (Spec 30 section 4.2, Spec 28 3.2).

Kept apart from ``scopes.py`` so that module stays within its size and imports nothing new.
"""

from __future__ import annotations

#: The job registry stays at the main's own console; no phone screen reads it.
DISTRIBUTED_REFUSED: frozenset[str] = frozenset(
    {
        "jobs list",
        "jobs show",
        "jobs cancel",
        "jobs retry",
    }
)

__all__ = ["DISTRIBUTED_REFUSED"]
