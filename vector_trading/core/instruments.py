"""Per-symbol metadata, trading filters, and lot-size overrides."""

from dataclasses import dataclass
from pathlib import Path

__all__ = ["SymbolRules", "load_instruments"]


@dataclass(frozen=True)
class SymbolRules:
    """Per-symbol exchange rules and overrides from an instruments table."""

    symbol: str
    sector: str | None = None
    lot_size: float | None = None
    min_qty: float | None = None
    min_notional: float | None = None
    tick_size: float | None = None


def load_instruments(path: str | Path) -> dict[str, SymbolRules]:
    """Load per-symbol rules and metadata from CSV or Parquet."""
    raise NotImplementedError("load_instruments is not yet implemented")
