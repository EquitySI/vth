"""``compose.harness.example.yaml``: the harness programs of the host mounted read-only, their state
folders read-write, every path from a variable that must be set (docs/docker.md)."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "compose.harness.example.yaml"

PROGRAMS = {
    "VT_HARNESS_CLAUDE_BIN": "/usr/local/bin/claude",
    "VT_HARNESS_AGY_BIN": "/usr/local/bin/agy",
}
#: Codex needs the files beside its program, so its whole release folder is mounted.
PROGRAM_DIRS = {"VT_HARNESS_CODEX_DIR": "/opt/codex"}
# paths inside the container, whose HOME is /tmp (compose.yaml)
STATE_DIRS = {
    "VT_HARNESS_CLAUDE_DIR": "/tmp/.claude",  # noqa: S108
    "VT_HARNESS_GEMINI_DIR": "/tmp/.gemini",  # noqa: S108
}
VARIABLES = {**PROGRAMS, **PROGRAM_DIRS, **STATE_DIRS}
#: Codex's ``bwrap`` once more, at the path that Ubuntu's AppArmor profile names: file in the folder, target.
CODEX_BWRAP = ("codex-resources/bwrap", "/usr/bin/bwrap")
#: Off in the example: a person names a folder for it and uncomments the mount.
CODEX_STATE = ("VT_HARNESS_CODEX_STATE_DIR", "/tmp/.codex")  # noqa: S108


def _mounts(text: str | None = None) -> list[dict[str, Any]]:
    doc = yaml.safe_load(text or EXAMPLE.read_text(encoding="utf-8"))
    assert isinstance(doc, dict)
    assert list(doc["services"]) == ["app"]
    assert list(doc["services"]["app"]) == ["volumes"]
    volumes = doc["services"]["app"]["volumes"]
    assert isinstance(volumes, list)
    return volumes


def test_every_mount_is_a_bind_from_one_required_variable() -> None:
    by_target = {m["target"]: m for m in _mounts()}
    assert sorted(by_target) == sorted([*VARIABLES.values(), CODEX_BWRAP[1]])
    for variable, target in VARIABLES.items():
        mount = by_target[target]
        assert mount["type"] == "bind"
        assert mount["source"].startswith("${" + variable + ":?")
        assert variable in mount["source"].split(":?", 1)[1]


def test_programs_are_read_only_and_state_folders_writable() -> None:
    by_target = {m["target"]: m for m in _mounts()}
    for target in (*PROGRAMS.values(), *PROGRAM_DIRS.values(), CODEX_BWRAP[1]):
        assert by_target[target]["read_only"] is True
    for target in STATE_DIRS.values():
        assert by_target[target].get("read_only", False) is False


def test_codex_is_mounted_as_a_folder_where_its_plugin_finds_it() -> None:
    """The plugin of codex declares this path as a place of its program."""
    [mount] = [m for m in _mounts() if m["target"] == PROGRAM_DIRS["VT_HARNESS_CODEX_DIR"]]
    assert "folder" in mount["source"]
    assert Path(mount["target"]) / "bin" / "codex" == Path("/opt/codex/bin/codex")


def test_the_bwrap_of_codex_is_also_where_apparmor_looks_for_it() -> None:
    """Both mounts come from the one variable, so they are of the same release."""
    by_target = {m["target"]: m for m in _mounts()}
    file, target = CODEX_BWRAP
    folder = by_target[PROGRAM_DIRS["VT_HARNESS_CODEX_DIR"]]["source"]
    assert by_target[target]["type"] == "bind"
    assert by_target[target]["source"] == f"{folder}/{file}"


def test_the_state_folder_of_codex_is_a_comment_that_becomes_a_mount() -> None:
    """A default would mount a person's own sign-in; uncommented it is a mount like the others."""
    variable, target = CODEX_STATE
    text = EXAMPLE.read_text(encoding="utf-8")
    assert target not in {m["target"] for m in _mounts()}
    head, services = text.split("\nservices:", 1)
    services = re.sub(r"^      # (- type:|  source:|  target:)", r"      \1", services, flags=re.M)
    [mount] = [m for m in _mounts(f"{head}\nservices:{services}") if m["target"] == target]
    assert mount["type"] == "bind"
    assert mount["source"].startswith("${" + variable + ":?")
    assert mount.get("read_only", False) is False


def test_the_guide_names_every_variable_and_the_sign_in_of_codex() -> None:
    docs = (ROOT / "docs" / "docker.md").read_text(encoding="utf-8")
    env = (ROOT / ".env.example").read_text(encoding="utf-8")
    for variable in (*VARIABLES, CODEX_STATE[0]):
        assert f"`{variable}`" in docs, variable
        assert f"# {variable}=" in env, variable
    for words in (*CODEX_BWRAP, CODEX_STATE[1], "docker exec -it vth /opt/codex/bin/codex login"):
        assert words in docs, words
    assert "exec -it vth codex" not in docs, "codex is not on the PATH of the container"


def test_the_example_lifts_no_profile_and_says_what_codex_needs() -> None:
    """The choice weakens the container, so it is a person's own (docs/docker.md)."""
    services = EXAMPLE.read_text(encoding="utf-8").split("\nservices:", 1)[1]
    assert "security_opt" not in services
    assert "privileged" not in services
    docs = (ROOT / "docs" / "docker.md").read_text(encoding="utf-8")
    for words in ("seccomp=unconfined", "apparmor=unconfined", "danger-full-access"):
        assert words in docs


def test_the_example_names_no_host_path() -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    for word in ("/home/", "${HOME}", "~/", "docker.sock", ".ssh", ".aws", "keyring"):
        assert word not in text.split("\nservices:", 1)[1], word


def _compose() -> list[str]:
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("docker is not installed")
    probe = subprocess.run(
        [docker, "compose", "version"], capture_output=True, text=True, check=False
    )
    if probe.returncode != 0:
        pytest.skip("docker compose is not installed")
    return [docker, "compose"]


def _config(tmp_path: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    env_file = tmp_path / "empty.env"
    env_file.write_text("", encoding="utf-8")
    base = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    return subprocess.run(
        [
            *_compose(),
            "--env-file",
            str(env_file),
            "-f",
            "compose.yaml",
            "-f",
            "compose.harness.example.yaml",
            "config",
            "--format",
            "json",
        ],
        cwd=ROOT,
        env={**base, **env},
        capture_output=True,
        text=True,
        check=False,
    )


def _host_paths(tmp_path: Path) -> dict[str, str]:
    paths: dict[str, str] = {}
    for variable in PROGRAMS:
        program = tmp_path / variable.lower()
        program.write_text("", encoding="utf-8")
        paths[variable] = str(program)
    for variable in (*STATE_DIRS, *PROGRAM_DIRS):
        folder = tmp_path / variable.lower()
        folder.mkdir()
        paths[variable] = str(folder)
    return paths


def test_compose_renders_the_documented_mounts(tmp_path: Path) -> None:
    paths = _host_paths(tmp_path)
    done = _config(tmp_path, paths)
    assert done.returncode == 0, done.stderr
    app = json.loads(done.stdout)["services"]["app"]
    by_target = {v["target"]: v for v in app["volumes"]}
    for variable, target in VARIABLES.items():
        mount = by_target[target]
        assert mount["type"] == "bind"
        assert mount["source"] == paths[variable]
        assert mount.get("read_only", False) is (variable not in STATE_DIRS)
    file, target = CODEX_BWRAP
    assert by_target[target]["source"] == f"{paths['VT_HARNESS_CODEX_DIR']}/{file}"
    assert by_target[target]["read_only"] is True
    assert by_target["/vth"]["source"].endswith("/.vth")


@pytest.mark.parametrize("missing", sorted(VARIABLES))
def test_an_unset_variable_stops_compose_with_its_name(tmp_path: Path, missing: str) -> None:
    paths = _host_paths(tmp_path)
    del paths[missing]
    done = _config(tmp_path, paths)
    assert done.returncode != 0
    assert missing in done.stderr
    assert "docs/docker.md" in done.stderr
