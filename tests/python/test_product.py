"""Tests for ``vector_trading.product``, the product's names in code (Spec 36 section 2)."""

from __future__ import annotations

import ast
from pathlib import Path

from vector_trading import product


def test_the_names() -> None:
    assert product.PRODUCT == "Vector Trading Harness"
    assert product.PROG == "vth"
    assert product.LEGACY_PROG == "pbt"
    assert product.TUI_PROG == "vth-tui"
    assert product.LEGACY_TUI_PROG == "pbt-tui"
    assert product.ALIAS_UNTIL == "0.3.0"
    assert product.REPOSITORY == "EquitySI/vth"
    assert product.LEGACY_REPOSITORIES == ("EquitySI/vector-trading",)


def test_the_module_imports_only_typing() -> None:
    tree = ast.parse(Path(product.__file__).read_text())

    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")

    assert imported <= {"typing", "__future__"}
    assert "typing" in imported
