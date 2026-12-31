"""The plugin catalog parser, the shipped source list and the source seam (Spec 41 section 15)."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

import jsonschema
import pytest

from vector_trading.errors import ConfigError
from vector_trading.extensions import catalog as catalog_module
from vector_trading.extensions import contracts, ids, manifest
from vector_trading.extensions.catalog import (
    CATALOG_SCHEMA,
    CATALOG_SCHEMA_V2,
    CATALOG_SCHEMAS,
    Catalog,
    PluginSource,
    Staged,
    parse_catalog,
    parse_source_list,
    version_key,
)

OFFICIAL = ids.MAINTAINER_OWNER
REPO = Path(__file__).resolve().parents[2]
SPEC = (REPO / "specs" / "41_EXTENSION_INTERFACES.md").read_text(encoding="utf-8")


def plugin_manifest(name: str, version: str) -> str:
    return json.dumps(
        {
            "schema": "vth.plugin.v1",
            "name": name,
            "title": name,
            "version": version,
            "entry": "index.html",
            "host_api": 1,
            "sends": "Nothing.",
        }
    )


def version_row(name: str, version: str, *, yanked: bool = False) -> dict[str, Any]:
    return {"version": version, "folder": f"plugins/{name}/{version}", "yanked": yanked}


def plugin_row(
    name: str = "yahoo-chart", latest: str = "1.1.0", versions: tuple[str, ...] = ("1.0.0", "1.1.0")
) -> dict[str, Any]:
    return {
        "name": name,
        "title": "Yahoo chart",
        "latest": latest,
        "versions": [version_row(name, v) for v in versions],
    }


def index(*plugins: dict[str, Any]) -> dict[str, Any]:
    return {"schema": CATALOG_SCHEMA, "plugins": list(plugins) or [plugin_row()]}


class Repo:
    """The folders of one revision: ``folder -> vth-plugin.json text``."""

    def __init__(self, document: dict[str, Any]) -> None:
        self.folders: dict[str, str] = {}
        for plugin in document.get("plugins", []):
            if not isinstance(plugin, dict):
                continue
            for item in plugin.get("versions", []):
                if isinstance(item, dict) and isinstance(item.get("folder"), str):
                    self.folders[item["folder"]] = plugin_manifest(plugin["name"], item["version"])

    def read(self, folder: str) -> str | None:
        return self.folders.get(folder)


def parse(document: Any, repo: Repo | None = None, *, text: str | None = None) -> Catalog:
    holder = repo or Repo(document if isinstance(document, dict) else {})
    return parse_catalog(
        text if text is not None else json.dumps(document),
        source_id="github",
        revision="a" * 40,
        manifest_of=holder.read,
    )


def refused(document: Any, match: str, repo: Repo | None = None) -> None:
    with pytest.raises(ConfigError, match=rf"catalog: .*{match}"):
        parse(document, repo)


# ----------------------------------------------------------------------------- a good catalog


def test_a_good_catalog_is_read() -> None:
    catalog = parse(index())
    assert (catalog.source_id, catalog.revision) == ("github", "a" * 40)
    (entry,) = catalog.plugins
    assert (entry.name, entry.title, entry.latest) == ("yahoo-chart", "Yahoo chart", "1.1.0")
    assert (entry.kind, entry.folder) == ("js", None)
    assert [(v.version, v.folder, v.commit, v.yanked) for v in entry.versions] == [
        ("1.0.0", "plugins/yahoo-chart/1.0.0", None, False),
        ("1.1.0", "plugins/yahoo-chart/1.1.0", None, False),
    ]
    assert catalog.find("yahoo-chart") is entry


def test_the_one_liner_of_the_card_imports_the_parser() -> None:
    done = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "from vector_trading.extensions.catalog import parse_catalog; print('ok')",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "ok"


def test_an_empty_catalog_and_a_catalog_of_many_plugins_are_read() -> None:
    assert parse({"schema": CATALOG_SCHEMA, "plugins": []}).plugins == ()
    two = index(plugin_row("a", "1.0.0", ("1.0.0",)), plugin_row("b", "2.0.0", ("2.0.0",)))
    assert [p.name for p in parse(two).plugins] == ["a", "b"]


def test_versions_come_back_in_semver_order_whatever_the_file_order() -> None:
    row = plugin_row(latest="1.10.0", versions=("1.10.0", "1.2.0", "1.9.0", "1.10.0-rc.1"))
    row["versions"] = [*row["versions"][:3], version_row("yahoo-chart", "1.10.0-rc.1")]
    catalog = parse(index(row))
    assert [v.version for v in catalog.plugins[0].versions] == [
        "1.2.0",
        "1.9.0",
        "1.10.0-rc.1",
        "1.10.0",
    ]


def test_latest_is_the_highest_release_not_the_highest_prerelease() -> None:
    row = plugin_row(latest="1.0.0", versions=("1.0.0", "2.0.0-rc.1"))
    assert parse(index(row)).plugins[0].latest == "1.0.0"


def test_a_yanked_version_is_kept_and_is_never_latest() -> None:
    row = plugin_row(latest="1.0.0", versions=("1.0.0", "1.1.0"))
    row["versions"][1]["yanked"] = True
    entry = parse(index(row)).plugins[0]
    assert entry.latest == "1.0.0"
    assert entry.version("1.1.0").yanked is True
    assert entry.resolve(None).version == "1.0.0"
    assert entry.resolve("latest").version == "1.0.0"
    assert entry.resolve("1.1.0").yanked is True


def test_a_version_that_was_never_released_does_not_resolve() -> None:
    entry = parse(index()).plugins[0]
    with pytest.raises(ConfigError, match=r"yahoo-chart has no version 9\.9\.9; released versions"):
        entry.resolve("9.9.9")
    with pytest.raises(ConfigError, match="holds no plugin other"):
        parse(index()).find("other")


def test_yanked_may_be_left_out_and_means_not_yanked() -> None:
    row = plugin_row()
    for item in row["versions"]:
        del item["yanked"]
    assert [v.yanked for v in parse(index(row)).plugins[0].versions] == [False, False]


# --------------------------------------------------- what the card says must be refused


def test_a_yanked_latest_is_refused() -> None:
    row = plugin_row(latest="1.1.0")
    row["versions"][1]["yanked"] = True
    refused(index(row), r"latest 1\.1\.0 is yanked")


def test_a_latest_that_is_not_the_highest_is_refused() -> None:
    refused(index(plugin_row(latest="1.0.0")), r"highest release that is not yanked is 1\.1\.0")


def test_a_latest_that_is_not_the_highest_is_refused_even_when_the_higher_one_is_listed_first() -> (
    None
):
    row = plugin_row(latest="1.9.0", versions=("1.10.0", "1.9.0"))
    refused(index(row), r"highest release that is not yanked is 1\.10\.0")


def test_a_missing_folder_is_refused() -> None:
    document = index()
    repo = Repo(document)
    del repo.folders["plugins/yahoo-chart/1.0.0"]
    refused(document, r"the folder plugins/yahoo-chart/1\.0\.0 does not exist", repo)


def test_a_missing_folder_of_a_yanked_version_is_refused_too() -> None:
    row = plugin_row()
    row["versions"][0]["yanked"] = True
    document = index(row)
    repo = Repo(document)
    del repo.folders["plugins/yahoo-chart/1.0.0"]
    refused(document, "does not exist", repo)


def test_a_folder_whose_manifest_names_another_plugin_or_version_is_refused() -> None:
    document = index()
    repo = Repo(document)
    repo.folders["plugins/yahoo-chart/1.1.0"] = plugin_manifest("yahoo-chart", "1.0.0")
    refused(document, r"names yahoo-chart 1\.0\.0, not yahoo-chart 1\.1\.0", repo)
    repo.folders["plugins/yahoo-chart/1.1.0"] = plugin_manifest("other", "1.1.0")
    refused(document, r"names other 1\.1\.0, not yahoo-chart 1\.1\.0", repo)


def test_a_folder_whose_manifest_is_not_valid_is_refused() -> None:
    document = index()
    repo = Repo(document)
    repo.folders["plugins/yahoo-chart/1.1.0"] = "not json"
    refused(document, r"vth-plugin\.json is not valid", repo)


# ------------------------------------------------------------------- every other rule


def test_there_must_be_a_release_to_be_latest() -> None:
    only_pre = plugin_row(latest="1.0.0-rc.1", versions=("1.0.0-rc.1",))
    refused(index(only_pre), "no version is a release")


def test_latest_must_be_listed() -> None:
    refused(index(plugin_row(latest="3.0.0")), r"latest 3\.0\.0 is not one of its versions")


@pytest.mark.parametrize(
    ("edit", "match"),
    [
        (
            lambda d: d.update(schema="vth.plugin.catalog.v9"),
            r"schema vth\.plugin\.catalog\.v9 needs a newer vth; "
            r"this one reads vth\.plugin\.catalog\.v1, v2, v3 and v4\.$",
        ),
        (lambda d: d.pop("schema"), "missing schema"),
        (lambda d: d.pop("plugins"), "missing plugins"),
        (lambda d: d.update(extra=1), "unknown key extra"),
        (lambda d: d.update(plugins={}), "plugins must be a list"),
        (lambda d: d.update(plugins=[plugin_row("a", "1.0.0", ("1.0.0",))] * 2), "repeats a name"),
        (lambda d: d.update(plugins=["x"]), "must be a JSON object"),
        (lambda d: d["plugins"][0].update(name="Yahoo"), "name must be lower-case"),
        (lambda d: d["plugins"][0].update(name="-rf"), "name must be lower-case"),
        (lambda d: d["plugins"][0].update(name="a" * 49), "name must be lower-case"),
        (lambda d: d["plugins"][0].update(title=""), "title must be one line"),
        (lambda d: d["plugins"][0].update(title="two\nlines"), "title must be one line"),
        (lambda d: d["plugins"][0].update(title="x" * 81), "title must be one line"),
        (lambda d: d["plugins"][0].update(extra=1), "unknown key extra"),
        (lambda d: d["plugins"][0].pop("latest"), "missing latest"),
        (lambda d: d["plugins"][0].update(latest="1.1"), "must look like 1.0.0"),
        (lambda d: d["plugins"][0].update(versions=[]), "versions must be a list"),
        (lambda d: d["plugins"][0].update(versions="1.0.0"), "versions must be a list"),
        (
            lambda d: d["plugins"][0]["versions"].append(version_row("yahoo-chart", "1.0.0")),
            "repeats a version",
        ),
        (lambda d: d["plugins"][0]["versions"][0].update(version="1.0"), "must look like 1.0.0"),
        (
            lambda d: d["plugins"][0]["versions"][0].update(version="1.0.0+b1"),
            "must look like 1.0.0",
        ),
        (
            lambda d: d["plugins"][0]["versions"][0].update(folder="plugins/yahoo-chart/1.1.0"),
            "folder must be",
        ),
        (lambda d: d["plugins"][0]["versions"][0].update(folder="../1.0.0"), "folder must be"),
        (
            lambda d: d["plugins"][0]["versions"][0].update(folder="/plugins/yahoo-chart/1.0.0"),
            "folder must be",
        ),
        (
            lambda d: d["plugins"][0]["versions"][0].update(folder="plugins/other/1.0.0"),
            "folder must be",
        ),
        (
            lambda d: d["plugins"][0]["versions"][0].update(yanked="no"),
            "yanked must be true or false",
        ),
        (lambda d: d["plugins"][0]["versions"][0].update(yanked=1), "yanked must be true or false"),
        (lambda d: d["plugins"][0]["versions"][0].update(extra=1), "unknown key extra"),
        (lambda d: d["plugins"][0]["versions"][0].pop("folder"), "missing folder"),
    ],
)
def test_a_catalog_that_breaks_a_rule_is_refused(
    edit: Callable[[dict[str, Any]], Any], match: str
) -> None:
    document = index()
    edit(document)
    refused(document, match, Repo(document))


@pytest.mark.parametrize(
    "text",
    ["", "[]", "null", "not json", '{"schema": "vth.plugin.catalog.v1"', '{"schema": NaN}'],
)
def test_what_is_not_a_catalog_is_refused(text: str) -> None:
    with pytest.raises(ConfigError, match=r"catalog: "):
        parse(None, Repo({}), text=text)


def test_a_repeated_key_is_refused_so_two_readers_cannot_disagree() -> None:
    text = '{"schema": "vth.plugin.catalog.v1", "plugins": [], "plugins": []}'
    with pytest.raises(ConfigError, match=r"repeats the key plugins"):
        parse(None, Repo({}), text=text)


def test_a_catalog_over_one_megabyte_is_refused() -> None:
    text = json.dumps({"schema": CATALOG_SCHEMA, "plugins": [], "pad": "x" * 1_000_000})
    with pytest.raises(ConfigError, match="larger than"):
        parse(None, Repo({}), text=text)


def test_a_source_id_and_a_revision_are_checked() -> None:
    for bad in ("", "Github", "a b", "a/b"):
        with pytest.raises(ConfigError, match="source id"):
            parse_catalog(
                json.dumps(index()),
                source_id=bad,
                revision="a" * 40,
                manifest_of=Repo(index()).read,
            )
    for bad in ("", " ", "a b", "x" * 129):
        with pytest.raises(ConfigError, match="revision"):
            parse_catalog(
                json.dumps(index()),
                source_id="github",
                revision=bad,
                manifest_of=Repo(index()).read,
            )
    opaque = parse_catalog(
        json.dumps(index()),
        source_id="my-service",
        revision="etag:42",
        manifest_of=Repo(index()).read,
    )
    assert opaque.revision == "etag:42"


def test_a_catalog_with_a_js_plugin_needs_the_reader_of_folders() -> None:
    with pytest.raises(TypeError, match="manifest_of"):
        parse_catalog(json.dumps(index()), source_id="github", revision="r")
    parse_catalog(json.dumps(py_index()), source_id="github", revision="r")  # packages need none


def test_a_js_kind_may_be_left_out_or_named_js_and_a_bad_kind_is_refused() -> None:
    row = plugin_row()
    row["kind"] = "js"
    assert parse(index(row)).plugins[0].kind == "js"
    for bad in ("python", "plugin", "Profile", "", None, 3):
        row["kind"] = bad
        refused(index(row), "kind must be one of js, source, execution", Repo(index()))
    row["kind"] = "bot-template"
    refused(index(row), "bot-template is reserved", Repo(index()))


def test_a_js_plugin_has_no_folder_and_a_js_version_has_no_commit() -> (
    None
):  # one catalog, six kinds
    row = plugin_row()
    row["folder"] = "data/x"
    refused(index(row), "unknown key folder")
    row = plugin_row()
    row["versions"][0]["commit"] = "a" * 40
    refused(index(row), "unknown key commit")


def test_the_parser_asks_for_each_folder_once_and_touches_nothing_else() -> None:
    document = index(plugin_row("a", "1.0.0", ("1.0.0",)), plugin_row("b", "1.0.0", ("1.0.0",)))
    repo = Repo(document)
    asked: list[str] = []

    def reader(folder: str) -> str | None:
        asked.append(folder)
        return repo.read(folder)

    parse_catalog(json.dumps(document), source_id="s", revision="r", manifest_of=reader)
    assert asked == ["plugins/a/1.0.0", "plugins/b/1.0.0"]


# --------------------------------------------------------------------- the Python family

C1, C2, C3 = "1" * 40, "2" * 40, "3" * 40


def py_version(version: str, commit: str, *, yanked: bool = False) -> dict[str, Any]:
    return {"version": version, "commit": commit, "yanked": yanked}


def py_row(
    name: str = "vector-trading-exec",
    kind: str = "execution",
    folder: str = "execution/exec",
    latest: str = "0.2.0",
    versions: tuple[dict[str, Any], ...] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "title": "Exec algorithms",
        "kind": kind,
        "folder": folder,
        "latest": latest,
        "versions": list(versions or (py_version("0.1.0", C1), py_version("0.2.0", C2))),
    }


def py_index(*plugins: dict[str, Any]) -> dict[str, Any]:
    return {"schema": CATALOG_SCHEMA, "plugins": list(plugins) or [py_row()]}


def py_parse(document: Any, *, text: str | None = None) -> Catalog:
    return parse_catalog(
        text if text is not None else json.dumps(document),
        source_id="github",
        revision="b" * 40,
    )


def py_refused(document: Any, match: str) -> None:
    with pytest.raises(ConfigError, match=rf"catalog: .*{match}"):
        py_parse(document)


def test_a_python_catalog_is_read_with_no_folder_reader() -> None:
    catalog = py_parse(py_index())
    assert catalog.revision == "b" * 40
    (entry,) = catalog.plugins
    assert (entry.name, entry.kind, entry.folder, entry.latest) == (
        "vector-trading-exec",
        "execution",
        "execution/exec",
        "0.2.0",
    )
    assert [(v.version, v.folder, v.commit) for v in entry.versions] == [
        ("0.1.0", None, C1),
        ("0.2.0", None, C2),
    ]
    assert entry.resolve(None).commit == C2
    assert entry.resolve("0.1.0").commit == C1


def test_every_python_kind_has_its_folder() -> None:
    rows = [
        py_row(
            "vector-trading-connectors",
            "connector",
            "broker/connectors",
            "0.1.0",
            (py_version("0.1.0", C1),),
        ),
        py_row("vth-data-okx", "source", "data/okx", "0.1.0", (py_version("0.1.0", C1),)),
        py_row(
            "vector-trading-exec",
            "execution",
            "execution/exec",
            "0.1.0",
            (py_version("0.1.0", C1),),
        ),
    ]
    assert [e.kind for e in py_parse(py_index(*rows)).plugins] == [
        "connector",
        "source",
        "execution",
    ]


def test_a_python_version_with_both_folder_and_commit_is_refused() -> None:
    row = py_row()
    row["versions"][0]["folder"] = "execution/exec"
    py_refused(py_index(row), "a package version has a commit, not a folder")


def test_a_python_version_with_neither_folder_nor_commit_is_refused() -> None:
    row = py_row()
    del row["versions"][0]["commit"]
    py_refused(py_index(row), "missing commit")


def test_a_python_version_with_only_a_folder_is_refused() -> None:
    row = py_row()
    row["versions"][0] = {"version": "0.1.0", "folder": "execution/exec"}
    py_refused(py_index(row), "a package version has a commit, not a folder")


@pytest.mark.parametrize(
    "commit",
    ["", "abc", "A" * 40, "g" * 40, "1" * 39, "1" * 41, "1" * 40 + "\n", None, 7, "main", "HEAD"],
)
def test_a_python_commit_that_is_not_40_hex_is_refused(commit: Any) -> None:
    row = py_row()
    row["versions"][0]["commit"] = commit
    py_refused(py_index(row), "commit must be 40 lower-case hex characters")


def test_a_python_latest_rule_is_the_one_of_js() -> None:
    yanked = py_row(latest="0.2.0")
    yanked["versions"][1]["yanked"] = True
    py_refused(py_index(yanked), r"latest 0\.2\.0 is yanked")
    py_refused(py_index(py_row(latest="0.1.0")), r"highest release that is not yanked is 0\.2\.0")
    py_refused(py_index(py_row(latest="9.9.9")), "is not one of its versions")
    kept = py_row(latest="0.1.0")
    kept["versions"][1]["yanked"] = True
    assert py_parse(py_index(kept)).plugins[0].latest == "0.1.0"
    assert py_parse(py_index(kept)).plugins[0].version("0.2.0").yanked is True


def test_two_python_versions_cannot_name_one_commit() -> None:
    row = py_row(versions=(py_version("0.1.0", C1), py_version("0.2.0", C1)))
    py_refused(py_index(row), "two versions name the same commit")


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ({"kind": "js"}, "unknown key folder"),  # a plugin has no folder: it is not a package
        ({"kind": "python"}, "kind must be one of"),
        ({"kind": "broker"}, "kind must be one of"),
        ({"kind": "bot-template"}, "bot-template is reserved"),
        ({"folder": "broker/exec"}, r"folder must look like execution/<name> for a execution"),
        ({"folder": "execution/exec/x"}, "folder must look like"),
        ({"folder": "execution/"}, "folder must look like"),
        ({"folder": "../execution/exec"}, "folder must look like"),
        ({"folder": "plugins/exec"}, "folder must look like"),
        ({"folder": 7}, "folder must look like"),
        ({"name": "Vector"}, "name must be lower-case"),
        ({"name": "a_b"}, "name must be lower-case"),
        ({"name": "a--"}, "name must be lower-case"),
        ({"name": "x" * 65}, "name must be lower-case"),
        ({"title": ""}, "title must be one line"),
        ({"extra": 1}, "unknown key extra"),
        ({"latest": "1.0"}, "must look like 1.0.0"),
    ],
)
def test_a_python_plugin_that_breaks_a_rule_is_refused(changes: dict[str, Any], match: str) -> None:
    row = py_row()
    row.update(changes)
    py_refused(py_index(row), match)


def test_a_python_plugin_needs_its_kind_and_its_folder() -> None:
    row = py_row()
    del row["folder"]
    py_refused(py_index(row), "missing folder")
    row = py_row()
    del row["kind"]  # a line with no kind is a JS plugin, and a plugin has no folder
    py_refused(py_index(row), "unknown key folder")


def test_one_catalog_holds_a_plugin_and_a_package_and_each_keeps_its_rules() -> None:
    row, package = plugin_row(), py_row()
    catalog = parse(index(row, package), Repo(index(row)))
    assert [e.kind for e in catalog.plugins] == ["js", "execution"]
    with pytest.raises(ConfigError, match="unknown key folder"):
        parse(index(dict(row, folder="data/x")), Repo(index(row)))
    with pytest.raises(ConfigError, match="a package version has a commit, not a folder"):
        parse(index(dict(package, versions=[version_row("exec", "0.1.0")])), Repo(index(row)))


def test_python_names_are_unique() -> None:
    py_refused(py_index(py_row(), py_row()), "repeats a name")


def test_a_python_catalog_is_checked_for_size_and_json_like_a_js_one() -> None:
    with pytest.raises(ConfigError, match="not valid JSON"):
        py_parse(None, text="{")
    with pytest.raises(ConfigError, match="repeats the key"):
        py_parse(None, text='{"schema": "x", "schema": "y", "plugins": []}')


def test_there_is_no_family_any_more() -> None:
    with pytest.raises(TypeError):
        parse_catalog(json.dumps(py_index()), family="python", source_id="a", revision="r")  # type: ignore[call-arg]
    assert not hasattr(catalog_module, "Family")
    assert not hasattr(parse(index()), "family")


# ------------------------------------------------------------------ the shipped source list

GOOD_SOURCES = [
    {"id": "github", "url": "https://github.com/example/community/", "title": "Community"},
    {"id": "mirror", "url": "https://git.example.test/example/community"},
]


def test_the_source_list_is_read() -> None:
    sources = parse_source_list(json.dumps(GOOD_SOURCES))
    assert [(s.id, s.url, s.title) for s in sources] == [
        ("github", "https://github.com/example/community", "Community"),
        ("mirror", "https://git.example.test/example/community", "mirror"),
    ]


def test_the_shipped_list_is_one_default_source_and_it_has_no_kind() -> None:
    text = (REPO / "vector_trading" / "data" / "plugin_sources.default.json").read_text("utf-8")
    sources = parse_source_list(text)
    assert [(s.id, s.url, s.title) for s in sources] == [
        ("github", "https://github.com/EquitySI/vth-community", "EquitySI community")
    ]
    assert "kind" not in text and "vth-plugins" not in text
    assert len(sources) == 1


@pytest.mark.parametrize(
    ("edit", "match"),
    [
        (lambda d: d.clear(), "list of 1 to"),
        (lambda d: d.append(dict(d[0])), "repeats an id"),
        (lambda d: d[0].update(kind="js"), "unknown key kind"),
        (lambda d: d[0].update(id="Git Hub"), "id must match"),
        (lambda d: d[0].update(extra=1), "unknown key extra"),
        (lambda d: d[0].pop("url"), "missing url"),
        (lambda d: d[0].update(url="http://github.com/a/b"), "url must look like https"),
        (lambda d: d[0].update(url="ssh://git@github.com/a/b"), "url must look like https"),
        (lambda d: d[0].update(url="https://user:pw@github.com/a/b"), "url must look like https"),
        (lambda d: d[0].update(url="https://github.com/a/b?x=1"), "url must look like https"),
        (lambda d: d[0].update(url="https://github.com/a/b#x"), "url must look like https"),
        (lambda d: d[0].update(url="https://github.com/a/../b"), "url must look like https"),
        (lambda d: d[0].update(url="https://github.com"), "url must look like https"),
        (lambda d: d[0].update(url="https://github.com/a b"), "url must look like https"),
        (lambda d: d[0].update(title=""), "title must be one line"),
        (lambda d: d.__setitem__(0, "x"), "must be a JSON object"),
    ],
)
def test_a_source_list_that_breaks_a_rule_is_refused(
    edit: Callable[[Any], Any], match: str
) -> None:
    sources = json.loads(json.dumps(GOOD_SOURCES))
    edit(sources)
    with pytest.raises(ConfigError, match=rf"plugin_sources\.default\.json.*{match}"):
        parse_source_list(json.dumps(sources))


@pytest.mark.parametrize("text", ["", "{}", "null", "not json", '[{"id": "a", "id": "b"}]'])
def test_what_is_not_a_source_list_is_refused(text: str) -> None:
    with pytest.raises(ConfigError, match=r"plugin_sources\.default\.json"):
        parse_source_list(text)


def test_the_module_has_no_way_to_add_a_source() -> None:
    names = {n for n in dir(catalog_module) if not n.startswith("_")}
    assert not {
        n for n in names if "add_source" in n or "register_source" in n or "user_source" in n
    }
    text = Path(contracts.__file__).read_text(encoding="utf-8")
    assert "plugin_sources" in text and "entry_points" not in text and "environ" not in text


# ------------------------------------------------------------------------- the version order


@pytest.mark.parametrize(
    ("lower", "higher"),
    [
        ("1.0.0", "1.0.1"),
        ("1.9.0", "1.10.0"),
        ("1.99.99", "2.0.0"),
        ("1.0.0-rc.1", "1.0.0"),
        ("1.0.0-alpha", "1.0.0-beta"),
        ("1.0.0-rc.2", "1.0.0-rc.10"),
        ("1.0.0-1", "1.0.0-alpha"),
        ("1.0.0-alpha", "1.0.0-alpha.1"),
    ],
)
def test_versions_sort_by_semver_precedence(lower: str, higher: str) -> None:
    assert version_key(lower) < version_key(higher)
    assert not version_key(higher) < version_key(lower)


def test_a_text_that_is_not_a_version_has_no_key() -> None:
    with pytest.raises(ConfigError, match="is not a version"):
        version_key("1.0")


# ------------------------------------------------------- the JSON Schema and the parser agree


def schema_validator() -> jsonschema.Draft202012Validator:
    schema = manifest.load_plugin_schema()
    return jsonschema.Draft202012Validator({"$ref": "#/$defs/catalog", "$defs": schema["$defs"]})


def test_the_schema_accepts_what_the_parser_accepts_and_the_structure_it_refuses() -> None:
    validator = schema_validator()
    for document in (
        index(),
        index(plugin_row("a", "1.0.0", ("1.0.0",))),
        {**index(), "plugins": []},
    ):
        assert validator.is_valid(document)
        parse(document)
    for document in (py_index(), py_index(py_row(), py_row("vth-data-okx", "source", "data/okx"))):
        assert validator.is_valid(document)
        py_parse(document)
    broken = [
        {**index(), "schema": "x"},
        {"plugins": []},
        {**index(), "extra": 1},
    ]
    bad_row = plugin_row()
    bad_row["versions"][0]["folder"] = "../x"
    broken.append(index(bad_row))
    bad_version = plugin_row()
    bad_version["versions"][0]["version"] = "1.0"
    broken.append(index(bad_version))
    no_versions = plugin_row()
    no_versions["versions"] = []
    broken.append(index(no_versions))
    for document in broken:
        assert not validator.is_valid(document), document
        with pytest.raises(ConfigError):
            parse(document, Repo(index()))


def python_breaks() -> list[dict[str, Any]]:
    both = py_row()
    both["versions"][0]["folder"] = "execution/exec"
    neither = py_row()
    del neither["versions"][0]["commit"]
    short = py_row()
    short["versions"][0]["commit"] = "1" * 39
    upper = py_row()
    upper["versions"][0]["commit"] = "A" * 40
    wrong_folder = py_row()
    wrong_folder["folder"] = "execution/exec/x"
    no_folder = py_row()
    del no_folder["folder"]
    js_kind = py_row()
    js_kind["kind"] = "js"
    return [
        py_index(row) for row in (both, neither, short, upper, wrong_folder, no_folder, js_kind)
    ]


def test_the_schema_and_the_parser_refuse_the_same_python_catalogs() -> None:
    validator = schema_validator()
    for document in python_breaks():
        assert not validator.is_valid(document), document
        with pytest.raises(ConfigError):
            py_parse(document)


# ----------------------------------------------------------------------------- the seam


class FakeSource:
    id = "fake"
    url = "https://example.test/owner/plugins"
    hosts = ("example.test",)
    sends = "Nothing."

    def catalog(self) -> Catalog:
        document = index()
        return parse_catalog(
            json.dumps(document),
            source_id=self.id,
            revision="r1",
            manifest_of=Repo(document).read,
        )

    def stage(self, name: str, version: str, revision: str, into: Path) -> Staged:
        (into / "vth-plugin.json").write_text(plugin_manifest(name, version))
        return Staged(into, revision)


def test_a_source_needs_only_the_protocol(tmp_path: Path) -> None:
    source: PluginSource = FakeSource()
    assert isinstance(source, PluginSource)
    version = source.catalog().find("yahoo-chart").resolve(None)
    staged = source.stage("yahoo-chart", version.version, "r1", tmp_path)
    assert staged == Staged(tmp_path, "r1")
    assert (
        manifest.parse_js_manifest((staged.path / "vth-plugin.json").read_text()).version == "1.1.0"
    )
    assert not isinstance(object(), PluginSource)
    assert source.url == "https://example.test/owner/plugins"


def test_the_modules_read_no_disk_and_open_no_network() -> None:
    from vector_trading.extensions import entry as entry_module

    for module in (catalog_module, entry_module):
        source = Path(module.__file__ or "").read_text(encoding="utf-8")
        for word in ("open(", "socket", "urllib", "httpx", "subprocess", "read_text", "os.environ"):
            assert word not in source, (module.__name__, word)


# ------------------------------------------------------------------- owners (PLG-16)


def js_owned_row(owner: str = "kimnt93", name: str = "yahoo", **extra: Any) -> dict[str, Any]:
    row = plugin_row(name, "1.0.0", ("1.0.0",))
    row["owner"] = owner
    row["versions"] = [
        {"version": "1.0.0", "folder": f"plugins/{owner}/{name}/1.0.0", "yanked": False}
    ]
    return {**row, **extra}


def owned_parse(*rows: dict[str, Any]) -> Catalog:
    folders = {
        v["folder"]: plugin_manifest(row["name"], v["version"])
        for row in rows
        for v in row["versions"]
    }
    return parse_catalog(
        json.dumps(index(*rows)),
        source_id="github",
        revision="a" * 40,
        manifest_of=folders.get,
    )


def test_a_js_entry_with_an_owner_has_the_owner_folder_and_an_id() -> None:
    (entry,) = owned_parse(js_owned_row(id="kimnt93/yahoo")).plugins
    assert (entry.owner, entry.name, entry.slug, entry.id) == (
        "kimnt93",
        "yahoo",
        "yahoo",
        "kimnt93/yahoo",
    )
    assert entry.display == "kimnt93/yahoo"
    assert entry.versions[0].folder == "plugins/kimnt93/yahoo/1.0.0"


def test_a_js_entry_without_an_owner_is_official_owner_with_the_old_rules() -> None:
    (entry,) = parse(index()).plugins
    assert (entry.owner, entry.id) == (OFFICIAL, f"{OFFICIAL}/yahoo-chart")
    moved = {
        **plugin_row(),
        "versions": [{"version": "1.1.0", "folder": f"plugins/{OFFICIAL}/yahoo-chart/1.1.0"}],
    }
    refused(index(moved), "folder must be plugins/yahoo-chart/1.1.0")


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"owner": "js"}, "reserved"),
        ({"owner": "A_b"}, "owner 'A_b'"),
        ({"owner": "a--b"}, "owner 'a--b'"),
        ({"owner": "a" * 40}, "owner"),
        ({"id": "kimnt93/other"}, "id must be kimnt93/yahoo"),
        ({"owner": "other"}, "folder must be plugins/other/yahoo/1.0.0"),
        ({"name": "Yahoo"}, "name must be lower-case"),
    ],
)
def test_a_bad_js_owner_name_or_id_is_refused(change: dict[str, Any], match: str) -> None:
    with pytest.raises(ConfigError, match=rf"catalog: .*{match}"):
        owned_parse({**js_owned_row(), **change})


def test_official_owner_is_a_valid_owner_of_a_catalog_line() -> None:
    (entry,) = owned_parse(js_owned_row(OFFICIAL, "yahoo-chart")).plugins
    assert entry.id == f"{OFFICIAL}/yahoo-chart"
    assert entry.versions[0].folder == f"plugins/{OFFICIAL}/yahoo-chart/1.0.0"


def test_find_takes_the_id_and_refuses_a_bare_name_of_two_owners() -> None:
    catalog = owned_parse(js_owned_row(OFFICIAL, "ppo"), js_owned_row("kimnt93", "ppo"))
    with pytest.raises(ConfigError, match="ppo is the name of 2 plugins"):
        catalog.find("ppo")
    assert catalog.find(f"{OFFICIAL}/ppo").owner == OFFICIAL
    assert catalog.find("kimnt93/ppo").owner == "kimnt93"
    for missing in ("other/ppo", "../ppo", "kimnt93"):
        with pytest.raises(ConfigError, match="holds no plugin"):
            catalog.find(missing)


def test_the_same_name_under_two_owners_is_two_plugins_and_the_same_id_is_one() -> None:
    assert len(owned_parse(js_owned_row("a", "x"), js_owned_row("b", "x")).plugins) == 2
    with pytest.raises(ConfigError, match="repeats a name"):
        owned_parse(js_owned_row("a", "x"), js_owned_row("a", "x"))


def py_owned_row(owner: str = "kimnt93", slug: str = "ppo", **extra: Any) -> dict[str, Any]:
    name = f"{owner}.{slug}"
    row = py_row(name, "execution", f"execution/{name}", "0.1.0", (py_version("0.1.0", C1),))
    return {**row, "owner": owner, "slug": slug, **extra}


def test_a_namespaced_python_entry_is_read() -> None:
    (entry,) = py_parse(py_index(py_owned_row(id="kimnt93.ppo"))).plugins
    assert (entry.owner, entry.slug, entry.name, entry.id) == (
        "kimnt93",
        "ppo",
        "kimnt93.ppo",
        "kimnt93.ppo",
    )
    assert (entry.display, entry.folder) == ("kimnt93/ppo", "execution/kimnt93.ppo")


def test_find_takes_the_three_spellings_of_a_python_package() -> None:
    catalog = py_parse(py_index(py_owned_row(), py_row()))
    for spelling in ("kimnt93.ppo", "kimnt93/ppo"):
        assert catalog.find(spelling).name == "kimnt93.ppo"
    assert catalog.find("vector-trading-exec").id == f"{OFFICIAL}.exec"


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"slug": "1x"}, "slug '1x'"),
        ({"slug": "A"}, "slug 'A'"),
        ({"owner": "js"}, "reserved"),
        ({"owner": "-a"}, "owner '-a'"),
        ({"name": "kimnt93-ppo"}, "name must be the id kimnt93.ppo"),
        ({"folder": "execution/ppo"}, "folder must be execution/kimnt93.ppo"),
        ({"folder": "data/kimnt93.ppo"}, "folder must be execution/kimnt93.ppo"),
        ({"id": "kimnt93.other"}, "id must be kimnt93.ppo"),
    ],
)
def test_a_bad_namespaced_python_entry_is_refused(change: dict[str, Any], match: str) -> None:
    py_refused(py_index({**py_owned_row(), **change}), match)


def test_an_owner_without_a_slug_or_a_slug_without_an_owner_is_refused() -> None:
    row = py_owned_row()
    del row["slug"]
    py_refused(py_index(row), "owner and slug come together")
    row = py_owned_row()
    del row["owner"]
    py_refused(py_index(row), "owner and slug come together")


def test_a_dotted_name_needs_an_owner() -> None:
    row = py_owned_row()
    del row["owner"], row["slug"]
    py_refused(py_index(row), "name must be lower-case")


def test_two_python_names_that_pip_reads_as_one_are_refused() -> None:
    first = py_owned_row("my-user", "ppo")
    second = py_owned_row("my", "user-ppo")
    second["versions"] = [py_version("0.1.0", C2)]
    py_refused(py_index(first, second), "my-user.ppo and my.user-ppo collide")


def test_the_seven_legacy_packages_keep_their_names_with_owner_official_owner() -> None:
    from vector_trading.extensions.ids import LEGACY

    rows = []
    for package in LEGACY.values():
        row = py_row(
            package.name, package.kind, package.folder, "0.1.0", (py_version("0.1.0", C1),)
        )
        rows.append({**row, "owner": OFFICIAL, "slug": package.slug})
    catalog = py_parse(py_index(*rows))
    assert [(e.owner, e.id) for e in catalog.plugins] == [
        (OFFICIAL, f"{OFFICIAL}.{p.slug}") for p in LEGACY.values()
    ]
    bare = py_parse(py_index(py_row()))  # no owner: the merged catalogs stay valid
    assert (bare.plugins[0].owner, bare.plugins[0].slug) == (OFFICIAL, "exec")
    py_refused(py_index({**rows[1], "slug": "other"}), "is a legacy package")


def test_an_official_owner_package_that_is_not_legacy_takes_the_id_as_its_name() -> None:
    (entry,) = py_parse(py_index(py_owned_row(OFFICIAL, "newone"))).plugins
    assert entry.id == f"{OFFICIAL}.newone"


def test_revision_and_generated_at_are_optional_and_checked() -> None:
    plain = parse(index())
    assert (plain.serial, plain.generated_at) == (None, None)
    stamped = {**index(), "revision": 42, "generated_at": "2026-12-14T09:30:00Z"}
    catalog = parse(stamped)
    assert (catalog.serial, catalog.generated_at, catalog.revision) == (
        42,
        "2026-12-14T09:30:00Z",
        "a" * 40,
    )
    for bad_revision in (0, -1, "42", 1.5, True, None):
        refused({**index(), "revision": bad_revision}, "revision must be an integer")
    for bad_time in (
        "2026-12-14",
        "2026-12-14T09:30:00+00:00",
        "2026-12-14T09:30:00",
        "2026-13-14T09:30:00Z",
        20261214,
    ):
        refused({**index(), "generated_at": bad_time}, "generated_at must be a UTC time")


def test_the_catalog_path_is_the_one_root_file() -> None:
    from vector_trading.extensions.contracts import CATALOG_PATH

    assert CATALOG_PATH == "index.json"
    assert f"`{CATALOG_PATH}` at the repository root" in SPEC


# ------------------------------------------------- kinds, tier, built-in profiles, entry fields

SHA = "a" * 64


def image(base: str, name: str, size: int = 1000, alt: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"path": f"{base}/assets/{name}", "sha256": SHA, "bytes": size}
    if alt is not None:
        out["alt"] = alt
    return out


def with_listing(row: dict[str, Any], base: str, **change: Any) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "summary": "Explore DNSE datasets with a candle chart.",
        "tags": ["dnse", "vietnam"],
        "license": "MIT",
        "support_url": "https://github.com/EquitySI/vth-community/issues",
        "cover": image(base, "cover.webp"),
        "screenshots": [
            image(base, "shot-1.webp", 2000, "Candle chart of VN30F1M with volume"),
            image(base, "shot-2.webp", 3000, "Dataset list with last bar and feed"),
        ],
    }
    fields.update(change)
    return {**row, **fields}


def copy_row(
    kind: str, owner: str = "kimnt93", name: str = "thing", **extra: Any
) -> dict[str, Any]:
    top = {"js": "plugins", "profile": "profiles", "dataset": "datasets"}[kind]
    row: dict[str, Any] = {
        "owner": owner,
        "name": name,
        "title": "A thing",
        "kind": kind,
        "latest": "1.0.0",
        "versions": [{"version": "1.0.0", "folder": f"{top}/{owner}/{name}/1.0.0"}],
    }
    row.update(extra)
    return row


def built_in_row(name: str = "binance-spot", market: str = "binance_spot") -> dict[str, Any]:
    row = copy_row("profile", OFFICIAL, name)
    row["versions"] = [{"version": "1.0.0", "built_in": market}]
    return row


def kinds_parse(*rows: dict[str, Any]) -> Catalog:
    document = index(*rows)
    repo = Repo({"plugins": [r for r in rows if r.get("kind", "js") == "js"]})
    for row in rows:
        if row.get("kind", "js") == "js":
            for item in row["versions"]:
                if "folder" in item:
                    repo.folders[item["folder"]] = plugin_manifest(row["name"], item["version"])
    return parse(document, repo)


def kinds_refused(row: dict[str, Any], match: str) -> None:
    with pytest.raises(ConfigError, match=rf"catalog: .*{match}"):
        kinds_parse(row)


def test_the_catalog_kinds_are_those_of_the_plan_and_one_is_reserved() -> None:
    assert contracts.CATALOG_KINDS == (
        "js",
        "source",
        "execution",
        "connector",
        "profile",
        "dataset",
        "harness",
        "execution-profile",
    )
    assert contracts.CATALOG_KINDS[:6] == contracts.V1_KINDS
    assert contracts.RESERVED_KINDS == ("bot-template",)
    assert contracts.COPY_KINDS == ("js", "profile", "dataset", "execution-profile")
    assert contracts.KINDS == (
        "source",
        "execution",
        "connector",
    )  # the package kinds are unchanged
    assert contracts.CATALOG_KIND_FOLDER == {
        "js": "plugins",
        "profile": "profiles",
        "dataset": "datasets",
        "source": "data",
        "execution": "execution",
        "connector": "broker",
    }
    assert list(contracts.CATALOG_KIND_LABELS.values()) == [
        "Page", "Dataset", "Execution algorithm", "Connector", "Market profile", "Dataset",
        "Chat harness", "Execution profile",
    ]  # fmt: skip  # each v1 kind shows the label of its plugin kind


def test_a_profile_and_a_dataset_entry_are_read() -> None:
    catalog = kinds_parse(copy_row("profile"), copy_row("dataset", name="vn30-1d", owner=OFFICIAL))
    profile, dataset = catalog.plugins
    assert (profile.kind, profile.id, profile.display, profile.label) == (
        "profile", "kimnt93/thing", "kimnt93/thing", "Market profile",
    )  # fmt: skip
    assert profile.versions[0].folder == "profiles/kimnt93/thing/1.0.0"
    assert (dataset.id, dataset.label, dataset.tier) == (
        f"{OFFICIAL}/vn30-1d",
        "Dataset",
        "official",
    )
    assert catalog.find("kimnt93/thing") is profile
    assert (
        catalog.find("vn30-1d") is dataset
    )  # a bare name of a copy kind is owned by the official owner


def test_a_profile_or_dataset_needs_its_owner_and_its_kind_folder() -> None:
    for kind in ("profile", "dataset"):
        row = copy_row(kind)
        del row["owner"]
        kinds_refused(row, f"a {kind} entry needs an owner")
        row = copy_row(kind)
        row["versions"][0]["folder"] = "plugins/kimnt93/thing/1.0.0"
        kinds_refused(row, "folder must be")


def test_a_package_and_a_copy_kind_cannot_share_a_display_id() -> None:
    package = {**py_owned_row("kimnt93", "thing"), "versions": [py_version("0.1.0", C1)]}
    document = index(copy_row("profile"), package)
    with pytest.raises(ConfigError, match=r"catalog: .*plugins repeats a name"):
        parse(document)


def test_the_tier_is_derived_from_the_owner() -> None:
    cases = {OFFICIAL: "official", "kimnt93": "community"}
    for owner, tier in cases.items():
        (entry,) = kinds_parse(copy_row("profile", owner)).plugins
        assert entry.tier == tier
    (bare,) = parse(index()).plugins  # no owner: the official owner
    assert bare.tier == "official"
    (package,) = py_parse(py_index(py_owned_row("kimnt93", "ppo"))).plugins
    assert package.tier == "community"
    legacy = py_parse(py_index(py_row())).plugins[0]
    assert legacy.tier == "official"


@pytest.mark.parametrize(
    ("owner", "tier", "ok"),
    [
        (OFFICIAL, "official", True),
        (OFFICIAL, "community", False),
        ("kimnt93", "community", True),
        ("kimnt93", "official", False),
        (OFFICIAL, "Official", False),
        ("kimnt93", "", False),
        ("kimnt93", None, False),
        ("kimnt93", True, False),
    ],
)
def test_a_tier_that_disagrees_with_the_owner_fails(owner: str, tier: Any, ok: bool) -> None:
    for row in (
        copy_row("js", owner, "thing", tier=tier),
        copy_row("profile", owner, "thing", tier=tier),
        copy_row("dataset", owner, "thing", tier=tier),
    ):
        if ok:
            assert kinds_parse(row).plugins[0].tier == tier
        else:
            kinds_refused(
                row,
                f"tier must be {'official' if owner == OFFICIAL else 'community'} for owner {owner}",
            )
    package = py_owned_row(owner, "thing", tier=tier)
    package["versions"] = [py_version("0.1.0", C1)]
    if ok:
        assert py_parse(py_index(package)).plugins[0].tier == tier
    else:
        py_refused(py_index(package), "tier must be")


def test_a_legacy_line_with_a_tier_of_official_owner_is_checked_too() -> None:
    row = plugin_row()
    assert parse(index({**row, "tier": "official"})).plugins[0].tier == "official"
    refused(index({**row, "tier": "community"}), f"tier must be official for owner {OFFICIAL}")


def test_a_built_in_profile_has_a_market_id_and_no_folder() -> None:
    (entry,) = kinds_parse(built_in_row()).plugins
    assert entry.built_in
    assert [(v.version, v.folder, v.commit, v.built_in) for v in entry.versions] == [
        ("1.0.0", None, None, "binance_spot")
    ]
    assert entry.resolve(None).built_in == "binance_spot"
    assert not kinds_parse(copy_row("profile")).plugins[0].built_in


def test_a_built_in_profile_line_with_a_folder_fails() -> None:
    row = built_in_row()
    row["versions"][0]["folder"] = f"profiles/{OFFICIAL}/binance-spot/1.0.0"
    kinds_refused(row, "a built-in profile version has a built_in locator and no folder")


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (
            lambda r: r["versions"][0].update(built_in="Binance Spot"),
            "built_in must be a market id",
        ),
        (lambda r: r["versions"][0].update(built_in=""), "built_in must be a market id"),
        (lambda r: r["versions"][0].update(built_in=5), "built_in must be a market id"),
        (lambda r: r["versions"][0].update(built_in="../etc"), "built_in must be a market id"),
        (lambda r: r.update(owner="kimnt93"), "only an official"),
        (
            lambda r: r.update(
                latest="1.1.0",
                versions=[
                    *r["versions"],
                    {"version": "1.1.0", "folder": f"profiles/{OFFICIAL}/binance-spot/1.1.0"},
                ],
            ),
            "exactly one version",
        ),
        (
            lambda r: r.update(
                latest="1.1.0",
                versions=[*r["versions"], {"version": "1.1.0", "built_in": "other"}],
            ),
            "exactly one version",
        ),
    ],
)
def test_a_built_in_profile_that_breaks_a_rule_fails(
    change: Callable[[Any], Any], match: str
) -> None:
    row = built_in_row()
    change(row)
    kinds_refused(row, match)


def test_only_a_profile_may_be_built_in_and_a_copied_profile_needs_a_folder() -> None:
    for kind in ("js", "dataset"):
        row = copy_row(kind, OFFICIAL)
        row["versions"] = [{"version": "1.0.0", "built_in": "x"}]
        kinds_refused(row, "unknown key built_in")
    row = copy_row("profile")
    row["versions"] = [{"version": "1.0.0"}]
    kinds_refused(row, "a profile version has a folder or a built_in locator")
    row = copy_row("profile")
    row["versions"][0]["commit"] = "a" * 40
    kinds_refused(row, "unknown key commit")


def test_a_profile_never_takes_a_commit_and_a_package_never_takes_built_in() -> None:
    package = py_row()
    package["versions"][0]["built_in"] = "x"
    py_refused(py_index(package), "unknown key built_in")


def test_a_reserved_kind_is_refused() -> None:
    row = copy_row("profile")
    row["kind"] = "bot-template"
    kinds_refused(row, "bot-template is reserved")


def test_there_is_no_family_key_on_a_line() -> None:
    kinds_refused(copy_row("profile", family="js"), "unknown key family")


def test_the_seven_legacy_packages_and_yahoo_chart_still_parse_in_one_catalog() -> None:
    from vector_trading.extensions.ids import LEGACY

    rows = [
        py_row(p.name, p.kind, p.folder, "0.1.0", (py_version("0.1.0", C1),))
        for p in LEGACY.values()
    ]
    yahoo = plugin_row("yahoo-chart", "1.0.0", ("1.0.0",))
    catalog = parse(index(yahoo, *rows), Repo(index(yahoo)))
    assert len(catalog.plugins) == 8
    assert {e.tier for e in catalog.plugins} == {"official"}
    assert catalog.find("yahoo-chart").versions[0].folder == "plugins/yahoo-chart/1.0.0"
    assert catalog.find("vector-trading-exec").id == f"{OFFICIAL}.exec"
    namespaced = {**copy_row("js", OFFICIAL, "yahoo-chart"), "title": "Yahoo chart"}
    (moved,) = kinds_parse(namespaced).plugins  # the layout of the community repository
    assert (moved.id, moved.tier, moved.versions[0].folder) == (
        f"{OFFICIAL}/yahoo-chart", "official", f"plugins/{OFFICIAL}/yahoo-chart/1.0.0",
    )  # fmt: skip


def test_find_takes_every_spelling_and_does_not_confuse_owners() -> None:
    catalog = kinds_parse(
        copy_row("js", OFFICIAL, "tool"),
        copy_row("js", "kimnt93", "tool"),
        copy_row("profile", OFFICIAL, "p"),
    )
    with pytest.raises(ConfigError, match="tool is the name of 2 plugins"):
        catalog.find("tool")
    assert catalog.find("p").id == f"{OFFICIAL}/p"
    assert catalog.find("kimnt93/tool").owner == "kimnt93"
    assert catalog.find(f"{OFFICIAL}/p").kind == "profile"
    with pytest.raises(ConfigError, match="holds no plugin nope"):
        catalog.find("nope")
    with pytest.raises(ConfigError, match="holds no plugin kimnt93/p"):
        catalog.find("kimnt93/p")


@pytest.mark.parametrize("kind", ["js", "profile", "dataset"])
def test_a_copy_kind_with_entry_fields_gets_a_listing(kind: str) -> None:
    base = (
        f"{ {'js': 'plugins', 'profile': 'profiles', 'dataset': 'datasets'}[kind] }/kimnt93/thing"
    )
    (entry,) = kinds_parse(with_listing(copy_row(kind), base)).plugins
    listing = entry.listing
    assert listing is not None
    assert (listing.summary, listing.license, listing.tags) == (
        "Explore DNSE datasets with a candle chart.", "MIT", ("dnse", "vietnam"),
    )  # fmt: skip
    assert listing.cover.path == f"{base}/assets/cover.webp"
    assert (listing.cover.sha256, listing.cover.bytes, listing.cover.alt) == (SHA, 1000, None)
    assert [(s.bytes, s.alt) for s in listing.screenshots] == [
        (2000, "Candle chart of VN30F1M with volume"),
        (3000, "Dataset list with last bar and feed"),
    ]


def test_a_package_gets_a_listing_under_its_own_folder() -> None:
    row = py_owned_row("kimnt93", "ppo")
    row["versions"] = [py_version("0.1.0", C1)]
    base = "execution/kimnt93.ppo"
    (entry,) = py_parse(py_index(with_listing(row, base))).plugins
    assert entry.listing is not None and entry.listing.cover.path == f"{base}/assets/cover.webp"
    legacy = with_listing(py_row(), "execution/exec")
    assert py_parse(py_index(legacy)).plugins[0].listing is not None
    py_refused(py_index(with_listing(row, "execution/other.ppo")), "cover: path must be")


def test_a_line_without_entry_fields_has_no_listing() -> None:
    assert parse(index()).plugins[0].listing is None
    assert py_parse(py_index()).plugins[0].listing is None


def test_the_entry_fields_come_together() -> None:
    base = "plugins/kimnt93/thing"
    full = with_listing(copy_row("js"), base)
    for key in ("summary", "tags", "license", "support_url", "cover", "screenshots"):
        row = {k: v for k, v in full.items() if k != key}
        kinds_refused(row, f"is missing {key}")
    kinds_refused({**copy_row("js"), "hosts": ["https://api.dnse.com.vn"]}, "need the entry fields")
    kinds_refused({**copy_row("js"), "permissions": ["market.read"]}, "need the entry fields")


@pytest.mark.parametrize(
    ("change", "match"),
    [
        ({"summary": "x" * 141}, "summary must be plain text of 1 to 140"),
        ({"summary": "<img src=x onerror=alert(1)>"}, "no HTML tag"),
        ({"tags": ["Bad Tag"]}, "tags must be 1 to 8"),
        ({"license": "WTFPL"}, "license must be one of"),
        ({"support_url": "http://example.test"}, "support_url must be an https"),
        (
            {"cover": {"path": "https://example.test/c.webp", "sha256": SHA, "bytes": 5}},
            "never a URL",
        ),
        (
            {"cover": {"path": "http://example.test/c.webp", "sha256": SHA, "bytes": 5}},
            "never a URL",
        ),
        (
            {"cover": {"path": "plugins/kimnt93/thing/assets/c.svg", "sha256": SHA, "bytes": 5}},
            "an SVG",
        ),
        (
            {"cover": {"path": "plugins/kimnt93/thing/assets/c.gif", "sha256": SHA, "bytes": 5}},
            "never a URL",
        ),
        (
            {"cover": {"path": "plugins/kimnt93/other/assets/c.webp", "sha256": SHA, "bytes": 5}},
            "never a URL",
        ),
        (
            {
                "cover": {
                    "path": "plugins/kimnt93/thing/assets/../c.webp",
                    "sha256": SHA,
                    "bytes": 5,
                }
            },
            "never a URL",
        ),
        (
            {
                "cover": {
                    "path": "plugins/kimnt93/thing/assets/c.webp",
                    "sha256": "A" * 64,
                    "bytes": 5,
                }
            },
            "sha256 must be",
        ),
        (
            {
                "cover": {
                    "path": "plugins/kimnt93/thing/assets/c.webp",
                    "sha256": "a" * 63,
                    "bytes": 5,
                }
            },
            "sha256 must be",
        ),
        (
            {
                "cover": {
                    "path": "plugins/kimnt93/thing/assets/c.webp",
                    "sha256": SHA,
                    "bytes": 301_000,
                }
            },
            "bytes must be an integer from 1 to 300000",
        ),
        (
            {"cover": {"path": "plugins/kimnt93/thing/assets/c.webp", "sha256": SHA, "bytes": 0}},
            "bytes must be",
        ),
        (
            {
                "cover": {
                    "path": "plugins/kimnt93/thing/assets/c.webp",
                    "sha256": SHA,
                    "bytes": True,
                }
            },
            "bytes must be",
        ),
        (
            {"cover": {"path": "plugins/kimnt93/thing/assets/c.webp", "sha256": SHA}},
            "cover must be an object with exactly",
        ),
        ({"screenshots": []}, "screenshots must be a list of 2 to 6"),
        (
            {"screenshots": [image("plugins/kimnt93/thing", "s.webp", 1, "A screenshot alt")]},
            "2 to 6",
        ),
        ({"hosts": ["http://example.test"]}, "hosts must be a list"),
        ({"permissions": ["MARKET"]}, "permissions must be a list"),
    ],
)
def test_a_catalog_line_whose_entry_fields_break_a_rule_fails(
    change: dict[str, Any], match: str
) -> None:
    kinds_refused(with_listing(copy_row("js"), "plugins/kimnt93/thing", **change), match)


def test_a_screenshot_bigger_than_400_kb_or_without_alt_fails() -> None:
    base = "plugins/kimnt93/thing"
    shots = [
        image(base, "s1.webp", 400_000, "A screenshot of the plugin"),
        image(base, "s2.webp", 400_001, "A screenshot two"),
    ]
    kinds_refused(
        with_listing(copy_row("js"), base, screenshots=shots),
        r"screenshots\[1\]: bytes must be an integer from 1 to 400000",
    )
    shots = [image(base, "s1.webp", 10, "A screenshot of the plugin"), image(base, "s2.webp", 10)]
    kinds_refused(
        with_listing(copy_row("js"), base, screenshots=shots), "exactly alt, bytes, path, sha256"
    )
    shots = [
        image(base, "s1.webp", 10, "A screenshot of the plugin"),
        image(base, "s2.webp", 10, "short"),
    ]
    kinds_refused(
        with_listing(copy_row("js"), base, screenshots=shots), "alt must be plain text of 10"
    )


def test_the_images_of_a_line_repeat_no_file_and_stay_under_three_megabytes() -> None:
    base = "plugins/kimnt93/thing"
    same = [
        image(base, "cover.webp", 10, "A screenshot of the plugin"),
        image(base, "s2.webp", 10, "A screenshot two"),
    ]
    kinds_refused(with_listing(copy_row("js"), base, screenshots=same), "repeat a file")
    assert contracts.ENTRY_IMAGES_MAX_BYTES >= 300_000 + 6 * 400_000  # the caps cannot reach it
    six = [image(base, f"s{n}.webp", 400_000, "A screenshot of the plugin") for n in range(6)]
    (entry,) = kinds_parse(
        with_listing(
            copy_row("js"), base, cover=image(base, "cover.webp", 300_000), screenshots=six
        )
    ).plugins
    assert entry.listing is not None and len(entry.listing.screenshots) == 6


def test_hosts_and_permissions_are_copied_for_the_listing() -> None:
    base = "plugins/kimnt93/thing"
    row = with_listing(
        copy_row("js"), base, hosts=["https://api.dnse.com.vn"], permissions=["market.read"]
    )
    (entry,) = kinds_parse(row).plugins
    assert entry.listing is not None
    assert (entry.listing.hosts, entry.listing.permissions) == (
        ("https://api.dnse.com.vn",), ("market.read",),
    )  # fmt: skip


def test_a_js_listing_may_name_wss_origins_and_the_schema_agrees() -> None:
    base = "plugins/kimnt93/thing"
    origins = ["https://api.dnse.com.vn", "wss://stream.binance.com:9443"]
    row = with_listing(copy_row("js"), base, hosts=origins, permissions=["market.read"])
    (entry,) = kinds_parse(row).plugins
    assert entry.listing is not None and entry.listing.hosts == tuple(origins)
    assert schema_validator().is_valid(index(row))
    kinds_refused(with_listing(copy_row("js"), base, hosts=["ws://a.example"]), "hosts must be")
    dataset = with_listing(
        copy_row("dataset"), "datasets/kimnt93/thing", hosts=["wss://stream.binance.com:9443"]
    )
    kinds_refused(dataset, "hosts must be")
    package = with_listing(py_owned_row(), "execution/kimnt93.ppo", hosts=["wss://a.example"])
    package["versions"] = [py_version("0.1.0", C1)]
    py_refused(py_index(package), "hosts must be")


def test_a_catalog_with_many_full_entries_stays_under_the_one_megabyte_cap() -> None:
    row = with_listing(copy_row("profile"), "profiles/kimnt93/thing")
    one = len(json.dumps(row))
    assert one * contracts_max_plugins() < 1_000_000


def contracts_max_plugins() -> int:
    return 200


def test_the_catalog_line_has_no_install_command_field() -> None:
    kinds_refused({**copy_row("js"), "install": "vth plugins install x"}, "unknown key install")
    kinds_refused({**copy_row("js"), "command": "x"}, "unknown key command")


# ------------------------------------------------------------------------- wheels and owners


def test_a_wheels_list_of_a_version_1_line_is_read_as_nothing() -> None:
    """No package installs from a prebuilt wheel: a v1 line that still lists some parses, and
    the entry keeps no trace of them."""
    row = py_owned_row("kimnt93", "ppo")
    row["versions"] = [py_version("0.1.0", C1)]
    row["wheels"] = [{"file": "wheels/kimnt93.ppo/0.1.0/x.whl", "platform": "any"}]
    (entry,) = py_parse(py_index(row)).plugins
    assert not hasattr(entry, "wheels")
    assert entry.versions[0].commit == C1
    kinds_refused({**copy_row("js"), "wheels": []}, "unknown key wheels")


def test_vth_is_reserved_for_everyone_and_the_official_owner_is_for_the_maintainers() -> None:
    assert ids.MAINTAINER_OWNER == "equitysi"
    assert "vth" in ids.RESERVED_OWNERS and ids.MAINTAINER_OWNER in ids.RESERVED_OWNERS
    kinds_refused(copy_row("profile", "vth"), "owner 'vth' is reserved")
    kinds_refused(copy_row("js", "vth"), "owner 'vth' is reserved")
    py_refused(py_index(py_owned_row("vth", "newone")), "owner 'vth' is reserved")
    with pytest.raises(ConfigError, match="reserved"):
        ids.check_owner("vth", maintainer=True)
    with pytest.raises(ConfigError, match="for the maintainers"):
        ids.check_owner(ids.MAINTAINER_OWNER)
    assert ids.check_owner(ids.MAINTAINER_OWNER, maintainer=True) == ids.MAINTAINER_OWNER


def test_the_files_of_this_card_name_no_literal_official_owner() -> None:
    for name in ("entry.py", "catalog.py"):
        text = (REPO / "vector_trading" / "extensions" / name).read_text("utf-8")
        assert '"equitysi"' not in text and '"vth"' not in text, name


# ------------------------------------------------------------------- Spec 41 stays true


def test_spec_41_states_the_rules_the_parser_enforces() -> None:
    section = SPEC.split("## 15. ", 1)[1]
    for text in (
        CATALOG_SCHEMA,
        "index.json",
        "PluginSource",
        "commit",
        "plugin_sources.default.json",
        "yanked",
        "highest",
        "`latest`",
        "plugins/<owner>/<name>/<version>",
        "owner",
        "slug",
        "revision",
        "generated_at",
        "tier",
        "built_in",
        "profile",
        "dataset",
        "bot-template",
        "vth.entry.v1",
    ):
        assert text in section, text
    assert "There is no `family`" in section


# ------------------------------------------------------------- package pins, installed copies


@pytest.fixture
def no_catalog(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A throwaway HOME (pins and install records) and no catalog source."""
    from vector_trading.services.plugin_sources import registry

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(registry, "sources", lambda: ())
    return home


@pytest.mark.parametrize(
    ("name", "key"),
    [
        ("kimnt93.ppo", "kimnt93.ppo"),
        ("vector-trading-connectors", "equitysi.connectors"),
        ("Some_Package", "some-package"),
    ],
)
def test_a_package_pin_is_read_by_the_id_pin_writes(name: str, key: str, no_catalog: Path) -> None:
    from vector_trading.services import plugin_pins
    from vector_trading.services.plugin_sources import views

    assert views._python_pinned(name) is False
    plugin_pins.pin("execution", key, "1.0.0")
    assert views._python_pinned(name) is True
    plugin_pins.unpin(key)
    assert views._python_pinned(name) is False


def _record(**change: Any) -> dict[str, Any]:
    record = {
        "schema": "vt.plugins.dataset.v1", "id": "kimnt93/vn30-1d", "version": "1.0.0",
        "commit": "a" * 40, "source": {"id": "github", "url": "https://github.com/o/c"},
        "dataset_id": "vn30-1d", "pinned": False,
    }  # fmt: skip
    return {**record, **change}


def test_an_installed_copy_is_a_list_item_of_every_field(no_catalog: Path) -> None:
    from vector_trading.services import plugin_list

    item = plugin_list._copy_item("dataset", _record())
    assert item is not None
    assert list(item) == list(contracts.PLUGINS_LIST_ITEM_FIELDS)
    assert item == {
        "name": "kimnt93/vn30-1d", "kind": "dataset", "group": None, "package": None,
        "installed": True, "version": "1.0.0",
        "source": {"kind": "catalog", "id": "github", "url": "https://github.com/o/c"},
        "status": "ok", "error": None, "provides": ["vn30-1d"],
        "latest": None, "update_available": False, "pinned": False, "yanked": False, "included": False,
        "owner": "kimnt93", "slug": "vn30-1d", "display": "kimnt93/vn30-1d", "tier": "community",
        "display_name": "kimnt93/vn30-1d",
    }  # fmt: skip
    profile = plugin_list._copy_item(
        "profile", _record(id="equitysi/vn-stocks", market_id="vn_stocks", pinned=True)
    )
    assert profile is not None
    assert (profile["provides"], profile["pinned"], profile["tier"]) == (
        ["vn_stocks"], True, "official",
    )  # fmt: skip
    assert profile["display_name"] == "vn-stocks"


@pytest.mark.parametrize("item_id", ["", "no-owner", "Kim/x", "a/b/c", 7])
def test_a_record_whose_id_is_not_owner_slash_name_is_no_item(
    item_id: Any, no_catalog: Path
) -> None:
    from vector_trading.services import plugin_list

    assert plugin_list._copy_item("dataset", _record(id=item_id)) is None


def test_a_record_without_a_source_has_a_null_source(no_catalog: Path) -> None:
    from vector_trading.services import plugin_list

    item = plugin_list._copy_item("dataset", {**_record(), "source": "elsewhere"})
    assert item is not None and item["source"] is None


@pytest.mark.parametrize(
    ("latest", "version", "newer"),
    [("1.1.0", "1.0.0", True), ("1.0.0", "1.0.0", False), ("1.0.0", "2.0.0", False),
     ("1.0.0", "not-a-version", False)],
)  # fmt: skip
def test_an_update_needs_a_newer_version(latest: str, version: str, newer: bool) -> None:
    from vector_trading.services import plugin_list

    assert plugin_list._newer(latest, version) is newer


def test_the_list_item_kinds_and_fields_name_the_copies() -> None:
    assert {"profile", "dataset"} <= set(contracts.PLUGINS_LIST_ITEM_KINDS)
    assert contracts.PLUGINS_LIST_ITEM_FIELDS[-2:] == ("tier", "display_name")


# ------------------------------------------------------------------ BACK-51: installed_from


WHEEL_ID = "kimnt93.ppo"
WHEEL_FILE = f"wheels/{WHEEL_ID}/1.0.0/kimnt93_ppo-1.0.0-py3-none-any.whl"
WHEEL_SHA = "d" * 64


def _installed(tmp_path: Path, direct: dict[str, Any] | None) -> Any:
    """A distribution ``kimnt93.ppo`` 1.0.0 on disk with ``direct`` as its ``direct_url.json``."""
    from importlib import metadata

    info = tmp_path / "site" / "kimnt93_ppo-1.0.0.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {WHEEL_ID}\nVersion: 1.0.0\n")
    if direct is not None:
        (info / "direct_url.json").write_text(json.dumps(direct))
    return metadata.PathDistribution(info)


def _wheel_direct(tmp_path: Path) -> dict[str, Any]:
    url = (tmp_path / "stage" / PurePosixPath(WHEEL_FILE).name).as_uri()
    return {"url": url, "archive_info": {"hashes": {"sha256": WHEEL_SHA}}}


def _state_of(dist: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    from vector_trading.services import plugin_manager
    from vector_trading.services.plugin_sources import views

    monkeypatch.setattr(plugin_manager, "_distribution", lambda name: dist)
    return views._python_state(WHEEL_ID)


def test_installed_from_is_the_source_plugins_list_gives(
    tmp_path: Path, no_catalog: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading.services import plugin_check

    kinds = []
    for direct in (
        _wheel_direct(tmp_path),
        {"url": "https://user:secret@example.com/o/r.git",
         "vcs_info": {"vcs": "git", "commit_id": "e" * 40}, "subdirectory": "pkg"},
        {"url": (tmp_path / "src").as_uri(), "dir_info": {"editable": True}},
        {"url": "https://files.example.com/x.whl", "archive_info": {}},
    ):  # fmt: skip
        dist = _installed(tmp_path / direct["url"].rpartition("/")[2], direct)
        *_, installed_from = _state_of(dist, monkeypatch)
        assert installed_from == plugin_check._source(dist)
        assert installed_from is not None and "secret" not in json.dumps(installed_from)
        kinds.append(installed_from["kind"])
    assert kinds == ["other", "git", "folder", "other"]
    dist = _installed(tmp_path / "index", None)
    assert _state_of(dist, monkeypatch) == (True, "1.0.0", None), "no direct_url.json"


@pytest.mark.parametrize(
    "direct",
    [
        {"url": "https://u:p@host.example:8443/o/r.git?token=secret#frag",
         "vcs_info": {"vcs": "git", "commit_id": "e" * 40}},
        {"url": "https://u:p@host.example:8443/o/r.git?token=secret#frag", "archive_info": {}},
    ],
)  # fmt: skip
def test_installed_from_url_holds_scheme_host_and_path_only(
    tmp_path: Path, no_catalog: Path, monkeypatch: pytest.MonkeyPatch, direct: dict[str, Any]
) -> None:
    from vector_trading.services import plugin_check

    dist = _installed(tmp_path, direct)
    *_, installed_from = _state_of(dist, monkeypatch)
    assert installed_from == plugin_check._source(dist)
    assert installed_from is not None
    assert installed_from["url"] == "https://host.example:8443/o/r.git"
    assert "secret" not in json.dumps(installed_from)


def test_a_wheel_with_no_record_line_is_other_and_a_missing_package_is_null(
    tmp_path: Path, no_catalog: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dist = _installed(tmp_path, _wheel_direct(tmp_path))
    *_, installed_from = _state_of(dist, monkeypatch)
    assert installed_from is not None and installed_from["kind"] == "other"
    assert _state_of(None, monkeypatch) == (False, None, None)


def _entry_check() -> jsonschema.Draft202012Validator:
    items = manifest.load_plugin_schema()["$defs"]["catalogListing"]["properties"]["entries"]
    field = items["items"]["properties"]["installed_from"]
    return jsonschema.Draft202012Validator(field)


@pytest.mark.parametrize(
    "value",
    [
        None,
        {"kind": "git", "url": "https://example.com/r.git", "commit": "e" * 40, "folder": None},
        {"kind": "folder", "path": "/src/pkg", "editable": False},
        {"kind": "other", "url": "https://files.example.com/x.whl"},
    ],
)  # fmt: skip
def test_the_schema_takes_each_source_of_plugins_list(value: Any) -> None:
    _entry_check().validate(value)


@pytest.mark.parametrize(
    "value",
    [
        "wheel",
        {"kind": "wheel", "id": WHEEL_ID, "name": WHEEL_ID, "version": "1.0.0",
         "source": "github", "repo": "https://github.com/o/c", "file": WHEEL_FILE,
         "sha256": WHEEL_SHA},
        {"kind": "wheel", "repo": "https://github.com/o/c"},
        {"kind": "wheel", "id": WHEEL_ID, "name": WHEEL_ID, "version": "1.0.0",
         "source": "github", "repo": "https://github.com/o/c", "file": WHEEL_FILE,
         "sha256": "D" * 64},
        {"kind": "pypi", "url": "https://pypi.example.com"},
        {"kind": "other", "url": "https://x.example.com", "extra": 1},
    ],
)  # fmt: skip
def test_the_schema_refuses_a_source_of_another_shape(value: Any) -> None:
    assert not _entry_check().is_valid(value)


def test_the_spec_names_the_field_in_its_change_table_and_in_16_1() -> None:
    assert "| CCR-41-15 | Section 16.1 (BACK-51" in SPEC
    section = SPEC.split("### 16.1 The documents", 1)[1].split("\n### ", 1)[0]
    assert "CCR-41-15: an entry also carries `installed_from`" in section


# ---------------------------------------------------------------------- catalog version 2


def v2_line(kind: str, owner: str, name: str, **extra: Any) -> dict[str, Any]:
    """A version 2 line of ``kind`` with one version at ``<kind>/<owner>/<name>/1.0.0``; a
    ``package`` in ``extra`` adds the version's commit."""
    version: dict[str, Any] = {"version": "1.0.0", "folder": f"{kind}/{owner}/{name}/1.0.0"}
    if "package" in extra:
        version["commit"] = C1
    return {
        "owner": owner, "name": name, "title": f"A {kind}", "kind": kind, "latest": "1.0.0",
        "versions": [version], **extra,
    }  # fmt: skip


def v2_index(*entries: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": CATALOG_SCHEMA_V2, "revision": 7, "generated_at": "2026-12-20T00:00:00Z",
        "entries": list(entries),
    }  # fmt: skip


def v2_parse(document: Any) -> Catalog:
    def manifest_of(folder: str) -> str | None:
        kind, _owner, name, version = folder.split("/")
        return plugin_manifest(name, version) if kind == "page" else None

    return parse_catalog(
        json.dumps(document), source_id="github", revision="c" * 40, manifest_of=manifest_of
    )


def v2_refused(document: Any, match: str) -> None:
    with pytest.raises(ConfigError, match=rf"catalog: .*{match}"):
        v2_parse(document)


FIVE = (
    v2_line("profile", "kimnt93", "vn30-futures"),
    v2_line("connector", "kimnt93", "okx-live", package="kimnt93.okx-live"),
    v2_line("dataset", "kimnt93", "vn30-1d"),
    v2_line("dataset", "kimnt93", "dnse", package="kimnt93.dnse"),
    v2_line("execution", "equitysi", "exec", package="vector-trading-exec"),
    v2_line("page", "kimnt93", "dnse-chart"),
)


def test_a_version_2_catalog_of_the_five_kinds_is_read() -> None:
    catalog = v2_parse(v2_index(*FIVE))
    assert catalog.schema == CATALOG_SCHEMA_V2
    rows = [
        (e.id, e.plugin_kind, e.kind, e.name, e.versions[0].folder, e.versions[0].commit)
        for e in catalog.plugins
    ]
    assert rows == [
        ("kimnt93/vn30-futures", "profile", "profile", "vn30-futures",
         "profile/kimnt93/vn30-futures/1.0.0", None),
        ("kimnt93.okx-live", "connector", "connector", "kimnt93.okx-live",
         "connector/kimnt93/okx-live/1.0.0", C1),
        ("kimnt93/vn30-1d", "dataset", "dataset", "vn30-1d", "dataset/kimnt93/vn30-1d/1.0.0",
         None),
        ("kimnt93.dnse", "dataset", "source", "kimnt93.dnse", "dataset/kimnt93/dnse/1.0.0", C1),
        ("equitysi.exec", "execution", "execution", "vector-trading-exec",
         "execution/equitysi/exec/1.0.0", C1),
        ("kimnt93/dnse-chart", "page", "js", "dnse-chart", "page/kimnt93/dnse-chart/1.0.0", None),
    ]  # fmt: skip
    assert [e.package for e in catalog.plugins] == [False, True, False, True, True, False]
    assert {e.plugin_kind for e in catalog.plugins} == set(contracts.KINDS_OF_CATALOG_V3)
    assert [e.label for e in catalog.plugins] == [
        "Market profile", "Connector", "Dataset", "Dataset", "Execution algorithm", "Page",
    ]  # fmt: skip
    assert catalog.plugins[4].folder == "execution/equitysi/exec", "the entry's own folder"


def test_both_catalog_versions_are_read_and_name_the_same_kinds() -> None:
    v1 = py_parse(py_index(py_row(), py_row("vth-data-okx", "source", "data/okx")))
    assert v1.schema == CATALOG_SCHEMA
    assert [(e.kind, e.plugin_kind) for e in v1.plugins] == [
        ("execution", "execution"), ("source", "dataset"),
    ]  # fmt: skip
    v2 = v2_parse(v2_index(FIVE[3], FIVE[4]))
    assert [(e.kind, e.plugin_kind) for e in v2.plugins] == [
        ("source", "dataset"), ("execution", "execution"),
    ]  # fmt: skip
    assert CATALOG_SCHEMAS == (CATALOG_SCHEMA, CATALOG_SCHEMA_V2)


def test_a_version_2_profile_may_be_built_in() -> None:
    line = v2_line("profile", OFFICIAL, "binance-spot")
    line["versions"] = [{"version": "1.0.0", "built_in": "binance_spot"}]
    (entry,) = v2_parse(v2_index(line)).plugins
    assert entry.built_in and entry.versions[0].built_in == "binance_spot"


@pytest.mark.parametrize(
    ("change", "match"),
    [
        (lambda d: d["entries"][0].update(kind="js"), "kind must be one of profile, connector"),
        (lambda d: d["entries"][0].update(kind="broker"), "kind must be one of profile"),
        (lambda d: d["entries"][0].update(kind="bot-template"), "reserved"),
        (lambda d: d["entries"][1].pop("package"), "a connector entry is a Python package"),
        (lambda d: d["entries"][0].update(package="kimnt93.vn30-futures"), "package is a field"),
        (lambda d: d["entries"][1].update(package="other.okx-live"), "package must be the id"),
        (
            lambda d: d["entries"][2]["versions"][0].update(
                folder="datasets/kimnt93/vn30-1d/1.0.0"
            ),
            "folder must be dataset/kimnt93/vn30-1d/1.0.0",
        ),
        (
            lambda d: d["entries"][1]["versions"][0].update(folder="broker/kimnt93.okx-live"),
            "folder must be connector/kimnt93/okx-live/1.0.0",
        ),
        (lambda d: d["entries"][1]["versions"][0].pop("commit"), "missing commit"),
        (lambda d: d.pop("generated_at"), "generated_at"),
        (lambda d: d.update(plugins=[]), "unknown key plugins"),
        (lambda d: d["entries"][0].update(wheels=[]), "unknown key wheels"),
    ],
)
def test_a_version_2_catalog_that_breaks_a_rule_is_refused(change: Any, match: str) -> None:
    document = v2_index(*[json.loads(json.dumps(line)) for line in FIVE])
    v2_parse(document)
    change(document)
    v2_refused(document, match)
