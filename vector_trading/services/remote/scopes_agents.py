"""The rows with which a paired phone sets up agents (Spec 30 section 4.1, decision D-150).

They are the phone's alone: a paired laptop leaves them out (``scopes_nodes.py``), and the agents'
own list for a phone's chat is written out in ``services/bots/scopes.py`` (``REMOTE_ALLOWED``).
"""

from __future__ import annotations

from collections.abc import Mapping

from vector_trading.services.remote.scopes_rule import Rule

AGENT_SETUP: Mapping[str, Rule] = {}

__all__ = ["AGENT_SETUP"]
