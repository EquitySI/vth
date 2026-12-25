"""What an agent runs on a proved demo account with nobody asked: orders (FINAL-54) and the commands
that read what became of them (FINAL-58).

:func:`allows` answers for one command line. It reads the account the command itself will use, with
the command's own parser, loads that stored account from the home the command will use, and hands
it to ``live_session_base.require_demo_account``, the one demo check of whatever trades without a
person. Any doubt is ``False``, and the caller then decides as it does for every other account: an
answer here only ever adds a permission. ``ConnectorService`` checks the account again before each
order it sends for an agent (Spec 33 section 14.10).

:func:`asks_help` knows a line that only prints the help of an order command. It runs nothing, so no
account is asked.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, NamedTuple

if TYPE_CHECKING:
    from vector_trading.connectors.service import AccountRef

__all__ = [
    "READ_OF",
    "TARGET_OF",
    "account_of",
    "allows",
    "asks_help",
    "can_trade",
    "names_no_account",
]

#: Each order command and the one parameter that names its account.
TARGET_OF: Final[Mapping[str, str]] = {
    "connectors submit": "target",
    "connectors cancel": "target",
    "connectors halt": "target",
    "live run": "connector",
    "exec run": "account",
}

#: Each command that reads what became of an order, likewise. ``connectors positions`` reads every
#: account and has no such parameter, so no line of it names one; ``connectors account`` shows the
#: positions of one account.
READ_OF: Final[Mapping[str, str]] = {
    "connectors orders": "target",
    "connectors fills": "target",
    "connectors positions": "target",
    "connectors account": "target",
    "connectors log": "target",
}

#: Parameters an agent never sets here: ``--home`` names another home, so another account, and a
#: strategy version is the person's to choose (Spec 40 section 10.4); the account's own version
#: runs without ``--strategy``.
_REFUSED: Final = frozenset({"home", "strategy"})

#: Windows expands these in the words of a command line after the scope has read them.
_EXPANDED: Final = frozenset("*?[~$%") if os.name == "nt" else frozenset()


class _Line(NamedTuple):
    """The words of one command line as the command's own parser reads them."""

    given: Mapping[str, Any]
    left: list[str]
    order: list[Any]
    #: The parameter ``--help`` sets. The command handles it before every other one, and ends.
    help: str


def _read(path: str, command: Any, tail: list[str]) -> _Line | None:
    """``tail`` as the parser of the command object that runs it reads it, or ``None`` in doubt.

    So an ``=`` form, a short option or a value that looks like an option mean here what they mean
    there.
    """
    if any(char in word for word in tail for char in _EXPANDED):
        return None
    try:
        ctx = command.context_class(command, info_name=path.split()[-1], **command.context_settings)
        given, left, order = command.make_parser(ctx).parse_args(args=list(tail))
        return _Line(given, left, order, command.get_help_option(ctx).name)
    except Exception:  # the command cannot run as it is written
        return None


def asks_help(path: str, command: Any, tail: list[str]) -> bool:
    """Whether the order command ``path`` with ``tail`` prints its help and does nothing else.

    ``--help`` as the value of another option, or after ``--``, asks for no help.
    """
    line = _read(path, command, tail) if path in TARGET_OF and "--help" in tail else None
    return line is not None and line.given.get(line.help) is True


def names_no_account(path: str, command: Any, tail: list[str]) -> bool:
    """Whether the line of the order command ``path`` is clear and names no account at all."""
    line = _read(path, command, tail) if path in TARGET_OF else None
    return line is not None and line.given.get(TARGET_OF[path]) is None


def account_of(path: str, command: Any, tail: list[str]) -> AccountRef | None:
    """The ``<connector>:<account>`` that ``command`` run with ``tail`` uses, or ``None`` in doubt.

    A word left over and an option given twice are a doubt, so no second account can stand beside
    the first.
    """
    from vector_trading.connectors.service import AccountRef

    line = _read(path, command, tail)
    if line is None:
        return None
    given, left, order, _ = line
    try:
        once = [param.name for param in order if not param.multiple]
        if left or len(once) != len(set(once)) or _REFUSED & given.keys():
            return None
        return AccountRef.parse(given[TARGET_OF.get(path) or READ_OF[path]])
    except Exception:  # whatever is wrong, the account is not known
        return None


def allows(
    path: str, command: Any, tail: list[str], environ: Mapping[str, str] | None = None
) -> bool:
    """Whether an agent may run the order or read command ``path`` with ``tail`` without a person.

    ``environ`` is the environment the command reads its home from (this process's). No option and
    no variable decides: only the stored account does.
    """
    from vector_trading.connectors.credentials import FileStore
    from vector_trading.services.live_session_base import require_demo_account
    from vector_trading.services.settings import load_settings

    source = dict(os.environ if environ is None else environ)
    known = path in TARGET_OF or path in READ_OF
    account = account_of(path, command, tail) if known else None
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


def can_trade(home: Path) -> bool:
    """Whether ``home`` holds a proved demo account that can send: one with a cap for its orders.

    Only the instructions of a bot rest on this; it permits nothing. An account that cannot be read
    is a doubt about all of them.
    """
    root = home / "connectors"
    if not any(root.glob("*.enc")):  # most homes: nothing of the connectors is imported
        return False
    from vector_trading.connectors.credentials import FileStore
    from vector_trading.services.live_session_base import SessionRefused, require_demo_account

    try:
        documents = FileStore(root).list()
    except Exception:
        return False
    for document in documents:
        if document.max_order_value is None:
            continue
        try:
            require_demo_account(document)
        except SessionRefused:
            continue
        return True
    return False
