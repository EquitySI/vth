"""The rows with which a paired phone sets up agents (Spec 30 section 4.1, decision D-150).

They are the phone's alone: a paired laptop leaves them out (``scopes_nodes.py``), and the agents'
own list for a phone's chat is written out in ``services/bots/scopes.py`` (``REMOTE_ALLOWED``).
"""

from __future__ import annotations

from collections.abc import Mapping

from vector_trading.services.remote.scopes_rule import Rule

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
    "chat sessions home": Rule("chat sessions home", 0, 0, {"--bot": "str"}),
    "chat sessions renew": Rule("chat sessions renew", 0, 0, {"--bot": "str", "--if-home": "str"}),
}

__all__ = ["AGENT_SETUP"]
