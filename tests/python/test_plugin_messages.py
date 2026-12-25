"""What the plugin commands tell a person to do next: the two commands of a page that has another
name at its address, the way back to an older version, and where the pages are that ``vth plugins
list`` leaves out. Every command that a text names is run as it stands there.

The addresses are the ``file://`` repositories of ``test_plugin_address``. No network.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest
from test_plugin_address import (
    PAGE,
    SHARED,
    Files,
    Machine,
    _ok,
    _refused,
    _write,
    machine,  # noqa: F401
)
from test_plugin_datasets import vendor  # noqa: F401
from test_plugin_manager import _git, git_home  # noqa: F401
from test_plugin_versions_python import _commit
from typer.testing import CliRunner

from vector_trading.cli.main import app
from vector_trading.services import plugin_js_update

OLD, NEW = PAGE.id, "kimnt93/new-demo"


@pytest.fixture
def box(machine: Machine) -> Machine:  # noqa: F811
    return machine


def _renamed(version: str, name: str = "new-demo") -> Files:
    files = PAGE.source(version)
    manifest = json.loads(files["src/vth-plugin.json"])
    return {**files, "src/vth-plugin.json": json.dumps({**manifest, "name": name})}


def _commands(said: str) -> list[list[str]]:
    """The ``vth plugins`` command lines of a message, each as the words a shell makes of it."""
    lines = re.findall(r"vth plugins (.+?)(?= and then vth| or vth|\"|$)", said)
    return [shlex.split(line) for line in lines]


def _message(box: Machine, *args: str) -> str:
    """What the refused command says; nothing was installed, removed or changed."""
    _refused(box, *args)
    done = CliRunner().invoke(app, ["plugins", *args, "--json"])
    return str(json.loads(done.stdout)["error"]["message"])


def _installed() -> dict[str, str]:
    return {row["plugin_id"]: row["current"] for row in _ok("js-list")[0]["installed"]}


@pytest.mark.parametrize("command", ["update", "js-update"])
@pytest.mark.parametrize("folder", ["", "pages/demo"], ids=["root", "folder"])
def test_a_page_with_another_name_at_its_address_names_the_two_commands(
    box: Machine, command: str, folder: str
) -> None:
    prefix = f"{folder}/" if folder else ""
    repo = box.repository(PAGE.url)
    at = ["--url", PAGE.url, *(["--folder", folder] if folder else [])]
    _commit(repo, {prefix + name: text for name, text in PAGE.source("1.0.0").items()})
    assert _git(repo, "tag", f"{prefix}v1.0.0").returncode == 0
    _ok("install", *at)
    commit = _commit(repo, {prefix + name: text for name, text in _renamed("1.0.1").items()})
    assert _git(repo, "tag", f"{prefix}v1.0.1").returncode == 0
    said = _message(box, command, OLD)
    assert said.startswith(f"{PAGE.url} at {commit} holds the plugin 'new-demo', not demo. ")
    remove, install = _commands(said)
    assert (remove, install) == (["remove", OLD], ["install", NEW, *at])
    assert _installed() == {OLD: "1.0.0"}
    _ok(*remove)
    _ok(*install)
    assert _installed() == {NEW: "1.0.1"}


def test_the_install_line_keeps_the_version_or_the_commit_a_person_named(box: Machine) -> None:
    repo = box.repository(PAGE.url)
    _commit(repo, PAGE.source("1.0.0"))
    assert _git(repo, "tag", "v1.0.0").returncode == 0
    _ok("install", "--url", PAGE.url)
    commit = _commit(repo, _renamed("1.0.1"))
    assert _git(repo, "tag", "v1.0.1").returncode == 0
    _commit(repo, _renamed("1.0.2"))
    for tag in ("v1.0.2", "yanked/v1.0.2"):
        assert _git(repo, "tag", tag).returncode == 0
    named = {
        ("--version", "1.0.1"): "1.0.1",
        ("--commit", commit): "1.0.1",
        ("--version", "1.0.2", "--allow-yanked"): "1.0.2",
    }
    for more, version in named.items():
        remove, install = _commands(_message(box, "update", OLD, *more))
        assert install == ["install", NEW, "--url", PAGE.url, *more]
        _ok(*remove)
        _ok(*install)
        assert _installed() == {NEW: version}
        _ok("remove", NEW)
        _ok("install", "--url", PAGE.url, "--version", "1.0.0")


def test_a_renamed_page_of_a_local_folder_names_the_two_commands(
    box: Machine, tmp_path: Path
) -> None:
    work = _write(tmp_path / "my work", PAGE.source("1.0.0"))
    _ok("install", OLD, "--path", str(work))
    _write(work, _renamed("1.0.1"))
    remove, install = _commands(_message(box, "update", OLD))
    assert (remove, install) == (["remove", OLD], ["install", NEW, "--path", str(work)])
    _ok(*remove)
    _ok(*install)
    assert _installed() == {NEW: "1.0.1"}


def test_a_folder_that_states_its_plugin_names_no_command_that_would_be_refused(
    box: Machine,
) -> None:
    """In ``page/kimnt93/demo`` a page is called ``demo``: no install takes another name there. The
    message of a page in a folder of any other name has the commands, so the two are told apart."""
    for folder, commands in (("page/kimnt93/demo", 0), ("pages/demo", 2)):
        url = SHARED if commands == 0 else PAGE.url
        repo = box.repository(url)
        _commit(repo, {f"{folder}/{name}": text for name, text in PAGE.source("1.0.0").items()})
        _ok("install", OLD, "--url", url, "--folder", folder)
        _commit(repo, {f"{folder}/{name}": text for name, text in _renamed("1.0.1").items()})
        said = _message(box, "update", OLD)
        assert "holds the plugin 'new-demo', not demo" in said
        assert len(_commands(said)) == commands
        _ok("remove", OLD)


def test_an_address_in_the_message_has_no_login(
    box: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check of an address refuses one with a login before anything is read; without that check
    the message still leaves it out."""
    repo = box.repository(PAGE.url)
    _commit(repo, PAGE.source("1.0.0"))
    _ok("install", "--url", PAGE.url)
    _commit(repo, _renamed("1.0.1"))
    (record,) = (box.tmp / "js").rglob("install.json")
    login = "someone:not-a-token"
    secret = PAGE.url.replace("//", f"//{login}@")
    record.write_text(record.read_text().replace(PAGE.url, secret))
    box.pip.repos[secret] = repo
    monkeypatch.setattr(plugin_js_update, "_check_url", lambda url: url)
    said = _message(box, "update", OLD)
    assert "someone" not in said and "not-a-token" not in said
    assert _commands(said)[1] == ["install", NEW, "--url", PAGE.url]


@pytest.mark.parametrize("command", ["update", "js-update"])
def test_an_older_version_at_the_source_names_the_option_of_the_typed_command(
    box: Machine, command: str
) -> None:
    repo = box.repository(PAGE.url)
    _commit(repo, PAGE.source("1.0.1"))
    _ok("install", "--url", PAGE.url)
    _commit(repo, PAGE.source("1.0.0"))
    said = _message(box, command, OLD)
    assert "holds 1.0.0, which is older than 1.0.1" in said
    lines = {words[0]: words for words in _commands(said)}
    assert lines == {
        "update": ["update", OLD, "--version", "1.0.0"],
        "js-update": ["js-update", OLD, "--to", "1.0.0"],
    }
    assert _installed() == {OLD: "1.0.1"}
    _ok(*lines[command])
    assert _installed() == {OLD: "1.0.0"}


def _text(*args: str) -> str:
    done = CliRunner().invoke(app, ["plugins", *args])
    assert done.exit_code == 0, done.output
    return done.stdout


def test_the_list_ends_with_the_number_of_pages_and_the_command_that_lists_them(
    box: Machine, tmp_path: Path
) -> None:
    empty, document = _text("list"), _ok("list")[0]
    assert "js-list" not in empty
    for count, line in ((1, "1 page is installed"), (2, "2 pages are installed")):
        name = f"page-{count}"
        work = _write(tmp_path / name, _renamed("1.0.0", name))
        _ok("install", f"kimnt93/{name}", "--path", str(work))
        said = _text("list")
        assert said == f"{empty.rstrip()}\n\n{line}: vth plugins js-list\n"
        assert _ok("list")[0] == document, "the JSON says nothing of it"
        (words,) = _commands(said.splitlines()[-1])
        rows = _text(*words)
        assert [f"kimnt93/page-{n}" in rows for n in (1, 2)] == [True, count == 2]
