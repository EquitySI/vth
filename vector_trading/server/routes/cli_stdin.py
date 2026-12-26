"""What a paired device's call may run, for which agent, and which standard input its command gets
(Spec 30 section 3.9): one rule for ``/cli`` and ``/cli/stream``."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.errors import BotInvalid
from vector_trading.services.bots.ids import ID_RE, id_from_name
from vector_trading.services.bots.model import FATHER_ID
from vector_trading.services.remote import scopes, scopes_nodes
from vector_trading.services.remote.errors import CommandForbidden


def _is_lead(bot_id: str, root: Path) -> bool:
    """Whether ``bot_id``, however it is written, names the chief of staff or a department head.

    While the departments file cannot be read, any agent may be a head.
    """
    named = bot_id if ID_RE.match(bot_id) else id_from_name(bot_id, ())
    if named == FATHER_ID:
        return True
    try:
        departments = Departments(root, lambda: datetime.now(UTC)).load().departments
    except BotInvalid:
        return True
    return any(department.head == named for department in departments)


def allowed_call(argv: list[str], stdin: str | None, scope: str, root: Path) -> tuple[str, str]:
    """The command path of ``argv`` and the text its command reads, or :class:`CommandForbidden`.

    ``root`` is the bots directory of the home. The scope decides first, then the agent: a row with
    ``not_leads`` is refused for the chief of staff and a department head before the text is looked
    at. Then a row without ``stdin_bytes`` takes no standard input, and a row with it needs one of
    at most that many UTF-8 bytes: a call that left the text out is refused, so it never writes an
    empty file. Every other command reads the empty text, never the terminal the server runs in.
    """
    rules = scopes_nodes.rules_for(scope)
    call = scopes.parse(argv, rules)
    path, rule = call.path, rules[call.path]
    if rule.not_leads and _is_lead(call.positionals[0], root):
        refusal = CommandForbidden(path, "agent")
        refusal.args = (
            f"'{path}' is not allowed from a phone for this agent: the phone sets up the other "
            "agents; the chief's soul and schedules, and a department head's, are set at the PC",
        )
        raise refusal
    if rule.stdin_bytes == 0:
        if stdin is not None:
            raise CommandForbidden("", "stdin")
        return path, ""
    if stdin is None:
        raise CommandForbidden(path, "stdin")
    if len(stdin.encode("utf-8", "surrogatepass")) > rule.stdin_bytes:
        raise CommandForbidden(path, "size")
    return path, stdin


__all__ = ["allowed_call"]
