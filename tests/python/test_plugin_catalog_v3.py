"""The version 3 catalog (``extensions/catalog_v3.py``, Spec 41 section 15.7): a version of any
kind is a release named by its commit, and its code is in ``src/`` or in a version folder. Every
rule has a line that is read and a line that is refused. Pure: no disk, no network.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pytest
from fake_vendor import HOST, serve
from hypothesis import given, settings
from hypothesis import strategies as st

from vector_trading.errors import ConfigError
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import (
    CATALOG_SCHEMA_V3,
    Catalog,
    CatalogEntry,
    parse_catalog,
)

A, B, C = "a" * 40, "b" * 40, "c" * 40
PROFILE = (
    "market_id: my_spot\nkind: spot\ncurrency: USDT\ntimezone: UTC\n"
    'trading_sessions: ["00:00-24:00"]\ntrading_days_per_year: 365\nallow_short: false\n'
    "lot_size: 0.00001\ntaker_fee_bps: 5.0\n"
)
RECIPE = {
    "requests": [
        {"source": "binance", "market": "spot-usdt", "interval": "1d", "start": "2024-01-01",
         "symbols": ["AAAUSDT"]}
    ],
    "hosts": [f"https://{HOST}"],
    "sends": "The symbols and the interval.",
}  # fmt: skip

Edit = Callable[[dict[str, Any]], Any]


@pytest.fixture(autouse=True)
def _source(monkeypatch: pytest.MonkeyPatch) -> None:
    """The source plugin of ``RECIPE`` is installed."""
    serve(monkeypatch, "binance")


def released(version: str, commit: str = A, folder: str | None = None, **more: Any) -> Any:
    named = {} if folder is None else {"folder": folder}
    return {"version": version, "commit": commit, **named, **more}


def line(kind: str = "page", name: str = "demo", *versions: Any, **more: Any) -> dict[str, Any]:
    """A line of ``kimnt93`` whose last version is the latest; without versions, one in ``src/``."""
    rows = list(versions) or [released("1.0.0")]
    if kind in ("connector", "execution"):
        more = {"package": f"kimnt93.{name}", **more}
    return {
        "owner": "kimnt93", "name": name, "title": "A plugin", "kind": kind,
        "latest": rows[-1]["version"], "versions": rows, **more,
    }  # fmt: skip


def document(*lines: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {
        "schema": CATALOG_SCHEMA_V3, "revision": 7, "generated_at": "2026-12-20T00:00:00Z",
        "entries": list(lines), **more,
    }  # fmt: skip


def parse(document: Any, **more: Any) -> Catalog:
    return parse_catalog(json.dumps(document), source_id="github", revision=C, **more)


def entry(row: dict[str, Any], **more: Any) -> CatalogEntry:
    (found,) = parse(document(row), **more).plugins
    return found


def refused(row: dict[str, Any], match: str, **more: Any) -> None:
    with pytest.raises(ConfigError, match=rf"^catalog: .*{match}"):
        entry(row, **more)


# ------------------------------------------------------------------------------ a good catalog


@pytest.mark.parametrize(
    ("kind", "package", "src"),
    [
        ("page", False, "page/kimnt93/demo/src"),
        ("profile", False, "profile/kimnt93/demo/src"),
        ("dataset", False, "dataset/kimnt93/demo/src"),
        ("dataset", True, "dataset/kimnt93/demo"),
        ("connector", True, "connector/kimnt93/demo"),
        ("execution", True, "execution/kimnt93/demo"),
    ],
)
def test_every_kind_has_a_release_in_a_version_folder_and_one_in_src(
    kind: str, package: bool, src: str
) -> None:
    named = f"{kind}/kimnt93/demo/1.0.0"
    more = {"package": "kimnt93.demo"} if package else {}
    found = entry(line(kind, "demo", released("1.0.0", A, named), released("1.0.1", B), **more))
    assert [(v.version, v.commit, v.folder, v.built_in) for v in found.versions] == [
        ("1.0.0", A, named, None),
        ("1.0.1", B, src, None),
    ]
    assert (found.latest, found.package, found.plugin_kind) == ("1.0.1", package, kind)
    assert (found.repository, found.former_names) == (None, ())


def test_the_document_keeps_the_keys_of_version_2() -> None:
    catalog = parse(document(line()))
    assert (catalog.schema, catalog.serial, catalog.generated_at) == (
        CATALOG_SCHEMA_V3, 7, "2026-12-20T00:00:00Z",
    )  # fmt: skip
    for edit, match in (
        (lambda d: d.update(plugins=[]), "unknown key plugins"),
        (lambda d: d.pop("revision"), "missing revision"),
        (lambda d: d.pop("entries"), "missing entries"),
    ):
        broken = document(line())
        edit(broken)
        with pytest.raises(ConfigError, match=match):
            parse(broken)


# ------------------------------------------------------------------------------- the versions


@pytest.mark.parametrize("kind", ["page", "profile", "dataset", "connector", "execution"])
@pytest.mark.parametrize(
    ("row", "match"),
    [
        ({"version": "1.0.0"}, "commit must be 40 lower-case hex"),
        (released("1.0.0", "A" * 40), "commit must be 40 lower-case hex"),
        (released("1.0.0", "a" * 39), "commit must be 40 lower-case hex"),
        (released("1.0.0", "main"), "commit must be 40 lower-case hex"),
        ({"version": "1.0.0", "commit": None}, "commit must be 40 lower-case hex"),
        (released("1.0.0", A, "src"), "folder must be"),
        (released("1.0.0", A, "../x/1.0.0"), "folder must be"),
        (released("1.0.0", yanked=1), "yanked must be true or false"),
        (released("1.0"), "must look like 1.0.0"),
        (released("1.0.0", wheels=[]), "unknown key wheels"),
    ],
)
def test_a_version_that_breaks_a_rule_is_refused(kind: str, row: Any, match: str) -> None:
    refused(line(kind, "demo", row), match)


@pytest.mark.parametrize("tail", ["src", "1.0.1", "", "1.0.0/"])
def test_a_folder_is_exactly_the_one_of_its_version(tail: str) -> None:
    refused(
        line("page", "demo", released("1.0.0", A, f"page/kimnt93/demo/{tail}")), "folder must be"
    )
    refused(line("page", "demo", {**released("1.0.0"), "folder": None}), "folder must be")


def test_a_yanked_version_is_read_and_is_never_latest() -> None:
    rows = [released("1.0.0"), released("1.0.1", B, yanked=True)]
    found = entry({**line("page", "demo", *rows), "latest": "1.0.0"})
    assert [v.yanked for v in found.versions] == [False, True]
    refused(line("page", "demo", *rows), "is yanked")


def test_a_built_in_profile_has_neither_commit_nor_folder() -> None:
    row = {"version": "1.0.0", "built_in": "binance_spot"}
    official = {**line("profile", "demo", row), "owner": "equitysi"}
    found = entry(official)
    assert found.built_in and (found.versions[0].commit, found.versions[0].folder) == (None, None)
    refused({**official, "versions": [{**row, "commit": A}]}, "no commit")
    refused({**official, "versions": [{**row, "folder": "profile/equitysi/demo/1.0.0"}]}, "folder")
    refused({**official, "owner": "kimnt93"}, "only an official")
    refused(line("page", "demo", row), "unknown key built_in")


@pytest.mark.parametrize("kind", ["page", "connector"])
def test_two_versions_share_a_commit_only_when_both_name_a_folder(kind: str) -> None:
    one, two = (f"{kind}/kimnt93/demo/{v}" for v in ("1.0.0", "1.0.1"))
    both = line(kind, "demo", released("1.0.0", A, one), released("1.0.1", A, two))
    assert [v.commit for v in entry(both).versions] == [A, A]
    for first, second in ((one, None), (None, two), (None, None)):
        rows = (released("1.0.0", A, first), released("1.0.1", A, second))
        refused(line(kind, "demo", *rows), "two versions name the same commit")


@given(
    st.lists(
        st.tuples(st.sampled_from([A, B, C]), st.booleans()), min_size=1, max_size=5
    )
)  # fmt: skip
@settings(max_examples=300, deadline=None)
def test_a_commit_names_one_release_in_src_whatever_the_list(rows: list[tuple[str, bool]]) -> None:
    """The rule of the shared commit over random lists: a commit named twice is never read when
    one of the two versions has its code in ``src/``, so a commit and a line name one payload."""
    versions = [
        released(f"1.0.{n}", commit, f"page/kimnt93/demo/1.0.{n}" if named else None)
        for n, (commit, named) in enumerate(rows)
    ]
    allowed = all(named or sum(other == commit for other, _ in rows) == 1 for commit, named in rows)
    row = line("page", "demo", *versions)
    if not allowed:
        refused(row, "two versions name the same commit")
        return
    found = entry(row).versions
    assert len({(v.commit, v.folder) for v in found}) == len(rows)


# ------------------------------------------------------------------ repository and former names


@pytest.mark.parametrize(
    "url", ["https://github.com/kimnt93/demo", "https://github.com/KimNT93/Demo"]
)
def test_the_repository_of_a_line_is_read(url: str) -> None:
    assert entry(line(repository=url)).repository == url


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/kimnt93/demo",
        "https://github.com/other/demo",
        "https://github.com/kimnt93/other",
        "https://github.com/kimnt93/demo/",
        "https://github.com/kimnt93/demo.git",
        "https://github.com/kimnt93/demo?x",
        "https://user@github.com/kimnt93/demo",
        "https://github.com.example.com/kimnt93/demo",
        "https://github.com/\u212aimnt93/demo",
        "https://github.com/kimnt93/demo\n",
        "",
        None,
        3,
    ],
)
def test_another_repository_is_refused(url: Any) -> None:
    refused(line(repository=url), "repository must be https://github.com/kimnt93/demo")


def test_former_names_are_read() -> None:
    assert entry(line(former_names=["old", "older"])).former_names == ("old", "older")
    ten = [f"old-{n}" for n in range(10)]
    assert entry(line(former_names=ten)).former_names == tuple(ten)


@pytest.mark.parametrize(
    ("names", "match"),
    [
        ([], "1 to 10"),
        ([f"old-{n}" for n in range(11)], "1 to 10"),
        ("old", "1 to 10"),
        (None, "1 to 10"),
        (["Old"], "lower-case"),
        ([3], "lower-case"),
        (["../old"], "lower-case"),
    ],
)
def test_former_names_that_break_a_rule_are_refused(names: Any, match: str) -> None:
    refused(line(former_names=names), match)


def test_a_former_name_follows_the_name_rule_of_its_kind() -> None:
    long = "a" * (ids.SLUG_MAX + 1)
    assert len(long) <= ids.JS_NAME_MAX, "a page name may be longer than a package name"
    assert entry(line("page", former_names=[long])).former_names == (long,)
    with pytest.raises(ConfigError):
        entry(line("connector", former_names=[long]))


@pytest.mark.parametrize(
    "other",
    [
        line("dataset", "old"),
        line("dataset", "new", former_names=["old"]),
        line("dataset", "new", former_names=["demo"]),
    ],
    ids=["a name", "a former name", "the name of the first"],
)
def test_one_owner_has_a_name_or_a_former_name_once_over_all_kinds(other: dict[str, Any]) -> None:
    first = line("page", "demo", former_names=["old"])
    with pytest.raises(ConfigError, match=r"^catalog: kimnt93 has the name or former name"):
        parse(document(first, other))
    assert len(parse(document(first, {**other, "owner": "another"})).plugins) == 2


def test_a_line_repeats_no_name_of_its_own() -> None:
    for names in (["demo"], ["old", "old"]):
        with pytest.raises(ConfigError, match="name or former name"):
            parse(document(line(former_names=names)))


@pytest.mark.parametrize("key", ["repository", "former_names"])
def test_a_version_2_line_still_refuses_the_new_keys(key: str) -> None:
    row = {**line(), key: "x"}
    with pytest.raises(ConfigError, match=f"unknown key {key}"):
        parse(document(row, schema="vth.plugin.catalog.v2"))


# --------------------------------------------------------------------- the manifests at a commit


def page_text(version: str, name: str = "demo", **more: Any) -> str:
    return json.dumps(
        {"schema": "vth.plugin.v1", "name": name, "title": "Demo", "version": version,
         "entry": "index.html", "host_api": 1, "sends": "nothing", **more}
    )  # fmt: skip


def package_text(version: str, name: str = "kimnt93.demo") -> str:
    return f'[project]\nname = "{name}"\nversion = "{version}"\n'


def profile_text(version: str) -> str:
    body = "".join(f"  {row}\n" for row in PROFILE.splitlines())
    return f"schema: vth.profile.v2\nversion: {version}\nprofile:\n{body}"


def recipe_text(version: str) -> str:
    return json.dumps({"schema": "vth.dataset.v2", "version": version, **RECIPE})


#: Of each shape: the line's kind and package, the manifest of a version folder, that of ``src/``.
SHAPES: dict[str, tuple[str, bool, str, str, Callable[[str], str], Callable[[str], str]]] = {
    "page": ("page", False, "1.0.0/vth-plugin.json", "src/vth-plugin.json", page_text, page_text),
    "profile": ("profile", False, "1.0.0/profile.yaml", "src/profile.yaml", lambda _: PROFILE,
                profile_text),
    "recipe": ("dataset", False, "1.0.0/dataset.json", "src/dataset.json",
               lambda _: json.dumps({"schema": "vth.dataset.v1", **RECIPE}), recipe_text),
    "package": ("connector", True, "1.0.0/pyproject.toml", "pyproject.toml", package_text,
                package_text),
}  # fmt: skip


def shaped(shape: str) -> tuple[dict[str, Any], dict[tuple[str, str], str], str, str]:
    """A line with a version folder at ``A`` and ``src/`` at ``B``, the files of both commits, and
    the two paths."""
    kind, _package, former, new, former_text, new_text = SHAPES[shape]
    prefix = f"{kind}/kimnt93/demo"
    row = line(kind, "demo", released("1.0.0", A, f"{prefix}/1.0.0"), released("1.0.1", B))
    one, two = f"{prefix}/{former}", f"{prefix}/{new}"
    return row, {(A, one): former_text("1.0.0"), (B, two): new_text("1.0.1")}, one, two


def reader(files: dict[tuple[str, str], str]) -> Callable[[str, str], str | None]:
    return lambda commit, path: files.get((commit, path))


@pytest.mark.parametrize("shape", SHAPES)
def test_the_manifest_of_every_release_is_read_at_its_commit(shape: str) -> None:
    row, files, one, two = shaped(shape)
    asked: list[tuple[str, str]] = []

    def manifest_at(commit: str, path: str) -> str | None:
        asked.append((commit, path))
        return files.get((commit, path))

    assert entry(row, manifest_at=manifest_at) == entry(row)
    assert asked == [(A, one), (B, two)]


@pytest.mark.parametrize("shape", SHAPES)
def test_a_release_without_its_manifest_is_refused(shape: str) -> None:
    row, files, one, two = shaped(shape)
    for commit, path in ((A, one), (B, two)):
        left = {k: v for k, v in files.items() if k != (commit, path)}
        refused(row, f"{path} does not exist at {commit}", manifest_at=reader(left))


@pytest.mark.parametrize("shape", SHAPES)
def test_a_release_that_states_another_version_is_refused(shape: str) -> None:
    row, files, _one, two = shaped(shape)
    files[(B, two)] = SHAPES[shape][5]("1.0.2")
    refused(
        row, f"{two} at {B} names (kimnt93.)?demo 1.0.2, not (kimnt93.)?demo 1.0.1",
        manifest_at=reader(files),
    )  # fmt: skip


@pytest.mark.parametrize("shape", ["page", "package"])
def test_a_release_that_states_another_name_is_refused(shape: str) -> None:
    row, files, _one, two = shaped(shape)
    text = page_text("1.0.1", "other") if shape == "page" else package_text("1.0.1", "other")
    files[(B, two)] = text
    refused(row, f"{two} at {B} names other 1.0.1, not", manifest_at=reader(files))


@pytest.mark.parametrize("shape", SHAPES)
def test_a_manifest_that_does_not_parse_is_refused(shape: str) -> None:
    row, files, one, two = shaped(shape)
    for key in ((A, one), (B, two)):
        refused(row, "(is not valid|names)", manifest_at=reader({**files, key: "{"}))


@pytest.mark.parametrize("shape", ["profile", "recipe"])
def test_src_needs_the_schema_that_states_a_version(shape: str) -> None:
    row, files, one, two = shaped(shape)
    files[(B, two)] = files[(A, one)]
    refused(row, "must state its version: use schema vth", manifest_at=reader(files))


def test_a_legacy_package_is_compared_as_pip_compares_names() -> None:
    row = {**line("execution", "exec"), "owner": "equitysi", "package": "vector-trading-exec"}
    path = "execution/equitysi/exec/pyproject.toml"
    same = {(A, path): package_text("1.0.0", "Vector_Trading.exec")}
    assert entry(row, manifest_at=reader(same)).name == "vector-trading-exec"
    other = {(A, path): package_text("1.0.0", "vector-trading-other")}
    refused(row, "names vector-trading-other", manifest_at=reader(other))


def test_the_runtime_of_a_page_is_the_one_of_latest() -> None:
    row, files, one, _two = shaped("page")
    files[(A, one)] = page_text("1.0.0", runtime="worker", entry="index.js", host_api=4)
    assert entry(row, manifest_at=reader(files)).runtime == "iframe", "1.0.0 is not latest"
    refused({**row, "runtime": "worker"}, "but the manifest of 1.0.1 says iframe",
            manifest_at=reader(files))  # fmt: skip


def test_without_a_reader_the_runtime_of_the_line_is_taken() -> None:
    assert entry(line(runtime="worker")).runtime == "worker"
    refused(line(runtime="node"), 'runtime must be "iframe" or "worker"')
    refused(line("profile", runtime="iframe"), "runtime is a field of a page line only")


def test_manifest_of_is_not_asked_for_a_version_3_catalog() -> None:
    def never(_folder: str) -> str:
        raise AssertionError("version 3 reads a manifest at a commit")

    assert entry(line(), manifest_of=never).folder is None


# ------------------------------------------------------------------- a catalog of a later version


@pytest.mark.parametrize(
    ("schema", "shown"),
    [("vth.plugin.catalog.v5", "vth.plugin.catalog.v5"), ("x\n\x1b[2J", "x  [2J"), (4, "4")],
)
def test_an_unknown_schema_is_refused_first_and_by_name(schema: Any, shown: str) -> None:
    for extra in ({}, {"entries": "x", "later": True}):
        with pytest.raises(ConfigError) as error:
            parse({"schema": schema, **extra})
        assert str(error.value) == (
            f"catalog: schema {shown} needs a newer vth; "
            "this one reads vth.plugin.catalog.v1, v2, v3 and v4."
        )
