"""Tests for ``vector_trading.product``, the product's names in code (Spec 36 section 2)."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from vector_trading import product

ROOT = Path(__file__).resolve().parents[2]


def test_the_names() -> None:
    assert product.PRODUCT == "Vector Trading Harness"
    assert product.PROG == "vth"
    assert product.LEGACY_PROG == "pbt"
    assert product.TUI_PROG == "vth-tui"
    assert product.LEGACY_TUI_PROG == "pbt-tui"
    assert product.ALIAS_UNTIL == "0.3.0"
    assert product.REPOSITORY == "EquitySI/vth"
    assert product.LEGACY_REPOSITORIES == ("EquitySI/vector-trading",)
    assert product.PUBLIC_REPOSITORY == "EquitySI/vth-oss"
    assert product.PUBLIC_EXEC_CONTRIB_REPOSITORY == "EquitySI/vth-exec-contrib-oss"
    assert product.PUBLIC_CONNECTOR_CONTRIB_REPOSITORY == "EquitySI/vth-connector-contrib-oss"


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


def test_the_module_holds_only_the_eleven_constants() -> None:
    public = {name for name in vars(product) if not name.startswith("_") and name != "Final"}

    assert public == {
        "PRODUCT",
        "PROG",
        "LEGACY_PROG",
        "TUI_PROG",
        "LEGACY_TUI_PROG",
        "ALIAS_UNTIL",
        "REPOSITORY",
        "LEGACY_REPOSITORIES",
        "PUBLIC_REPOSITORY",
        "PUBLIC_EXEC_CONTRIB_REPOSITORY",
        "PUBLIC_CONNECTOR_CONTRIB_REPOSITORY",
    }


def test_every_constant_is_a_final_literal() -> None:
    tree = ast.parse(Path(product.__file__).read_text())

    body = tree.body
    assert isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
    for node in body[1:]:
        if isinstance(node, ast.Import | ast.ImportFrom):
            continue
        assert isinstance(node, ast.AnnAssign), ast.dump(node)
        assert ast.unparse(node.annotation) == "Final"
        assert node.value is not None
        ast.literal_eval(node.value)


def test_the_desktop_and_mobile_update_checks_name_the_public_core() -> None:
    conf = json.loads((ROOT / "apps/desktop/src-tauri/tauri.conf.json").read_text())
    endpoints = conf["plugins"]["updater"]["endpoints"]
    mobile = (ROOT / "apps/mobile/src/features/settings/updateControl.ts").read_text()
    repository = re.search(r'^export const REPOSITORY = "([^"]+)";$', mobile, re.MULTILINE)

    assert endpoints == [
        f"https://github.com/{product.PUBLIC_REPOSITORY}/releases/latest/download/latest.json"
    ]
    assert repository is not None
    assert repository[1] == product.PUBLIC_REPOSITORY
