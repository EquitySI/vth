"""A made program that hands tasks to agents, and a small made ``claude`` harness around it.

Nothing here imports pytest or a module that does: the browser test (``web/e2e/chat.spec.ts``)
starts its server where the package is installed without its development extras. The CLI test,
``tests/cli/test_chat_handover.py``, runs the same program under the made harnesses of the tests.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Final

from vector_trading.services import plugin_starter
from vector_trading.services.chat import harness_registry

__all__ = ["PROGRAM", "install"]

#: A made claude. A prompt ``HAND <json>`` makes it hand each task to its agent with the real
#: ``vth chat send``; any other prompt it answers with ``echo: <prompt>``.
PROGRAM: Final = """#!{python}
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

#: The least that reads those records: the ``agent`` steps, the text and the result.
_HARNESS: Final = '''\
"""A made claude of the browser test."""

import json

from vector_trading.services.chat.harness_contract import (
    Agent, Answer, ChatHarness, Failure, Model, Start, Text, word_of)


class Lines:
    def __init__(self):
        self.conversation = self.result = None

    def line(self, text):
        said = json.loads(text)
        self.conversation = said.get("session_id", self.conversation)
        if said["type"] == "agent":
            yield Agent(said["key"], said.get("name"), said.get("text"), said.get("state"),
                        said.get("output"))
        elif said["type"] == "text":
            yield Text(said["text"])
        elif said["type"] == "result":
            self.result = said["result"]

    def end(self, code, errors):
        if code:
            return Failure("exit", errors)
        return Answer(self.result, conversation=self.conversation)


class Made(ChatHarness):
    name = "claude"
    display_name = "Claude Code"
    programs = ("claude",)
    default_model = "haiku"
    models = (Model("haiku"),)

    def start(self, turn):
        return Start(["-p", word_of(turn.message)], {})

    def reader(self, turn):
        return Lines()
'''


def install(site: Path) -> None:
    """Put the made harness in ``site`` as pip would leave the plugin that serves ``claude``."""
    row = next(r for r in plugin_starter.rows() if r.kind == "harness" and "claude" in r.provides)
    package = row.plugin.replace("/", ".")
    owner, _, slug = package.partition(".")
    module = f"vth.community_{owner}.{slug.replace('-', '_')}"
    code = site / module.replace(".", "/") / "__init__.py"
    info = site / f"{package}-1.0.0.dist-info"
    code.parent.mkdir(parents=True)
    info.mkdir()
    code.write_text(_HARNESS, encoding="utf-8")
    metadata = f"Metadata-Version: 2.1\nName: {package}\nVersion: 1.0.0\n"
    (info / "METADATA").write_text(metadata, encoding="utf-8")
    entry = f"[{harness_registry.GROUP}]\nclaude = {module}:Made\n"
    (info / "entry_points.txt").write_text(entry, encoding="utf-8")
    importlib.invalidate_caches()
