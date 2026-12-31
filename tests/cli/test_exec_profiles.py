"""``vth exec profiles`` and an execution profile as a plugin, as they are typed (Spec 44 section
7). The home is a scratch folder and the catalog a ``file://`` repository; no order is sent or
planned, and nothing opens a socket."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.commands import connectors as connectors_cli
from vector_trading.cli.main import app
from vector_trading.services.bots.store import BotStore
from vector_trading.services.execution.profiles import store

sys.path.append(str(Path(__file__).parents[1] / "python"))

from test_exec_profile_file import FUTURES
from test_plugin_datasets import vendor  # noqa: F401
from test_plugin_exec_profiles import ID, folder, held, publish
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_release_install import Community, community  # noqa: F401
from test_plugin_versions_python import world  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]
SECOND = FUTURES.replace("version: 1.0.0", "version: 1.1.0").replace("pace: 1m", "pace: 2m")
Vth = Callable[..., tuple[int, dict[str, Any], str]]


@pytest.fixture
def vth(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Vth:
    """``vth exec profiles <argv>`` typed by a person on their own terminal."""
    monkeypatch.setenv("VT_HOME", str(tmp_path / "another"))  # --home is the one that counts
    monkeypatch.setattr(runner, "_typed_local", lambda _forms: True)
    monkeypatch.setattr(connectors_cli, "_can_prompt", lambda _env: True)

    def run(*argv: str, input: str | None = None) -> tuple[int, dict[str, Any], str]:
        words = ["exec", "profiles", *argv, "--json", "--home", str(tmp_path / "home")]
        done = CliRunner().invoke(app, words, input=input)
        said = done.stdout[done.stdout.index("{") :]
        assert not (tmp_path / "another").exists()
        return done.exit_code, json.loads(said), done.stderr

    return run


def _file(tmp_path: Path, text: str = FUTURES) -> str:
    path = tmp_path / "mine.yaml"
    path.write_bytes(text.encode())
    return str(path)


# ------------------------------------------------------------------------------- the own ones


def test_save_list_show_and_remove(vth: Vth, tmp_path: Path) -> None:
    assert vth("list")[1]["data"] == {"items": []}
    code, doc, err = vth("save", _file(tmp_path))
    assert code == 0, err
    first = doc["data"]
    assert (first["status"], first["id"], first["version"], first["source"]) == (
        "saved", "local/futures-even", "1.0.0", "own",
    )  # fmt: skip
    path = tmp_path / "home/execution-profiles/local/futures-even/1.0.0.yaml"
    assert path.read_bytes() == FUTURES.encode()
    assert vth("save", _file(tmp_path))[1]["data"]["status"] == "unchanged"
    assert vth("save", "-", input=SECOND)[1]["data"]["versions"] == ["1.1.0", "1.0.0"]

    rows = vth("list")[1]["data"]["items"]
    assert [(row["id"], row["version"], row["valid"], row["used_by"]) for row in rows] == [
        ("local/futures-even", "1.1.0", True, []), ("local/futures-even", "1.0.0", True, []),
    ]  # fmt: skip
    old = vth("show", "futures-even@1.0.0")[1]["data"]
    new = vth("show", "local/futures-even")[1]["data"]
    assert [doc["file"]["timing"]["pace"] for doc in (old, new)] == ["1m", "2m"]
    assert (len(old["rules"]), {row["kind"] for row in old["rules"]}) == (14, {"hard", "aim"})
    assert old["sha256"] == first["sha256"] and old["versions"] == ["1.1.0", "1.0.0"]

    gone = vth("remove", "futures-even@1.0.0")[1]["data"]
    assert (gone["status"], gone["removed"], gone["versions"]) == ("removed", ["1.0.0"], ["1.1.0"])
    assert vth("show", "futures-even@1.0.0")[0] == 1
    assert vth("remove", "local/futures-even")[1]["data"]["removed"] == ["1.1.0"]
    assert vth("list")[1]["data"] == {"items": []}


def test_a_stored_version_is_not_saved_again_with_another_pace(vth: Vth, tmp_path: Path) -> None:
    vth("save", _file(tmp_path))
    code, doc, _err = vth("save", _file(tmp_path, FUTURES.replace("pace: 1m", "pace: 2m")))
    assert (code, doc["error"]["code"]) == (1, "EXEC_PROFILE_INVALID")
    assert doc["error"]["details"]["field"] == "version"
    assert "a stored version never changes" in doc["error"]["message"]
    assert vth("show", "futures-even")[1]["data"]["file"]["timing"]["pace"] == "1m"


@pytest.mark.parametrize("command", ["check", "save"])
def test_a_file_without_a_field_is_refused_and_nothing_is_stored(
    vth: Vth, tmp_path: Path, command: str
) -> None:
    file = _file(tmp_path, FUTURES.replace("  at_end: last-order\n", ""))
    code, doc, _err = vth(command, file)
    assert (code, doc["error"]["code"]) == (1, "EXEC_PROFILE_INVALID")
    assert doc["error"]["details"] == {
        "field": "timing.at_end", "allowed": "last-order, cancel or leave",
    }  # fmt: skip
    assert not list((tmp_path / "home").rglob("*.yaml"))


def test_a_check_shows_the_rules_and_stores_nothing(vth: Vth, tmp_path: Path) -> None:
    for asked in (vth("check", _file(tmp_path)), vth("check", "-", input=FUTURES)):
        code, doc, _err = asked
        assert (code, doc["data"]["status"], doc["data"]["id"]) == (0, "valid", None)
        assert len(doc["data"]["rules"]) == 14
    assert vth("list")[1]["data"] == {"items": []}
    code, doc, _err = vth("check", str(tmp_path / "missing.yaml"))
    assert (code, doc["error"]["code"]) == (1, "CONFIG_ERROR")


def test_the_text_for_a_person_names_every_rule(vth: Vth, tmp_path: Path) -> None:
    vth("save", _file(tmp_path))
    words = ["exec", "profiles", "show", "futures-even", "--home", str(tmp_path / "home")]
    done = CliRunner().invoke(app, words, env={"COLUMNS": "200"})
    assert done.exit_code == 0, done.output
    for part in ("execution profile", "timing.at_end", "hard", "aim", "a run never breaks it"):
        assert part in done.stdout
    words[2:4] = ["list"]
    listed = CliRunner().invoke(app, words, env={"COLUMNS": "200"}).stdout
    assert "local/futures-even" in listed and "Execution profile" in listed


def test_a_changed_file_is_listed_as_one_that_cannot_be_used(vth: Vth, tmp_path: Path) -> None:
    vth("save", _file(tmp_path))
    vth("save", _file(tmp_path, SECOND))
    path = tmp_path / "home/execution-profiles/local/futures-even/1.1.0.yaml"
    path.write_text(SECOND.replace("pace: 2m", "pace: 3m"))
    code, doc, _err = vth("list")
    rows = [(row["version"], row["valid"]) for row in doc["data"]["items"]]
    assert (code, rows) == (0, [("1.1.0", False), ("1.0.0", True)])
    assert "was changed after it was stored" in doc["data"]["items"][0]["problem"]
    assert len(doc["warnings"]) == 1 and "local/futures-even@1.1.0" in doc["warnings"][0]
    # it is not used, and 1.0.0 does not take its place
    code, doc, _err = vth("show", "futures-even")
    assert (code, doc["error"]["code"]) == (1, "EXEC_PROFILE_INVALID")


def test_a_removal_names_what_uses_it_and_asks(
    vth: Vth, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vth("save", _file(tmp_path))
    planted = (store.Use("account", "paper-1", "1.0.0"), store.Use("strategy", "even", "1.0.0"))
    monkeypatch.setattr(store, "uses", lambda *_args: planted)
    code, doc, err = vth("remove", "futures-even", input="n\n")
    assert (code, doc["error"]["code"]) == (4, "CANCELLED")
    assert "account paper-1 (version 1.0.0)" in err and "strategy even (version 1.0.0)" in err
    assert "their next order is refused" in err
    assert vth("show", "futures-even")[0] == 0
    code, doc, err = vth("remove", "futures-even", "--yes")
    assert (code, [use["name"] for use in doc["data"]["used_by"]]) == (0, ["paper-1", "even"])
    assert "paper-1" in err


# ------------------------------------------------------------------------------- the catalog


def _plugins(*argv: str) -> tuple[int, dict[str, Any], str]:
    done = CliRunner().invoke(app, ["plugins", *argv, "--json"])
    return done.exit_code, json.loads(done.stdout), done.output


def test_install_update_an_old_version_pin_and_remove(community: Community) -> None:  # noqa: F811
    publish(community, "1.0.0")
    code, _doc, said = _plugins("install", ID)
    assert code == 0, said
    first = held(community)
    publish(community, "1.0.0", "1.0.5", "1.1.2")
    assert _plugins("update", ID)[1]["data"]["after"]["version"] == "1.1.2"
    assert _plugins("install", ID, "--version", "1.0.5")[0] == 0
    assert first.items() <= held(community).items()

    def shown(*argv: str) -> dict[str, Any]:
        done = CliRunner().invoke(app, ["exec", "profiles", *argv, "--json"])
        assert done.exit_code == 0, done.output
        found: dict[str, Any] = json.loads(done.stdout)["data"]
        return found

    rows = [(row["id"], row["version"], row["source"]) for row in shown("list")["items"]]
    assert rows == [(ID, v, "catalog") for v in ("1.1.2", "1.0.5", "1.0.0")]
    assert shown("show", ID)["version"] == "1.1.2"
    assert _plugins("pin", ID, "1.0.0")[0] == 0
    assert shown("show", ID)["version"] == "1.0.0"
    assert _plugins("update", ID)[0] == 1
    # the page of the plugin and this command say the same of a version
    entry = _plugins("entry", ID, "--version", "1.0.5")[1]["data"]["execution_profile"]
    here = shown("show", f"{ID}@1.0.5")
    assert entry == {"file": here["file"], "rules": here["rules"]}
    assert _plugins("remove", ID)[0] == 0
    assert shown("list") == {"items": []} and not folder(community).exists()


# ------------------------------------------------------------------------------- who may


def _child(home: Path, *argv: str, bot: str | None, stdin: str = "") -> dict[str, Any]:
    """``vth`` as a program or a bot starts it: a child process without a terminal."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env |= {"PYTHONPATH": str(ROOT), "VT_HOME": str(home)} | ({"VT_BOT_ID": bot} if bot else {})
    done = subprocess.run(
        [sys.executable, "-m", "vector_trading.cli.main", *argv, "--json"],
        env=env, input=stdin, capture_output=True, text=True, check=False, timeout=60,
    )  # fmt: skip
    found: dict[str, Any] = json.loads(done.stdout)
    return found


@pytest.mark.parametrize("bot", ["analyst", "father", None])
def test_a_bot_and_a_program_may_list_and_may_not_save(tmp_path: Path, bot: str | None) -> None:
    home = tmp_path / "home"
    home.mkdir()
    bots = BotStore(home, lambda: datetime(2026, 11, 22, tzinfo=UTC))
    bots.ensure_father()
    bots.create("analyst", name="Analyst", platform_access="read")
    file = _file(tmp_path)
    assert _child(home, "exec", "profiles", "list", bot=bot)["data"] == {"items": []}
    checked = _child(home, "exec", "profiles", "check", "-", bot=bot, stdin=FUTURES)
    assert checked["data"]["status"] == "valid"
    for argv, stdin in (
        (("save", "-"), FUTURES), (("save", file), ""), (("remove", "futures-even"), ""),
        (("check", file), ""),
    ):  # fmt: skip
        assert not _child(home, "exec", "profiles", *argv, bot=bot, stdin=stdin)["ok"], argv
    assert not (home / "execution-profiles").exists()
