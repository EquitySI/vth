"""The rules of a hand-over between agents (issue #1429, Spec 31 section 6.4): which chat it opened,
what its card says and who sent it. A failure starts with the rule.

HND-R1  The text of a hand-over is its message, never a command line. Source: issue, Behaviour 1.
        Allowed: ``vth chat send --bot scout --new -- new 'Check it'`` says "Check it"; ``... new -``
        says "A message to scout". Refused: the command line as the text.
HND-R2  No chat is given to two hand-overs. Source: Behaviour 3.
        Allowed: two "Check it" to scout with chats s_1 and s_2: one each. Refused: both s_1.
HND-R3  A hand-over gets only a chat that a send of its own turn opened, for its agent, with its
        words when the command holds them; never the newest chat of the agent. Source: Behaviour 3.
        Allowed: the "Check it" that this turn sent scout. Refused: a newer chat of scout with other
        words, or one that a person or another turn opened.
HND-R4  A refused hand-over gets no chat; when it cannot be told which of two alike ones opened the
        one chat there is, neither gets it. Source: Behaviour 3.
        Allowed: a refused and a replied "Check it" with one chat: the replied one gets it. Refused:
        the refused one gets it.
HND-R5  A question an agent sent names that agent and its chat; a person's question, an answer and a
        scheduled run name nobody; a question from before names ``{null, null}``. Behaviour 2.
        Allowed: ``{"bot_id": "father", "session_id": "s_1"}``. Refused: the same on a person's
        question.
HND-R6  A deleted chat gives no chat, and a chat once given is never changed. Behaviour 3.
        Allowed: s_1 deleted, s_2 kept: the first says null, the second s_2. Refused: the first
        says s_2.
HND-R7  The message of a hand-over has its secrets removed, as every item does. Notes of the issue.
        Allowed: "use [redacted]". Refused: the key in the text.
"""

from __future__ import annotations

import json
import os
import shlex
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from vector_trading.services.chat import ChatStore, get_db_path, handover
from vector_trading.services.chat.items import Transcript, session_items

CASES = int(os.environ.get("LOGIC_CASES", "200"))
#: A case that writes a database is slow: a fifth of the cases.
PURE = settings(max_examples=CASES, deadline=None)
STORED = settings(max_examples=max(CASES // 5, 1), deadline=None)

AGENTS = ("scout", "quant")
WORDS = ("check the data", "check", "the data")
ANSWERS = ("done", "all done", "yes", "no", "")
#: How a hand-over went: answered; its turn failed; stopped while it ran (with a chat or not yet);
#: refused; refused behind a pipe that hid the exit code.
OUTCOMES = ("ok", "broke", "cut", "cut-unopened", "refused", "hidden")
OPENED = ("ok", "broke", "cut")
#: What the command of an answered hand-over printed: the answer, a notice before it, or something
#: else, as after ``| grep -c .``.
PRINTED = ("answer", "notice", "other")


def _clock() -> datetime:
    return datetime(2026, 12, 19, 8, 30, tzinfo=UTC)


class Hand(NamedTuple):
    agent: str
    words: str
    held: bool  # whether the command holds the message
    outcome: str
    answer: str
    printed: str


hands = st.builds(
    Hand,
    st.sampled_from(AGENTS),
    st.sampled_from(WORDS),
    st.booleans(),
    st.sampled_from(OUTCOMES),
    st.sampled_from(ANSWERS),
    st.sampled_from(PRINTED),
)


def _output(hand: Hand) -> str:
    if hand.outcome == "ok":
        return {"answer": hand.answer, "notice": f"a notice\n{hand.answer}", "other": ""}[
            hand.printed
        ]
    if hand.outcome == "broke":
        return "Error [HARNESS_FAILED]: it stopped"
    return "Error [BOT_FORBIDDEN]: no" if hand.outcome == "refused" else ""


def _state(hand: Hand) -> str:
    return {"ok": "replied", "broke": "failed", "cut": "sent", "cut-unopened": "sent",
            "refused": "failed", "hidden": "replied"}[hand.outcome]  # fmt: skip


def _turn(
    turn: list[Hand], order: list[int]
) -> tuple[list[handover.HandOver], list[handover.Question]]:
    """The hand-overs of one turn and the chats they opened, in the order ``order``."""
    asked = [
        handover.HandOver(
            str(at), hand.agent, hand.words if hand.held else "", _state(hand), _output(hand)
        )
        for at, hand in enumerate(turn)
    ]
    replies = {"ok": None, "broke": "The reply failed (X).", "cut": None}
    opened = [
        handover.Question(
            f"q{at}",
            f"s_{at:012x}",
            turn[at].agent,
            turn[at].words,
            "t",
            turn[at].answer if turn[at].outcome == "ok" else replies[turn[at].outcome],
        )
        for at in order
        if turn[at].outcome in OPENED
    ]
    return asked, opened


scenarios = st.lists(hands, max_size=5).flatmap(
    lambda turn: st.tuples(st.just(turn), st.permutations(range(len(turn))))
)


def _match(turn: list[Hand], order: list[int]) -> dict[str, str]:
    asked, opened = _turn(turn, order)
    found = handover.match(asked, opened, {question.id: question.content for question in opened})
    return {one: question for one, (question, _) in found.items()}


@PURE
@given(scenarios)
def test_hnd_r2_no_chat_is_given_to_two_hand_overs(case: tuple[list[Hand], list[int]]) -> None:
    given_out = _match(*case)
    assert len(set(given_out.values())) == len(given_out), f"HND-R2: {given_out} for {case}"


@PURE
@given(scenarios)
def test_hnd_r3_a_chat_is_of_the_agent_and_holds_the_words(
    case: tuple[list[Hand], list[int]],
) -> None:
    turn, order = case
    for one, question in _match(turn, order).items():
        hand, other = turn[int(one)], turn[int(question[1:])]
        assert other.agent == hand.agent, f"HND-R3: {hand} got the chat of {other}"
        assert not hand.held or other.words == hand.words, f"HND-R3: {hand} got {other}"


@PURE
@given(scenarios)
def test_hnd_r4_a_hand_over_that_opened_no_chat_gets_none(
    case: tuple[list[Hand], list[int]],
) -> None:
    turn, order = case
    for one in _match(turn, order):
        assert turn[int(one)].outcome in OPENED, f"HND-R4: {turn[int(one)]} in {case}"


@PURE
@given(scenarios)
def test_hnd_r4_every_hand_over_that_opened_a_chat_gets_one_when_none_is_missing(
    case: tuple[list[Hand], list[int]],
) -> None:
    turn, order = case
    if all(hand.outcome in OPENED for hand in turn):
        given_out = _match(turn, order)
        assert len(given_out) == len(turn), f"HND-R4: {given_out} for {case}"


@PURE
@given(scenarios)
def test_hnd_r4_a_refused_or_unstarted_one_takes_no_answered_chat(
    case: tuple[list[Hand], list[int]],
) -> None:
    turn, order = case
    if all(hand.outcome in ("ok", "refused", "cut-unopened") for hand in turn):
        given_out = _match(turn, order)
        answered = {str(at) for at, hand in enumerate(turn) if hand.outcome == "ok"}
        assert set(given_out) == answered, f"HND-R4: {given_out} for {case}"


@PURE
@given(scenarios)
def test_hnd_r2_a_command_that_printed_its_answer_gets_the_chat_of_that_answer(
    case: tuple[list[Hand], list[int]],
) -> None:
    turn, order = case
    given_out = _match(turn, order)
    for at, hand in enumerate(turn):
        alike = [
            other
            for other in turn
            if other.agent == hand.agent and other.outcome == "ok" and other.answer == hand.answer
            and (not hand.held or other.words == hand.words)
        ]  # fmt: skip
        told = hand.outcome == "ok" and hand.printed != "other" and hand.answer and len(alike) == 1
        if told:
            assert given_out.get(str(at)) == f"q{at}", f"HND-R2: {hand} in {case}: {given_out}"


# ----- what a card says: HND-R1 and HND-R7 --------------------------------------------------------

#: Anything a person might write, without what no command line can hold.
messages = st.text(
    st.characters(exclude_characters="\x00", exclude_categories=("Cs",)), min_size=1, max_size=120
).filter(lambda text: text.strip() not in ("", "-"))


def _double_quoted(text: str) -> str:
    for special in ("\\", '"', "$", "`"):
        text = text.replace(special, "\\" + special)
    return f'"{text}"'


def _command(message: str, quoting: str, form: str) -> str:
    quoted = shlex.quote(message) if quoting == "single" else _double_quoted(message)
    send = "vth chat send --bot=scout" if form == "equals" else "vth chat send --bot scout"
    command = f"{send} --new -- new {quoted}"
    if form == "login-shell":
        return f"/bin/bash -lc {shlex.quote(command)}"
    if form == "sh":
        return f"sh -c {shlex.quote(command)} 2>&1 | tail -5"
    if form == "around":
        return f"cd /tmp && VT_X=1 timeout 600 {command} 2>/dev/null; echo done"
    return command


commands = st.tuples(
    messages,
    st.sampled_from(("single", "double")),
    st.sampled_from(("plain", "equals", "login-shell", "sh", "around")),
)


@PURE
@given(commands)
def test_hnd_r1_the_message_is_read_from_its_command(case: tuple[str, str, str]) -> None:
    message, quoting, form = case
    command = _command(message, quoting, form)

    assert handover.read_send(command) == ("scout", message), f"HND-R1: {command!r}"


@PURE
@given(commands, st.sampled_from(("replied", "failed", "sent")))
def test_hnd_r1_a_card_never_says_the_command(case: tuple[str, str, str], end: str) -> None:
    message, quoting, form = case
    command = _command(message, quoting, form)
    transcript = Transcript(home=None, clock=_clock)
    transcript.add({"event": "agent", "key": "a", "name": "scout", "text": command})
    if end != "sent":
        state = "done" if end == "replied" else "failed"
        transcript.add({"event": "agent", "key": "a", "state": state, "output": "x"})

    [item] = transcript.items

    assert item["session_id"] is None
    if "vth chat send" not in message:
        assert "vth chat send" not in item["text"], f"HND-R1: {command!r} shows {item['text']!r}"


@PURE
@given(st.text(max_size=200))
def test_hnd_r1_no_command_stops_the_reader(command: str) -> None:
    for script in (command, f"vth chat send --bot x {command}", f"bash -c {shlex.quote(command)}"):
        send = handover.read_send(script)
        assert send is None or isinstance(send.bot, str)
    deep = "$(" * 5000 + command
    assert handover.read_send(deep) is None or True


#: Made-up keys that the tests look for.
SECRETS = (
    "sk-live-4f9a8b7c6d5e4f3a2b1c",
    "Bearer 9f8e7d6c5b4a39281706f5e4d3c2b1a0",
    "ghp_0123456789abcdefghijABCDEFGHIJ012345",
    "AKIAIOSFODNN7EXAMPLE",
)


@PURE
@given(
    st.sampled_from(SECRETS),
    st.sampled_from(("{}", "use {} now", "OPENAI_API_KEY={}", "line one\nthen {} end")),
    st.booleans(),
)
def test_hnd_r7_no_secret_is_in_a_hand_over(secret: str, sentence: str, held: bool) -> None:
    message = sentence.format(secret)
    command = shlex.join(["vth", "chat", "send", "--bot", "scout", "--new", "--", "new", message])
    shown = [handover.Question("q", "s_0", "scout", message, "t", "done")]
    transcript = Transcript(home=None, clock=_clock, opened=lambda: shown)
    transcript.add(
        {
            "event": "agent",
            "key": "a",
            "name": "scout",
            "text": command if held else "cat x | vth chat send --bot scout --new -- new -",
        }
    )
    streamed = transcript.add({"event": "agent", "key": "a", "state": "done", "output": "done"})

    for item in (streamed, *transcript.items):
        assert item is not None and item["session_id"] == "s_0"
        assert secret not in json.dumps(item), f"HND-R7: {item['text']!r}"


# ----- the chats in the database: HND-R3, HND-R5, HND-R6 ------------------------------------------


class Chats(NamedTuple):
    home: Path
    store: ChatStore
    sender: str
    turn: str

    def open(
        self,
        bot: str,
        words: str,
        answer: str | None = "done",
        sender: tuple[str, str | None, str | None] | None = None,
    ) -> str:
        """A chat of ``bot`` with the question ``words``, as a send of ``sender`` makes it."""
        chat = self.store.create_session("claude", "haiku", bot_id=bot)
        self.store.add_message(chat.id, "user", words, by_agent=sender is not None, sender=sender)
        if answer is not None:
            self.store.add_message(chat.id, "assistant", answer)
        return chat.id

    def sent(self, bot: str, words: str, answer: str | None = "done") -> str:
        return self.open(bot, words, answer, ("father", self.sender, self.turn))

    def transcript(self) -> Transcript:
        return Transcript(
            home=self.home,
            clock=_clock,
            opened=lambda: handover.questions_of(self.store.db_path, self.sender, self.turn),
        )

    def hand(self, transcript: Transcript, key: str, bot: str, words: str) -> None:
        command = shlex.join(["vth", "chat", "send", "--bot", bot, "--new", "--", "new", words])
        transcript.add({"event": "agent", "key": key, "name": bot, "text": command})
        transcript.add({"event": "agent", "key": key, "state": "done", "output": ""})

    def items(self, transcript: Transcript) -> list[dict[str, Any]]:
        transcript.save(self.store.db_path, self.turn)
        return session_items(self.store.db_path, self.sender, home=self.home)


def _chats(folder: str) -> Chats:
    home = Path(folder)
    store = ChatStore(get_db_path(home))
    chat = store.create_session("claude", "haiku", bot_id="father")
    question = store.add_message(chat.id, "user", "ask the team")
    return Chats(home, store, chat.id, question.id)


@pytest.mark.parametrize(
    "opened_by",
    ["a person", "another turn", "another chat", "no turn", "other words", "another agent"],
)
def test_hnd_r3_never_a_chat_that_this_turn_did_not_open(opened_by: str, tmp_path: Path) -> None:
    chats = _chats(str(tmp_path))
    sender = {
        "a person": None,
        "another turn": ("father", chats.sender, "m_other"),
        "another chat": ("father", "s_other", chats.turn),
        "no turn": ("father", chats.sender, None),
        "other words": ("father", chats.sender, chats.turn),
        "another agent": ("father", chats.sender, chats.turn),
    }[opened_by]
    words = "Check the fees" if opened_by == "other words" else "Check it"
    bot = "quant" if opened_by == "another agent" else "scout"
    chats.open(bot, words, sender=sender)  # the newest chat of the agent
    transcript = chats.transcript()
    chats.hand(transcript, "a", "scout", "Check it")

    [item] = chats.items(transcript)

    assert item["session_id"] is None, f"HND-R3: a chat of {opened_by}"


@STORED
@given(
    st.lists(st.sampled_from(WORDS), min_size=1, max_size=4),
    st.data(),
)
def test_hnd_r6_a_deleted_chat_is_not_replaced(words: list[str], data: st.DataObject) -> None:
    with tempfile.TemporaryDirectory() as folder:
        chats = _chats(folder)
        transcript = chats.transcript()
        opened = [chats.sent("scout", text, answer=f"answer {at}") for at, text in enumerate(words)]
        for at, text in enumerate(words):
            chats.hand(transcript, str(at), "scout", text)
        before = [item["session_id"] for item in chats.items(transcript)]
        gone = data.draw(st.sets(st.sampled_from(opened)))
        for chat in gone:
            chats.store.delete_session(chat)

        after = session_items(chats.store.db_path, chats.sender, home=chats.home)

        assert sorted(map(str, before)) == sorted(opened), "HND-R2: one chat each"
        expected = [None if chat in gone else chat for chat in before]
        assert [item["session_id"] for item in after] == expected, "HND-R6"
        assert [item["text"] for item in after] == words


@pytest.mark.parametrize("role", ["user", "assistant"])
@pytest.mark.parametrize("by_agent", [None, False, True])
@pytest.mark.parametrize("stored", ["no ids", "a chat", "a deleted chat", "no chat"])
def test_hnd_r5_who_sent_a_question(
    role: str, by_agent: bool | None, stored: str, tmp_path: Path
) -> None:
    chats = _chats(str(tmp_path))
    sender: tuple[str, str | None, str | None] | None = {
        "no ids": None,
        "a chat": ("father", chats.sender, chats.turn),
        "a deleted chat": ("father", "s_gone", None),
        "no chat": ("father", None, None),
    }[stored]
    chat = chats.store.create_session("claude", "haiku", bot_id="scout")
    message = chats.store.add_message(chat.id, role, "x", by_agent=by_agent, sender=sender)

    found = handover.senders(chats.store.db_path, chat.id)[message.id]

    expected = None
    if role == "user" and by_agent:
        expected = {
            "bot_id": None if stored == "no ids" else "father",
            "session_id": chats.sender if stored == "a chat" else None,
        }
    assert found == expected, f"HND-R5: {role}, by_agent {by_agent}, {stored}"


def test_hnd_r5_a_person_and_an_agent_send_from_the_environment(tmp_path: Path) -> None:
    chats = _chats(str(tmp_path))
    now = datetime(2026, 12, 19, 8, 30, tzinfo=UTC)

    assert handover.sent_from(chats.store.db_path, {}, now) is None, "HND-R5: a person"
    assert handover.sent_from(chats.store.db_path, {"VT_BOT_ID": "father"}, now) == (
        "father",
        None,
        None,
    )
    env = {"VT_BOT_ID": "father", "VT_CHAT_SESSION": chats.sender}
    assert handover.sent_from(chats.store.db_path, env, now) == ("father", chats.sender, None)
