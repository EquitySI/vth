"""The ``adjusted``, ``native`` and ``languages`` keys of ``[tool.vth]`` (Spec 41 section 5.1),
read by ``manifest.parse_package_manifest`` and by the community checker's manifest step."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from vector_trading.errors import ConfigError
from vector_trading.extensions import check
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
    folder = tmp_path / check._FIXTURE_ENTRY[type_]
    shutil.copytree(check.FIXTURES / "_base" / type_, folder)
    return folder


# ------------------------------------------------------------------------------- the parser


def test_a_manifest_without_the_new_keys_reads_as_before() -> None:
    parsed = parse_package_manifest(SOURCE)
    assert (parsed.adjusted, parsed.native, parsed.languages) == (None, False, ())
    assert set(parsed.to_dict()) == {"kind", "contract_revision", "hosts", "sends", "credentials"}


@pytest.mark.parametrize("value", [True, False])
def test_a_source_declares_whether_its_prices_are_adjusted(value: bool) -> None:
    parsed = parse_package_manifest(SOURCE + f"adjusted = {str(value).lower()}\n")
    assert parsed.adjusted is value
    assert parsed.to_dict()["adjusted"] is value


def test_a_native_package_names_its_languages() -> None:
    parsed = parse_package_manifest(EXECUTION + 'native = true\nlanguages = ["rust", "cpp"]\n')
    assert (parsed.native, parsed.languages) == (True, ("rust", "cpp"))
    assert parsed.to_dict()["native"] is True
    assert parsed.to_dict()["languages"] == ["rust", "cpp"]


def test_native_false_is_the_default_and_is_not_written() -> None:
    parsed = parse_package_manifest(EXECUTION + "native = false\n")
    assert parsed.native is False
    assert "native" not in parsed.to_dict() and "languages" not in parsed.to_dict()


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (SOURCE + 'adjusted = "yes"\n', "adjusted must be true or false"),
        (SOURCE + "adjusted = 1\n", "adjusted must be true or false"),
        (EXECUTION + "adjusted = true\n", "adjusted is a field of a source only"),
        (EXECUTION + 'native = "true"\n', "native must be true or false"),
        (EXECUTION + "native = true\n", "names at least one language"),
        (EXECUTION + "native = true\nlanguages = []\n", "names at least one language"),
        (EXECUTION + 'languages = ["rust"]\n', "languages needs native = true"),
        (EXECUTION + 'native = true\nlanguages = ["Rust"]\n', "not allowed"),
        (EXECUTION + 'native = true\nlanguages = ["rust", "rust"]\n', "repeats"),
        (EXECUTION + 'native = true\nlanguages = "rust"\n', "must be a list"),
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


def test_the_checker_accepts_a_native_data_source(tmp_path: Path) -> None:
    folder = _base("data", tmp_path)
    pyproject = folder / "pyproject.toml"
    pyproject.write_text(pyproject.read_text() + 'native = true\nlanguages = ["rust"]\n')
    report = check.run("data", folder, static=True)
    assert "MAN-PARSE" not in report.rules(), report.text()


def test_the_checker_refuses_adjusted_outside_a_data_source(tmp_path: Path) -> None:
    folder = _base("execution", tmp_path)
    pyproject = folder / "pyproject.toml"
    pyproject.write_text(pyproject.read_text() + "adjusted = true\n")
    report = check.run("execution", folder, static=True)
    (finding,) = [f for f in report.findings if f.rule == "MAN-PARSE"]
    assert "adjusted is a field of a source only" in finding.message
