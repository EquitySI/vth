"""The order commands an agent runs with nobody asked: those on a proved demo account (FINAL-54).

:func:`allows` answers for one command line. It reads the account the command itself will use, with
the command's own parser, loads that stored account from the home the command will use, and hands
it to ``live_session_base.require_demo_account``, the one demo check of whatever trades without a
person. Any doubt is ``False``, and the caller then decides as it does for every other account: an
answer here only ever adds a permission. ``ConnectorService`` checks the account again before each
order it sends for an agent (Spec 33 section 14.10).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from vector_trading.connectors.service import AccountRef

__all__ = ["TARGET_OF", "account_of", "allows"]

#: Each order command and the one parameter that names its account.
TARGET_OF: Final[Mapping[str, str]] = {
    "connectors submit": "target",
    "connectors cancel": "target",
    "connectors halt": "target",
    "live run": "connector",
    "exec run": "account",
}

#: Parameters an agent never sets here: ``--home`` names another home, so another account, and a
#: strategy version is the person's to choose (Spec 40 section 10.4); the account's own version
#: runs without ``--strategy``.
_REFUSED: Final = frozenset({"home", "strategy"})

#: Windows expands these in the words of a command line after the scope has read them.
_EXPANDED: Final = frozenset("*?[~$%") if os.name == "nt" else frozenset()


def account_of(path: str, command: Any, tail: list[str]) -> AccountRef | None:
    """The ``<connector>:<account>`` that ``command`` run with ``tail`` uses, or ``None`` in doubt.

    ``tail`` is read by the parser of the command object that runs it, so an ``=`` form, a short
    option or a value that looks like an option mean here what they mean there. A word left over
    and an option given twice are a doubt, so no second account can stand beside the first.
    """
    from vector_trading.connectors.service import AccountRef

    if any(char in word for word in tail for char in _EXPANDED):
        return None
    try:
        ctx = command.context_class(command, info_name=path.split()[-1], **command.context_settings)
        given, left, order = command.make_parser(ctx).parse_args(args=list(tail))
        once = [param.name for param in order if not param.multiple]
        if left or len(once) != len(set(once)) or _REFUSED & given.keys():
            return None
        return AccountRef.parse(given[TARGET_OF[path]])
    except Exception:  # whatever is wrong, the account is not known
        return None


def allows(
    path: str, command: Any, tail: list[str], environ: Mapping[str, str] | None = None
) -> bool:
    """Whether an agent may run the order command ``path`` with ``tail`` without a person.

    ``environ`` is the environment the command reads its home from (this process's). No option and
    no variable decides: only the stored account does.
    """
    from vector_trading.connectors.credentials import FileStore
    from vector_trading.services.live_session_base import require_demo_account
    from vector_trading.services.settings import load_settings

    source = dict(os.environ if environ is None else environ)
    account = account_of(path, command, tail) if path in TARGET_OF else None
    # The guard reads the bot from the stripped VT_HOME: one with spaces would be another home.
    home = source.get("VT_HOME", "")
    if account is None or not home or home != home.strip():
        return False
    try:
        store = FileStore(load_settings(source).home / "connectors", env=source)
        require_demo_account(store.load(account.connector, account.account))
    except Exception:  # not proved, not readable or not there
        return False
    return True
