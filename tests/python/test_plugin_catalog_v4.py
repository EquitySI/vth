"""Catalog version 4 (Spec 41 section 15.7): version 3 plus the kinds that came later. A line of a
kind this vth does not know is left out and counted; a fault in any other line refuses the whole
catalog, as in version 3."""

from __future__ import annotations

from typing import Any

import pytest

from tests.python.test_plugin_catalog_v3 import A, B, document, line, parse, released
from vector_trading.errors import ConfigError
from vector_trading.extensions.catalog import CATALOG_SCHEMA_V3, CATALOG_SCHEMA_V4, Catalog


def v4(*lines: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {**document(*lines), "schema": CATALOG_SCHEMA_V4, **more}


def harness(name: str = "demo", *versions: Any, **more: Any) -> dict[str, Any]:
    return line("harness", name, *versions, **{"package": f"kimnt93.{name}", **more})


def later(name: str = "new", kind: Any = "x", **more: Any) -> dict[str, Any]:
    """A line of a kind of a later vth, with keys this one does not know."""
    return {"kind": kind, "owner": "kimnt93", "name": name, "shape": {"any": [1]}, **more}


def refused(document: dict[str, Any], match: str) -> None:
    with pytest.raises(ConfigError, match=rf"^catalog: .*{match}"):
        parse(document)


def names(catalog: Catalog) -> list[tuple[str, str]]:
    return [(entry.plugin_kind, entry.display) for entry in catalog.plugins]


ALL = (
    line("page", "a-page"),
    line("profile", "a-profile"),
    line("dataset", "a-recipe"),
    line("dataset", "a-source", package="kimnt93.a-source"),
    line("connector", "a-connector"),
    line("execution", "an-algo"),
    harness("an-agent"),
)


def test_version_4_reads_the_six_kinds() -> None:
    catalog = parse(v4(*ALL))
    assert names(catalog) == [(row["kind"], f"kimnt93/{row['name']}") for row in ALL]
    assert (catalog.schema, catalog.left_out) == (CATALOG_SCHEMA_V4, 0)


def test_a_harness_line_is_a_package_with_its_releases() -> None:
    named = "harness/kimnt93/demo/1.0.0"
    row = harness("demo", released("1.0.0", A, named), released("1.0.1", B))
    (found,) = parse(v4(row)).plugins
    assert [(v.version, v.commit, v.folder) for v in found.versions] == [
        ("1.0.0", A, named),
        ("1.0.1", B, "harness/kimnt93/demo"),
    ]
    assert (found.name, found.id, found.display) == ("kimnt93.demo", "kimnt93.demo", "kimnt93/demo")
    assert (found.kind, found.plugin_kind, found.label) == ("harness", "harness", "Chat harness")
    assert found.package is True


def test_a_line_of_a_kind_of_a_later_vth_is_left_out_and_counted() -> None:
    rows = [later("one"), *ALL, later("two", "risk-profile"), later("three", "bot-template")]
    catalog = parse(v4(*rows))
    assert names(catalog) == names(parse(v4(*ALL)))
    assert catalog.left_out == 3
    empty = parse(v4(later()))
    assert (empty.plugins, empty.left_out) == ((), 1)


def test_a_left_out_line_takes_no_name_from_the_others() -> None:
    catalog = parse(v4(later("an-agent"), later("an-agent"), harness("an-agent")))
    assert (names(catalog), catalog.left_out) == ([("harness", "kimnt93/an-agent")], 2)


@pytest.mark.parametrize(
    ("row", "match"),
    [
        (line("connector", "bad", released("1.0.0", "abc")), "commit must be 40"),
        (harness("bad", released("1.0.0", "abc")), "commit must be 40"),
        ({**harness("bad"), "package": "other.bad"}, "package must be the id kimnt93.bad"),
        ({k: v for k, v in harness("bad").items() if k != "package"}, "is a Python package"),
        ({**harness("bad"), "owner": "Bad"}, "owner"),
        ({**harness("bad"), "shape": 1}, "unknown key shape"),
        ({**harness("bad"), "latest": "2.0.0"}, "latest 2.0.0 is not one of its versions"),
        (harness("an-algo"), "name"),
    ],
    ids=["connector", "commit", "package", "no-package", "owner", "key", "latest", "name-twice"],
)
def test_a_known_kind_with_a_fault_refuses_the_catalog_beside_unknown_kinds(
    row: dict[str, Any], match: str
) -> None:
    refused(v4(*ALL, later(), row, later("other")), match)


@pytest.mark.parametrize(
    "kind",
    [None, 4, ["x"], "", "X", "a b", "../x", "x\n", "x" * 41, "js", "source", "broker", "data"],
)
def test_a_line_whose_kind_is_no_kind_or_a_former_name_is_a_fault(kind: Any) -> None:
    refused(v4(*ALL, later(kind=kind)), "kind")


def test_a_line_without_a_kind_and_one_that_is_no_object_are_faults() -> None:
    row = later()
    del row["kind"]
    refused(v4(row), "kind")
    refused(v4(*ALL, "x"), "must be a JSON object")  # type: ignore[arg-type]


def test_the_document_itself_is_checked_as_in_version_3() -> None:
    refused(v4(later(), plugins=[]), "unknown key plugins")
    refused(v4(later(), revision=0), "revision")
    refused(v4(*(later(f"n{i}") for i in range(201))), "at most 200")


def test_version_3_is_still_read_and_knows_the_five_kinds_only() -> None:
    catalog = parse(document(*ALL[:-1]))
    assert (catalog.schema, len(catalog.plugins), catalog.left_out) == (CATALOG_SCHEMA_V3, 6, 0)
    refused(document(*ALL), "kind must be one of profile, connector, dataset, execution, page")
    refused(document(*ALL[:-1], later()), "kind must be one of")
    refused(document(later(kind="execution-profile")), "kind must be one of")
    refused(document(later(kind="bot-template")), "is reserved and not built yet")


@pytest.mark.parametrize("schema", ["vth.plugin.catalog.v5", "vth.plugin.catalog.v44"])
def test_a_later_version_still_needs_a_newer_vth(schema: str) -> None:
    with pytest.raises(ConfigError) as error:
        parse(v4(schema=schema))
    assert str(error.value) == (
        f"catalog: schema {schema} needs a newer vth; "
        "this one reads vth.plugin.catalog.v1, v2, v3 and v4."
    )


def test_the_manifest_of_a_harness_release_is_read_at_its_commit() -> None:
    asked: list[tuple[str, str]] = []

    def at(version: str) -> Any:
        def read(commit: str, path: str) -> str:
            asked.append((commit, path))
            return f'[project]\nname = "kimnt93.demo"\nversion = "{version}"\n'

        return read

    parse(v4(harness(), later()), manifest_at=at("1.0.0"))
    assert asked == [(A, "harness/kimnt93/demo/pyproject.toml")]
    with pytest.raises(ConfigError, match=r"names kimnt93\.demo 1\.0\.9"):
        parse(v4(harness()), manifest_at=at("1.0.9"))
