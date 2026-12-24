"""The installer refuses compiled code (Spec 37 section 7.4, CCR-37-20).

A source that holds a file of a compiled language, a native library or an ``ext-modules`` table is
refused before any build, whether it comes from ``--path``, ``--url`` or the catalog; a staged
package whose wheel is built for a platform, or that holds a native library all the same, is refused
before anything is installed.

The unit tests use the catalog repository and the fake pip of ``test_plugin_versions_python``: git
and the check child are real, and the fake builds whatever it is given, so only vth refuses. The
functional tests run the command with real pip in a throwaway environment, against local servers.
"""

from __future__ import annotations

import json
import os
import sysconfig
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from test_plugin_manager import _git, _package, _Real, git_home, real  # noqa: F401
from test_plugin_versions_python import (
    EXEC,
    FOLDER,
    World,
    _commit,
    _exec_files,
    _exec_line,
    _install,
    _installed_version,
    _progress,
    _say,
    _update,
    world,  # noqa: F401
)
from typer.testing import CliRunner

from vector_trading.cli import runner
from vector_trading.cli.main import app
from vector_trading.errors import ConfigError
from vector_trading.services import plugin_manager as pm
from vector_trading.services.plugin_sources import compiled

VERSION = "2.0.0"
EXTENSION = """
[[tool.setuptools.ext-modules]]
name = "vector_trading_exec._fast"
sources = ["src/vector_trading_exec/fast.txt"]
"""
PACKAGE = f"{FOLDER}/src/vector_trading_exec"
MODULE = '#include <Python.h>\nstatic struct PyModuleDef m = {PyModuleDef_HEAD_INIT, "_fast"};\n'
MODULE += "PyMODINIT_FUNC PyInit__fast(void) { return PyModule_Create(&m); }\n"


def _release(world: World, more: dict[str, str], table: str = "") -> str:  # noqa: F811
    """Version 2.0.0 of the package with the files ``more``, committed and listed as latest."""
    files = _exec_files(VERSION, extra=more)
    files[f"{FOLDER}/pyproject.toml"] += table
    world.commits[VERSION] = _commit(world.repo, files, VERSION)
    world.publish([_exec_line(world, {"1.0.0": False, VERSION: False}, VERSION)], revision=2)
    return world.commits[VERSION]


def _from_path(world: World, **more: Any) -> dict[str, Any]:  # noqa: F811
    folder = str(world.repo / FOLDER)
    return pm.install(EXEC, url=None, commit=None, path=folder, notice=_say, progress=_progress)


def _from_url(world: World, **more: Any) -> dict[str, Any]:  # noqa: F811
    return pm.install(
        EXEC, url=world.repo.as_uri(), commit=world.commits[VERSION], path=None, folder=FOLDER,
        notice=_say, progress=_progress, **more,
    )  # fmt: skip


def _from_catalog(world: World, **more: Any) -> dict[str, Any]:  # noqa: F811
    return _install(EXEC, VERSION, **more)


Source = Callable[..., dict[str, Any]]


@pytest.fixture(params=[_from_path, _from_url, _from_catalog], ids=["path", "url", "catalog"])
def source(
    request: pytest.FixtureRequest,
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> Source:
    """One of the three ways a package comes in. The fake pip also builds a folder: it is the
    checkout of the commit."""
    monkeypatch.setattr(pm, "_check_url", lambda url: url)  # a ``file://`` repository
    build = world.pip.build

    def any_source(requirement: str, into: Path) -> None:
        if " @ git+" in requirement:
            return build(requirement, into)
        head = world.commits[VERSION]
        build(f"{EXEC} @ git+{world.repo.as_uri()}@{head}^0#subdirectory={FOLDER}", into)
        (info,) = into.glob("*.dist-info")
        direct = {"url": Path(requirement).as_uri(), "dir_info": {}}
        (info / "direct_url.json").write_text(json.dumps(direct))

    monkeypatch.setattr(world.pip, "build", any_source)
    chosen: Source = request.param
    return chosen


def _wheel_tags(world: World, monkeypatch: pytest.MonkeyPatch, *tags: str) -> None:  # noqa: F811
    """The fake pip writes the ``WHEEL`` file of a wheel with ``tags``, as pip does."""
    build = world.pip.build

    def tagged(requirement: str, into: Path) -> None:
        build(requirement, into)
        (info,) = into.glob("*.dist-info")
        lines = ["Wheel-Version: 1.0", "Root-Is-Purelib: false", *(f"Tag: {tag}" for tag in tags)]
        (info / "WHEEL").write_text("\n".join(lines) + "\n")

    monkeypatch.setattr(world.pip, "build", tagged)


# ---------------------------------------------------------------------- before any build


COMPILED = {
    "a C file": ({f"{PACKAGE}/fast.c": MODULE}, "", "src/vector_trading_exec/fast.c"),
    "ext-modules": ({}, EXTENSION, "pyproject.toml [tool.setuptools] ext-modules"),
    "a native library": (
        {f"{PACKAGE}/_fast.cpython-314-x86_64-linux-gnu.so": "native"},
        "",
        "src/vector_trading_exec/_fast.cpython-314-x86_64-linux-gnu.so",
    ),
}


@pytest.mark.parametrize("what", COMPILED)
def test_compiled_code_is_refused_before_any_build(
    source: Source,
    world: World,  # noqa: F811
    what: str,
) -> None:
    files, table, named = COMPILED[what]
    _release(world, files, table)
    with pytest.raises(ConfigError, match="compiled code") as refused:
        source(world)
    assert named in str(refused.value)
    assert not {"stage", "install"} & set(world.pip.calls)
    assert _installed_version(world) is None


def test_pure_python_installs_from_every_source(
    source: Source,
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _release(world, {f"{FOLDER}/docs/c.md": "Written in C, once.\n"})
    _wheel_tags(world, monkeypatch, "py3-none-any")
    assert source(world)["status"] == "changed"
    assert _installed_version(world) == VERSION


def test_an_update_and_a_dry_run_refuse_compiled_code_too(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pm, "_check_url", lambda url: url)
    _release(world, {f"{PACKAGE}/fast.c": MODULE})
    assert _install(EXEC, "1.0.0")["status"] == "changed"
    ran = list(world.pip.calls)
    with pytest.raises(ConfigError, match=r"fast\.c"):
        _update()
    with pytest.raises(ConfigError, match=r"fast\.c"):
        _from_url(world, dry_run=True)
    assert not {"stage", "install"} & set(world.pip.calls[len(ran) :])
    assert _installed_version(world) == "1.0.0"


def test_a_folder_gives_the_names_of_all_its_files_but_gits(tmp_path: Path) -> None:
    for name in ("pyproject.toml", "src/a/x.c", ".git/refs/heads/y.c", "src/a/.hidden/z.so"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("")
    (tmp_path / "src" / "linked.so").symlink_to(tmp_path / "nowhere")
    (tmp_path / "vendor").symlink_to(tmp_path / "src")
    assert compiled.folder_names(tmp_path) == [
        "pyproject.toml", "src/a/.hidden/z.so", "src/a/x.c", "src/linked.so", "vendor",
    ]  # fmt: skip


def test_the_message_names_three_files_and_counts_the_others() -> None:
    names = ["d.c", "c.c", "b.so", "a\x1b[31m.pyx", "ok.py"]
    with pytest.raises(ConfigError) as refused:
        compiled.refuse_compiled("<source>", names, "")
    text = str(refused.value)
    assert text.startswith(
        "<source> holds compiled code, and vth installs only Python: a [31m.pyx is compiled code "
        "or its source; a plugin is Python, or HTML and JS for a page. b.so is compiled code"
    )
    assert "c.c is" in text and "d.c" not in text and text.endswith("(and 1 more)")


# ---------------------------------------------------------------------- the stage


@pytest.mark.parametrize(
    "tags",
    [("cp314-cp314-manylinux_2_17_x86_64",), ("py3-none-linux_x86_64",), ("py3-none-any", "x"), ()],
)
def test_a_staged_wheel_for_a_platform_is_not_installed(
    source: Source,
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    tags: tuple[str, ...],
) -> None:
    _release(world, {})
    _wheel_tags(world, monkeypatch, *tags)
    result = source(world)
    assert result["status"] == "check_failed"
    assert "py3-none-any" in result["error"] and all(tag in result["error"] for tag in tags)
    assert world.pip.calls[-1] == "stage"
    assert _installed_version(world) is None


def test_a_native_library_a_build_brought_in_is_not_installed(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A folder behind a symbolic link is not read, and a build may copy from it."""
    build = world.pip.build

    def copying(requirement: str, into: Path) -> None:
        build(requirement, into)
        (into / "vector_trading_exec" / "_fast.so").write_bytes(b"\x7fELF\0")

    monkeypatch.setattr(world.pip, "build", copying)
    _release(world, {})
    result = _from_catalog(world)
    assert result["status"] == "check_failed" and "_fast.so" in result["error"]
    assert _installed_version(world) is None


# ---------------------------------------------------------------------- the command, with real pip


def _vth_install(folder: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[int, str]:
    """``vth plugins install vector-trading-exec --path <folder>``, typed at a terminal."""
    monkeypatch.setattr(runner, "_typed_local", lambda _args: True)
    done = CliRunner().invoke(app, ["plugins", "install", EXEC, "--path", str(folder)])
    return done.exit_code, " ".join(done.output.split())


def test_the_command_refuses_a_real_folder_with_a_c_extension(
    real: _Real,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VT_HOME", str(real.tmp / "vt"))
    work = real.tmp / "work"
    _package(work, marker="native")
    (work / "vector_trading_exec" / "fast.c").write_text(MODULE)
    table = '\n[[tool.setuptools.ext-modules]]\nname = "vector_trading_exec._fast"\n'
    table += 'sources = ["vector_trading_exec/fast.c"]\n'
    with (work / "pyproject.toml").open("a") as pyproject:
        pyproject.write(table)
    before = sorted(os.listdir(real.site))
    code, output = _vth_install(work, monkeypatch)
    assert code == 1, output
    assert "vector_trading_exec/fast.c is compiled code" in output
    assert "[tool.setuptools] ext-modules" in output
    assert real.installed() is None and sorted(os.listdir(real.site)) == before
    assert real.index.hits == []  # pip did not even fetch setuptools
    assert not list(work.rglob("*.so"))


def test_the_command_refuses_a_real_wheel_built_for_a_platform(
    real: _Real,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("VT_HOME", str(real.tmp / "vt"))
    work = real.tmp / "work"
    _package(work, marker="platform")
    platform = sysconfig.get_platform().replace("-", "_").replace(".", "_")
    with (work / "pyproject.toml").open("a") as pyproject:
        pyproject.write(f'\n[tool.distutils.bdist_wheel]\nplat-name = "{platform}"\n')
    code, output = _vth_install(work, monkeypatch)
    assert code == 1, output
    assert f"py3-none-{platform}" in output
    assert real.installed() is None
