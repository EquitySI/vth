"""Unit tests verifying strict look-ahead protection and target_context."""

import pytest
from vector_trading import DataFrame, Series, target_context, LookaheadBiasError, CausalityContext


def test_shift_positive():
    s = Series([10.0, 20.0, 30.0, 40.0])
    shifted = s.shift(1)
    assert shifted[0] is None
    assert shifted[1] == 10.0
    assert shifted[2] == 20.0


def test_shift_negative_forbidden_in_signal_phase():
    s = Series([10.0, 20.0, 30.0, 40.0])
    with pytest.raises(LookaheadBiasError) as exc_info:
        _ = s.shift(-1)
    assert "CRITICAL LOOK-AHEAD VIOLATION" in str(exc_info.value)


def test_shift_negative_allowed_in_target_context():
    s = Series([10.0, 20.0, 30.0, 40.0])
    with target_context():
        fwd = s.shift(-1)
        assert fwd[0] == 20.0
        assert fwd[1] == 30.0
        assert fwd[2] == 40.0
        assert fwd[3] is None


def test_bfill_forbidden_in_signal_phase():
    s = Series([10.0, None, 30.0])
    with pytest.raises(LookaheadBiasError):
        _ = s.bfill()
