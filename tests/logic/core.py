"""Links the installed Rust extension into this tree: the ``prepare`` step of ``logic.json``.

The logic gate works in a copy of the repository without ignored files, so without the built
``vector_trading/_core``. The rules cover Python code only. So the copy uses the extension of the
active environment, the one ``pytest`` uses, and builds none.
"""

from __future__ import annotations

import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[2] / "vector_trading"
NAMES = ("_core*.so", "_core*.pyd")


def built(folder: Path) -> Path | None:
    """The extension in a package folder."""
    return next((file for name in NAMES for file in sorted(folder.glob(name))), None)


def main() -> int:
    installed = [Path(entry) / "vector_trading" for entry in sys.path if entry]
    found = next(
        (file for folder in installed if folder != PACKAGE and (file := built(folder))), None
    )
    if found is None:
        print(
            "error: no built vector_trading extension: activate the environment that "
            "`pip install -e '.[dev]'` made",
            file=sys.stderr,
        )
        return 1
    link = PACKAGE / found.name
    if link.exists() and not link.is_symlink():
        return 0
    link.unlink(missing_ok=True)
    link.symlink_to(found.resolve())
    return 0


if __name__ == "__main__":
    sys.exit(main())
