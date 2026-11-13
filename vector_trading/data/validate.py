"""Data validation suite for bar panels and instruments tables."""

from pathlib import Path

__all__ = ["validate_dataset"]


def validate_dataset(path: str | Path) -> None:
    """Validate dataset structure, schema, invariants, and null checks."""
    raise NotImplementedError("validate_dataset is not yet implemented")
