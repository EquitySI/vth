"""The rules of the community checker and their fixtures (``vector_trading/extensions/rules.py``,
``check_fixtures/<rule id>/{bad,good}/``, Spec 41 section 17).

Every rule id has a fixture that breaks it and nothing else, and one that passes every rule; a rule
without both, or a fixture that trips another rule, fails here.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from vector_trading.extensions import check, check_native, rules

FIXTURES = check.FIXTURES
IDS = [item.id for item in rules.RULES]
#: The rules whose fixtures hold a Rust crate, which NAT-BUILD builds.
NATIVE = frozenset({"NAT-LOCK", "NAT-DEPS", "NAT-BUILD", "HC-BUILDNET", "HC-NATIVE-NET"})


def _report(rule_id: str, side: str, tmp_path: Path) -> check.Report:
    type_, entry, base = check.materialize(FIXTURES / rule_id / side, tmp_path)
    return check.run(type_, entry, base=base)


def test_the_registry_has_unique_ids_of_known_steps_types_and_levels() -> None:
    assert len(set(IDS)) == len(IDS)
    for item in rules.RULES:
        assert re.fullmatch(r"(?:W-)?[A-Z]+-[A-Z]+(?:-[A-Z]+)?", item.id), item.id
        assert item.step in rules.STEPS
        assert item.level in rules.LEVELS
        assert item.types and set(item.types) <= set(rules.TYPES)
        assert item.summary.endswith(".")
        assert (item.level == "warn") == item.id.startswith("W-")
        assert rules.rule(item.id) is item
    steps = [rules.STEPS.index(item.step) for item in rules.RULES]
    assert steps == sorted(steps)
    with pytest.raises(KeyError):
        rules.rule("NO-SUCH")


def test_every_rule_has_a_failing_and_a_passing_fixture_and_no_fixture_lacks_a_rule() -> None:
    folders = {p.name for p in FIXTURES.iterdir() if p.is_dir() and p.name != "_base"}
    assert folders == set(IDS), sorted(folders ^ set(IDS))
    for rule_id in IDS:
        for side in ("bad", "good"):
            document = json.loads((FIXTURES / rule_id / side / "fixture.json").read_text())
            assert document["type"] in rules.rule(rule_id).types, (rule_id, side)
    assert {p.name for p in (FIXTURES / "_base").iterdir()} == set(rules.TYPES)


def _needs(rule_id: str) -> None:
    if rule_id == "SYN-JS" and shutil.which("node") is None:
        pytest.skip("node is not installed")
    if rule_id == "SEC-HISTORY" and shutil.which("git") is None:
        pytest.skip("git is not installed")
    if rule_id in NATIVE and check_native._tool("cargo") is None:
        pytest.skip("cargo is not installed")


@pytest.mark.parametrize("rule_id", IDS)
def test_the_bad_fixture_trips_only_its_rule(rule_id: str, tmp_path: Path) -> None:
    _needs(rule_id)
    report = _report(rule_id, "bad", tmp_path)
    assert report.rules() == {rule_id}, report.text()
    expected = 1 if rules.rule(rule_id).level == "fail" else 0
    assert report.exit_code == expected


@pytest.mark.parametrize("rule_id", IDS)
def test_the_good_fixture_passes_every_rule(rule_id: str, tmp_path: Path) -> None:
    _needs(rule_id)
    report = _report(rule_id, "good", tmp_path)
    assert report.findings == (), report.text()
    assert report.exit_code == 0


@pytest.mark.parametrize("type_", rules.TYPES)
def test_each_base_entry_passes_in_full_and_static_mode(type_: str, tmp_path: Path) -> None:
    entry = tmp_path / check._FIXTURE_ENTRY[type_]
    shutil.copytree(FIXTURES / "_base" / type_, entry)
    for static in (False, True):
        report = check.run(type_, entry, static=static)
        assert report.findings == (), report.text()


def test_a_finding_reads_rule_path_line_message() -> None:
    finding = rules.Finding("src/a.py", 3, "HC-PATH", "holds the absolute path /home/x.")
    assert finding.text() == "HC-PATH src/a.py:3 holds the absolute path /home/x."
    assert rules.Finding("entry.json", 0, "ENT-TAG", "m.").text() == "ENT-TAG entry.json m."
