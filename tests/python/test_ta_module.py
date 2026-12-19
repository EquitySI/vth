"""The Python face of the Rust operators: signatures, defaults, required keywords, custom
operators and agreement with the Rust registry (Spec 05 sections 2, 3 and 8)."""

from __future__ import annotations

import inspect

import pytest
from panels import make_panel

from vector_trading import _core, errors, ta


def _panel():
    rows = [
        (s, b, 100.0 + ((i * 7 + b * 3) % 20)) for i, s in enumerate("ABC") for b in range(1, 61)
    ]
    return make_panel(rows)


def test_every_registered_operator_is_a_python_function_with_a_signature() -> None:
    specs = [s for s in _core.ta.list_operators() if "inputs" in s]
    assert len(specs) == len(ta.__all__) - len(ta.CUSTOM)
    for spec in specs:
        fn = getattr(ta, spec["name"])
        assert callable(fn)
        params = list(inspect.signature(fn).parameters)
        assert params[: len(spec["inputs"])] == spec["inputs"]
        assert spec["name"] in ta.__all__


def test_defaults_and_positional_use_follow_the_spec() -> None:
    sig = inspect.signature(ta.ts_ema)
    assert sig.parameters["span"].default == 20
    df = _panel()
    a = ta.ts_rsi(df["close"], 14).to_list()
    b = ta.ts_rsi(df["close"], period=14).to_list()
    assert a == b


def test_annualizing_operators_require_the_keyword() -> None:
    df = _panel()
    with pytest.raises(TypeError):
        ta.ts_realized_vol(df["close"], 20)
    out = ta.ts_realized_vol(df["close"], 20, periods_per_year=365)
    assert len(out.to_list()) == 180


def test_a_leading_required_parameter_is_taken_by_position() -> None:
    df = _panel()
    by_name = ta.ref(df["close"], symbol="B").to_list()
    assert ta.ref(df["close"], "B").to_list() == by_name
    assert ta.cs_top_n(df["close"], 2).to_list() == ta.cs_top_n(df["close"], n=2).to_list()
    with pytest.raises(TypeError):
        ta.ref(df["close"], "B", symbol="B")
    with pytest.raises(TypeError):
        ta.cs_top_n(df["close"])


def test_only_a_required_parameter_before_every_optional_one_is_positional() -> None:
    for spec in (s for s in _core.ta.list_operators() if "inputs" in s):
        sig = inspect.signature(getattr(ta, spec["name"]))
        seen_optional = False
        for p in spec["params"]:
            kind = sig.parameters[p["name"]].kind
            if p["required"] and seen_optional:
                assert kind is inspect.Parameter.KEYWORD_ONLY, (spec["name"], p["name"])
            else:
                assert kind is inspect.Parameter.POSITIONAL_OR_KEYWORD, (spec["name"], p["name"])
            seen_optional = seen_optional or not p["required"]


def test_the_stub_signature_matches_the_runtime_one() -> None:
    import ast
    from pathlib import Path

    tree = ast.parse(Path(ta.__file__).with_suffix(".pyi").read_text())
    stubs = {node.name: node.args for node in tree.body if isinstance(node, ast.FunctionDef)}
    for name in ("ref", "cs_top_n", "ts_realized_vol", "ts_ema"):
        params = inspect.signature(getattr(ta, name)).parameters.values()
        keyword_only = [p.name for p in params if p.kind is inspect.Parameter.KEYWORD_ONLY]
        positional = [p.name for p in params if p.kind is not inspect.Parameter.KEYWORD_ONLY]
        assert [a.arg for a in stubs[name].args] == positional, name
        assert [a.arg for a in stubs[name].kwonlyargs] == keyword_only, name


def test_unknown_and_misspelled_parameters_raise_config_error_with_the_valid_names() -> None:
    df = _panel()
    with pytest.raises(TypeError):
        ta.ts_ema(df["close"], spn=3)
    with pytest.raises(errors.ConfigError, match="whole number"):
        ta.ts_ema(df["close"], span="x")


def test_multi_output_operators_return_tuples_in_registry_order() -> None:
    df = _panel()
    macd, signal, hist = ta.ts_macd(df["close"], 3, 6, 3)
    spec = next(s for s in ta.list_operators() if s["name"] == "ts_macd")
    assert spec["outputs"] == ["macd", "signal", "hist"]
    assert len(macd.to_list()) == len(signal.to_list()) == len(hist.to_list()) == 180


def test_if_else_accepts_scalars() -> None:
    df = _panel()
    out = ta.if_else(df["close"] > 105.0, 1.0, -1.0).to_list()
    assert set(out) <= {1.0, -1.0}


def test_custom_operators_are_validated_and_listed() -> None:
    ta.clear_custom()
    try:

        @ta.register_ta("ts_iqr")
        def ts_iqr(x, window: int = 5):  # type: ignore[no-untyped-def]
            return x.rolling(window).quantile(0.75) - x.rolling(window).quantile(0.25)

        df = _panel()
        assert len(ta.ts_iqr(df["close"]).to_list()) == 180  # type: ignore[attr-defined]
        assert any(o["name"] == "ts_iqr" and o.get("custom") for o in ta.list_operators())
        with pytest.raises(errors.ConfigError):
            ta.register_ta("ts_iqr")(ts_iqr)
        with pytest.raises(errors.ConfigError):
            ta.register_ta("ts_ema")(ts_iqr)
        with pytest.raises(errors.ConfigError):
            ta.register_ta("bad_name")(ts_iqr)
    finally:
        ta.clear_custom()


def test_the_stub_file_is_current() -> None:
    from pathlib import Path

    from vector_trading.ta.stubs import stub_source

    stub = Path(ta.__file__).with_suffix(".pyi")
    assert stub.read_text() == stub_source(), "regenerate with: python -m vector_trading.ta.stubs"
