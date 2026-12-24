"""Namespaced Python packages (Spec 37 sections 3, 4 and 6 as changed by CCR-37-14): install and
list by id (``kimnt93.ppo`` or ``kimnt93/ppo``, stored in the dot form), the ``--folder`` rule with
a dot, ``[project].name`` equal to the id, the stage rule (exactly ``vth/`` and one dist-info, only
``vth/community_<owner_>/<slug_>/`` below it, no ``__init__.py`` above that folder), the check
child's import path, the list fields ``owner``, ``slug`` and ``display``, and the legacy seven by
their old names.

The space of ``test_plugin_versions_python`` is reused: a real ``file://`` git repository, a fake
raw host for ``index.json``, real git and a real check child, and pip faked at the process seam.
No network.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from typing import Any

import pytest
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_versions_python import (  # noqa: F401
    EXEC,
    World,
    _commit,
    _exec_files,
    _exec_line,
    _install,
    _line,
    _progress,
    _say,
    _update,
    world,
)

from vector_trading.errors import ConfigError
from vector_trading.extensions import contracts
from vector_trading.services import plugin_manager as pm
from vector_trading.services import plugin_sources as rules

PPO = "kimnt93.ppo"
PPO_FOLDER = "execution/kimnt93.ppo"
PPO_MODULE = "vth.community_kimnt93.ppo"
GROUP = contracts.EXECUTION_GROUP


@pytest.fixture
def space(world: World) -> World:  # noqa: F811
    """The world of the version tests, under its own name here."""
    return world


def _release(space: World, version: str = "1.0.0", **kw: Any) -> str:
    """Commit ``kimnt93.ppo`` ``version`` (``name``, ``module`` and ``extra`` change it) and
    publish it in the catalog beside ``vector-trading-exec``."""
    files = _exec_files(
        version, name=kw.get("name", PPO), folder=PPO_FOLDER,
        module=kw.get("module", PPO_MODULE), algo="kimnt93-halves", extra=kw.get("extra"),
    )  # fmt: skip
    commit = _commit(space.repo, files)
    space.commits[f"ppo-{version}"] = commit
    versions = [
        (v.removeprefix("ppo-"), c, False) for v, c in space.commits.items() if v.startswith("ppo-")
    ]
    ppo = _line(PPO, "execution", PPO_FOLDER, versions, version, owner="kimnt93", slug="ppo")
    old = _exec_line(space, {"1.0.0": False, "1.1.0": False}, "1.1.0")
    space.publish([old, ppo], revision=len(versions) + 1)
    return commit


def _item(name: str) -> dict[str, Any]:
    return next(i for i in pm.list_plugins()["items"] if i["name"] == name)


def _imports(space: World, code: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(space.site)}
    return subprocess.run(
        [sys.executable, "-P", "-c", code], capture_output=True, text=True, env=env, timeout=60,
        check=False,
    )  # fmt: skip


# ---------------------------------------------------------------------- install and list by id


@pytest.mark.parametrize("name", [PPO, "kimnt93/ppo"])
def test_plugin_manager_installs_a_namespaced_package_by_its_id(space: World, name: str) -> None:
    commit = _release(space)
    result = _install(name)
    assert (result["status"], result["name"]) == ("changed", PPO)
    assert result["after"] == {"version": "1.0.0", "commit": commit}
    assert space.pip.calls == ["pip-version", "stage", "install"]
    done = _imports(space, f"import vth, {PPO_MODULE} as m; print(m.VERSION, vth.__file__)")
    assert done.stdout.split() == ["1.0.0", "None"], done.stderr
    item = _item(PPO)
    assert (item["owner"], item["slug"], item["display"]) == ("kimnt93", "ppo", "kimnt93/ppo")
    assert (item["package"], item["status"], item["provides"]) == (
        PPO_MODULE, "ok", ["kimnt93-halves"],
    )  # fmt: skip
    assert (item["latest"], item["update_available"]) == ("1.0.0", False)
    assert list(item) == list(contracts.PLUGINS_LIST_ITEM_FIELDS)


def test_plugin_manager_updates_and_removes_a_namespaced_package_by_its_id(space: World) -> None:
    _release(space, "1.0.0")
    _release(space, "1.1.0")
    _install(PPO, "1.0.0")
    assert _item(PPO)["update_available"] is True
    moved = _update("kimnt93/ppo")
    assert (moved["status"], moved["after"]["version"]) == ("changed", "1.1.0")
    assert _install(PPO, "1.0.0")["after"]["version"] == "1.0.0"
    removed = pm.remove("kimnt93/ppo", notice=_say, progress=_progress)
    assert (removed["status"], removed["after"]) == ("changed", None)
    assert space.pip.installed(PPO) is None


def test_plugin_manager_the_legacy_packages_keep_their_old_names(space: World) -> None:
    result = _install(EXEC)
    assert (result["status"], result["name"]) == ("changed", EXEC)
    item = _item(EXEC)
    assert (item["owner"], item["slug"], item["display"]) == ("equitysi", "exec", "equitysi/exec")
    assert item["package"] == "vector_trading_exec"


def test_plugin_manager_a_plain_name_has_no_owner_and_is_its_own_name() -> None:
    from vector_trading.services.plugin_packages import identity

    assert identity("vth-data-okx").display == "equitysi/okx"
    plain = identity("my-feed")
    assert (plain.id, plain.owner, plain.display) == ("my-feed", "", "my-feed")
    assert identity(PPO).id == PPO
    assert identity("vth.ppo").owner == ""  # a reserved owner is no namespace


# ---------------------------------------------------------------------- what the stage holds


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (
            {"extra": {f"{PPO_FOLDER}/src/vth/__init__.py": ""}},
            r"in vth/ more than community_kimnt93/",
        ),
        ({"extra": {f"{PPO_FOLDER}/src/other/__init__.py": ""}}, r"extra entries other"),
        (
            {"extra": {f"{PPO_FOLDER}/src/vth/community_kimnt93/__init__.py": ""}},
            r"in vth/community_kimnt93/ more than ppo/",
        ),
        ({"module": "vth.community_other.ppo"}, r"in vth/ more than community_kimnt93/"),
        ({"module": "vth.community_kimnt93.other"}, r"in vth/community_kimnt93/ more than ppo/"),
        (
            {"name": "kimnt93-ppo"},
            r"\[project\]\.name must be the id kimnt93\.ppo; found 'kimnt93-ppo'",
        ),
        ({"name": "Kimnt93.PPO"}, r"\[project\]\.name must be the id kimnt93\.ppo"),
    ],
)
def test_plugin_manager_a_namespaced_stage_that_breaks_the_rule_is_check_failed(
    space: World, change: dict[str, Any], problem: str
) -> None:
    _release(space, **change)
    result = _install(PPO)
    assert result["status"] == "check_failed", result
    assert re.search(problem, result["error"]), result["error"]
    assert "install" not in space.pip.calls
    assert space.pip.installed(PPO) is None
    assert not (space.site / "vth").exists()


def test_plugin_manager_the_check_child_wants_vth_as_a_namespace_package(space: World) -> None:
    _release(space)
    _install(PPO)
    (space.site / "vth" / "__init__.py").write_text("")  # not through the stage rule
    found = pm._check(PPO, None, GROUP)[PPO]
    assert found["status"] == "broken"
    assert "vth must be a namespace package, with no __init__.py" in found["error"]


def test_plugin_manager_a_dot_needs_a_namespaced_spec(space: World) -> None:
    """A package id whose folder is not ``<kind folder>/<id>`` is refused before git runs."""
    with pytest.raises(ConfigError, match=r"a package id needs --folder <kind>/kimnt93\.ppo"):
        pm.install(
            PPO, url="https://git.example.test/o/r", commit=None, path=None,
            folder="execution/other", notice=_say, progress=_progress,
        )  # fmt: skip
    assert space.pip.calls == []


# ---------------------------------------------------------------------- the folder rule


def test_plugin_manager_the_folder_rule_is_the_contract_rule() -> None:
    assert f"^{rules._FOLDER.pattern}$" == contracts.NAMESPACED_FOLDER_PATTERN
    for good in ("execution/kimnt93.ppo", "data/kimnt93.my-feed", "broker/connectors", "data/x"):
        assert rules._check_folder_name(good) == good
    for bad in (
        "execution/kimnt93..ppo", "execution/.ppo", "execution/kimnt93.ppo.x", "execution/vth.ppo",
        "execution/kimnt93.Ppo", "execution/kimnt93.1ppo", "execution/a.b/c", "execution/kimnt93.",
    ):  # fmt: skip
        with pytest.raises(ConfigError, match="--folder must look like"):
            rules._check_folder_name(bad)


def test_plugin_manager_namespaced_id_takes_both_spellings() -> None:
    assert rules.namespaced_id("kimnt93.ppo") == ("kimnt93", "ppo")
    assert rules.namespaced_id("kimnt93/ppo") == ("kimnt93", "ppo")
    assert rules.namespaced_id("equitysi.exec") == ("equitysi", "exec")
    for other in ("vector-trading-exec", "ppo", "vth.ppo", "Kimnt93.ppo", "a.b.c", "a/b/c"):
        assert rules.namespaced_id(other) is None, other
