"""Market data panel loader with schema validation and sorting."""

from pathlib import Path

__all__ = ["load_data"]


def load_data(path: str | Path, profile: object | None = None) -> object:
    """Load a bar panel from Parquet or CSV into a validated DataFrame.

    Args:
        path: File path to the panel data.
        profile: Optional market profile to apply for calendar/time conversions.

    Returns:
        A validated DataFrame sorted by (symbol, datetime).

    Raises:
        DataError: If the file does not exist or fails schema validation.
    """
    raise NotImplementedError("load_data is not yet implemented")
