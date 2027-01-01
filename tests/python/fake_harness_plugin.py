"""Made-up harness packages under the nine names that the tests use (Spec 29 section 10).

The core has no harness, so a test that sends a turn installs one of these. Each is a real package
in a folder on ``sys.path``: found by its entry point, read and checked as a real one. None is the
plugin of its name: all nine speak one made-up form, and their programs are scripts of the tests.

The program is started as ``<program> -p <message> [--model M] [--effort E] [--resume ID]
[--add-dir FOLDER] <extra arguments>`` and prints one JSON record a line:

- ``{"type": "system", "session_id": ID}``; any record may name the conversation;
- ``{"type": "text", "text": ...}``: a piece of the answer;
- ``{"type": "thinking" | "tool" | "agent" | "notice" | "connection", ...}``: the event of that
  name, with its fields;
- ``{"type": "result", "result": ..., "is_error": bool, "usage": {...}}``: the end.

What a declaration holds is what the core must do something with: an instruction file, a settings
variable, a sign-in command, a sentence, a live list of models, files, an own provider.

``made_harnesses`` is the fixture: all nine installed, for this process and for every program that it
starts, and a ``PATH`` on which no real chat program is.
"""

from __future__ import annotations

import importlib
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Final

import pytest

from tests.python.test_exec_plugins_namespace import Site
from vector_trading.services import plugin_starter
from vector_trading.services.chat import harness_registry

__all__ = [
    "DECLARED",
    "NAMES",
    "PLUGINS",
    "install",
    "made_harnesses",
    "own_path",
    "python_path",
    "removed",
    "source_of",
]

#: name -> its plugin, in the order of the list of the core.
PLUGINS: Final = {
    name: row.plugin
    for row in plugin_starter.rows()
    if row.kind == "harness"
    for name in row.provides
}
NAMES: Final = tuple(PLUGINS)

_SOURCE: Final = '''\
"""A made-up harness of the tests."""

import json

from vector_trading.services.chat.harness_contract import (
    Agent, Answer, ChatHarness, Connection, Conversation, Failure, Model, Notice, Start, Text,
    Thinking, Tool, word_of)

EFFORTS = ("low", "medium", "high", "xhigh", "max")
EARLY = @EARLY@


def of_this_turn(total, turn):
    """The tokens of one turn of a program that counts those of its whole conversation."""
    if not turn.conversation_id:
        return total
    before = turn.thread_usage
    if not before or any(total[key] < before.get(key, 0) for key in total):
        return None
    return {key: total[key] - before.get(key, 0) for key in total}


class Lines:
    def __init__(self, turn):
        self.turn = turn
        self.id = self.result = self.error = self.usage = self.total = None

    def line(self, text):
        try:
            said = json.loads(text)
        except (ValueError, RecursionError):
            return
        if not isinstance(said, dict):
            return
        if isinstance(said.get("session_id"), str):
            self.id = said["session_id"]
            if EARLY:
                yield Conversation(self.id)
        kind, key = said.get("type"), said.get("key", "k")
        if kind == "text":
            yield Text(said["text"])
        elif kind == "thinking":
            yield Thinking(said["text"], said.get("key"))
        elif kind == "tool":
            yield Tool(key, said.get("name"), said.get("input"), said.get("state"),
                       said.get("output"))
        elif kind == "agent":
            yield Agent(key, said.get("name"), said.get("text"), said.get("state"),
                        said.get("output"))
        elif kind == "notice":
            yield Notice(said["message"], said.get("key"))
        elif kind == "connection":
            yield Connection(said["reached"], said.get("reason", ""))
        elif kind == "error":
            self.error = Failure(said.get("kind", "failed"), said.get("message", ""),
                                 said.get("sentence"))
        elif kind == "result":
            self.usage, self.total = said.get("usage"), said.get("thread_usage")
            if self.total:
                self.usage = of_this_turn(self.total, self.turn)
            if said.get("is_error"):
                self.error = Failure("error", str(said.get("result", "")))
            else:
                self.result = said.get("result")

    def end(self, code, errors):
        if code != 0:
            return Failure("exit", errors or (self.error.detail if self.error else ""))
        if self.error is not None:
            return self.error
        return Answer(self.result, self.usage, thread_usage=self.total,
                      conversation=None if EARLY else self.id)


class Made(ChatHarness):
    name = "@NAME@"
    programs = ("@NAME@",)
    efforts = EFFORTS
@DECLARED@
    def start(self, turn):
        words, environment = ["-p", word_of(turn.message)], {}
        if turn.provider is not None:
            environment["MADE_CONFIG"] = json.dumps(
                {"url": turn.provider.base_url, "key": turn.provider.key_variable})
        if turn.model:
            words += ["--model", turn.model]
        if turn.effort:
            words += ["--effort", turn.effort]
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        for folder in sorted({file.rpartition("/")[0] for file in turn.files}):
            words += ["--add-dir", folder]
        return Start([*words, *turn.extra_words], environment)

    def reader(self, turn):
        return Lines(turn)

    def parse_models(self, output):
        return [Model(line.split()[0], " ".join(line.split()[1:]))
                for line in output.splitlines() if line.strip()]
'''

_FIXED = """\
    default_model = "haiku"
    models = tuple(Model(name, efforts=EFFORTS, context_window=200000)
                   for name in ("fable", "opus", "sonnet", "haiku"))
"""
_LISTS = '    models_words = ("models",)\n    lists_efforts = False\n'
_LIVE = f"{_LISTS}    live_default = True\n"
#: name -> what its class declares beside its name.
DECLARED: Final[dict[str, str]] = {
    "claude": f"""\
    display_name = "Claude Code"
    instruction_file = "CLAUDE.md"
    home_variable = "CLAUDE_CONFIG_DIR"
    accepts_files = True
{_FIXED}""",
    "codex": f"""\
    display_name = "Codex"
    home_variable = "CODEX_HOME"
    accepts_files = True
    login_hint = "codex login"
    default_model = "made-codex"
{_LISTS}""",
    "agy": f"""\
    display_name = "Antigravity"
    default_model = "gemini-4-hydrogen-low"
{_LIVE}""",
    "devin": f"""\
    display_name = "Devin"
    login_hint = "devin auth login"
    sentences = ("Devin CLI exited with code {{code}}",
                 "Devin is not logged in. Run 'devin auth login' to authenticate.")
    sign_in_sentences = sentences[1:]
{_LISTS}""",
    "grok": f"""\
    display_name = "Grok Build"
    login_hint = "grok login --device-code"
{_LISTS}""",
    "omp": f"""\
    display_name = "oh-my-pi"
{_LISTS}""",
    "opencode": f"""\
    display_name = "OpenCode"
    accepts_provider = True
    environment = ("MADE_CONFIG",)
    default_model = "opencode/big-pickle"
{_LIVE}""",
    "pi": f"""\
    display_name = "Pi"
{_LISTS}""",
    "qwen": """\
    display_name = "Qwen Code"
    instruction_file = "QWEN.md"
    default_model = "coder-model"
    models = (Model("coder-model"),)
""",
}
#: The ones that tell their conversation while the turn runs, so a turn that fails keeps it.
EARLY: Final = frozenset({"codex", "omp", "qwen"})


def source_of(name: str) -> str:
    """The module of the made-up harness ``name``."""
    made = _SOURCE.replace("@DECLARED@", DECLARED[name]).replace("@NAME@", name)
    return made.replace("@EARLY@", str(name in EARLY))


def install(folder: Path, *names: str, package: str | None = None) -> Path:
    """Install the harnesses ``names`` in ``folder``, each as the package of its row, or as
    ``package``."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        dist = package or PLUGINS[name].replace("/", ".")
        owner, _, slug = dist.partition(".")
        module = f"vth.community_{owner}.{slug.replace('-', '_')}"
        Site(folder).install(
            dist,
            {f"{module.replace('.', '/')}/__init__.py": source_of(name)},
            f"[{harness_registry.GROUP}]\n{name} = {module}:Made\n",
        )
    harness_registry.forget()
    return folder


def removed(folder: Path, name: str) -> None:
    """Take the package of ``name`` away again, as ``vth plugins remove`` does."""
    dist = PLUGINS[name].replace("/", ".")
    for path in (folder / f"{dist}-1.0.0.dist-info").iterdir():
        path.unlink()
    (folder / f"{dist}-1.0.0.dist-info").rmdir()
    importlib.invalidate_caches()
    harness_registry.forget()


def python_path(*folders: object) -> str:
    """``PYTHONPATH`` for a program that a test starts: ``folders``, then what ``made_harnesses``
    set."""
    return os.pathsep.join(map(str, filter(None, (*folders, os.environ.get("PYTHONPATH")))))


def own_path(path: str) -> str:
    """``path`` without the folders that hold a chat program: no test starts a real one."""
    programs = [name + end for name in NAMES for end in ("", ".exe", ".cmd")]
    kept = [
        folder
        for folder in path.split(os.pathsep)
        if folder and not any((Path(folder) / program).exists() for program in programs)
    ]
    return os.pathsep.join(kept)


#: The folder with all nine packages, made once in a run of the tests.
_SITE: list[Path] = []


@pytest.fixture
def made_harnesses(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    """All nine are installed, here and in every program that the test starts."""
    if not _SITE:
        _SITE.append(install(tmp_path_factory.mktemp("harnesses"), *NAMES))
    harness_site = _SITE[0]
    given = os.environ.get("PYTHONPATH")
    monkeypatch.syspath_prepend(str(harness_site))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (str(harness_site), given))))
    monkeypatch.setenv("PATH", own_path(os.environ.get("PATH", os.defpath)))
    harness_registry.forget()
    yield harness_site
    for name in [name for name in sys.modules if name.partition(".")[0] == "vth"]:
        del sys.modules[name]
    importlib.invalidate_caches()
    harness_registry.forget()
