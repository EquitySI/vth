"""Overfitting indicators and rank correlation degradation metrics."""

__all__ = ["compute_overfit_metrics"]


def compute_overfit_metrics(
    train_results: list[object],
    test_results: list[object],
) -> dict[str, float | None]:
    """Compute overfitting indicators such as Spearman rank correlation decay."""
    raise NotImplementedError("compute_overfit_metrics is not yet implemented")
