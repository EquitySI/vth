"""A hand-over between agents: ``vth chat send --bot <agent>`` run by an agent (Spec 31 6.4).

The harness of the sender reports a shell command. The send it ran stored a question in a chat of
the other agent, with who sent it (``messages.from_bot``, ``from_session``, ``from_turn``). Here
the command is read (``read_send``), the hand-overs of a turn are matched to the chats they
opened (``match``), and a question says who sent it (``senders``). Nothing is written.
"""

from __future__ import annotations

import contextlib
import re
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from vector_trading.services.chat.records import running_turn
from vector_trading.services.sqlite_wait import WAIT_SECONDS

__all__ = [
    "HandOver",
    "Question",
    "Send",
    "ends_in_send",
    "match",
    "questions",
    "questions_of",
    "read_send",
    "senders",
    "sent_from",
]

#: The start of the reply stored for a turn that failed (``harnesses.failed_reply``).
TURN_FAILED = "The reply failed"
_CUT = "…"
_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ash", "ksh"})
_BEFORE_SHELL = frozenset({"env", "nohup", "time", "exec", "command", "nice", "stdbuf", "timeout"})
#: The options of ``chat send`` that take a value.
_VALUED = frozenset(
    {
        "--bot",
        "--context-url",
        "--file",
        "--harness",
        "--home",
        "--model",
        "--reasoning",
        "--schedule",
    }
)
_SHORT_VALUED = "hmr"
#: A command nested deeper than this is not read further.
_DEEPEST = 20
_SESSION_ID = re.compile(r"s_[0-9a-f]{12}")
_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*=")
_VARIABLE = re.compile(r"[A-Za-z_]\w*|[0-9?@*#!$-]")
_HEREDOC = re.compile(r"""-?[ \t]*(?:'([^'\n]*)'|"([^"\n]*)"|\\?([\w.+-]+))""")
_ANSI = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"'}


class Send(NamedTuple):
    """What a ``vth chat send`` command says: the agent (``""`` without ``--bot``) and the message
    (None when the command does not hold it: standard input, a variable, a substitution)."""

    bot: str
    message: str | None


class _Word(NamedTuple):
    text: str
    #: It holds a variable or a substitution, whose value the command does not tell.
    dynamic: bool


class _Shell:
    """A reader of a shell script, as far as a command needs it: the simple commands, each as its
    words. A redirection and the body of a here-document are left out. A quote that is never closed
    is a command that was cut, and its last word ends with ``…``."""

    def __init__(self, text: str, at: int = 0, level: int = 0) -> None:
        self.text = text
        self.at = at
        self._level = level  # how many ``$(`` this one is inside
        self.commands: list[list[_Word]] = []
        self._words: list[_Word] = []
        self._parts: list[str] | None = None
        self._dynamic = False
        self._dropped = False  # the word being read is where a redirection goes
        self._documents: list[tuple[str, bool]] = []

    def read(self, nested: bool = False) -> int:
        """Read to the end, or with ``nested`` past the ``)`` of a ``$(``; where it stopped."""
        depth = 0
        while self.at < len(self.text):
            char = self.text[self.at]
            if char == "\\":
                self._escape()
            elif char == "'":
                self._single()
            elif char == '"':
                self._double()
            elif self.text.startswith("$'", self.at):
                self._ansi()
            elif char in "$`":
                self._expansion()
            elif char in " \t\r":
                self._end_word()
                self.at += 1
            elif char == "#" and self._parts is None:
                end = self.text.find("\n", self.at)
                self.at = len(self.text) if end < 0 else end
            elif char == "\n":
                self._end_command()
                self.at += 1
                self._skip_documents()
            elif char in "<>" or self.text.startswith("&>", self.at):
                self._redirection()
            elif char in ";&|()":
                if nested and char == ")" and depth == 0:
                    self.at += 1
                    break
                depth += {"(": 1, ")": -1}.get(char, 0)
                self._end_command()
                self.at += 1
            else:
                self._add(char)
                self.at += 1
        self._end_command()
        return self.at

    def _add(self, text: str) -> None:
        if self._parts is None:
            self._parts = []
        self._parts.append(text)

    def _end_word(self) -> None:
        if self._parts is None:
            return
        if not self._dropped:
            self._words.append(_Word("".join(self._parts), self._dynamic))
        self._parts, self._dynamic, self._dropped = None, False, False

    def _end_command(self) -> None:
        self._end_word()
        self._dropped = False
        if self._words:
            self.commands.append(self._words)
            self._words = []

    def _unclosed(self) -> None:
        if not (self._parts and self._parts[-1].endswith(_CUT)):
            self._add(_CUT)

    def _escape(self) -> None:
        following = self.text[self.at + 1 : self.at + 2]
        if following and following != "\n":
            self._add(following)
        self.at += 2

    def _single(self) -> None:
        end = self.text.find("'", self.at + 1)
        self._add(self.text[self.at + 1 : len(self.text) if end < 0 else end])
        if end < 0:
            self._unclosed()
        self.at = len(self.text) if end < 0 else end + 1

    def _double(self) -> None:
        self._add("")
        self.at += 1
        while self.at < len(self.text):
            char = self.text[self.at]
            if char == '"':
                self.at += 1
                return
            following = self.text[self.at + 1 : self.at + 2]
            if char == "\\" and following and following in '"\\$`\n':
                if following != "\n":
                    self._add(following)
                self.at += 2
            elif char in "$`":
                self._expansion()
            else:
                self._add(char)
                self.at += 1
        self._unclosed()

    def _ansi(self) -> None:
        self._add("")
        self.at += 2
        while self.at < len(self.text):
            char = self.text[self.at]
            if char == "'":
                self.at += 1
                return
            following = self.text[self.at + 1 : self.at + 2]
            if char == "\\" and following:
                self._add(_ANSI.get(following, "\\" + following))
                self.at += 2
            else:
                self._add(char)
                self.at += 1
        self._unclosed()

    def _expansion(self) -> None:
        start, end = self.at, len(self.text)
        if self.text[start] == "`":
            at = start + 1
            while at < end and self.text[at] != "`":
                at += 2 if self.text[at] == "\\" else 1
            self.at = min(at + 1, end)
        elif self.text.startswith("$(", start):
            inner = _Shell(self.text, start + 2, self._level + 1)
            self.at = inner.read(nested=True) if self._level < _DEEPEST else end
        elif self.text.startswith("${", start):
            close = self.text.find("}", start)
            self.at = end if close < 0 else close + 1
        elif name := _VARIABLE.match(self.text, start + 1):
            self.at = name.end()
        else:  # a dollar sign that is only itself
            self._add("$")
            self.at += 1
            return
        self._add(self.text[start : self.at])
        self._dynamic = True

    def _redirection(self) -> None:
        if self._parts is not None and "".join(self._parts).isdigit():
            self._parts = None  # the descriptor of 2>&1
        self._end_word()
        if self.text.startswith("<<", self.at) and not self.text.startswith("<<<", self.at):
            found = _HEREDOC.match(self.text, self.at + 2)
            if found:
                delimiter = next(group for group in found.groups() if group is not None)
                self._documents.append((delimiter, self.text.startswith("-", self.at + 2)))
            self.at = found.end() if found else self.at + 2
            return
        while self.at < len(self.text) and self.text[self.at] in "<>&|":
            self.at += 1
        self._dropped = True

    def _skip_documents(self) -> None:
        for delimiter, indented in self._documents:
            while self.at < len(self.text):
                end = self.text.find("\n", self.at)
                end = len(self.text) if end < 0 else end
                line = self.text[self.at : end]
                self.at = end + 1
                if (line.lstrip("\t") if indented else line) == delimiter:
                    break
        self._documents = []


def _program(word: str) -> str:
    return word.rsplit("/", 1)[-1]


def _program_at(words: list[_Word]) -> int:
    """Where the program of a simple command stands, after assignments and wrappers."""
    at = 0
    while at < len(words):
        word = words[at].text
        before = _ASSIGNMENT.match(word) or _program(word) in _BEFORE_SHELL
        if not (before or (at and (word.startswith("-") or word[:1].isdigit()))):
            break
        at += 1
    return at


def _script_of(words: list[_Word]) -> _Word | None:
    """The script a simple command hands to a shell with ``-c``, as in ``bash -lc '...'``."""
    at = _program_at(words)
    if at >= len(words) or _program(words[at].text) not in _SHELLS:
        return None
    for index in range(at + 1, len(words) - 1):
        option = words[index].text
        if option.startswith("-") and not option.startswith("--") and "c" in option:
            return words[index + 1]
    return None


def _sends(words: list[_Word], at: int) -> bool:
    """Whether the words of a simple command say ``vth chat send`` from ``at`` on."""
    said = [word.text for word in words[at : at + 3]]
    return len(said) == 3 and _program(said[0]) == "vth" and said[1:] == ["chat", "send"]


def _message(new: bool, words: list[_Word]) -> str | None:
    """The prompt of the positional ``words``, by the rules of ``chat send``."""
    if len(words) > 2:
        return None  # ``chat send`` refuses a third one
    target, text = (*words, None, None)[:2]
    if new or (target is not None and target.text in ("--new", "new")):
        prompt = text if text is not None else (target if new else None)
    elif text is not None:
        prompt = text
    else:
        prompt = None if target is None or _SESSION_ID.fullmatch(target.text) else target
    if prompt is None or prompt.dynamic or prompt.text in ("", "-"):
        return None
    return prompt.text


def _arguments(words: list[_Word]) -> Send:
    bot, new, at = "", False, 0
    positionals: list[_Word] = []
    while at < len(words):
        word = words[at].text
        if word == "--":
            positionals += words[at + 1 :]
            break
        if word.startswith("--"):
            name, equals, value = word.partition("=")
            if name in _VALUED and not equals:
                at += 1
                value = words[at].text if at < len(words) else ""
            bot = value if name == "--bot" else bot
            new = new or word == "--new"
        elif len(word) > 1 and word.startswith("-"):
            at += 1 if len(word) == 2 and word[1] in _SHORT_VALUED else 0
        else:
            positionals.append(words[at])
        at += 1
    return Send(bot, _message(new, positionals))


def read_send(command: str, depth: int = 0) -> Send | None:
    """The first ``vth chat send`` of a shell command that names an agent, else the first one, else
    None. A script that a shell gets with ``-c`` is read too."""
    shell = _Shell(command)
    shell.read()
    first: Send | None = None
    for words in shell.commands:
        send: Send | None = None
        script = _script_of(words)
        if script is not None and depth < 3:
            send = read_send(script.text, depth + 1)
            # The outer shell filled the script in: a ``$`` left in the message is not its words.
            if send and script.dynamic and send.message and re.search("[$`]", send.message):
                send = Send(send.bot, None)
        for start in range(len(words)):
            if _sends(words, start):
                send = _arguments(words[start + 3 :])
                break
        if send is not None and send.bot:
            return send
        first = first or send
    return first


def ends_in_send(command: str, depth: int = 0) -> bool:
    """Whether ``command`` ends inside a ``vth chat send`` that it runs, as one does that was cut
    before its ``--bot``. Text that only names the send does not."""
    shell = _Shell(command)
    shell.read()
    if not shell.commands:
        return False
    words = shell.commands[-1]
    script = _script_of(words)
    if script is not None and depth < 3:
        return ends_in_send(script.text, depth + 1)
    return _sends(words, _program_at(words))


@dataclass(frozen=True)
class Question:
    """A question that an agent sent from a chat, as the chat that holds it keeps it."""

    id: str
    session_id: str
    bot_id: str | None
    content: str
    #: The turn of the sender's chat that sent it: the id of that turn's question.
    turn: str | None = None
    #: The reply that followed it, None while there is none.
    answer: str | None = None


@dataclass(frozen=True)
class HandOver:
    """An ``agent`` item of a turn that is a hand-over, and has no chat yet."""

    id: str
    agent: str
    #: The message read from the command, cleaned; ``""`` when the command holds none.
    text: str
    #: ``sent``, ``replied`` or ``failed``.
    state: str
    #: What the command printed; ``""`` while it has not ended.
    output: str = ""


def _looks_failed(one: HandOver) -> bool:
    """A command that failed, also one whose failure a pipe hid from the exit code."""
    return one.state == "failed" or "Error [" in one.output or "vt.error.v1" in one.output


def _same_words(said: str, words: str) -> bool:
    """Whether the cleaned message ``said`` of a command, cut or not, is the cleaned ``words``."""
    if said.endswith(_CUT):
        return words.startswith(said[:-1])
    return not said or said == words


def _could_open(one: HandOver, question: Question) -> bool:
    """Whether the command of ``one`` may have stored ``question``: a command that has not ended
    has no answered chat, one that ended well none that failed, and one that failed none that
    answered."""
    if question.answer is None:
        return True
    if one.state == "sent":
        return False
    return question.answer.startswith(TURN_FAILED) == _looks_failed(one)


def _proven(one: HandOver, offered: Sequence[Question]) -> Question | None:
    """The one question of ``offered`` whose chat the output of ``one`` names, else the one whose
    answer it ends with; of several such answers the longest, when it is the only one that long."""
    for question in offered:
        if question.session_id in one.output:
            return question
    if _looks_failed(one):
        return None
    said = one.output.rstrip()
    ends = [
        (len(answer), question)
        for question in offered
        if (answer := (question.answer or "").strip()) and said.endswith(answer)
    ]
    longest = max((size for size, _ in ends), default=0)
    best = [question for size, question in ends if size == longest]
    return best[0] if len(best) == 1 else None


def _cover(group: Sequence[str], choices: Mapping[str, Sequence[str]]) -> dict[str, str] | None:
    """A question for every hand-over of ``group``, none twice, the earlier hand-over the earlier
    question where it can; None when there is no such way."""
    taken: dict[str, str] = {}  # question -> hand-over

    def place(one: str, seen: set[str]) -> bool:
        free = [question for question in choices[one] if question not in taken]
        if free:
            taken[free[0]] = one
            return True
        for question in choices[one]:
            if question not in seen:
                seen.add(question)
                if place(taken[question], seen):
                    taken[question] = one
                    return True
        return False

    if not all(place(one, set()) for one in group):
        return None
    return {one: question for question, one in taken.items()}


def _groups(choices: Mapping[str, Sequence[str]]) -> list[list[str]]:
    """The hand-overs that share questions, each group in the order of ``choices``."""
    groups: list[tuple[set[str], set[str]]] = []  # (questions, hand-overs)
    for one, offered in choices.items():
        shared, members = set(offered), {one}
        for group in [group for group in groups if group[0] & shared]:
            shared |= group[0]
            members |= group[1]
            groups.remove(group)
        groups.append((shared, members))
    return [[one for one in choices if one in members] for _, members in groups]


def match(
    hand_overs: Sequence[HandOver], opened: Sequence[Question], words: Mapping[str, str]
) -> dict[str, tuple[str, bool]]:
    """Which question each hand-over stored: ``{hand-over id: (question id, certain)}``.

    ``opened`` are the questions of the hand-overs' turn that have no hand-over yet, oldest first,
    and ``words`` their cleaned texts. A hand-over is left out when its chat cannot be told.

    1. Certain: its command's output names the chat, or ends with its answer and no other one.
    2. Of the others, those that could have stored the same questions get one only when there is
       one for each of them: else nobody can say which of them has none.
    """
    free = {question.id: question for question in opened}
    found: dict[str, tuple[str, bool]] = {}

    def asked_of(one: HandOver) -> list[Question]:
        return [
            question
            for question in free.values()
            if question.bot_id == one.agent and _same_words(one.text, words[question.id])
        ]

    for one in hand_overs:
        if proven := _proven(one, asked_of(one)):
            found[one.id] = (proven.id, True)
            del free[proven.id]
    choices = {
        one.id: [question.id for question in asked_of(one) if _could_open(one, question)]
        for one in hand_overs
        if one.id not in found
    }
    for group in _groups(choices):
        for one_id, question_id in (_cover(group, choices) or {}).items():
            found[one_id] = (question_id, False)
    return found


def questions(conn: sqlite3.Connection, chat: str) -> list[Question]:
    """The questions that agents sent from the chat ``chat``, oldest first."""
    rows = conn.execute(
        "SELECT m.id, m.session_id, s.bot_id, m.content, m.from_turn, "
        "(SELECT CASE WHEN a.role = 'assistant' THEN a.content END FROM messages a "
        "WHERE a.session_id = m.session_id AND a.rowid > m.rowid ORDER BY a.rowid LIMIT 1) "
        "FROM messages m JOIN sessions s ON s.id = m.session_id "
        "WHERE m.from_session = ? AND m.role = 'user' ORDER BY m.created_at, m.rowid;",
        (chat,),
    ).fetchall()
    return [Question(*row) for row in rows]


def _open(db_path: Path) -> contextlib.closing[sqlite3.Connection]:
    return contextlib.closing(sqlite3.connect(str(db_path), timeout=WAIT_SECONDS))


def questions_of(db_path: Path, chat: str, turn: str) -> list[Question]:
    """``questions`` of the turn ``turn`` of the chat ``chat``."""
    with _open(db_path) as conn:
        return [question for question in questions(conn, chat) if question.turn == turn]


def sent_from(
    db_path: Path, environ: Mapping[str, str], now: datetime
) -> tuple[str, str | None, str | None] | None:
    """What a question keeps of the agent that sends it: its id, the chat it sends from and the
    turn that runs there (``messages.from_bot``, ``from_session``, ``from_turn``); None when a
    person sends it."""
    bot = environ.get("VT_BOT_ID")
    if not bot:
        return None
    chat = environ.get("VT_CHAT_SESSION") or None
    turn = None
    if chat is not None:
        with _open(db_path) as conn:
            row = conn.execute("SELECT work_json FROM sessions WHERE id = ?;", (chat,)).fetchone()
        turn = running_turn(row[0], now) if row else None
    return bot, chat, turn


def senders(db_path: Path, session_id: str) -> dict[str, dict[str, str | None] | None]:
    """``from_agent`` of each message of a chat, by its id: ``{"bot_id", "session_id"}`` for a
    question that an agent sent, both null for one stored before they were kept, else None. The
    ``session_id`` is null too when that chat was deleted."""
    with _open(db_path) as conn:
        rows = conn.execute(
            "SELECT m.id, m.role, m.by_agent, m.from_bot, s.id "
            "FROM messages m LEFT JOIN sessions s ON s.id = m.from_session "
            "WHERE m.session_id = ?;",
            (session_id,),
        ).fetchall()
    return {
        message: {"bot_id": bot, "session_id": chat} if role == "user" and by_agent else None
        for message, role, by_agent, bot, chat in rows
    }
