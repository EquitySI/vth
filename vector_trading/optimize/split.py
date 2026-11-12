"""Train/test panel splitting with optional embargo period."""

__all__ = ["train_test_split"]


def train_test_split(
    df: object,
    train_ratio: float = 0.7,
    embargo_bars: int = 0,
) -> tuple[object, object]:
    """Split a bar panel into chronological train and test subsets with embargo."""
    raise NotImplementedError("train_test_split is not yet implemented")
