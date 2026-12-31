"""What a review calls new (Spec 41 section 16.1 as changed by CCR-41-31): the hosts, permissions and
credentials of the reviewed version that the **installed** version does not have, for every kind.
When the manifest of the installed version cannot be read, the review lists all of them and says that
nothing was compared (``compared`` false). Of a chat harness it also names the programs, the
variables, the fields of the files that are read and other words on what is sent (CCR-41-40).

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
from test_plugin_harness_kind import PYPROJECT as HARNESS
from test_plugin_harness_kind import SENDS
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
from vector_trading.extensions.manifest import parse_package_manifest
from vector_trading.services import js_plugins
from vector_trading.services.plugin_change_rules import widened

FUTURES = f"https://{fake_vendor.FUTURES_HOST}"
#: What only a chat harness can fill: empty in the answer for every other kind.
HARNESS_ONLY: dict[str, Any] = {"programs": [], "environment": [], "reads": [], "sends": None}
NOTHING: dict[str, Any] = {"permissions": [], "hosts": [], "credentials": [], **HARNESS_ONLY}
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
        "permissions": [], "hosts": ["b.example"], "credentials": ["KEY"], **HARNESS_ONLY,
    }  # fmt: skip
    assert widened(None, new) == {
        **NOTHING,
        "hosts": new["connect"],
        "permissions": ["market.read"],
    }
    assert widened(old, None) == NOTHING


# ------------------------------------------------------------------------------- a chat harness

SETTINGS = "~/.demo-agent/settings.json"
MODELS = """
[tool.vth.harness.models_file]
folder = ".demo-agent"
file = "models.json"
fields = ["model"]
"""


def _asks(*changes: tuple[str, str], more: str = "") -> dict[str, Any]:
    """The manifest of the demo harness with ``changes``, as a review has it."""
    text = HARNESS
    for old, new in changes:
        assert old in text, old
        text = text.replace(old, new)
    return parse_package_manifest(text + more).to_dict()


PROGRAMS, VARIABLES = 'programs = ["demo-agent"]', 'environment = ["DEMO_AGENT_CONFIG"]'
FIELDS, TWO_FIELDS = 'fields = ["model"]', 'fields = ["effort", "model"]'
TWO_PROGRAMS = 'programs = ["demo-agent", "other-agent"]'


@pytest.mark.parametrize(
    ("new", "added"),
    [
        (_asks((PROGRAMS, TWO_PROGRAMS)), {"programs": ["other-agent"]}),
        (_asks((PROGRAMS, 'programs = ["other-agent"]')), {"programs": ["other-agent"]}),
        (
            _asks((VARIABLES, 'environment = ["DEMO_AGENT_CONFIG", "OTHER_CONFIG"]')),
            {"environment": ["OTHER_CONFIG"]},
        ),
        (_asks((FIELDS, TWO_FIELDS)), {"reads": [f"{SETTINGS}: effort"]}),
        # the same field of another file is new, also when the first file is no longer read
        (_asks(("settings.json", "other.json")), {"reads": ["~/.demo-agent/other.json: model"]}),
        (_asks(('".demo-agent"', '".other"')), {"reads": ["~/.other/settings.json: model"]}),
        (_asks(more=MODELS), {"reads": ["~/.demo-agent/models.json: model"]}),
        (_asks((SENDS, "Your words.")), {"sends": {"old": SENDS, "new": "Your words."}}),
        (
            _asks((PROGRAMS, TWO_PROGRAMS), (FIELDS, TWO_FIELDS), (SENDS, "Your words.")),
            {
                "programs": ["other-agent"],
                "reads": [f"{SETTINGS}: effort"],
                "sends": {"old": SENDS, "new": "Your words."},
            },
        ),
    ],
    ids=[
        "program", "other program", "variable", "field", "file", "folder", "models file", "sends",
        "several",
    ],
)  # fmt: skip
def test_what_a_harness_asks_for_in_addition_is_named(
    new: dict[str, Any], added: dict[str, Any]
) -> None:
    assert widened(_asks(), new) == {**NOTHING, **added}


def test_a_harness_that_asks_for_less_or_in_another_order_adds_nothing() -> None:
    more = _asks((PROGRAMS, TWO_PROGRAMS), (FIELDS, TWO_FIELDS), more=MODELS)
    swapped = _asks(
        (PROGRAMS, 'programs = ["other-agent", "demo-agent"]'),
        (FIELDS, 'fields = ["model", "effort"]'),
        more=MODELS,
    )
    for old, new in ((more, _asks()), (more, swapped), (swapped, more), (more, more)):
        assert widened(old, new) == NOTHING
    spaced = {**_asks(), "sends": SENDS.replace(" ", "  ") + "\n"}
    assert widened(_asks(), spaced) == NOTHING, "other white space says nothing else"


def test_a_harness_that_cannot_be_compared_lists_all_that_it_asks_for() -> None:
    assert widened(None, _asks(more=MODELS)) == {
        **NOTHING,
        "programs": ["demo-agent"],
        "environment": ["DEMO_AGENT_CONFIG"],
        "reads": [f"{SETTINGS}: model", "~/.demo-agent/models.json: model"],
        "sends": {"old": None, "new": SENDS},
    }


@pytest.mark.parametrize("kind", ["connector", "dataset", "execution", "js"])
def test_the_answers_for_every_other_kind_are_those_of_before(kind: str) -> None:
    """The three lists as they were before CCR-41-40, written down, and nothing in the new ones: other
    words on what is sent are no question for these kinds."""
    old = {"kind": kind, "hosts": ["a.example"], "credentials": ["KEY"], "sends": "Symbols."}
    new = {
        "kind": kind, "hosts": ["b.example", "a.example"], "credentials": ["TOKEN", "KEY"],
        "permissions": ["market.read"], "sends": "Your orders.", "harness": None,
    }  # fmt: skip
    before = {
        (0, 1): {"permissions": ["market.read"], "hosts": ["b.example"], "credentials": ["TOKEN"]},
        (1, 0): {"permissions": [], "hosts": [], "credentials": []},
        (0, 0): {"permissions": [], "hosts": [], "credentials": []},
        (None, 0): {"permissions": [], "hosts": ["a.example"], "credentials": ["KEY"]},
        (None, 1): {
            "permissions": ["market.read"],
            "hosts": ["b.example", "a.example"],
            "credentials": ["TOKEN", "KEY"],
        },
    }
    for (was, now), answer in before.items():
        found = widened(None if was is None else (old, new)[was], (old, new)[now])
        assert found == {**answer, **HARNESS_ONLY}, (was, now)
