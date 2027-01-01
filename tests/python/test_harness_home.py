"""The home folder of a harness: set in harnesses.json or by ``VT_<NAME>_HOME``, searched for the
program when nothing else finds it, and given to the harness process (Spec 29 section 3 rule 6)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from tests.python.fake_harness_plugin import NAMES, made_harnesses
from tests.python.test_exec_plugins_namespace import Site
from tests.python.test_harness_registry import DEMO, demo_package, site
from vector_trading.services.chat import (
    ChatConfig,
    HarnessConfig,
    detect_harness,
    get_driver,
    harness_environment,
    list_harnesses,
    load_config,
    save_config,
    update_harness_config,
)
from vector_trading.services.chat.harnesses import home_candidates, home_variable_name

__all__ = ["made_harnesses", "site"]

pytestmark = pytest.mark.usefixtures("made_harnesses")

DEMO_HOME = 'class Demo(ChatHarness):\n    home_variable = "DEMO_HOME"'


@pytest.fixture(autouse=True)
def no_ambient_harness(
    made_harnesses: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Path:
    """An empty PATH and home, so no harness of the machine is found by itself."""
    empty = tmp_path / "empty-path"
    empty.mkdir()
    fake_home = tmp_path / "fake-home"
    fake_home.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("HOME", str(fake_home))
    for name in ("CLAUDE", "CODEX", "AGY", "QWEN"):
        monkeypatch.delenv(f"VT_{name}_HOME", raising=False)
    return tmp_path


def _program(folder: Path, name: str = "claude") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text("#!/bin/sh\necho 1.2.3\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_the_variable_name_follows_the_harness_name() -> None:
    assert home_variable_name("claude") == "VT_CLAUDE_HOME"
    assert home_variable_name("oh-my-pi") == "VT_OH_MY_PI_HOME"


def test_nothing_found_without_a_home(no_ambient_harness: Path) -> None:
    path, _ = detect_harness(get_driver("claude"), None)
    assert path is None


def test_the_program_inside_the_configured_home_is_found(no_ambient_harness: Path) -> None:
    home = no_ambient_harness / "tools" / "claude-home"
    program = _program(home / "local")
    path, _ = detect_harness(get_driver("claude"), HarnessConfig(home=str(home)))
    assert path is not None
    assert Path(path).resolve() == program.resolve()


def test_the_variable_beats_the_file(
    no_ambient_harness: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file_home = no_ambient_harness / "from-file"
    _program(file_home / "bin")
    env_home = no_ambient_harness / "from-env"
    program = _program(env_home / "bin")
    monkeypatch.setenv("VT_CLAUDE_HOME", str(env_home))
    path, _ = detect_harness(get_driver("claude"), HarnessConfig(home=str(file_home)))
    assert path is not None
    assert Path(path).resolve() == program.resolve()


def test_a_configured_path_still_wins(no_ambient_harness: Path) -> None:
    home = no_ambient_harness / "home"
    _program(home / "bin")
    own = _program(no_ambient_harness / "own")
    path, _ = detect_harness(get_driver("claude"), HarnessConfig(path=str(own), home=str(home)))
    assert path is not None
    assert Path(path).resolve() == own.resolve()


def test_a_missing_home_folder_finds_nothing(no_ambient_harness: Path) -> None:
    path, _ = detect_harness(
        get_driver("claude"), HarnessConfig(home=str(no_ambient_harness / "nope"))
    )
    assert path is None


def test_candidates_cover_the_usual_places(tmp_path: Path) -> None:
    names = {str(p.relative_to(tmp_path)) for p in home_candidates(["claude"], tmp_path)}
    assert {"bin/claude", "local/claude", ".local/bin/claude", "claude"} <= names


def test_the_home_goes_to_the_harness_process(
    no_ambient_harness: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert harness_environment("claude", None) == {}
    cfg = HarnessConfig(home="/opt/c")
    assert harness_environment("claude", cfg) == {"CLAUDE_CONFIG_DIR": "/opt/c"}
    assert harness_environment("codex", HarnessConfig(home="/opt/x")) == {"CODEX_HOME": "/opt/x"}
    # a harness without a known settings variable gets nothing
    assert harness_environment("qwen", HarnessConfig(home="/opt/q")) == {}
    monkeypatch.setenv("VT_CODEX_HOME", "/srv/codex")
    assert harness_environment("codex", None) == {"CODEX_HOME": "/srv/codex"}


def test_the_home_of_a_plugin_goes_into_the_variable_that_it_declares(
    site: Site, no_ambient_harness: Path
) -> None:
    home = no_ambient_harness / "own"
    program = _program(home / "bin", "demo-agent")
    declared = DEMO.replace("class Demo(ChatHarness):", DEMO_HOME)
    demo_package(site, source=declared)
    cfg = HarnessConfig(home=str(home))
    assert harness_environment("demo-harness", None) == {}
    assert harness_environment("demo-harness", cfg) == {"DEMO_HOME": str(home)}
    assert detect_harness(get_driver("demo-harness"), cfg)[0] == str(program.resolve())
    demo_package(site, "other-harness", "bob.other")
    assert harness_environment("other-harness", cfg) == {}


def test_home_is_stored_and_listed(no_ambient_harness: Path) -> None:
    home = no_ambient_harness / "h"
    _program(home / "bin")
    config_path = no_ambient_harness / "chat" / "harnesses.json"
    info = update_harness_config(config_path, "claude", home=str(home))
    assert info.detected is True
    assert load_config(config_path).harnesses["claude"].home == str(home)
    rows = {h.name: h for h in list_harnesses(load_config(config_path))}
    assert rows["claude"].status == "ready"
    # an empty value removes the setting
    update_harness_config(config_path, "claude", home="")
    assert load_config(config_path).harnesses["claude"].home is None


def test_a_file_without_home_keeps_its_old_shape() -> None:
    cfg = ChatConfig(harnesses={"claude": HarnessConfig(path="/bin/claude")})
    assert "home" not in cfg.to_dict()["harnesses"]["claude"]


def test_a_saved_home_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "harnesses.json"
    save_config(path, ChatConfig(harnesses={"codex": HarnessConfig(home="/opt/codex")}))
    assert load_config(path).harnesses["codex"].home == "/opt/codex"
    assert os.path.exists(path)


def test_harness_home_is_refused_when_no_person_typed_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Like ``--path``, it chooses a program vth runs: a caller that is not a person's terminal is refused."""
    import json

    from typer.testing import CliRunner

    from vector_trading.cli.main import app

    monkeypatch.setattr("sys.argv", ["pytest"])
    result = CliRunner().invoke(
        app,
        [
            "chat",
            "harnesses",
            "set",
            "claude",
            "--harness-home",
            "/opt/x",
            "--home",
            str(tmp_path),
            "--json",
        ],
    )
    envelope = json.loads(result.stdout)
    assert envelope["ok"] is False
    assert envelope["error"]["code"] == "CONFIG_ERROR"
    assert "/opt/x" not in json.dumps(envelope)


# ---- the provider fields of a row (UX-08i) ------------------------------------------------------


def test_every_row_carries_its_provider_id_state_and_colour(no_ambient_harness: Path) -> None:
    from vector_trading.services.chat.harness_meta import STATES

    home = no_ambient_harness / "vt"
    rows = [h.to_dict() for h in list_harnesses(ChatConfig(), {}, home)]
    assert [r["provider_id"] for r in rows] == list(NAMES)
    for row in rows:
        assert row["state"] in STATES and row["color"] == f"harness.{row['name']}"
        assert row["state"] == "not-installed"  # nothing is on PATH here
        assert row["hint"].startswith(f"Not found on this computer: install {row['name']}")
        assert (row["models"], row["models_source"], row["efforts"]) == ([], "none", [])
    assert "provider_id" not in list_harnesses(ChatConfig())[0].to_dict()  # no home: as before


def test_a_found_claude_lists_its_fixed_models_and_efforts(no_ambient_harness: Path) -> None:
    home = no_ambient_harness / "h"
    _program(home / "bin")
    config_path = no_ambient_harness / "vt" / "chat" / "harnesses.json"
    info = update_harness_config(config_path, "claude", home=str(home)).to_dict()
    assert (info["state"], info["hint"], info["models_source"]) == ("ready", None, "static")
    assert [m["id"] for m in info["models"]][:2] == ["fable", "opus"]
    assert sum(m["is_default"] for m in info["models"]) == 1
    assert "high" in info["efforts"] and info["default_effort"] == ""


def test_a_turn_that_failed_for_its_sign_in_reads_needs_login() -> None:
    from vector_trading.services.chat.harness_meta import state_of

    sentence = "Devin is not logged in. Run 'devin auth login' to authenticate."
    signs = frozenset({sentence})
    assert state_of("ready", {"ok": False, "message": sentence}, signs) == "needs-login"
    assert state_of("ready", {"ok": False, "message": sentence}) == "ready"
    assert state_of("ready", {"ok": False, "message": "Harness 'devin' failed"}, signs) == "ready"
    assert state_of("ready", {"ok": True, "message": None}, signs) == "ready"
    assert state_of("disabled", None) == "ready"
    assert state_of("no_plugin", None) == state_of("not_detected", None) == "not-installed"


def test_the_sentence_of_a_sign_in_is_the_one_that_the_class_declares(
    no_ambient_harness: Path,
) -> None:
    home = no_ambient_harness / "vt"
    sentence = "Devin is not logged in. Run 'devin auth login' to authenticate."
    _program(no_ambient_harness / "h" / "bin", "devin")
    config = ChatConfig({"devin": HarnessConfig(home=str(no_ambient_harness / "h"))})
    last = {"ok": False, "at": "2026-12-31T00:00:00Z", "code": "CONFIG_ERROR", "message": sentence}
    (row,) = [r for r in list_harnesses(config, {"devin": last}, home) if r.name == "devin"]
    shown = row.to_dict()
    assert shown["state"] == "needs-login"
    assert shown["hint"] == "Sign in on this PC: devin auth login"


def test_the_default_effort_is_stored_checked_and_removed(no_ambient_harness: Path) -> None:
    from vector_trading.errors import ConfigError
    from vector_trading.services.chat.harness_meta import check_effort

    home = no_ambient_harness / "h"
    _program(home / "bin")
    vt = no_ambient_harness / "vt"
    config_path = vt / "chat" / "harnesses.json"
    update_harness_config(config_path, "claude", home=str(home))
    check_effort(vt, "claude", "high")
    with pytest.raises(ConfigError, match="no effort 'turbo'"):
        check_effort(vt, "claude", "turbo")
    check_effort(vt, "qwen", "anything")  # no known list: the harness judges it
    info = update_harness_config(config_path, "claude", effort="high")
    assert info.to_dict()["default_effort"] == "high"
    assert load_config(config_path).harnesses["claude"].default_effort == "high"
    with pytest.raises(ConfigError, match="--effort"):
        update_harness_config(config_path, "claude", effort="-x")
    update_harness_config(config_path, "claude", effort="")
    assert "default_effort" not in load_config(config_path).to_dict()["harnesses"]["claude"]
