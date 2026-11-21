"""Build a self-contained `pbt` for the desktop bundle (Linux, macOS and Windows).

Run it on the platform you bundle for, in a virtualenv where the package and its extension are
installed (`maturin develop --release`). It freezes `pbt` with PyInstaller and puts the result
where Tauri looks for sidecars: `src-tauri/binaries/pbt-<target triple>[.exe]`.

    python apps/desktop/scripts/build_sidecar.py
    cd apps/desktop && npx tauri build --config src-tauri/tauri.sidecar.conf.json
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BINARIES = ROOT / "apps" / "desktop" / "src-tauri" / "binaries"


def host_triple() -> str:
    rustc = shutil.which("rustc") or "rustc"
    out = subprocess.run([rustc, "-vV"], check=True, capture_output=True, text=True).stdout  # noqa: S603
    found = re.search(r"^host: (.+)$", out, re.MULTILINE)
    if not found:
        raise SystemExit("cannot read the host triple from `rustc -vV`")
    return found.group(1).strip()


def install_pyinstaller() -> None:
    if shutil.which("uv"):
        cmd = ["uv", "pip", "install", "--quiet", "--python", sys.executable, "pyinstaller"]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "--quiet", "pyinstaller"]
    subprocess.run(cmd, check=True)  # noqa: S603


def main() -> None:
    triple = host_triple()
    suffix = ".exe" if "windows" in triple else ""
    install_pyinstaller()
    work = BINARIES / "work"
    dist = BINARIES / "dist"
    subprocess.run(  # noqa: S603
        [
            sys.executable, "-m", "PyInstaller", "--onefile", "--name", "pbt",
            "--collect-all", "vector_trading", "--collect-all", "polars",
            "--distpath", str(dist), "--workpath", str(work), "--specpath", str(work),
            str(ROOT / "vector_trading" / "cli" / "main.py"),
        ],
        check=True,
        cwd=ROOT,
    )  # fmt: skip
    target = BINARIES / f"pbt-{triple}{suffix}"
    shutil.move(str(dist / f"pbt{suffix}"), target)
    shutil.rmtree(dist, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
    print(f"sidecar: {target}")  # noqa: T201


if __name__ == "__main__":
    main()
