"""Install a package by folder name (Spec 37 as amended by CCR-37-1 to CCR-37-7, Spec 41).

``vth plugins install <name> --url <https git URL> --folder <data|execution|broker>/<name>``: the
folder rules, the inspect of ``<folder>/pyproject.toml`` and the manifest, the notice before pip
runs, ``--dry-run``, the stage rule, the check child with the conformance function, ``list``
for every distribution that registers a group, and who may run it.

Hostile sources use real ``file://`` git repositories in ``tmp_path`` (``GIT_PROTOCOL`` is
``"file"``, ``HOME`` is a throwaway). The install tests use the real git, pip and check child
of ``test_plugin_manager.py``: a dumb https git server on 127.0.0.1, a local package index that
serves the setuptools wheel, a throwaway venv. Nothing reaches the network or the real home.
"""

# ruff: noqa: F811

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any

import pytest
from test_plugin_manager import (  # noqa: F401  (the fixtures are used by name)
    GIT,
    _git,
    _head,
    _Real,
    _repo,
    git_home,
    real,
)

from vector_trading.errors import ConfigError
from vector_trading.extensions import contracts
from vector_trading.services import plugin_check
from vector_trading.services import plugin_manager as pm
from vector_trading.services.plugin_sources import Inspected

NAME = "vth-data-fixture"
FOLDER = "data/fixture"
PYPROJECT = """\
[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "vth-data-fixture"
version = "{version}"

[project.entry-points."vector_trading.sources"]
fixture = "vth_data_fixture:FixtureSource"

[tool.setuptools]
package-dir = {{"" = "src"}}
packages = {packages}

[tool.vth]
kind = "source"
contract_revision = 1
hosts = ["api.fixture.test"]
sends = "The symbol list, to api.fixture.test."
credentials = ["API_KEY"]
"""
SOURCE = """\
from vector_trading.services.sources.base import Chunk, DownloadRequest, Market, Source


class FixtureSource(Source):
    id = "{source_id}"
    name = "Fixture feed"
    description = "A source for the install tests."
    markets = (Market("spot", "Spot", "crypto", "USD", "UTC", ("1d",)),)

    def plan(self, request: DownloadRequest) -> list[Chunk]:
        self.check(request)
        return [Chunk(s, request.start, request.end) for s in request.symbols]

    def fetch(self, chunk: Chunk, request: DownloadRequest) -> list:
        return []
"""
MANIFEST = {
    "kind": "dataset",
    "contract_revision": 1,
    "hosts": ["api.fixture.test"],
    "sends": "The symbol list, to api.fixture.test.",
    "credentials": ["API_KEY"],
}


def _files(
    *, version: str = "1.0.0", source_id: str = "fixture-feed", packages: str = '["vth_data_fixture"]',
    folder: str = FOLDER, extra: dict[str, str] | None = None,
) -> dict[str, str]:  # fmt: skip
    """The files of a good fixture package under ``folder``, and ``extra`` (absolute paths)."""
    files = {
        f"{folder}/pyproject.toml": PYPROJECT.format(version=version, packages=packages),
        f"{folder}/src/vth_data_fixture/__init__.py": SOURCE.format(source_id=source_id),
        "README.md": "a community repository\n",
    }
    return {**files, **(extra or {})}


def _commit(work: Path, files: dict[str, str], message: str = "change") -> str:
    for name, text in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text)
    _git(work, "add", "-A")
    done = _git(work, "commit", "-q", "-m", message)
    assert done.returncode == 0, done.stderr
    return _head(work)


def _spec() -> pm.PluginSpec:
    return pm._folder_spec(NAME)


def _look(
    work: Path, folder: str = FOLDER, *, spec: pm.PluginSpec | None = None, kind: str | None = None
) -> Inspected:
    """The inspect of ``work``'s head by its ``file://`` URL (``git_home`` allows only that)."""
    return pm._inspect(
        spec or _spec(), url=work.as_uri(), commit=_head(work), path=None, folder=folder, kind=kind
    )


def _refused(work: Path, match: str, **kwargs: Any) -> None:
    with pytest.raises(ConfigError, match=match):
        _look(work, **kwargs)


@pytest.fixture
def work(git_home: Path, tmp_path: Path) -> Path:
    """A community repository with one good source folder, committed."""
    return _repo(tmp_path / "community", _files())


# ---------------------------------------------------------------------- the rules of --folder


@pytest.fixture
def no_process(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError(f"a refused call started a process: {args[:1]}")

    monkeypatch.setattr(pm, "_run", refuse)
    monkeypatch.setattr(pm, "_install_mode", lambda: "pip_wheel")


def _install(name: str = NAME, **kwargs: Any) -> dict[str, Any]:
    options: dict[str, Any] = {
        "url": "https://git.example.test/owner/community", "commit": None, "path": None,
        "folder": FOLDER, "notice": lambda _line: None, "progress": lambda *a, **k: None,
    }  # fmt: skip
    return pm.install(name, **{**options, **kwargs})


@pytest.mark.parametrize(
    "folder",
    [
        "", "data", "data/", "/data/fixture", "data/fixture/", "data/a/b", "data/../fixture",
        "data/..", "data/.", "../data/fixture", "other/fixture", "Data/fixture", "data/Fixture",
        "data/-fixture", "data/fix ture", "data/fix;ture", "data/fixture\n", "data//fixture",
        "data\\fixture", "data/fix_ture", "data/fixture\x00", "src/data/fixture", "data/é",
    ],
)  # fmt: skip
def test_a_folder_that_does_not_match_the_rule_is_refused_before_any_process(
    no_process: None, folder: str
) -> None:
    with pytest.raises(ConfigError) as error:
        _install(folder=folder)
    assert str(error.value) == (
        "--folder must look like data/<name>, execution/<name>, broker/<name> or "
        "<kind>/<owner>/<name>/<version>"
    )


@pytest.mark.parametrize("folder", ["data/x", "execution/algo-1", "broker/venue", "data/0-9"])
def test_the_three_top_folders_are_accepted(folder: str) -> None:
    from vector_trading.services.plugin_sources import _check_folder_name

    assert _check_folder_name(folder) == folder
    assert contracts.FOLDER_OF_KIND  # the rule is the one of the contracts module
    import re

    assert re.fullmatch(contracts.FOLDER_PATTERN, folder)


def test_the_folder_rule_is_the_one_of_the_contracts_module() -> None:
    import re

    from vector_trading.services import plugin_sources

    assert plugin_sources._FOLDER.pattern == contracts.NAMESPACED_FOLDER_PATTERN.strip("^$")
    assert re.fullmatch(plugin_sources._FOLDER, "data/x")


def test_the_groups_of_the_check_are_the_contracts_groups() -> None:
    assert plugin_check.GROUP_KIND == {
        contracts.CONNECTOR_GROUP: "connector",
        contracts.EXECUTION_GROUP: "execution",
        contracts.SOURCE_GROUP: "dataset",
        contracts.HARNESS_GROUP: "harness",
    }
    assert plugin_check.GROUP_KIND == contracts.KIND_OF_GROUP
    packages = (*contracts.KINDS, "harness")
    assert {plugin_check.MANIFEST_KIND[k]: contracts.GROUP_OF_KIND[k] for k in packages} == {
        kind: group for group, kind in plugin_check.GROUP_KIND.items()
    }


def test_an_unknown_name_without_a_folder_is_refused(no_process: None) -> None:
    for kwargs in ({"folder": None}, {"folder": None, "url": None, "path": "/nonexistent"}):
        with pytest.raises(ConfigError) as error:
            _install(**kwargs)
        assert str(error.value) == (
            f"unknown plugin package '{NAME}'; known: vector-trading-connectors, "
            "vector-trading-exec; any other package needs --folder and a [tool.vth] manifest"
        )


@pytest.mark.parametrize(
    "name",
    ["x @ https://evil.example/x.zip", "a;b", "-x", "x[extra]", "x y", "", "../x", "a/b", "x\n"],
)
def test_a_name_that_could_change_the_pip_requirement_is_refused(
    no_process: None, name: str
) -> None:
    with pytest.raises(ConfigError, match="unknown plugin package"):
        _install(name)


def test_folder_needs_a_git_url(no_process: None, tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as error:
        _install("vector-trading-exec", url=None, path=str(tmp_path))
    assert str(error.value) == "--folder and --commit work only with a git URL"


def test_the_commit_and_the_url_rules_still_apply(no_process: None) -> None:
    with pytest.raises(ConfigError, match="--commit must be a full 40-character"):
        _install(commit="main")
    with pytest.raises(ConfigError, match="--url must look like"):
        _install(url="http://git.example.test/o/r")
    with pytest.raises(ConfigError, match="give exactly one of --url and --path"):
        _install(url=None, path=None)


# ---------------------------------------------------------------------- inspect: a good source


def test_a_good_folder_gives_the_manifest_and_the_version(work: Path) -> None:
    found = _look(work)
    assert found.version == "1.0.0"
    assert found.manifest is not None
    assert found.manifest.to_dict() == MANIFEST


def test_only_the_folder_is_read_not_the_root(git_home: Path, tmp_path: Path) -> None:
    # a root pyproject that breaks the build rule does not matter: the folder's is read
    root = _repo(
        tmp_path / "root",
        _files(extra={"pyproject.toml": '[build-system]\nrequires = ["hatchling"]\n'}),
    )
    assert _look(root).manifest is not None
    # and the root's good pyproject does not save a bad folder
    both = _repo(
        tmp_path / "both",
        _files(extra={"pyproject.toml": PYPROJECT.format(version="1", packages="[]")}),
    )
    _commit(both, {f"{FOLDER}/pyproject.toml": '[build-system]\nrequires = ["hatchling"]\n'})
    _refused(both, "must build with setuptools alone")


def test_the_other_folders_of_the_repository_are_not_read(git_home: Path, tmp_path: Path) -> None:
    other = _files(folder="data/broken", extra={"data/broken/pyproject.toml": "not toml ["})
    both = _repo(tmp_path / "both", {**other, **_files()})
    assert _look(both).version == "1.0.0"


# ---------------------------------------------------------------------- inspect: hostile sources


def test_a_missing_folder_is_refused(work: Path) -> None:
    _refused(work, "has no folder data/absent", folder="data/absent")


def test_a_folder_that_is_a_file_or_a_link_is_refused(git_home: Path, tmp_path: Path) -> None:
    link = tmp_path / "link"
    _repo(link, _files(folder="data/real"))
    os.symlink("real", link / "data" / "fixture")
    _git(link, "add", "-A")
    _git(link, "commit", "-q", "-m", "link")
    _refused(link, "has no folder data/fixture")
    plain = _repo(tmp_path / "plain", {"data": "a file named like the top folder\n"})
    _refused(plain, "has no folder data/fixture")


def test_a_symlink_under_the_folder_is_refused(git_home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "linked", _files())
    os.symlink("/etc/passwd", repo / FOLDER / "src" / "vth_data_fixture" / "secret.py")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "link")
    _refused(repo, f"holds a symbolic link under {FOLDER}: src/vth_data_fixture/secret.py")


def test_a_symlinked_pyproject_is_refused(git_home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "linked", _files(extra={f"{FOLDER}/real.toml": "x = 1\n"}))
    (repo / FOLDER / "pyproject.toml").unlink()
    os.symlink("real.toml", repo / FOLDER / "pyproject.toml")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "link")
    _refused(repo, "holds a symbolic link")


def _with_submodule(repo: Path, tmp_path: Path, path: str) -> None:
    other = _repo(tmp_path / "other", {"payload.txt": "from another host\n"})
    done = _git(
        repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", other.as_uri(), path
    )
    assert done.returncode == 0, done.stderr
    _git(repo, "commit", "-q", "-m", "submodule")


@pytest.mark.parametrize("path", ["vendor/sub", f"{FOLDER}/sub", "sub"])
def test_a_submodule_anywhere_in_the_commit_is_refused(
    git_home: Path, tmp_path: Path, path: str
) -> None:
    repo = _repo(tmp_path / "main", _files())
    _with_submodule(repo, tmp_path, path)
    _refused(repo, "uses git submodules")


@pytest.mark.parametrize("where", ["", "data/other/", f"{FOLDER}/", "data/other/deep/"])
def test_a_gitmodules_file_anywhere_is_refused(git_home: Path, tmp_path: Path, where: str) -> None:
    repo = _repo(tmp_path / "main", _files(extra={f"{where}.gitmodules": "[submodule]\n"}))
    _refused(repo, "uses git submodules")


def test_a_gitmodules_in_another_letter_case_is_refused(git_home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "main", _files(extra={"data/other/.GitModules": "x\n"}))
    _refused(repo, "uses git submodules")


@pytest.mark.parametrize("where", ["", "data/other/", f"{FOLDER}/"])
def test_git_lfs_in_any_gitattributes_of_the_commit_is_refused(
    git_home: Path, tmp_path: Path, where: str
) -> None:
    repo = _repo(tmp_path / "main", _files(extra={f"{where}.gitattributes": "*.bin filter=lfs\n"}))
    _refused(repo, "uses Git LFS")


@pytest.mark.parametrize(
    ("pyproject", "found"),
    [
        ('[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n',
         'requires = \\["hatchling"\\]'),
        ('[build-system]\nrequires = ["setuptools>=77"]\nbuild-backend = "flit_core.buildapi"\n',
         'build-backend = "flit_core.buildapi"'),
        ('[build-system]\nrequires = ["setuptools>=77", "wheel"]\n'
         'build-backend = "setuptools.build_meta"\n', "requires = "),
        ('[build-system]\nrequires = ["setuptools>=77"]\nbuild-backend = "setuptools.build_meta"\n'
         'backend-path = ["."]\n', "backend-path"),
        ('[build-system]\nrequires = ["setuptools>=77 @ https://evil.example/s.zip"]\n'
         'build-backend = "setuptools.build_meta"\n', "requires = "),
        ("[project]\nname = 'vth-data-fixture'\n", "no \\[build-system\\]"),
    ],
)  # fmt: skip
def test_the_build_rule_applies_to_the_folders_pyproject(
    git_home: Path, tmp_path: Path, pyproject: str, found: str
) -> None:
    text = pyproject + "\n[project]\nname = 'vth-data-fixture'\nversion = '1'\n"
    repo = _repo(tmp_path / "main", _files(extra={f"{FOLDER}/pyproject.toml": text}))
    _refused(repo, f"must build with setuptools alone.*found {found}")


@pytest.mark.parametrize("name", ["setup.py", "setup.cfg", "SETUP.PY", "Setup.Cfg"])
def test_a_setup_file_in_the_folder_is_refused(git_home: Path, tmp_path: Path, name: str) -> None:
    repo = _repo(tmp_path / "main", _files(extra={f"{FOLDER}/{name}": "x = 1\n"}))
    _refused(repo, f"must build with setuptools alone.*found {name}")


def test_a_setup_file_beside_the_folder_is_not_in_it(git_home: Path, tmp_path: Path) -> None:
    repo = _repo(tmp_path / "main", _files(extra={"setup.py": "x = 1\n", "data/setup.py": ""}))
    assert _look(repo).manifest is not None


@pytest.mark.parametrize(
    "attributes", ["pyproject.toml ident\n", "pyproject.toml filter=evil\n", "*.toml ident\n"]
)
def test_an_attribute_that_changes_the_folders_pyproject_is_refused(
    git_home: Path, tmp_path: Path, attributes: str
) -> None:
    repo = _repo(tmp_path / "main", _files(extra={".gitattributes": attributes}))
    _refused(repo, "git attribute")


def test_a_missing_manifest_is_refused(git_home: Path, tmp_path: Path) -> None:
    text = PYPROJECT.format(version="1", packages="[]").split("[tool.vth]")[0]
    repo = _repo(tmp_path / "main", _files(extra={f"{FOLDER}/pyproject.toml": text}))
    _refused(repo, r"has no valid \[tool.vth\] manifest: pyproject.toml \[tool.vth\]: the table")


@pytest.mark.parametrize(
    ("old", "new", "rule"),
    [
        ('kind = "source"', 'kind = "plugin"', "kind must be one of"),
        ('kind = "source"', 'kind = "source"\nextra = 1', "unknown key extra"),
        ("contract_revision = 1", "contract_revision = 99", "contract_revision 99"),
        ("contract_revision = 1", 'contract_revision = "1"', "contract_revision must be an integer"),
        ('hosts = ["api.fixture.test"]', 'hosts = ["https://api.fixture.test"]', "hosts holds"),
        ('hosts = ["api.fixture.test"]', "hosts = []", "names at least one host"),
        ('hosts = ["api.fixture.test"]', 'hosts = ["*.fixture.test"]', "hosts holds"),
        ('sends = "The symbol list, to api.fixture.test."', 'sends = ""', "sends"),
        ('credentials = ["API_KEY"]', 'credentials = ["api_key"]', "credentials holds"),
    ],
)  # fmt: skip
def test_an_invalid_manifest_is_refused_with_the_rule_that_failed(
    git_home: Path, tmp_path: Path, old: str, new: str, rule: str
) -> None:
    text = PYPROJECT.format(version="1", packages='["vth_data_fixture"]').replace(old, new)
    repo = _repo(tmp_path / "main", _files(extra={f"{FOLDER}/pyproject.toml": text}))
    _refused(repo, rf"has no valid \[tool.vth\] manifest: .*{rule}")


def test_a_manifest_kind_that_the_folder_does_not_hold_is_refused(
    git_home: Path, tmp_path: Path
) -> None:
    text = PYPROJECT.format(version="1", packages="[]").split("[tool.vth]")[0]
    text += '[tool.vth]\nkind = "execution"\ncontract_revision = 1\n'
    repo = _repo(tmp_path / "main", _files(extra={f"{FOLDER}/pyproject.toml": text}))
    _refused(
        repo,
        f"is in {FOLDER}, which holds dataset packages, but its manifest says execution",
    )


@pytest.mark.parametrize("name", ["vth-data-other", "vector-trading-exec", "vth-data-fixtur"])
def test_a_name_that_is_not_the_projects_name_is_refused(work: Path, name: str) -> None:
    _refused(
        work,
        f"holds the package 'vth-data-fixture', not {name}",
        spec=pm._folder_spec(name),
    )


def test_the_project_name_is_compared_normalized(git_home: Path, tmp_path: Path) -> None:
    text = PYPROJECT.format(version="1", packages="[]").replace(
        'name = "vth-data-fixture"', 'name = "VTH_Data.Fixture"'
    )
    repo = _repo(tmp_path / "main", _files(extra={f"{FOLDER}/pyproject.toml": text}))
    assert _look(repo).manifest is not None


def test_a_catalog_row_with_a_folder_needs_a_manifest_of_its_kind(
    git_home: Path, tmp_path: Path
) -> None:
    text = PYPROJECT.format(version="1", packages="[]").replace(
        'name = "vth-data-fixture"', 'name = "vector-trading-exec"'
    )
    repo = _repo(tmp_path / "main", _files(folder="execution/exec", extra={
        "execution/exec/pyproject.toml": text,
    }))  # fmt: skip
    with pytest.raises(ConfigError, match="which holds execution packages"):
        _look(repo, "execution/exec", spec=pm.find("vector-trading-exec"), kind="execution")


# ---------------------------------------------------------------------- the stage rule and check


def _stage(tmp_path: Path, *entries: str, name: str = NAME, group: str | None = None) -> Path:
    """A stage as ``pip --target`` lays it out: the entries are folders, the first a package."""
    stage = tmp_path / "stage"
    stage.mkdir()
    for entry in entries:
        (stage / entry).mkdir()
    info = stage / "vth_data_fixture-1.0.0.dist-info"
    info.mkdir(exist_ok=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0.0\n")
    if group:
        (info / "entry_points.txt").write_text(f"[{group}]\nfixture = vth_data_fixture:Fixture\n")
    return stage


GROUP = contracts.SOURCE_GROUP


def test_the_stage_holds_the_one_package_the_entry_point_names(tmp_path: Path) -> None:
    stage = _stage(tmp_path, "vth_data_fixture", group=GROUP)
    assert plugin_check._folder_stage_problem(NAME, GROUP, stage) == (
        None, "1.0.0", "vth_data_fixture",
    )  # fmt: skip


@pytest.mark.parametrize(
    ("extra", "problem"),
    [
        (("vector_trading",), "extra entries vector_trading"),
        (("bin",), "extra entries bin"),
        (("other_package",), "extra entries other_package"),
        (("vector_trading", "bin"), "extra entries bin, vector_trading"),
    ],
)
def test_a_stage_with_anything_else_is_refused(
    tmp_path: Path, extra: tuple[str, ...], problem: str
) -> None:
    stage = _stage(tmp_path, "vth_data_fixture", *extra, group=GROUP)
    error, version, package = plugin_check._folder_stage_problem(NAME, GROUP, stage)
    assert error is not None
    assert problem in error
    assert error.startswith("the staged build holds ")
    assert (version, package) == (None, None)


@pytest.mark.parametrize(
    "case",
    ["no package folder", "no entry point", "wrong group", "other dist-info name", "no dist-info"],
)
def test_a_stage_that_does_not_match_the_manifest_is_refused(tmp_path: Path, case: str) -> None:
    group = None if case == "no entry point" else GROUP
    if case == "wrong group":
        group = contracts.CONNECTOR_GROUP
    names = () if case == "no package folder" else ("vth_data_fixture",)
    name = "other-name" if case == "other dist-info name" else NAME
    stage = _stage(tmp_path, *names, name=name, group=group)
    if case == "no dist-info":
        import shutil

        shutil.rmtree(stage / "vth_data_fixture-1.0.0.dist-info")
    error, version, package = plugin_check._folder_stage_problem(NAME, GROUP, stage)
    assert error is not None
    assert (version, package) == (None, None)


def test_two_packages_named_by_the_entry_points_are_refused(tmp_path: Path) -> None:
    stage = _stage(tmp_path, "vth_data_fixture", "second", group=GROUP)
    info = stage / "vth_data_fixture-1.0.0.dist-info" / "entry_points.txt"
    info.write_text(f"[{GROUP}]\na = vth_data_fixture:A\nb = second.mod:B\n")
    error, _version, _package = plugin_check._folder_stage_problem(NAME, GROUP, stage)
    assert error is not None
    assert "2 packages" in error


def _site(tmp_path: Path, files: dict[str, str]) -> Path:
    """A folder laid out as ``pip --target`` does, with ``files`` relative to it."""
    site = tmp_path / "site"
    for name, text in files.items():
        (site / name).parent.mkdir(parents=True, exist_ok=True)
        (site / name).write_text(text)
    return site


def _dist_info(group: str, value: str, name: str = NAME) -> dict[str, str]:
    return {
        "vth_data_fixture-1.0.0.dist-info/METADATA": f"Metadata-Version: 2.1\nName: {name}\n"
        "Version: 1.0.0\n",
        "vth_data_fixture-1.0.0.dist-info/RECORD": "",
        "vth_data_fixture-1.0.0.dist-info/entry_points.txt": f"[{group}]\nfixture = {value}\n",
    }


def _child(
    site: Path, tmp_path: Path, *args: str, monkeypatch: pytest.MonkeyPatch | None = None
) -> list[dict[str, Any]]:
    """The real check child with ``site`` on ``PYTHONPATH``; its last stdout line, parsed."""
    folder = tmp_path / "empty"
    folder.mkdir(exist_ok=True)
    env = {**os.environ, "PYTHONPATH": str(site)}
    done = subprocess.run(
        [sys.executable, "-P", "-m", "vector_trading.services.plugin_manager", "--check", *args],
        capture_output=True, text=True, env=env, cwd=folder, timeout=120, check=False,
        stdin=subprocess.DEVNULL,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])  # type: ignore[no-any-return]


def _only(site: Path, tmp_path: Path) -> dict[str, Any]:
    return _child(site, tmp_path, "--only", NAME, "--group", GROUP)[0]


def test_the_child_checks_a_source_and_lists_its_ids(tmp_path: Path) -> None:
    files = {
        "vth_data_fixture/__init__.py": SOURCE.format(source_id="fixture-feed"),
        **_dist_info(GROUP, "vth_data_fixture:FixtureSource"),
    }
    item = _only(_site(tmp_path, files), tmp_path)
    assert (item["status"], item["provides"], item["error"]) == ("ok", ["fixture-feed"], None)
    assert item["version"] == "1.0.0"


def test_the_child_accepts_a_tuple_and_a_zero_argument_callable(tmp_path: Path) -> None:
    code = SOURCE.format(source_id="fixture-a") + "\n\nclass Second(FixtureSource):\n"
    code += '    id = "fixture-b"\n\n\ndef sources():\n    return (FixtureSource, Second)\n'
    files = {"vth_data_fixture/__init__.py": code, **_dist_info(GROUP, "vth_data_fixture:sources")}
    item = _only(_site(tmp_path, files), tmp_path)
    assert (item["status"], item["provides"]) == ("ok", ["fixture-a", "fixture-b"])


@pytest.mark.parametrize(
    ("source_id", "error"),
    [
        ("Bad_Id", "id 'Bad_Id' must be lower-case letters"),
        ("synthetic", "source id 'synthetic' is already served by a built-in source"),
        ("binance", "source id 'binance' belongs to the plugin equitysi/binance-market-data"),
    ],
)
def test_the_child_runs_the_conformance_function(
    tmp_path: Path, source_id: str, error: str
) -> None:
    files = {
        "vth_data_fixture/__init__.py": SOURCE.format(source_id=source_id),
        **_dist_info(GROUP, "vth_data_fixture:FixtureSource"),
    }
    item = _only(_site(tmp_path, files), tmp_path)
    assert item["status"] == "broken"
    assert error in item["error"]
    assert "\n" not in item["error"]
    assert len(item["error"]) <= 500


def test_the_child_refuses_a_source_that_breaks_the_contract(tmp_path: Path) -> None:
    code = SOURCE.format(source_id="fixture-feed").replace("    def fetch", "    def other")
    files = {
        "vth_data_fixture/__init__.py": code,
        **_dist_info(GROUP, "vth_data_fixture:FixtureSource"),
    }
    item = _only(_site(tmp_path, files), tmp_path)
    assert item["status"] == "broken"
    assert "fetch is not implemented" in item["error"]


def test_the_child_refuses_an_entry_point_that_is_not_a_source(tmp_path: Path) -> None:
    files = {
        "vth_data_fixture/__init__.py": "VALUE = 1\n",
        **_dist_info(GROUP, "vth_data_fixture:VALUE"),
    }
    item = _only(_site(tmp_path, files), tmp_path)
    assert item["status"] == "broken"
    assert "TypeError" in item["error"]


def test_the_child_reports_an_import_error_and_a_missing_group(tmp_path: Path) -> None:
    files = {"vth_data_fixture/__init__.py": "import not_there_at_all\n",
             **_dist_info(GROUP, "vth_data_fixture:FixtureSource")}  # fmt: skip
    item = _only(_site(tmp_path, files), tmp_path)
    assert (item["status"], item["error"].split(":")[0]) == ("broken", "ModuleNotFoundError")
    other = _site(tmp_path / "second", _dist_info(contracts.CONNECTOR_GROUP, "x:y"))
    item = _only(other, tmp_path)
    assert item["error"] == f"{NAME} declares no entry point in {GROUP}"


def test_the_child_keeps_plugin_output_off_stdout(tmp_path: Path) -> None:
    code = 'print("noise from the package")\n' + SOURCE.format(source_id="fixture-feed")
    files = {
        "vth_data_fixture/__init__.py": code,
        **_dist_info(GROUP, "vth_data_fixture:FixtureSource"),
    }
    assert _only(_site(tmp_path, files), tmp_path)["status"] == "ok"


def test_discover_checks_every_other_distribution_in_one_child(tmp_path: Path) -> None:
    files = {
        "vth_data_fixture/__init__.py": SOURCE.format(source_id="fixture-feed"),
        **_dist_info(GROUP, "vth_data_fixture:FixtureSource"),
    }
    items = _child(_site(tmp_path, files), tmp_path, "--discover")
    by_name = {item["name"]: item for item in items}
    assert [item["name"] for item in items][:2] == [s.name for s in pm.CATALOG]
    assert by_name[NAME]["group"] == GROUP
    assert (by_name[NAME]["status"], by_name[NAME]["provides"]) == ("ok", ["fixture-feed"])
    assert by_name["vector-trading-exec"]["status"] == "not_installed"


# ---------------------------------------------------------------------- list


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, str]], Path]:
    """Make the distributions of a folder visible to this process and to the check child."""
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))

    def put(files: dict[str, str]) -> Path:
        site = _site(tmp_path, files)
        monkeypatch.setenv("PYTHONPATH", str(site))
        monkeypatch.setattr(pm, "_install_mode", lambda: "pip_wheel")
        monkeypatch.setattr(
            pm, "_distributions", lambda: list(metadata.distributions(path=[str(site)]))
        )
        monkeypatch.setattr(
            pm, "_distribution",
            lambda name: next(iter(metadata.distributions(path=[str(site)], name=name)), None),
        )  # fmt: skip
        return site

    return put


def test_list_shows_the_catalog_then_every_distribution_that_registers_a_group(
    installed: Callable[[dict[str, str]], Path],
) -> None:
    direct = json.dumps(
        {"url": "https://u:p@git.example.test/o/community", "subdirectory": FOLDER,
         "vcs_info": {"vcs": "git", "commit_id": "c" * 40}}
    )  # fmt: skip
    installed({
        "vth_data_fixture/__init__.py": SOURCE.format(source_id="fixture-feed"),
        **_dist_info(GROUP, "vth_data_fixture:FixtureSource"),
        "vth_data_fixture-1.0.0.dist-info/direct_url.json": direct,
    })  # fmt: skip
    data = pm.list_plugins()
    assert list(data) == list(contracts.PLUGINS_LIST_FIELDS)
    assert [item["name"] for item in data["items"]] == [*(s.name for s in pm.CATALOG), NAME]
    assert data["items"][0]["status"] == data["items"][1]["status"] == "not_installed"
    item = data["items"][2]
    assert list(item) == list(contracts.PLUGINS_LIST_ITEM_FIELDS)
    assert item == {
        "name": NAME, "kind": "dataset", "group": GROUP, "package": "vth_data_fixture",
        "installed": True, "version": "1.0.0",
        "source": {"kind": "git", "url": "https://git.example.test/o/community",
                   "commit": "c" * 40, "folder": FOLDER},
        "status": "ok", "error": None, "provides": ["fixture-feed"],
        "latest": None, "update_available": False, "pinned": False, "yanked": False, "included": False,
        "owner": "", "slug": NAME, "display": NAME, "tier": "community", "display_name": NAME,
    }  # fmt: skip
    assert item["kind"] in contracts.PLUGINS_LIST_ITEM_KINDS


def test_list_marks_a_distribution_that_does_not_load_as_broken(
    installed: Callable[[dict[str, str]], Path],
) -> None:
    installed({
        "vth_data_fixture/__init__.py": SOURCE.format(source_id="Bad_Id"),
        **_dist_info(GROUP, "vth_data_fixture:FixtureSource"),
    })  # fmt: skip
    item = pm.list_plugins()["items"][2]
    assert item["status"] == "broken"
    assert "id 'Bad_Id'" in item["error"]
    assert item["source"] is None


def test_a_distribution_with_two_groups_gives_one_item_per_group(
    installed: Callable[[dict[str, str]], Path],
) -> None:
    files = _dist_info(GROUP, "vth_data_fixture:FixtureSource")
    ep = "vth_data_fixture-1.0.0.dist-info/entry_points.txt"
    files[ep] += f"\n[{contracts.CONNECTOR_GROUP}]\nx = vth_data_fixture:nothing\n"
    files["vth_data_fixture/__init__.py"] = SOURCE.format(source_id="fixture-feed")
    installed(files)
    items = pm.list_plugins()["items"][2:]
    assert [(i["name"], i["kind"], i["group"]) for i in items] == [
        (NAME, "connector", contracts.CONNECTOR_GROUP),
        (NAME, "dataset", GROUP),
    ]
    assert items[1]["status"] == "ok"
    assert items[0]["status"] == "broken"


def test_list_with_nothing_installed_starts_no_process(
    installed: Callable[[dict[str, str]], Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    installed({"unrelated/__init__.py": ""})

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("list started a process")

    monkeypatch.setattr(pm, "_run", refuse)
    data = pm.list_plugins()
    assert [item["status"] for item in data["items"]] == ["not_installed", "not_installed"]


# ---------------------------------------------------------------------- install, end to end


def _published(real: _Real, **kwargs: Any) -> tuple[Path, str]:
    """A community repository with the good fixture folder, served over https."""
    work = real.tmp / "work"
    _repo(work, _files(**kwargs))
    return work, real.publish(work)


@pytest.fixture
def events(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Any]]:
    """Every process that vth starts, in order: ``("git", argv)``, ``("pip", argv)``,
    ``("check", argv)``; the notices join them as ``("notice", text)``."""
    seen: list[tuple[str, Any]] = []
    original = pm._run

    def spy(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if argv[0] == "git":
            kind = "git"
        elif argv[1:3] == ["-m", "pip"]:
            kind = "pip"
        else:
            kind = "check"
        seen.append((kind, list(argv)))
        return original(argv, **kwargs)

    monkeypatch.setattr(pm, "_run", spy)
    return seen


def _run_install(events: list[tuple[str, Any]], url: str, **kwargs: Any) -> dict[str, Any]:
    def notice(line: str) -> None:
        events.append(("notice", line))

    options: dict[str, Any] = {"commit": None, "path": None, "folder": FOLDER, "url": url}
    return pm.install(NAME, notice=notice, progress=lambda *a, **k: None, **{**options, **kwargs})


def _pips(events: list[tuple[str, Any]], word: str) -> list[list[str]]:
    return [argv for kind, argv in events if kind == "pip" and word in argv]


def test_dry_run_shows_the_manifest_and_the_commit_and_installs_nothing(
    real: _Real,
    events: list[tuple[str, Any]],
) -> None:
    work, url = _published(real)
    head = _head(work)
    result = _run_install(events, url, dry_run=True)
    assert result == {
        "action": "install", "name": NAME, "before": None,
        "after": {"version": "1.0.0", "commit": head}, "status": "dry_run", "error": None,
        "restart_required": False, "manifest": MANIFEST,
    }  # fmt: skip
    # the install front adds the display name (``plugin_address.install``)
    assert [*result, "display_name"] == list(contracts.PLUGINS_CHANGE_FIELDS)
    notices = [text for kind, text in events if kind == "notice"]
    assert notices[0] == (
        f"{url} has no release (a tag such as {FOLDER}/v1.0.0): the newest commit is installed and "
        "cannot be rolled back by version"
    )
    assert f"{NAME}: {url} at {head}" in notices
    shown = "\n".join(notices)
    for needle in (FOLDER, "dataset (contract revision 1)", "api.fixture.test",
                   "The symbol list, to api.fixture.test.", "API_KEY",
                   "Install only from a repository you trust"):  # fmt: skip
        assert needle in shown
    assert [kind for kind, _ in events if kind == "pip"] == ["pip"]  # only `pip --version`
    assert not _pips(events, "install")
    assert not (real.tmp / "home" / ".vector-trading" / "plugins").exists()  # no lock, no stage
    assert real.installed() is None
    assert not list(real.site.glob("vth_data_fixture*"))


def test_a_moving_ref_is_resolved_to_a_commit_before_anything_is_shown(
    real: _Real,
    events: list[tuple[str, Any]],
) -> None:
    work, url = _published(real)
    first = _head(work)
    _commit(work, _files(version="1.1.0"), "second")
    real.publish(work)
    second = _head(work)
    assert first != second
    result = _run_install(events, url, dry_run=True)  # no --commit: the head, as a hash
    assert result["after"] == {"version": "1.1.0", "commit": second}
    assert _run_install(events, url, dry_run=True, commit=first)["after"]["commit"] == first
    notices = [text for kind, text in events if kind == "notice"]
    assert f"commit: {second}" in notices[:4]


def test_a_real_install_prints_the_manifest_before_pip_and_pins_the_commit(
    real: _Real,
    events: list[tuple[str, Any]],
) -> None:
    work, url = _published(real)
    head = _head(work)
    result = _run_install(events, url)
    assert result["status"] == "changed"
    assert result["restart_required"] is True
    assert result["manifest"] == MANIFEST
    assert result["before"] is None
    assert result["after"] == {"version": "1.0.0", "commit": head}
    # the notice with the manifest comes before the first pip that builds, and after git read it
    kinds = [kind for kind, _ in events]
    first_build = next(
        i for i, (kind, argv) in enumerate(events) if kind == "pip" and "install" in argv
    )
    last_notice = max(i for i, kind in enumerate(kinds) if kind == "notice")
    assert last_notice < first_build
    assert [i for i, (k, a) in enumerate(events) if k == "git" and "clone" in a][0] < last_notice
    # the requirement names the pinned commit as <commit>^0 and the subdirectory
    requirement = f"{NAME} @ git+{url}@{head}^0#subdirectory={FOLDER}"
    stage, final = (
        _pips(events, "--target"),
        [a for a in _pips(events, "install") if "--target" not in a],
    )
    assert [argv[-1] for argv in stage + final] == [requirement, requirement]
    assert "--force-reinstall" in final[0]
    assert all("--no-deps" in argv for argv in stage + final)
    # the dist-info records the commit and the folder; list shows the item
    data = pm.list_plugins()
    item = next(i for i in data["items"] if i["name"] == NAME)
    assert item["status"] == "ok"
    assert item["provides"] == ["fixture-feed"]
    assert item["source"] == {"kind": "git", "url": url, "commit": head, "folder": FOLDER}
    assert (item["kind"], item["group"], item["package"]) == ("dataset", GROUP, "vth_data_fixture")
    # stage rule: the install holds the one package, never vector_trading/
    assert not (real.site / "vector_trading").exists()


def test_install_update_unchanged_and_remove_of_a_folder_package(
    real: _Real,
    events: list[tuple[str, Any]],
) -> None:
    work, url = _published(real)
    first = _head(work)
    assert _run_install(events, url)["status"] == "changed"
    events.clear()
    again = _run_install(events, url, commit=first)
    assert again["status"] == "unchanged"
    assert again["restart_required"] is False
    assert not _pips(events, "install")  # no clone of the build, no pip install
    # a new commit: update re-resolves the same --folder from direct_url.json
    _commit(work, _files(version="1.1.0"), "second")
    real.publish(work)
    second = _head(work)
    events.clear()
    changed = pm.update(NAME, commit=None, notice=lambda _l: None, progress=lambda *a, **k: None)
    assert (changed["status"], changed["after"]) == (
        "changed",
        {"version": "1.1.0", "commit": second},
    )
    assert changed["manifest"] == MANIFEST
    assert f"{NAME} @ git+{url}@{second}^0#subdirectory={FOLDER}" in [
        a[-1] for _k, a in events if a[-1:] and _k == "pip"
    ]
    removed = pm.remove(NAME, notice=lambda _l: None, progress=lambda *a, **k: None)
    assert (removed["status"], removed["after"]) == ("changed", None)
    assert real.installed() is None
    assert NAME not in [i["name"] for i in pm.list_plugins()["items"]]
    with pytest.raises(ConfigError, match="unknown plugin package"):  # no longer installed
        pm.remove(NAME, notice=lambda _l: None, progress=lambda *a, **k: None)


def test_a_stage_with_vector_trading_is_refused_and_install_never_runs(
    real: _Real,
    events: list[tuple[str, Any]],
) -> None:
    files = _files(
        packages='["vth_data_fixture", "vector_trading"]',
        extra={f"{FOLDER}/src/vector_trading/__init__.py": "raise SystemExit('replaced core')\n"},
    )
    work = real.tmp / "work"
    _repo(work, files)
    url = real.publish(work)
    result = _run_install(events, url)
    assert result["status"] == "check_failed"
    assert "extra entries vector_trading" in result["error"]
    assert result["after"] is None
    assert result["restart_required"] is False
    assert not [a for a in _pips(events, "install") if "--target" not in a]
    assert real.installed() is None


def test_a_package_that_fails_the_conformance_check_is_never_installed(
    real: _Real,
    events: list[tuple[str, Any]],
) -> None:
    work = real.tmp / "work"
    _repo(work, _files(source_id="Bad_Id"))
    url = real.publish(work)
    result = _run_install(events, url)
    assert result["status"] == "check_failed"
    assert "id 'Bad_Id' must be lower-case letters" in result["error"]
    assert not [a for a in _pips(events, "install") if "--target" not in a]
    assert not list(real.site.glob("vth_data_fixture*"))


def test_a_hostile_folder_is_refused_before_pip_builds_anything(
    real: _Real,
    events: list[tuple[str, Any]],
) -> None:
    work = real.tmp / "work"
    _repo(work, _files(extra={f"{FOLDER}/setup.py": "raise SystemExit('built')\n"}))
    url = real.publish(work)
    with pytest.raises(ConfigError, match="must build with setuptools alone"):
        _run_install(events, url)
    assert not _pips(events, "install")
    assert not _pips(events, "--target")
    # the id was shown, the manifest of a refused source was not
    assert not [text for kind, text in events if kind == "notice" and text.startswith("kind:")]


def test_a_hostile_manifest_is_refused_and_nothing_is_shown(
    real: _Real,
    events: list[tuple[str, Any]],
) -> None:
    text = PYPROJECT.format(version="1", packages='["vth_data_fixture"]').replace(
        'hosts = ["api.fixture.test"]', 'hosts = ["x.test/../../etc"]'
    )
    work = real.tmp / "work"
    _repo(work, _files(extra={f"{FOLDER}/pyproject.toml": text}))
    url = real.publish(work)
    with pytest.raises(ConfigError, match=r"has no valid \[tool.vth\] manifest"):
        _run_install(events, url)
    assert not _pips(events, "install")


def test_an_install_of_a_name_the_folder_does_not_hold_is_refused(
    real: _Real,
    events: list[tuple[str, Any]],
) -> None:
    _work, url = _published(real)
    with pytest.raises(
        ConfigError, match="this address is called vth-data-fixture, not vth-data-other"
    ):
        pm.install("vth-data-other", url=url, commit=None, path=None, folder=FOLDER,
                   notice=lambda _l: None, progress=lambda *a, **k: None)  # fmt: skip
    assert not _pips(events, "install")


def test_the_two_catalog_rows_keep_their_plain_install_and_need_no_folder() -> None:
    assert [spec.name for spec in pm.CATALOG] == [
        "vector-trading-connectors",
        "vector-trading-exec",
    ]
    assert pm.find("Vector_Trading.Exec").name == "vector-trading-exec"
    assert GIT  # the real git is used by the fixtures above


# ---------------------------------------------------------------------- who may run it


def _cli(args: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, typed: bool) -> Any:
    """Run ``vth <args>`` in process. ``typed``: as a person at a terminal (the process leads its
    terminal and the name is in argv); else as a program (a pipe, a bot, an agent)."""
    from typer.testing import CliRunner

    from vector_trading.cli import runner
    from vector_trading.cli.main import app

    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("VT_BOT_ID", raising=False)
    monkeypatch.setattr(runner, "_leads_terminal", lambda: typed)
    monkeypatch.setattr(sys, "argv", ["vth", *args] if typed else ["vth"])
    return CliRunner().invoke(app, [*args, "--json", "--home", str(tmp_path / "vth-data")])


GUARDED = {
    "install": ["plugins", "install", NAME, "--url", "https://git.example.test/o/r",
                "--folder", FOLDER],
    "js-install": ["plugins", "js-install", "nope", "--path", "/nonexistent"],
    "js-remove": ["plugins", "js-remove", "nope"],
}  # fmt: skip


@pytest.fixture
def no_service(monkeypatch: pytest.MonkeyPatch) -> None:
    from vector_trading.services import plugin_js

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a refused command reached the service")

    for name in ("install", "update", "remove"):
        monkeypatch.setattr(pm, name, refuse)
    for name in ("js_install", "js_remove"):
        monkeypatch.setattr(plugin_js, name, refuse)
    monkeypatch.setattr(pm, "_run", refuse)


@pytest.mark.parametrize("action", sorted(GUARDED))
def test_a_program_cannot_run_a_change_command(
    action: str, no_service: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    done = _cli(GUARDED[action], monkeypatch, tmp_path, typed=False)
    assert done.exit_code == 1
    message = json.loads(done.stdout)["error"]["message"]
    assert message.startswith(
        f"vth plugins {action} runs only when a person types it on their own terminal"
    )
    assert "On Windows, install with pip as docs/cli/14_plugins.md shows" in message


@pytest.mark.parametrize("action", sorted(GUARDED))
def test_a_bot_cannot_run_a_change_command_even_at_a_terminal(
    action: str, no_service: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from vector_trading.cli import runner

    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", *GUARDED[action]])
    monkeypatch.setenv("VT_BOT_ID", "worker-1")
    from typer.testing import CliRunner

    from vector_trading.cli.main import app

    done = CliRunner().invoke(app, [*GUARDED[action], "--json", "--home", str(tmp_path / "d")])
    assert done.exit_code == 1
    assert "runs only when a person types it on their own terminal" in done.stdout


@pytest.mark.parametrize("action", sorted(GUARDED))
def test_a_name_that_is_not_in_argv_is_refused(
    action: str, no_service: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from typer.testing import CliRunner

    from vector_trading.cli import runner
    from vector_trading.cli.main import app

    monkeypatch.setattr(runner, "_leads_terminal", lambda: True)
    monkeypatch.setattr(sys, "argv", ["vth", "plugins", action])  # an agent's other argv
    done = CliRunner().invoke(app, [*GUARDED[action], "--json", "--home", str(tmp_path / "d")])
    assert done.exit_code == 1
    assert "runs only when a person types it" in done.stdout


@pytest.mark.parametrize("action", ["js-install", "js-remove", "install"])
def test_the_gateway_refuses_the_change_commands(action: str) -> None:
    from vector_trading.cli.runner import REGISTRY

    assert REGISTRY[f"plugins {action}"].gateway is False
    assert REGISTRY["plugins js-list"].gateway is True


def _bots_home(tmp_path: Path) -> Path:
    from datetime import UTC, datetime

    from vector_trading.services.bots.store import BotStore

    home = tmp_path / "bots-home"
    home.mkdir()
    store = BotStore(home, lambda: datetime(2026, 12, 14, tzinfo=UTC))
    store.ensure_father()
    store.create("analyst", name="Analyst", platform_access="read")
    return home


@pytest.mark.parametrize("bot", ["father", "analyst"])
@pytest.mark.parametrize("argv", [GUARDED["js-install"], GUARDED["js-remove"], GUARDED["install"]])
def test_the_bot_guard_refuses_the_change_commands_for_the_father_and_a_worker(
    tmp_path: Path, bot: str, argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    from vector_trading.services.bots import guard

    home = _bots_home(tmp_path)
    with pytest.raises(SystemExit) as stop:
        guard.enforce(argv, {"VT_BOT_ID": bot, "VT_HOME": str(home)})
    assert stop.value.code != 0
    capsys.readouterr()


def test_the_father_may_read_js_list(tmp_path: Path) -> None:
    from vector_trading.services.bots import guard

    home = _bots_home(tmp_path)
    guard.enforce(["plugins", "js-list"], {"VT_BOT_ID": "father", "VT_HOME": str(home)})


def test_the_phone_is_refused_all_the_js_commands_and_the_desktop_may_only_list() -> None:
    from vector_trading.services.remote.scopes import MOBILE, REFUSED

    names = {"plugins js-list", "plugins js-install", "plugins js-remove"}
    assert names <= set(REFUSED)
    assert not names & set(MOBILE)
    allowed = {
        entry["name"]
        for entry in json.loads(
            (Path(__file__).parents[2] / "apps/desktop/src-tauri/allowlist.json").read_text()
        )
    }
    assert "plugins js-list" in allowed
    assert not {"plugins js-install", "plugins js-remove", "plugins install"} & allowed
