"""The ``adjusted`` key of ``[tool.vth]`` and the refused ``native`` and ``languages`` keys
(Spec 41 section 5.1: a package is Python only), read by ``manifest.parse_package_manifest`` and by
the community checker's manifest step."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.extensions import check, check_repo
from vector_trading.extensions.manifest import parse_package_manifest

SOURCE = """
[tool.vth]
kind = "source"
contract_revision = 1
hosts = ["api.example.com"]
sends = "The symbol list, to api.example.com."
"""
EXECUTION = '[tool.vth]\nkind = "execution"\ncontract_revision = 1\n'


def _base(type_: str, tmp_path: Path) -> Path:
    folder = tmp_path / check_repo.FIXTURE_ENTRY[type_]
    shutil.copytree(check.FIXTURES / "_base" / type_, folder)
    return folder


# ------------------------------------------------------------------------------- the parser


def test_a_manifest_without_the_new_keys_reads_as_before() -> None:
    parsed = parse_package_manifest(SOURCE)
    assert parsed.adjusted is None
    assert not hasattr(parsed, "native") and not hasattr(parsed, "languages")
    assert set(parsed.to_dict()) == {"kind", "contract_revision", "hosts", "sends", "credentials"}


def test_kind_source_is_read_as_dataset() -> None:
    assert parse_package_manifest(SOURCE).kind == "dataset"
    assert parse_package_manifest(SOURCE.replace('"source"', '"dataset"')).kind == "dataset"
    assert parse_package_manifest(SOURCE).to_dict()["kind"] == "dataset"


@pytest.mark.parametrize("value", [True, False])
def test_a_source_declares_whether_its_prices_are_adjusted(value: bool) -> None:
    parsed = parse_package_manifest(SOURCE + f"adjusted = {str(value).lower()}\n")
    assert parsed.adjusted is value
    assert parsed.to_dict()["adjusted"] is value


@pytest.mark.parametrize(
    "extra",
    [
        'native = true\nlanguages = ["rust", "cpp"]\n',
        "native = false\n",
        'languages = ["rust"]\n',
    ],
)
def test_native_and_languages_are_refused_a_package_is_python_only(extra: str) -> None:
    with pytest.raises(ConfigError, match="compiled code is not installed; a package is Python"):
        parse_package_manifest(EXECUTION + extra)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (SOURCE + 'adjusted = "yes"\n', "adjusted must be true or false"),
        (SOURCE + "adjusted = 1\n", "adjusted must be true or false"),
        (EXECUTION + "adjusted = true\n", "adjusted is a field of a dataset package only"),
    ],
)
def test_a_new_key_that_breaks_a_rule_is_refused(text: str, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_package_manifest(text)


# ------------------------------------------------------------------- the checker's manifest


def test_the_checker_reads_adjusted_from_the_parsed_manifest(tmp_path: Path) -> None:
    folder = _base("data", tmp_path)
    report = check.run("data", folder, static=True)
    assert not {"MAN-PARSE", "MAN-ADJUSTED"} & report.rules(), report.text()


def test_the_checker_refuses_a_native_data_source(tmp_path: Path) -> None:
    folder = _base("data", tmp_path)
    pyproject = folder / "pyproject.toml"
    pyproject.write_text(pyproject.read_text() + 'native = true\nlanguages = ["rust"]\n')
    report = check.run("dataset", folder, static=True)
    assert {"MAN-PARSE", "PY-ONLY"} <= report.rules(), report.text()


def test_the_checker_refuses_adjusted_outside_a_data_source(tmp_path: Path) -> None:
    folder = _base("execution", tmp_path)
    pyproject = folder / "pyproject.toml"
    pyproject.write_text(pyproject.read_text() + "adjusted = true\n")
    report = check.run("execution", folder, static=True)
    (finding,) = [f for f in report.findings if f.rule == "MAN-PARSE"]
    assert "adjusted is a field of a dataset package only" in finding.message
