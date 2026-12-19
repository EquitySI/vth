"""Commands no paired phone runs: distributed mode, research commands the phone has no screen
for and the agent page (Spec 30 section 4.2, Spec 28 3.2).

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
        # UX11-05: alpha files and strategy texts; strategies never reach the phone (Spec 40
        # section 10.4).
        "alphas archive",
        "alphas duplicate",
        "alphas unarchive",
        "strategies method-templates",
        # UX11-14: a sign-in with typed credentials stays at the main's own console.
        "connectors test",
        # UX11-38: attaching a file sends its content to a model provider, and the agent's
        # pictures stay on the PC; both are a person's act at the PC (`chat send --file` is
        # outside the phone's `chat send` options too).
        "chat files add",
        "chat pictures",
    }
)

#: The agent page's needs, skill switches, share requests (UX11-12) and avatar (UX11-13) stay at
#: the PC.
AGENTS_REFUSED: frozenset[str] = frozenset(
    {
        "bots avatar",
        "bots needs",
        "bots skills enable",
        "bots skills disable",
        "bots shared-skills request",
        "bots shared-skills pending",
        "bots shared-skills approve",
        "bots shared-skills deny",
    }
)

__all__ = ["AGENTS_REFUSED", "DISTRIBUTED_REFUSED"]
