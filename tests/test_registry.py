"""Unit tests for @register_alpha reflection and registry."""

from vector_trading import DataFrame, Series, get_alpha, list_alphas, register_alpha


def test_register_alpha_reflection():
    @register_alpha(
        name="test_reflection_alpha", description="Testing automated parameter introspection"
    )
    def my_alpha(df: DataFrame, fast: int = 10, slow: int = 30, threshold: float = 0.05) -> Series:
        return df["close"] * 0.0

    meta = get_alpha("test_reflection_alpha")
    assert meta.name == "test_reflection_alpha"
    assert meta.description == "Testing automated parameter introspection"
    assert meta.default_params == {"fast": 10, "slow": 30, "threshold": 0.05}
    assert meta.param_types["fast"] is int
    assert meta.param_types["slow"] is int
    assert meta.param_types["threshold"] is float

    alphas_list = list_alphas()
    names = [a["name"] for a in alphas_list]
    assert "test_reflection_alpha" in names
