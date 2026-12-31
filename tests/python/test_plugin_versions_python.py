"""Versions of Python packages from the catalog (Spec 37 sections 3, 4 and 6 as changed by
CCR-37-13): ``vth plugins install <name> [--version V]`` from the default repository, ``update``,
``pin`` and ``unpin``, a rollback by ``--version``, the yank rule, and the ``list`` fields
``latest``, ``update_available``, ``pinned`` and ``yanked``.

The repository is a real ``file://`` git repository in a throwaway ``HOME`` (``GIT_PROTOCOL`` is
``file``) and its ``index.json`` is served by a fake raw host. git and the check child are real;
pip is a fake at ``plugin_manager._run`` that builds a stage from the commit's ``src/`` folder and
the ``pyproject.toml`` there, as setuptools does, so the stage rule judges what the commit holds.
No network. The test names carry ``plugin_manager`` so ``-k plugin_manager`` selects them.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tomllib
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
from test_plugin_manager import ALGO, GIT, _git, git_home  # noqa: F401
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.extensions import contracts
from vector_trading.services import plugin_manager as pm
from vector_trading.services import plugin_packages, plugin_pins
from vector_trading.services.plugin_sources import registry
from vector_trading.services.plugin_sources.raw_http import Reply
from vector_trading.services.plugin_sources.raw_source import RawSource

REPO = "https://github.com/test/community"
EXEC = "vector-trading-exec"
FOLDER = "execution/exec"
STAMP = "2026-12-14T09:30:00Z"

EXEC_PYPROJECT = """\
[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "{name}"
version = "{version}"

[project.entry-points."vector_trading.execution"]
{entry} = "{module}:algorithms"

[tool.setuptools]
package-dir = {{"" = "src"}}

[tool.vth]
kind = "execution"
contract_revision = {revision}
"""


def _exec_files(
    version: str, *, name: str = EXEC, folder: str = FOLDER, module: str = "vector_trading_exec",
    algo: str = "pkgfix-halves", extra: dict[str, str] | None = None,
) -> dict[str, str]:  # fmt: skip
    """The files of an execution package at ``folder``: ``src/<module path>/__init__.py``."""
    pyproject = EXEC_PYPROJECT.format(
        name=name, version=version, entry=algo, module=module,
        revision=contracts.EXECUTION_CONTRACT_REVISION,
    )  # fmt: skip
    code = ALGO.format(revision="EXEC_CONTRACT_REVISION").replace("pkgfix-halves", algo)
    path = module.replace(".", "/")
    files = {
        f"{folder}/pyproject.toml": pyproject,
        f"{folder}/src/{path}/__init__.py": f'{code}\nVERSION = "{version}"\n',
    }
    return {**files, **(extra or {})}


def _commit(repo: Path, files: dict[str, str], message: str = "release") -> str:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text)
    _git(repo, "add", "-A")
    done = _git(repo, "commit", "-q", "-m", message)
    assert done.returncode == 0, done.stderr
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def _line(
    name: str, kind: str, folder: str, versions: list[tuple[str, str, bool]], latest: str,
    **more: Any,
) -> dict[str, Any]:  # fmt: skip
    return {
        "name": name, "title": "A package", "kind": kind, "folder": folder, "latest": latest,
        "versions": [{"version": v, "commit": c, "yanked": y} for v, c, y in versions], **more,
    }  # fmt: skip


def _index(lines: list[dict[str, Any]], revision: int = 1) -> str:
    return json.dumps(
        {"schema": "vth.plugin.catalog.v1", "revision": revision, "generated_at": STAMP,
         "plugins": lines}
    )  # fmt: skip


class FakeRaw:
    """The raw host: it serves ``index`` as the root ``index.json`` and counts the requests for it;
    it has no ``releases.json``."""

    def __init__(self) -> None:
        self.index = ""
        self.requests = 0

    def get(self, path: str, *, etag: str | None, limit: int, timeout: float = 10.0) -> Reply:
        if path == "/test/community/main/releases.json":
            return Reply(404, None, b"")
        self.requests += 1
        assert path == "/test/community/main/index.json", path
        body = self.index.encode()
        tag = f'"{hashlib.sha256(body).hexdigest()[:16]}"'
        return Reply(304, tag, b"") if etag == tag else Reply(200, tag, body)


# ---------------------------------------------------------------------- a fake pip


@dataclass
class Pip:
    """pip, faked at the one process seam: ``install --target`` builds the stage as setuptools
    would from ``src/`` and ``pyproject.toml`` at the commit, ``install`` copies it to ``site``,
    ``uninstall`` deletes it. git and the check child are real; the check child sees ``site``."""

    repo: Path
    site: Path
    tmp: Path
    calls: list[str] = field(default_factory=list)

    def build(self, requirement: str, into: Path) -> None:
        _name, _, rest = requirement.partition(" @ git+")
        url, _, rest = rest.rpartition("@")
        commit, _, folder = rest.partition("^0#subdirectory=")
        assert url == self.repo.as_uri(), url
        text = _git(self.repo, "show", f"{commit}:{folder}/pyproject.toml").stdout
        project = tomllib.loads(text)["project"]
        archive = self.tmp / f"archive-{len(self.calls)}"
        archive.mkdir()
        tar = subprocess.run(
            [GIT, "-C", str(self.repo), "archive", commit, f"{folder}/src"],
            capture_output=True, check=True, timeout=60,
        )  # fmt: skip
        with tarfile.open(fileobj=io.BytesIO(tar.stdout)) as archived:
            archived.extractall(archive, filter="data")
        source = archive / folder / "src"
        into.mkdir(parents=True, exist_ok=True)
        for entry in sorted(source.iterdir()):
            target = into / entry.name
            if entry.is_dir():
                shutil.copytree(entry, target, dirs_exist_ok=True)
            else:
                shutil.copy(entry, target)
        stem = project["name"].replace("-", "_").replace(".", "_")
        info = into / f"{stem}-{project['version']}.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {project['name']}\nVersion: {project['version']}\n"
        )
        sources = sorted(p.relative_to(source).as_posix() for p in source.rglob("*.py"))
        (info / "RECORD").write_text("".join(f"{path},,\n" for path in sources))
        groups = project.get("entry-points", {})
        lines = [
            f"[{g}]\n" + "".join(f"{k} = {v}\n" for k, v in e.items()) for g, e in groups.items()
        ]
        (info / "entry_points.txt").write_text("\n".join(lines))
        direct = {
            "url": url, "subdirectory": folder,
            "vcs_info": {"vcs": "git", "commit_id": commit, "requested_revision": f"{commit}^0"},
        }  # fmt: skip
        (info / "direct_url.json").write_text(json.dumps(direct))

    def installed(self, name: str) -> metadata.Distribution | None:
        found = list(metadata.distributions(path=[str(self.site)], name=name))
        return found[0] if found else None

    def drop(self, name: str) -> None:
        dist = self.installed(name)
        if dist is None:
            return
        info = Path(str(dist._path))  # type: ignore[attr-defined]
        for line in (
            (info / "top_level.txt").read_text().split()
            if (info / "top_level.txt").exists()
            else []
        ):
            shutil.rmtree(self.site / line, ignore_errors=True)
        shutil.rmtree(info)

    def __call__(
        self, argv: list[str], extra_env: dict[str, str] | None
    ) -> subprocess.CompletedProcess[str]:
        if argv[1:4] == ["-m", "pip", "--version"]:
            self.calls.append("pip-version")
            return subprocess.CompletedProcess(argv, 0, "pip 26\n", "")
        if argv[1:4] == ["-m", "pip", "uninstall"]:
            self.calls.append("uninstall")
            self.drop(argv[-1])
            return subprocess.CompletedProcess(argv, 0, "", "")
        if argv[1:4] == ["-m", "pip", "install"]:
            requirement = argv[-1]
            if "--target" in argv:
                self.calls.append("stage")
                self.build(requirement, Path(argv[argv.index("--target") + 1]))
            else:
                self.calls.append("install")
                stage = self.tmp / f"built-{len(self.calls)}"
                self.build(requirement, stage)
                name = metadata.PathDistribution(next(stage.glob("*.dist-info"))).metadata["Name"]
                self.drop(name)
                tops = sorted(
                    entry.name for entry in stage.iterdir() if not entry.name.endswith(".dist-info")
                )
                info = next(stage.glob("*.dist-info"))
                (info / "top_level.txt").write_text("\n".join(tops))
                for entry in stage.iterdir():
                    shutil.copytree(entry, self.site / entry.name, dirs_exist_ok=True)
            return subprocess.CompletedProcess(argv, 0, "", "")
        raise AssertionError(f"an unexpected process: {argv[:4]}")


@dataclass
class World:
    repo: Path
    raw: FakeRaw
    source: RawSource
    pip: Pip
    site: Path
    commits: dict[str, str]

    def publish(self, lines: list[dict[str, Any]], revision: int = 1) -> None:
        self.raw.index = _index(lines, revision)


def _exec_line(world: World, versions: dict[str, bool], latest: str) -> dict[str, Any]:
    rows = [(v, world.commits[v], y) for v, y in versions.items()]
    return _line(EXEC, "execution", FOLDER, rows, latest)


@pytest.fixture
def world(git_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:  # noqa: F811
    """``vector-trading-exec`` 1.0.0, 1.1.0 and 1.2.0 in a community repository, each a commit;
    the catalog lists 1.0.0 and 1.1.0 (latest)."""
    repo = tmp_path / "community"
    repo.mkdir()
    assert _git(repo, "init", "-q").returncode == 0
    commits = {v: _commit(repo, _exec_files(v)) for v in ("1.0.0", "1.1.0", "1.2.0")}
    raw = FakeRaw()
    source = RawSource("github", REPO, cache=tmp_path / "cache", http=raw, stage_url=repo.as_uri())
    site = tmp_path / "site"
    site.mkdir()
    pip = Pip(repo, site, tmp_path)
    real = pm._run

    def run(
        argv: list[str], *, timeout: float, cwd: Path | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:  # fmt: skip
        if argv[0] == "git":
            return real(argv, timeout=timeout, cwd=cwd, extra_env=extra_env)
        if argv[1] == "-P":  # the real check child, which sees the fake site
            env = dict(extra_env or {})
            inherited = env.get("PYTHONPATH") or os.environ.get("PYTHONPATH")
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [inherited, str(site)]))
            return real(argv, timeout=timeout, cwd=cwd, extra_env=env)
        return pip(argv, extra_env)

    monkeypatch.setattr(pm, "_run", run)
    monkeypatch.setattr(pm, "_install_mode", lambda: "pip_wheel")
    monkeypatch.setattr(pm, "_distribution", pip.installed)
    monkeypatch.setattr(
        pm, "_distributions", lambda: list(metadata.distributions(path=[str(site)]))
    )
    monkeypatch.setattr(registry, "sources", lambda: (source,))
    state = World(repo, raw, source, pip, site, commits)
    state.publish([_exec_line(state, {"1.0.0": False, "1.1.0": False}, "1.1.0")])
    return state


def _say(_line: str) -> None:
    return None


def _progress(*_args: Any, **_kwargs: Any) -> None:
    return None


def _install(name: str = EXEC, version: str | None = None, **kw: Any) -> dict[str, Any]:
    return plugin_packages.install_from_catalog(
        name, version, notice=kw.pop("notice", _say), progress=_progress, **kw
    )


def _update(name: str = EXEC, version: str | None = None, **kw: Any) -> dict[str, Any]:
    return plugin_packages.update_package(
        name, version=version, commit=kw.pop("commit", None), notice=_say, progress=_progress,
        **kw,
    )  # fmt: skip


def _exec_item() -> dict[str, Any]:
    return next(item for item in pm.list_plugins()["items"] if item["name"] == EXEC)


def _installed_version(world: World) -> str | None:
    dist = world.pip.installed(EXEC)
    return dist.version if dist is not None else None


# ---------------------------------------------------------------------- install and list


def test_plugin_manager_installs_the_latest_catalog_version_at_its_commit(world: World) -> None:
    notices: list[str] = []
    result = _install(notice=notices.append)
    assert (result["action"], result["status"]) == ("install", "changed")
    assert result["after"] == {"version": "1.1.0", "commit": world.commits["1.1.0"]}
    assert _installed_version(world) == "1.1.0"
    assert f"source: github {REPO}" in notices
    assert "version: 1.1.0 (latest 1.1.0)" in notices
    assert world.pip.calls == ["pip-version", "stage", "install"]
    item = _exec_item()
    assert item["source"] == {
        "kind": "git", "url": world.repo.as_uri(), "commit": world.commits["1.1.0"],
        "folder": FOLDER,
    }  # fmt: skip
    assert (item["status"], item["provides"]) == ("ok", ["pkgfix-halves"])
    assert (item["latest"], item["update_available"], item["pinned"], item["yanked"]) == (
        "1.1.0", False, False, False,
    )  # fmt: skip


def test_plugin_manager_list_shows_an_update_after_a_new_release(world: World) -> None:
    _install(version="1.0.0")
    item = _exec_item()
    assert (item["version"], item["latest"], item["update_available"]) == ("1.0.0", "1.1.0", True)
    requests = world.raw.requests
    pm.list_plugins()
    assert world.raw.requests == requests  # list reads the local copy only


def test_plugin_manager_list_sends_nothing_and_has_no_latest_without_a_copy(
    world: World,
) -> None:
    item = _exec_item()
    assert (item["installed"], item["latest"], item["update_available"]) == (False, None, False)
    assert list(item) == list(contracts.PLUGINS_LIST_ITEM_FIELDS)
    assert world.raw.requests == 0


def test_plugin_manager_update_moves_to_latest_and_install_version_rolls_back(
    world: World,
) -> None:
    _install(version="1.0.0")
    result = _update()
    assert (result["action"], result["status"]) == ("update", "changed")
    assert result["before"]["version"] == "1.0.0"
    assert result["after"] == {"version": "1.1.0", "commit": world.commits["1.1.0"]}
    assert _update()["status"] == "unchanged"
    back = _install(version="1.0.0")
    assert (back["status"], back["after"]["version"]) == ("changed", "1.0.0")
    assert _installed_version(world) == "1.0.0"
    assert 'VERSION = "1.0.0"' in (world.site / "vector_trading_exec" / "__init__.py").read_text()


def test_plugin_manager_the_same_version_again_is_unchanged_and_runs_no_pip(
    world: World,
) -> None:
    _install()
    world.pip.calls.clear()
    assert _install(version="1.1.0")["status"] == "unchanged"
    assert world.pip.calls == ["pip-version"] or world.pip.calls == []


def test_plugin_manager_a_yanked_version_needs_allow_yanked(world: World) -> None:
    world.publish([_exec_line(world, {"1.0.0": True, "1.1.0": False}, "1.1.0")], revision=2)
    with pytest.raises(ConfigError) as error:
        _install(version="1.0.0")
    assert str(error.value) == (
        "exec 1.0.0 is yanked; to install it anyway, name it with --version and add --allow-yanked"
    )
    assert world.pip.calls == []
    notices: list[str] = []
    result = _install(version="1.0.0", allow_yanked=True, notice=notices.append)
    assert (result["status"], result["after"]["version"]) == ("changed", "1.0.0")
    assert "exec 1.0.0 is yanked: you named it, so it installs" in notices
    assert _exec_item()["yanked"] is True
    with pytest.raises(ConfigError, match="is yanked"):
        _update(version="1.0.0")


def test_plugin_manager_a_version_the_catalog_does_not_list_is_refused(world: World) -> None:
    with pytest.raises(
        ConfigError, match=r"has no version 1\.2\.0; released versions: 1\.0\.0, 1\.1\.0"
    ):
        _install(version="1.2.0")
    with pytest.raises(ConfigError, match="is not a version"):
        _install(version="one")
    assert world.pip.calls == []


def test_plugin_manager_a_catalog_version_its_commit_does_not_hold_is_refused(
    world: World,
) -> None:
    line = _line(EXEC, "execution", FOLDER, [("1.1.0", world.commits["1.0.0"], False)], "1.1.0")
    world.publish([line], revision=2)
    with pytest.raises(ConfigError) as error:
        _install()
    assert str(error.value) == (
        f"the catalog lists {EXEC} 1.1.0 at {world.commits['1.0.0']}, but its pyproject.toml "
        "there holds version 1.0.0"
    )
    assert "stage" not in world.pip.calls


def test_plugin_manager_the_id_and_the_display_form_name_a_legacy_package(world: World) -> None:
    for name in ("equitysi.exec", "equitysi/exec", "Vector_Trading.Exec"):
        assert _install(name, dry_run=True)["status"] == "dry_run"
    assert world.pip.calls == ["pip-version"] * 3
    with pytest.raises(ConfigError, match="no source holds a package nope"):
        _install("nope")


def test_plugin_manager_a_dry_run_installs_nothing(world: World) -> None:
    result = _install(dry_run=True)
    assert result["status"] == "dry_run"
    assert result["after"] == {"version": "1.1.0", "commit": world.commits["1.1.0"]}
    assert result["manifest"]["kind"] == "execution"
    assert _installed_version(world) is None


# ---------------------------------------------------------------------- pins


def test_plugin_manager_a_pin_holds_update_and_moves_with_a_named_version(world: World) -> None:
    _install(version="1.0.0")
    pinned = plugin_packages.pin_package(EXEC, None, notice=_say)
    assert (pinned["action"], pinned["status"], pinned["restart_required"]) == (
        "pin",
        "changed",
        False,
    )
    assert list(pinned) == list(contracts.PLUGINS_CHANGE_FIELDS)
    assert plugin_pins.pinned("equitysi.exec") == "1.0.0"
    stored = json.loads(plugin_pins.pins_path().read_text())
    assert stored == {
        "schema": "vt.plugins.pins.v2",
        "connector": {},
        "dataset": {},
        "execution": {"equitysi.exec": "1.0.0"},
        "page": {},
        "harness": {},
    }
    item = _exec_item()
    assert (item["pinned"], item["update_available"], item["latest"]) == (True, False, "1.1.0")
    with pytest.raises(ConfigError) as error:
        _update()
    assert str(error.value) == (
        "exec is pinned at 1.0.0: run vth plugins unpin equitysi/exec, or name the version with "
        "--version"
    )
    assert _update(version="1.1.0")["after"]["version"] == "1.1.0"
    assert plugin_pins.pinned("equitysi.exec") == "1.1.0"
    assert plugin_packages.pin_package(EXEC, "1.1.0", notice=_say)["status"] == "unchanged"
    unpinned = plugin_packages.unpin_package("equitysi/exec", notice=_say)
    assert (unpinned["action"], unpinned["status"]) == ("unpin", "changed")
    assert plugin_pins.pinned("equitysi.exec") is None
    assert plugin_packages.unpin_package(EXEC, notice=_say)["status"] == "unchanged"


def test_plugin_manager_pin_refuses_a_version_that_is_not_installed(world: World) -> None:
    _install(version="1.0.0")
    with pytest.raises(ConfigError) as error:
        plugin_packages.pin_package(EXEC, "1.1.0", notice=_say)
    assert str(error.value) == (
        f"{EXEC} 1.0.0 is installed, not 1.1.0; install that version first: vth plugins "
        "install equitysi/exec --version 1.1.0"
    )
    assert plugin_pins.pinned("equitysi.exec") is None


def test_plugin_manager_a_broken_pins_file_is_no_pins(world: World) -> None:
    path = plugin_pins.pins_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    for text in ("{", "[]", '{"schema": "other", "python": {"equitysi.exec": "1.0.0"}}',
                 '{"schema": "vt.plugins.pins.v1", "python": {"equitysi.exec": 5, "../x": "1"}}'):  # fmt: skip
        path.write_text(text)
        assert plugin_pins.pinned("equitysi.exec") is None
    assert plugin_pins.pin("execution", "equitysi.exec", "1.0.0") is True
    assert plugin_pins.pinned("equitysi.exec") == "1.0.0"


# ---------------------------------------------------------------------- the old paths stay


def test_plugin_manager_update_of_a_url_install_keeps_its_old_path(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pm, "_check_url", lambda url: url)  # a file:// fork stands for https
    other = world.repo.parent / "fork"
    shutil.copytree(world.repo, other)
    url = other.as_uri()
    world.pip.repo = other
    result = pm.install(
        EXEC, url=url, commit=world.commits["1.0.0"], path=None, folder=FOLDER, notice=_say,
        progress=_progress,
    )  # fmt: skip
    assert result["status"] == "changed"
    assert _exec_item()["update_available"] is False  # not installed from the catalog
    with pytest.raises(ConfigError, match="was not installed from the catalog"):
        _update(version="1.1.0")
    moved = _update()  # the head of the repository it came from, as before
    assert moved["after"]["commit"] == world.commits["1.2.0"]
    assert world.raw.requests == 0


def test_plugin_manager_the_staged_rules_still_hold_for_a_catalog_install(world: World) -> None:
    files = _exec_files("1.3.0", extra={f"{FOLDER}/src/other/__init__.py": ""})
    commit = _commit(world.repo, files)
    world.publish(
        [_line(EXEC, "execution", FOLDER, [("1.3.0", commit, False)], "1.3.0")], revision=2
    )
    result = _install()
    assert result["status"] == "check_failed"
    assert "extra entries other" in result["error"]
    assert "install" not in world.pip.calls
    assert _installed_version(world) is None


def test_plugin_manager_a_setup_py_in_the_catalog_folder_is_refused_before_pip(
    world: World,
) -> None:
    commit = _commit(world.repo, {f"{FOLDER}/setup.py": "print('x')\n"})
    world.publish(
        [_line(EXEC, "execution", FOLDER, [("1.2.0", commit, False)], "1.2.0")], revision=2
    )
    with pytest.raises(ConfigError, match="must build with setuptools alone"):
        _install()
    assert world.pip.calls == ["pip-version"]


def test_plugin_manager_the_frozen_build_refuses_a_catalog_install(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pm, "_install_mode", lambda: "frozen_sidecar")
    with pytest.raises(ConfigError, match="desktop app's bundled build"):
        _install()
    assert world.pip.calls == []


# ---------------------------------------------------------------------- the CLI


def _cli(*args: str) -> Any:
    return CliRunner().invoke(app, ["plugins", *args, "--json"])


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "_typed_local", lambda _names: True)


def test_plugin_manager_cli_install_update_pin_and_list(world: World, typed: None) -> None:
    done = _cli("install", EXEC, "--version", "1.0.0")
    assert done.exit_code == 0, done.output
    listed = json.loads(_cli("list").output.strip().splitlines()[-1])
    item = next(i for i in listed["data"]["items"] if i["name"] == EXEC)
    assert (item["version"], item["latest"], item["update_available"]) == ("1.0.0", "1.1.0", True)
    assert _cli("pin", EXEC).exit_code == 0
    refused = _cli("update", EXEC)
    assert refused.exit_code != 0 and "is pinned at 1.0.0" in refused.output
    assert _cli("update", EXEC, "--version", "1.1.0").exit_code == 0
    assert _cli("unpin", EXEC).exit_code == 0
    bad = _cli("install", EXEC, "--version", "1.0.0", "--path", "/nowhere")
    assert bad.exit_code != 0 and "--version and --allow-yanked work with" in bad.output


@pytest.mark.parametrize("verb", [("pin", EXEC), ("unpin", EXEC), ("install", EXEC)])
def test_plugin_manager_cli_verbs_are_terminal_only(verb: tuple[str, str], world: World) -> None:
    done = _cli(*verb)
    assert done.exit_code != 0
    assert "runs only when a person types it on their own terminal" in done.output
    assert world.pip.calls == []


def test_plugin_manager_pins_reject_a_bad_key() -> None:
    with pytest.raises(ValueError, match="not a pin key"):
        plugin_pins.pinned("../etc")
    with pytest.raises(ValueError, match="not a version"):
        plugin_pins.pin("execution", "equitysi.exec", "1.0.0\n")
    with pytest.raises(ValueError, match="not a pin kind"):
        plugin_pins.pin("python", "equitysi.exec", "1.0.0")
