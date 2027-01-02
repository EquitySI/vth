"""Bot, head and chief scope rules and enforcement (Spec 31 section 5, Spec 32 section 5)."""

from __future__ import annotations

import functools
import shlex
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from vector_trading.cli import runner
from vector_trading.services.bots import demo_trade
from vector_trading.services.bots.errors import BotConfirmRequired, BotForbidden
from vector_trading.services.remote.errors import CommandForbidden
from vector_trading.services.remote.scopes import (
    MOBILE,
    OptionKind,
    Parsed,
    Rule,
    parse,
)
from vector_trading.services.remote.scopes_nodes import TERMINAL_ONLY

#: The bindings of the head scope (Spec 32 section 5.4).
BIND_SELF: Final = "self"
BIND_MEMBER: Final = "member"
BIND_SELF_OR_MEMBER: Final = "self-or-member"
BIND_DEPARTMENT: Final = "department"

#: Options of ``bots schedules add`` (Spec 32 section 5.3).
_SCHEDULE_ADD_OPTIONS: Mapping[str, OptionKind] = {
    "--prompt-file": "str",
    "--name": "str",
    "--at": "str",
    "--every": "str",
    "--repeat": "str",
    "--time": "str",
    "--days": "str",
    "--month-day": "int",
    "--cron": "str",
    "--tz": "str",
    "--harness": "str",
    "--model": "str",
    "--reasoning": "str",
    "--misfire": "str",
    "--catchup": "str",
    "--timeout": "str",
    "--paused": "flag",
    "--dry-run": "flag",
    "--command": "str",
}

#: Options of ``bots schedules edit``: the add options without ``--paused`` plus the clear flags.
_SCHEDULE_EDIT_OPTIONS: Mapping[str, OptionKind] = {
    **{name: kind for name, kind in _SCHEDULE_ADD_OPTIONS.items() if name != "--paused"},
    "--clear-harness": "flag",
    "--clear-model": "flag",
    "--clear-reasoning": "flag",
}

#: Options of ``bots schedules preview`` (Spec 32 section 5.3).
_SCHEDULE_PREVIEW_OPTIONS: Mapping[str, OptionKind] = {
    "--at": "str",
    "--every": "str",
    "--repeat": "str",
    "--time": "str",
    "--days": "str",
    "--month-day": "int",
    "--cron": "str",
    "--tz": "str",
    "--count": "int",
}

#: Commands that a scheduled run may not create, change or resume without the user.
_SCHEDULE_USER_PATHS: Final = frozenset(
    {
        "bots schedules add",
        "bots schedules edit",
        "bots schedules delete",
        "bots schedules resume",
    }
)

#: Rules a non-Father bot may always run on its own bot id and its own chats (Spec 31 section 5.2,
#: Spec 32 section 5.3), and the read-only template and shared-skill commands, which show package
#: texts and the skills every bot gets anyway.
BOT_SELF: Mapping[str, Rule] = {
    "bots show": Rule("bots show", 1, 1, {}, bound_positional=0),
    "bots agent show": Rule("bots agent show", 1, 1, {}, bound_positional=0),
    "bots soul show": Rule("bots soul show", 1, 1, {}, bound_positional=0),
    "bots profile show": Rule("bots profile show", 1, 1, {}, bound_positional=0),
    "bots templates list": Rule("bots templates list", 0, 0, {}),
    "bots templates show": Rule("bots templates show", 1, 1, {}),
    "bots shared-skills list": Rule("bots shared-skills list", 0, 0, {}),
    "bots shared-skills show": Rule("bots shared-skills show", 1, 1, {}),
    "bots shared-skills request": Rule(
        "bots shared-skills request", 2, 2, {"--delete": "flag"}, bound_positional=0
    ),
    "bots needs": Rule("bots needs", 1, 1, {}, bound_positional=0),
    "bots skills list": Rule("bots skills list", 1, 1, {}, bound_positional=0),
    "bots skills show": Rule("bots skills show", 2, 2, {}, bound_positional=0),
    "bots skills set": Rule(
        "bots skills set",
        3,
        3,
        {"--if-match": "str"},
        bound_positional=0,
    ),
    "bots skills delete": Rule("bots skills delete", 2, 2, {}, bound_positional=0),
    "bots memory list": Rule("bots memory list", 1, 1, {}, bound_positional=0),
    "bots memory show": Rule("bots memory show", 1, 2, {}, bound_positional=0),
    "bots memory set": Rule(
        "bots memory set",
        3,
        3,
        {"--if-match": "str"},
        bound_positional=0,
    ),
    "bots memory append": Rule(
        "bots memory append",
        2,
        2,
        {"--file": "str"},
        bound_positional=0,
    ),
    "bots memory delete": Rule("bots memory delete", 2, 2, {}, bound_positional=0),
    "bots files list": Rule(
        "bots files list",
        1,
        1,
        {"--path": "str"},
        bound_positional=0,
    ),
    "bots files read": Rule(
        "bots files read",
        2,
        2,
        {"--base64": "flag"},
        bound_positional=0,
    ),
    "bots files write": Rule(
        "bots files write",
        3,
        3,
        {"--base64": "flag", "--if-match": "str"},
        bound_positional=0,
    ),
    "bots files delete": Rule(
        "bots files delete",
        2,
        2,
        {"--recursive": "flag"},
        bound_positional=0,
    ),
    "chat sessions list": Rule(
        "chat sessions list",
        0,
        0,
        {"--limit": "int", "--bot": "str"},
        bound_option="--bot",
    ),
    "chat sessions show": Rule("chat sessions show", 1, 1, {}),
    "bots schedules list": Rule(
        "bots schedules list",
        1,
        1,
        {"--status": "str"},
        bound_positional=0,
    ),
    "bots schedules show": Rule("bots schedules show", 2, 2, {}, bound_positional=0),
    "bots schedules add": Rule(
        "bots schedules add",
        1,
        3,
        _SCHEDULE_ADD_OPTIONS,
        bound_positional=0,
    ),
    "bots schedules edit": Rule(
        "bots schedules edit",
        2,
        3,
        _SCHEDULE_EDIT_OPTIONS,
        bound_positional=0,
    ),
    "bots schedules pause": Rule("bots schedules pause", 2, 2, {}, bound_positional=0),
    "bots schedules resume": Rule("bots schedules resume", 2, 2, {}, bound_positional=0),
    "bots schedules delete": Rule("bots schedules delete", 2, 2, {}, bound_positional=0),
    "bots schedules run": Rule(
        "bots schedules run",
        2,
        2,
        {"--ndjson": "flag"},
        bound_positional=0,
    ),
    "bots schedules runs": Rule(
        "bots schedules runs",
        1,
        2,
        {"--limit": "int", "--status": "str"},
        bound_positional=0,
    ),
    "bots schedules log": Rule(
        "bots schedules log",
        2,
        2,
        {"--tail": "int"},
        bound_positional=0,
    ),
    "bots schedules preview": Rule("bots schedules preview", 0, 0, _SCHEDULE_PREVIEW_OPTIONS),
    "bots schedules status": Rule("bots schedules status", 0, 0, {}),
    "bots schedules config": Rule("bots schedules config", 0, 0, {}),
    # Spec 32 section 10.16: a bot reads the commands registered for it, never registers one.
    "bots commands list": Rule("bots commands list", 1, 1, {}, bound_positional=0),
}

_MOBILE_PLATFORM_PATHS: tuple[str, ...] = (
    "version",
    "runs list",
    "runs show",
    "runs series",
    "runs steps",
    "runs compare",
    "alphas list",
    "alphas library",
    "alphas show",
    "alphas source",
    "profiles list",
    "profiles show",
    "exec profiles list",
    "exec profiles show",
    "exec profiles check",
    "exec profiles use",
    "data list",
    "data show",
    "data preview",
    "data stats",
    "paper status",
    "paper table",
)

#: Read-only platform rules available when ``platform_access == "read"`` (Spec 31 section 5.2).
PLATFORM_READ: Mapping[str, Rule] = {
    **{path: MOBILE[path] for path in _MOBILE_PLATFORM_PATHS},
    "strategies diff": Rule("strategies diff", 2, 2, {}),
    "alphas versions": Rule("alphas versions", 1, 1, {}),
    # Spec 27 section 15.6: they may read the source's public market data for a market with no
    # list yet; ``data markets set`` and ``reset`` change the PC's lists, so they stay confirmed.
    "data markets list": Rule("data markets list", 0, 0, {}),
    "data markets find": Rule("data markets find", 2, 2, {}),
    "ta list": Rule("ta list", 0, 0, {"--query": "str"}),
    "series-api": Rule("series-api", 0, 0, {}),
    "metrics list": Rule("metrics list", 0, 0, {}),
    # Not reads: a live session runs on demo accounts only (Spec 33 section 14.8), so a bot starts
    # and stops one without a confirmation. D-110: decide this again before the runner accepts
    # any live account. ``live run`` and the other order commands are decided by the account they
    # name (``_trades_demo_account``), so they are in no table.
    "live start": Rule(
        "live start",
        1,
        1,
        {
            "--alpha": "str",
            "--dataset": "str",
            "--max-order-value": "str",
            "--max-orders-per-bar": "int",
            "--poll": "str",
        },
    ),
    "live status": Rule("live status", 1, 1, {}),
    "live stop": Rule("live stop", 1, 1, {}),
}

#: Complete bot scope when ``platform_access == "read"`` (Spec 31 section 5.2).
BOT: Mapping[str, Rule] = {**BOT_SELF, **PLATFORM_READ}


@dataclass(frozen=True)
class HeadRule:
    """One row of the head scope: the parse rule and how its arguments bind (Spec 32 5.4)."""

    rule: Rule
    #: Relation of positional 0 when the row binds one.
    positional: str | None = None
    #: Option name and the relation its value must satisfy.
    option_binds: tuple[tuple[str, str], ...] = ()
    #: Options that must be present; a missing one is refused with reason ``bound``.
    required: tuple[str, ...] = ()
    #: Exactly one of positional 0 and the first option bind must be present.
    exactly_one: bool = False


#: The scope of a department head (Spec 32 section 5.4).
HEAD: Mapping[str, HeadRule] = {
    "bots list": HeadRule(
        Rule("bots list", 0, 0, {"--department": "str"}),
        option_binds=(("--department", BIND_DEPARTMENT),),
        required=("--department",),
    ),
    "departments show": HeadRule(
        Rule("departments show", 1, 1, {}),
        positional=BIND_DEPARTMENT,
    ),
    "bots show": HeadRule(Rule("bots show", 1, 1, {}), positional=BIND_SELF_OR_MEMBER),
    "bots agent show": HeadRule(
        Rule("bots agent show", 1, 1, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots agent set": HeadRule(
        Rule("bots agent set", 2, 2, {"--if-match": "str"}),
        positional=BIND_MEMBER,
    ),
    "bots agent reset": HeadRule(
        Rule("bots agent reset", 1, 1, {}),
        positional=BIND_MEMBER,
    ),
    "bots soul show": HeadRule(
        Rule("bots soul show", 1, 1, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots soul set": HeadRule(
        Rule("bots soul set", 2, 2, {"--if-match": "str"}),
        positional=BIND_MEMBER,
    ),
    "bots soul reset": HeadRule(
        Rule("bots soul reset", 1, 1, {}),
        positional=BIND_MEMBER,
    ),
    "bots profile show": HeadRule(
        Rule("bots profile show", 1, 1, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots templates list": HeadRule(Rule("bots templates list", 0, 0, {})),
    "bots templates show": HeadRule(Rule("bots templates show", 1, 1, {})),
    "bots shared-skills list": HeadRule(Rule("bots shared-skills list", 0, 0, {})),
    "bots shared-skills show": HeadRule(Rule("bots shared-skills show", 1, 1, {})),
    "bots skills list": HeadRule(
        Rule("bots skills list", 1, 1, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots skills show": HeadRule(
        Rule("bots skills show", 2, 2, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots skills set": HeadRule(
        Rule("bots skills set", 3, 3, {"--if-match": "str"}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots skills delete": HeadRule(
        Rule("bots skills delete", 2, 2, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots memory list": HeadRule(
        Rule("bots memory list", 1, 1, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots memory show": HeadRule(
        Rule("bots memory show", 1, 2, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots memory set": HeadRule(
        Rule("bots memory set", 3, 3, {"--if-match": "str"}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots memory append": HeadRule(
        Rule("bots memory append", 2, 2, {"--file": "str"}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots memory delete": HeadRule(
        Rule("bots memory delete", 2, 2, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots files list": HeadRule(
        Rule("bots files list", 1, 1, {"--path": "str"}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots files read": HeadRule(
        Rule("bots files read", 2, 2, {"--base64": "flag"}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots files write": HeadRule(
        Rule("bots files write", 3, 3, {"--base64": "flag", "--if-match": "str"}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots files delete": HeadRule(
        Rule("bots files delete", 2, 2, {"--recursive": "flag"}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots create": HeadRule(
        Rule(
            "bots create",
            0,
            1,
            {
                "--department": "str",
                "--name": "str",
                "--description": "str",
                "--harness": "str",
                "--model": "str",
                "--reasoning": "str",
                "--template": "str",
            },
        ),
        option_binds=(("--department", BIND_DEPARTMENT),),
        required=("--department",),
    ),
    "bots edit": HeadRule(
        Rule(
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
        positional=BIND_MEMBER,
    ),
    "bots enable": HeadRule(Rule("bots enable", 1, 1, {}), positional=BIND_MEMBER),
    "bots disable": HeadRule(Rule("bots disable", 1, 1, {}), positional=BIND_MEMBER),
    "bots move": HeadRule(
        Rule(
            "bots move",
            1,
            1,
            {"--department": "str", "--position": "int", "--unassigned": "flag"},
        ),
        positional=BIND_MEMBER,
        option_binds=(("--department", BIND_DEPARTMENT),),
    ),
    "bots delete": HeadRule(
        Rule("bots delete", 1, 1, {"--purge": "flag"}),
        positional=BIND_MEMBER,
    ),
    "bots audit": HeadRule(
        Rule("bots audit", 0, 0, {"--limit": "int", "--target": "str"}),
        option_binds=(("--target", BIND_SELF_OR_MEMBER),),
        required=("--target",),
    ),
    "chat sessions list": HeadRule(
        Rule("chat sessions list", 0, 0, {"--limit": "int", "--bot": "str"}),
        option_binds=(("--bot", BIND_SELF_OR_MEMBER),),
        required=("--bot",),
    ),
    "chat sessions show": HeadRule(Rule("chat sessions show", 1, 1, {})),
    "chat send": HeadRule(
        Rule(
            "chat send",
            2,
            2,
            {"--new": "flag", "--bot": "str", "--ndjson": "flag"},
        ),
        option_binds=(("--bot", BIND_MEMBER),),
        required=("--bot", "--new"),
    ),
    "bots schedules list": HeadRule(
        Rule(
            "bots schedules list",
            0,
            1,
            {"--department": "str", "--status": "str"},
        ),
        positional=BIND_SELF_OR_MEMBER,
        option_binds=(("--department", BIND_DEPARTMENT),),
        exactly_one=True,
    ),
    "bots schedules show": HeadRule(
        Rule("bots schedules show", 2, 2, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots schedules add": HeadRule(
        Rule("bots schedules add", 1, 3, _SCHEDULE_ADD_OPTIONS),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots schedules edit": HeadRule(
        Rule("bots schedules edit", 2, 3, _SCHEDULE_EDIT_OPTIONS),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots schedules pause": HeadRule(
        Rule("bots schedules pause", 2, 2, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots schedules resume": HeadRule(
        Rule("bots schedules resume", 2, 2, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots schedules delete": HeadRule(
        Rule("bots schedules delete", 2, 2, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots schedules run": HeadRule(
        Rule("bots schedules run", 2, 2, {"--ndjson": "flag"}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots schedules runs": HeadRule(
        Rule(
            "bots schedules runs",
            1,
            2,
            {"--limit": "int", "--status": "str"},
        ),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots schedules log": HeadRule(
        Rule("bots schedules log", 2, 2, {"--tail": "int"}),
        positional=BIND_SELF_OR_MEMBER,
    ),
    "bots schedules preview": HeadRule(
        Rule("bots schedules preview", 0, 0, _SCHEDULE_PREVIEW_OPTIONS)
    ),
    "bots schedules status": HeadRule(Rule("bots schedules status", 0, 0, {})),
    "bots schedules config": HeadRule(Rule("bots schedules config", 0, 0, {})),
    "bots commands list": HeadRule(
        Rule("bots commands list", 1, 1, {}),
        positional=BIND_SELF_OR_MEMBER,
    ),
}

#: Paths a head may run while the user is on a phone when the target is a member or the department
#: (Spec 32 section 5.4 rule 5).
HEAD_REMOTE_MEMBER_ALLOWED: Final = frozenset(
    {
        "bots list",
        "departments show",
        "bots show",
        "bots agent show",
        "bots skills list",
        "bots skills show",
        "bots memory list",
        "bots memory show",
        "bots files list",
        "bots files read",
        "bots audit",
        "chat sessions list",
        "chat sessions show",
        "bots schedules list",
        "bots schedules show",
        "bots schedules runs",
        "bots schedules log",
        "bots schedules pause",
        "bots schedules resume",
        "bots schedules run",
        "bots schedules preview",
        "bots schedules status",
        "bots schedules config",
        "bots commands list",
    }
)

#: The message of a head that hands a task without ``--new`` (Spec 32 section 5.4 rule 1).
_HEAD_DELEGATE_MESSAGE = (
    'a head hands a task only as a new chat: vth chat send --bot <id> --new -- new "<task>"'
)

#: Commands the Father is never allowed to run (Spec 31 section 5.3).
FATHER_DENY: frozenset[str] = frozenset(
    {
        "alerts list",
        "alerts read",
        # An agent that marked its own event read would hide it from the person.
        "activity list",
        "activity read",
        "examples generate",
        "connectors add",
        "connectors auth",
        "connectors test",
        "connectors enable",
        "connectors remove",
        "connectors submit",
        "connectors watch",
        "live run",
        "exec run",
        # Spec 44 sections 7 and 12: a person saves and picks an execution profile; a bot reads and
        # checks them. ``exec profiles use`` with a profile refuses everybody but that person.
        "exec profiles save",
        "exec profiles remove",
        "serve",
        "worker",
        "ui",
        "tui",
        "remote pair",
        "remote devices",
        "remote revoke",
        "remote status",
        "remote rename",
        "nodes pair-code",
        "nodes add",
        "nodes list",
        "nodes status",
        "nodes revoke",
        "nodes ready",
        "nodes rename",
        "nodes reset-id",
        "nodes self",
        "jobs retry",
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
        "plugins install",
        "plugins update",
        "plugins remove",
        "plugins pin",
        "plugins unpin",
        "plugins migrate",
        "plugins js-install",
        "plugins js-remove",
        "plugins js-update",
        "plugins js-use",
        "plugins js-pin",
        "plugins js-unpin",
        "plugins js-prune",
        "plugins js-versions",
        "plugins js-outdated",
        "plugins asset",
        "plugins catalog",
        "plugins entry",
        "plugins js-datasets",
        "plugins js-file",
        "plugins js-history",
        "plugins offers",
        "chat harnesses set",
        "chat sessions home",
        "chat sessions renew",
        "chat sessions harness",
        "bots migrate",
        "data inspect",
        "data validate",
        "data cache status",
        "data cache set",
        "data cache clear",
        # Spec 27 sections 11.7 and 13: no bot runs SQL over a dataset or takes one out.
        "data sql",
        "data export",
        "profiles init",
        "bots schedules daemon",
        "bots schedules run-due",
        # Spec 32 section 10.16: the names of a bot's secrets stay with the person.
        "bots secrets list",
        "alphas auto-eval",
        "alphas eval-run",
        "alphas eval-step",
        # Spec 40 section 10.4: denied to every bot.
        "strategies fit",
        "strategies holdout",
        "strategies save",
        "strategies list",
        "strategies show",
        "strategies reproduce",
        "strategies history",
        "strategies assign",
        "strategies unassign",
        "strategies method-check",
        "strategies methods",
        "strategies method-templates",
        "strategies returns",
        "live slot",
        # UX11-38: attached files go to a model provider only when a person attaches them; a
        # bot reads its own pictures as files.
        "chat files add",
        "chat pictures",
    }
)

#: Commands the Father must ask the user to run (Spec 31 section 5.3).
FATHER_CONFIRM: frozenset[str] = frozenset(
    {
        # Spec 18 section 8.9: it creates or removes agents and runs heavy work.
        "examples setup",
        "examples undo",
        "connectors halt",
        "connectors resume",
        "connectors disable",
        "connectors cancel",
        "paper start",
        "data download",
        "data refresh",
        "data live",
        "data follow",
        "data unfollow",
        "data quotes",
        "data import",
        "data delete",
        "data markets set",
        "data markets reset",
        "runs delete",
        "alphas delete",
        "alphas archive",
        "ohlcv delete",
        "ohlcv sync",
        "update install",
        "bots shared-skills set",
        "bots shared-skills delete",
        "bots shared-skills approve",
        "jobs cancel",
        "jobs import",
        # Spec 32 section 10.16: registration works only on the person's terminal (the
        # TERMINAL_ONLY refusal names the command to type); removal is the person's too.
        "bots commands add",
        "bots commands remove",
        "bots secrets set",
        "bots secrets delete",
    }
)

#: Explicit set of every registered command path allowed for the Father (Spec 31 section 5.3).
FATHER_ALLOWED: frozenset[str] = frozenset(
    {
        "examples list",
        "examples status",
        "update check",
        "jobs list",
        "jobs places",
        "jobs show",
        "connectors list",
        "connectors show",
        "connectors log",
        "connectors accounts",
        "connectors doctor",
        "connectors account",
        "connectors instruments",
        "connectors orders",
        "connectors fills",
        "connectors positions",
        "connectors venues",
        "live drift",
        # Demo accounts only, no confirmation; D-110: decide this again before the runner accepts
        # any live account.
        "live start",
        "live status",
        "live stop",
        "alphas duplicate",
        "alphas evals",
        "alphas library",
        "alphas lint",
        "alphas list",
        "alphas new",
        "alphas pool",
        "alphas save",
        "alphas setup",
        "alphas show",
        "alphas source",
        "alphas suggest-name",
        "alphas unarchive",
        "alphas validate",
        "alphas versions",
        "strategies diff",
        "backtest",
        "bots agent reset",
        "bots agent set",
        "bots agent show",
        "bots audit",
        "bots create",
        "bots delete",
        "bots disable",
        "bots edit",
        "bots enable",
        "bots files delete",
        "bots files list",
        "bots files read",
        "bots files write",
        "bots list",
        "bots memory append",
        "bots memory delete",
        "bots memory list",
        "bots memory set",
        "bots memory show",
        "bots move",
        "bots profile show",
        "bots schedules add",
        "bots schedules board",
        "bots schedules config",
        "bots schedules delete",
        "bots schedules edit",
        "bots schedules list",
        "bots schedules pause",
        "bots schedules preview",
        "bots schedules resume",
        "bots schedules run",
        "bots schedules runs",
        "bots schedules log",
        "bots schedules show",
        "bots schedules status",
        "bots commands list",
        "bots avatar",
        "bots needs",
        "bots shared-skills deny",
        "bots shared-skills list",
        "bots shared-skills pending",
        "bots shared-skills request",
        "bots shared-skills show",
        "bots show",
        "bots skills delete",
        "bots skills disable",
        "bots skills enable",
        "bots skills list",
        "bots skills set",
        "bots skills show",
        "bots soul reset",
        "bots soul set",
        "bots soul show",
        "bots templates list",
        "bots templates show",
        "chat harnesses",
        "chat harnesses list",
        "chat models",
        "chat reasoning",
        "chat search",
        "chat send",
        "chat sessions delete",
        "chat sessions list",
        "chat sessions new",
        "chat sessions rename",
        "chat sessions show",
        "check",
        "compare",
        "config show",
        "data anomalies",
        "data bars",
        "data list",
        "data markets find",
        "data markets list",
        "data merge",
        "data preview",
        "data query",
        "data sample",
        "data show",
        "data stats",
        "data values",
        "departments create",
        "departments delete",
        "departments edit",
        "departments list",
        "departments show",
        "doctor",
        "editor complete",
        "editor hover",
        "editor signature",
        "metrics list",
        "ohlcv bars",
        "ohlcv catalog",
        "ohlcv panel",
        "ohlcv query",
        "optimize",
        "paper pause",
        "paper resume",
        "paper status",
        "paper stop",
        "paper table",
        "plugins js-list",
        "plugins list",
        "plugins source list",
        "profiles calendar",
        "profiles list",
        "profiles show",
        "profiles validate",
        "exec profiles check",
        "exec profiles list",
        "exec profiles show",
        "exec profiles use",
        "research summary",
        "runs compare",
        "runs export",
        "runs list",
        "runs series",
        "runs show",
        "runs steps",
        "series-api",
        "signal",
        "sources groups",
        "sources list",
        "sources symbols",
        "ta list",
        "usage summary",
        "version",
    }
)

#: Commands the Father may run when ``VT_BOT_ORIGIN == "remote"`` (Spec 31 section 5.3 step 7).
REMOTE_ALLOWED: frozenset[str] = frozenset(
    {
        "activity list",
        "activity read",
        "alerts list",
        "alerts read",
        "alphas library",
        "alphas list",
        "alphas show",
        "alphas source",
        "bots agent show",
        "bots audit",
        "bots commands list",
        "bots files list",
        "bots files read",
        "bots list",
        "bots memory list",
        "bots memory show",
        "bots schedules board",
        "bots schedules config",
        "bots schedules list",
        "bots schedules log",
        "bots schedules pause",
        "bots schedules preview",
        "bots schedules resume",
        "bots schedules run",
        "bots schedules runs",
        "bots schedules show",
        "bots schedules status",
        "bots show",
        "bots skills list",
        "bots skills show",
        "chat harnesses list",
        "chat models",
        "chat reasoning",
        "chat search",
        "chat send",
        "chat sessions delete",
        "chat sessions list",
        "chat sessions new",
        "chat sessions rename",
        "chat sessions show",
        "connectors account",
        "connectors accounts",
        "connectors doctor",
        "connectors fills",
        "connectors halt",
        "connectors instruments",
        "connectors list",
        "connectors orders",
        "connectors show",
        "data list",
        "data preview",
        "data show",
        "data stats",
        "departments list",
        "departments show",
        "live drift",
        "paper pause",
        "paper resume",
        "paper status",
        "paper stop",
        "paper table",
        "profiles list",
        "profiles show",
        "exec profiles check",
        "exec profiles list",
        "exec profiles show",
        "exec profiles use",
        "runs compare",
        "runs list",
        "runs series",
        "runs show",
        "runs steps",
        "update check",
        "update install",
        "usage summary",
        "version",
    }
)

_FATHER_DELEGATE_MESSAGE = (
    "the chief of staff delegates only to another bot: "
    'vth chat send --bot <id> --new -- new "<text>"'
)

_BOTS_EDIT_FORBIDDEN_OPTIONS: frozenset[str] = frozenset(
    {"--arg", "--clear-args", "--platform-access"}
)
_BOTS_CREATE_FORBIDDEN_OPTIONS: frozenset[str] = frozenset({"--arg", "--platform-access"})
_PAPER_START_FORBIDDEN_OPTIONS: frozenset[str] = frozenset({"--strategy"})

#: Parameters the Father may not set on any command: ``--home`` (Spec 31 section 5.3 step 2).
_FATHER_BLOCKED_EVERYWHERE: frozenset[str] = frozenset({"home"})

#: Parameters that open or write a file where the Father names it, by command path (step 3). They
#: are parameter names, not option strings: the command's own parser maps every spelling (``-o
#: PATH``, ``-oPATH``, ``--out=PATH``, a later alias) to the parameter. ``--db`` of the paper
#: commands opens, creates or changes the SQLite file it names and writes ``STOP`` beside it.
_FATHER_BLOCKED_PARAMS: Mapping[str, frozenset[str]] = {
    "runs export": frozenset({"out"}),
    "paper status": frozenset({"db"}),
    "paper pause": frozenset({"db"}),
    "paper resume": frozenset({"db"}),
    "paper stop": frozenset({"db"}),
    "paper table": frozenset({"db"}),
    "live drift": frozenset({"db"}),
    # UX11-38: only a person attaches files, which go to a model provider.
    "chat send": frozenset({"files"}),
}


def _ensure_registry() -> None:
    """Ensure ``runner.REGISTRY`` holds every command, not only those of one run."""
    if not runner.REGISTRY.complete:
        from vector_trading.cli.main import root_command

        root_command()


def resolve_command_path(argv: list[str]) -> tuple[str | None, int]:
    """Resolve the canonical command path and word count as in Spec 30 section 4.4 step 2."""
    _ensure_registry()
    words: list[str] = []
    for elem in argv:
        if elem.startswith("-") or any(ch.isspace() for ch in elem):
            break
        words.append(elem)
        if len(words) == 3:
            break

    for length in range(len(words), 0, -1):
        candidate = " ".join(words[:length])
        if candidate in runner.REGISTRY:
            return candidate, length
    return None, 0


def _platform_access_of(bot: Any) -> str:
    """Extract ``platform_access`` from a ``Bot``, mapping, or access string."""
    if bot is None:
        return "read"
    if isinstance(bot, str):
        return bot if bot in ("read", "none") else "read"
    if isinstance(bot, Mapping):
        return str(bot.get("platform_access", "read"))
    return str(getattr(bot, "platform_access", "read"))


def _bot_id_of(bot: Any) -> str:
    """Extract ``id`` from a ``Bot``, mapping, or bot id string."""
    if isinstance(bot, str):
        return bot
    if isinstance(bot, Mapping):
        return str(bot["id"])
    return str(bot.id)


def bot_rules(bot: Any = None) -> Mapping[str, Rule]:
    """Return the active rule table for ``bot`` based on its ``platform_access`` (Spec 31 5.2)."""
    if _platform_access_of(bot) == "none":
        return BOT_SELF
    return BOT


def bot_forbidden(
    bot_id: str,
    command: str | None,
    reason: str,
    *,
    option: str | None = None,
) -> BotForbidden:
    """Build a :class:`BotForbidden` with the exact message and details of Spec 31 section 5.4."""
    resolved = command if command else ""
    if resolved:
        message = f"'{resolved}' is not allowed for bot '{bot_id}' ({reason})"
    else:
        message = f"this command is not allowed for bot '{bot_id}' ({reason})"
    details: dict[str, str] = {
        "command": resolved,
        "reason": reason,
        "bot": bot_id,
    }
    if reason == "option" and option is not None:
        details["option"] = option
    return BotForbidden(message, details=details)


def _trades_demo_account(argv: list[str], origin: str, access: str = "read") -> str | None:
    """The path of a command every agent runs with nobody asked, in a chat at the PC and in a
    scheduled turn: an order command or a read command on a proved demo account, or the help of an
    order command. ``None`` leaves the scope to decide.

    ``None`` too for a bot without platform access and while the user is on a phone.
    """
    if access != "read" or origin not in ("local", "schedule"):
        return None
    path, words = resolve_command_path(argv)
    if path is None or not (path in demo_trade.TARGET_OF or path in demo_trade.READ_OF):
        return None
    command, tail = _command_of(path), argv[words:]
    if demo_trade.asks_help(path, command, tail) or demo_trade.allows(path, command, tail):
        return path
    return None


def order_help(argv: list[str]) -> str | None:
    """The path of the order command whose help ``argv`` asks for, else ``None``."""
    if "--help" not in argv:
        return None
    path, words = resolve_command_path(argv)
    if path is None or path not in demo_trade.TARGET_OF:
        return None
    return path if demo_trade.asks_help(path, _command_of(path), argv[words:]) else None


def lacks_demo_account(argv: list[str], bot: Any, origin: str) -> str | None:
    """The path of an order command that ``bot`` may run once the line names a demo account."""
    if _platform_access_of(bot) != "read" or origin not in ("local", "schedule"):
        return None
    path, words = resolve_command_path(argv)
    if path is None or path not in demo_trade.TARGET_OF:
        return None
    return path if demo_trade.names_no_account(path, _command_of(path), argv[words:]) else None


def _worker_origin_rules(path: str, argv: list[str], bot_id: str, origin: str) -> None:
    """Refuse schedule commands that a worker's origin does not allow (Spec 32 section 5.3)."""
    if origin == "schedule":
        if path == "bots schedules run":
            raise bot_forbidden(bot_id, path, "schedule")
        if path in _SCHEDULE_USER_PATHS:
            raise schedule_confirm(path, argv)
    if origin == "remote" and path in {
        "bots schedules add",
        "bots schedules edit",
        "bots schedules delete",
    }:
        raise remote_confirm(path)


def parse_bot(
    argv: list[str],
    bot: Any,
    *,
    platform_access: str | None = None,
    origin: str = "local",
) -> Parsed:
    """Parse and authorize ``argv`` in the bot scope for ``bot`` (Spec 31 sections 5.2 and 5.4,
    Spec 32 section 5.3)."""
    bot_id = _bot_id_of(bot)
    _refuse_terminal_only(argv)
    access = platform_access if platform_access is not None else _platform_access_of(bot)
    rules = bot_rules(access)
    try:
        parsed = parse(argv, rules)
    except CommandForbidden as exc:
        if exc.reason == "command" and exc.command in PLATFORM_READ and access == "none":
            raise bot_forbidden(bot_id, exc.command, "access") from None
        resolved = exc.command if exc.command in runner.REGISTRY else ""
        raise bot_forbidden(bot_id, resolved, exc.reason, option=exc.option) from None

    rule = rules[parsed.path]
    if rule.bound_positional is not None:
        idx = rule.bound_positional
        if idx >= len(parsed.positionals) or parsed.positionals[idx] != bot_id:
            raise bot_forbidden(bot_id, parsed.path, "bound")

    if rule.bound_option is not None and parsed.options.get(rule.bound_option) != bot_id:
        raise bot_forbidden(bot_id, parsed.path, "bound")

    _worker_origin_rules(parsed.path, argv, bot_id, origin)
    return parsed


def check_bot(
    argv: list[str],
    bot: Any,
    *,
    platform_access: str | None = None,
    origin: str = "local",
) -> str:
    """Validate ``argv`` in the bot scope and return the canonical command path."""
    access = platform_access if platform_access is not None else _platform_access_of(bot)
    trade = _trades_demo_account(argv, origin, access)
    if trade is not None:
        return trade
    return parse_bot(argv, bot, platform_access=platform_access, origin=origin).path


def confirm_message(path: str, argv: list[str]) -> str:
    """Format the exact ``BOT_CONFIRM_REQUIRED`` confirmation message (Spec 31 section 5.3)."""
    quoted = " ".join(shlex.quote(elem) for elem in argv)
    return f"'{path}' needs the user's confirmation; ask the user to run: vth {quoted}"


def remote_confirm(path: str) -> BotConfirmRequired:
    """Build the ``BOT_CONFIRM_REQUIRED`` refusal of the ``remote`` origin (Spec 31 5.3 step 7)."""
    return BotConfirmRequired(
        f"'{path}' is not available while the user chats from a phone; "
        "ask the user to run it at the PC",
        details={"command": path, "reason": "remote"},
    )


def terminal_confirm(path: str, argv: list[str]) -> BotConfirmRequired:
    """Build the refusal of a command that works only on the person's terminal (Spec 32 10.16).

    ``BOT_CONFIRM_REQUIRED`` reason ``terminal``: the message names the command for the person to
    type. No secret value is in ``argv`` (a secret is read from standard input).
    """
    quoted = " ".join(shlex.quote(elem) for elem in argv)
    return BotConfirmRequired(
        f"'{path}' works only on a command the person types on their own terminal; "
        f"ask the user to type: vth {quoted}",
        details={"command": path, "reason": "terminal"},
    )


def _refuse_terminal_only(argv: list[str]) -> None:
    """Refuse a :data:`TERMINAL_ONLY` command for every bot, naming the command to type."""
    path, _ = resolve_command_path(argv)
    if path in TERMINAL_ONLY:
        raise terminal_confirm(path, argv)


def schedule_confirm(path: str, argv: list[str]) -> BotConfirmRequired:
    """Build the ``BOT_CONFIRM_REQUIRED`` refusal of the ``schedule`` origin (Spec 32 5.5)."""
    quoted = " ".join(shlex.quote(elem) for elem in argv)
    return BotConfirmRequired(
        f"'{path}' is not available in a scheduled run; ask the user to run: vth {quoted}",
        details={"command": path, "reason": "schedule"},
    )


def head_rules(bot: Any = None) -> Mapping[str, Rule]:
    """Return the parse rules of a head: ``HEAD`` plus ``PLATFORM_READ`` when allowed."""
    rules = {path: head.rule for path, head in HEAD.items()}
    if _platform_access_of(bot) == "read":
        rules.update(PLATFORM_READ)
    return rules


def _bind_accepts(
    head_id: str,
    department: str,
    member_ids: frozenset[str],
    value: str,
    relation: str,
) -> bool:
    """Whether ``value`` satisfies ``relation`` for a head (Spec 32 section 5.4 rule 2)."""
    if relation == BIND_SELF:
        return value == head_id
    if relation == BIND_MEMBER:
        return value != head_id and value in member_ids
    if relation == BIND_SELF_OR_MEMBER:
        return value == head_id or value in member_ids
    if relation == BIND_DEPARTMENT:
        return value == department
    return False


def _check_head_bind(
    head_id: str,
    department: str,
    member_ids: frozenset[str],
    path: str,
    value: str,
    relation: str,
) -> None:
    """Refuse a head binding that names itself where a member is required or a stranger."""
    if _bind_accepts(head_id, department, member_ids, value, relation):
        return
    reason = "self" if relation == BIND_MEMBER and value == head_id else "department"
    raise bot_forbidden(head_id, path, reason)


def _head_binds(
    parsed: Parsed,
    head_rule: HeadRule,
    head_id: str,
    department: str,
    members: tuple[str, ...] | list[str],
) -> None:
    """Apply the bindings of one head row to ``parsed`` (Spec 32 section 5.4 rule 2)."""
    member_ids = frozenset(members)
    path = parsed.path

    if head_rule.exactly_one:
        option_name, option_relation = head_rule.option_binds[0]
        present = int(bool(parsed.positionals)) + int(option_name in parsed.options)
        if present != 1:
            raise bot_forbidden(head_id, path, "bound")
        if parsed.positionals:
            _check_head_bind(
                head_id,
                department,
                member_ids,
                path,
                parsed.positionals[0],
                head_rule.positional or BIND_SELF_OR_MEMBER,
            )
        else:
            _check_head_bind(
                head_id,
                department,
                member_ids,
                path,
                str(parsed.options[option_name]),
                option_relation,
            )
        return

    if head_rule.positional is not None and parsed.positionals:
        _check_head_bind(
            head_id,
            department,
            member_ids,
            path,
            parsed.positionals[0],
            head_rule.positional,
        )

    for option_name, relation in head_rule.option_binds:
        if option_name not in parsed.options:
            if option_name in head_rule.required:
                raise bot_forbidden(head_id, path, "bound")
            continue
        _check_head_bind(
            head_id,
            department,
            member_ids,
            path,
            str(parsed.options[option_name]),
            relation,
        )


def _head_remote_self(
    parsed: Parsed,
    head_rule: HeadRule,
    head_id: str,
) -> bool:
    """Whether the command targets the head itself (or no bot at all) for rule 5."""
    if head_rule.exactly_one:
        if parsed.positionals:
            return parsed.positionals[0] == head_id
        return False
    if head_rule.positional is not None and parsed.positionals:
        return parsed.positionals[0] == head_id
    for option_name, _relation in head_rule.option_binds:
        if option_name in parsed.options:
            return str(parsed.options[option_name]) == head_id
    return True


def check_head(
    argv: list[str],
    bot: Any,
    department: str,
    members: tuple[str, ...] | list[str],
    origin: str = "local",
) -> str:
    """Validate ``argv`` under the head scope and ``origin`` (Spec 32 section 5.4).

    Returns the canonical command path or raises :class:`BotForbidden` or
    :class:`BotConfirmRequired`.
    """
    head_id = _bot_id_of(bot)
    _refuse_terminal_only(argv)
    access = _platform_access_of(bot)
    trade = _trades_demo_account(argv, origin, access)
    if trade is not None:
        return trade
    rules = head_rules(access)
    try:
        parsed = parse(argv, rules)
    except CommandForbidden as exc:
        if exc.reason == "command" and exc.command in PLATFORM_READ and access == "none":
            raise bot_forbidden(head_id, exc.command, "access") from None
        resolved = exc.command if exc.command in runner.REGISTRY else ""
        raise bot_forbidden(head_id, resolved, exc.reason, option=exc.option) from None

    head_rule = HEAD.get(parsed.path)
    if head_rule is None:
        return parsed.path

    # 1. A head hands a task only as a new chat (checked before the binds).
    if parsed.path == "chat send" and not parsed.options.get("--new"):
        raise BotForbidden(
            _HEAD_DELEGATE_MESSAGE,
            details={
                "command": parsed.path,
                "reason": "option",
                "bot": head_id,
                "option": "--new",
            },
        )

    # 2. Binds.
    _head_binds(parsed, head_rule, head_id, department, members)

    # 3. A head deletes a bot only through the user.
    if parsed.path == "bots delete":
        raise BotConfirmRequired(
            confirm_message(parsed.path, argv),
            details={"command": parsed.path, "reason": "confirm"},
        )

    # 4. Origin schedule.
    if origin == "schedule":
        if parsed.path in {"chat send", "bots schedules run"}:
            raise bot_forbidden(head_id, parsed.path, "schedule")
        if parsed.path in _SCHEDULE_USER_PATHS:
            raise schedule_confirm(parsed.path, argv)

    # 5. Origin remote.
    if origin == "remote":
        if _head_remote_self(parsed, head_rule, head_id):
            if parsed.path in {
                "bots schedules add",
                "bots schedules edit",
                "bots schedules delete",
            }:
                raise remote_confirm(parsed.path)
        elif parsed.path not in HEAD_REMOTE_MEMBER_ALLOWED:
            raise remote_confirm(parsed.path)

    # 6. Return the path.
    return parsed.path


@functools.cache
def _command_tree() -> Any:
    """The command object of the whole tree, built once per process."""
    from vector_trading.cli.main import root_command

    return root_command()


def _command_of(path: str) -> Any | None:
    """The command object of ``path``, or ``None`` when the tree has no such command."""
    node = _command_tree()
    for word in path.split():
        commands = getattr(node, "commands", None)
        if commands is None or word not in commands:
            return None
        node = commands[word]
    return node


def _father_blocked_option(path: str, tail: list[str]) -> str | None:
    """The first blocked option the Father passes, as the command's own parser reads ``tail``.

    Returns the parameter's long option name, or ``""`` when the parser cannot read ``tail``
    (fail closed: such a command is refused, not passed on).
    """
    command = _command_of(path)
    if command is None:
        return ""
    blocked = _FATHER_BLOCKED_EVERYWHERE | _FATHER_BLOCKED_PARAMS.get(path, frozenset())
    try:
        ctx = command.context_class(command, info_name=path.split()[-1], **command.context_settings)
        given, _args, _order = command.make_parser(ctx).parse_args(args=list(tail))
    except Exception:  # any parse error: the command cannot run as the Father wrote it
        return ""
    for param in command.params:
        if param.name in blocked and param.name in given:
            long_names = [opt for opt in param.opts if opt.startswith("--")]
            return str(long_names[0] if long_names else param.opts[0])
    return None


def _option_before_dd(tail: list[str], names: frozenset[str]) -> str | None:
    """Return the first matching option name from ``names`` (or its ``=`` form) before ``--``."""
    for elem in tail:
        if elem == "--":
            break
        if elem in names:
            return elem
        if elem.startswith("--") and "=" in elem:
            opt_name = elem.split("=", 1)[0]
            if opt_name in names:
                return opt_name
    return None


def _has_valid_chat_send_bot(tail: list[str]) -> bool:
    """Check Spec 31 section 5.3 step 4: ``--bot X`` (or ``--bot=X``) with ``X != 'father'``."""
    bot_values: list[str] = []
    i = 0
    n = len(tail)
    while i < n:
        elem = tail[i]
        if elem == "--":
            break
        if elem == "--bot":
            if i + 1 >= n:
                return False
            val = tail[i + 1]
            if not val or val.startswith("-"):
                return False
            bot_values.append(val)
            i += 2
            continue
        if elem.startswith("--bot="):
            val = elem[len("--bot=") :]
            if not val:
                return False
            bot_values.append(val)
        i += 1
    return bool(bot_values) and all(val != "father" for val in bot_values)


def check_father(argv: list[str], origin: str = "local") -> str:
    """Validate ``argv`` under the Father scope and ``origin`` (Spec 31 section 5.3).

    Returns the canonical command path or raises :class:`BotForbidden` or
    :class:`BotConfirmRequired`.
    """
    # 1. Resolve the command path as in Spec 30 4.4 step 2.
    path, k = resolve_command_path(argv)
    if path is None:
        raise bot_forbidden("father", "", "command")

    tail = argv[k:]

    # 1a. Registration works only on the person's terminal (Spec 32 section 10.16).
    if path in TERMINAL_ONLY:
        raise terminal_confirm(path, argv)

    # 1b. An order or a read on a proved demo account, or the help of an order command; for any
    # other account steps 2 to 8 decide.
    trade = _trades_demo_account(argv, origin)
    if trade is not None:
        return trade

    # 2. Any element --home or starting with --home=: BOT_FORBIDDEN reason option.
    if _option_before_dd(tail, frozenset({"--home"})) is not None:
        raise bot_forbidden("father", path, "option", option="--home")

    # 3. Path-specific forbidden options.
    if path == "bots edit":
        bad_opt = _option_before_dd(tail, _BOTS_EDIT_FORBIDDEN_OPTIONS)
        if bad_opt is not None:
            raise bot_forbidden("father", path, "option", option=bad_opt)
    elif path == "bots create":
        bad_opt = _option_before_dd(tail, _BOTS_CREATE_FORBIDDEN_OPTIONS)
        if bad_opt is not None:
            raise bot_forbidden("father", path, "option", option=bad_opt)
    elif path == "runs export":
        bad_opt = _option_before_dd(tail, frozenset({"--out"}))
        if bad_opt is not None:
            raise bot_forbidden("father", path, "option", option=bad_opt)
    elif path == "paper start":
        # Spec 40 section 10.4: a bot starts no session of a strategy version.
        bad_opt = _option_before_dd(tail, _PAPER_START_FORBIDDEN_OPTIONS)
        if bad_opt is not None:
            raise bot_forbidden("father", path, "option", option=bad_opt)

    # 3a. The same rules as the command's parser reads them: every spelling and alias of a
    # blocked option (``-o PATH``, ``-oPATH``). A tail it cannot read is refused in step 7a.
    blocked_opt = _father_blocked_option(path, tail)
    if blocked_opt:
        raise bot_forbidden("father", path, "option", option=blocked_opt)

    # 4. Path chat send: must contain --bot X (or --bot=X) with X != "father".
    if path == "chat send" and not _has_valid_chat_send_bot(tail):
        raise BotForbidden(
            _FATHER_DELEGATE_MESSAGE,
            details={
                "command": path,
                "reason": "option",
                "bot": "father",
                "option": "--bot",
            },
        )

    # 5. Path bots delete with --purge: BOT_CONFIRM_REQUIRED.
    if path == "bots delete" and _option_before_dd(tail, frozenset({"--purge"})) is not None:
        raise BotConfirmRequired(
            confirm_message(path, argv),
            details={"command": path, "reason": "confirm"},
        )

    # 5a. chat send with --schedule: BOT_FORBIDDEN reason option.
    if path == "chat send" and _option_before_dd(tail, frozenset({"--schedule"})) is not None:
        raise bot_forbidden("father", path, "option", option="--schedule")

    # 5b. bots schedules config with --max-concurrent or --timezone: confirmation required.
    if path == "bots schedules config" and (
        _option_before_dd(tail, frozenset({"--max-concurrent", "--timezone"})) is not None
    ):
        raise BotConfirmRequired(
            confirm_message(path, argv),
            details={"command": path, "reason": "confirm"},
        )

    # 5c. bots schedules resume --all: confirmation required.
    if path == "bots schedules resume" and (
        _option_before_dd(tail, frozenset({"--all"})) is not None
    ):
        raise BotConfirmRequired(
            confirm_message(path, argv),
            details={"command": path, "reason": "confirm"},
        )

    # 6. Path in FATHER_DENY: forbidden; in FATHER_CONFIRM: confirm required.
    if path in FATHER_DENY:
        raise bot_forbidden("father", path, "command")
    if path in FATHER_CONFIRM:
        raise BotConfirmRequired(
            confirm_message(path, argv),
            details={"command": path, "reason": "confirm"},
        )

    # 6a. Origin schedule: no chaining and no schedule changes without the user.
    if origin == "schedule":
        if path in {"chat send", "bots schedules run"}:
            raise BotForbidden(
                f"'{path}' is not allowed in a scheduled run (schedule)",
                details={"command": path, "reason": "schedule", "bot": "father"},
            )
        if path in _SCHEDULE_USER_PATHS:
            raise schedule_confirm(path, argv)

    # 7. Origin remote and path not in REMOTE_ALLOWED: BOT_CONFIRM_REQUIRED reason remote.
    if origin == "remote" and path not in REMOTE_ALLOWED:
        raise remote_confirm(path)

    # 7a. Fail closed: the parser could not tell which options the tail sets.
    if blocked_opt == "":
        raise bot_forbidden("father", path, "option")

    # 8. Return the path.
    return path


__all__ = [
    "BIND_DEPARTMENT",
    "BIND_MEMBER",
    "BIND_SELF",
    "BIND_SELF_OR_MEMBER",
    "BOT",
    "BOT_SELF",
    "FATHER_ALLOWED",
    "FATHER_CONFIRM",
    "FATHER_DENY",
    "HEAD",
    "HEAD_REMOTE_MEMBER_ALLOWED",
    "PLATFORM_READ",
    "REMOTE_ALLOWED",
    "HeadRule",
    "bot_forbidden",
    "bot_rules",
    "check_bot",
    "check_father",
    "check_head",
    "confirm_message",
    "head_rules",
    "lacks_demo_account",
    "order_help",
    "parse_bot",
    "remote_confirm",
    "resolve_command_path",
    "schedule_confirm",
    "terminal_confirm",
]
