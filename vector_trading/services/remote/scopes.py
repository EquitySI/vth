"""Scope definitions and argv allow-list enforcement (Spec 30 section 4)."""

from __future__ import annotations

import shlex
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from vector_trading.cli import runner
from vector_trading.product import PROG
from vector_trading.services.remote import scopes_refused as refused
from vector_trading.services.remote.audit_command import resolve
from vector_trading.services.remote.errors import CommandForbidden

OptionKind = Literal["flag", "int", "str"]


@dataclass(frozen=True)
class Rule:
    """Allowed command rule specifying positional counts, allowed options, and bot bindings."""

    path: str
    min_positionals: int
    max_positionals: int
    options: Mapping[str, OptionKind]
    bound_positional: int | None = None
    bound_option: str | None = None


@dataclass(frozen=True)
class Parsed:
    """The validated command path, positional arguments, and options of an argv."""

    path: str
    positionals: tuple[str, ...]
    options: Mapping[str, str | bool]


GLOBAL_FLAGS: Mapping[str, OptionKind] = {"--json": "flag", "--quiet": "flag"}

#: Commands that work only on a command the person types on the PC's own terminal (Spec 32
#: section 10.16): no device scope, bot scope or gateway call runs them.
TERMINAL_ONLY: frozenset[str] = frozenset({"bots commands add", "bots secrets set"})


class TerminalOnly(CommandForbidden):
    """The refusal of a :data:`TERMINAL_ONLY` command: reason ``terminal``, naming the command
    for the person to type on the PC."""

    def __init__(self, command: str, argv: list[str]) -> None:
        super().__init__(command, "terminal")
        typed = " ".join(shlex.quote(word) for word in [PROG, *argv])
        self.args = (
            f"'{command}' works only on a command the person types on the PC's own terminal; "
            f"type it there: {typed}",
        )


# The allowed command paths from Spec 30 section 4.1
MOBILE: Mapping[str, Rule] = {
    "version": Rule("version", 0, 0, {}),
    # The PC update: only the options the app sends; a pre-release is chosen at the PC.
    "update check": Rule("update check", 0, 0, {"--force": "flag"}),
    "update install": Rule("update install", 0, 0, {"--force": "flag", "--ndjson": "flag"}),
    # The alerts of Spec 30 section 14.8: marking read is the one write, and only of read_at.
    "alerts list": Rule(
        "alerts list", 0, 0, {"--unread": "flag", "--limit": "int", "--before": "str"}
    ),
    "alerts read": Rule("alerts read", 1, 1, {"--through": "flag"}),
    "runs list": Rule(
        "runs list",
        0,
        0,
        {
            "--alpha": "str",
            "--dataset": "str",
            "--profile": "str",
            "--kind": "str",
            "--state": "str",
            "--sort": "str",
            "--asc": "flag",
            "--since": "str",
            "--until": "str",
            "--page": "int",
            "--page-size": "int",
        },
    ),
    "runs show": Rule("runs show", 1, 1, {}),
    "runs series": Rule(
        "runs series",
        1,
        1,
        {
            "--what": "str",
            "--max-points": "int",
            "--symbol": "str",
            "--page": "int",
            "--page-size": "int",
        },
    ),
    "runs steps": Rule(
        "runs steps",
        1,
        1,
        {
            "--sort": "str",
            "--min-trades": "int",
            "--page": "int",
            "--page-size": "int",
        },
    ),
    "runs compare": Rule(
        "runs compare",
        2,
        12,
        {
            "--max-points": "int",
        },
    ),
    "alphas list": Rule("alphas list", 0, 0, {}),
    "alphas library": Rule("alphas library", 0, 0, {}),
    "alphas show": Rule("alphas show", 1, 1, {}),
    "alphas source": Rule("alphas source", 1, 1, {}),
    "profiles list": Rule("profiles list", 0, 0, {}),
    "profiles show": Rule("profiles show", 1, 1, {}),
    "data list": Rule("data list", 0, 0, {}),
    "data show": Rule("data show", 1, 1, {}),
    "data preview": Rule(
        "data preview",
        1,
        1,
        {
            "--symbol": "str",
            "--limit": "int",
        },
    ),
    "data stats": Rule(
        "data stats",
        1,
        1,
        {
            "--symbols": "str",
            "--from": "str",
            "--to": "str",
        },
    ),
    "paper status": Rule("paper status", 0, 0, {}),
    "paper table": Rule(
        "paper table",
        1,
        1,
        {
            "--limit": "int",
        },
    ),
    "paper pause": Rule("paper pause", 0, 0, {}),
    "paper resume": Rule("paper resume", 0, 0, {}),
    "paper stop": Rule(
        "paper stop",
        0,
        0,
        {
            "--flatten": "flag",
        },
    ),
    "chat harnesses list": Rule("chat harnesses list", 0, 0, {}),
    "chat models": Rule(
        "chat models",
        1,
        1,
        {
            "--refresh": "flag",
        },
    ),
    "chat reasoning": Rule(
        "chat reasoning",
        1,
        1,
        {
            "--model": "str",
            "--refresh": "flag",
        },
    ),
    "chat sessions list": Rule(
        "chat sessions list",
        0,
        0,
        {
            "--limit": "int",
            "--bot": "str",
        },
    ),
    "chat sessions show": Rule("chat sessions show", 1, 1, {}),
    "chat sessions new": Rule(
        "chat sessions new",
        0,
        0,
        {
            "--harness": "str",
            "--model": "str",
            "--reasoning": "str",
            "--title": "str",
            "--bot": "str",
        },
    ),
    "chat sessions rename": Rule("chat sessions rename", 2, 2, {}),
    "chat sessions delete": Rule("chat sessions delete", 1, 1, {}),
    "chat search": Rule(
        "chat search",
        1,
        1,
        {
            "--limit": "int",
        },
    ),
    "chat send": Rule(
        "chat send",
        2,
        2,
        {
            "--new": "flag",
            "--harness": "str",
            "--model": "str",
            "--reasoning": "str",
            "--ndjson": "flag",
            "--bot": "str",
        },
    ),
    "departments list": Rule("departments list", 0, 0, {}),
    "bots list": Rule(
        "bots list",
        0,
        0,
        {
            "--department": "str",
            "--unassigned": "flag",
        },
    ),
    "bots show": Rule("bots show", 1, 1, {}),
    "bots memory list": Rule("bots memory list", 1, 1, {}),
    "bots memory show": Rule("bots memory show", 1, 2, {}),
    "bots schedules list": Rule(
        "bots schedules list",
        0,
        1,
        {
            "--department": "str",
            "--status": "str",
        },
    ),
    "bots schedules show": Rule("bots schedules show", 2, 2, {}),
    "bots schedules runs": Rule(
        "bots schedules runs",
        1,
        2,
        {
            "--limit": "int",
            "--status": "str",
        },
    ),
    "bots schedules pause": Rule("bots schedules pause", 2, 2, {}),
    "bots schedules resume": Rule("bots schedules resume", 2, 2, {}),
    "bots schedules run": Rule("bots schedules run", 2, 2, {"--ndjson": "flag"}),
    "bots schedules status": Rule("bots schedules status", 0, 0, {}),
    # Connectors: the read surface, and the one write the phone has: stopping an account (D-111,
    # Spec 30 section 13.2). Every other write path stays in REFUSED (Spec 33 D11).
    "connectors list": Rule("connectors list", 0, 0, {}),
    "connectors show": Rule("connectors show", 1, 1, {}),
    "connectors accounts": Rule("connectors accounts", 0, 0, {}),
    "connectors doctor": Rule("connectors doctor", 1, 1, {}),
    "connectors account": Rule("connectors account", 1, 1, {}),
    "connectors instruments": Rule("connectors instruments", 1, 1, {"--search": "str"}),
    "connectors orders": Rule("connectors orders", 1, 1, {"--open": "flag"}),
    "connectors fills": Rule("connectors fills", 1, 1, {"--since": "str"}),
    "connectors halt": Rule("connectors halt", 1, 1, {"--reason": "str"}),
    # Read only, the access of `connectors fills`; no --db, so the phone never names a file.
    "live drift": Rule(
        "live drift", 1, 1, {"--threshold-bps": "str", "--since": "str", "--limit": "int"}
    ),
}

# Exactly the refused command paths from Spec 30 section 4.2
REFUSED: frozenset[str] = frozenset(
    [
        "examples generate",
        "examples status",
        "connectors add",
        "connectors auth",
        "connectors enable",
        "connectors disable",
        "connectors resume",
        "connectors log",
        # No phone screen yet; `positions` reads every account at its venue.
        "connectors positions",
        "connectors venues",
        "connectors remove",
        "connectors submit",
        "connectors cancel",
        "backtest",
        "compare",
        "check",
        "optimize",
        "signal",
        "live run",
        "exec run",
        "paper start",
        "alphas new",
        "alphas save",
        "alphas delete",
        "alphas lint",
        "alphas validate",
        "alphas suggest-name",
        "alphas pool",
        # No phone screen; `--run` runs a matrix of backtests.
        "alphas setup",
        "alphas evals",
        "alphas auto-eval",
        "alphas eval-run",
        "alphas eval-step",
        "editor complete",
        "editor hover",
        "editor signature",
        "data download",
        "data refresh",
        "data live",
        "data quotes",
        "data import",
        "data merge",
        "data delete",
        "data sample",
        "data inspect",
        "data validate",
        "data query",
        "data anomalies",
        "data values",
        "data bars",
        "data cache status",
        "data cache set",
        "data cache clear",
        "data sql",
        "data export",
        # Spec 27 section 15.6: the lists are the PC's, and list and find may reach the network.
        "data markets list",
        "data markets set",
        "data markets reset",
        "data markets find",
        "runs delete",
        "runs export",
        # It counts strategies, which never reach the phone (Spec 40 section 10.4).
        "research summary",
        # Spec 40 section 10.4: no strategy command joins the mobile scope.
        "strategies fit",
        "strategies holdout",
        "strategies save",
        "strategies list",
        "strategies show",
        "strategies diff",
        "strategies reproduce",
        "strategies history",
        "strategies assign",
        "strategies unassign",
        "strategies method-check",
        "strategies methods",
        "strategies returns",
        "live slot",
        "alphas versions",
        "profiles calendar",
        "profiles init",
        "profiles validate",
        "ohlcv catalog",
        "ohlcv query",
        "ohlcv bars",
        "ohlcv panel",
        "ohlcv delete",
        "ohlcv sync",
        "sources list",
        "sources groups",
        "sources symbols",
        "ta list",
        "series-api",
        "metrics list",
        "chat harnesses",
        "chat harnesses set",
        "chat sessions home",
        "chat sessions renew",
        "chat sessions harness",
        "doctor",
        "config show",
        "serve",
        "worker",
        "ui",
        "tui",
        "remote pair",
        "remote devices",
        "remote revoke",
        "remote status",
        *refused.DISTRIBUTED_REFUSED,
        *refused.AGENTS_REFUSED,
        "export keys create",
        "export keys list",
        "export keys show",
        "export keys revoke",
        "export act grant",
        "export act list",
        "export act revoke",
        "export actions list",
        "export actions show",
        "export actions deny",
        "export actions log",
        "export actions confirm",
        "plugins list",
        "plugins install",
        "plugins update",
        "plugins remove",
        "plugins pin",
        "plugins unpin",
        "plugins js-list",
        "plugins js-install",
        "plugins js-remove",
        "plugins js-update",
        "plugins js-use",
        "plugins js-pin",
        "plugins js-unpin",
        "plugins js-prune",
        "plugins js-versions",
        "plugins js-outdated",
        "plugins source list",
        *refused.PLUGIN_READS_REFUSED,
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
        # Spec 32 section 10.16: a log can hold a script's output; commands and secrets are set
        # on the PC's own terminal.
        "bots schedules log",
        "bots commands add",
        "bots commands list",
        "bots commands remove",
        "bots secrets set",
        "bots secrets list",
        "bots secrets delete",
    ]
)

SCOPES: Mapping[str, Mapping[str, Rule]] = {"mobile": MOBILE}


def _ensure_registry() -> None:
    """Ensure runner.REGISTRY holds every command by building the whole CLI tree."""
    if not runner.REGISTRY.complete:
        from vector_trading.cli.main import root_command

        root_command()


def parse(argv: list[str], rules: Mapping[str, Rule]) -> Parsed:
    """Validate ``argv`` against ``rules`` (Spec 30 section 4.4 and Spec 31 section 5.2).

    Returns the parsed command path, positionals, and options or raises :class:`CommandForbidden`.
    """
    _ensure_registry()

    # 1. Size
    if not argv:
        raise CommandForbidden("", "command")
    if len(argv) > 64 or any(len(elem) > 65536 for elem in argv):
        raise CommandForbidden("", "size")

    # 2. Command path; an argv that names no command is refused without its words
    resolved = resolve(argv)
    if resolved is None:
        raise CommandForbidden("", "command")
    matched_path, k = resolved

    # 3. Scope; a terminal-only command names the command to type instead
    if matched_path in TERMINAL_ONLY:
        raise TerminalOnly(matched_path, list(argv))
    if matched_path not in rules:
        raise CommandForbidden(matched_path, "command")

    rule = rules[matched_path]

    # 4. Arguments
    after_dd = False
    positionals: list[str] = []
    seen_options: dict[str, str | bool] = {}

    i = k
    n = len(argv)
    while i < n:
        elem = argv[i]

        if after_dd:
            positionals.append(elem)
            i += 1
            continue

        if elem == "--":
            after_dd = True
            i += 1
            continue

        if elem == "-":
            positionals.append(elem)
            i += 1
            continue

        if elem.startswith("--") and "=" in elem:
            raise CommandForbidden(matched_path, "syntax")

        if elem.startswith("--"):
            # Option name
            if elem not in rule.options and elem not in GLOBAL_FLAGS:
                raise CommandForbidden(matched_path, "option", option=elem)

            if elem in seen_options:
                raise CommandForbidden(matched_path, "repeated", option=elem)

            kind = rule.options.get(elem) or GLOBAL_FLAGS.get(elem)

            if kind == "flag":
                seen_options[elem] = True
                i += 1
            else:
                # Valued option: consumes next element
                if i + 1 >= n:
                    raise CommandForbidden(matched_path, "syntax", option=elem)
                val = argv[i + 1]
                if val.startswith("-"):
                    raise CommandForbidden(matched_path, "value", option=elem)
                seen_options[elem] = val
                i += 2
            continue

        if elem.startswith("-") and len(elem) > 1:
            raise CommandForbidden(matched_path, "syntax")

        # Anything else: a positional
        positionals.append(elem)
        i += 1

    # 5. Positionals range check
    if not (rule.min_positionals <= len(positionals) <= rule.max_positionals):
        raise CommandForbidden(matched_path, "positional")

    return Parsed(
        path=matched_path,
        positionals=tuple(positionals),
        options=seen_options,
    )


def check(argv: list[str], scope: str = "mobile") -> str:
    """Validate argv against scope allow-list rules (Spec 30 section 4.4).

    Returns the canonical command path or raises CommandForbidden.
    """
    from vector_trading.services.remote.scopes_nodes import rules_for

    return parse(argv, rules_for(scope)).path


__all__ = [
    "GLOBAL_FLAGS",
    "MOBILE",
    "REFUSED",
    "SCOPES",
    "TERMINAL_ONLY",
    "OptionKind",
    "Parsed",
    "Rule",
    "TerminalOnly",
    "check",
    "parse",
]
