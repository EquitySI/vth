"""The look-ahead check sends a plain-import module only as the text its running body came from
(Spec 06 section 3.5): a module file changed after the import, in a constant, a default, a helper
or an operator's module, is refused and never passes; so is a function registered outside its
module's body, a module run by a rewriting loader and one run from a stale ``.pyc``."""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import py_compile
import sys
import types
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("vector_trading._core", reason="needs the extension module (pip install -e .)")

from vector_trading import register_alpha, ta
from vector_trading.errors import ConfigError
from vector_trading.host import registry
from vector_trading.services import check as check_service
from vector_trading.services import check_process
from vector_trading.services import data as data_service
from vector_trading.services.settings import Settings, load_settings

BODY = sys._getframe(0).f_code  # this module's own body, which pytest rewrote

# The weights read the frame length while LEAK is true: a leak the check must see.
CONSTANT = (
    "from vector_trading import register_alpha\n\n"
    "LEAK = True\n\n\n"
    "@register_alpha(name='{name}')\n"
    "def leaky(df):\n"
    "    if LEAK:\n"
    "        return df['close'] * 0.0 + float(len(df))\n"
    "    return df['close'] * 0.0\n"
)
DEFAULT = (
    "from vector_trading import register_alpha\n\n\n"
    "@register_alpha(name='{name}')\n"
    "def leaky(df, leak: bool = True):\n"
    "    if leak:\n"
    "        return df['close'] * 0.0 + float(len(df))\n"
    "    return df['close'] * 0.0\n"
)
HELPER = (
    "from vector_trading import register_alpha\n\n\n"
    "def leak():\n"
    "    return True\n\n\n"
    "@register_alpha(name='{name}')\n"
    "def leaky(df):\n"
    "    if leak():\n"
    "        return df['close'] * 0.0 + float(len(df))\n"
    "    return df['close'] * 0.0\n"
)
OPERATOR = (
    "from vector_trading import ta\n\n"
    "LEAK = True\n\n\n"
    "@ta.register_ta('{op}')\n"
    "def ts_leak(x):\n"
    "    if LEAK:\n"
    "        return x * 0.0 + float(len(x))\n"
    "    return x * 0.0\n"
)
FLIPS = {
    "a module constant": (CONSTANT, "LEAK = True", "LEAK = False"),
    "a default value": (DEFAULT, "leak: bool = True", "leak: bool = False"),
    "a helper function": (HELPER, "    return True", "    return False"),
}
LATER = (
    "from vector_trading import DataFrame, Series\n\n\n"
    "def later(df: DataFrame) -> Series:\n"
    "    return df['close'] * 0.0\n"
)


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    yield
    ta.clear_custom()
    registry.clear()


@pytest.fixture
def settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    (tmp_path / "alphas").mkdir()
    settings = load_settings({"VT_HOME": str(tmp_path)}).ensure()
    data_service.generate_sample(settings, symbols=2, bars_per_symbol=300)
    monkeypatch.setenv("VT_HOME", str(tmp_path))
    for key in ("VT_DATA_DIR", "VT_ALPHAS_DIR", "VT_PROFILES_DIR", "VT_DB_PATH"):
        monkeypatch.delenv(key, raising=False)
    return settings


@pytest.fixture
def modules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Path]]:
    """``write(text) -> path`` of a new module on ``sys.path``; ``path.stem`` is its name."""
    folder = tmp_path / "plain"
    folder.mkdir()
    monkeypatch.syspath_prepend(str(folder))
    made: list[str] = []

    def write(text: str) -> Path:
        name = f"proof_{uuid.uuid4().hex[:10]}"
        path = folder / f"{name}.py"
        path.write_text(text)
        made.append(name)
        return path

    yield write
    for name in made:
        sys.modules.pop(name, None)


def _check(settings: Settings, alpha: str) -> Any:
    return check_service.run_check(settings, {"alpha": alpha, "dataset": "sample_panel"})


# ---- a module file changed after the import -------------------------------------------------


@pytest.mark.parametrize("what", list(FLIPS))
def test_the_loaded_leak_fails_the_check(
    what: str, settings: Settings, modules: Callable[..., Path]
) -> None:
    text = FLIPS[what][0].format(name="leaky")
    importlib.import_module(modules(text).stem)

    assert _check(settings, "leaky").prefix_status == "FAIL"


@pytest.mark.parametrize("what", list(FLIPS))
def test_a_file_changed_only_in_one_value_after_the_import_never_passes(
    what: str, settings: Settings, modules: Callable[..., Path]
) -> None:
    template, old, new = FLIPS[what]
    path = modules(template.format(name="leaky"))
    importlib.import_module(path.stem)
    path.write_text(template.format(name="leaky").replace(old, new))  # the loaded code still leaks

    with pytest.raises(ConfigError, match="changed since it was imported"):
        _check(settings, "leaky")


def test_an_operator_module_changed_after_the_import_never_passes(
    settings: Settings, modules: Callable[..., Path]
) -> None:
    op = f"ts_leak_{uuid.uuid4().hex[:6]}"
    path = modules(OPERATOR.format(op=op))
    importlib.import_module(path.stem)
    user = modules(
        f"from vector_trading import register_alpha, ta\n\n\n"
        f"@register_alpha(name='uses_leak')\n"
        f"def uses_leak(df):\n"
        f"    return ta.{op}(df['close'])\n"
    )
    importlib.import_module(user.stem)
    assert _check(settings, "uses_leak").prefix_status == "FAIL"  # unchanged: the leak is seen

    path.write_text(OPERATOR.format(op=op).replace("LEAK = True", "LEAK = False"))

    with pytest.raises(ConfigError, match="changed since it was imported"):
        _check(settings, "uses_leak")


def test_a_reloaded_module_is_checked_as_its_new_text(
    settings: Settings, modules: Callable[..., Path]
) -> None:
    from vector_trading import module_proof

    text = CONSTANT.format(name="leaky")
    path = modules(text)
    module = importlib.import_module(path.stem)
    first = module.leaky
    flipped = text.replace("LEAK = True", "LEAK = False")
    path.write_text(flipped)

    importlib.reload(module)

    assert module.leaky is not first
    assert module_proof.proven_text(first) == (text, "")  # the old function keeps its own text
    assert module_proof.proven_text(module.leaky) == (flipped, "")
    assert _check(settings, "leaky").prefix_status == "PASS"  # the reloaded code is causal


def test_two_bodies_of_one_module_name_are_never_mixed(
    settings: Settings, modules: Callable[..., Path]
) -> None:
    text = CONSTANT.format(name="first_body")
    path = modules(text)
    importlib.import_module(path.stem)
    sys.modules.pop(path.stem)
    path.write_text(CONSTANT.format(name="second_body").replace("LEAK = True", "LEAK = False"))
    importlib.import_module(path.stem)  # a second module object of the same name

    assert _check(settings, "second_body").prefix_status == "PASS"
    with pytest.raises(ConfigError, match="two versions of its module"):
        check_process.build_request(registry.get_alpha("first_body"))


# ---- file forms Python's import reads: CRLF, a byte order mark, a coding cookie --------------

CORRECT = (
    "from vector_trading import register_alpha, ta\n\n\n"
    "@register_alpha(name='{name}')\n"
    "def ok(df, span: int = 5):\n"
    "    return (df['close'] > ta.ts_sma(df['close'], span)) * 1.0\n"
)
NOTE = "NOTE = 'café'\n"  # non-ASCII text in each form
FORMS: dict[str, Callable[[str], bytes]] = {
    "CRLF line endings": lambda text: (NOTE + text).replace("\n", "\r\n").encode("utf-8"),
    "a UTF-8 byte order mark": lambda text: b"\xef\xbb\xbf" + (NOTE + text).encode("utf-8"),
    "a latin-1 coding cookie": lambda text: ("# -*- coding: latin-1 -*-\n" + NOTE + text).encode(
        "latin-1"
    ),
}


def _module_in(form: str, text: str, modules: Callable[..., Path]) -> Path:
    path = modules("")
    path.write_bytes(FORMS[form](text))
    return path


@pytest.mark.parametrize("form", list(FORMS))
def test_a_correct_module_in_each_file_form_passes(
    form: str, settings: Settings, modules: Callable[..., Path]
) -> None:
    importlib.import_module(_module_in(form, CORRECT.format(name="correct_form"), modules).stem)

    assert _check(settings, "correct_form").prefix_status == "PASS"


@pytest.mark.parametrize("form", list(FORMS))
def test_a_leak_in_each_file_form_fails(
    form: str, settings: Settings, modules: Callable[..., Path]
) -> None:
    importlib.import_module(_module_in(form, CONSTANT.format(name="leaky_form"), modules).stem)

    assert _check(settings, "leaky_form").prefix_status == "FAIL"


@pytest.mark.parametrize("form", list(FORMS))
def test_a_file_in_each_form_changed_after_the_import_is_refused(
    form: str, settings: Settings, modules: Callable[..., Path]
) -> None:
    text = CONSTANT.format(name="leaky_form")
    path = _module_in(form, text, modules)
    importlib.import_module(path.stem)
    path.write_bytes(FORMS[form](text.replace("LEAK = True", "LEAK = False")))

    with pytest.raises(ConfigError, match="changed since it was imported"):
        _check(settings, "leaky_form")


@pytest.mark.parametrize("form", list(FORMS))
def test_a_module_in_each_form_that_pytest_rewrote_is_proven_and_passes(
    form: str,
    settings: Settings,
    modules: Callable[..., Path],
    pytestconfig: pytest.Config,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from _pytest.assertion.rewrite import AssertionRewritingHook

    from vector_trading import module_proof

    path = _module_in(form, "assert NOTE\n" + CORRECT.format(name="rewritten_form"), modules)
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    hook = AssertionRewritingHook(pytestconfig)
    hook.mark_rewrite(path.stem)
    spec = hook.find_spec(path.stem)
    assert spec is not None and spec.loader is hook
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    hook.exec_module(module)
    data = path.read_bytes()

    assert module_proof.proven_text(module.ok) == (importlib.util.decode_source(data), "")
    assert compile(data, str(path), "exec", dont_inherit=True) != module_proof._pytest_code(
        data, str(path)
    )  # the proof came through pytest's rewrite
    assert _check(settings, "rewritten_form").prefix_status == "PASS"


# ---- a function registered outside its module's body ----------------------------------------

NOT_RECORDED = "it must be registered while its module is imported"


def test_a_function_registered_after_its_module_ran_is_refused(
    settings: Settings, modules: Callable[..., Path]
) -> None:
    module = importlib.import_module(modules(LATER).stem)
    register_alpha(name="later")(module.later)  # a factory or a later call, not the body

    with pytest.raises(ConfigError, match=NOT_RECORDED):
        _check(settings, "later")


def test_a_function_registered_by_another_modules_body_is_refused(
    settings: Settings, modules: Callable[..., Path]
) -> None:
    owner = modules(LATER).stem
    importlib.import_module(
        modules(
            f"from vector_trading import register_alpha\n"
            f"import {owner}\n\n"
            f"register_alpha(name='elsewhere')({owner}.later)\n"
        ).stem
    )

    with pytest.raises(ConfigError, match=NOT_RECORDED):
        _check(settings, "elsewhere")


def test_an_operator_registered_after_its_module_ran_is_refused(
    settings: Settings, modules: Callable[..., Path]
) -> None:
    op = f"ts_late_{uuid.uuid4().hex[:6]}"
    module = importlib.import_module(modules("def late(x):\n    return x * 0.0\n").stem)
    ta.register_ta(op)(module.late)
    importlib.import_module(
        modules(
            f"from vector_trading import register_alpha, ta\n\n\n"
            f"@register_alpha(name='uses_late')\n"
            f"def uses_late(df):\n"
            f"    return ta.{op}(df['close'])\n"
        ).stem
    )

    with pytest.raises(ConfigError, match=NOT_RECORDED):
        _check(settings, "uses_late")


# ---- loaders: pytest's rewrite, another rewriting loader, a stale .pyc ----------------------


def test_a_module_pytest_rewrote_is_proven_with_pytests_rewrite() -> None:
    from vector_trading import module_proof

    data = Path(__file__).read_bytes()

    assert compile(data, __file__, "exec", dont_inherit=True) != BODY  # pytest rewrote it
    assert module_proof._pytest_code(data, __file__) == BODY
    assert module_proof._text_of(__file__, BODY, globals()) == (data.decode(), "")


def test_pytests_rewrite_that_does_not_match_is_no_proof(tmp_path: Path) -> None:
    from _pytest.assertion.rewrite import AssertionRewritingHook

    from vector_trading import module_proof

    other = tmp_path / "other.py"
    other.write_text("X = 1\nassert X\n")
    scope = {"__loader__": object.__new__(AssertionRewritingHook)}

    text, reason = module_proof._text_of(str(other), BODY, scope)

    assert text is None and "is not the text its module ran" in reason


class _Rewriting(importlib.abc.Loader):
    """Runs a module's file with every ``LEAK = False`` made ``LEAK = True``."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def create_module(self, spec: Any) -> None:
        return None

    def exec_module(self, module: types.ModuleType) -> None:
        text = self.path.read_text().replace("LEAK = False", "LEAK = True")
        exec(compile(text, str(self.path), "exec", dont_inherit=True), module.__dict__)  # noqa: S102


def test_a_module_run_by_a_rewriting_loader_is_refused(
    settings: Settings, modules: Callable[..., Path]
) -> None:
    path = modules(CONSTANT.format(name="rewritten").replace("LEAK = True", "LEAK = False"))
    spec = importlib.util.spec_from_file_location(path.stem, path, loader=_Rewriting(path))
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    spec.loader.exec_module(module)

    with pytest.raises(ConfigError, match="is not the text its module ran"):
        _check(settings, "rewritten")


def test_a_module_run_from_a_stale_pyc_is_refused(
    settings: Settings, modules: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    path = modules(CONSTANT.format(name="stale"))
    py_compile.compile(
        str(path), invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH, doraise=True
    )
    path.write_text(CONSTANT.format(name="stale").replace("LEAK = True", "LEAK = False"))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    importlib.invalidate_caches()
    importlib.import_module(path.stem)  # runs the unchecked .pyc: LEAK is True

    with pytest.raises(ConfigError, match="is not the text its module ran"):
        _check(settings, "stale")


def test_recording_never_makes_a_registration_fail(
    settings: Settings, modules: Callable[..., Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    from vector_trading import module_proof

    def broken(*_args: Any) -> Any:
        raise RuntimeError("cannot read")

    monkeypatch.setattr(module_proof, "_text_of", broken)

    module = importlib.import_module(modules(CONSTANT.format(name="unrecorded")).stem)

    assert registry.get_alpha("unrecorded").fn is module.leaky  # registered all the same
    with pytest.raises(ConfigError, match=NOT_RECORDED):
        _check(settings, "unrecorded")


def test_a_refused_alpha_does_not_stop_the_check_of_another(
    settings: Settings, modules: Callable[..., Path]
) -> None:
    module = importlib.import_module(modules(LATER).stem)
    register_alpha(name="later")(module.later)  # refused in a fresh process
    importlib.import_module(modules(CONSTANT.format(name="leaky")).stem)

    assert _check(settings, "leaky").prefix_status == "FAIL"
    with pytest.raises(ConfigError, match=NOT_RECORDED):
        _check(settings, "later")
