"""The help text of ``vth data sample`` (Spec 13): it says what ``generate_sample`` writes."""

from __future__ import annotations

from vector_trading.cli.main import root_command


def test_the_sample_help_describes_the_synthetic_panel() -> None:
    sample = root_command().commands["data"].commands["sample"]  # type: ignore[attr-defined]
    assert sample.help == (
        "Write the seeded synthetic sample panel (geometric random walks, volatility regimes)."
    )
    assert "fictional" not in sample.help
