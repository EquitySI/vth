"""Blocked operations and the causality guard (Spec 04, sections 8 and 9)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import pytest
from panels import two_symbols, values

pytest.importorskip(
    "vector_trading._core", reason="the Rust extension is not built (see crates/vt-py)"
)

from vector_trading import _core
from vector_trading._core import errors


@pytest.mark.parametrize(
    ("call", "advice"),
    [
        (lambda df: df.apply(lambda x: x), "Python-level loops are disabled"),
        (lambda df: df["close"].apply(abs), "Python-level loops are disabled"),
        (lambda df: df["close"].map(abs), "Python-level loops are disabled"),
        (lambda df: df.iterrows(), "Python-level loops are disabled"),
        (lambda df: df.itertuples(), "Python-level loops are disabled"),
        (lambda df: iter(df["close"]), "Python-level loops are disabled"),
        (lambda df: iter(df), "Python-level loops are disabled"),
        (lambda df: df[df["close"] > 1], "Row filtering breaks panel alignment"),
        (lambda df: df.filter("x"), "Row filtering breaks panel alignment"),
        (lambda df: df.query("close > 1"), "Row filtering breaks panel alignment"),
        (lambda df: df.groupby("symbol"), r"ta\.cs_\*"),
        (lambda df: df.sort_values("close"), "always sorted by symbol and datetime"),
        (lambda df: df.sort(), "always sorted by symbol and datetime"),
        (lambda df: df.merge(df), "one panel"),
        (lambda df: df.join(df), "one panel"),
        (lambda df: df["close"].sum(), "Whole-column statistics"),
        (lambda df: df["close"].mean(), "Whole-column statistics"),
        (lambda df: df["close"].std(), "Whole-column statistics"),
        (lambda df: df["close"].min(), "Whole-column statistics"),
        (lambda df: df["close"].max(), "Whole-column statistics"),
        (lambda df: df["close"].median(), "Whole-column statistics"),
        (lambda df: df["close"].quantile(0.5), "Whole-column statistics"),
        (lambda df: df["close"].iloc, "Positional access is disabled"),
        (lambda df: df["close"].loc, "Positional access is disabled"),
        (lambda df: df.iloc, "Positional access is disabled"),
        (lambda df: df.loc, "Positional access is disabled"),
        (lambda df: df["close"][0], "Positional access is disabled"),
        (lambda df: df["close"].__array__(), "Python-level loops are disabled"),
    ],
)
def test_every_blocked_call_raises_banned_method_error_with_advice(
    call: Callable[[_core.DataFrame], object], advice: str
) -> None:
    with pytest.raises(errors.BannedMethodError, match=advice):
        call(two_symbols())


def test_banned_method_error_is_an_alpha_error() -> None:
    assert issubclass(errors.BannedMethodError, errors.AlphaError)
    assert issubclass(errors.AlphaError, errors.VectorTradingError)


def test_shift_minus_one_raises_outside_target_context_and_works_inside() -> None:
    c = two_symbols()["close"]
    with pytest.raises(errors.LookaheadBiasError, match="target_context"):
        c.shift(-1)
    with _core.target_context():
        assert values(c.shift(-1)) == [2.0, 3.0, None, 20.0, 30.0, None]
    with pytest.raises(errors.LookaheadBiasError):
        c.shift(-1)


def test_bfill_needs_target_context() -> None:
    c = two_symbols()["close"]
    holes = c.where(c != 2)
    with pytest.raises(errors.LookaheadBiasError):
        holes.bfill()
    with _core.target_context():
        assert values(holes.bfill())[:3] == [1.0, 3.0, 3.0]


def test_target_context_nests() -> None:
    c = two_symbols()["close"]
    with _core.target_context():
        with _core.target_context():
            c.shift(-1)
        c.shift(-1)
    with pytest.raises(errors.LookaheadBiasError):
        c.shift(-1)


def test_target_context_raises_during_alpha_evaluation() -> None:
    with _core._alpha_eval(), pytest.raises(errors.LookaheadBiasError), _core.target_context():
        pass


def test_inspection_methods_are_banned_during_alpha_evaluation() -> None:
    df = two_symbols()
    close = df["close"]
    inspections: list[Callable[..., Any]] = [
        close.to_list,
        close.head,
        close.tail,
        close.to_polars,
        df.head,
        df.tail,
        df.to_polars,
        df.slice_time,
    ]
    for inspect in inspections:
        if inspect.__name__ == "to_polars":
            with pytest.raises(errors.ConfigError):  # allowed, but needs the interop feature
                inspect()
        else:
            inspect()
    with _core._alpha_eval():
        for inspect in inspections:
            with pytest.raises(errors.BannedMethodError):
                inspect()
        assert (close.name, close.dtype, len(close)) == ("close", "Float64", 6)
        assert df.shape == (6, 7)


def test_to_polars_is_banned_before_it_is_unavailable() -> None:
    close = two_symbols()["close"]
    with _core._alpha_eval(), pytest.raises(errors.BannedMethodError):
        close.to_polars()
    with pytest.raises(errors.ConfigError):
        close.to_polars()


def test_guard_flags_are_isolated_between_threads() -> None:
    close = two_symbols()["close"]
    barrier = threading.Barrier(2)
    outcomes: dict[str, str] = {}

    def forward_thread() -> None:
        with _core.target_context():
            barrier.wait()
            barrier.wait()
            close.shift(-1)
            outcomes["forward"] = "ok"

    def eval_thread() -> None:
        barrier.wait()
        with _core._alpha_eval():
            barrier.wait()
            try:
                close.to_list()
            except errors.BannedMethodError:
                outcomes["eval"] = "banned"
            try:
                close.shift(-1)
            except errors.LookaheadBiasError:
                outcomes["eval_forward"] = "lookahead"

    threads = [threading.Thread(target=forward_thread), threading.Thread(target=eval_thread)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert outcomes == {"forward": "ok", "eval": "banned", "eval_forward": "lookahead"}
    close.to_list()
    with pytest.raises(errors.LookaheadBiasError):
        close.shift(-1)


def test_two_threads_evaluating_alphas_at_once_do_not_interfere() -> None:
    close = two_symbols()["close"]
    failures: list[str] = []

    def work(banned_expected: bool) -> None:
        for _ in range(200):
            if banned_expected:
                with _core._alpha_eval():
                    try:
                        close.to_list()
                        failures.append("to_list allowed during evaluation")
                    except errors.BannedMethodError:
                        pass
            else:
                close.to_list()

    threads = [threading.Thread(target=work, args=(i % 2 == 0,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failures == []
