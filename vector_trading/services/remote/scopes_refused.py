"""Commands no paired phone runs: distributed mode, research commands the phone has no screen
for, the agent page (Spec 30 section 4.2, Spec 28 3.2) and the plugin reads of the desktop app (a
phone has no Plugins page and no JS plugin tab).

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
        # Spec 33 section 14.8: a live session is started, read and stopped at the PC.
        "live start",
        "live status",
        "live stop",
    }
)

#: Setting up departments and agents, their files, schedules, commands and secrets stay at the PC,
#: and so do the agent page's needs, skill switches, share requests (UX11-12) and avatar (UX11-13).
AGENTS_REFUSED: frozenset[str] = frozenset(
    {
        "departments show",
        "departments create",
        "departments edit",
        "departments delete",
        "bots create",
        "bots edit",
        "bots enable",
        "bots disable",
        "bots delete",
        "bots move",
        "bots agent show",
        "bots agent set",
        "bots agent reset",
        "bots soul show",
        "bots soul set",
        "bots soul reset",
        "bots profile show",
        "bots templates list",
        "bots templates show",
        "bots shared-skills list",
        "bots shared-skills show",
        "bots shared-skills set",
        "bots shared-skills delete",
        "bots migrate",
        "bots skills list",
        "bots skills show",
        "bots skills set",
        "bots skills delete",
        "bots memory set",
        "bots memory append",
        "bots memory delete",
        "bots files list",
        "bots files read",
        "bots files write",
        "bots files delete",
        "bots audit",
        "bots schedules add",
        "bots schedules board",
        "bots schedules config",
        "bots schedules delete",
        "bots schedules edit",
        "bots schedules preview",
        "bots schedules run-due",
        "bots schedules daemon",
        "bots schedules log",
        "bots commands add",
        "bots commands list",
        "bots commands remove",
        "bots secrets set",
        "bots secrets list",
        "bots secrets delete",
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

#: The reads of the Plugins page and of a JS plugin's tab (``cli/commands/plugins_catalog.py``,
#: ``plugins_desktop.py``).
PLUGIN_READS_REFUSED: frozenset[str] = frozenset(
    {
        "plugins asset",
        "plugins catalog",
        "plugins entry",
        "plugins js-datasets",
        "plugins js-file",
        "plugins js-history",
        "plugins offers",
    }
)

__all__ = ["AGENTS_REFUSED", "DISTRIBUTED_REFUSED", "PLUGIN_READS_REFUSED"]
