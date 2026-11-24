"""The wheel ships ``vector_trading/py.typed``, so a consumer sees the connectors as typed.

The marker is one empty file; the packaging step is what can silently drop it. The fast tests pin
the two inputs that decide it (the marker in the source tree and the ``python-packages`` entry of
``[tool.maturin]``), and the slow test builds the real wheel with the project's build backend and
asserts the file is inside it. The consumer view (``mypy --strict`` over an import of
``vector_trading.connectors``) is checked against the built wheel in the PR.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MARKER = "vector_trading/py.typed"
# A cold build of the extension dominates this; the nightly job is where the slow suite runs.
WHEEL_BUILD_TIMEOUT_S = 1800


def test_marker_is_an_empty_file_in_the_package() -> None:
    marker = REPO_ROOT / MARKER
    assert marker.is_file(), f"{MARKER} is missing; mypy would treat the package as untyped"
    assert marker.read_bytes() == b""


def test_maturin_ships_the_package_that_holds_the_marker() -> None:
    config = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    python_packages = config["tool"]["maturin"]["python-packages"]
    assert "vector_trading" in python_packages


def _build_wheel(out_dir: Path) -> Path:
    """Build the real wheel with the same backend the project declares in ``build-system``."""
    out_dir.mkdir()
    uv = shutil.which("uv")
    if uv is not None:
        command = [uv, "build", "--wheel", "--out-dir", str(out_dir), str(REPO_ROOT)]
    else:
        command = [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--wheel-dir",
            str(out_dir),
            str(REPO_ROOT),
        ]
    subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
        timeout=WHEEL_BUILD_TIMEOUT_S,
    )
    wheels = sorted(out_dir.glob("*.whl"))
    assert len(wheels) == 1, f"expected one wheel, built {wheels}"
    return wheels[0]


@pytest.mark.slow
def test_built_wheel_contains_the_marker(tmp_path: Path) -> None:
    wheel = _build_wheel(tmp_path / "dist")
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
    assert MARKER in names, f"{MARKER} is not in {wheel.name}"
