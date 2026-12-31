"""The ``operator`` and ``worker`` scopes of distributed mode (Spec 28 section 3.2).

- ``worker``: what a main may run at a worker it paired with through the gateway: ``version`` and
  ``nodes ready``. Dispatched compute jobs go through the node routes of ``vth serve --node``
  (``server/node_routes.py``), checked by ``services/dispatch/rules.py``.
- ``operator``: a laptop or desktop paired with the main. Everything the ``mobile`` scope reads
  less the phone's rows that set up agents (``AGENT_SETUP``), plus starting backtests,
  optimizations and data downloads, paper control, schedules (a command
  schedule of a registered command included), run logs, halting an account and the job list.
  Never a live run, a key, an account's setup, pairing or devices, and never registering a command
  or a secret.

An operator command takes the options of the command itself, less :data:`OPERATOR_DENIED_OPTIONS`
(another home, or a file on the main named by path), and the gateway runs it with no standard
input (Spec 30 section 3.9) but for ``exec profiles check``, a row of the phone too.
"""

from __future__ import annotations

import functools
import shlex
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from vector_trading.product import PROG
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import MOBILE, SCOPES, OptionKind, Rule
from vector_trading.services.remote.scopes_agents import AGENT_SETUP

#: Commands that run only when the person types them on the PC's own terminal (Spec 32 section
#: 10.16): every device scope refuses them, and so do the bot scopes.
TERMINAL_ONLY: frozenset[str] = frozenset({"bots commands add", "bots secrets set"})

WORKER: Mapping[str, Rule] = {
    "version": Rule("version", 0, 0, {}),
    "nodes ready": Rule("nodes ready", 0, 0, {}),
}

#: The commands an operator may run beyond the ``mobile`` reads (decision 7 of the plan).
OPERATOR_COMMANDS: frozenset[str] = frozenset(
    {
        "backtest",
        "compare",
        "check",
        "optimize",
        "data download",
        "paper start",
        "paper status",
        "paper pause",
        "paper resume",
        "paper stop",
        "paper table",
        "bots schedules list",
        "bots schedules show",
        "bots schedules add",
        "bots schedules edit",
        "bots schedules pause",
        "bots schedules resume",
        "bots schedules delete",
        "bots schedules preview",
        "bots schedules status",
        "bots schedules run",
        "bots schedules runs",
        "bots schedules log",
        "bots schedules board",
        "bots commands list",
        "connectors halt",
        "jobs list",
        "jobs places",
        "jobs show",
        "jobs cancel",
        # Run on of the Setup, Optimize and Download forms: a setup is a matrix of backtests, and
        # the two reads are what the Optimize and Download forms open with.
        "alphas setup",
        "data list",
        "metrics list",
    }
)

#: Never an operator option: another home, a file on the main named by its path, or a check
#: turned off. ``@file`` values of the other options are refused by the runner for every gateway
#: call (``runner._typed_local``).
OPERATOR_DENIED_OPTIONS: frozenset[str] = frozenset(
    {
        "--home",
        "--db",
        "--file",
        "--out",
        "--book",
        "--instruments",
        "--prompt-file",
        "--unsafe-imports",
    }
)

#: Never an operator command, whatever a later edit adds above.
OPERATOR_NEVER: frozenset[str] = frozenset(
    {
        "live run",
        "exec run",
        "exec profiles save",
        "exec profiles remove",
        "connectors add",
        "connectors auth",
        "connectors test",
        "connectors enable",
        "connectors remove",
        "connectors submit",
        "connectors cancel",
        "jobs retry",
        "jobs import",
        # Spec 32 section 10.16: registered and removed on the main's own terminal only.
        "bots commands add",
        "bots commands remove",
        "bots secrets set",
        "bots secrets list",
        "bots secrets delete",
    }
)


#: The options a laptop may give more than once, where the command itself takes them so: one value
#: for each parameter. Each value is checked as a single one is; every other option is given once.
OPERATOR_REPEATED: frozenset[str] = frozenset({"--param", "--grid"})


@dataclass(frozen=True)
class LaptopRule(Rule):
    """A rule of the ``operator`` scope: the only one with options that may be repeated."""

    repeated: frozenset[str] = frozenset()


def _click_command(path: str, root: Any = None) -> Any:
    """The click command of ``path`` in ``root``, or in a tree built for this one call."""
    if root is None:
        from vector_trading.cli.main import root_command

        root = root_command()
    command = root
    for word in path.split():
        command = command.commands[word]
    return command


def _derived(path: str, root: Any) -> Rule:
    """The rule of ``path`` from the command's own parameters, less the denied options.

    Typer ships its own copy of click, so parameters are read by their attributes."""
    options: dict[str, OptionKind] = {}
    repeated: set[str] = set()
    low = high = 0
    for param in _click_command(path, root).params:
        kind_name = getattr(param, "param_type_name", "")
        if kind_name == "argument":
            nargs = 64 if param.nargs == -1 else param.nargs
            low += nargs if param.required else 0
            high += nargs
            continue
        if kind_name != "option":
            continue
        flag = bool(getattr(param, "is_flag", False))
        kind: OptionKind = "flag" if flag else "str"  # the command itself checks the value
        secondary = tuple(getattr(param, "secondary_opts", ()))
        for name in (*param.opts, *secondary):
            if name.startswith("--") and name not in OPERATOR_DENIED_OPTIONS:
                options[name] = "flag" if name in secondary else kind
                if name in OPERATOR_REPEATED and getattr(param, "multiple", False):
                    repeated.add(name)
    for name in ("--json", "--ndjson", "--quiet"):
        options.pop(name, None)
    return LaptopRule(path, low, high, options, repeated=frozenset(repeated))


_OPERATOR_LOCK = threading.Lock()


@functools.cache
def _operator_rules() -> Mapping[str, Rule]:
    from vector_trading.cli.main import root_command

    root = root_command()
    rules = {path: rule for path, rule in MOBILE.items() if path not in AGENT_SETUP}
    for path in sorted(OPERATOR_COMMANDS - OPERATOR_NEVER):
        rules[path] = _derived(path, root)
    return rules


def operator_rules() -> Mapping[str, Rule]:
    """Built on first use: the CLI tree is imported only when an operator calls. It is built once,
    from one tree: the first calls of a laptop arrive together, and the others wait for it."""
    with _OPERATOR_LOCK:
        return _operator_rules()


class _NodeScopes(Mapping[str, Mapping[str, Rule]]):
    """``worker`` and ``operator``; the operator table is derived on first read."""

    _names = ("operator", "worker")

    def __getitem__(self, key: str) -> Mapping[str, Rule]:
        if key == "worker":
            return WORKER
        if key == "operator":
            return operator_rules()
        raise KeyError(key)

    def __iter__(self) -> Any:
        return iter(self._names)

    def __len__(self) -> int:
        return len(self._names)


NODE_SCOPES: Mapping[str, Mapping[str, Rule]] = _NodeScopes()


def rules_for(scope: str) -> Mapping[str, Rule]:
    """The rules of a device scope: ``mobile`` (``scopes.SCOPES``), ``operator`` or ``worker``."""
    if scope in SCOPES:
        return SCOPES[scope]
    return NODE_SCOPES.get(scope, {})


def terminal_only(command: str, argv: list[str]) -> CommandForbidden:
    """The refusal of a :data:`TERMINAL_ONLY` command (reason ``terminal``): it names the command
    for the person to type on the PC."""
    refusal = CommandForbidden(command, "terminal")
    refusal.args = (
        f"'{command}' works only on a command the person types on the PC's own terminal; "
        f"type it there: {shlex.join([PROG, *argv])}",
    )
    return refusal


__all__ = [
    "NODE_SCOPES",
    "OPERATOR_COMMANDS",
    "OPERATOR_DENIED_OPTIONS",
    "OPERATOR_NEVER",
    "OPERATOR_REPEATED",
    "TERMINAL_ONLY",
    "WORKER",
    "LaptopRule",
    "operator_rules",
    "rules_for",
    "terminal_only",
]
