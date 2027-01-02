"""The answers of the proved model of the limits (``proofs/lean/Caps``), without Lean."""

from __future__ import annotations

from logic import caps_cases, saved


def test_saved_caps_answers() -> None:
    """The real code answers as the proved model did."""
    with caps_cases.answers() as answer:
        for case, expected in saved.answers("caps"):
            got = answer(case)
            assert got == expected, f"{case}, expected {expected}, got {got}. {saved.ADVICE}"


def test_saved_tight_answers() -> None:
    """The same for an order with the two limits of an execution profile."""
    with caps_cases.answers() as answer:
        for case, expected in saved.answers("tight"):
            got = answer(case)
            assert got == expected, f"{case}, expected {expected}, got {got}. {saved.ADVICE}"
