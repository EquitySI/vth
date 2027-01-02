"""A home from before the chat harnesses left the core (Spec 29 section 10, FINAL-7607).

``tests/fixtures/harness_old_home/home.json`` was written by the ``vth`` that still had the nine
drivers: bots, schedules, chats, settings and a saved default of all nine names. Here it meets a
``vth`` without them. A ``PATH`` holds a program for every name: each writes down that it ran.
"""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import stat
import sys
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from tests.python.fake_harness_plugin import NAMES, PLUGINS, install
from tests.python.test_exec_plugins_namespace import Site
from tests.python.test_harness_registry import site
from tests.python.test_scheduler import SyncPool
from vector_trading.cli.main import app
from vector_trading.server.app import create_app
from vector_trading.services.alerts import AlertStore
from vector_trading.services.bots.schedule_runner import Runner
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.scheduler import Scheduler
from vector_trading.services.chat import ChatStore
from vector_trading.services.settings import load_settings
from vector_trading.services.store_migrate import migrate

__all__ = ["site"]
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the programs are scripts")

SAVED = Path(__file__).parents[1] / "fixtures" / "harness_old_home" / "home.json"
FILES: dict[str, dict[str, Any]] = json.loads(SAVED.read_text(encoding="utf-8"))["files"]
SAVED_DEFAULT = "codex"
#: The schedules of the home were due in the hour after this.
MADE = datetime(2027, 1, 1, 0, 30, tzinfo=UTC)
ANSWER = "A made-up answer after the update"

State = dict[str, object]


def sentence(name: str) -> str:
    plugin = PLUGINS[name]
    return f"The harness '{name}' is in the plugin '{plugin}'. Run: vth plugins install {plugin}"


def _unpack(home: Path) -> None:
    for name, held in FILES.items():
        path = home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if "sql" in held:
            with closing(sqlite3.connect(path)) as conn:
                conn.executescript("\n".join(held["sql"]))
                conn.execute(f"PRAGMA user_version = {int(held['version'])}")
                conn.commit()
        elif "base64" in held:
            path.write_bytes(base64.b64decode(held["base64"]))
        else:
            path.write_bytes(held["text"].encode("utf-8"))
        path.chmod(held["mode"])


def _rows(path: Path) -> list[object]:
    with closing(sqlite3.connect(path)) as conn:
        return [conn.execute("PRAGMA user_version").fetchone()[0], *conn.iterdump()]


class OldHome:
    def __init__(self, root: Path) -> None:
        self.path, self.log = root / "home", root / "started.jsonl"
        self.programs = root / "programs"
        self.programs.mkdir()
        _unpack(self.path)
        # The columns that this vth adds to the home's chats when it first opens them (the test
        # after this class shows that nothing else changes); after that, reading writes nothing.
        ChatStore(self.path / "chat" / "chat.sqlite3")
        # The first command of a newer vth brings the run store to its schema, whatever it reads.
        # That is not a change to what the old drivers left, which is what is checked here.
        migrate(self.path / "data" / "vt.sqlite")
        for name in NAMES:
            said = {"type": "result", "session_id": f"conv-{name}", "result": ANSWER}
            program = self.programs / name
            program.write_text(
                f"#!{sys.executable} -IS\nimport json, sys\n"
                f"with open({str(self.log)!r}, 'a') as log:\n"
                f"    log.write(json.dumps([{name!r}, *sys.argv[1:]]) + '\\n')\n"
                "if '--version' in sys.argv: print('1.0.0')\n"
                "elif sys.argv[1:] == ['models']: print('m-1\\ngemini-4-hydrogen-low\\n"
                "gemini-4-hydrogen-high\\nopencode/big-pickle\\nmade-codex')\n"
                f"else: print({json.dumps(said)!r})\n",
                encoding="utf-8",
            )
            program.chmod(program.stat().st_mode | stat.S_IEXEC)

    def state(self) -> State:
        """Every file as its bytes and its rights, and every database as its rows."""
        found: State = {}
        for path in sorted(p for p in self.path.rglob("*") if p.is_file()):
            if path.name.endswith(("-wal", "-shm")):
                continue
            held = _rows(path) if path.suffix in (".sqlite", ".sqlite3") else path.read_bytes()
            found[path.relative_to(self.path).as_posix()] = (held, path.stat().st_mode)
        return found

    def started(self) -> list[list[str]]:
        """The programs that ran, without those that were only asked who they are."""
        if not self.log.exists():
            return []
        lines = [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]
        return [line for line in lines if line[1:] not in (["--version"], ["models"])]

    def vth(self, *words: str) -> tuple[int, dict[str, Any]]:
        out = CliRunner().invoke(app, [*words[:-1], words[-1], "--json"] if "--" not in words else
                                 [*words[: words.index("--")], "--json",
                                  *words[words.index("--"):]])  # fmt: skip
        document = json.loads(out.stdout)
        assert isinstance(document, dict), out.output
        return out.exit_code, document

    def fails(self, *words: str) -> str:
        code, document = self.vth(*words)
        assert code == 1 and document["error"]["code"] == "CONFIG_ERROR", document
        return str(document["error"]["message"])

    def sessions(self) -> dict[str, dict[str, Any]]:
        """harness -> the chat of the person with it, the one that had two turns."""
        with closing(sqlite3.connect(self.path / "chat" / "chat.sqlite3")) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("SELECT * FROM sessions WHERE bot_id IS NULL").fetchall()
        return {row["harness"]: dict(row) for row in rows}

    def alerts(self) -> list[dict[str, Any]]:
        path = load_settings({"VT_HOME": str(self.path)}).db_path
        items: list[dict[str, Any]] = AlertStore(path, lambda: datetime.now(UTC)).list()["items"]
        return items


def _tables(path: Path) -> dict[str, list[dict[str, object]]]:
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        return {
            "sessions": [
                dict(row) for row in conn.execute("SELECT * FROM sessions ORDER BY rowid")
            ],
            "messages": [
                dict(row) for row in conn.execute("SELECT * FROM messages ORDER BY rowid")
            ],
        }


def test_the_first_open_of_the_old_chats_adds_empty_columns_and_changes_no_row(
    tmp_path: Path,
) -> None:
    _unpack(tmp_path)
    path = tmp_path / "chat" / "chat.sqlite3"
    before = _tables(path)

    ChatStore(path)

    after = _tables(path)
    added = set(after["messages"][0]) - set(before["messages"][0])
    assert added == {"from_bot", "from_session", "from_turn"}
    assert after["sessions"] == before["sessions"]
    assert all(row[name] is None for row in after["messages"] for name in added)
    kept = [{k: v for k, v in row.items() if k not in added} for row in after["messages"]]
    assert kept == before["messages"]


@pytest.fixture
def old(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> OldHome:
    home = OldHome(tmp_path)
    for name in [name for name in os.environ if name.startswith("VT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("VT_HOME", str(home.path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", f"{home.programs}{os.pathsep}/usr/bin{os.pathsep}/bin")
    return home


def test_the_saved_home_has_all_nine_names_in_every_place(old: OldHome) -> None:
    assert set(old.sessions()) == set(NAMES)
    settings = json.loads((old.path / "chat" / "harnesses.json").read_text(encoding="utf-8"))
    assert set(settings["harnesses"]) == set(NAMES)
    assert settings["default_harness"] == SAVED_DEFAULT
    for name in NAMES:
        bot = json.loads((old.path / "bots" / f"bot-{name}" / "bot.json").read_text("utf-8"))
        assert bot["harness"]["name"] == name
        schedules = ScheduleStore(old.path, lambda: MADE).list(bot_id=f"bot-{name}")
        assert {s["id"]: s["harness"] for s in schedules} == {"hourly": None, "named": name}


# ----- reading changes nothing -----


READS = (
    ("doctor",), ("bots", "list"), ("bots", "schedules", "list"), ("chat", "harnesses"),
    ("chat", "sessions", "list"), ("plugins", "list"), ("alerts", "list"),
)  # fmt: skip


def test_reading_an_old_home_changes_nothing_of_it(old: OldHome) -> None:
    before = old.state()
    reads = [*READS, *(("chat", "sessions", "show", s["id"]) for s in old.sessions().values())]
    for words in reads:
        code, document = old.vth(*words)
        assert code == 0 and document["ok"], document
        assert old.state() == before, words
    assert old.started() == []


def test_a_server_that_starts_on_an_old_home_changes_nothing_of_it(
    old: OldHome, tmp_path: Path
) -> None:
    """The pages read, and a page sends into an old chat: it gets the sentence too. Without the
    scheduler: a schedule that is due runs, and that is a test of its own."""
    before = old.state()
    session = old.sessions()["claude"]["id"]
    settings = load_settings({"VT_HOME": str(old.path)})
    server = create_app(settings, web_dist=tmp_path / "none", scheduler=False, checks=False)
    with TestClient(server) as web:
        for words in READS:
            out = web.post("/api/v1/cli", json={"argv": list(words)}).json()
            assert out["ok"], (words, out)
        send = ["chat", "send", "--", session, "hi"]
        out = web.post("/api/v1/cli", json={"argv": send}).json()
        assert out["error"]["message"] == sentence("claude")
    after = old.state()
    after.pop("data/jobs.sqlite3")  # the list of its own jobs, which every server makes
    assert after == before
    assert old.started() == []


def test_doctor_names_each_missing_plugin_once_with_what_needs_it(old: OldHome) -> None:
    _, document = old.vth("doctor")
    [row] = [row for row in document["data"]["checks"] if row["check"] == "plugins"]
    assert row["status"] == "warn"
    for plugin in PLUGINS.values():
        assert row["detail"].count(f"missing {plugin} (") == 1, row["detail"]
    assert f"missing {PLUGINS[SAVED_DEFAULT]} (the saved chat default and " in row["detail"]
    assert row["detail"].endswith("Run: vth plugins install --missing")


def test_the_list_of_the_harnesses_shows_all_nine_as_without_a_plugin(old: OldHome) -> None:
    _, document = old.vth("chat", "harnesses")
    rows = {row["name"]: row["status"] for row in document["data"]["items"]}
    assert rows == dict.fromkeys(NAMES, "no_plugin")
    assert document["data"]["default_harness"] == SAVED_DEFAULT


# ----- a turn without its plugin -----


@pytest.mark.parametrize("name", NAMES)
def test_a_turn_without_its_plugin_names_it_and_changes_nothing(old: OldHome, name: str) -> None:
    before = old.state()
    session = old.sessions()[name]["id"]
    asked = (
        ("chat", "send", "--", session, "hi"),
        ("chat", "send", "--new", "--harness", name, "--", "new", "hi"),
        ("chat", "send", "--new", "--bot", f"bot-{name}", "--", "new", "hi"),
    )
    for words in asked:
        assert old.fails(*words) == sentence(name), words
    assert old.started() == [], "a program got the message"
    assert old.state() == before


def test_a_turn_that_names_nothing_fails_for_the_saved_default(site: Site, old: OldHome) -> None:
    """Another harness is installed and its program is here: it does not take the turn."""
    install(site.folder, "claude", "pi")
    before = old.state()
    assert old.fails("chat", "send", "--new", "--", "new", "hi") == sentence(SAVED_DEFAULT)
    assert old.started() == []
    assert old.state() == before


@pytest.mark.parametrize("name", NAMES)
def test_a_package_of_another_owner_does_not_get_the_turns_of_a_name(
    site: Site, old: OldHome, name: str
) -> None:
    install(site.folder, name, package="ann.taken")
    session = old.sessions()[name]["id"]
    assert old.fails("chat", "send", "--", session, "hi") == sentence(name)
    assert old.started() == []


# ----- a schedule without its plugin -----


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _tick(home: Path, clock: Callable[[], datetime]) -> None:
    """What a server does when it starts and looks for what is due: its objects are new."""
    scheduler = Scheduler(home, clock, Runner(home, clock), host="serve", pool=SyncPool())
    assert scheduler.try_acquire()
    try:
        scheduler.tick()
    finally:
        scheduler.release()


def _runs(home: Path, name: str) -> dict[str, list[tuple[str, object]]]:
    """schedule -> ``(status, error)`` of its runs, the newest first."""
    found: dict[str, list[tuple[str, object]]] = {}
    for run in ScheduleStore(home, lambda: MADE).runs(f"bot-{name}"):
        found.setdefault(run["schedule_id"], []).append((run["status"], run["error"]))
    return found


@pytest.fixture
def started_by_hand(monkeypatch: pytest.MonkeyPatch) -> None:
    """The turns of a schedule are real ``vth`` processes that import this checkout."""
    root = str(Path(__file__).parents[2])
    given = os.environ.get("PYTHONPATH")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, (root, given))))


@pytest.mark.usefixtures("started_by_hand")
def test_each_schedule_without_its_plugin_fails_with_one_alert(old: OldHome) -> None:
    chats = old.state()["chat/chat.sqlite3"]
    _tick(old.path, Clock(MADE + timedelta(hours=2)))
    for name in NAMES:
        why = {"code": "CONFIG_ERROR", "message": sentence(name)}
        assert _runs(old.path, name) == {"hourly": [("failed", why)], "named": [("failed", why)]}
    alerts = old.alerts()
    assert sorted((a["kind"], a["subject"], a["count"]) for a in alerts) == sorted(
        ("run_failed", f"bot-{name}: a scheduled turn did not start", 1)
        for name in NAMES
        for _ in ("hourly", "named")
    )
    assert old.started() == [], "a program got the prompt"
    assert old.state()["chat/chat.sqlite3"] == chats, "nothing was sent, so no chat holds it"


@pytest.mark.usefixtures("started_by_hand")
def test_a_schedule_that_comes_due_again_and_after_a_restart_keeps_one_unread_alert(
    old: OldHome,
) -> None:
    """One run, one alert. An unread one of the same schedule is replaced by the next, which
    counts them: a person finds one line for it, not one an hour."""
    clock = Clock(MADE + timedelta(hours=2))
    store = ScheduleStore(old.path, clock)
    for name in NAMES:
        for schedule in ("hourly", "named"):
            if (name, schedule) != ("pi", "hourly"):
                store.pause(f"bot-{name}", schedule)
    for run in (1, 2, 3):
        _tick(old.path, clock)
        _tick(old.path, clock)  # a server that starts again within the hour starts no second run
        assert len(_runs(old.path, "pi")["hourly"]) == run
        [alert] = old.alerts()
        assert (alert["count"], alert["read"]) == (run, False)
        clock.now += timedelta(hours=1, minutes=1)
    assert old.started() == []


# ----- with the plugin again -----

#: What the settings of the old home still say: a harness that is turned off, and a folder.
STOPPED = {
    "grok": "Harness 'grok' is disabled",
    "devin": "Harness 'devin' is not installed or detected",
}


@pytest.mark.parametrize("name", NAMES)
def test_the_old_chat_goes_on_when_its_plugin_is_installed(
    site: Site, old: OldHome, name: str
) -> None:
    chats, before = old.sessions(), old.state()
    session = chats[name]
    assert session["conversation_id"] == f"conv-{name}"
    install(site.folder, name)
    words = ("chat", "send", "--", session["id"], "And now?")
    if name in STOPPED:
        assert STOPPED[name] in old.fails(*words)
        assert old.started() == [] and old.state() == before
        return
    code, document = old.vth(*words)
    assert code == 0, document
    assert document["data"]["message"]["content"] == ANSWER
    [call] = old.started()
    assert call[:3] == [name, "-p", "And now?"]
    assert call[call.index("--resume") + 1] == f"conv-{name}"
    after = old.sessions()
    assert after[name]["conversation_id"] == f"conv-{name}"
    assert {n: s for n, s in after.items() if n != name} == {
        n: s for n, s in chats.items() if n != name
    }
    _, shown = old.vth("chat", "sessions", "show", session["id"])
    said = [m["content"] for m in shown["data"]["messages"]]
    assert said[0] == f"Made-up question for {name}" and said[-2:] == ["And now?", ANSWER]
