"""What a paired device's call may run and which standard input its command gets (Spec 30 section
3.9): one rule for ``/cli`` and ``/cli/stream``."""

from __future__ import annotations

from vector_trading.services.remote import scopes, scopes_nodes
from vector_trading.services.remote.errors import CommandForbidden


def allowed_call(argv: list[str], stdin: str | None, scope: str) -> tuple[str, str]:
    """The command path of ``argv`` and the text its command reads, or :class:`CommandForbidden`.

    The scope decides first. Then a row without ``stdin_bytes`` takes no standard input, and a row
    with it needs one of at most that many UTF-8 bytes: a call that left the text out is refused,
    so it never writes an empty file. Every other command reads the empty text, never the terminal
    the server runs in.
    """
    path = scopes.check(argv, scope)
    limit = scopes_nodes.rules_for(scope)[path].stdin_bytes
    if limit == 0:
        if stdin is not None:
            raise CommandForbidden("", "stdin")
        return path, ""
    if stdin is None:
        raise CommandForbidden(path, "stdin")
    if len(stdin.encode("utf-8", "surrogatepass")) > limit:
        raise CommandForbidden(path, "size")
    return path, stdin


__all__ = ["allowed_call"]
