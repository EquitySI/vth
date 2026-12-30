"""A lost network, said as one: which host could not be reached, and never as a wrong sign-in or by
the name of a Python class.

``lost`` reads what git or pip wrote; ``unreachable`` reads the error of a request of vth's own.
"""

from __future__ import annotations

import re
import ssl
from urllib.parse import urlsplit

from vector_trading.errors import DataError

__all__ = ["lost", "unreachable"]

#: What git (through curl) and pip write when a host cannot be found or does not answer.
_LOST = re.compile(
    r"could(?: not|n't) resolve (?:host|proxy)|(?:temporary failure in|failure in) name resolution"
    r"|name or service not known|nodename nor servname|getaddrinfo failed|failed to resolve"
    r"|failed to connect to|could(?: not|n't) connect to|failed to establish a new connection"
    r"|connection (?:timed out|refused|reset)|operation timed out|network is (?:unreachable|down)"
    r"|no route to host",
    re.IGNORECASE,
)
_HOST = re.compile(
    r"(?:resolve host:? |connect to |host=)['\"]?([A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?)",
    re.IGNORECASE,
)


def _no_connection(host: str) -> DataError:
    return DataError(
        f"no network connection to {host}. Check the network of this computer, then run the "
        "command again."
    )


def lost(text: str, url: str | None) -> DataError | None:
    """The error of a git or pip that wrote ``text`` because it could not reach a host: the host it
    names, else that of ``url``. ``None`` when ``text`` says anything else."""
    if _LOST.search(text) is None:
        return None
    named = _HOST.search(text)
    host = named[1] if named is not None else urlsplit(url or "").hostname
    return _no_connection(host or "the host of the package")


def unreachable(host: str, error: Exception) -> DataError:
    """The error of a request to ``host`` that ended in ``error``."""
    if isinstance(error, ssl.SSLCertVerificationError):
        return DataError(f"the certificate of {host} was not accepted, so nothing was read")
    if isinstance(error, OSError) and not isinstance(error, ssl.SSLError):
        return _no_connection(host)
    return DataError(f"{host} broke off its answer. Run the command again.")
