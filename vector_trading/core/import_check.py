"""AST-based safety and import validator for strategy alpha files."""

from pathlib import Path

__all__ = ["check_strategy_file", "check_strategy_source"]


def check_strategy_file(path: str | Path) -> None:
    """Validate strategy file imports and AST against safety rules.

    Args:
        path: Path to the Python alpha strategy file.

    Raises:
        AlphaImportError: If banned modules, syntax errors, or unsafe constructs are found.
    """
    raise NotImplementedError("check_strategy_file is not yet implemented")


def check_strategy_source(source: str) -> None:
    """Validate Python strategy source code against safety rules.

    Args:
        source: Python source code string.

    Raises:
        AlphaImportError: If banned modules or unsafe constructs are found.
    """
    raise NotImplementedError("check_strategy_source is not yet implemented")
