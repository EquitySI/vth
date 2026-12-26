"""The rows with which a paired phone sets up agents (Spec 30 section 4.1, decision D-150).

They are the phone's alone: a paired laptop leaves them out and keeps its own schedule rows
(``scopes_nodes.py``), and the agents' own list for a phone's chat is written out in
``services/bots/scopes.py`` (``REMOTE_ALLOWED``).
"""

from __future__ import annotations

from collections.abc import Mapping

from vector_trading.services.remote.scopes_rule import OptionKind, Rule

#: When a schedule fires, in the words a person fills in.
_TRIGGER: Mapping[str, OptionKind] = {
    "--at": "str",
    "--every": "str",
    "--repeat": "str",
    "--time": "str",
    "--days": "str",
    "--month-day": "int",
    "--tz": "str",
}

AGENT_SETUP: Mapping[str, Rule] = {
    "bots templates list": Rule("bots templates list", 0, 0, {}),
    # The PC makes the id from the name. Platform access, a department and harness arguments are
    # set at the PC.
    "bots create": Rule(
        "bots create",
        0,
        0,
        {
            "--name": "str",
            "--description": "str",
            "--harness": "str",
            "--model": "str",
            "--reasoning": "str",
            "--template": "str",
        },
    ),
    "bots edit": Rule(
        "bots edit",
        1,
        1,
        {
            "--name": "str",
            "--description": "str",
            "--harness": "str",
            "--model": "str",
            "--clear-model": "flag",
            "--reasoning": "str",
            "--clear-reasoning": "flag",
        },
    ),
    "bots enable": Rule("bots enable", 1, 1, {}),
    "bots disable": Rule("bots disable", 1, 1, {}),
    # To the trash of the PC, with its schedules; deleting for good stays at the PC.
    "bots delete": Rule("bots delete", 1, 1, {}),
    "bots avatar": Rule("bots avatar", 1, 1, {"--style": "int", "--tint": "int", "--read": "flag"}),
    "bots skills list": Rule("bots skills list", 1, 1, {}),
    "bots skills show": Rule("bots skills show", 2, 2, {}),
    "bots skills enable": Rule("bots skills enable", 2, 2, {}),
    "bots skills disable": Rule("bots skills disable", 2, 2, {}),
    "bots soul show": Rule("bots soul show", 1, 1, {}),
    # The text comes on standard input, within the command's own limit. The phone sets up the other
    # agents; the chief's soul and schedules, and a department head's, are set at the PC.
    "bots soul set": Rule(
        "bots soul set", 2, 2, {"--if-match": "str"}, stdin_bytes=16_384, not_leads=True
    ),
    "chat sessions home": Rule("chat sessions home", 0, 0, {"--bot": "str"}),
    "chat sessions renew": Rule("chat sessions renew", 0, 0, {"--bot": "str", "--if-home": "str"}),
    # Fire times of a trigger, nothing is saved. A cron expression is typed at the PC.
    "bots schedules preview": Rule("bots schedules preview", 0, 0, {**_TRIGGER, "--count": "int"}),
    # An agent's task on standard input: 8,000 characters of at most 4 bytes. A command, a prompt
    # file, a harness and a worker are chosen at the PC.
    "bots schedules add": Rule(
        "bots schedules add",
        2,
        2,
        {**_TRIGGER, "--name": "str", "--paused": "flag"},
        stdin_bytes=32_768,
        not_leads=True,
    ),
}

__all__ = ["AGENT_SETUP"]
