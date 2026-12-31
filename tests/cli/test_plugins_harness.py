"""``vth plugins`` with a chat harness (Spec 37 sections 3, 6 and 16): installed from a catalog of
version 4, updated, rolled back, pinned and removed, and the starter group ``chat``.

The catalog and the releases are a real ``file://`` repository in a throwaway home and pip is a
fake (``test_plugin_versions_python``). No program is started and nothing opens a socket.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from python.order_double import no_sockets
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.commands import connectors as connectors_cli
from vector_trading.cli.commands.plugins_catalog import left_out_text
from vector_trading.cli.main import app
from vector_trading.services import plugin_pins, plugin_starter
from vector_trading.services.bots.store import BotStore
from vector_trading.services.chat import harness_registry, harnesses
from vector_trading.services.chat.harness_find import program_named
from vector_trading.services.chat.store import ChatStore

sys.path.append(str(Path(__file__).parents[1] / "python"))

import test_plugin_versions_python as packages
from test_plugin_harness_kind import (
    NAME,
    PACKAGE,
    PLUGIN,
    SENDS,
    SENTENCES,
    catalog_line,
    publish,
    released,
    shelf,  # noqa: F401
)
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_versions_python import world  # noqa: F401

Vth = Callable[..., tuple[int, dict[str, Any], str]]


@pytest.fixture
def vth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Vth:
    """``vth <argv> --json`` typed on a terminal; ``typed=False``: started by a program."""
    home = str(tmp_path / "home")
    monkeypatch.setenv("VT_HOME", home)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(connectors_cli, "_can_prompt", lambda _env: True)
    no_sockets(monkeypatch)

    def run(*argv: str, answer: str | None = None, typed: bool = True, text: bool = False) -> Any:
        words = [*argv, *([] if text else ["--json"]), "--home", home]
        with monkeypatch.context() as patch:
            patch.setattr(sys, "argv", ["vth", *words] if typed else ["vth"])
            done = CliRunner().invoke(app, words, input=answer)
        if text:
            return done.exit_code, done.stdout, done.stderr
        shown = done.stdout[done.stdout.index("{") :]  # after a typed answer
        return done.exit_code, json.loads(shown), done.stderr

    return run


def here(world: packages.World) -> str | None:  # noqa: F811
    dist = world.pip.installed(PACKAGE)
    return None if dist is None else str(dist.version)


def publish_later(world: packages.World, *lines: dict[str, Any]) -> None:  # noqa: F811
    """A new catalog, and the copy of the old one is no longer fresh."""
    publish(world, *lines, revision=2)
    shutil.rmtree(world.pip.tmp / "cache", ignore_errors=True)


def head(world: packages.World) -> str:  # noqa: F811
    """The commit of the newest release."""
    return str(packages._git(world.repo, "rev-parse", "HEAD").stdout.strip())


# ------------------------------------------------------------------- the life of a harness plugin


def test_a_harness_is_installed_updated_rolled_back_pinned_and_removed(
    shelf: packages.World,  # noqa: F811
    vth: Vth,
) -> None:
    code, said, shown = vth("plugins", "install", PLUGIN)
    assert (code, here(shelf)) == (0, "1.0.0"), (said, shown)
    assert said["data"]["manifest"]["harness"]["programs"] == ["demo-agent"]
    for text in (*SENTENCES, SENDS):
        assert text in shown, "the words stand before the change"
    harness_registry.forget()
    assert harness_registry.installed_names() == (NAME,)
    listed = vth("plugins", "list")[1]["data"]["items"]
    (item,) = [row for row in listed if row["name"] == PACKAGE]
    assert (item["kind"], item["status"], item["provides"]) == ("harness", "ok", [NAME])

    commits = {"1.0.0": head(shelf), **released(shelf, "1.1.0")}
    publish_later(shelf, catalog_line(commits, "1.1.0"))
    done = vth("plugins", "update", PLUGIN)
    assert here(shelf) == "1.1.0", done
    assert vth("plugins", "update", PLUGIN, "--version", "1.0.0")[0] == 0
    assert here(shelf) == "1.0.0"
    assert vth("plugins", "pin", PLUGIN)[0] == 0
    pins = plugin_pins.pins_path()
    assert json.loads(pins.read_text())["harness"] == {PACKAGE: "1.0.0"}
    code, said, _shown = vth("plugins", "update", PLUGIN)
    assert code != 0 and "is pinned at 1.0.0" in said["error"]["message"]
    assert here(shelf) == "1.0.0", "a pinned plugin stays"
    assert vth("plugins", "unpin", PLUGIN)[0] == 0
    assert json.loads(pins.read_text())["harness"] == {}
    assert vth("plugins", "update", PLUGIN)[0] == 0 and here(shelf) == "1.1.0"

    code, said, shown = vth("plugins", "remove", PLUGIN)
    assert (code, here(shelf)) == (0, None), (said, shown)


def test_the_removal_names_the_bot_the_chat_and_the_default(
    shelf: packages.World,  # noqa: F811
    vth: Vth,
    tmp_path: Path,
) -> None:
    assert vth("plugins", "install", PLUGIN)[0] == 0
    harness_registry.forget()
    home = tmp_path / "home"
    bots = BotStore(home, lambda: datetime.now(UTC), departments=None)
    bots.ensure_father()
    bots.create("scout", name="Scout", harness=NAME)
    ChatStore(harnesses.get_db_path(home)).create_session(NAME, "m-1", "Morning notes")
    harnesses.save_config(harnesses.get_config_path(home), harnesses.ChatConfig({}, NAME))

    code, said, shown = vth("plugins", "remove", PLUGIN, answer="n\n")
    assert (code, said["error"]["code"]) == (4, "CANCELLED")
    assert "stop working without it:" in shown and shown.count("Remove ") == 1
    for line in ("  agents: scout", "  chats: Morning notes", f"  the chat default: {NAME}"):
        assert line in shown.splitlines(), shown
    assert here(shelf) == "1.0.0"

    code, _said, shown = vth("plugins", "remove", PLUGIN, "--yes")
    assert (code, here(shelf)) == (0, None) and "agents: scout" in shown
    harness_registry.forget()
    assert bots.get("scout").harness.name == NAME, "the bot keeps the name it has"
    missing = vth("plugins", "install", "--missing", "--dry-run")[1]["data"]
    assert missing["unknown"] == [
        {"kind": "harness", "id": NAME,
         "used_by": ["the saved chat default", "bot scout", "chat Morning notes"]}
    ]  # fmt: skip


def test_no_program_installs_a_harness(
    shelf: packages.World,  # noqa: F811
    vth: Vth,
) -> None:
    for words in (("install", PLUGIN), ("install", "--starter", "chat", "--yes")):
        code, said, _shown = vth("plugins", *words, typed=False)
        assert code != 0 and said["ok"] is False
    assert here(shelf) is None and "install" not in shelf.pip.calls


# ----------------------------------------------------------------------------------- the catalog


def test_the_catalog_lists_the_harnesses_and_counts_what_it_does_not_know(
    shelf: packages.World,  # noqa: F811
    vth: Vth,
) -> None:
    code, said, _shown = vth("plugins", "catalog", "--kind", "harness")
    assert code == 0 and [row["id"] for row in said["data"]["entries"]] == [PACKAGE]
    assert said["data"]["left_out"] == 0
    assert "of a kind" not in vth("plugins", "catalog", text=True)[1]

    line = catalog_line({"1.0.0": head(shelf)}, "1.0.0")
    unknown = [{"kind": "x", "owner": "kimnt93", "name": name} for name in ("one", "two")]
    publish_later(shelf, line, *unknown)
    said = vth("plugins", "catalog")[1]
    assert said["data"]["left_out"] == 2
    assert [row["id"] for row in said["data"]["entries"]] == [PACKAGE]
    code, text, _shown = vth("plugins", "catalog", text=True)
    assert code == 0 and text.count(left_out_text(2)) == 1


def test_the_line_about_the_plugins_left_out_says_what_would_show_them() -> None:
    assert left_out_text(0) == ""
    for count in (1, 2):
        said = left_out_text(count)
        assert said.startswith(f"{count} more plugin") and "update of vth would show" in said
        assert "\n" not in said


# --------------------------------------------------------------------------- the starter group chat


@pytest.fixture
def starters(
    shelf: packages.World,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    """The list of the core with the demo harness, an official one and one that the catalog does
    not list; ``starters(name, ...)`` puts programs on this computer."""

    def row(plugin: str, name: str, program: str) -> dict[str, Any]:
        return {
            "plugin": plugin, "kind": "harness", "provides": [name], "group": "chat",
            "line": f"The plugin {plugin}.", "programs": [program],
        }  # fmt: skip

    rows = [
        row("equitysi/first", "first", "first-agent"),
        row(PLUGIN, NAME, "demo-agent"),
        row("kimnt93/later", "later", "later-agent"),
    ]
    file = tmp_path / "starter.json"
    file.write_text(json.dumps({"schema": plugin_starter.SCHEMA, "items": rows}))
    monkeypatch.setattr(plugin_starter, "LIST", file)
    plugin_starter.rows.cache_clear()
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    monkeypatch.setenv("PATH", f"{bin_}:/usr/bin:/bin")

    def there(*names: str) -> None:
        for name in names:
            (bin_ / name).write_text("#!/bin/sh\nexit 9\n")
            (bin_ / name).chmod(0o755)

    yield there
    plugin_starter.rows.cache_clear()


def test_the_group_chat_offers_the_plugins_whose_program_is_here(
    starters: Any,
    shelf: packages.World,  # noqa: F811
    vth: Vth,
) -> None:
    def offered(*group: str) -> dict[str, str]:
        code, said, _shown = vth("plugins", "install", "--starter", *group, "--dry-run")
        assert code == 0, said
        return {item["plugin"]: item["status"] for item in said["data"]["items"]}

    assert not program_named(["demo-agent"])
    assert offered("chat") == {"equitysi/first": "not_in_catalog"}, "none here: the official ones"
    starters("demo-agent", "later-agent")
    want = {PLUGIN: "ready", "kimnt93/later": "not_in_catalog"}
    assert offered("chat") == want and offered() == want, "also among all five groups"

    listed = vth("plugins", "list")[1]["data"]["starter"]
    assert [(row["plugin"], row["program_found"]) for row in listed] == [
        ("equitysi/first", False), (PLUGIN, True), ("kimnt93/later", True),
    ]  # fmt: skip

    code, said, shown = vth("plugins", "install", "--starter", "chat", answer="y\n")
    assert code == 0 and here(shelf) == "1.0.0", said
    question = shown.index("Install this plugin?")
    for text in (*SENTENCES, SENDS):
        assert f"{text}" in shown and shown.index(text) < question
