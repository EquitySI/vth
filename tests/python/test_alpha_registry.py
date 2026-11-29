"""The alpha registry rules of Spec 11 section 2 (issue 356).

One test per row of the section 2 table: the name format, a duplicate naming both files (and the
same file loaded again replacing its entry), a parameter without a default or a usable type,
``bind()`` with an unknown name, the CLI string conversions and a failed conversion, and the
decorator returning the original function.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading.errors import AlphaError, ConfigError, DuplicateAlphaError
from vector_trading.host import registry
from vector_trading.host.registry import ParamSpec, get_alpha, load_file, register_alpha


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    registry.clear()
    yield
    registry.clear()


def _echo(df: Any, **params: Any) -> dict[str, Any]:
    return {"df": df, **params}


def _plain(df: Any, w: float = 1.0) -> Any:
    return df


def _spec(*params: ParamSpec) -> registry.AlphaSpec:
    return registry.AlphaSpec(name="echo", description="", fn=_echo, params=list(params))


# -- the name format ^[a-z][a-z0-9_]*$ -------------------------------------------------------------


@pytest.mark.parametrize("name", ["a", "x1", "mom_20", "a_"])
def test_a_name_of_the_spec_format_registers(name: str) -> None:
    register_alpha(name)(_plain)
    assert get_alpha(name).name == name


@pytest.mark.parametrize("name", ["", "Mom", "1abc", "_x", "mom-20", "mom 20", "é"])
def test_a_name_outside_the_format_is_refused(name: str) -> None:
    with pytest.raises(ConfigError, match="is invalid"):
        register_alpha(name)(_plain)


# -- duplicates ----------------------------------------------------------------------------------

ONE = """
from vector_trading import register_alpha


@register_alpha("twin")
def twin(df, w: float = 1.0):
    return df
"""


def test_a_duplicate_names_both_source_files(tmp_path: Path) -> None:
    first = tmp_path / "first.py"
    second = tmp_path / "second.py"
    first.write_text(ONE)
    second.write_text(ONE)
    load_file(first)
    with pytest.raises(DuplicateAlphaError) as caught:
        load_file(second)
    assert str(first) in str(caught.value)
    assert str(second) in str(caught.value)
    assert get_alpha("twin").file == str(first)


def test_loading_the_same_file_again_replaces_its_entry(tmp_path: Path) -> None:
    path = tmp_path / "twin.py"
    path.write_text(ONE)
    load_file(path)
    path.write_text(ONE.replace("w: float = 1.0", "w: float = 2.0"))
    load_file(path)
    assert get_alpha("twin").defaults == {"w": 2.0}


def test_two_alphas_of_one_name_in_one_file_name_the_file(tmp_path: Path) -> None:
    path = tmp_path / "pair.py"
    path.write_text(ONE + ONE.replace("def twin", "def twin_again"))
    with pytest.raises(DuplicateAlphaError, match=str(path)):
        load_file(path)


def test_a_duplicate_registered_by_imports_names_both_files() -> None:
    register_alpha("dup")(_plain)
    elsewhere: dict[str, Any] = {}
    exec(compile("def other(df):\n    return df\n", "elsewhere.py", "exec"), elsewhere)  # noqa: S102
    with pytest.raises(DuplicateAlphaError) as caught:
        register_alpha("dup")(elsewhere["other"])
    assert __file__ in str(caught.value)
    assert "elsewhere.py" in str(caught.value)


def test_registering_again_from_the_same_file_replaces_the_entry() -> None:
    register_alpha("again")(_plain)

    def _plain_again(df: Any, w: float = 2.0) -> Any:
        return df

    register_alpha("again")(_plain_again)
    assert get_alpha("again").defaults == {"w": 2.0}


# -- parameters ----------------------------------------------------------------------------------


def test_a_parameter_without_a_default_is_an_alpha_error_naming_it() -> None:
    def alpha(df: Any, window: int) -> Any:
        return df

    with pytest.raises(AlphaError, match="'window'"):
        register_alpha("needs_default")(alpha)


def test_a_parameter_without_a_usable_type_is_an_alpha_error_naming_it() -> None:
    def alpha(df: Any, weights: Any = None) -> Any:
        return df

    with pytest.raises(AlphaError, match="'weights'"):
        register_alpha("needs_type")(alpha)


def test_a_file_whose_parameter_has_no_default_fails_with_alpha_error(tmp_path: Path) -> None:
    path = tmp_path / "nodefault.py"
    path.write_text(ONE.replace("w: float = 1.0", "w: float"))
    with pytest.raises(AlphaError, match="'w'"):
        load_file(path)


def test_the_decorator_returns_the_original_function() -> None:
    assert register_alpha("same")(_plain) is _plain


# -- bind() --------------------------------------------------------------------------------------


def test_bind_with_no_overrides_calls_with_the_defaults() -> None:
    spec = _spec(ParamSpec("n", "int", 5), ParamSpec("on", "bool", False))
    assert spec.bind()("DF") == {"df": "DF", "n": 5, "on": False}


def test_bind_with_an_unknown_parameter_lists_the_valid_names() -> None:
    spec = _spec(ParamSpec("fast", "int", 5), ParamSpec("slow", "int", 20))
    with pytest.raises(AlphaError) as caught:
        spec.bind(medium=10)
    assert "medium" in str(caught.value)
    assert "fast" in str(caught.value) and "slow" in str(caught.value)


@pytest.mark.parametrize(
    ("kind", "default", "given", "expected"),
    [
        ("int", 1, "12", 12),
        ("float", 1.0, "0.5", 0.5),
        ("float", 1.0, "3", 3.0),
        ("bool", False, "true", True),
        ("bool", True, "false", False),
        ("bool", False, "True", True),
        ("str", "a", "12", "12"),
        ("int", 1, 7, 7),
        ("float", 1.0, 2, 2.0),
        ("bool", False, True, True),
    ],
)
def test_bind_converts_by_the_declared_type(
    kind: str, default: Any, given: Any, expected: Any
) -> None:
    out = _spec(ParamSpec("p", kind, default)).bind(p=given)("DF")
    assert out["p"] == expected
    assert type(out["p"]) is type(expected)


def test_bind_converts_a_choice_from_its_text() -> None:
    spec = _spec(ParamSpec("mode", "choice", 1, (1, 2)))
    assert spec.bind(mode="2")("DF")["mode"] == 2


@pytest.mark.parametrize(
    ("kind", "default", "given"),
    [
        ("int", 1, "twelve"),
        ("int", 1, "1.5"),
        ("float", 1.0, "half"),
        ("bool", False, "maybe"),
        ("int", 1, True),
        ("bool", False, 1),
    ],
)
def test_a_failed_conversion_is_a_config_error(kind: str, default: Any, given: Any) -> None:
    with pytest.raises(ConfigError, match="'p'"):
        _spec(ParamSpec("p", kind, default)).bind(p=given)


def test_a_choice_outside_its_values_is_a_config_error() -> None:
    with pytest.raises(ConfigError, match="'mode'"):
        _spec(ParamSpec("mode", "choice", "a", ("a", "b"))).bind(mode="c")


def test_bind_on_a_registered_alpha_as_the_blend_playbook_calls_it() -> None:
    def plain(df: Any, n: int = 3) -> Any:
        return {"df": df, "n": n}

    register_alpha("plain_alpha")(plain)
    assert get_alpha("plain_alpha").bind()("DF") == {"df": "DF", "n": 3}
    assert get_alpha("plain_alpha").bind(n="4")("DF") == {"df": "DF", "n": 4}
