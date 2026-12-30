"""What a review calls new (Spec 41 section 16.1 as changed by CCR-41-31): the hosts, permissions and
credentials of the reviewed version that the **installed** version does not have, for every kind.
When the manifest of the installed version cannot be read, the review lists all of them and says that
nothing was compared (``compared`` false).

The plugins are those of ``test_plugin_release_install``: real git on a local repository, a fake pip,
a page that is paired. No network.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import fake_vendor
import pytest
from fastapi.testclient import TestClient
from test_plugin_changes import host_validator
from test_plugin_datasets import HOST, _recipe, vendor  # noqa: F401
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_manager_folder import PYPROJECT, SOURCE
from test_plugin_release_install import (  # noqa: F401
    SHAPES,
    Community,
    Shape,
    _vth,
    community,
    page,
    shape,
)
from test_plugin_ui_session import APPLY, PREPARE, UI, Page, pair, post
from test_plugin_versions_python import world  # noqa: F401

from vector_trading.extensions import ids, release
from vector_trading.services import js_plugins
from vector_trading.services.plugin_change_rules import widened

FUTURES = f"https://{fake_vendor.FUTURES_HOST}"
NOTHING: dict[str, list[str]] = {"permissions": [], "hosts": [], "credentials": []}
README = b"---\ntitle: An item\n---\nText.\n"


def _feed(version: str, folder: str) -> dict[str, str]:
    """A dataset package: an execution package may name no host."""
    module = ids.import_path("equitysi", "feed")
    pyproject = PYPROJECT.format(version=version, packages=json.dumps([module]))
    pyproject = pyproject.replace("vth-data-fixture", "equitysi.feed")
    code = f"{folder}/src/{module.replace('.', '/')}/__init__.py"
    return {
        f"{folder}/pyproject.toml": pyproject.replace("vth_data_fixture:", f"{module}:"),
        code: SOURCE.format(source_id="equitysi-feed"),
    }


FEED = Shape(
    "dataset", "package", "feed", "equitysi.feed", "python", _feed, {"package": "equitysi.feed"}
)


def _files(shape: Shape, version: str, hosts: list[str], keys: list[str]) -> dict[str, str]:  # noqa: F811
    """The files of ``version``, whose manifest names ``hosts`` and ``keys``: the permissions of a
    page, the credentials of a package."""
    files = shape.write(version, release.payload_folder(shape.prefix, shape.layout, None))
    [path] = [p for p in files if p.endswith(("vth-plugin.json", "dataset.json", "pyproject.toml"))]
    if shape.layout == "page":
        change = {"connect": hosts, "permissions": keys, "sends": "Symbols."}
        files[path] = json.dumps({**json.loads(files[path]), **change})
    elif shape.layout == "recipe":
        # one symbol of two markets would be one symbol of the dataset, which a download refuses
        markets = {HOST: ("spot-usdt", "AAAUSDT"), FUTURES: ("perp-usdt", "BBBUSDT")}
        request = json.loads(_recipe())["requests"][0]
        chosen = [markets[host] for host in hosts]
        requests = [{**request, "market": market, "symbols": [name]} for market, name in chosen]
        stated = {"schema": "vth.dataset.v2", "version": version}
        files[path] = _recipe(**stated, requests=requests, hosts=hosts)
    else:
        text = files[path].replace('["api.fixture.test"]', json.dumps(hosts))
        files[path] = text.replace('["API_KEY"]', json.dumps(keys))
    return files


def _release(
    community: Community,  # noqa: F811
    shape: Shape,  # noqa: F811
    version: str,
    hosts: list[str],
    keys: list[str] | None = None,
) -> None:
    files = _files(shape, version, hosts, keys or [])
    files[f"{shape.prefix}/README.md"] = README.decode()
    community.commits[version] = community.commit(files)
    rows = [{"version": v, "commit": c} for v, c in community.commits.items() if v[:3] == "2.0"]
    community.publish((shape, rows))


def _prepare(ui: TestClient, shape: Shape, action: str = "update", **more: Any) -> dict[str, Any]:  # noqa: F811
    answer = post(ui, PREPARE, {"kind": shape.change, "action": action, "name": shape.id, **more})
    assert answer.status_code == 200, answer.text
    host_validator("changeReview").validate({**answer.json()["review"], "kind": "js", "name": "x"})
    document: dict[str, Any] = answer.json()
    return document


#: Two hosts each kind may name, and what the kind calls a permission or a credential.
NAMES = {
    "page": (["https://one.example", "https://two.example"], ["market.read"], "permissions"),
    "recipe": ([HOST, FUTURES], [], "permissions"),
    "package": (["one.example", "two.example"], ["API_KEY"], "credentials"),
}
WITH_HOSTS = pytest.mark.parametrize(
    "shape", [SHAPES["page"], SHAPES["recipe"], FEED], ids=["page", "recipe", "package"]
)


@WITH_HOSTS
def test_an_update_with_the_same_hosts_adds_nothing(
    community: Community,  # noqa: F811
    page: Page,  # noqa: F811
    shape: Shape,  # noqa: F811
) -> None:
    hosts, keys, _what = NAMES[shape.layout]
    _release(community, shape, "2.0.0", hosts[:1], keys)
    done = _vth("install", shape.id)
    assert done[0] == 0, done
    _release(community, shape, "2.0.1", hosts[:1], keys)
    with page.client() as ui:
        pair(ui, page.terminal)
        review = _prepare(ui, shape)["review"]
    assert (review["from_version"], review["to_version"]) == ("2.0.0", "2.0.1")
    assert (review["widened"], review["compared"]) == (NOTHING, True)
    named = review["manifest"].get("connect") or review["manifest"]["hosts"]
    assert named == hosts[:1], "the review still says where it connects"


@WITH_HOSTS
def test_only_what_the_installed_version_does_not_have_is_new(
    community: Community,  # noqa: F811
    page: Page,  # noqa: F811
    shape: Shape,  # noqa: F811
) -> None:
    hosts, keys, what = NAMES[shape.layout]
    _release(community, shape, "2.0.0", hosts[:1])
    done = _vth("install", shape.id)
    assert done[0] == 0, done
    _release(community, shape, "2.0.1", hosts, keys)
    with page.client() as ui:
        pair(ui, page.terminal)
        first = _prepare(ui, shape)
        added = {**NOTHING, "hosts": hosts[1:], what: keys}
        assert (first["review"]["widened"], first["review"]["compared"]) == (added, True)
        answer = post(ui, APPLY, {"confirm_id": first["confirm_id"]})
        job = ui.get(f"/api/v1/plugins/changes/jobs/{answer.json()['job_id']}", headers=UI).json()
        assert job["state"] == "succeeded", (job["error"], job["log"])
        # the way back takes a host away, and that is nothing new
        back = _prepare(ui, shape, "install", version="2.0.0")["review"]
    assert (back["from_version"], back["to_version"]) == ("2.0.1", "2.0.0")
    assert (back["widened"], back["compared"]) == (NOTHING, True)


def _forget(shape: Shape, version: str) -> None:  # noqa: F811
    """The manifest of the installed version is not here any more."""
    if shape.layout == "page":
        folder = js_plugins.plugin_folder(js_plugins.plugins_root(), shape.id)
        (js_plugins.version_folder(folder, version) / "vth-plugin.json").unlink()
    else:
        shutil.rmtree(Path.home() / ".vector-trading" / "plugins" / "readme")


@WITH_HOSTS
def test_without_the_installed_manifest_all_is_listed_and_nothing_is_compared(
    community: Community,  # noqa: F811
    page: Page,  # noqa: F811
    shape: Shape,  # noqa: F811
) -> None:
    hosts, keys, what = NAMES[shape.layout]
    _release(community, shape, "2.0.0", hosts[:1], keys)
    done = _vth("install", shape.id)
    assert done[0] == 0, done
    _release(community, shape, "2.0.1", hosts[:1], keys)
    _forget(shape, "2.0.0")
    with page.client() as ui:
        pair(ui, page.terminal)
        review = _prepare(ui, shape)["review"]
    assert review["widened"] == {**NOTHING, "hosts": hosts[:1], what: keys}
    assert review["compared"] is False


def test_a_kept_manifest_of_another_commit_is_not_compared(
    community: Community,  # noqa: F811
    page: Page,  # noqa: F811
) -> None:
    """The same version from another commit, installed past vth: its manifest is not known."""
    package = FEED
    _release(community, package, "2.0.0", ["one.example"])
    assert _vth("install", package.id)[0] == 0
    _release(community, package, "2.0.1", ["one.example"])
    [kept] = (Path.home() / ".vector-trading" / "plugins" / "readme").rglob("kept.json")
    kept.write_text(json.dumps({"commit": "f" * 40}))
    with page.client() as ui:
        pair(ui, page.terminal)
        review = _prepare(ui, package)["review"]
    assert (review["widened"]["hosts"], review["compared"]) == (["one.example"], False)


def test_a_profile_names_no_host_so_nothing_is_ever_new(
    community: Community,  # noqa: F811
    page: Page,  # noqa: F811
) -> None:
    profile = SHAPES["profile"]
    community.publish((profile, community.rows(profile, "1.0.0")))
    assert _vth("install", profile.id)[0] == 0
    community.publish((profile, community.rows(profile, "1.0.0", "1.0.1")))
    with page.client() as ui:
        pair(ui, page.terminal)
        review = _prepare(ui, profile)["review"]
    assert (review["widened"], review["compared"]) == (NOTHING, True)


def test_a_first_install_and_a_removal_compare_with_nothing(
    community: Community,  # noqa: F811
    page: Page,  # noqa: F811
    shape: Shape,  # noqa: F811
) -> None:
    community.publish((shape, community.rows(shape, "1.0.1")))
    with page.client() as ui:
        pair(ui, page.terminal)
        review = _prepare(ui, shape, "install")["review"]
        assert (review["from_version"], review["compared"]) == (None, True)
        assert _vth("install", shape.id)[0] == 0
        review = _prepare(ui, shape, "remove")["review"]
    assert (review["widened"], review["compared"]) == (NOTHING, True)


def test_a_new_name_is_new_however_it_is_written() -> None:
    old = {"connect": ["https://a.example"], "permissions": ["market.read"]}
    new = {"connect": ["https://a.example", "wss://a.example"], "permissions": ["market.read"]}
    assert widened(old, new)["hosts"] == ["wss://a.example"]
    assert widened({"hosts": ["a.example"]}, {"hosts": ["b.example"], "credentials": ["KEY"]}) == {
        "permissions": [], "hosts": ["b.example"], "credentials": ["KEY"],
    }  # fmt: skip
    assert widened(None, new) == {
        **NOTHING,
        "hosts": new["connect"],
        "permissions": ["market.read"],
    }
    assert widened(old, None) == NOTHING
