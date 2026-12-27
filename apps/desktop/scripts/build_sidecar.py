"""Build a self-contained `vth` for the desktop bundle (Linux, macOS and Windows).

Run it on the platform you bundle for, in a virtualenv where the package and its extension are
installed (`maturin develop --release`). It freezes `vth` with PyInstaller and puts the result
where Tauri looks for sidecars: `src-tauri/binaries/vth-<target triple>[.exe]`.

    python apps/desktop/scripts/build_sidecar.py
    cd apps/desktop && npx tauri build --config src-tauri/tauri.sidecar.conf.json

The plugins of `scripts/bundled_plugins.json` go in at their commits (Spec 37 section 16.6):
`scripts/bundle_plugins.py` installs them into this virtualenv and copies their files. They go into
the program as plain files, not into its archive of byte code, so the program compares them with
their hashes as every other install does.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BINARIES = ROOT / "apps" / "desktop" / "src-tauri" / "binaries"
RECORD = "vector_trading/bundled_plugins.json"
#: Between the file and its folder in `--add-data`.
SEPARATOR = os.pathsep
#: Runs before every start of the program; it copies nothing into a home that was used.
START = "from vector_trading.services.plugin_bundle import start\n\nstart()\n"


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


def imports_of(files: list[Path]) -> set[str]:
    """The modules that `files` import by their full name."""
    found: set[str] = set()
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                found.add(node.module)
    return found


def bundle_arguments(folder: Path) -> list[str]:
    """What PyInstaller needs for the plugins in `folder`: each file as data at its place, and the
    modules they import, which its search does not see. Nothing for an empty bundle."""
    if not json.loads((folder / RECORD).read_text(encoding="utf-8")):
        return []
    files = sorted(path for path in folder.rglob("*") if path.is_file())
    code = [path for path in files if path.suffix == ".py"]
    own = {path.relative_to(folder).with_suffix("").as_posix().replace("/", ".") for path in code}
    own |= {name.removesuffix(".__init__") for name in own}
    out: list[str] = []
    for path in files:
        out += ["--add-data", f"{path}{SEPARATOR}{path.relative_to(folder).parent.as_posix()}"]
    for name in sorted(imports_of(code) - own):
        out += ["--hidden-import", name]
    return out


def main() -> None:
    triple = host_triple()
    suffix = ".exe" if "windows" in triple else ""
    install_pyinstaller()
    work = BINARIES / "work"
    dist = BINARIES / "dist"
    plugins = BINARIES / "plugins"
    shutil.rmtree(plugins, ignore_errors=True)
    subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "scripts" / "bundle_plugins.py"), str(plugins)],
        check=True,
        cwd=ROOT,
    )
    extra = bundle_arguments(plugins)
    if extra:
        hook = plugins / "start.py"
        hook.write_text(START, encoding="utf-8")
        extra += ["--runtime-hook", str(hook)]
    subprocess.run(  # noqa: S603
        [
            sys.executable, "-m", "PyInstaller", "--onefile", "--name", "vth",
            "--collect-all", "vector_trading", "--collect-all", "polars", *extra,
            "--distpath", str(dist), "--workpath", str(work), "--specpath", str(work),
            str(ROOT / "vector_trading" / "cli" / "main.py"),
        ],
        check=True,
        cwd=ROOT,
    )  # fmt: skip
    target = BINARIES / f"vth-{triple}{suffix}"
    shutil.move(str(dist / f"vth{suffix}"), target)
    shutil.rmtree(dist, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(plugins, ignore_errors=True)
    print(f"sidecar: {target}")  # noqa: T201


if __name__ == "__main__":
    main()
