"""What the page of a plugin says of one version, from that version's own manifest (Spec 41 section
15.6): ``needs``, ``recipe`` and ``changes`` of ``vt.plugins.entry.v1``.

The host is the fake one of ``test_plugin_readme``; the installed plugins are those of
``test_plugin_readme_kept``: real git on local repositories, a fake pip, no network.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import fake_vendor
import pytest
from test_plugin_datasets import HOST, _recipe, vendor  # noqa: F401
from test_plugin_manager import git_home  # noqa: F401
from test_plugin_readme import DEMO, FEED, NEW, OLD, OTHER, Machine, _line, _readme, machine  # noqa: F401
from test_plugin_readme_kept import _dark, _kept, _rows, released  # noqa: F401
from test_plugin_release_install import (  # noqa: F401
    Community,
    Shape,
    _vth,
    community,
    shape,
)
from test_plugin_versions_python import world  # noqa: F401

from vector_trading.services.plugin_sources import entry_facts, readme

VENUE, ALGO = "connector/kimnt93/venue", "execution/kimnt93/halves"
MAJORS, SPOT = "dataset/equitysi/majors-1d", "profile/equitysi/spot"
NOTHING: dict[str, Any] = {"hosts": [], "permissions": [], "credentials": [], "sends": ""}


def _page(version: str = "1.0.1", **change: Any) -> str:
    manifest = {
        "schema": "vth.plugin.v1", "name": "demo", "title": "Demo", "version": version,
        "entry": "index.html", "host_api": 1, "permissions": ["market.read"],
        "connect": ["wss://stream.example"], "sends": "The symbols you look at.",
    }  # fmt: skip
    return json.dumps(manifest | change)


def _package(kind: str, hosts: str, sends: str = "The orders you place.", fields: str = "") -> str:
    return (
        f'[project]\nname = "x"\nversion = "1.0.1"\n[tool.vth]\nkind = "{kind}"\n'
        f'contract_revision = 1\nhosts = [{hosts}]\nsends = "{sends}"\ncredentials = [{fields}]\n'
    )


def _put(machine: Machine, entry: str, name: str, text: str, commit: str = NEW) -> None:  # noqa: F811
    machine.put(commit, f"{entry}/README.md", _readme("text\n"))
    machine.put(commit, f"{entry}/{name}", text)


def _asked(machine: Machine) -> list[str]:  # noqa: F811
    return [path.removeprefix("/test/community/") for path, _etag in machine.files_asked()]


# ------------------------------------------------------------------------------- each kind

ORIGIN = "The symbols and the dates of the bars it asks for."
TABLE: dict[str, tuple[str, str | None, str, dict[str, Any]]] = {
    "page": (DEMO, None, "src/vth-plugin.json", {
        "hosts": ["wss://stream.example"], "permissions": ["market.read"], "credentials": [],
        "sends": "The symbols you look at."}),
    "connector": (VENUE, "kimnt93.venue", "pyproject.toml", {
        "hosts": ["api.venue.example"], "permissions": [], "credentials": ["API_KEY"],
        "sends": "The orders you place."}),
    "execution": (ALGO, "kimnt93.halves", "pyproject.toml", {**NOTHING, "sends": "Nothing."}),
    "dataset package": (FEED, "kimnt93.feed", "pyproject.toml", {
        "hosts": ["feed.example"], "permissions": [], "credentials": [], "sends": "The symbols."}),
    "dataset recipe": (MAJORS, None, "src/dataset.json", {
        "hosts": [HOST], "permissions": [], "credentials": [], "sends": ORIGIN}),
}  # fmt: skip
FILES = {
    "page": _page(),
    "connector": _package("connector", '"api.venue.example"', fields='"API_KEY"'),
    "execution": _package("execution", "", "Nothing."),
    "dataset package": _package("dataset", '"feed.example"', "The symbols."),
    "dataset recipe": _recipe(schema="vth.dataset.v2", version="1.0.1"),
}


@pytest.mark.parametrize("kind", TABLE)
def test_the_needs_of_each_kind_come_from_the_manifest_of_the_version(
    machine: Machine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    fake_vendor.serve(monkeypatch, "binance")
    entry, package, name, needs = TABLE[kind]
    more = {} if package is None else {"package": package}
    machine.publish(_line(entry, {"version": "1.0.1", "commit": NEW}, **more))
    _put(machine, entry, name, FILES[kind])
    answer = machine.entry(package or entry.partition("/")[2])
    assert answer["needs"] == needs
    assert (answer["recipe"] is None) == (kind != "dataset recipe")
    # one file more than the README, at the commit of the release, and nothing else
    assert _asked(machine) == [f"{NEW}/{entry}/README.md", f"{NEW}/{entry}/{name}"]


@pytest.mark.parametrize("version", [{"commit": NEW}, {"built_in": "spot"}])
def test_a_profile_needs_nothing_and_no_file_of_it_is_read(
    machine: Machine,  # noqa: F811
    version: dict[str, str],
) -> None:
    machine.publish(_line(SPOT, {"version": "1.0.1", **version}))
    ref = version.get("commit", "main")
    machine.put(ref, f"{SPOT}/README.md", _readme("text\n"))
    entry = machine.entry("equitysi/spot")
    assert (entry["needs"], entry["recipe"]) == (NOTHING, None)
    assert _asked(machine) == [f"{ref}/{SPOT}/README.md"]


def test_an_old_version_has_its_own_hosts_not_those_of_the_latest(machine: Machine) -> None:  # noqa: F811
    _put(machine, DEMO, "src/vth-plugin.json", _page("1.0.0", connect=["https://old.example"]), OLD)
    _put(machine, DEMO, "src/vth-plugin.json", _page())
    assert machine.entry(version="1.0.0")["needs"]["hosts"] == ["https://old.example"]
    assert machine.entry()["needs"]["hosts"] == ["wss://stream.example"]


def test_a_version_folder_is_read_there(machine: Machine) -> None:  # noqa: F811
    feed = {"version": "1.0.0", "folder": f"{FEED}/1.0.0", "commit": OTHER}
    page = {"version": "1.0.0", "folder": f"{DEMO}/1.0.0"}
    machine.publish(_line(FEED, feed, package="kimnt93.feed"), _line(DEMO, page), schema="v2")
    _put(machine, FEED, "1.0.0/pyproject.toml", FILES["dataset package"], OTHER)
    _put(machine, DEMO, "1.0.0/vth-plugin.json", _page("1.0.0"), "main")
    assert machine.entry("kimnt93.feed")["needs"]["hosts"] == ["feed.example"]
    assert machine.entry()["needs"]["permissions"] == ["market.read"]


# ------------------------------------------------------------- a manifest that cannot be read


@pytest.mark.parametrize(
    "text",
    [
        None,
        "",
        "not json",
        "[]",
        "\0",
        b"\xff\xfe",
        _page(connect=["http://plain.example"]),
        "[" * 100_000,
        _page(sends="x" * 200_000),
    ],
    ids=["missing", "empty", "text", "list", "control", "bytes", "rule", "deep", "large"],
)
def test_a_manifest_that_cannot_be_read_gives_null_and_the_description_still_comes(
    machine: Machine,  # noqa: F811
    text: str | bytes | None,
) -> None:
    machine.put(NEW, f"{DEMO}/README.md", _readme("About it.\n"))
    if text is not None:
        machine.put(NEW, f"{DEMO}/src/vth-plugin.json", text)
    entry = machine.entry()
    assert (entry["needs"], entry["description"]) == (None, "About it.\n")
    assert entry["changes"] == [{"version": "1.0.0", "text": "First release."}]


@pytest.mark.parametrize("size", [128_000, 128_001])
@pytest.mark.parametrize("kind", ["page", "connector", "dataset recipe"])
def test_a_manifest_is_read_up_to_128_000_bytes(
    machine: Machine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
    size: int,
) -> None:
    """One for each shape that has a manifest, filled up with spaces: only its size is wrong."""
    fake_vendor.serve(monkeypatch, "binance")
    entry, package, name, needs = TABLE[kind]
    more = {} if package is None else {"package": package}
    machine.publish(_line(entry, {"version": "1.0.1", "commit": NEW}, **more))
    text = FILES[kind].ljust(size)
    assert len(text.encode()) == size
    _put(machine, entry, name, text)
    answer = machine.entry(package or entry.partition("/")[2])
    read = size == 128_000
    assert answer["needs"] == (needs if read else None)
    assert (answer["recipe"] is not None) == (read and kind == "dataset recipe")
    # the rest of the page answers all the same
    assert (answer["readme"]["state"], answer["description"]) == ("ready", "text\n")
    assert answer["changes"] == [{"version": "1.0.0", "text": "First release."}]


REQUEST = {"source": "synthetic", "market": "synthetic", "interval": "1d", "start": "2026-01-01"}


@pytest.mark.parametrize(
    "change",
    [
        {"interval": []},
        {"market": {}},
        {"source": ["synthetic"]},
        {"source": "binance"},
        {"source": "nobody"},
        {"group": "a group beside the symbols"},
    ],
)
def test_a_recipe_that_does_not_parse_here_gives_null(
    machine: Machine,  # noqa: F811
    change: dict[str, Any],
) -> None:
    """Also one whose data source is not installed on this machine (``binance`` is a plugin)."""
    request = {**REQUEST, "symbols": ["AAA"], **change}
    text = _recipe(schema="vth.dataset.v2", version="1.0.1", requests=[request], hosts=[])
    machine.publish(_line(MAJORS, {"version": "1.0.1", "commit": NEW}))
    _put(machine, MAJORS, "src/dataset.json", text)
    entry = machine.entry("equitysi/majors-1d")
    assert (entry["needs"], entry["recipe"], entry["description"]) == (None, None, "text\n")


def test_the_recipe_of_a_dataset_says_each_download(
    machine: Machine,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_vendor.serve(monkeypatch, "binance")
    first = {"source": "binance", "market": "spot-usdt", "interval": "1d", "start": "2020-01-01"}
    requests = [{**first, "symbols": ["AAAUSDT", "BBBUSDT"]}, {**first, "group": "top"}]
    text = _recipe(schema="vth.dataset.v2", version="1.0.1", requests=requests)
    machine.publish(_line(MAJORS, {"version": "1.0.1", "commit": NEW}))
    _put(machine, MAJORS, "src/dataset.json", text)
    assert machine.entry("equitysi/majors-1d")["recipe"] == {
        "requests": [
            {**first, "symbols": ["AAAUSDT", "BBBUSDT"], "group": None},
            {**first, "symbols": [], "group": "top"},
        ],
        "hosts": [HOST],
        "limits": {"requests": 4, "symbols": 200},
    }
    assert _asked(machine) == [f"{NEW}/{MAJORS}/README.md", f"{NEW}/{MAJORS}/src/dataset.json"]


def test_a_recipe_of_two_intervals_gives_null(machine: Machine) -> None:  # noqa: F811
    """The rule of the install, not of the parser: such a recipe makes no dataset."""
    requests = [{**REQUEST, "symbols": ["AAA"], "interval": i} for i in ("1d", "1h")]
    text = _recipe(schema="vth.dataset.v2", version="1.0.1", requests=requests, hosts=[])
    machine.publish(_line(MAJORS, {"version": "1.0.1", "commit": NEW}))
    _put(machine, MAJORS, "src/dataset.json", text)
    assert machine.entry("equitysi/majors-1d")["recipe"] is None


def test_a_host_that_is_down_is_asked_once_and_the_needs_are_not_known(machine: Machine) -> None:  # noqa: F811
    calls: list[str] = []
    get = machine.host.get

    def counted(path: str, **kw: Any) -> Any:
        calls.append(path)
        return get(path, **kw)

    machine.host.get, machine.host.down = counted, True  # type: ignore[method-assign]
    entry = machine.entry()
    assert (entry["readme"]["state"], entry["needs"], entry["changes"]) == ("offline", None, [])
    assert len(calls) == 1, "the manifest is not asked for after a README that cannot be read"


def test_a_release_without_a_readme_still_says_what_it_needs(machine: Machine) -> None:  # noqa: F811
    machine.put(NEW, f"{DEMO}/src/vth-plugin.json", _page())
    entry = machine.entry()
    assert (entry["readme"]["state"], entry["changes"]) == ("missing", [])
    assert entry["needs"]["hosts"] == ["wss://stream.example"]


def test_a_manifest_at_a_commit_is_asked_for_once_for_good(machine: Machine) -> None:  # noqa: F811
    _put(machine, DEMO, "src/vth-plugin.json", _page())
    first = machine.entry()
    machine.clock.after(400 * 86_400)
    assert machine.entry()["needs"] == first["needs"]
    assert len(_asked(machine)) == 2


# ------------------------------------------------------------------------------ the changes


def test_the_changes_are_the_notes_of_the_change_log(machine: Machine) -> None:  # noqa: F811
    notes = (
        "  1.0.1: |\n    Faster.\n\n    <b>Two</b> lines.\n  1.0.0: First.\n  latest: no version\n"
    )
    machine.put(NEW, f"{DEMO}/README.md", _readme("text\n", notes))
    entry = machine.entry()
    assert entry["changes"] == [
        {"version": "1.0.1", "text": "Faster.\n\n<b>Two</b> lines."},
        {"version": "1.0.0", "text": "First."},
    ]
    assert entry["changelog"] == "## 1.0.1\nFaster.\n\n<b>Two</b> lines.\n\n## 1.0.0\nFirst.\n"
    machine.put(OLD, f"{DEMO}/README.md", "no front matter\n")
    entry = machine.entry(version="1.0.0")
    assert (entry["changes"], entry["changelog"]) == ([], None)


@pytest.mark.parametrize(
    "front",
    [
        "changelog:\n" + "".join(f"  0.0.{n}: note {n}\n" for n in range(250)),
        "changelog:\n" + "".join(f"  0.0.{n}: {'x' * 900}\n" for n in range(30)),
        f"changelog:\n  1.0.0: {'y' * 30_000}\n",
        "changelog: text\n",
        "",
    ],
)
def test_the_changes_have_the_limits_of_the_change_log(front: str) -> None:
    changes = readme.changes(front)
    text = "\n".join(f"## {c['version']}\n{c['text']}\n" for c in changes)
    assert (readme.changelog(front) or "") == text
    assert len(changes) <= 200 and len(text) <= 20_000


# -------------------------------------------------------------------- an installed version


INSTALLED = {
    "page": {**NOTHING, "sends": "nothing"},
    "profile": NOTHING,
    "dataset": {**NOTHING, "hosts": [HOST], "sends": ORIGIN},
    "execution": {**NOTHING, "sends": "Nothing."},
}


def test_an_installed_version_says_its_needs_with_no_request(
    released: Community,  # noqa: F811
    shape: Shape,  # noqa: F811
) -> None:
    assert _vth("install", shape.id)[0] == 0
    for dark in (False, True):
        released.clock.after(100_000)
        released.raw.asked.clear()
        if dark:  # every call of the transport fails, and the copy of the catalog is gone
            _dark(released)
        else:

            def refuse(path: str, **_kw: Any) -> Any:
                raise AssertionError(f"asked for {path}")

            released.raw.get, get = refuse, released.raw.get  # type: ignore[method-assign]
        entry = _vth("entry", shape.id)[1]["data"]
        assert entry["needs"] == INSTALLED[shape.kind]
        assert (entry["recipe"] is None) == (shape.kind != "dataset")
        assert entry["changes"] == [{"version": "1.1.0", "text": "Note 1.1.0."}]
        assert released.raw.asked == []
        released.raw.get = get  # type: ignore[method-assign]


def test_a_copy_kept_without_a_manifest_does_not_know_the_needs(
    released: Community,  # noqa: F811
    shape: Shape,  # noqa: F811
) -> None:
    """A plugin installed before the manifest was kept: still no request, and nothing is made up."""
    assert _vth("install", shape.id)[0] == 0
    for name in ("src", "pyproject.toml"):
        path = _kept(shape.kind, shape.id, "1.1.0", name)
        shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
    released.raw.asked.clear()
    entry = _vth("entry", shape.id)[1]["data"]
    assert entry["needs"] == (NOTHING if shape.kind == "profile" else None)
    assert entry["recipe"] is None
    assert entry["readme"]["from"] == "installed" and released.raw.asked == []


def test_the_copy_of_another_version_does_not_say_what_the_asked_one_needs(
    released: Community,  # noqa: F811
    shape: Shape,  # noqa: F811
) -> None:
    assert _vth("install", shape.id)[0] == 0
    released.publish((shape, _rows(released, "1.1.0", "1.1.1")))
    released.source.catalog()
    released.raw.get = _down  # type: ignore[method-assign]
    entry = _vth("entry", shape.id)[1]["data"]
    assert (entry["version"], entry["readme"]["version"]) == ("1.1.1", "1.1.0")
    assert entry["needs"] == (NOTHING if shape.kind == "profile" else None)
    assert entry["recipe"] is None


def _down(*_args: Any, **_kw: Any) -> Any:
    from vector_trading.errors import DataError

    raise DataError("down")


def test_a_link_kept_as_a_manifest_is_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside.json"
    outside.write_text(_page())
    (tmp_path / "kept" / "src").mkdir(parents=True)
    (tmp_path / "kept" / "src" / "vth-plugin.json").symlink_to(outside)
    from vector_trading.services import plugin_readme_store as store

    read = store._from_folder(tmp_path / "kept")
    assert entry_facts.kept_facts("js", read)["needs"] is None
