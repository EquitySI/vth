"""Redaction of the text of a harness CLI before a person sees it (Spec 29 section 4.1).

A harness CLI's stderr, and the error text in its output, can hold a token, a key or a prompt
fragment. Every driver passes that text through this module before it reaches a chat error or the
note of a model list, so the web UI, the terminal UI and the paired phone never show it. Nothing
is stored after a turn (D-99); only the live text is cleaned.

Pure functions: no I/O, no clock, no environment.
"""

from __future__ import annotations

import re

__all__ = [
    "DETAIL_LIMIT",
    "REDACTED",
    "clean_cli_text",
    "error_detail",
    "may_be_key",
    "redact",
]

#: The most characters of one CLI text a person is shown.
DETAIL_LIMIT = 300
REDACTED = "[redacted]"

_ANSI = re.compile(
    r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # an operating system command (a window title)
    r"|\x1b\[[0-?]*[ -/]*[@-~]"  # a control sequence (colours, cursor)
    r"|\x1b[@-Z\\-_]"  # any other two-character escape
)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
#: Like ``_CONTROL`` but it keeps the tab and the line feed.
_CONTROL_KEEP_LINES = re.compile(r"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]|\r(?!\n)")
#: ``access_token=...``, ``"api_key": "..."``, ``x-api-key: ...``, ``Authorization: Basic ...``: the
#: value is secret. The key is any word that holds one of these names (``X-Api-Key``,
#: ``Proxy-Authorization``, ``client_secret``); a ``Bearer`` or ``Basic`` word before the value is
#: part of the value. The key starts at a word start, so a very long word is scanned once.
_KEY_VALUE = re.compile(
    r"""((?<![\w.-])[\w.-]*(?:token|secret|passw(?:or)?d|pwd|api[-_]?key|access[-_]?key"""
    r"""|private[-_]?key|authorization)[\w.-]*["']?\s*[:=]\s*)"""
    r"""((?:(?:Bearer|Basic)\s+)?(?:"[^"]*"|'[^']*'|[^\s,;}\]"']+))""",
    re.IGNORECASE,
)
#: ``Cookie: a=1; b=2`` and ``Set-Cookie: sid=1; Path=/``: a cookie header is a list, so an
#: unquoted value runs to the end of the line. ``cookies: 3`` and ``cookie jar`` are not headers.
_COOKIE = re.compile(
    r"""((?<![\w.-])[\w.-]*cookie["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|[^\r\n"']+)""",
    re.IGNORECASE,
)
_BEARER = re.compile(r"\bBearer\s+\S+", re.IGNORECASE)
#: ``Basic <credential>`` outside a header. The word ``Basic`` is common, so the next word counts
#: as a credential only when it is 8 or more characters of the base64 alphabet with a digit or a
#: ``+``, ``/`` or ``=`` in it; ``Basic usage`` and ``Basic authentication`` stay.
_BASIC = re.compile(
    r"\bBasic\s+(?=[A-Za-z0-9+/_-]*[0-9+/=])[A-Za-z0-9+/=_-]{8,}",
    re.IGNORECASE,
)
_PREFIXED = re.compile(r"\b(?:eyJ|sk-|ghp_|github_pat_|xox|AKIA)[\w.+/=-]*")
_LONG_RUN = re.compile(r"[A-Za-z0-9+/=_-]{40,}")
#: Where a run goes on with another kind of sign: ``k2``, ``35B``, ``aB``. ``Ab`` is no change: so
#: begins a word.
_CHANGE = re.compile(r"[a-z](?=[A-Z0-9])|[A-Z](?=[0-9])|[0-9](?=[A-Za-z])")


def redact(text: str) -> str:
    """``text`` with every secret-shaped part replaced by ``[redacted]``.

    Covers ``key=value``, ``key: value`` and ``"key": "value"`` pairs whose key names a token,
    secret, password (``passwd``, ``pwd``), api key (``api_key``, ``api-key``, ``apikey``,
    ``x-api-key``), access key, private key or authorization (``Proxy-Authorization``), the
    ``Bearer`` or ``Basic`` credential after it, a whole ``Cookie`` or ``Set-Cookie`` header,
    well-known token prefixes and any long run of token characters. Ordinary words are left as
    they are.
    """
    text = _COOKIE.sub(lambda m: m.group(1) + REDACTED, text)
    text = _KEY_VALUE.sub(lambda m: m.group(1) + REDACTED, text)
    text = _BEARER.sub(f"Bearer {REDACTED}", text)
    text = _BASIC.sub(f"Basic {REDACTED}", text)
    text = _PREFIXED.sub(REDACTED, text)
    return _LONG_RUN.sub(REDACTED, text)


def may_be_key(name: str) -> bool:
    """Whether the name of a model may be a key instead.

    It is when :func:`redact` finds one of its known forms in it. A long run of token characters
    alone is not enough, since a model may have a long name: it counts when it looks random, so
    when the kind of sign changes more than once in five signs. A name is made of words, as in
    ``accounts/x/models/qwen3-coder-480b-a35b-instruct``.
    """
    if any(form.search(name) for form in (_COOKIE, _KEY_VALUE, _BEARER, _BASIC, _PREFIXED)):
        return True
    return any(5 * len(_CHANGE.findall(run)) > len(run) for run in _LONG_RUN.findall(name))


def clean_cli_text(text: str, limit: int = DETAIL_LIMIT) -> str:
    """The first real line of a CLI's text, safe to show a person.

    The first line that is not empty and does not start with ``Warning:``, without ANSI codes,
    with every token-shaped word replaced by ``[redacted]``, cut to ``limit`` characters. The cut
    comes after the redaction, so a secret is never cut in half and left.
    """
    plain = _ANSI.sub("", text)
    for raw in plain.split("\n"):
        candidate = _CONTROL.sub("", raw).strip()
        if candidate and not candidate.startswith("Warning:"):
            return redact(candidate)[:limit]
    return ""


def error_detail(text: str, limit: int = DETAIL_LIMIT) -> str:
    """The whole of a CLI's text, safe to show a person in an error.

    Without ANSI codes and control characters (lines stay), with every secret-shaped part
    replaced by ``[redacted]``, trimmed, and cut to ``limit`` characters. The cut comes after the
    redaction, so a secret is never cut in half and left. Empty text gives an empty string.
    """
    plain = _CONTROL_KEEP_LINES.sub("", _ANSI.sub("", text))
    lines = [line.strip() for line in plain.split("\n")]
    return redact("\n".join(line for line in lines if line))[:limit]
