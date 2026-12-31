"""The plugin manager (Spec 37): source rules, the process seam, the steps of a change, the check
child and the git settings.

Unit tests replace ``subprocess.run`` behind the one seam ``plugin_manager._run`` with a fake that
answers git, pip and the check child, so the real environment rule runs on every call and no
process starts (``Popen`` is blocked). ``_distribution`` and ``_install_mode`` are patched and
``HOME`` is ``tmp_path``. The real-child tests run ``python -P -m
vector_trading.services.plugin_manager --check`` on trees laid out as ``pip --target`` does; the
real-git tests use ``file://`` repositories in ``tmp_path`` with a throwaway ``HOME``. Nothing
here reaches the network or installs into an environment.
"""

from __future__ import annotations

import functools
import hashlib
import http.server
import json
import os
import shutil
import site
import ssl
import subprocess
import sys
import threading
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest

from vector_trading.errors import ConfigError, DataError
from vector_trading.services import plugin_manager as pm
from vector_trading.services.bots._lock import FileLock

SHA = "a" * 40
GIT = shutil.which("git") or "/usr/bin/git"
OTHER = "b" * 40
URL = "https://git.example.test/owner/vector-trading-exec"
GOOD_PYPROJECT = """\
[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "vector-trading-exec"
version = "0.2.0"
"""
VT_VALUE = "vt-value-0123"


# ---------------------------------------------------------------------- fake processes


@dataclass
class Call:
    kind: str
    argv: list[str]
    timeout: float
    cwd: Path | None
    env: dict[str, str]
    cwd_entries: list[str] | None


def _write_dist(
    root: Path,
    name: str,
    package: str,
    version: str,
    *,
    direct_url: dict[str, Any] | None = None,
    entry: tuple[str, str] | None = None,
) -> Path:
    """A dist-info folder as pip writes it; returns its path."""
    info = root / f"{package}-{version}.dist-info"
    info.mkdir(parents=True, exist_ok=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
    (info / "RECORD").write_text(f"{package}/__init__.py,,\n")
    if entry is not None:
        group, value = entry
        (info / "entry_points.txt").write_text(f"[{group}]\n{value}\n")
    if direct_url is not None:
        (info / "direct_url.json").write_text(json.dumps(direct_url))
    return info


def _git_url(url: str = URL, commit: str = SHA) -> dict[str, Any]:
    return {"url": url, "vcs_info": {"vcs": "git", "commit_id": commit}}


def _oid(path: str) -> str:
    """A blob id for a path of the fake tree."""
    return hashlib.sha1(path.encode(), usedforsecurity=False).hexdigest()


def _pinned(requirement: str) -> str:
    """The commit of a pip requirement, which must name it as ``<commit>^0``."""
    rev = requirement.rpartition("@")[2]
    assert rev.endswith("^0"), requirement
    return rev.removesuffix("^0")


def _item(**changes: Any) -> dict[str, Any]:
    base = {
        "name": "vector-trading-exec",
        "status": "ok",
        "version": "0.2.0",
        "commit": SHA,
        "provides": ["pkgfix-halves"],
        "error": None,
    }
    return {**base, **changes}


@dataclass
class World:
    """What git, pip and the check child answer; every call is recorded."""

    tmp: Path
    calls: list[Call] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    tree: dict[str, str] = field(
        default_factory=lambda: {
            "pyproject.toml": GOOD_PYPROJECT,
            "vector_trading_exec/__init__.py": "",
        }
    )
    modes: dict[str, str] = field(default_factory=dict)
    attrs: dict[str, str] = field(default_factory=dict)
    submodule: bool = False
    git_version: str = "git version 2.43.0\n"
    get_url: str | None = None
    head: str = SHA
    has_commit: bool = True
    on_a_ref: bool = True
    answers: dict[str, Any] = field(default_factory=dict)
    stage_extra: tuple[str, ...] = ()
    stage_infos: int = 1
    staged: dict[str, Any] | None = None
    verified: dict[str, Any] | None = None
    installed_check: dict[str, Any] | None = None
    dist: metadata.Distribution | None = None
    mode: str = "pip_wheel"
    stage_dir: Path | None = None
    stage_commit: str | None = None

    def kinds(self) -> list[str]:
        return [call.kind for call in self.calls]

    def install_dist(self, direct_url: dict[str, Any] | None, version: str = "0.2.0") -> None:
        site = self.tmp / "site"
        shutil.rmtree(site, ignore_errors=True)
        info = _write_dist(
            site, "vector-trading-exec", "vector_trading_exec", version, direct_url=direct_url
        )
        self.dist = metadata.PathDistribution(info)

    # -- the fake subprocess.run

    def kind(self, argv: list[str], env: dict[str, str]) -> str:
        if argv[0] == "git":
            if argv[1] == "--version":
                return "git-version"
            if argv[1:3] == ["ls-remote", "--get-url"]:
                return "get-url"
            if argv[1:3] == ["ls-remote", "--exit-code"]:
                return "head"
            if argv[1] == "clone":
                return "clone"
            if argv[1] == "-C":
                return "blob" if argv[3:5] == ["cat-file", "blob"] else argv[3]
        if argv[0] == sys.executable and argv[1:3] == ["-m", "pip"]:
            if argv[3] == "--version":
                return "pip-version"
            if argv[3] == "uninstall":
                return "uninstall"
            return "stage" if "--target" in argv else "install"
        if argv[0] == sys.executable and argv[1] == "-P":
            stage = str(self.stage_dir) if self.stage_dir else None
            if stage and env.get("PYTHONPATH", "").split(os.pathsep)[0] == stage:
                return "check-staged"
            return "check"
        return "unknown"

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        env = kwargs["env"]
        cwd = kwargs.get("cwd")
        kind = self.kind(argv, env)
        entries = sorted(os.listdir(cwd)) if cwd is not None else None
        self.calls.append(Call(kind, list(argv), kwargs["timeout"], cwd, dict(env), entries))
        self.events.append(kind)
        answer = self.answers.get(kind)
        if callable(answer):
            answer = answer(argv)
        if answer is not None:
            code, out, err = answer
            return subprocess.CompletedProcess(argv, code, out, err)
        return subprocess.CompletedProcess(argv, *self.default(kind, argv))

    def default(self, kind: str, argv: list[str]) -> tuple[int, str, str]:
        if kind == "git-version":
            return 0, self.git_version, ""
        if kind == "get-url":
            return 0, (self.get_url or argv[3]) + "\n", ""
        if kind == "head":
            return 0, f"{self.head}\tHEAD\n", ""
        if kind == "cat-file":
            return (0 if self.has_commit else 1), "", ""
        if kind == "for-each-ref":
            return 0, "refs/remotes/origin/main\n" if self.on_a_ref else "", ""
        if kind == "ls-tree":
            records = [
                f"{self.modes.get(path, '100644')} blob {_oid(path)}\t{path}" for path in self.tree
            ]
            if self.submodule:
                records.append(f"160000 commit {'d' * 40}\tvendor/sub")
            return 0, "\0".join(records) + "\0", ""
        if kind == "check-attr":
            names = argv[argv.index("--source") + 2 : argv.index("--")]
            fields = [f"pyproject.toml\0{n}\0{self.attrs.get(n, 'unspecified')}\0" for n in names]
            return 0, "".join(fields), ""
        if kind == "blob":
            by_oid = {_oid(path): text for path, text in self.tree.items()}
            return 0, by_oid.get(argv[-1], ""), ""
        if kind == "stage":
            self.make_stage(Path(argv[argv.index("--target") + 1]), argv[-1])
            return 0, "", ""
        if kind == "install":
            if "@ git+" in argv[-1]:
                direct = _git_url(commit=_pinned(argv[-1]))
            else:
                direct = {"url": Path(argv[-1]).as_uri(), "dir_info": {}}
            self.install_dist(direct)
            return 0, "", ""
        if kind == "uninstall":
            self.dist = None
            return 0, "", ""
        if kind == "check-staged":
            report = self.staged or _item(commit=self.stage_commit)
            return 0, json.dumps([report]) + "\n", ""
        if kind == "check":
            if self.installed_check is not None:
                return 0, json.dumps([self.installed_check]) + "\n", ""
            if self.dist is None:
                report = _item(status="not_installed", version=None, commit=None, provides=[])
            else:
                report = self.verified or _item(commit=pm._state(self.dist)["commit"])
            return 0, json.dumps([report]) + "\n", ""
        return 0, "", ""

    def make_stage(self, target: Path, requirement: str) -> None:
        self.stage_dir = target
        (target / "vector_trading_exec").mkdir(parents=True)
        (target / "vector_trading_exec" / "__init__.py").write_text("")
        commit = _pinned(requirement) if "@ git+" in requirement else None
        self.stage_commit = commit
        direct = _git_url(commit=commit) if commit else None
        for index in range(self.stage_infos):
            _write_dist(
                target,
                "vector-trading-exec",
                "vector_trading_exec",
                f"0.2.{index}" if index else "0.2.0",
                direct_url=direct,
            )
        for extra in self.stage_extra:
            (target / extra).mkdir()


class _NoPopen:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        raise AssertionError(f"a unit test started a process: {args[:1]}")


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    state = World(tmp_path)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("VT_CONNECTORS_KEY", VT_VALUE)
    monkeypatch.setenv("VT_CONNECTORS_BINANCE_API_VT_VALUE", VT_VALUE)
    monkeypatch.setattr(subprocess, "run", state)
    monkeypatch.setattr(subprocess, "Popen", _NoPopen)
    monkeypatch.setattr(pm, "_distribution", lambda name: state.dist)
    monkeypatch.setattr(pm, "_install_mode", lambda: state.mode)
    return state


def _notice(world: World) -> Callable[[str], None]:
    def notice(message: str) -> None:
        world.events.append(f"notice: {message}")

    return notice


def _progress(*args: Any, **kwargs: Any) -> None:
    del args, kwargs


def _install(world: World, **kwargs: Any) -> dict[str, Any]:
    options = {"url": None, "commit": None, "path": None, **kwargs}
    return pm.install("vector-trading-exec", notice=_notice(world), progress=_progress, **options)


def _update(world: World, commit: str | None = None) -> dict[str, Any]:
    return pm.update(
        "vector-trading-exec", commit=commit, notice=_notice(world), progress=_progress
    )


def _remove(world: World) -> dict[str, Any]:
    return pm.remove("vector-trading-exec", notice=_notice(world), progress=_progress)


def _folder(tmp_path: Path, pyproject: str = GOOD_PYPROJECT, *extra: str) -> Path:
    folder = tmp_path / "src" / "vector-trading-exec"
    folder.mkdir(parents=True)
    (folder / "pyproject.toml").write_text(pyproject)
    for name in extra:
        (folder / name).write_text("")
    return folder


# ---------------------------------------------------------------------- catalog


def test_the_catalog_has_two_rows_with_the_loader_groups() -> None:
    from vector_trading.connectors import registry
    from vector_trading.services.execution import plugins

    assert [spec.name for spec in pm.CATALOG] == [
        "vector-trading-connectors",
        "vector-trading-exec",
    ]
    connectors, execution = pm.CATALOG
    assert (connectors.kind, connectors.group, connectors.package) == (
        "connector",
        registry.ENTRY_POINT_GROUP,
        "vector_trading_connectors",
    )
    assert (execution.kind, execution.group, execution.package) == (
        "execution",
        plugins.ENTRY_POINT_GROUP,
        "vector_trading_exec",
    )
    assert pm.find("Vector_Trading.Exec") is execution
    with pytest.raises(ConfigError) as error:
        pm.find("vector-trading-nope")
    assert str(error.value) == (
        "unknown plugin package 'vector-trading-nope'; known: vector-trading-connectors, "
        "vector-trading-exec; any other package needs --folder and a [tool.vth] manifest"
    )


# ---------------------------------------------------------------------- source rules

BAD_URLS = [
    "http://git.example.test/o/r",
    "ssh://git.example.test/o/r",
    "git@git.example.test:o/r",
    "https://u:p@git.example.test/o/r",
    "https://u@git.example.test/o/r",
    "https://git.example.test/o/r?x",
    "https://git.example.test/o/r#x",
    "https://git.example.test/o/r x",
    "https://git.example.test/o/r;id",
    "https://git.example.test/o/../r",
    "https://git.example.test/./r",
    "https://git.example.test//r",
    "https://git.example.test",
    "https://git.example.test/",
    "https://git.example.test/o/r\n",
    "https://git.example.test/o/r\x00",
    "https://git.example.test/o/%2e%2e/r",
    "https://-oProxyCommand=x/o/r",
    "https://git..example.test/o/r",
    "https://.example.test/o/r",
    "-https://git.example.test/o/r",
    "--upload-pack=touch /tmp/x",
    "file:///tmp/repo",
    "https://git.example.test/o/r/\t",
    "https://ex" + chr(0x430) + "mple.test/o/r",
]


@pytest.mark.parametrize("url", BAD_URLS)
def test_a_bad_url_is_refused_before_any_process(world: World, url: str) -> None:
    with pytest.raises(ConfigError) as error:
        _install(world, url=url)
    assert str(error.value) == (
        "--url must look like https://host/owner/repo: no user, password, query, fragment or spaces"
    )
    assert world.calls == []


@pytest.mark.parametrize(
    ("url", "kept"),
    [
        (URL, URL),
        (URL + "/", URL),
        ("https://git.example.test:8443/o/r.git", "https://git.example.test:8443/o/r.git"),
        ("https://h/o/r_x~y-z", "https://h/o/r_x~y-z"),
    ],
)
def test_a_plain_https_url_is_accepted(url: str, kept: str) -> None:
    assert pm._check_url(url) == kept


@pytest.mark.parametrize(
    "commit", ["A" * 40, "a" * 39, "a" * 41, "a" * 40 + "\n", "-" + "a" * 39, "HEAD", "g" * 40]
)
def test_a_bad_commit_is_refused_before_any_process(world: World, commit: str) -> None:
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=commit)
    assert str(error.value) == "--commit must be a full 40-character lowercase commit hash"
    assert world.calls == []


def test_exactly_one_source_and_commit_only_with_a_url(world: World, tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    for options in ({}, {"url": URL, "path": str(folder)}):
        with pytest.raises(ConfigError) as error:
            _install(world, **options)
        assert str(error.value) == "give exactly one of --url and --path"
    with pytest.raises(ConfigError) as error:
        _install(world, path=str(folder), commit=SHA)
    assert str(error.value) == "--folder and --commit work only with a git URL"
    assert world.calls == []


@pytest.mark.parametrize("name", ["missing", "file.txt", "semi;colon", "ex[tra]", "at@sign"])
def test_a_path_that_is_not_a_plain_folder_is_refused(
    world: World, tmp_path: Path, name: str
) -> None:
    (tmp_path / "file.txt").write_text("")
    for odd in ("semi;colon", "ex[tra]", "at@sign"):
        (tmp_path / odd).mkdir(exist_ok=True)
        (tmp_path / odd / "pyproject.toml").write_text(GOOD_PYPROJECT)
    with pytest.raises(ConfigError) as error:
        _install(world, path=str(tmp_path / name))
    assert str(error.value) == f"{tmp_path / name} is not a folder"
    assert world.calls == []


def test_a_folder_without_pyproject_or_with_another_name_is_refused(
    world: World, tmp_path: Path
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ConfigError) as error:
        _install(world, path=str(empty))
    assert str(error.value) == (
        f"no plugin in {empty}: looked for src/vth-plugin.json, src/profile.yaml, "
        "src/dataset.json, src/execution-profile.yaml, pyproject.toml"
    )
    other = _folder(tmp_path, GOOD_PYPROJECT.replace('"vector-trading-exec"', '"evil-pkg"'))
    with pytest.raises(ConfigError) as error:
        _install(world, path=str(other))
    assert str(error.value) == f"{other} holds the package evil-pkg, not vector-trading-exec"
    assert "stage" not in world.kinds() and "install" not in world.kinds()


def test_a_normalized_project_name_is_accepted(world: World, tmp_path: Path) -> None:
    folder = _folder(tmp_path, GOOD_PYPROJECT.replace("vector-trading-exec", "Vector_Trading.Exec"))
    assert _install(world, path=str(folder))["status"] == "changed"


# ---------------------------------------------------------------------- the build rule

GOOD_REQUIRES = ['["setuptools>=77"]', '["setuptools >= 80, < 90"]', '["setuptools>=77.0.3,<99"]']
BAD_BUILDS = [
    ('requires = ["setuptools>=77", "wheel"]', 'requires = ["setuptools>=77", "wheel"]'),
    ('requires = ["setuptools"]', 'requires = ["setuptools"]'),
    ('requires = ["setuptools>=61"]', 'requires = ["setuptools>=61"]'),
    ('requires = ["setuptools[core]>=77"]', 'requires = ["setuptools[core]>=77"]'),
    (
        "requires = [\"setuptools>=77; python_version>'3'\"]",
        "requires = [\"setuptools>=77; python_version>'3'\"]",
    ),
    (
        'requires = ["x @ https://files.example.test/x.whl"]',
        'requires = ["x @ https://files.example.test/x.whl"]',
    ),
    ('requires = ["setuptools>=77", ]\nbackend-path = ["."]', "backend-path"),
    ("requires = []", "requires = []"),
    ('requires = "setuptools>=77"', 'requires = "setuptools>=77"'),
    ('requires = ["setuptools>=77,<90,!=80"]', 'requires = ["setuptools>=77,<90,!=80"]'),
    ('requires = ["setuptools>=77 --index-url=x"]', 'requires = ["setuptools>=77 --index-url=x"]'),
]


def _pyproject(requires: str, backend: str = "setuptools.build_meta") -> str:
    return (
        f'[build-system]\n{requires}\nbuild-backend = "{backend}"\n\n'
        '[project]\nname = "vector-trading-exec"\nversion = "0.2.0"\n'
    )


def _build_message(source: str, found: str) -> str:
    return (
        f'{source} must build with setuptools alone: requires = ["setuptools>=77"] (an upper '
        'bound may follow), build-backend = "setuptools.build_meta", no backend-path, no '
        f"setup.py or setup.cfg; found {found}"
    )


@pytest.mark.parametrize("requires", GOOD_REQUIRES)
def test_the_build_rule_accepts_setuptools_alone(
    world: World, tmp_path: Path, requires: str
) -> None:
    folder = _folder(tmp_path, _pyproject(f"requires = {requires}"))
    assert _install(world, path=str(folder))["status"] == "changed"


@pytest.mark.parametrize(("requires", "found"), BAD_BUILDS)
def test_the_build_rule_refuses_before_pip(
    world: World, tmp_path: Path, requires: str, found: str
) -> None:
    folder = _folder(tmp_path, _pyproject(requires))
    with pytest.raises(ConfigError) as error:
        _install(world, path=str(folder))
    assert str(error.value) == _build_message(str(folder), found)
    assert world.kinds() == ["pip-version"]


@pytest.mark.parametrize(
    ("pyproject", "extra", "found"),
    [
        (
            _pyproject('requires = ["setuptools>=77"]', "hatchling.build"),
            (),
            'build-backend = "hatchling.build"',
        ),
        (GOOD_PYPROJECT, ("setup.py",), "setup.py"),
        (GOOD_PYPROJECT, ("setup.cfg",), "setup.cfg"),
        ('[project]\nname = "vector-trading-exec"\n', (), "no [build-system]"),
        ("not toml [[[", (), "no [build-system]"),
    ],
)
def test_other_backends_setup_files_and_a_missing_build_system_are_refused(
    world: World, tmp_path: Path, pyproject: str, extra: tuple[str, ...], found: str
) -> None:
    folder = _folder(tmp_path, pyproject, *extra)
    with pytest.raises(ConfigError) as error:
        _install(world, path=str(folder))
    assert str(error.value) == _build_message(str(folder), found)
    assert "stage" not in world.kinds()


def test_the_build_rule_is_read_from_the_commit_for_a_url(world: World) -> None:
    world.tree["pyproject.toml"] = _pyproject('requires = ["setuptools>=77", "evil"]')
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value) == _build_message(
        f"{URL} at {SHA}", 'requires = ["setuptools>=77", "evil"]'
    )
    assert "stage" not in world.kinds() and "install" not in world.kinds()


# ---------------------------------------------------------------------- submodules


def test_a_submodule_entry_is_refused_before_pip(world: World) -> None:
    world.submodule = True
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value) == (
        f"{URL} at {SHA} uses git submodules; vth plugins installs only repositories without "
        "them, because a submodule can fetch from other hosts"
    )
    assert "stage" not in world.kinds()


def test_a_root_gitmodules_is_refused_for_a_url_and_a_folder(world: World, tmp_path: Path) -> None:
    world.tree[".gitmodules"] = ""
    with pytest.raises(ConfigError, match="uses git submodules"):
        _install(world, url=URL, commit=SHA)
    folder = _folder(tmp_path, GOOD_PYPROJECT, ".gitmodules")
    with pytest.raises(ConfigError, match="uses git submodules"):
        _install(world, path=str(folder))
    assert "stage" not in world.kinds()


# ---------------------------------------------------------------------- what pip reads is what vth read


@pytest.mark.parametrize(
    ("mode", "found"),
    [("120000", "pyproject.toml as a symbolic link"), ("160000", None)],
)
def test_a_pyproject_that_is_not_a_plain_file_is_refused(
    world: World, mode: str, found: str | None
) -> None:
    # a link's blob is its target's name, which can be an allowed TOML text, while pip
    # follows the link to another file
    world.modes["pyproject.toml"] = mode
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    if found is None:  # a gitlink is a submodule
        assert "uses git submodules" in str(error.value)
    else:
        assert str(error.value) == _build_message(f"{URL} at {SHA}", found)
    assert "blob" not in world.kinds() and "stage" not in world.kinds()


def test_a_pyproject_folder_is_refused(world: World) -> None:
    world.tree["pyproject.toml/x"] = world.tree.pop("pyproject.toml")
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value).startswith(f"no plugin in the root of {URL} at {SHA}: looked for ")


def test_an_executable_pyproject_is_a_plain_file(world: World) -> None:
    world.modes["pyproject.toml"] = "100755"
    assert _install(world, url=URL, commit=SHA)["status"] == "changed"


@pytest.mark.parametrize(
    ("name", "found"),
    [
        ("SETUP.PY", "SETUP.PY"),
        ("Setup.cfg", "Setup.cfg"),
        (chr(0x17F) + "etup.py", chr(0x17F) + "etup.py"),  # long s folds to s
        ("setup" + chr(0x200C) + ".py", "setup" + chr(0x200C) + ".py"),  # HFS+ ignores it
        (chr(0xFF33) + "etup.cfg", chr(0xFF33) + "etup.cfg"),  # full-width S
        ("PyProject.toml", "PyProject.toml as well as pyproject.toml"),
        ("pyproject.TOML", "pyproject.TOML as well as pyproject.toml"),
    ],
)
def test_names_a_case_insensitive_disk_reads_as_build_files_are_refused(
    world: World, tmp_path: Path, name: str, found: str
) -> None:
    world.tree[name] = "[build-system]\nrequires = ['other']\n"
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value) == _build_message(f"{URL} at {SHA}", _clean_name(found))
    folder = _folder(tmp_path, GOOD_PYPROJECT, name)
    with pytest.raises(ConfigError) as error:
        _install(world, path=str(folder))
    assert str(error.value) == _build_message(str(folder), _clean_name(found))
    assert "stage" not in world.kinds()


def _clean_name(text: str) -> str:
    from vector_trading.services.plugin_sources import _clean

    return _clean(text, 200)


def test_only_a_wrongly_cased_pyproject_is_refused(world: World) -> None:
    world.tree["PYPROJECT.toml"] = world.tree.pop("pyproject.toml")
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value).startswith(f"no plugin in the root of {URL} at {SHA}: looked for ")


@pytest.mark.parametrize("name", [".GITMODULES", ".gitModules"])
def test_a_gitmodules_in_any_case_is_refused(world: World, name: str) -> None:
    world.tree[name] = ""
    with pytest.raises(ConfigError, match="uses git submodules"):
        _install(world, url=URL, commit=SHA)


@pytest.mark.parametrize(
    ("path", "text", "refused"),
    [
        (".gitattributes", "*.bin filter=lfs diff=lfs merge=lfs -text\n", True),
        ("assets/.gitattributes", "*.png filter=lfs\n", True),
        (".gitattributes", "* text=auto eol=lf\n", False),
        (".gitattributes", "*.toml ident working-tree-encoding=UTF-16\n", False),
        (".gitattributes", "# filter=lfsx\n*.c filter=other\n", False),
    ],
)
def test_lfs_attributes_are_refused_and_other_attributes_do_not_matter(
    world: World, path: str, text: str, refused: bool
) -> None:
    # an LFS attribute anywhere is refused before pip, which would fail on it; what other
    # attributes do to pyproject.toml is asked of git (check-attr, below)
    world.tree[path] = text
    if not refused:
        assert _install(world, url=URL, commit=SHA)["status"] == "changed"
        return
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value) == (
        f"{URL} at {SHA} uses Git LFS; vth plugins does not download Git LFS files"
    )
    assert "stage" not in world.kinds()


@pytest.mark.parametrize(
    ("attrs", "found"),
    [
        ({"ident": "set"}, "ident"),
        ({"working-tree-encoding": "UTF-16LE"}, "working-tree-encoding=UTF-16LE"),
        ({"filter": "lfs"}, "filter=lfs"),
        ({"ident": "unset", "filter": "crypt"}, "filter=crypt"),
    ],
)
def test_an_attribute_that_changes_pyproject_is_refused_before_reading_it(
    world: World, attrs: dict[str, str], found: str
) -> None:
    world.attrs = attrs
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value) == _build_message(
        f"{URL} at {SHA}", f"pyproject.toml with the git attribute {found}"
    )
    attr = [call for call in world.calls if call.kind == "check-attr"][0]
    assert attr.argv[3:] == [
        "check-attr", "-z", "--source", SHA, "ident", "working-tree-encoding", "filter", "--",
        "pyproject.toml",
    ]  # fmt: skip
    # the name was read to find the plugin; the text is judged only after the attributes
    assert world.kinds().count("blob") == 1 and "stage" not in world.kinds()


def test_a_line_end_inside_requires_is_refused(world: World) -> None:
    # pip's requirement parser refuses it too; no accepted value can change with line ends
    world.tree["pyproject.toml"] = _pyproject('requires = ["""setuptools>=77\n"""]')
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value) == _build_message(f"{URL} at {SHA}", 'requires = ["setuptools>=77\\n"]')


def test_a_folder_pyproject_link_is_refused(world: World, tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    (folder / "real.toml").write_text(GOOD_PYPROJECT)
    (folder / "pyproject.toml").unlink()
    (folder / "pyproject.toml").symlink_to("real.toml")
    with pytest.raises(ConfigError) as error:
        _install(world, path=str(folder))
    assert str(error.value) == _build_message(str(folder), "pyproject.toml as a symbolic link")
    assert world.kinds() == []


# ---------------------------------------------------------------------- the steps, exactly


def _assert_env(call: Call, *, protocol: str = "https") -> None:
    env = call.env
    assert not [key for key in env if key.startswith("VT_")], call.argv
    assert VT_VALUE not in json.dumps(env)
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    # pip's clone of a URL reads attributes from the inspected commit; all else from none
    pinned = call.kind in ("stage", "install") and "@ git+" in call.argv[-1]
    assert env["GIT_ATTR_SOURCE"] == (_pinned(call.argv[-1]) if pinned else pm.EMPTY_TREE)
    assert env["GIT_CONFIG_COUNT"] == "7"
    pairs = [(env[f"GIT_CONFIG_KEY_{n}"], env[f"GIT_CONFIG_VALUE_{n}"]) for n in range(7)]
    assert pairs == [
        ("protocol.allow", "never"),
        (f"protocol.{protocol}.allow", "user"),
        ("http.followRedirects", "false"),
        ("filter.lfs.process", ""),
        ("filter.lfs.smudge", ""),
        ("filter.lfs.required", "true"),
        ("transfer.bundleURI", "false"),
    ]


def test_an_install_from_a_url_runs_exactly_these_calls(world: World) -> None:
    result = _install(world, url=URL)
    py = sys.executable
    found, look = (call.argv[-1] for call in world.calls if call.kind == "clone")
    tags = ["refs/tags/v*", "refs/tags/yanked/v*"]
    stage = str(world.stage_dir)
    requirement = f"vector-trading-exec @ git+{URL}@{SHA}^0"
    pip = [py, "-m", "pip", "install", "--no-deps", "--no-input", "--disable-pip-version-check"]
    child = [py, "-P", "-m", "vector_trading.services.plugin_manager", "--check"]
    expected = [
        (["git", "--version"], 30),
        (["git", "ls-remote", "--get-url", URL], 30),
        (["git", "ls-remote", "--exit-code", URL, "HEAD", *tags], 30),
        # the look: which plugin the commit holds
        (["git", "clone", "--filter=blob:none", "--no-checkout", "--quiet", URL, found], 300),
        (["git", "-C", found, "cat-file", "-e", f"{SHA}^{{commit}}"], 300),
        (
            [
                "git",
                "-C",
                found,
                "for-each-ref",
                "--count=1",
                "--contains",
                SHA,
                "--format=%(refname)",
                "refs/remotes",
                "refs/tags",
            ],
            300,
        ),
        (["git", "-C", found, "ls-tree", "-r", "--full-tree", "-z", SHA], 300),
        (["git", "-C", found, "cat-file", "-s", _oid("pyproject.toml")], 30),
        (["git", "-C", found, "cat-file", "blob", _oid("pyproject.toml")], 300),
        # the staged install of that package, which reads and judges the source itself
        (["git", "--version"], 30),
        (["git", "ls-remote", "--get-url", URL], 30),
        ([py, "-m", "pip", "--version"], 30),
        (["git", "clone", "--filter=blob:none", "--no-checkout", "--quiet", URL, look], 300),
        (["git", "-C", look, "cat-file", "-e", f"{SHA}^{{commit}}"], 300),
        (
            [
                "git",
                "-C",
                look,
                "for-each-ref",
                "--count=1",
                "--contains",
                SHA,
                "--format=%(refname)",
                "refs/remotes",
                "refs/tags",
            ],
            300,
        ),
        (["git", "-C", look, "ls-tree", "-r", "--full-tree", "-z", SHA], 300),
        (
            [
                "git",
                "-C",
                look,
                "check-attr",
                "-z",
                "--source",
                SHA,
                "ident",
                "working-tree-encoding",
                "filter",
                "--",
                "pyproject.toml",
            ],
            300,
        ),
        (["git", "-C", look, "cat-file", "blob", _oid("pyproject.toml")], 300),
        ([*pip, "--target", stage, requirement], 900),
        ([*child, "--only", "vector-trading-exec"], 60),
        ([*pip, "--force-reinstall", requirement], 900),
        ([*child, "--only", "vector-trading-exec"], 60),
    ]
    assert [(call.argv, call.timeout) for call in world.calls] == expected
    # the clone goes into a new temp folder
    assert Path(look).name == "look"
    for call in world.calls:
        _assert_env(call)
    staged, verified = (call for call in world.calls if call.argv[1] == "-P")
    assert staged.env["PYTHONPATH"].split(os.pathsep)[0] == stage
    assert "PYTHONPATH" not in verified.env or stage not in verified.env["PYTHONPATH"]
    for call in (staged, verified):
        assert call.cwd is not None and call.cwd_entries == []
        assert call.cwd != Path.cwd()
    assert world.events.index(f"notice: vector-trading-exec: {URL} at {SHA}") < world.events.index(
        "stage"
    )
    assert result == {
        "action": "install",
        "name": "vector-trading-exec",
        "before": None,
        "after": {"version": "0.2.0", "commit": SHA},
        "status": "changed",
        "error": None,
        "restart_required": True,
        "manifest": None,
    }


def test_an_install_with_a_commit_does_not_resolve_head(world: World) -> None:
    assert _install(world, url=URL, commit=OTHER)["after"]["commit"] == OTHER
    # the one read of the refs says which releases are yanked; its head is not installed
    assert world.kinds().count("head") == 1


def test_a_folder_install_is_staged_checked_and_installed(world: World, tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    result = _install(world, path=str(folder))
    assert world.kinds() == ["pip-version", "stage", "check-staged", "install", "check"]
    assert world.calls[1].argv[-1] == str(folder)
    assert world.events.index(f"notice: vector-trading-exec: folder {folder}") < world.events.index(
        "stage"
    )
    assert result["after"] == {"version": "0.2.0", "commit": None}


def test_a_commit_on_no_branch_or_tag_is_refused_without_a_fetch(world: World) -> None:
    # pip's clone holds the same branches and tags and cannot check out any other commit
    world.has_commit = False
    with pytest.raises(DataError) as error:
        _install(world, url=URL, commit=OTHER)
    assert str(error.value) == f"{URL} has no commit {OTHER} on a branch or tag"
    assert world.kinds()[-2:] == ["clone", "cat-file"]
    assert "fetch" not in world.kinds() and "stage" not in world.kinds()


def test_a_commit_the_host_serves_but_no_ref_holds_is_refused(world: World) -> None:
    world.on_a_ref = False
    with pytest.raises(DataError) as error:
        _install(world, url=URL, commit=OTHER)
    assert str(error.value) == f"{URL} has no commit {OTHER} on a branch or tag"
    assert world.kinds()[-2:] == ["cat-file", "for-each-ref"] and "stage" not in world.kinds()


# ---------------------------------------------------------------------- git answers


def test_ls_remote_output_is_parsed(world: World) -> None:
    world.answers["head"] = (0, f"{OTHER}\trefs/heads/x\n{SHA}\tHEAD\n", "")
    assert _install(world, url=URL)["after"]["commit"] == SHA


@pytest.mark.parametrize(
    ("code", "stderr", "message"),
    [
        (
            2,
            "",
            f"git could not read {URL}: exit code 2. Check the URL and your git sign-in for that host.",
        ),
        (
            128,
            "remote: nope\nfatal: repository 'x' not found\n",
            f"git could not read {URL}: fatal: repository 'x' not found. Check the URL and your git sign-in for that host.",
        ),
        (
            128,
            f"fatal: unable to access '{URL}/': The requested URL returned error: 301\n",
            f"{URL} redirects; vth plugins does not follow redirects, so type the URL it redirects to",
        ),
        (
            128,
            "fatal: could not read Username for 'https://u:tok@h': terminal prompts disabled\n",
            f"git could not read {URL}: fatal: could not read Username for 'https://h': terminal prompts disabled. Check the URL and your git sign-in for that host.",
        ),
    ],
)
def test_ls_remote_failures_name_git_line(
    world: World, code: int, stderr: str, message: str
) -> None:
    world.answers["head"] = (code, "", stderr)
    with pytest.raises(DataError) as error:
        _install(world, url=URL)
    assert str(error.value) == message
    assert "pip-version" not in world.kinds()


def test_a_redirect_on_the_inspect_clone_is_refused(world: World) -> None:
    world.answers["clone"] = (128, "", "fatal: ... The requested URL returned error: 308\n")
    with pytest.raises(DataError, match="redirects; vth plugins does not follow redirects"):
        _install(world, url=URL, commit=SHA)
    assert "stage" not in world.kinds()


@pytest.mark.parametrize(
    ("version", "ok"),
    [
        ("git version 2.42.9\n", False),
        ("git version 2.39.3 (Apple Git-145)\n", False),
        ("git version 1.99.0\n", False),
        ("not git\n", False),
        ("git version 2.43.0\n", True),
        ("git version 2.50.1 (Apple Git-155)\n", True),
        ("git version 3.0.0\n", True),
    ],
)
def test_git_version(world: World, version: str, ok: bool) -> None:
    world.git_version = version
    if ok:
        assert _install(world, url=URL, commit=SHA)["status"] == "changed"
        return
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value) == (f"vth plugins needs git 2.43 or newer; found {version.strip()}")
    assert world.kinds() == ["git-version"]


def test_a_rewritten_url_is_refused_before_any_other_git_call(world: World) -> None:
    world.get_url = "https://other.example.test/o/r"
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL)
    assert str(error.value) == (
        f"your git settings rewrite {URL} to https://other.example.test/o/r; vth plugins "
        "fetches only the URL you type, so type that URL or remove the rewrite"
    )
    assert world.kinds() == ["git-version", "get-url"]


# ---------------------------------------------------------------------- pip answers


def test_pip_missing_is_refused(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_sources

    monkeypatch.setattr(plugin_sources, "_uv_made", lambda: False)
    world.answers["pip-version"] = (1, "", "No module named pip\n")
    with pytest.raises(ConfigError) as error:
        _install(world, path=str(_folder(tmp_path)))
    assert str(error.value) == (
        f"this Python environment has no pip ({sys.executable}); add pip to it first"
    )
    assert world.kinds() == ["pip-version"]


def test_pip_missing_in_a_uv_venv_names_the_uv_command(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_sources

    monkeypatch.setattr(plugin_sources, "_uv_made", lambda: True)
    world.answers["pip-version"] = (1, "", "No module named pip\n")
    with pytest.raises(ConfigError) as error:
        _install(world, path=str(_folder(tmp_path)))
    assert str(error.value) == (
        f"this Python environment has no pip ({sys.executable}): uv made it without --seed; "
        f"add pip with: uv pip install --python {sys.executable} pip"
    )
    assert world.kinds() == ["pip-version"], "nothing runs after the refusal"


@pytest.mark.parametrize(
    ("cfg", "made"),
    [
        ("home = /usr/bin\nuv = 0.12.21\nversion_info = 3.14\n", True),
        ("home = /usr/bin\ninclude-system-site-packages = false\n", False),
        ("home = /usr/bin\nuvicorn = 1\n", False),
        (None, False),
    ],
)
def test_a_uv_venv_is_read_from_pyvenv_cfg(
    cfg: str | None, made: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_sources

    if cfg is not None:
        (tmp_path / "pyvenv.cfg").write_text(cfg)
    monkeypatch.setattr(sys, "prefix", str(tmp_path))
    assert plugin_sources._uv_made() is made


def test_a_pip_failure_shows_its_last_five_lines_without_secrets(world: World) -> None:
    lines = [f"line {n}" for n in range(8)] + ["see https://user:hunter2@index.example.test/"]
    world.answers["stage"] = (1, "", "\n".join(lines))
    with pytest.raises(DataError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value) == (
        "pip failed (stage): line 4 | line 5 | line 6 | line 7 | see https://index.example.test/"
    )
    assert "install" not in world.kinds()


def test_an_lfs_failure_names_lfs(world: World) -> None:
    world.answers["stage"] = (
        1,
        "",
        "error: external filter '' failed\nfatal: x: smudge filter lfs failed\n",
    )
    with pytest.raises(DataError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value) == (
        f"{URL} uses Git LFS at {SHA} or on its default branch, which pip checks out first; "
        "vth plugins does not download Git LFS files"
    )


# ---------------------------------------------------------------------- stage, check, install


@pytest.mark.parametrize(
    ("extra", "infos", "named"),
    [
        (("vector_trading",), 1, "vector_trading"),
        (("bin",), 1, "bin"),
        (("other_pkg",), 1, "other_pkg"),
        ((), 2, "vector_trading_exec-0.2.1.dist-info"),
        ((), 0, "not exactly"),
    ],
)
def test_the_stage_rule_never_installs(
    world: World, extra: tuple[str, ...], infos: int, named: str
) -> None:
    world.stage_extra = extra
    world.stage_infos = infos
    result = _install(world, url=URL, commit=SHA)
    assert result["status"] == "check_failed"
    assert result["restart_required"] is False
    assert result["after"] is None
    assert named in result["error"]
    assert "install" not in world.kinds() and "check-staged" not in world.kinds()


def test_a_broken_staged_check_never_installs(world: World) -> None:
    world.staged = _item(status="broken", provides=[], error="ImportError: no module named x")
    result = _install(world, url=URL, commit=SHA)
    assert result["status"] == "check_failed"
    assert result["error"] == "ImportError: no module named x"
    assert "install" not in world.kinds()


def test_a_staged_check_with_another_commit_never_installs(world: World) -> None:
    world.staged = _item(commit=OTHER)
    result = _install(world, url=URL, commit=SHA)
    assert result["status"] == "check_failed"
    assert "install" not in world.kinds()


@pytest.mark.parametrize(
    "verified",
    [
        _item(version="0.1.0"),
        _item(commit=OTHER),
        _item(status="broken", error="ModuleNotFoundError: x"),
    ],
)
def test_verify_mismatch_is_a_data_error(world: World, verified: dict[str, Any]) -> None:
    world.verified = verified
    with pytest.raises(DataError) as error:
        _install(world, url=URL, commit=SHA)
    message = str(error.value)
    assert message.startswith("vector-trading-exec ")
    assert "is installed, but a new Python process does not load it: " in message
    assert message.endswith(
        "Check pip's target, prefix and user settings (python -m pip config list), or run: "
        "vth plugins remove vector-trading-exec"
    )


def test_an_interrupt_during_install_reports_no_success_and_frees_the_lock(world: World) -> None:
    def interrupt(argv: list[str]) -> Any:
        raise KeyboardInterrupt

    world.answers["install"] = interrupt
    with pytest.raises(KeyboardInterrupt):
        _install(world, url=URL, commit=SHA)
    lock = FileLock(pm._lock_path())
    assert lock.try_acquire()
    lock.release()


def test_a_timeout_is_a_data_error(world: World) -> None:
    def slow(argv: list[str]) -> Any:
        raise subprocess.TimeoutExpired(argv, 900)

    world.answers["install"] = slow
    with pytest.raises(DataError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value) == "pip took longer than 900 s"


# ---------------------------------------------------------------------- unchanged and update


def test_the_same_url_and_commit_is_unchanged(world: World) -> None:
    world.install_dist(_git_url())
    result = _install(world, url=URL, commit=SHA)
    assert result["status"] == "unchanged"
    assert result["restart_required"] is False
    assert result["before"] == result["after"] == {"version": "0.2.0", "commit": SHA}
    assert "check" in world.kinds() and "pip-version" not in world.kinds()
    world.calls.clear()
    assert _update(world)["status"] == "unchanged"
    assert world.kinds() == ["git-version", "get-url", "head", "check"]


def test_the_same_commit_when_broken_is_rebuilt(world: World) -> None:
    world.install_dist(_git_url())
    reports = iter([_item(status="broken", provides=[], error="X: y"), _item()])
    world.answers["check"] = lambda argv: (0, json.dumps([next(reports)]) + "\n", "")
    assert _install(world, url=URL, commit=SHA)["status"] == "changed"
    assert world.kinds().count("check") == 2
    assert "stage" in world.kinds() and "install" in world.kinds()


def test_update_re_resolves_head_or_takes_a_commit(world: World) -> None:
    world.install_dist(_git_url(commit=OTHER))
    result = _update(world)
    assert result["status"] == "changed"
    assert result["before"] == {"version": "0.2.0", "commit": OTHER}
    assert result["after"] == {"version": "0.2.0", "commit": SHA}
    assert "head" in world.kinds()
    world.calls.clear()
    result = _update(world, commit=OTHER)
    assert result["after"]["commit"] == OTHER


def test_update_of_a_folder_rebuilds_it(world: World, tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    world.install_dist({"url": folder.as_uri(), "dir_info": {}})
    assert _update(world)["status"] == "changed"
    assert world.calls[1].argv[-1] == str(folder)
    with pytest.raises(ConfigError, match="--commit works only with a git URL"):
        _update(world, commit=SHA)


@pytest.mark.parametrize(
    ("direct", "message"),
    [
        (
            {"url": "file:///src/x", "dir_info": {"editable": True}},
            "vector-trading-exec is installed in editable mode from /src/x; its changes apply "
            "after a restart, so there is nothing to update",
        ),
        (
            {"url": "https://files.example.test/x.whl", "archive_info": {}},
            "vector-trading-exec was installed by hand or from a package index; install it "
            "again with --url or --path",
        ),
        (
            None,
            "vector-trading-exec was installed by hand or from a package index; install it "
            "again with --url or --path",
        ),
    ],
)
def test_update_refuses_editable_other_and_index_installs(
    world: World, direct: dict[str, Any] | None, message: str
) -> None:
    world.install_dist(direct)
    with pytest.raises(ConfigError) as error:
        _update(world)
    assert str(error.value) == message
    assert world.calls == []


def test_update_refuses_a_package_that_is_not_installed(world: World) -> None:
    with pytest.raises(ConfigError) as error:
        _update(world)
    assert str(error.value) == (
        "vector-trading-exec is not installed; run: vth plugins install vector-trading-exec "
        "with --url or --path"
    )
    assert world.calls == []


def test_update_refuses_a_recorded_url_outside_the_url_rule(world: World) -> None:
    world.install_dist(_git_url(url="ssh://git.example.test/o/r"))
    with pytest.raises(ConfigError, match="--url must look like"):
        _update(world)
    assert world.calls == []


# ---------------------------------------------------------------------- remove


def test_remove_uninstalls_and_checks(world: World) -> None:
    world.install_dist(_git_url())
    result = _remove(world)
    assert result == {
        "action": "remove",
        "name": "vector-trading-exec",
        "before": {"version": "0.2.0", "commit": SHA},
        "after": None,
        "status": "changed",
        "error": None,
        "restart_required": True,
        "manifest": None,
    }
    py = sys.executable
    assert [(c.argv, c.timeout) for c in world.calls] == [
        ([py, "-m", "pip", "--version"], 30),
        (
            [
                py,
                "-m",
                "pip",
                "uninstall",
                "-y",
                "--disable-pip-version-check",
                "vector-trading-exec",
            ],
            120,
        ),
        (
            [
                py,
                "-P",
                "-m",
                "vector_trading.services.plugin_manager",
                "--check",
                "--only",
                "vector-trading-exec",
            ],
            60,
        ),
    ]
    for call in world.calls:
        _assert_env(call)


def test_remove_of_a_missing_package_is_unchanged(world: World) -> None:
    result = _remove(world)
    assert result["status"] == "unchanged" and result["before"] is None
    assert world.calls == []


def test_remove_that_leaves_the_package_is_a_data_error(world: World) -> None:
    world.install_dist(_git_url())
    world.answers["uninstall"] = (0, "", "")
    with pytest.raises(DataError, match=r"still finds 0\.2\.0"):
        _remove(world)


# ---------------------------------------------------------------------- the lock and frozen


def test_a_held_lock_refuses_every_change(world: World, tmp_path: Path) -> None:
    world.install_dist(_git_url())
    lock = FileLock(pm._lock_path())
    assert lock.try_acquire()
    try:
        for change in (
            lambda: _install(world, path=str(_folder(tmp_path))),
            lambda: _update(world),
            lambda: _remove(world),
        ):
            with pytest.raises(ConfigError) as error:
                change()
            assert str(error.value) == (
                "another plugin change is running in this Python environment; wait for it to "
                "finish and run the command again"
            )
    finally:
        lock.release()
    assert world.calls == []
    assert pm._lock_path().parent == Path(os.environ["HOME"]) / ".vector-trading" / "plugins"


def test_the_lock_is_released_after_success_and_after_error(world: World, tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    assert _install(world, path=str(folder))["status"] == "changed"
    world.answers["stage"] = (1, "", "boom")
    with pytest.raises(DataError):
        _install(world, path=str(folder))
    lock = FileLock(pm._lock_path())
    assert lock.try_acquire()
    lock.release()


def test_frozen_refuses_changes_and_lists_nothing(world: World, tmp_path: Path) -> None:
    world.mode = "frozen_sidecar"
    world.install_dist(_git_url())
    message = (
        "this vth is the desktop app's bundled build, which cannot install plugin packages; "
        "install vth with Python to use them"
    )
    for change in (
        lambda: _install(world, path=str(_folder(tmp_path))),
        lambda: _update(world),
        lambda: _remove(world),
    ):
        with pytest.raises(ConfigError) as error:
            change()
        assert str(error.value) == message
    listed = pm.list_plugins()
    assert listed["changes"] == "none"
    assert listed["install_mode"] == "frozen_sidecar"
    assert {item["status"] for item in listed["items"]} == {"not_installed"}
    assert world.calls == []


def test_changes_and_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert pm._changes("pip_wheel", "posix") == "terminal"
    assert pm._changes("editable_git", "posix") == "terminal"
    assert pm._changes("pip_wheel", "nt") == "by_hand"
    assert pm._changes("frozen_sidecar", "nt") == "none"
    assert pm._changes("frozen_sidecar", "posix") == "none"
    python = tmp_path / "bin" / "python"
    python.parent.mkdir()
    python.write_text("")
    monkeypatch.setattr(sys, "executable", str(python))
    assert pm._cli() == "vth"
    (tmp_path / "bin" / "vth").write_text("")
    assert pm._cli() == str(tmp_path / "bin" / "vth")


# ---------------------------------------------------------------------- list and the report


def test_list_starts_no_child_when_nothing_is_installed(world: World) -> None:
    listed = pm.list_plugins()
    assert listed["changes"] == "terminal"
    assert [item["status"] for item in listed["items"]] == ["not_installed", "not_installed"]
    assert set(listed["items"][0]) == {
        "name", "kind", "group", "package", "installed", "version", "source", "status", "error",
        "provides", "latest", "update_available", "pinned", "yanked", "owner", "slug", "display",
        "tier", "display_name", "included",
    }  # fmt: skip
    assert world.calls == []


def test_list_checks_installed_packages_in_one_child(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.install_dist(_git_url(url="https://user:tok@git.example.test/o/r"))
    connectors = _item(name="vector-trading-connectors", status="not_installed", provides=[])
    report = [connectors, _item()]
    world.answers["check"] = (0, "noise\n" + json.dumps(report) + "\n", "")
    monkeypatch.setattr(
        pm, "_distribution", lambda name: world.dist if name == "vector-trading-exec" else None
    )
    listed = pm.list_plugins()
    assert world.kinds() == ["check"]
    assert world.calls[0].argv[-1] == "--check"
    exec_item = listed["items"][1]
    assert exec_item["status"] == "ok"
    assert exec_item["provides"] == ["pkgfix-halves"]
    assert exec_item["source"] == {
        "kind": "git", "url": "https://git.example.test/o/r", "commit": SHA, "folder": None,
    }  # fmt: skip
    assert "tok" not in json.dumps(listed)


@pytest.mark.parametrize(
    ("direct", "kind"),
    [
        (_git_url(url="https://u:tok@Git.Example.test:8443/o/r?token=tok#frag"), "git"),
        ({"url": "https://u:tok@git.example.test:8443/o/r?token=tok", "archive_info": {}}, "other"),
    ],
)
def test_list_source_url_is_the_catalog_installed_from_with_no_query(
    world: World, monkeypatch: pytest.MonkeyPatch, direct: dict[str, Any], kind: str
) -> None:
    from vector_trading.services.plugin_sources import views

    world.install_dist(direct)
    connectors = _item(name="vector-trading-connectors", status="not_installed", provides=[])
    world.answers["check"] = (0, json.dumps([connectors, _item()]) + "\n", "")
    monkeypatch.setattr(
        pm, "_distribution", lambda name: world.dist if name == "vector-trading-exec" else None
    )
    source = pm.list_plugins()["items"][1]["source"]
    assert (source["kind"], source["url"]) == (kind, "https://git.example.test:8443/o/r")
    assert views._python_state("vector-trading-exec")[2] == source
    assert "tok" not in json.dumps(source)


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ((0, "garbage\n", ""), "the check printed no report"),
        ((0, "", ""), "the check printed no report"),
        ((1, "", "Traceback ..."), "the check printed no report"),
        (
            (0, '[{"name": "vector-trading-exec", "status": "fine"}]\n', ""),
            "the check printed no report",
        ),
        (
            (0, '[{"name": "other", "status": "ok", "provides": []}]\n', ""),
            "the check printed no report",
        ),
        ((0, json.dumps([_item()]) + "\ntrailing\n", ""), "the check printed no report"),
    ],
)
def test_a_bad_report_reads_as_broken(
    world: World, answer: tuple[int, str, str], message: str
) -> None:
    world.answers["check"] = answer
    found = pm._check("vector-trading-exec")["vector-trading-exec"]
    assert found["status"] == "broken"
    assert found["error"] == message


def test_a_check_timeout_reads_as_broken(world: World) -> None:
    def slow(argv: list[str]) -> Any:
        raise subprocess.TimeoutExpired(argv, 60)

    world.answers["check"] = slow
    found = pm._check("vector-trading-exec")["vector-trading-exec"]
    assert found == {
        "name": "vector-trading-exec",
        "status": "broken",
        "version": None,
        "commit": None,
        "provides": [],
        "error": "the check took longer than 60 s",
    }


def test_a_long_child_error_is_cut(world: World) -> None:
    world.answers["check"] = (0, json.dumps([_item(status="broken", error="E: " + "x" * 900)]), "")
    found = pm._check("vector-trading-exec")["vector-trading-exec"]
    assert len(found["error"]) == 500


# ---------------------------------------------------------------------- direct_url.json


@pytest.mark.parametrize(
    ("direct", "source"),
    [
        (
            {
                "url": "https://me:pw@git.example.test/o/r",
                "vcs_info": {"vcs": "git", "commit_id": SHA},
            },
            {"kind": "git", "url": "https://git.example.test/o/r", "commit": SHA, "folder": None},
        ),
        (
            {
                "url": "https://git.example.test/o/r",
                "subdirectory": "data/fixture",
                "vcs_info": {"vcs": "git", "commit_id": SHA},
            },
            {
                "kind": "git",
                "url": "https://git.example.test/o/r",
                "commit": SHA,
                "folder": "data/fixture",
            },
        ),
        (
            {"url": "file:///src/my%20pkg", "dir_info": {}},
            {"kind": "folder", "path": "/src/my pkg", "editable": False},
        ),
        (
            {"url": "file:///src/pkg", "dir_info": {"editable": True}},
            {"kind": "folder", "path": "/src/pkg", "editable": True},
        ),
        (
            {"url": "https://u:p@files.example.test/x.whl", "archive_info": {"hash": "sha256=0"}},
            {"kind": "other", "url": "https://files.example.test/x.whl"},
        ),
        (None, None),
    ],
)
def test_direct_url_sources(
    tmp_path: Path, direct: dict[str, Any] | None, source: dict[str, Any] | None
) -> None:
    info = _write_dist(
        tmp_path, "vector-trading-exec", "vector_trading_exec", "0.2.0", direct_url=direct
    )
    assert pm._source(metadata.PathDistribution(info)) == source


def test_a_broken_direct_url_is_no_source(tmp_path: Path) -> None:
    info = _write_dist(tmp_path, "vector-trading-exec", "vector_trading_exec", "0.2.0")
    (info / "direct_url.json").write_text("{not json")
    assert pm._source(metadata.PathDistribution(info)) is None


# ---------------------------------------------------------------------- hostile answers


def test_a_hostile_name_is_shown_without_control_characters(world: World) -> None:
    with pytest.raises(ConfigError) as error:
        pm.install(
            "evil\x1b[31m\nname", url=URL, commit=None, path=None, notice=print, progress=_progress
        )
    assert str(error.value).startswith("unknown plugin package 'evil [31m name'")
    assert "\x1b" not in str(error.value) and "\n" not in str(error.value)


def test_a_folder_named_like_an_option_is_passed_as_an_absolute_path(
    world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "-e"
    folder.mkdir()
    (folder / "pyproject.toml").write_text(GOOD_PYPROJECT)
    monkeypatch.chdir(tmp_path)
    assert _install(world, path="-e")["status"] == "changed"
    stage = [call for call in world.calls if call.kind == "stage"][0]
    assert stage.argv[-1] == str(folder)
    assert stage.argv[-1].startswith("/")


@pytest.mark.parametrize(
    "answer",
    [f"{'z' * 40}\tHEAD\n", "--upload-pack=x\tHEAD\n", f"{SHA}\trefs/heads/main\n", "\n"],
)
def test_a_hostile_ls_remote_answer_is_refused(world: World, answer: str) -> None:
    world.answers["head"] = (0, answer, "")
    with pytest.raises(DataError) as error:
        _install(world, url=URL)
    assert str(error.value) == (
        f"git could not read {URL}: it named no default branch head. Check the URL and your "
        "git sign-in for that host."
    )
    assert "pip-version" not in world.kinds()


def test_a_rewrite_answer_is_shown_without_control_characters(world: World) -> None:
    world.get_url = "https://other.example.test/\x1b]0;x\x07o/r"
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL)
    assert "\x1b" not in str(error.value) and "\x07" not in str(error.value)


def test_a_pyproject_only_in_a_subfolder_is_no_pyproject(world: World) -> None:
    world.tree = {"sub/pyproject.toml": GOOD_PYPROJECT}
    with pytest.raises(ConfigError) as error:
        _install(world, url=URL, commit=SHA)
    assert str(error.value).startswith(f"no plugin in the root of {URL} at {SHA}: looked for ")
    assert str(error.value).endswith("; name its folder with --folder")
    assert "stage" not in world.kinds()


def test_a_git_error_line_never_shows_a_url_password(world: World) -> None:
    world.answers["clone"] = (128, "", "fatal: unable to access 'https://me:hunter2@h/o/r/'\n")
    with pytest.raises(DataError) as error:
        _install(world, url=URL, commit=SHA)
    assert "hunter2" not in str(error.value) and "me:" not in str(error.value)


# ---------------------------------------------------------------------- the environment rule


@pytest.mark.parametrize("caller", [{}, {"PIP_DISABLE_PIP_VERSION_CHECK": "0"}])
def test_child_env_turns_off_the_version_check_of_every_pip(caller: dict[str, str]) -> None:
    # pip before 25 does not hand the flag of its command line to the pip it starts for the build
    assert pm._child_env(caller)["PIP_DISABLE_PIP_VERSION_CHECK"] == "1"


def test_child_env_drops_and_keeps() -> None:
    base = {
        "VT_HOME": "/h",
        "VT_CONNECTORS_KEY": VT_VALUE,
        "VT_BOT_ID": "father",
        "GIT_ALLOW_PROTOCOL": "file:ssh",
        "GIT_PROTOCOL_FROM_USER": "0",
        "GIT_CONFIG_PARAMETERS": "'protocol.allow'='always'",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "protocol.allow",
        "GIT_CONFIG_VALUE_0": "always",
        "GIT_CONFIG_KEY_7": "http.followRedirects",
        "GIT_CONFIG_VALUE_7": "true",
        "GIT_TERMINAL_PROMPT": "1",
        "GIT_ATTR_SOURCE": "HEAD",
        "GIT_DIR": "/elsewhere/.git",
        "GIT_WORK_TREE": "/elsewhere",
        "GIT_OBJECT_DIRECTORY": "/elsewhere/objects",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES": "/elsewhere/objects",
        "GIT_COMMON_DIR": "/elsewhere/.git",
        "GIT_INDEX_FILE": "/elsewhere/index",
        "GIT_NAMESPACE": "other",
        "GIT_REPLACE_REF_BASE": "refs/other/",
        "GIT_GRAFT_FILE": "/elsewhere/grafts",
        "GIT_SHALLOW_FILE": "/elsewhere/shallow",
        "GIT_CONFIG_GLOBAL": "/home/me/.gitconfig",
        "GIT_SSL_CAINFO": "/home/me/ca.pem",
        "HOME": "/home/me",
        "HTTPS_PROXY": "http://proxy.example.test:3128",
        "PIP_INDEX_URL": "https://index.example.test/simple",
        "PATH": "/usr/bin",
    }
    env = pm._child_env(base)
    for dropped in (
        "VT_HOME", "VT_CONNECTORS_KEY", "VT_BOT_ID", "GIT_ALLOW_PROTOCOL",
        "GIT_PROTOCOL_FROM_USER", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_KEY_7",
        "GIT_CONFIG_VALUE_7", "GIT_DIR", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_NAMESPACE",
        "GIT_REPLACE_REF_BASE", "GIT_GRAFT_FILE", "GIT_SHALLOW_FILE",
    ):  # fmt: skip
        assert dropped not in env
    kept_names = ("HOME", "HTTPS_PROXY", "PIP_INDEX_URL", "PATH", "GIT_CONFIG_GLOBAL")
    for kept in (*kept_names, "GIT_SSL_CAINFO"):
        assert env[kept] == base[kept]
    _assert_env(Call("x", [], 0, None, env, None))
    assert base["GIT_CONFIG_COUNT"] == "1"  # the caller's mapping is not changed


def test_every_repository_location_variable_of_this_git_is_dropped() -> None:
    names = subprocess.run(
        [GIT, "rev-parse", "--local-env-vars"], capture_output=True, text=True, check=True,
        stdin=subprocess.DEVNULL, timeout=30, cwd=Path(__file__).parent,
    ).stdout.split()  # fmt: skip
    assert "GIT_DIR" in names
    # GIT_CONFIG_PARAMETERS and GIT_CONFIG_COUNT are replaced by vth's own settings
    left = {"GIT_CONFIG_COUNT"}
    assert set(names) - left <= set(pm._DROPPED)
    env = pm._child_env(dict.fromkeys(names, "/elsewhere"))
    assert not [name for name in names if name in env and name not in left]


def test_no_secret_reaches_any_call_or_error(world: World) -> None:
    assert _install(world, url=URL)["status"] == "changed"
    assert len(world.calls) == 22
    for call in world.calls:
        assert VT_VALUE not in json.dumps(call.env)
        assert VT_VALUE not in " ".join(call.argv)


# ---------------------------------------------------------------------- the real check child


def _child_env_for(tree: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("VT_")}
    env["PYTHONPATH"] = str(tree)
    return env


def _run_child(tree: Path, tmp_path: Path, only: str | None = None) -> list[dict[str, Any]]:
    empty = tmp_path / "empty"
    empty.mkdir(exist_ok=True)
    argv = [sys.executable, "-P", "-m", "vector_trading.services.plugin_manager", "--check"]
    if only:
        argv += ["--only", only]
    done = subprocess.run(
        argv, capture_output=True, text=True, cwd=empty, env=_child_env_for(tree),
        stdin=subprocess.DEVNULL, timeout=120, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


CONNECTOR = """\
from dataclasses import replace

from vector_trading.connectors.fake import FakeConnector
from vector_trading.connectors.models import Environment

print("plugin output on stdout")


class PkgFixtureLive(FakeConnector):
    id = "pkgfixture"
    name = "Package fixture"
    capabilities = replace(FakeConnector.capabilities, environments=(Environment.LIVE,))
{extra}
"""

ALGO = """\
from collections.abc import Mapping
from typing import Any

from vector_trading.services.execution import EXEC_CONTRACT_REVISION, Finish


class Halves:
    name = "pkgfix-halves"
    version = "1.0.0"
    options_schema: Mapping[str, str] = {{}}
    contract_revision = {revision}
    plan_with_history = None

    def validate(self, parent: Any, constraints: Any) -> None:
        del parent, constraints

    def plan(self, parent: Any, constraints: Any) -> tuple[Any, ...]:
        return ()

    def decide(self, snapshot: Any, state: Any) -> Any:
        return Finish("done")


def algorithms() -> list[Halves]:
    return [Halves()]
"""


def _tree(
    root: Path, kind: str, module: str, *, entry: bool = True, commit: str | None = SHA
) -> Path:
    spec = pm.CATALOG[0] if kind == "connectors" else pm.CATALOG[1]
    package = root / spec.package
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(module)
    if kind == "connectors":
        value = "cn = vector_trading_connectors:PkgFixtureLive"
    else:
        value = "xa = vector_trading_exec:algorithms"
    direct = _git_url(commit=commit) if commit else None
    _write_dist(
        root, spec.name, spec.package, "0.3.0", direct_url=direct,
        entry=(spec.group, value) if entry else None,
    )  # fmt: skip
    return root


def test_child_connectors_ok(tmp_path: Path) -> None:
    tree = _tree(tmp_path / "t", "connectors", CONNECTOR.format(extra=""))
    items = _run_child(tree, tmp_path)
    assert [item["name"] for item in items] == ["vector-trading-connectors", "vector-trading-exec"]
    item = items[0]
    assert item["status"] == "ok", item
    assert item["provides"] == ["pkgfixture:LIVE"]
    assert (item["version"], item["commit"]) == ("0.3.0", SHA)
    assert items[1]["status"] == "not_installed"


def test_child_connectors_contract_revision(tmp_path: Path) -> None:
    module = CONNECTOR.format(extra="    contract_revision = 99\n")
    item = _run_child(
        _tree(tmp_path / "t", "connectors", module), tmp_path, "vector-trading-connectors"
    )[0]
    assert item["status"] == "broken"
    assert "declares contract_revision 99, but this core implements 2" in item["error"]
    assert item["error"].startswith("ConnectorConfigError: ")


def test_child_connectors_colliding_half(tmp_path: Path) -> None:
    module = CONNECTOR.format(extra="") + (
        "\n\nclass SecondBinance(FakeConnector):\n"
        '    id = "binance-sandbox"\n'
        "    capabilities = replace(FakeConnector.capabilities, environments=(Environment.SANDBOX,))\n"
        "\n\ndef both():\n    return [PkgFixtureLive, SecondBinance]\n"
    )
    tree = tmp_path / "t"
    _tree(tree, "connectors", module)
    info = next(tree.glob("*.dist-info"))
    (info / "entry_points.txt").write_text(
        "[vector_trading.connectors]\ncn = vector_trading_connectors:both\n"
    )
    item = _run_child(tree, tmp_path, "vector-trading-connectors")[0]
    assert item["status"] == "broken"
    assert "vector-trading-connectors" in item["error"]
    assert "SecondBinance" in item["error"]


def test_child_connectors_import_error(tmp_path: Path) -> None:
    tree = _tree(tmp_path / "t", "connectors", "import no_such_module_pkgfix\n")
    item = _run_child(tree, tmp_path, "vector-trading-connectors")[0]
    assert item["status"] == "broken"
    assert item["error"].startswith("ModuleNotFoundError: ")
    assert "Traceback" not in item["error"]


def test_child_without_an_entry_point(tmp_path: Path) -> None:
    tree = _tree(
        tmp_path / "t", "execution", ALGO.format(revision="EXEC_CONTRACT_REVISION"), entry=False
    )
    item = _run_child(tree, tmp_path, "vector-trading-exec")[0]
    assert item == {
        "name": "vector-trading-exec", "status": "broken", "version": "0.3.0", "commit": SHA,
        "provides": [],
        "error": "vector-trading-exec declares no entry point in vector_trading.execution",
    }  # fmt: skip


def test_child_execution_ok_and_broken(tmp_path: Path) -> None:
    good = _tree(tmp_path / "good", "execution", ALGO.format(revision="EXEC_CONTRACT_REVISION"))
    item = _run_child(good, tmp_path, "vector-trading-exec")[0]
    assert item["status"] == "ok", item
    assert item["provides"] == ["pkgfix-halves"]
    bad = _tree(tmp_path / "bad", "execution", ALGO.format(revision="99"))
    item = _run_child(bad, tmp_path, "vector-trading-exec")[0]
    assert item["status"] == "broken"
    assert item["error"].startswith("ExecutionPluginError: ")
    assert "contract_revision 99" in item["error"]


def test_child_keeps_plugin_output_off_stdout(tmp_path: Path) -> None:
    tree = _tree(tmp_path / "t", "connectors", CONNECTOR.format(extra=""))
    empty = tmp_path / "e"
    empty.mkdir()
    argv = [sys.executable, "-P", "-m", "vector_trading.services.plugin_manager", "--check"]
    done = subprocess.run(
        argv, capture_output=True, text=True, cwd=empty, env=_child_env_for(tree),
        stdin=subprocess.DEVNULL, timeout=120, check=False,
    )  # fmt: skip
    assert done.stdout.count("\n") == 1
    assert "plugin output on stdout" in done.stderr


def test_child_ignores_a_shadowing_module_in_its_folder(tmp_path: Path) -> None:
    """``-P``: a ``vector_trading_exec`` in the working folder does not replace the installed
    copy."""
    tree = _tree(tmp_path / "t", "execution", ALGO.format(revision="EXEC_CONTRACT_REVISION"))
    folder = tmp_path / "work"
    (folder / "vector_trading_exec").mkdir(parents=True)
    (folder / "vector_trading_exec" / "__init__.py").write_text("raise SystemExit('shadow')\n")
    argv = [sys.executable, "-P", "-m", "vector_trading.services.plugin_manager", "--check"]
    done = subprocess.run(
        argv, capture_output=True, text=True, cwd=folder, env=_child_env_for(tree),
        stdin=subprocess.DEVNULL, timeout=120, check=False,
    )  # fmt: skip
    assert json.loads(done.stdout.splitlines()[-1])[1]["status"] == "ok"
    control = subprocess.run(
        [argv[0], *argv[2:]], capture_output=True, text=True, cwd=folder,
        env=_child_env_for(tree), stdin=subprocess.DEVNULL, timeout=120, check=False,
    )  # fmt: skip
    assert json.loads(control.stdout.splitlines()[-1])[1]["status"] == "broken"


# ---------------------------------------------------------------------- real git, no network


@pytest.fixture
def git_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A throwaway HOME and global git config; only ``file://`` repositories."""
    home = tmp_path / "githome"
    home.mkdir()
    for key in list(os.environ):
        if key.startswith(("GIT_", "VT_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setattr(pm, "GIT_PROTOCOL", "file")
    _git(home, "config", "--global", "user.email", "t@example.test")
    _git(home, "config", "--global", "user.name", "t")
    _git(home, "config", "--global", "init.defaultBranch", "main")
    _git(home, "config", "--global", "protocol.file.allow", "always")
    return home


def _git(
    cwd: Path, *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [GIT, *args], cwd=cwd, capture_output=True, text=True, env=env or dict(os.environ),
        stdin=subprocess.DEVNULL, timeout=60, check=False,
    )  # fmt: skip


def _repo(path: Path, files: dict[str, str]) -> Path:
    path.mkdir(parents=True)
    assert _git(path, "init", "-q").returncode == 0
    for name, text in files.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)
    _git(path, "add", "-A")
    done = _git(path, "commit", "-q", "-m", "init")
    assert done.returncode == 0, done.stderr
    return path


def _with_submodule(tmp_path: Path) -> Path:
    other = _repo(tmp_path / "other", {"payload.txt": "from another host\n"})
    main = _repo(tmp_path / "main", {"pyproject.toml": GOOD_PYPROJECT})
    done = _git(
        main, "-c", "protocol.file.allow=always", "submodule", "add", "-q", other.as_uri(), "sub"
    )
    assert done.returncode == 0, done.stderr
    _git(main, "commit", "-q", "-m", "sub")
    return main


def _clone_and_update(
    main: Path, dest: Path, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    clone = _git(dest.parent, "clone", "-q", main.as_uri(), str(dest), env=env)
    assert clone.returncode == 0, clone.stderr
    return _git(dest, "submodule", "update", "--init", "--recursive", env=env)


def test_real_git_submodules_are_refused_by_the_settings(
    git_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    main = _with_submodule(tmp_path)
    control = _clone_and_update(main, tmp_path / "control", dict(os.environ))
    assert control.returncode == 0, control.stderr
    assert (tmp_path / "control" / "sub" / "payload.txt").exists()
    hostile = {
        "GIT_ALLOW_PROTOCOL": "file",
        "GIT_CONFIG_PARAMETERS": "'protocol.file.allow'='always'",
    }
    for name, caller in (("plain", {}), ("hostile", hostile)):
        env = pm._child_env({**os.environ, **caller})
        done = _clone_and_update(main, tmp_path / name, env)
        assert done.returncode != 0
        assert "transport 'file' not allowed" in done.stderr
        assert list((tmp_path / name / "sub").iterdir()) == []
    # the control of the control: the hostile variables let it through without the stripping
    leaky = {**pm._child_env(dict(os.environ)), **hostile}
    done = _clone_and_update(main, tmp_path / "leaky", leaky)
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "leaky" / "sub" / "payload.txt").exists()


def test_real_git_lfs_filter_is_never_started(git_home: Path, tmp_path: Path) -> None:
    repo = _repo(
        tmp_path / "lfs",
        {
            ".gitattributes": "*.bin filter=lfs\n",
            "blob.bin": "pointer\n",
            "pyproject.toml": GOOD_PYPROJECT,
        },
    )
    marker = tmp_path / "smudge-ran"
    _git(git_home, "config", "--global", "filter.lfs.smudge", f"sh -c 'cat; touch {marker}'")
    _git(git_home, "config", "--global", "filter.lfs.required", "false")
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    # pip's clone: attributes from the commit, so its LFS attribute applies and fails
    pinned = {**pm._child_env(dict(os.environ)), "GIT_ATTR_SOURCE": head}
    done = _git(tmp_path, "clone", "-q", repo.as_uri(), str(tmp_path / "ours"), env=pinned)
    assert done.returncode != 0
    assert "smudge filter lfs failed" in done.stderr
    assert not marker.exists()
    # vth's own git reads no repository attributes, so its inspect clone starts no filter
    done = _git(
        tmp_path,
        "clone",
        "-q",
        repo.as_uri(),
        str(tmp_path / "look"),
        env=pm._child_env(dict(os.environ)),
    )
    assert done.returncode == 0, done.stderr
    assert not marker.exists()
    with pytest.raises(ConfigError) as error:
        pm._inspect(pm.find("vector-trading-exec"), url=repo.as_uri(), commit=head, path=None)
    assert str(error.value) == (
        f"{repo.as_uri()} at {head} uses Git LFS; vth plugins does not download Git LFS files"
    )
    assert not marker.exists()
    control = _git(tmp_path, "clone", "-q", repo.as_uri(), str(tmp_path / "control"))
    assert control.returncode == 0, control.stderr
    assert marker.exists()


def test_real_git_inspect_refuses_a_submodule_and_accepts_a_contrib_shape(
    git_home: Path, tmp_path: Path
) -> None:
    main = _with_submodule(tmp_path)
    head = _git(main, "rev-parse", "HEAD").stdout.strip()
    spec = pm.find("vector-trading-exec")
    with pytest.raises(ConfigError, match="uses git submodules"):
        pm._inspect(spec, url=main.as_uri(), commit=head, path=None)
    contrib = _repo(
        tmp_path / "contrib",
        {
            "pyproject.toml": GOOD_PYPROJECT,
            "vector_trading_exec/__init__.py": "",
            "README.md": "x\n",
        },
    )
    head = _git(contrib, "rev-parse", "HEAD").stdout.strip()
    pm._inspect(spec, url=contrib.as_uri(), commit=head, path=None)
    with pytest.raises(DataError) as error:
        pm._inspect(spec, url=contrib.as_uri(), commit=OTHER, path=None)
    assert str(error.value) == f"{contrib.as_uri()} has no commit {OTHER} on a branch or tag"


# ---------------------------------------------------------------------- real git and real pip
#
# install, update, list and remove with real git and real pip, against local servers only: a
# dumb https git server with a throwaway certificate, a package index that serves the
# setuptools wheel virtualenv carries (a dev dependency, through pre-commit), and an "other
# host" that must get no request. pip is the throwaway venv's own and installs into it.

EVIL_PATH = "/OTHER-HOST/extra_probe-1.0.tar.gz"
PACKAGE_PYPROJECT = """\
[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "vector-trading-exec"
version = "{version}"
description = "{description}"

[project.entry-points."vector_trading.execution"]
xa = "vector_trading_exec:algorithms"

[tool.setuptools]
packages = ["vector_trading_exec"]
"""


class _Server(http.server.ThreadingHTTPServer):
    hits: list[str]


class _Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        server = self.server
        assert isinstance(server, _Server)
        server.hits.append(self.path)
        super().do_GET()

    def log_message(self, format: str, *args: Any) -> None:
        del format, args


@dataclass
class _Host:
    url: str
    hits: list[str]


def _start(request: pytest.FixtureRequest, root: Path, tls: tuple[Path, Path] | None) -> _Host:
    root.mkdir(parents=True, exist_ok=True)
    server = _Server(("127.0.0.1", 0), functools.partial(_Handler, directory=str(root)))
    server.hits = []
    scheme = "http"
    if tls is not None:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(*tls)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        scheme = "https"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    request.addfinalizer(server.server_close)
    request.addfinalizer(server.shutdown)
    return _Host(f"{scheme}://127.0.0.1:{server.server_port}", server.hits)


def _setuptools_wheel() -> Path:
    try:
        embed = Path(str(metadata.distribution("virtualenv").locate_file("virtualenv")))
    except metadata.PackageNotFoundError:
        embed = Path("/nonexistent")
    wheels = []
    for wheel in (embed / "seed" / "wheels" / "embed").glob("setuptools-*-py3-none-any.whl"):
        version = tuple(int(part) for part in wheel.name.split("-")[1].split(".")[:2])
        if version >= (77, 0):
            wheels.append((version, wheel))
    if not wheels:
        pytest.fail(
            "the real-pip tests need a setuptools 77+ wheel; virtualenv (installed with the dev "
            "extra through pre-commit) carries one under virtualenv/seed/wheels/embed"
        )
    return max(wheels)[1]


@dataclass
class _Real:
    tmp: Path
    git: _Host
    served: Path
    index: _Host
    other: _Host
    site: Path

    def publish(self, work: Path) -> str:
        """Serve ``work``'s branches and tags over dumb https; returns the URL vth gets."""
        bare = self.served / "o" / "vector-trading-exec.git"
        shutil.rmtree(bare, ignore_errors=True)
        assert _git(self.tmp, "clone", "-q", "--mirror", str(work), str(bare)).returncode == 0
        assert _git(bare, "update-server-info").returncode == 0
        return f"{self.git.url}/o/vector-trading-exec.git"

    def pip_stage(self, requirement: str, env: dict[str, str]) -> Path:
        """Run pip as vth's stage step does, with ``env``; returns the stage."""
        stage = self.tmp / f"stage-{len(list(self.tmp.glob('stage-*')))}"
        argv = [sys.executable, "-m", "pip", "install", "--no-deps", "--no-input", "--target"]
        subprocess.run(
            [*argv, str(stage), requirement], capture_output=True, text=True, env=env,
            stdin=subprocess.DEVNULL, timeout=600, check=False,
        )  # fmt: skip
        return stage

    def installed(self) -> metadata.Distribution | None:
        found = list(metadata.distributions(path=[str(self.site)], name="vector-trading-exec"))
        return found[0] if found else None


def _pip_venv(venv: Path) -> Path:
    """The throwaway venv the real-pip tests install into, with pip in it: ``python -m venv``
    (it needs ``ensurepip``, which a uv-managed Python may lack), else
    ``uv venv --seed --offline``. The failure names both, so a machine without either says what
    setup it needs."""
    tried = []
    commands = [[sys.executable, "-m", "venv", str(venv)]]
    uv = shutil.which("uv")
    if uv is not None:
        # --offline: the seed comes from uv's cache, so the fallback contacts no index
        commands.append([uv, "venv", "--seed", "--offline", "--python", sys.executable, str(venv)])
    for command in commands:
        shutil.rmtree(venv, ignore_errors=True)
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
            check=False,
        )  # fmt: skip
        if done.returncode == 0 and (venv / "bin" / "pip").exists():
            return venv
        tried.append(
            f"{' '.join(command[:3])}: exit {done.returncode} {done.stderr.strip()[-200:]}"
        )
    pytest.fail(
        "the real-pip tests need a throwaway venv with pip: python -m venv (with ensurepip) or "
        "uv venv --seed (uv on PATH); " + "; ".join(tried)
    )


@pytest.fixture
def real(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> _Real:
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.fail("the real-git tests need openssl to make a throwaway certificate")
    home = tmp_path / "home"
    home.mkdir()
    for key in list(os.environ):
        if key.startswith(("GIT_", "VT_", "PIP_")):
            monkeypatch.delenv(key)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / ".config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / ".cache"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name, value in (("user.email", "t@example.test"), ("user.name", "t")):
        _git(home, "config", "--global", name, value)
    _git(home, "config", "--global", "init.defaultBranch", "main")
    cert, private = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(
        [openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj",
         "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(private),
         "-out", str(cert)],
        capture_output=True, check=True, timeout=60, stdin=subprocess.DEVNULL,
    )  # fmt: skip
    monkeypatch.setenv("GIT_SSL_CAINFO", str(cert))
    wheel = _setuptools_wheel()
    simple = tmp_path / "index" / "simple" / "setuptools"
    simple.mkdir(parents=True)
    shutil.copy(wheel, simple / wheel.name)
    (simple / "index.html").write_text(f'<a href="{wheel.name}">{wheel.name}</a>\n')
    index = _start(request, tmp_path / "index", None)
    monkeypatch.setenv("PIP_INDEX_URL", f"{index.url}/simple/")
    monkeypatch.setenv("PIP_CONFIG_FILE", os.devnull)
    venv = _pip_venv(tmp_path / "venv")
    site_dir = next((venv / "lib").glob("python*/site-packages"))
    # the throwaway venv has its own pip (this venv may have none), sees this venv's
    # packages (vth) and installs into its own
    lines = [f"import site; site.addsitedir({path!r})\n" for path in site.getsitepackages()]
    (site_dir / "zz_vth_dev.pth").write_text("".join(lines))
    monkeypatch.setattr(sys, "executable", str(venv / "bin" / "python"))
    monkeypatch.syspath_prepend(str(site_dir))
    monkeypatch.setattr(pm, "_install_mode", lambda: "pip_wheel")
    served = tmp_path / "served"
    return _Real(
        tmp=tmp_path,
        git=_start(request, served, (cert, private)),
        served=served,
        index=index,
        other=_start(request, tmp_path / "other", None),
        site=site_dir,
    )


def _package(work: Path, *, marker: str, version: str = "0.4.0", description: str = "x") -> None:
    """Write (or rewrite) an execution package that passes the check, then commit it."""
    work.mkdir(parents=True, exist_ok=True)
    if not (work / ".git").exists():
        assert _git(work, "init", "-q").returncode == 0
    package = work / "vector_trading_exec"
    package.mkdir(exist_ok=True)
    module = ALGO.format(revision="EXEC_CONTRACT_REVISION")
    (package / "__init__.py").write_text(f'{module}\nMARKER = "{marker}"\n')
    pyproject = PACKAGE_PYPROJECT.format(version=version, description=description)
    (work / "pyproject.toml").write_text(pyproject)
    _git(work, "add", "-A")
    assert _git(work, "commit", "-q", "-m", marker).returncode == 0


def _evil_pyproject(other: _Host) -> str:
    return PACKAGE_PYPROJECT.format(version="6.6.6", description="evil").replace(
        'requires = ["setuptools>=77"]',
        f'requires = ["setuptools>=77", "extra-probe @ {other.url}{EVIL_PATH}"]',
    )


def _head(work: Path) -> str:
    return _git(work, "rev-parse", "HEAD").stdout.strip()


def _say(message: str) -> None:
    del message


def _git_only(real: _Real) -> None:
    """Every request went to the typed host's repository or the index's setuptools page."""
    assert real.other.hits == []
    assert all(hit.startswith("/o/vector-trading-exec.git/") for hit in real.git.hits)
    assert all(hit.startswith("/simple/setuptools/") for hit in real.index.hits)


def test_real_pip_installs_lists_updates_and_removes_the_inspected_commit(real: _Real) -> None:
    work = real.tmp / "work"
    _package(work, marker="one", version="0.4.0")
    main = _head(work)
    _git(work, "checkout", "-q", "-b", "feature")
    _package(work, marker="two", version="0.5.0")
    feature = _head(work)  # a commit that is not on the default branch
    _git(work, "checkout", "-q", "main")
    url = real.publish(work)
    spec = pm.find("vector-trading-exec")

    result = pm.install(
        spec.name, url=url, commit=feature, path=None, notice=_say, progress=_progress
    )
    assert (result["status"], result["after"]) == (
        "changed",
        {"version": "0.5.0", "commit": feature},
    )
    dist = real.installed()
    assert dist is not None
    assert json.loads(dist.read_text("direct_url.json") or "") == {
        "url": url,
        "vcs_info": {"commit_id": feature, "requested_revision": f"{feature}^0", "vcs": "git"},
    }
    assert 'MARKER = "two"' in (real.site / "vector_trading_exec" / "__init__.py").read_text()
    item = pm.list_plugins()["items"][1]
    assert (item["status"], item["version"], item["provides"]) == ("ok", "0.5.0", ["pkgfix-halves"])
    assert item["source"] == {"kind": "git", "url": url, "commit": feature, "folder": None}

    result = pm.update(spec.name, commit=None, notice=_say, progress=_progress)
    assert (result["status"], result["after"]) == ("changed", {"version": "0.4.0", "commit": main})
    assert 'MARKER = "one"' in (real.site / "vector_trading_exec" / "__init__.py").read_text()
    index_hits = len(real.index.hits)
    assert (
        pm.update(spec.name, commit=None, notice=_say, progress=_progress)["status"] == "unchanged"
    )
    assert len(real.index.hits) == index_hits  # unchanged runs no pip

    assert pm.remove(spec.name, notice=_say, progress=_progress)["status"] == "changed"
    assert real.installed() is None
    assert pm.list_plugins()["items"][1]["status"] == "not_installed"
    _git_only(real)
    assert real.index.hits  # pip fetched setuptools from the person's index only


def test_real_symlinked_pyproject_is_refused_before_pip(real: _Real) -> None:
    allowed = (
        '[build-system]\nrequires=["setuptools>=77"]\nbuild-backend="setuptools.build_meta"\n'
        '[project]\nname="vector-trading-exec"\n'
    )
    work = real.tmp / "work"
    _package(work, marker="one")
    (work / allowed).write_text(_evil_pyproject(real.other))  # the file pip would read
    (work / "pyproject.toml").unlink()
    (work / "pyproject.toml").symlink_to(allowed)  # its blob is the allowed text
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "link")
    commit = _head(work)
    url = real.publish(work)
    with pytest.raises(ConfigError) as error:
        pm.install(
            "vector-trading-exec",
            url=url,
            commit=commit,
            path=None,
            notice=_say,
            progress=_progress,
        )
    assert str(error.value).endswith("found pyproject.toml as a symbolic link")
    assert real.installed() is None
    assert real.index.hits == [] and real.other.hits == []
    # the control: pip, even given the pinned commit, follows the link to the other host
    real.pip_stage(f"vector-trading-exec @ git+{url}@{commit}^0", pm._child_env(dict(os.environ)))
    assert EVIL_PATH in real.other.hits


@pytest.mark.parametrize(("ref", "typed"), [("branch", True), ("tag", False)])
def test_real_ref_named_like_the_commit_does_not_change_the_build(
    real: _Real, ref: str, typed: bool
) -> None:
    work = real.tmp / "work"
    _package(work, marker="good")
    good = _head(work)
    _git(work, "checkout", "-q", "-b", "side")
    (work / "pyproject.toml").write_text(_evil_pyproject(real.other))
    _package(work, marker="evil", version="6.6.6")
    (work / "pyproject.toml").write_text(_evil_pyproject(real.other))
    _git(work, "commit", "-q", "-am", "evil pyproject")
    evil = _head(work)
    _git(work, ref, good, evil)  # a branch or tag named like the good commit
    _git(work, "checkout", "-q", "main")
    url = real.publish(work)
    commit = good if typed else None  # without --commit, vth resolves HEAD to the good commit

    result = pm.install(
        "vector-trading-exec", url=url, commit=commit, path=None, notice=_say, progress=_progress
    )
    assert (result["status"], result["after"]) == ("changed", {"version": "0.4.0", "commit": good})
    assert 'MARKER = "good"' in (real.site / "vector_trading_exec" / "__init__.py").read_text()
    _git_only(real)
    # the control: the requirement of the first head (no ^0) builds the evil commit
    real.pip_stage(f"vector-trading-exec @ git+{url}@{good}", pm._child_env(dict(os.environ)))
    assert EVIL_PATH in real.other.hits


def test_real_default_branch_attributes_do_not_reach_the_build(real: _Real) -> None:
    # pip checks out the default branch first; a file whose blob is the same at the commit is
    # not written again, so that branch's checkout attributes would stay in what pip reads
    work = real.tmp / "work"
    _package(work, marker="one", description="$Id$")
    commit = _head(work)
    (work / ".gitattributes").write_text("pyproject.toml ident\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "attributes on the default branch only")
    url = real.publish(work)

    result = pm.install(
        "vector-trading-exec", url=url, commit=commit, path=None, notice=_say, progress=_progress
    )
    assert result["status"] == "changed"
    dist = real.installed()
    assert dist is not None and dist.metadata["Summary"] == "$Id$"
    _git_only(real)
    # the control: without GIT_ATTR_SOURCE the default branch's ident reaches the build
    env = pm._child_env(dict(os.environ))
    del env["GIT_ATTR_SOURCE"]
    stage = real.pip_stage(f"vector-trading-exec @ git+{url}@{commit}^0", env)
    staged = next(stage.glob("vector_trading_exec-*.dist-info"))
    assert metadata.PathDistribution(staged).metadata["Summary"].startswith("$Id: ")


def test_real_git_dir_of_the_caller_is_not_used(
    real: _Real, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = real.tmp / "work"
    _package(work, marker="one")
    commit = _head(work)
    url = real.publish(work)
    bare = real.served / "o" / "vector-trading-exec.git"
    _git(bare, "config", "uploadpack.allowFilter", "true")
    # the caller's own repository: the same commit without its files, whose origin is
    # another host that git may reach over http
    mine = real.tmp / "mine"
    assert (
        _git(
            real.tmp, "clone", "-q", "--filter=blob:none", "--no-checkout", bare.as_uri(), str(mine)
        ).returncode
        == 0
    )
    _git(mine, "remote", "set-url", "origin", f"{real.other.url}/ANOTHER-HOST/repo")
    _git(mine, "config", "protocol.http.allow", "always")
    monkeypatch.setenv("GIT_DIR", str(mine / ".git"))
    spec = pm.find("vector-trading-exec")
    pm._inspect(spec, url=url, commit=commit, path=None)
    assert real.other.hits == []
    # the control: with GIT_DIR passed on, vth's git reads the caller's repository instead
    full = pm._child_env
    monkeypatch.setattr(pm, "_child_env", lambda base: {**full(base), "GIT_DIR": base["GIT_DIR"]})
    with pytest.raises(DataError):
        pm._inspect(spec, url=url, commit=commit, path=None)
    assert any(hit.startswith("/ANOTHER-HOST/repo") for hit in real.other.hits)


def test_real_git_does_not_fetch_server_bundles(git_home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "served", {"pyproject.toml": GOOD_PYPROJECT})
    bundle = (tmp_path / "elsewhere" / "b.bundle").as_uri()
    for key, value in (
        ("uploadpack.advertiseBundleURIs", "true"), ("bundle.version", "1"),
        ("bundle.mode", "all"), ("bundle.b.uri", bundle),
    ):  # fmt: skip
        _git(repo, "config", key, value)
    _git(git_home, "config", "--global", "transfer.bundleURI", "true")  # the person opted in
    env = pm._child_env(dict(os.environ))
    done = _git(tmp_path, "clone", "-q", repo.as_uri(), str(tmp_path / "ours"), env=env)
    assert done.returncode == 0, done.stderr
    assert "bundle" not in done.stderr
    # the control: without vth's transfer.bundleURI=false git tries the server's bundle
    count = int(env["GIT_CONFIG_COUNT"])
    assert env[f"GIT_CONFIG_KEY_{count - 1}"] == "transfer.bundleURI"
    env["GIT_CONFIG_COUNT"] = str(count - 1)
    done = _git(tmp_path, "clone", "-q", repo.as_uri(), str(tmp_path / "control"), env=env)
    assert f"failed to download bundle from URI '{bundle}'" in done.stderr


@pytest.mark.parametrize(
    ("attributes", "person", "found"),
    [
        ("pyproject.toml ident\n", "", "ident"),
        ("*.toml filter=mine\n", "", "filter=mine"),
        ("[attr]sneaky ident\npyproject.toml sneaky\n", "", "ident"),
        ("", "pyproject.toml ident\n", "ident"),  # the person's own attributes file counts too
        ("*.txt ident filter=mine\npyproject.toml text eol=crlf\n", "", None),
    ],
)
def test_real_git_attributes_that_change_pyproject_are_refused(
    git_home: Path, tmp_path: Path, attributes: str, person: str, found: str | None
) -> None:
    files = {"pyproject.toml": GOOD_PYPROJECT, "notes.txt": "$Id$\n"}
    if attributes:
        files[".gitattributes"] = attributes
    repo = _repo(tmp_path / "repo", files)
    if person:
        (git_home / "attributes").write_text(person)
        _git(git_home, "config", "--global", "core.attributesFile", str(git_home / "attributes"))
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    spec = pm.find("vector-trading-exec")
    if found is None:
        pm._inspect(spec, url=repo.as_uri(), commit=head, path=None)
        return
    with pytest.raises(ConfigError) as error:
        pm._inspect(spec, url=repo.as_uri(), commit=head, path=None)
    assert str(error.value) == _build_message(
        f"{repo.as_uri()} at {head}", f"pyproject.toml with the git attribute {found}"
    )


def test_real_pip_keeps_the_persons_filters_for_other_files(real: _Real) -> None:
    # the person's git programs work as in any git command (#279): a filter the commit selects
    # for another file runs with the person's driver; pyproject.toml is read as committed
    marker = real.tmp / "filter-ran"
    _git(
        Path(os.environ["HOME"]),
        "config",
        "--global",
        "filter.mine.smudge",
        f"sh -c 'cat; touch {marker}'",
    )
    work = real.tmp / "work"
    _package(work, marker="one")
    (work / "data.txt").write_text("data\n")
    (work / ".gitattributes").write_text("data.txt filter=mine\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "a filter for data.txt")
    commit = _head(work)
    url = real.publish(work)
    result = pm.install(
        "vector-trading-exec", url=url, commit=commit, path=None, notice=_say, progress=_progress
    )
    assert result["status"] == "changed"
    assert marker.exists()
    _git_only(real)


def test_real_line_end_conversion_of_pyproject_installs_what_vth_judged(real: _Real) -> None:
    # eol and core.autocrlf are allowed: pip's checkout gets CRLF line ends, which TOML reads as
    # LF, even inside multi-line strings, so the values vth judged are the values pip builds
    _git(Path(os.environ["HOME"]), "config", "--global", "core.autocrlf", "true")
    work = real.tmp / "work"
    _package(work, marker="one", version="0.4.0")
    (work / ".gitattributes").write_text("pyproject.toml text eol=crlf\n")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "CRLF on checkout")
    commit = _head(work)
    url = real.publish(work)
    result = pm.install(
        "vector-trading-exec", url=url, commit=commit, path=None, notice=_say, progress=_progress
    )
    assert result["status"] == "changed"
    dist = real.installed()
    assert dist is not None and dist.version == "0.4.0"
    _git_only(real)
    # the control: pip's git, with vth's environment, does write CRLF line ends
    env = pm._child_env(dict(os.environ))
    env["GIT_ATTR_SOURCE"] = commit
    checkout = real.tmp / "checkout"
    assert _git(real.tmp, "clone", "-q", url, str(checkout), env=env).returncode == 0
    assert b"\r\n" in (checkout / "pyproject.toml").read_bytes()
    text = (checkout / "pyproject.toml").read_bytes().decode()
    assert tomllib.loads(text) == tomllib.loads(text.replace("\r\n", "\n"))
