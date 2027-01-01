"""Makes the old home of ``tests/python/test_harness_old_home.py``, with the ``vth`` of that time.

Run it with a vth that still has the nine drivers (commit da7671c9, before FINAL-7607), in an
environment of its own::

    python tests/fixtures/harness_old_home/make.py <vth of that version> <new folder>

Everything in ``<new folder>/home`` is written by that ``vth``, command by command. Two things are
not: the nine programs (small scripts that print what each program prints for one short answer;
none is a real one) and the line ``default_harness`` of ``harnesses.json``, for which that ``vth``
has no command and which a person writes by hand. The commands that only a person may type run in a
terminal of their own (``pty.fork``). All names, texts and keys are made up.

``home.json`` beside this file is that home as text: every file, the chats as rows. ``--pack``
writes it.
"""

from __future__ import annotations

import base64
import json
import os
import pty
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
NAMES = ("agy", "claude", "codex", "devin", "grok", "omp", "opencode", "pi", "qwen")
SAVED_DEFAULT = "codex"
#: The key of the custom provider. It is no key of any service.
KEY = "made-up-provider-key-0123456789"
OK = "Made-up answer"
#: What each program prints for one answer, in its own form.
SAID: dict[str, list[dict[str, Any]]] = {
    "agy": [
        {"event": "result", "result": {"conversation_id": "conv-agy", "response": OK}},
    ],
    "claude": [
        {"type": "system", "subtype": "init", "session_id": "conv-claude"},
        {"type": "result", "subtype": "success", "result": OK, "session_id": "conv-claude"},
    ],
    "codex": [
        {"type": "thread.started", "thread_id": "conv-codex"},
        {"type": "item.completed", "item": {"id": "i1", "type": "agent_message", "text": OK}},
        {"type": "turn.completed", "usage": {"input_tokens": 12, "output_tokens": 3}},
    ],
    "devin": [{"session_id": "conv-devin", "text": OK}],
    "grok": [{"type": "text", "data": OK}, {"type": "end", "sessionId": "conv-grok"}],
    "omp": [
        {"type": "session", "version": 3, "id": "conv-omp"},
        {"type": "message_end", "message": {
            "role": "assistant", "content": [{"type": "text", "text": OK}], "stopReason": "stop"}},
    ],
    "opencode": [
        {"type": "text", "sessionID": "conv-opencode", "part": {"id": "p-1", "text": OK}},
    ],
    "pi": [
        {"type": "session", "version": 3, "id": "conv-pi"},
        {"type": "message_end", "message": {
            "role": "assistant", "content": [{"type": "text", "text": OK}], "stopReason": "stop"}},
    ],
    "qwen": [
        {"type": "system", "subtype": "init", "session_id": "conv-qwen"},
        {"type": "result", "session_id": "conv-qwen", "result": OK},
    ],
}  # fmt: skip
#: The words that ask a program for its models, and the model each chat runs on.
MODELS = {"agy": "gemini-4-hydrogen-low", "opencode": "opencode/big-pickle"}


def _program(folder: Path, name: str) -> None:
    lines = "".join(json.dumps(line) + "\n" for line in SAID[name])
    path = folder / name
    path.write_text(
        f"#!{sys.executable} -IS\nimport sys\n"
        "if '--version' in sys.argv: print('1.0.0'); sys.exit(0)\n"
        f"if sys.argv[1:] == ['models']: print({MODELS.get(name, 'm-1')!r}); sys.exit(0)\n"
        f"sys.stdout.write({lines!r})\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


class Maker:
    def __init__(self, vth: str, root: Path) -> None:
        self.vth, self.home = vth, root / "home"
        programs, user = root / "programs", root / "user"
        for folder in (self.home, programs, user):
            folder.mkdir(parents=True)
        for name in NAMES:
            _program(programs, name)
        self.env = {
            "PATH": f"{programs}:/usr/bin:/bin",
            "HOME": str(user),
            "VT_HOME": str(self.home),
            "LC_ALL": "C.UTF-8",
            "TERM": "dumb",
        }

    def run(self, *words: str, stdin: str = "") -> dict[str, Any]:
        out = subprocess.run(
            [self.vth, *words], env=self.env, input=stdin, capture_output=True, text=True,
            check=False,
        )  # fmt: skip
        if out.returncode != 0:
            raise SystemExit(f"vth {' '.join(words)}: {out.stdout}{out.stderr}")
        found: dict[str, Any] = json.loads(out.stdout) if "--json" in words else {}
        return found

    def typed(self, *words: str, answer: str = "") -> None:
        """A command that a person types on a terminal."""
        pid, terminal = pty.fork()
        if pid == 0:
            os.execve(self.vth, [self.vth, *words], self.env)  # noqa: S606
        shown = b""
        while True:
            try:
                shown += (piece := os.read(terminal, 65536))
            except OSError:
                break
            if not piece:
                break
            if answer and shown.endswith(b": "):  # what is typed before it asks is thrown away
                os.write(terminal, answer.encode() + b"\n")
                answer = ""
        if os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) != 0:
            raise SystemExit(f"vth {' '.join(words)}: {shown.decode()}")


def make(vth: str, root: Path) -> None:
    it = Maker(vth, root)
    for name in NAMES:
        bot = f"bot-{name}"
        it.run("bots", "create", bot, "--name", f"Bot {name}", "--harness", name, "--json")
        # A chat of the person, a chat of the bot, and a second turn in the first one.
        ask = ("chat", "send", "--json", "--new")
        said = it.run(*ask, "--harness", name, "--", "new", f"Made-up question for {name}")
        session = said["data"]["session"]["id"]
        it.run(*ask, "--bot", bot, "--", "new", f"Made-up task of {name}")
        it.run("chat", "send", "--json", "--", session, "And one more")
        # One schedule that names no harness, so it takes the bot's, and one that names it.
        when = ("--every", "1h", "--json")
        add = ("bots", "schedules", "add", bot)
        it.run(*add, "hourly", "-", *when, stdin="Made-up hourly task")
        it.run(*add, "named", "-", "--harness", name, *when, stdin="Made-up named task")
        it.run("chat", "harnesses", "set", name, "--model", MODELS.get(name, "m-1"), "--json")
    it.run("chat", "harnesses", "set", "claude", "--effort", "high", "--json")
    it.run("chat", "harnesses", "set", "grok", "--disable", "--json")
    it.typed("chat", "harnesses", "set", "codex", "--harness-home", "/opt/made-up/codex")
    it.typed("chat", "harnesses", "set", "qwen", "--arg", "--made-up-flag")
    it.typed("chat", "harnesses", "set", "devin", "--path", "/opt/made-up/bin/devin")
    it.typed("bots", "secrets", "set", "father", "OLLAMA_API_KEY", answer=KEY)
    it.typed(
        "chat", "harnesses", "set", "opencode", "--provider-name", "ollama", "--provider-url",
        "https://llm.example.com/v1", "--provider-key-secret", "OLLAMA_API_KEY",
    )  # fmt: skip
    it.run("doctor")
    file = it.home / "chat" / "harnesses.json"
    settings = json.loads(file.read_text(encoding="utf-8"))
    settings["default_harness"] = SAVED_DEFAULT
    file.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def _statements(conn: sqlite3.Connection) -> list[str]:
    """What makes the database again. A search index is its own statement and its rows: sqlite makes
    the tables behind it."""
    made = {
        name: sql
        for name, sql in conn.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'")
        if sql.startswith("CREATE VIRTUAL TABLE")
    }
    found = []
    for line in conn.iterdump():
        if line.startswith("INSERT INTO sqlite_master"):
            found += [f"{sql};" for name, sql in made.items() if f"'{name}'" in line]
        elif not line.startswith("PRAGMA writable_schema") and not any(
            line.startswith((f"CREATE TABLE '{name}_", f'INSERT INTO "{name}_')) for name in made
        ):
            found.append(line)
    return found


def pack(home: Path) -> dict[str, Any]:
    """The home as text: a file as its text, or in base64, and a database as its statements."""
    files: dict[str, Any] = {}
    for path in sorted(p for p in home.rglob("*") if p.is_file()):
        name = path.relative_to(home).as_posix()
        mode = stat.S_IMODE(path.stat().st_mode)
        if path.suffix == ".sqlite3" or path.suffix == ".sqlite":
            with closing(sqlite3.connect(path)) as conn:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                files[name] = {"mode": mode, "version": version, "sql": _statements(conn)}
            continue
        if path.name.endswith(("-wal", "-shm")):
            continue
        held = path.read_bytes()
        try:
            files[name] = {"mode": mode, "text": held.decode("utf-8")}
        except UnicodeDecodeError:
            files[name] = {"mode": mode, "base64": base64.b64encode(held).decode("ascii")}
    return {"schema": "vt.test.old_home.v1", "vth": "da7671c9", "files": files}


if __name__ == "__main__":
    if sys.argv[1] == "--pack":
        document = pack(Path(sys.argv[2]) / "home")
        (HERE / "home.json").write_text(
            json.dumps(document, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    else:
        make(str(Path(sys.argv[1]).absolute()), Path(sys.argv[2]).absolute())
