"""Scope definitions and argv allow-list enforcement (Spec 30 section 4)."""

from __future__ import annotations

from vector_trading.cli.runner import REGISTRY
from vector_trading.services.remote.errors import ForbiddenCommandError

# The mobile allow-list: canonical command path -> set of allowed options.
# Global options --home, --db, and path-valued options are excluded and forbidden.
MOBILE_COMMANDS: dict[str, set[str]] = {
    "runs list": {
        "--alpha",
        "-a",
        "--dataset",
        "-d",
        "--profile",
        "-p",
        "--kind",
        "--state",
        "--sort",
        "--asc",
        "--page",
        "--page-size",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "runs show": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "runs series": {
        "--what",
        "--max-points",
        "--symbol",
        "--page",
        "--page-size",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "runs steps": {
        "--sort",
        "--min-trades",
        "--page",
        "--page-size",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "runs compare": {
        "--max-points",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "alphas list": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "alphas show": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "alphas source": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "profiles list": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "profiles show": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "data list": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "data show": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "data preview": {
        "--symbol",
        "--limit",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "data stats": {
        "--symbols",
        "--from",
        "--to",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "paper status": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "paper table": {
        "--limit",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "paper pause": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "paper resume": {
        "--clear-breaker",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "paper stop": {
        "--flatten",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "signal": {
        "--alpha",
        "-a",
        "--dataset",
        "-d",
        "--profile",
        "-p",
        "--param",
        "-P",
        "--cash",
        "--holdings",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "paper signal": {
        "--alpha",
        "-a",
        "--dataset",
        "-d",
        "--profile",
        "-p",
        "--param",
        "-P",
        "--cash",
        "--holdings",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat harnesses": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat harnesses list": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat models": {
        "--refresh",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat reasoning": {
        "--model",
        "-m",
        "--refresh",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat sessions list": {
        "--limit",
        "-n",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat sessions show": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat sessions new": {
        "--harness",
        "-h",
        "--model",
        "-m",
        "--reasoning",
        "-r",
        "--title",
        "-t",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat sessions rename": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat sessions delete": {
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat search": {
        "--limit",
        "-n",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "chat send": {
        "--new",
        "--harness",
        "-h",
        "--model",
        "-m",
        "--reasoning",
        "-r",
        "--json",
        "--ndjson",
        "--quiet",
    },
    "version": {
        "--json",
        "--ndjson",
        "--quiet",
    },
}

# Allowed options that consume an argument value
OPTS_WITH_VALUE: set[str] = {
    "--alpha",
    "-a",
    "--dataset",
    "-d",
    "--profile",
    "-p",
    "--kind",
    "--state",
    "--sort",
    "--page",
    "--page-size",
    "--what",
    "--max-points",
    "--symbol",
    "--min-trades",
    "--limit",
    "-n",
    "--symbols",
    "--from",
    "--to",
    "--param",
    "-P",
    "--cash",
    "--holdings",
    "--harness",
    "-h",
    "--model",
    "-m",
    "--reasoning",
    "-r",
    "--title",
    "-t",
}


def check(argv: list[str]) -> str:
    """Validate that argv represents an allowed command and options under the mobile scope.

    Resolves the command from the parsed registry (never string prefix).
    Rejects unknown commands, unlisted options, --home, --db, path-valued options,
    abbreviations, and --opt=value tricks.

    Returns:
        The canonical command path (e.g. 'runs list').

    Raises:
        ForbiddenCommandError: if forbidden, unknown, or containing unlisted options.
    """
    if not argv:
        raise ForbiddenCommandError("", "empty command")

    # Reject any global forbidden options immediately across all tokens
    for arg in argv:
        opt = arg.split("=", 1)[0]
        if opt in ("--home", "--db"):
            cmd_preview = " ".join(argv[:2])
            raise ForbiddenCommandError(
                cmd_preview,
                f"option '{opt}' is forbidden in remote mode.",
            )

    # Resolve command from the registry by exact prefix token match (longest first)
    cmd_path: str | None = None
    cmd_len = 0
    for size in (3, 2, 1):
        if len(argv) >= size:
            candidate = " ".join(argv[:size])
            if candidate in REGISTRY:
                cmd_path = candidate
                cmd_len = size
                break

    # Alias check for 'paper signal'
    if cmd_path is None and len(argv) >= 2 and argv[0] == "paper" and argv[1] == "signal":
        cmd_path = "signal"
        cmd_len = 2

    if cmd_path is None:
        unknown = " ".join(argv[:2])
        raise ForbiddenCommandError(unknown, f"unknown command: {unknown}")

    if cmd_path not in MOBILE_COMMANDS:
        raise ForbiddenCommandError(
            cmd_path,
            f"command '{cmd_path}' is not allowed in remote mode.",
        )

    allowed_opts = MOBILE_COMMANDS[cmd_path]
    rest = argv[cmd_len:]
    skip_next = False

    for arg in rest:
        if skip_next:
            skip_next = False
            continue
        if arg == "--":
            # Arguments after -- are treated as positional arguments
            break
        if arg.startswith("-"):
            # Check for negative numbers (positional argument value)
            try:
                float(arg)
                continue
            except ValueError:
                pass

            opt = arg.split("=", 1)[0]
            if opt not in allowed_opts:
                raise ForbiddenCommandError(
                    cmd_path,
                    f"option '{opt}' is not allowed for command '{cmd_path}' in remote mode.",
                )
            if "=" not in arg and opt in OPTS_WITH_VALUE:
                skip_next = True

    return cmd_path


__all__ = ["MOBILE_COMMANDS", "OPTS_WITH_VALUE", "check"]
