"""The plugin catalog parser, the shipped source list and the source seam (Spec 41 section 15)."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from vector_trading.errors import ConfigError
from vector_trading.extensions import catalog as catalog_module
from vector_trading.extensions import manifest
from vector_trading.extensions.catalog import (
    CATALOG_SCHEMA,
    Catalog,
    Family,
    PluginSource,
    Staged,
    parse_catalog,
    parse_source_list,
    version_key,
)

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


def parse(
    document: Any, repo: Repo | None = None, *, text: str | None = None, family: Family = "js"
) -> Catalog:
    holder = repo or Repo(document if isinstance(document, dict) else {})
    return parse_catalog(
        text if text is not None else json.dumps(document),
        family=family,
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
    assert (catalog.source_id, catalog.family, catalog.revision) == ("github", "js", "a" * 40)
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
    with pytest.raises(ConfigError, match="holds no js plugin other"):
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
    all_yanked = plugin_row(latest="1.0.0", versions=("1.0.0",))
    all_yanked["versions"][0]["yanked"] = True
    refused(index(all_yanked), "yanked")


def test_latest_must_be_listed() -> None:
    refused(index(plugin_row(latest="3.0.0")), r"latest 3\.0\.0 is not one of its versions")


@pytest.mark.parametrize(
    ("edit", "match"),
    [
        (lambda d: d.update(schema="vth.plugin.catalog.v2"), "schema must be"),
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
                family="js",
                source_id=bad,
                revision="a" * 40,
                manifest_of=Repo(index()).read,
            )
    for bad in ("", " ", "a b", "x" * 129):
        with pytest.raises(ConfigError, match="revision"):
            parse_catalog(
                json.dumps(index()),
                family="js",
                source_id="github",
                revision=bad,
                manifest_of=Repo(index()).read,
            )
    opaque = parse_catalog(
        json.dumps(index()),
        family="js",
        source_id="my-service",
        revision="etag:42",
        manifest_of=Repo(index()).read,
    )
    assert opaque.revision == "etag:42"


def test_a_js_catalog_needs_the_reader_of_folders() -> None:
    with pytest.raises(TypeError, match="manifest_of"):
        parse_catalog(json.dumps(index()), family="js", source_id="github", revision="r")


def test_a_js_kind_may_be_left_out_or_named_js_and_nothing_else() -> None:
    row = plugin_row()
    row["kind"] = "js"
    assert parse(index(row)).plugins[0].kind == "js"
    for bad in ("source", "execution", "python"):
        row["kind"] = bad
        refused(index(row), "kind must be js in a JS catalog", Repo(index()))


def test_a_js_plugin_has_no_folder_and_a_js_version_has_no_commit() -> None:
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

    parse_catalog(
        json.dumps(document), family="js", source_id="s", revision="r", manifest_of=reader
    )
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
        family="python",
        source_id="github",
        revision="b" * 40,
    )


def py_refused(document: Any, match: str) -> None:
    with pytest.raises(ConfigError, match=rf"catalog: .*{match}"):
        py_parse(document)


def test_a_python_catalog_is_read_with_no_folder_reader() -> None:
    catalog = py_parse(py_index())
    assert (catalog.family, catalog.revision) == ("python", "b" * 40)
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
    py_refused(py_index(row), "a Python version has a commit, not a folder")


def test_a_python_version_with_neither_folder_nor_commit_is_refused() -> None:
    row = py_row()
    del row["versions"][0]["commit"]
    py_refused(py_index(row), "missing commit")


def test_a_python_version_with_only_a_folder_is_refused() -> None:
    row = py_row()
    row["versions"][0] = {"version": "0.1.0", "folder": "execution/exec"}
    py_refused(py_index(row), "a Python version has a commit, not a folder")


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
        ({"kind": "js"}, "kind must be one of"),
        ({"kind": "python"}, "kind must be one of"),
        ({"kind": "broker"}, "kind must be one of"),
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
    for key in ("kind", "folder"):
        row = py_row()
        del row[key]
        py_refused(py_index(row), f"missing {key}")


def test_a_python_catalog_holds_no_js_plugin_and_a_js_catalog_no_package() -> None:
    py_refused(py_index(plugin_row()), "missing folder, kind")
    with pytest.raises(ConfigError, match="unknown key folder"):
        parse(py_index(), Repo({}))


def test_python_names_are_unique() -> None:
    py_refused(py_index(py_row(), py_row()), "repeats a name")


def test_a_python_catalog_is_checked_for_size_and_json_like_a_js_one() -> None:
    with pytest.raises(ConfigError, match="not valid JSON"):
        py_parse(None, text="{")
    with pytest.raises(ConfigError, match="repeats the key"):
        py_parse(None, text='{"schema": "x", "schema": "y", "plugins": []}')


def test_the_family_is_checked() -> None:
    with pytest.raises(ConfigError, match="family must be js or python"):
        parse_catalog("{}", family="rust", source_id="a", revision="r")  # type: ignore[arg-type]


# ------------------------------------------------------------------ the shipped source list

GOOD_SOURCES = [
    {"id": "github", "kind": "js", "url": "https://github.com/example/plugins", "title": "Plugins"},
    {"id": "github", "kind": "python", "url": "https://github.com/example/community/"},
]


def test_the_source_list_is_read() -> None:
    sources = parse_source_list(json.dumps(GOOD_SOURCES))
    assert [(s.id, s.kind, s.url, s.title) for s in sources] == [
        ("github", "js", "https://github.com/example/plugins", "Plugins"),
        ("github", "python", "https://github.com/example/community", "github"),
    ]


@pytest.mark.parametrize(
    ("edit", "match"),
    [
        (lambda d: d.clear(), "list of 1 to"),
        (lambda d: d.append(dict(d[0])), "repeats an id for the same kind"),
        (lambda d: d[0].update(kind="rust"), "kind must be js or python"),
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
    text = Path(catalog_module.__file__).read_text(encoding="utf-8")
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
    kind: Family = "js"
    url = "https://example.test/owner/plugins"
    hosts = ("example.test",)
    sends = "Nothing."

    def catalog(self) -> Catalog:
        document = index()
        return parse_catalog(
            json.dumps(document),
            family="js",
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
    assert (source.kind, source.url) == ("js", "https://example.test/owner/plugins")


def test_the_module_reads_no_disk_and_opens_no_network() -> None:
    source = Path(catalog_module.__file__).read_text(encoding="utf-8")
    for word in ("open(", "socket", "urllib", "httpx", "subprocess", "read_text", "os.environ"):
        assert word not in source, word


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
        family="js",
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


def test_a_js_entry_without_an_owner_is_vth_with_the_old_rules() -> None:
    (entry,) = parse(index()).plugins
    assert (entry.owner, entry.id) == ("vth", "vth/yahoo-chart")
    moved = {
        **plugin_row(),
        "versions": [{"version": "1.1.0", "folder": "plugins/vth/yahoo-chart/1.1.0"}],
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


def test_vth_is_a_valid_owner_of_a_catalog_line() -> None:
    (entry,) = owned_parse(js_owned_row("vth", "yahoo-chart")).plugins
    assert entry.id == "vth/yahoo-chart"
    assert entry.versions[0].folder == "plugins/vth/yahoo-chart/1.0.0"


def test_find_takes_the_id_and_a_bare_name_means_vth() -> None:
    catalog = owned_parse(js_owned_row("vth", "ppo"), js_owned_row("kimnt93", "ppo"))
    assert catalog.find("ppo").owner == "vth"
    assert catalog.find("vth/ppo").owner == "vth"
    assert catalog.find("kimnt93/ppo").owner == "kimnt93"
    for missing in ("other/ppo", "../ppo", "kimnt93"):
        with pytest.raises(ConfigError, match="holds no js plugin"):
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
    assert catalog.find("vector-trading-exec").id == "vth.exec"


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


def test_the_seven_legacy_packages_keep_their_names_with_owner_vth() -> None:
    from vector_trading.extensions.ids import LEGACY

    rows = []
    for package in LEGACY.values():
        row = py_row(
            package.name, package.kind, package.folder, "0.1.0", (py_version("0.1.0", C1),)
        )
        rows.append({**row, "owner": "vth", "slug": package.slug})
    catalog = py_parse(py_index(*rows))
    assert [(e.owner, e.id) for e in catalog.plugins] == [
        ("vth", f"vth.{p.slug}") for p in LEGACY.values()
    ]
    bare = py_parse(py_index(py_row()))  # no owner: the merged catalogs stay valid
    assert (bare.plugins[0].owner, bare.plugins[0].slug) == ("vth", "exec")
    py_refused(py_index({**rows[1], "slug": "other"}), "is a legacy package")


def test_a_vth_package_that_is_not_legacy_takes_the_id_as_its_name() -> None:
    (entry,) = py_parse(py_index(py_owned_row("vth", "newone"))).plugins
    assert entry.id == "vth.newone"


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


def test_the_catalog_path_is_the_root_file_of_both_families() -> None:
    from vector_trading.extensions.contracts import CATALOG_PATH

    assert CATALOG_PATH == "index.json"
    assert f"`{CATALOG_PATH}` at the repository root" in SPEC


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
    ):
        assert text in section, text
