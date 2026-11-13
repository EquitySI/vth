"""Panel schema constants, column names, and structural validation."""

__all__ = [
    "COL_ADJ_FACTOR",
    "COL_CLOSE",
    "COL_DATETIME",
    "COL_HIGH",
    "COL_LOW",
    "COL_OPEN",
    "COL_PRICE",
    "COL_PRICE_TIME",
    "COL_RAW_WEIGHT",
    "COL_RULE",
    "COL_SYMBOL",
    "COL_TARGET_WEIGHT",
    "COL_VOLUME",
    "REQUIRED_COLUMNS",
    "validate_panel",
]

COL_DATETIME: str = "datetime"
COL_SYMBOL: str = "symbol"
COL_OPEN: str = "open"
COL_HIGH: str = "high"
COL_LOW: str = "low"
COL_CLOSE: str = "close"
COL_VOLUME: str = "volume"
COL_ADJ_FACTOR: str = "adj_factor"

# Positions frame export columns (Spec 03 §4)
COL_RAW_WEIGHT: str = "raw_weight"
COL_TARGET_WEIGHT: str = "target_weight"
COL_PRICE: str = "price"
COL_PRICE_TIME: str = "price_time"
COL_RULE: str = "rule"

REQUIRED_COLUMNS: tuple[str, ...] = (
    COL_DATETIME,
    COL_SYMBOL,
    COL_OPEN,
    COL_HIGH,
    COL_LOW,
    COL_CLOSE,
    COL_VOLUME,
)


def validate_panel(df: object) -> None:
    """Validate that a DataFrame conforms to the bar panel schema and invariants.

    Args:
        df: The DataFrame or Polars frame to validate.

    Raises:
        DataError: If required columns are missing, data types are invalid,
            or required column values contain nulls.
        NotImplementedError: Skeleton body awaiting full validation implementation.
    """
    raise NotImplementedError("validate_panel is not yet implemented")
