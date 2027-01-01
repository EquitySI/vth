"""The plugin kind ``harness`` (Spec 41 sections 1, 5.4 and 16, Spec 37 sections 3 and 16.3): its
manifest, the words of the review before the yes, the check command, who may change one, and what
of a home uses one.

The package is the base entry of the checker (``check_fixtures/_base/harness``). No program is
started, pip is a fake (``test_plugin_versions_python``) and nothing opens a socket.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import test_plugin_versions_python as packages
from fastapi.testclient import TestClient
from test_harness_registry import demo_package, site  # noqa: F401
from test_plugin_change_progress_paired import Clicks
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_ui_session import APPLY, BASE, CONFIRM, PREPARE, pair, post
from test_plugin_ui_session import refused as refused_change
from test_plugin_versions_python import World, world  # noqa: F401

from vector_trading.errors import ConfigError
from vector_trading.extensions import check, check_repo
from vector_trading.extensions.manifest import parse_package_manifest
from vector_trading.services import plugin_needs, plugin_starter
from vector_trading.services.bots.schedule_store import ScheduleStore
from vector_trading.services.bots.store import BotStore
from vector_trading.services.bots.triggers import TriggerInput
from vector_trading.services.chat import harness_registry, harnesses
from vector_trading.services.chat.harnesses import ChatConfig, HarnessConfig, save_config
from vector_trading.services.chat.store import ChatStore
from vector_trading.services.plugin_sources.removal import stops_of_removal, uses_of_removal
from vector_trading.services.settings import Settings, load_settings

BASE_ENTRY = check.FIXTURES / "_base" / "harness"
PYPROJECT = (BASE_ENTRY / "pyproject.toml").read_text()
CODE = "src/vth/community_kimnt93/demo/__init__.py"
BUILD = '[build-system]\nrequires = ["setuptools>=77"]\nbuild-backend = "setuptools.build_meta"\n\n'
NAME, PLUGIN, PACKAGE = "kimnt93-demo", "kimnt93/demo", "kimnt93.demo"
SENTENCES = (
    "starts: the program demo-agent on this PC, with your rights: it can do there what you can do",
    "reads: ~/.demo-agent/settings.json, only the fields model",
    "sets for that program: DEMO_AGENT_CONFIG",
)
SENDS = "Nothing: demo-agent is a made-up program."


# ----------------------------------------------------------------------- a harness in a catalog


def package_files(version: str, folder: str, *changes: tuple[str, str]) -> dict[str, str]:
    """The files of the demo harness at ``version``; ``changes`` are made in its pyproject."""
    text = BUILD + PYPROJECT.replace('version = "1.0.0"', f'version = "{version}"')
    for old, new in changes:
        assert old in text, old
        text = text.replace(old, new)
    code = (BASE_ENTRY / CODE).read_text() + f'\nVERSION = "{version}"\n'
    # the README.md of the plugin: vth keeps the manifest of an installed release only with one
    readme = "---\ntitle: Demo harness\n---\nA made-up program.\n"
    return {
        f"{folder}/pyproject.toml": text,
        f"{folder}/{CODE}": code,
        f"{folder.rpartition('/')[0]}/README.md": readme,
    }


def catalog_line(versions: dict[str, str], latest: str, **more: Any) -> dict[str, Any]:
    """The line of the demo harness: ``versions`` maps a version to its commit."""
    rows = [
        {"version": v, "commit": c, "folder": f"harness/{PLUGIN}/{v}"} for v, c in versions.items()
    ]
    return {
        "owner": "kimnt93", "name": "demo", "title": "Demo harness", "kind": "harness",
        "package": PACKAGE, "latest": latest, "versions": rows, **more,
    }  # fmt: skip


def publish(world: World, *lines: dict[str, Any], revision: int = 1) -> None:  # noqa: F811
    world.raw.index = json.dumps(
        {"schema": "vth.plugin.catalog.v4", "revision": revision, "generated_at": packages.STAMP,
         "entries": list(lines)}
    )  # fmt: skip


def released(world: World, *versions: str) -> dict[str, str]:  # noqa: F811
    """The demo harness at each of ``versions``, each in its folder at a commit of its own."""
    return {
        v: packages._commit(world.repo, package_files(v, f"harness/{PLUGIN}/{v}")) for v in versions
    }


@pytest.fixture
def shelf(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[World]:
    """The catalog holds the demo harness 1.0.0, and what is installed can be imported. As pip
    does, the installed package has the ``pyproject.toml`` that ``license-files`` names."""
    build = world.pip.build

    def shipped(requirement: str, into: Path) -> None:
        build(requirement, into)
        folder = requirement.rpartition("subdirectory=")[2]
        commit = requirement.rpartition("@")[2].partition("^")[0]
        text = packages._git(world.repo, "show", f"{commit}:{folder}/pyproject.toml").stdout
        if "license-files" not in text:
            return
        (info,) = into.glob("*.dist-info")
        (info / "licenses").mkdir()
        (info / "licenses" / "pyproject.toml").write_text(text)
        digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest())
        with (info / "RECORD").open("a") as record:
            place = f"{info.name}/licenses/pyproject.toml"
            record.write(f"{place},sha256={digest.rstrip(b'=').decode()},{len(text)}\n")

    monkeypatch.setattr(world.pip, "build", shipped)
    monkeypatch.syspath_prepend(str(world.site))
    publish(world, catalog_line(released(world, "1.0.0"), "1.0.0"))
    harness_registry.forget()
    yield world
    for name in [name for name in sys.modules if name.partition(".")[0] == "vth"]:
        del sys.modules[name]
    harness_registry.forget()


# --------------------------------------------------------------------------------- the manifest


def edited(old: str, new: str) -> str:
    assert old in PYPROJECT, old
    return PYPROJECT.replace(old, new)


def test_the_manifest_of_a_harness_names_what_it_starts_reads_and_sets() -> None:
    manifest = parse_package_manifest(PYPROJECT)
    assert (manifest.kind, manifest.hosts, manifest.credentials) == ("harness", (), ())
    assert manifest.sends == SENDS and manifest.harness is not None
    assert manifest.to_dict()["harness"] == {
        "programs": ["demo-agent"],
        "environment": ["DEMO_AGENT_CONFIG"],
        "settings": {"folder": ".demo-agent", "file": "settings.json", "fields": ["model"]},
    }
    assert tuple(manifest.harness.sentences()) == SENTENCES


def test_a_harness_without_settings_or_variables_says_so() -> None:
    text = PYPROJECT.partition("[tool.vth.harness.settings]")[0]
    harness = parse_package_manifest(
        text.replace('environment = ["DEMO_AGENT_CONFIG"]\n', "")
    ).harness
    assert harness is not None and "settings" not in harness.to_dict()
    assert harness.sentences() == [SENTENCES[0], "reads: no settings file of that program"]


MODELS_FILE = """
[tool.vth.harness.models_file]
folder = ".demo-agent"
file = "models.json"
fields = ["models.*.id", "models.*.name"]
"""


def test_the_manifest_names_the_programs_own_list_and_the_person_reads_a_second_line() -> None:
    harness = parse_package_manifest(PYPROJECT + MODELS_FILE).harness
    assert harness is not None
    assert harness.to_dict()["models_file"] == {
        "folder": ".demo-agent", "file": "models.json", "fields": ["models.*.id", "models.*.name"],
    }  # fmt: skip
    line = "reads: ~/.demo-agent/models.json, only the fields models.*.id, models.*.name"
    assert harness.sentences() == [*SENTENCES[:2], line, SENTENCES[2]]
    alone = PYPROJECT.partition("[tool.vth.harness.settings]")[0] + MODELS_FILE
    harness = parse_package_manifest(alone).harness
    assert harness is not None and "settings" not in harness.to_dict()
    assert harness.sentences() == [SENTENCES[0], line, SENTENCES[2]]


@pytest.mark.parametrize(
    ("old", "new", "match"),
    [
        ('folder = ".demo-agent"', 'folder = ".other"', "in the folder of settings"),
        ('folder = ".demo-agent"', 'folder = "Documents"', "models_file: the folder"),
        ('"models.json"', '"../models.json"', "models_file: the file"),
        ('"models.*.id"', '"models.*.api_key"', "models_file: a field that names a secret"),
        ("file =", "text = true\nfile =", "models_file: unknown key text"),
        ("harness.models_file]", "harness.more]", "unknown key more"),
        ("[tool.vth.harness.models_file]", "[[tool.vth.harness.models_file]]", "must be a table"),
    ],
)
def test_a_second_file_outside_the_rules_is_refused(old: str, new: str, match: str) -> None:
    assert old in MODELS_FILE
    with pytest.raises(ConfigError, match=match):
        parse_package_manifest(PYPROJECT + MODELS_FILE.replace(old, new))


def test_a_class_that_reads_a_second_file_which_the_manifest_does_not_state_is_refused(
    tmp_path: Path,
) -> None:
    entry = tmp_path / check_repo.FIXTURE_ENTRY["harness"]
    shutil.copytree(BASE_ENTRY, entry)
    code, manifest = entry / CODE, entry / "pyproject.toml"
    settings = "    settings = Settings("
    assert code.read_text().count(settings) == 1
    second = 'models_words = ("models",)\n    models_file = Settings('
    second += '".demo-agent", "models.json", ("models.*.id", "models.*.name"))\n'
    code.write_text(code.read_text().replace(settings, f"    {second}{settings}"))
    found = check.run("harness", entry).findings
    assert [("PKG-HAR-R3" in f.message, "models.json" in f.message) for f in found] == [
        (True, True)
    ], found
    manifest.write_text(manifest.read_text() + MODELS_FILE)
    assert not check.run("harness", entry).findings


@pytest.mark.parametrize(
    ("old", "new", "match"),
    [
        (f'sends = "{SENDS}"\n', "", "sends"),
        ("hosts = []", 'hosts = ["api.example.com"]', "hosts"),
        ("hosts = []", 'hosts = []\ncredentials = ["API_KEY"]', "credentials"),
        ('"DEMO_AGENT_CONFIG"', '"VT_HOME"', "VT_HOME"),
        ('"DEMO_AGENT_CONFIG"', '"PATH"', "PATH"),
        ('folder = ".demo-agent"', 'folder = "../other"', "folder"),
        ('folder = ".demo-agent"', 'folder = "/etc"', "folder"),
        ('file = "settings.json"', 'file = "../../.ssh/id"', "file"),
        ('fields = ["model"]', 'fields = ["api_key"]', "names a secret"),
        ('programs = ["demo-agent"]', "programs = []", "programs"),
        ('programs = ["demo-agent"]', 'programs = ["/usr/bin/env"]', "plain file names"),
        ('programs = ["demo-agent"]', 'programs = ["demo-agent"]\nshell = true', "shell"),
        ("[tool.vth.harness]", "[tool.vth.other]", "other"),
        ("contract_revision = 1", "contract_revision = 9", "revision"),
    ],
)  # fmt: skip
def test_a_manifest_that_asks_for_more_or_says_too_little_is_refused(
    old: str, new: str, match: str
) -> None:
    with pytest.raises(ConfigError, match=match):
        parse_package_manifest(edited(old, new))


def test_a_harness_without_its_table_and_another_kind_with_one_are_refused() -> None:
    head = PYPROJECT.partition("[tool.vth.harness]")[0]
    with pytest.raises(ConfigError, match="harness"):
        parse_package_manifest(head)
    other = edited('kind = "harness"', 'kind = "execution"').replace(
        "vector_trading.harnesses", "vector_trading.execution"
    )
    with pytest.raises(ConfigError, match="harness"):
        parse_package_manifest(other)


# ------------------------------------------------------------------------------ the check command


def test_the_check_command_takes_a_folder_of_the_kind(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    entry = tmp_path / check_repo.FIXTURE_ENTRY["harness"]
    shutil.copytree(BASE_ENTRY, entry)
    words = ["--type", "harness", "--entry", str(entry)]
    assert check.main(words) == 0, capsys.readouterr().out
    (entry / CODE).write_text((entry / CODE).read_text() + "\nimport subprocess\n")
    assert check.main([*words, "--only", "syntax"]) == 1
    assert "SYN-LINT" in capsys.readouterr().out


def test_an_answer_that_differs_and_a_class_that_asks_for_more_fail_the_check(
    tmp_path: Path,
) -> None:
    entry = tmp_path / check_repo.FIXTURE_ENTRY["harness"]
    shutil.copytree(BASE_ENTRY, entry)
    code = (entry / CODE).read_text()
    (entry / CODE).write_text(code.replace('"--quiet"', '"--loud"'))
    found = check.run("harness", entry).findings
    assert {item.rule for item in found} == {"CON-HARNESS"}
    (entry / CODE).write_text(
        code.replace('("DEMO_AGENT_CONFIG",)', '("DEMO_AGENT_CONFIG", "DEMO_MORE")')
    )
    found = check.run("harness", entry).findings
    assert any("PKG-HAR-R3" in item.message and "DEMO_MORE" in item.message for item in found)


# -------------------------------------------------------------------------- the review and the yes


@pytest.fixture
def clicks(shelf: World, tmp_path: Path) -> Iterator[Clicks]:
    made = Clicks(load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure(), None)
    with TestClient(made.app, base_url=BASE, client=("127.0.0.1", 50000)):
        yield made


CHANGE = {"kind": "harness", "action": "install", "name": PLUGIN}


def test_only_the_paired_page_of_this_computer_changes_a_harness(
    clicks: Clicks, shelf: World
) -> None:
    """A phone, a program and an agent are refused as for a connector; the person's page is not."""
    for client, reason in ((("192.168.1.20", 50000), "not_local"), (None, "not_ui_session")):
        with TestClient(clicks.app, base_url=BASE, client=client or ("127.0.0.1", 50001)) as other:
            for kind in ("harness", "connector", "python"):
                refused_change(post(other, PREPARE, {**CHANGE, "kind": kind}), reason)
    with TestClient(clicks.app, base_url=BASE, client=("192.168.1.20", 50000)) as phone:
        refused_change(post(phone, CONFIRM, {"code": "AAAA-AAAA"}), "not_local")
    assert shelf.pip.installed(PACKAGE) is None

    with clicks.client() as ui:
        pair(ui, clicks.terminal)
        answer = post(ui, PREPARE, CHANGE)
        assert answer.status_code == 200, answer.text
        review = answer.json()["review"]
        assert (review["kind"], review["runs_code"]) == ("harness", True)
        assert review["manifest"]["sends"] == SENDS
        assert review["manifest"]["harness"]["programs"] == ["demo-agent"]
        assert review["distribution"] == PACKAGE
        assert shelf.pip.installed(PACKAGE) is None, "a review installs nothing"
        applied = post(ui, APPLY, {"confirm_id": answer.json()["confirm_id"]})
        assert applied.status_code == 200, applied.text
        clicks.jobs.run()
    done = shelf.pip.installed(PACKAGE)
    assert done is not None and done.version == "1.0.0"


def test_an_agent_cannot_change_a_harness(
    clicks: Clicks, shelf: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Also from the paired page's own session: a server that an agent started changes nothing."""
    with clicks.client() as ui:
        pair(ui, clicks.terminal)
        monkeypatch.setenv("VT_BOT_ID", "b_chat")
        monkeypatch.setenv("VT_BOT_ORIGIN", "local")
        asked = post(ui, PREPARE, CHANGE)
        assert asked.status_code != 200 and asked.json()["code"] == "FORBIDDEN"
    assert shelf.pip.installed(PACKAGE) is None


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ([('license-files = ["LICENSE", "pyproject.toml"]\n', "")], "does not ship its pyproject"),
        ([('environment = ["DEMO_AGENT_CONFIG"]\n', "")], "DEMO_AGENT_CONFIG"),
        ([("kimnt93-demo = ", "claude = ")], "claude"),
    ],
)
def test_the_check_before_the_install_refuses_what_the_review_could_not_show(
    shelf: World, changes: list[tuple[str, str]], match: str
) -> None:
    folder = f"harness/{PLUGIN}/1.0.1"
    commit = packages._commit(shelf.repo, package_files("1.0.1", folder, *changes))
    publish(shelf, catalog_line({"1.0.1": commit}, "1.0.1"), revision=2)
    result = packages._install(PACKAGE)
    assert result["status"] == "check_failed" and match in result["error"], result
    assert shelf.pip.installed(PACKAGE) is None


# ---------------------------------------------------------------------------- what of a home uses it


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return load_settings({"VT_HOME": str(tmp_path / "vt")}).ensure()


def _names(settings: Settings, name: str, **places: bool) -> None:
    """A home whose ``places`` name the harness ``name``."""

    def now() -> datetime:
        return datetime(2026, 12, 31, tzinfo=UTC)

    bots = BotStore(settings.home, now, departments=None)
    bots.ensure_father()
    bots.create("scout", name="Scout", harness=name if places.get("bot") else "claude")
    if places.get("schedule"):
        ScheduleStore(settings.home, now).add(
            "scout", "daily", prompt="go", trigger=TriggerInput(every="1h"), harness=name
        )
    if places.get("words"):
        ScheduleStore(settings.home, now).add(
            "scout", "asks", trigger=TriggerInput(every="1h"),
            prompt=f"Run `vth chat run --harness {name} hello`.",
        )  # fmt: skip
    if places.get("chat"):
        store = ChatStore(harnesses.get_db_path(settings.home))
        store.create_session(name, "m-1", "Morning notes")
        store.create_session("claude", "m-1", "Another")
    save_config(
        harnesses.get_config_path(settings.home),
        ChatConfig(
            {name: HarnessConfig(default_model="m-1")}, name if places.get("default") else "claude"
        ),
    )


def _install_claude(site: Any) -> None:  # noqa: F811
    """The plugin of the harness that the rest of the home of ``_names`` uses."""
    demo_package(site, "claude", "equitysi.claude-code")


def _remove_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    left = [entry for entry in harness_registry.entry_points() if entry.name != "demo-harness"]
    monkeypatch.setattr(harness_registry, "entry_points", lambda: left)
    harness_registry.forget()


USES = {
    "bot": ("agent", "scout"),
    "schedule": ("schedule", "scout/daily"),
    "words": ("schedule", "scout/asks"),
    "chat": ("chat", "Morning notes"),
    "default": ("default", "demo-harness"),
}
PLACES = {
    "bot": "bot scout", "schedule": "schedule scout/daily", "words": "schedule scout/asks",
    "chat": "chat Morning notes", "default": "the saved chat default",
}  # fmt: skip


@pytest.mark.parametrize("place", USES)
def test_each_place_that_names_a_harness_is_a_use_of_its_plugin(
    site: Any,  # noqa: F811
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    place: str,
) -> None:
    demo_package(site)
    _install_claude(site)
    _names(settings, "demo-harness", **{place: True})
    kind, name = USES[place]
    assert uses_of_removal(settings, "harness", "ann.demo") == [{"kind": kind, "name": name}]
    assert plugin_needs.needs(settings).needs == (), "it is installed"
    _remove_demo(monkeypatch)
    (need,) = plugin_needs.needs(settings).needs
    assert (need.kind, need.id, need.places) == ("harness", "demo-harness", (PLACES[place],))


def test_the_settings_of_a_harness_alone_do_not_count(
    site: Any,  # noqa: F811
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    demo_package(site)
    _install_claude(site)
    _names(settings, "demo-harness")
    assert uses_of_removal(settings, "harness", "ann.demo") == []
    assert stops_of_removal(settings, "harness", "ann.demo") == [
        {"kind": "harness", "name": "demo-harness"}
    ]
    _remove_demo(monkeypatch)
    assert plugin_needs.needs(settings).needs == ()


def test_the_page_names_all_that_stops_and_what_it_could_not_read(
    site: Any,  # noqa: F811
    settings: Settings,
) -> None:
    demo_package(site)
    _names(settings, "demo-harness", bot=True, schedule=True, chat=True, default=True)
    assert stops_of_removal(settings, "harness", "ann.demo") == [
        {"kind": "agent", "name": "scout"},
        {"kind": "chat", "name": "Morning notes"},
        {"kind": "default", "name": "demo-harness"},
        {"kind": "harness", "name": "demo-harness"},
        {"kind": "schedule", "name": "scout/daily"},
    ]
    harnesses.get_db_path(settings.home).write_bytes(b"not a database, but long enough to be one")
    found = uses_of_removal(settings, "harness", "ann.demo")
    assert {"kind": "unread", "name": "the chats"} in found
    assert {"kind": "agent", "name": "scout"} in found, "the others are still named"
    assert any("the chats" in line for line in plugin_needs.needs(settings).unread)


def test_nothing_uses_a_plugin_that_only_claims_the_name_of_another(
    site: Any,  # noqa: F811
    settings: Settings,
) -> None:
    """``codex`` belongs to one plugin: to remove another package that offers it stops nothing."""
    demo_package(site, "codex", "ann.demo")
    _names(settings, "codex", bot=True, chat=True, default=True)
    assert uses_of_removal(settings, "harness", "ann.demo") == []
    demo_package(site, "codex", "equitysi.codex")
    used = uses_of_removal(settings, "harness", "equitysi.codex")
    assert {"kind": "agent", "name": "scout"} in used
    assert {"kind": "default", "name": "codex"} in used


def test_a_home_that_names_a_harness_of_the_list_needs_its_plugin(
    site: Any,  # noqa: F811
    settings: Settings,
) -> None:
    _names(settings, "pi", bot=True)
    wanted = [need for need in plugin_needs.needs(settings).needs if need.id == "pi"]
    assert [need.plugin for need in wanted] == ["kimnt93/pi"]
    fine, said = plugin_needs.summary(settings)
    assert not fine and "missing kimnt93/pi (bot scout)" in said
    assert plugin_starter.sentence("harness", "pi") == (
        "The harness 'pi' is in the plugin 'kimnt93/pi'. Run: vth plugins install kimnt93/pi"
    )
