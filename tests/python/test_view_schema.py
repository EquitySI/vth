"""``vth.view.v1``: the one JSON Schema of a worker plugin's view and its Python validator.

The corpus ``web/src/plugins/viewSchema.corpus.json`` is shared with ``viewSchema.test.ts``: both
validators must give, for every tree, exactly the rules the corpus names, so they agree with each
other (Spec 41 section 8.8)."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from vector_trading.extensions import view

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_FILE = ROOT / "vector_trading" / "extensions" / "vth-view.schema.json"
WEB_COPY = ROOT / "web" / "src" / "plugins" / "vth-view.schema.json"
CORPUS = json.loads(
    (ROOT / "web" / "src" / "plugins" / "viewSchema.corpus.json").read_text("utf-8")
)
CASES = CORPUS["cases"]


def expand(value: Any) -> Any:
    """The macros of the corpus, expanded as ``viewSchema.test.ts`` expands them."""
    if isinstance(value, list):
        out: list[Any] = []
        for item in value:
            if isinstance(item, dict) and "$repeat" in item:
                out.extend(expand(item["item"]) for _ in range(item["$repeat"]))
            else:
                out.append(expand(item))
        return out
    if isinstance(value, dict):
        if "$text" in value:
            return value["char"] * value["$text"]
        if "$deep" in value:
            leaf = expand(value["leaf"])
            for _ in range(value["$deep"]):
                leaf = {"t": "Stack", "children": [leaf]}
            return leaf
        if "$nest" in value:
            leaf = expand(value["leaf"])
            for _ in range(value["$nest"]):
                leaf = [leaf]
            return leaf
        return {key: expand(inner) for key, inner in value.items()}
    return value


def rules(tree: Any) -> list[str]:
    return sorted({issue.rule for issue in view.validate_view(tree)})


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_validator_gives_the_rules_of_the_shared_corpus(case: dict[str, Any]) -> None:
    assert rules(expand(case["tree"])) == case["expect"]


def test_the_corpus_holds_every_cap_just_under_and_just_over() -> None:
    valid = [case for case in CASES if not case["expect"]]
    named = {rule for case in CASES for rule in case["expect"]}
    assert len(valid) > 30 and len(CASES) - len(valid) > 80
    caps = set(view.view_caps()) - {"nesting"}
    assert caps <= named
    for cap in caps - {"bytes"}:
        assert any(cap in case["name"] for case in valid if case["name"].startswith(cap)), cap


def test_the_web_copy_is_byte_equal_to_the_schema() -> None:
    assert WEB_COPY.read_bytes() == SCHEMA_FILE.read_bytes()


def test_the_schema_is_a_draft_2020_12_schema_and_the_valid_trees_pass_it() -> None:
    schema = view.load_view_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    standard = jsonschema.Draft202012Validator(schema)
    for case in CASES:
        if not case["expect"]:
            standard.validate(expand(case["tree"]))


def test_the_closed_set_is_twenty_components_in_five_groups() -> None:
    schema = view.load_view_schema()
    groups = schema["x-vth-groups"]
    names = [name for group in groups.values() for name in group]
    assert len(names) == 20 and len(set(names)) == 20
    assert names == schema["$defs"]["node"]["properties"]["t"]["enum"]
    assert {key.removeprefix("props") for key in schema["$defs"] if key.startswith("props")} == set(
        names
    )
    assert schema["x-vth-controls"] == ["Button", "Select", "Toggle"]
    assert schema["$defs"]["tone"]["enum"] == [
        "default", "muted", "accent", "up", "down", "warn", "info"
    ]  # fmt: skip


def test_every_cap_of_a_list_is_the_cap_it_names() -> None:
    schema = view.load_view_schema()
    caps = view.view_caps()
    assert caps == {
        "depth": 12, "nodes": 2000, "string": 2000, "points": 5000, "series": 16, "options": 40,
        "rows": 1000, "columns": 12, "tabs": 16, "zones": 8, "bytes": 512 * 1024, "nesting": 64,
    }  # fmt: skip
    found = 0

    def walk(node: Any) -> None:
        nonlocal found
        if isinstance(node, dict):
            if "maxItems" in node and node.get("x-vth-rule") in caps:
                assert node["maxItems"] == caps[node["x-vth-rule"]]
                found += 1
            if node.get("type") == "string" and "pattern" not in node:
                assert node.get("maxLength", math.inf) <= caps["string"], node
            for inner in node.values():
                walk(inner)
        elif isinstance(node, list):
            for inner in node:
                walk(inner)

    walk(schema)
    assert found >= 10


def test_no_prop_of_the_schema_carries_a_url_style_or_class() -> None:
    names: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            names.update(node.get("properties", {}))
            for inner in node.values():
                walk(inner)
        elif isinstance(node, list):
            for inner in node:
                walk(inner)

    walk(view.load_view_schema()["$defs"])
    assert names and not [name for name in names if view.is_url_key(name)]
    for word in ("src", "href", "url", "style", "class"):
        assert view.is_url_key(word) and view.is_url_key(f"my{word.title()}")


def test_only_text_takes_a_free_string() -> None:
    """Every string of the schema is text (drawn as a text node), an identifier, a time or a
    closed value: an identifier, a time and a currency have a pattern with no ``/`` or ``:``."""
    defs = view.load_view_schema()["$defs"]
    assert defs["id"]["pattern"] == "^[A-Za-z0-9_.-]{1,64}$" and defs["id"]["x-vth-key"]
    assert "/" not in defs["utcTime"]["pattern"] and defs["utcTime"]["pattern"].endswith("Z$")
    issues = view.validate_view(
        {"t": "Select", "key": "s", "props": {"label": "x", "options": [], "value": "s3://b/k"}}
    )
    assert [(i.rule, i.path) for i in issues] == [("value", "/props/value")]


def test_python_reads_what_a_browser_reads() -> None:
    nan = json.loads('{"t": "Metric", "props": {"label": "x", "value": NaN}}')
    assert rules(nan) == ["type"]
    huge = json.loads('{"t": "Metric", "props": {"label": "x", "value": 1' + "0" * 400 + "}}")
    assert rules(huge) == ["type"]
    assert rules({"t": "Heading", "props": {"text": "x", "level": True}}) == ["value"]
    assert rules({"t": "Text", "props": {"text": "x"}, "key": "go\n"}) == ["value"]
    assert rules({"t": "Text", "props": {"text": "x", "extra": {1, 2}}}) == ["type"]
    assert view.validate_view({"t": "Text", "props": {"text": "x"}}) == []


def test_an_issue_names_its_rule_and_its_place() -> None:
    issue = view.validate_view(
        {"t": "Stack", "children": [{"t": "Text", "props": {"text": "x", "href": "//x"}}]}
    )
    assert issue == [
        view.ViewIssue("url-prop", "/children/0/props/href", issue[0].message, "INVALID")
    ]
    many = {"t": "Stack", "children": [{"t": "Nope"} for _ in range(200)]}
    assert len(view.validate_view(many)) == view.MAX_ISSUES
