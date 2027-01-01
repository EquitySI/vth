"""Which installed package serves a harness name (Spec 29 section 10), with real packages in a folder
on ``sys.path``: found by their entry points, read, imported one at a time and named when missing.

``demo_package`` is the made-up harness that the command tests install too.
"""

from __future__ import annotations

import importlib
import json
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.python.test_exec_plugins_namespace import Site
from vector_trading.errors import ConfigError
from vector_trading.services import plugin_starter
from vector_trading.services.bots import paths
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.store import BotStore
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.services.chat import harness_registry as registry
from vector_trading.services.chat import harnesses
from vector_trading.services.chat.harness_driver import PluginDriver
from vector_trading.services.chat.harnesses import (
    ChatConfig,
    HarnessConfig,
    get_config_path,
    get_driver,
    get_status_path,
    list_harnesses,
    load_turns,
    record_turn,
    save_config,
    turn_message,
)
from vector_trading.services.chat.store import ChatStore

#: A harness whose program prints one JSON text a line.
DEMO = """\
import json

from vector_trading.services.chat.harness_contract import (
    Answer, ChatHarness, Conversation, Failure, Start, Text, word_of)


class Lines:
    def line(self, text):
        said = json.loads(text)
        if "session" in said:
            yield Conversation(said["session"])
        if "text" in said:
            yield Text(said["text"])

    def end(self, code, errors):
        return Answer() if code == 0 else Failure("exit", errors)


class Demo(ChatHarness):
    name = "NAME"
    display_name = "Demo Agent"
    programs = ("demo-agent",)
    instruction_file = "DEMO.md"
    colour = "#123456"
    login_hint = "demo-agent login"
    sentences = ("Demo is not signed in (code {code}).",)
    sign_in_sentences = sentences

    def start(self, turn):
        words = ["run"]
        if turn.conversation_id:
            words += ["--resume", turn.conversation_id]
        return Start([*words, *turn.extra_words, word_of(turn.message)])

    def reader(self, turn):
        return Lines()
"""


def demo_package(
    site: Site, name: str = "demo-harness", package: str = "ann.demo", source: str = DEMO
) -> None:
    """Install ``package``, which offers the harness ``name``."""
    owner, _, slug = package.partition(".")
    module = f"vth.community_{owner}.{slug.replace('-', '_')}"
    site.install(
        package,
        {f"{module.replace('.', '/')}/__init__.py": source.replace("NAME", name)},
        f"[{registry.GROUP}]\n{name} = {module}:Demo\n",
    )
    registry.forget()


@pytest.fixture
def site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:
    folder = tmp_path / "site"
    folder.mkdir()
    monkeypatch.syspath_prepend(str(folder))
    registry.forget()
    yield Site(folder)
    for name in [name for name in sys.modules if name.partition(".")[0] == "vth"]:
        del sys.modules[name]
    importlib.invalidate_caches()
    registry.forget()


def imported() -> set[str]:
    return {name for name in sys.modules if name.startswith("vth.community_") and "." in name[4:]}


def row(monkeypatch: pytest.MonkeyPatch, plugin: str, name: str) -> None:
    """The core's list has a row that gives ``name`` to ``plugin``."""
    rows = (*plugin_starter.rows(), plugin_starter.Row(plugin, "harness", (name,), None, "A row."))
    monkeypatch.setattr(plugin_starter, "rows", lambda: rows)
    monkeypatch.setattr(plugin_starter, "listed", lambda *_a, **_k: True)


# ------------------------------------------------------------------------------- one name, one owner


def test_a_turn_imports_the_plugin_of_its_own_harness_only(site: Site) -> None:
    demo_package(site)
    demo_package(site, "other-harness", "bob.other")
    assert registry.installed_names() == ("demo-harness", "other-harness")
    assert imported() == set()
    driver = get_driver("demo-harness")
    assert isinstance(driver, PluginDriver)
    assert (driver.name, driver.display_name) == ("demo-harness", "Demo Agent")
    assert imported() == {"vth.community_ann.demo"}
    assert get_driver("demo-harness") is driver, "a Stop must find the driver of the turn"


def test_two_packages_with_one_name_serve_it_neither(site: Site) -> None:
    demo_package(site)
    demo_package(site, "demo-harness", "bob.demo")
    with pytest.raises(ConfigError, match=r"ann\.demo and bob\.demo both offer it"):
        get_driver("demo-harness")
    assert imported() == set()
    assert {p.package for p in registry.problems()} == {"ann.demo", "bob.demo"}
    assert "demo-harness" not in registry.installed_names()


@pytest.mark.parametrize("name", registry.listed_names())
@pytest.mark.parametrize("owner", ["ann", "equitysi", "kimnt93"])
def test_a_name_of_the_list_is_never_taken_by_another_package(
    site: Site, name: str, owner: str
) -> None:
    """Not by another owner with the same slug, nor by another package of the same owner."""
    real = registry.plugin_of(name)
    assert real is not None
    right, slug = real.split("/")
    demo_package(site, name, f"{owner}.{slug if owner != right else 'another'}")
    with pytest.raises(ConfigError) as caught:
        get_driver(name)
    assert str(caught.value) == (
        f"The harness '{name}' is in the plugin '{real}'. Run: vth plugins install {real}"
    )
    (problem,) = registry.problems()
    assert f"the name belongs to the plugin {real}" in str(problem)
    assert name not in registry.installed_names()
    assert imported() == set(), "the code of the other package never ran"


@pytest.mark.parametrize("name", registry.listed_names())
def test_the_package_of_the_row_serves_the_name_beside_a_foreign_one(site: Site, name: str) -> None:
    real = str(registry.plugin_of(name))
    demo_package(site, name, real.replace("/", "."))
    demo_package(site, name, "ann.taker")
    driver = get_driver(name)
    assert isinstance(driver, PluginDriver)
    assert driver.display_name == "Demo Agent"
    assert registry.plugin_of(name) == real
    assert [problem.package for problem in registry.problems()] == ["ann.taker"]
    assert registry.installed_names() == (name,)


def test_the_installed_names_are_in_the_order_of_the_list_then_by_name(site: Site) -> None:
    assert registry.installed_names() == ()
    demo_package(site, "zeta", "ann.zeta")
    demo_package(site, "alpha", "ann.alpha")
    demo_package(site, "pi", "kimnt93.pi")
    demo_package(site, "claude", "equitysi.claude-code")
    demo_package(site, "agy", "equitysi.antigravity")
    assert registry.listed_names()[:3] == ("claude", "codex", "agy")
    assert registry.installed_names() == ("claude", "agy", "pi", "alpha", "zeta")


def test_a_row_gives_the_name_to_its_own_package_only(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    row(monkeypatch, "ann/demo", "demo-harness")
    demo_package(site, "demo-harness", "bob.demo")
    with pytest.raises(ConfigError) as caught:
        get_driver("demo-harness")
    assert str(caught.value) == (
        "The harness 'demo-harness' is in the plugin 'ann/demo'. Run: vth plugins install ann/demo"
    )
    demo_package(site)
    assert get_driver("demo-harness").display_name == "Demo Agent"


# ------------------------------------------------------------------------------- one that is broken


@pytest.mark.parametrize(
    ("source", "said"),
    [
        ("raise SystemExit(3)\n", "it cannot be loaded (SystemExit)"),
        (DEMO.replace('programs = ("demo-agent",)', "programs = ()"), "programs must be"),
        (DEMO.replace('"NAME"', '"another"'), "another name than its entry point"),
        (DEMO.replace("import json", "import json, os"), "imports os"),
    ],
    ids=["raises", "contract", "name", "source"],
)
def test_a_package_that_fails_is_listed_and_breaks_no_other(
    site: Site, source: str, said: str
) -> None:
    demo_package(site, source=source)
    demo_package(site, "other-harness", "bob.other")
    assert get_driver("other-harness").display_name == "Demo Agent"
    with pytest.raises(ConfigError) as caught:
        get_driver("demo-harness")
    assert said in str(caught.value)
    assert "ann.demo" in str(caught.value)
    (problem,) = registry.problems()
    assert (problem.name, problem.package) == ("demo-harness", "ann.demo")
    rows = {info.name: info for info in list_harnesses(ChatConfig())}
    assert rows["demo-harness"].status == "no_plugin"
    assert rows["other-harness"].status == "not_detected"
    assert set(rows) == {"demo-harness", "other-harness"}


# ------------------------------------------------------------------------------- one that is missing


def test_a_missing_harness_is_named_and_no_other_takes_the_turn(site: Site) -> None:
    with pytest.raises(ConfigError) as caught:
        get_driver("demo-harness")
    assert "No harness 'demo-harness' is installed" in str(caught.value)
    assert "vth plugins catalog --kind harness" in str(caught.value)
    assert str(caught.value).endswith("Installed: none.")


def test_a_missing_harness_has_a_row_when_a_home_names_it(
    site: Site, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    row(monkeypatch, "ann/demo", "demo-harness")
    home = tmp_path / "home"
    demo_package(site)
    bots = BotStore(home, lambda: datetime.now(UTC), departments=None)
    bots.ensure_father()
    bots.create("scout", name="Scout", harness="demo-harness")
    ScheduleStore(home, lambda: datetime.now(UTC)).add(
        "scout", "daily", prompt="go", trigger=TriggerInput(every="1h"), harness="demo-harness"
    )
    ChatStore(harnesses.get_db_path(home)).create_session("demo-harness", "m-1", "A chat")
    save_config(
        get_config_path(home),
        ChatConfig({"demo-harness": HarnessConfig(default_model="m-1")}, "demo-harness"),
    )
    whats = [(use.what, use.harness) for use in registry.uses(home)[0]]
    want = ["default", "setting", "bot", "schedule", "chat"]
    assert whats == [(what, "demo-harness") for what in want]

    files = {path: path.read_bytes() for path in home.rglob("*") if path.is_file()}
    registry_entries = registry.entry_points
    monkeypatch.setattr(registry, "entry_points", list)
    registry.forget()
    (info,) = [r for r in list_harnesses(harnesses.load_config(get_config_path(home)), home=home)
               if r.name == "demo-harness"]  # fmt: skip
    shown = info.to_dict()
    assert (shown["status"], shown["state"]) == ("no_plugin", "not-installed")
    assert shown["plugin"] == "ann/demo"
    assert shown["default_model"] == "m-1"
    assert shown["hint"] == (
        "The harness 'demo-harness' is in the plugin 'ann/demo'. Run: vth plugins install ann/demo"
    )
    assert bots.get("scout").harness.name == "demo-harness"
    held = {path: path.read_bytes() for path in files}
    assert held == files, "what names a missing harness is read, and never written anew"

    monkeypatch.setattr(registry, "entry_points", registry_entries)
    registry.forget()
    assert get_driver("demo-harness").display_name == "Demo Agent"


def test_a_new_bot_or_schedule_must_name_a_harness_that_is_installed_or_in_the_list(
    site: Site, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bots = BotStore(tmp_path / "home", lambda: datetime.now(UTC), departments=None)
    bots.ensure_father()
    with pytest.raises(ConfigError, match="demo-harness"):
        bots.create("scout", name="Scout", harness="demo-harness")
    row(monkeypatch, "ann/demo", "demo-harness")
    assert bots.create("scout", name="Scout", harness="demo-harness")["id"] == "scout"
    schedules = ScheduleStore(tmp_path / "home", lambda: datetime.now(UTC))
    with pytest.raises(ConfigError, match="other-harness"):
        schedules.add(
            "scout", "daily", prompt="go", trigger=TriggerInput(every="1h"), harness="other-harness"
        )
    demo_package(site, "other-harness", "bob.other")
    assert bots.create("other", name="Other", harness="other-harness")["id"] == "other"


def test_a_stored_harness_that_is_not_installed_is_read_and_kept_and_refused_when_new(
    site: Site, tmp_path: Path
) -> None:
    """In no list and not installed: the plugin was removed. The well-formed name stays."""
    home = tmp_path / "home"
    demo_package(site)
    bots = BotStore(home, lambda: datetime.now(UTC), departments=None)
    bots.ensure_father()
    bots.create("scout", name="Scout", harness="demo-harness")
    schedules = ScheduleStore(home, lambda: datetime.now(UTC))
    schedules.add(
        "scout", "daily", prompt="go", trigger=TriggerInput(every="1h"), harness="demo-harness"
    )
    for path in sorted(site.folder.rglob("*"), reverse=True):
        path.unlink() if path.is_file() else path.rmdir()
    registry.forget()
    with pytest.raises(ConfigError, match="No harness 'demo-harness' is installed"):
        get_driver("demo-harness")

    schedule_path = paths.schedule_file(paths.bots_root(home), "scout")
    bot_path = paths.bots_root(home) / "scout" / "bot.json"
    before = (schedule_path.read_bytes(), bot_path.read_bytes())
    assert schedules.get("scout", "daily")["harness"] == "demo-harness"
    assert bots.get("scout").harness.name == "demo-harness"
    assert (schedule_path.read_bytes(), bot_path.read_bytes()) == before
    with pytest.raises(ConfigError, match="unknown harness 'demo-harness'"):
        schedules.add(
            "scout", "weekly", prompt="go", trigger=TriggerInput(every="1h"), harness="demo-harness"
        )
    assert schedule_path.read_bytes() == before[0]
    schedules.edit("scout", "daily", prompt="go on")
    schedules.pause("scout", "daily")
    bots.edit("scout", name="The scout")
    after = (schedule_path.read_bytes(), bot_path.read_bytes())
    assert after[0] != before[0]
    assert after[1] != before[1]
    (item,) = json.loads(after[0])["schedules"]
    assert (item["harness"], item["prompt"], item["enabled"]) == ("demo-harness", "go on", False)
    assert json.loads(after[1])["harness"]["name"] == "demo-harness"
    assert schedules.get("scout", "daily")["harness"] == "demo-harness"


# ------------------------------------------------------------------------------- the last turns


def test_an_unknown_name_in_the_saved_turns_is_skipped_and_the_others_stay(
    site: Site, tmp_path: Path
) -> None:
    demo_package(site, "claude", "equitysi.claude-code")
    demo_package(site, "codex", "equitysi.codex")
    path = get_status_path(tmp_path)
    path.parent.mkdir(parents=True)
    turn = {"ok": True, "at": "2026-12-31T00:00:00Z", "code": None, "message": None}
    path.write_text(json.dumps({"demo-harness": turn, "claude": turn}), encoding="utf-8")
    assert set(load_turns(tmp_path)) == {"claude"}
    record_turn(tmp_path, "codex", True, None, "")
    assert set(load_turns(tmp_path)) == {"claude", "codex"}
    assert set(json.loads(path.read_text(encoding="utf-8"))) == {"claude", "codex", "demo-harness"}
    demo_package(site)
    assert set(load_turns(tmp_path)) == {"claude", "codex", "demo-harness"}


def test_the_saved_message_of_a_failed_turn_is_a_sentence_and_never_text_of_the_program(
    site: Site, tmp_path: Path
) -> None:
    demo_package(site)

    def stored(text: str) -> str | None:
        told = turn_message("demo-harness", text)
        record_turn(tmp_path, "demo-harness", False, "CONFIG_ERROR", told)
        found = load_turns(tmp_path)["demo-harness"]["message"]
        assert found is None or isinstance(found, str)
        return found

    declared = "Demo is not signed in (code 7)."
    assert stored(f"{declared}: the program's own words") == declared
    failed = "Harness 'demo-harness' exited with code 2"
    assert stored(f"{failed}: the program's own words") == failed
    assert stored("the program's own words") is None
    record_turn(tmp_path, "demo-harness", False, "CONFIG_ERROR", "the program's own words")
    assert "own words" not in get_status_path(tmp_path).read_text(encoding="utf-8")
    stored(declared)
    (info,) = [r for r in list_harnesses(ChatConfig(), load_turns(tmp_path), tmp_path)
               if r.name == "demo-harness"]  # fmt: skip
    assert info.to_dict()["last_turn"]["message"] == declared
