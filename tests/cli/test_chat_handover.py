"""A hand-over between agents: the message, its sender and the chat it opened (Spec 31 section 6.4).

The made-up harness runs the real ``vth chat send`` for each hand-over its prompt names, and says so
in ``agent`` events that hold the shell command, as the harness plugins do.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from tests.cli.test_harness_program_caller import seed_harness
from tests.python.fake_harness_plugin import made_harnesses
from vector_trading.services.bots.departments import Departments
from vector_trading.services.bots.paths import bots_root
from vector_trading.services.bots.store import BotStore

__all__ = ["made_harnesses"]
pytestmark = [
    pytest.mark.usefixtures("made_harnesses"),
    pytest.mark.skipif(sys.platform == "win32", reason="the made-up harness is a script"),
]

#: A made claude. A prompt ``HAND <json>`` makes it hand each task to its agent with the real
#: ``vth chat send``; any other prompt it answers with ``echo: <prompt>``.
PROGRAM = """#!{python}
import json
import shlex
import subprocess
import sys

args = sys.argv[1:]
if "--version" in args:
    print("9.9.9 (made)")
    raise SystemExit(0)
prompt = args[args.index("-p") + 1]


def say(record):
    print(json.dumps(record), flush=True)


say({{"type": "system", "session_id": "c-1"}})
answer = "echo: " + prompt
if prompt.startswith("HAND "):
    for number, hand in enumerate(json.loads(prompt[len("HAND ") :])):
        bot, message, how = hand["bot"], hand["message"], hand.get("how", "argument")
        send = ["chat", "send", "--bot", bot, "--new", "--", "new"]
        fed = None
        if how == "argument":
            words = [*send, message]
            command = shlex.join(["vth", *words])
        elif how == "stdin":
            words = [*send, "-"]
            command = "cat task.txt | " + shlex.join(["vth", *words])
            fed = message
        else:  # a variable
            words = [*send, message]
            command = shlex.join(["vth", *send]) + ' "$TASK"'
        key = f"a{{number}}"
        say({{"type": "agent", "key": key, "name": bot, "text": command}})
        done = subprocess.run(
            [sys.executable, "-m", "vector_trading.cli.main", *words],
            input=fed,
            stdin=None if fed is not None else subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        state = "done" if done.returncode == 0 else "failed"
        say({{"type": "agent", "key": key, "state": state, "output": done.stdout + done.stderr}})
    answer = "handed over"
say({{"type": "text", "text": answer}})
say({{"type": "result", "result": answer, "session_id": "c-1"}})
"""


class Org(NamedTuple):
    home: Path
    store: BotStore


def _clock() -> datetime:
    return datetime(2026, 12, 19, 8, 30, tzinfo=UTC)


@pytest.fixture
def org(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Org:
    """A home with the chief of staff and a department: its head ``lead``, members ``scout`` and
    ``quant``, and ``loner`` outside it."""
    for name in ("VT_HOME", "VT_BOT_ID", "VT_BOT_DIR", "VT_BOT_ORIGIN", "VT_CHAT_SESSION"):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    home.mkdir()
    program = tmp_path / "made_claude.py"
    program.write_text(PROGRAM.format(python=sys.executable), encoding="utf-8")
    program.chmod(program.stat().st_mode | stat.S_IEXEC)
    seed_harness(home, "claude", program, model="haiku", enabled=True)
    departments = Departments(bots_root(home), _clock)
    store = BotStore(home, _clock, departments=departments)
    store.ensure_father()
    departments.create("research")
    for bot in ("lead", "scout", "quant"):
        store.create(bot, name=bot.title(), department="research")
    store.create("loner", name="Loner")
    departments.edit("research", head="lead")
    return Org(home, store)


def vth(org: Org, *args: str, stdin: str = "") -> dict[str, Any]:
    """Run ``vth`` as a real process, as a person does, and return the data of its JSON answer."""
    argv = list(args)
    at = argv.index("--") if "--" in argv else len(argv)
    argv[at:at] = ["--json", "--home", str(org.home)]
    done = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *argv],
        env=dict(os.environ),
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )
    envelope = json.loads(done.stdout)
    assert envelope["ok"] is True, (done.stdout, done.stderr)
    data: dict[str, Any] = envelope["data"]
    return data


def hand(org: Org, sender: str, *hands: dict[str, str]) -> str:
    """A person asks ``sender`` to hand the tasks over; the sender's chat."""
    prompt = "HAND " + json.dumps(list(hands))
    sent = vth(org, "chat", "send", "--bot", sender, "--new", "--", "new", prompt)
    return str(sent["session"]["id"])


def shown(org: Org, chat: str) -> dict[str, Any]:
    return vth(org, "chat", "sessions", "show", chat)


def chats_of(org: Org, bot: str) -> list[str]:
    """The chats of ``bot``, the first made first."""
    listed = vth(org, "chat", "sessions", "list", "--bot", bot)["items"]
    return [item["id"] for item in sorted(listed, key=lambda item: item["created_at"])]


def agent_items(found: dict[str, Any]) -> list[dict[str, Any]]:
    return [item for item in found["items"] if item["kind"] == "agent"]


def test_the_text_of_a_hand_over_is_the_message(org: Org) -> None:
    chat = hand(org, "father", {"bot": "scout", "message": "Check the exposure\nof the book"})
    [item] = agent_items(shown(org, chat))
    assert item["text"] == "Check the exposure\nof the book"


def test_the_receiving_chat_names_its_sender(org: Org) -> None:
    chat = hand(org, "father", {"bot": "scout", "message": "Check the exposure"})
    [received] = chats_of(org, "scout")
    question = shown(org, received)["messages"][0]
    assert question["from_agent"] == {"bot_id": "father", "session_id": chat}


@pytest.mark.parametrize(("sender", "receiver"), [("father", "scout"), ("lead", "quant")])
def test_both_chats_of_a_hand_over_give_the_message_the_sender_and_the_chat(
    org: Org, sender: str, receiver: str
) -> None:
    chat = hand(org, sender, {"bot": receiver, "message": "Check the exposure"})
    [received] = chats_of(org, receiver)

    asked = shown(org, chat)
    [item] = agent_items(asked)
    assert (item["name"], item["text"], item["state"]) == (
        receiver,
        "Check the exposure",
        "replied",
    )
    assert item["session_id"] == received
    assert [message["from_agent"] for message in asked["messages"]] == [None, None]

    answered = shown(org, received)
    question, answer = answered["messages"]
    assert question["content"] == "Check the exposure"
    assert question["from_agent"] == {"bot_id": sender, "session_id": chat}
    assert answer["from_agent"] is None
    assert item["reply"] == "echo: Check the exposure"


def test_a_send_by_a_person_has_no_sender(org: Org) -> None:
    chat = hand(org, "father")
    sent = vth(org, "chat", "send", chat, "a second question")
    assert sent["session"]["id"] == chat
    assert [message["from_agent"] for message in shown(org, chat)["messages"]] == [None] * 4


def test_two_hand_overs_with_the_same_words_each_open_their_own_chat(org: Org) -> None:
    task = {"bot": "scout", "message": "Check the exposure"}
    chat = hand(org, "father", task, task)
    first, second = chats_of(org, "scout")

    items = agent_items(shown(org, chat))

    assert [item["session_id"] for item in items] == [first, second]
    assert [item["text"] for item in items] == ["Check the exposure"] * 2


def test_a_refused_hand_over_has_no_chat_and_keeps_its_message(org: Org) -> None:
    chat = hand(
        org,
        "lead",
        {"bot": "loner", "message": "Check the exposure"},  # outside the department
        {"bot": "scout", "message": "Check the exposure"},
    )
    [received] = chats_of(org, "scout")

    refused, sent = agent_items(shown(org, chat))

    assert (refused["state"], refused["session_id"]) == ("failed", None)
    assert refused["text"] == "Check the exposure"
    assert (sent["state"], sent["session_id"]) == ("replied", received)


@pytest.mark.parametrize("how", ["stdin", "variable"])
def test_a_message_the_command_does_not_hold_is_the_stored_question(org: Org, how: str) -> None:
    chat = hand(org, "father", {"bot": "scout", "message": "Check the exposure", "how": how})
    [received] = chats_of(org, "scout")

    [item] = agent_items(shown(org, chat))

    assert (item["text"], item["session_id"]) == ("Check the exposure", received)


def test_a_deleted_chat_leaves_the_hand_over_without_a_chat(org: Org) -> None:
    task = {"bot": "scout", "message": "Check the exposure"}
    chat = hand(org, "father", task, {**task, "how": "stdin"})
    first, second = chats_of(org, "scout")
    vth(org, "chat", "sessions", "delete", first)

    items = agent_items(shown(org, chat))

    assert [item["session_id"] for item in items] == [None, second]
    assert [item["text"] for item in items] == ["Check the exposure"] * 2


def test_a_deleted_sender_chat_leaves_no_way_back(org: Org) -> None:
    chat = hand(org, "father", {"bot": "scout", "message": "Check the exposure"})
    [received] = chats_of(org, "scout")
    vth(org, "chat", "sessions", "delete", chat)

    question = shown(org, received)["messages"][0]

    assert question["from_agent"] == {"bot_id": "father", "session_id": None}


def test_a_secret_in_the_message_is_removed_from_the_hand_over(org: Org) -> None:
    secret = "sk-live-4f9a8b7c6d5e4f3a2b1c"  # noqa: S105 (a made-up key the test looks for)
    chat = hand(org, "father", {"bot": "scout", "message": f"Use the key {secret} for the run"})
    stdin_chat = hand(
        org, "father", {"bot": "scout", "message": f"OPENAI_API_KEY={secret}", "how": "stdin"}
    )

    for sender in (chat, stdin_chat):
        [item] = agent_items(shown(org, sender))
        assert secret not in json.dumps(item)
        assert item["session_id"] is not None


def test_a_scheduled_run_has_no_sender(org: Org) -> None:
    vth(org, "bots", "schedules", "add", "scout", "daily", "-", "--every", "1d", stdin="Report")
    ran = vth(org, "bots", "schedules", "run", "scout", "daily")
    assert ran["status"] == "ok", ran

    [scheduled] = chats_of(org, "scout")

    assert [message["from_agent"] for message in shown(org, scheduled)["messages"]] == [None, None]
