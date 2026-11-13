"""Alpha combination and blending into unified target weight signals."""

from collections.abc import Callable, Mapping

__all__ = ["combine_alphas"]


def combine_alphas(
    weights: Mapping[str, float],
    normalize: bool = True,
) -> Callable[..., object]:
    """Combine multiple registered alphas into a composite strategy callable."""
    raise NotImplementedError("combine_alphas is not yet implemented")
