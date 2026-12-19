"""Render ``ta/__init__.pyi`` from the Rust operator registry, so IDEs and the editor's
completion see every operator with its parameters and documentation."""

from __future__ import annotations

from typing import Any

from vector_trading import _core

_TYPES = {
    "int": "int",
    "float": "float",
    "bool": "bool",
    "str": "str",
    "float | None": "float | None",
}


def _def(spec: dict[str, Any]) -> str:
    positional = [f"{n}: Series" for n in spec["inputs"]]
    keyword_only: list[str] = []
    for p in spec["params"]:
        typ = _TYPES.get(p["type"], "Any")
        leading = all("=" not in arg for arg in positional)
        if p["required"] and leading:
            positional.append(f"{p['name']}: {typ}")
        elif p["required"]:
            keyword_only.append(f"{p['name']}: {typ}")
        else:
            positional.append(f"{p['name']}: {typ} = {p['default']!r}")
    args = positional + (["*", *keyword_only] if keyword_only else [])
    n_out = len(spec["outputs"])
    ret = "Series" if n_out == 1 else "tuple[" + ", ".join(["Series"] * n_out) + "]"
    doc = (spec.get("doc") or spec.get("summary") or "").replace('"""', "'''")
    body = f'    """{doc}\n\n    Kind: {spec["kind"]}, memory: {spec["memory"]}, tier: {spec["tier"]}.\n    Returns: {", ".join(spec["outputs"])}.\n    """'
    return f"def {spec['name']}({', '.join(args)}) -> {ret}:\n{body}\n    ..."


def stub_source() -> str:
    """The text of ``ta/__init__.pyi``."""
    rows = [s for s in _core.ta.list_operators() if "inputs" in s]
    lines = [
        '"""Generated from the Rust operator registry; do not edit (see ta/stubs.py)."""',
        "",
        "from collections.abc import Callable",
        "from typing import Any",
        "",
        "from vector_trading._core import Series",
        "",
        "__all__: list[str]",
        "",
        "def list_operators(tier: int | None = None) -> list[dict[str, Any]]: ...",
        "def register_ta(name: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]: ...",
        "def clear_custom() -> None: ...",
        "",
    ]
    for spec in sorted(rows, key=lambda s: s["name"]):
        lines.append(_def(spec))
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":  # python -m vector_trading.ta.stubs
    from pathlib import Path

    Path(__file__).with_name("__init__.pyi").write_text(stub_source())
