"""The made-up chat harnesses of the end-to-end checks (``web_e2e.py``, ``mobile_e2e.py``).

The core has no chat harness (Spec 29 section 10), and an end-to-end check may start no real one. So
each check installs the packages of this module: under the package names of the real plugins, because
only the plugin of a name may serve it, and for a program that is a script of the check. That script
is started as ``<program> -p <message>`` and prints one JSON record a line: ``{"session_id": ID}``,
``{"text": ...}``, ``{"thinking": ...}``, ``{"tool": {"key", "name", "input", "state", "output"}}``
and at the end ``{"result": ..., "usage": {...}}``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Final

from vector_trading.services import plugin_starter
from vector_trading.services.chat import harness_registry

__all__ = ["NAMES", "python_path", "use_harnesses"]

#: The ones a check installs: one that answers, and two that the check turns off.
NAMES: Final = ("claude", "codex", "devin")
#: The folders that ``use_harnesses`` filled.
_SITES: Final[list[str]] = []

SOURCE: Final = '''"""A made-up harness of the end-to-end checks."""

import json

from vector_trading.services.chat.harness_contract import (
    Answer, ChatHarness, Failure, Model, Start, Text, Thinking, Tool, word_of)

EFFORTS = ("low", "medium", "high", "xhigh", "max")


class Lines:
    conversation = result = usage = None

    def line(self, text):
        said = json.loads(text)
        self.conversation = said.get("session_id", self.conversation)
        if "thinking" in said:
            yield Thinking(said["thinking"])
        if "tool" in said:
            tool = said["tool"]
            yield Tool(tool["key"], tool.get("name"), tool.get("input"), tool.get("state"),
                       tool.get("output"))
        if "text" in said:
            yield Text(said["text"])
        if "result" in said:
            self.result, self.usage = said["result"], said.get("usage")

    def end(self, code, errors):
        if code != 0 or self.result is None:
            return Failure("exit", errors)
        return Answer(self.result, self.usage, conversation=self.conversation)


class Claude(ChatHarness):
    name = "claude"
    display_name = "Claude Code"
    programs = ("claude",)
    instruction_file = "CLAUDE.md"
    accepts_files = True
    efforts = EFFORTS
    default_model = "haiku"
    models = tuple(
        Model(name, efforts=EFFORTS, context_window=200000)
        for name in ("fable", "opus", "sonnet", "haiku"))

    def start(self, turn):
        words = ["-p", word_of(turn.message)]
        if turn.model:
            words += ["--model", turn.model]
        if turn.effort:
            words += ["--effort", turn.effort]
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        return Start([*words, *turn.extra_words])

    def reader(self, turn):
        return Lines()


class Codex(Claude):
    name = "codex"
    display_name = "Codex"
    programs = ("codex",)
    instruction_file = "AGENTS.md"
    default_model = "made-codex"
    models = (Model("made-codex", efforts=EFFORTS),)


class Devin(Codex):
    name = "devin"
    display_name = "Devin"
    programs = ("devin",)
    efforts = ()
    default_model = "made-devin"
    models = (Model("made-devin"),)
'''


def _install(site: Path) -> None:
    packages = {
        name: row.plugin
        for row in plugin_starter.rows()
        if row.kind == "harness"
        for name in row.provides
    }
    site.mkdir(exist_ok=True)
    (site / "e2e_harnesses.py").write_text(SOURCE, encoding="utf-8")
    for name in NAMES:
        package = packages[name].replace("/", ".")
        info = site / f"{package.replace('-', '_').replace('.', '_')}-0.0.0.dist-info"
        info.mkdir()
        metadata = f"Metadata-Version: 2.1\nName: {package}\nVersion: 0.0.0\n"
        (info / "METADATA").write_text(metadata, encoding="utf-8")
        (info / "entry_points.txt").write_text(
            f"[{harness_registry.GROUP}]\n{name} = e2e_harnesses:{name.capitalize()}\n",
            encoding="utf-8",
        )


def use_harnesses(site: Path) -> None:
    """Install them in ``site``, for this process and for every one that gets ``python_path``."""
    _install(site)
    sys.path.insert(0, str(site))
    _SITES.append(str(site))
    harness_registry.forget()


def python_path(*folders: Path) -> str:
    """``PYTHONPATH`` of a process that the check starts: ``folders`` and the harnesses."""
    return os.pathsep.join([*_SITES, *map(str, folders)])
