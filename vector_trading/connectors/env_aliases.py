"""The fixed variable names ``connectors add|auth|test --fields-env-file`` reads, per connector.

Only the demo connectors have names here: ``binance-demo`` and ``binance-sandbox`` read
``BINANCE_API_KEY`` and ``BINANCE_API_SECRET`` (the person names the connector the key was made
for), ``dnse-sandbox`` and ``dnse-lightspeed-api-v2-sandbox`` read ``DNSE_API_KEY`` and
``DNSE_API_SECRET``. Every other connector is refused, because those generic names may hold a live
key. The map is a constant: no option, field or environment variable adds to it.

``fields_from_env_text`` takes the text of an env file (``NAME=value`` lines, ``export NAME=value``
and quoted values allowed) and returns the connector's fields. A line whose name is not one of the
connector's two names is skipped before its value is looked at. No message holds a value or a line.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from vector_trading.connectors.errors import ConnectorConfigError

__all__ = ["SANDBOX_ENV_ALIASES", "env_aliases", "fields_from_env_text"]

_BINANCE: Final[Mapping[str, str]] = MappingProxyType(
    {"api_key": "BINANCE_API_KEY", "api_secret": "BINANCE_API_SECRET"}
)
_DNSE: Final[Mapping[str, str]] = MappingProxyType(
    {"api_key": "DNSE_API_KEY", "api_secret": "DNSE_API_SECRET"}
)

#: Connector id -> field name -> the variable of the env file that holds it. Fixed in code.
SANDBOX_ENV_ALIASES: Final[Mapping[str, Mapping[str, str]]] = MappingProxyType(
    {
        "binance-demo": _BINANCE,
        "binance-sandbox": _BINANCE,
        "dnse-lightspeed-api-v2-sandbox": _DNSE,
        "dnse-sandbox": _DNSE,
    }
)

_FIELD = "fields_env_file"


def env_aliases(connector_id: str) -> Mapping[str, str]:
    """The field -> variable map of ``connector_id``; any connector without one is refused."""
    aliases = SANDBOX_ENV_ALIASES.get(connector_id)
    if aliases is None:
        *first, last = sorted(SANDBOX_ENV_ALIASES)
        raise ConnectorConfigError(
            f"--fields-env-file works only for {', '.join(first)} and {last}: the names it "
            f"reads may hold a live key, so connector '{connector_id}' is refused. Use "
            "--fields-file for it.",
            field=_FIELD,
        )
    return aliases


def _value(raw: str) -> str:
    """The value of one ``NAME=value`` line: quotes removed, or an unquoted ``#`` comment."""
    text = raw.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    comment = text.find(" #")
    if comment >= 0:
        text = text[:comment]
    return text.strip()


def fields_from_env_text(connector_id: str, text: str) -> dict[str, str]:
    """The fields of ``connector_id`` from env-file ``text``; both of its names must be set.

    Only the connector's own two names are read; the last line of a name wins, as in a shell.
    """
    aliases = env_aliases(connector_id)
    wanted = {variable: field for field, variable in aliases.items()}
    found: dict[str, str] = {}
    for line in text.splitlines():
        name, sep, rest = line.strip().partition("=")
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export ") :].strip()
        if not sep or name not in wanted:
            continue
        found[wanted[name]] = _value(rest)
    missing = [aliases[field] for field in sorted(aliases) if not found.get(field)]
    if missing:
        raise ConnectorConfigError(
            f"the env file sets no value for {', '.join(missing)}, which connector "
            f"'{connector_id}' needs.",
            field=_FIELD,
            details={"missing": missing},
        )
    return found
