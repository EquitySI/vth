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
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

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


def installed() -> Path:
    """The folder of the installed `vector_trading`. PyInstaller searches first beside the script it
    freezes and in the folder it runs in: from a checkout it finds the sources there, which have
    no extension module when the installed package is a wheel."""
    found = importlib.util.find_spec("vector_trading")
    if found is None or found.origin is None:
        raise SystemExit("vector_trading is not installed in this environment")
    return Path(found.origin).parent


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


def bundled(folder: Path) -> list[dict[str, str]]:
    """The bundle record in `folder`."""
    record: list[dict[str, str]] = json.loads((folder / RECORD).read_text(encoding="utf-8"))
    return record


def bundle_arguments(folder: Path) -> list[str]:
    """What PyInstaller needs for the plugins in `folder`: each file but the record as data at its
    place, and the modules they import, which its search does not see. Nothing for an empty
    bundle."""
    if not bundled(folder):
        return []
    files = sorted(p for p in folder.rglob("*") if p.is_file() and p != folder / RECORD)
    code = [path for path in files if path.suffix == ".py"]
    own = {path.relative_to(folder).with_suffix("").as_posix().replace("/", ".") for path in code}
    own |= {name.removesuffix(".__init__") for name in own}
    out: list[str] = []
    for path in files:
        out += ["--add-data", f"{path}{SEPARATOR}{path.relative_to(folder).parent.as_posix()}"]
    for name in sorted(imports_of(code) - own):
        out += ["--hidden-import", name]
    return out


def with_record(spec: str, record: Path) -> str:
    """The text of a PyInstaller spec with `record` in place of the empty record of the core, which
    `--collect-all` brings and which would win over a second file of that name."""
    before, start, after = spec.partition("\na = Analysis(")
    if not start:
        raise SystemExit("cannot read the spec that PyInstaller wrote")
    line = (
        f"datas = [pair for pair in datas if not pair[0].endswith({record.name!r})]"
        f" + [({str(record)!r}, {str(PurePosixPath(RECORD).parent)!r})]"
    )
    return f"{before}\n{line}\n{start}{after}"


def check_program(program: Path, lines: list[dict[str, str]]) -> None:
    """Stop the build when the program does not list every plugin of the bundle as included."""
    with tempfile.TemporaryDirectory(prefix="vth-sidecar-") as home:
        done = subprocess.run(  # noqa: S603
            [str(program), "plugins", "list", "--home", home, "--json"],
            check=True, capture_output=True, text=True,
        )  # fmt: skip
    items = json.loads(done.stdout)["data"]["items"]
    found = {(item["name"], item["version"]) for item in items if item["included"]}
    lost = [line["package"] for line in lines if (line["package"], line["version"]) not in found]
    if lost:
        raise SystemExit(f"the program does not hold: {', '.join(lost)}")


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
    work.mkdir(parents=True, exist_ok=True)
    # Neither step runs in the checkout: see `installed`.
    subprocess.run(  # noqa: S603
        [
            sys.executable, "-m", "PyInstaller.utils.cliutils.makespec", "--onefile",
            "--name", "vth", "--collect-all", "vector_trading", "--collect-all", "polars", *extra,
            "--specpath", str(work), str(installed() / "cli" / "main.py"),
        ],
        check=True,
        cwd=work,
    )  # fmt: skip
    spec = work / "vth.spec"
    if extra:
        text = with_record(spec.read_text(encoding="utf-8"), plugins / RECORD)
        spec.write_text(text, encoding="utf-8")
    subprocess.run(  # noqa: S603
        [
            sys.executable, "-m", "PyInstaller", str(spec),
            "--distpath", str(dist), "--workpath", str(work),
        ],
        check=True,
        cwd=work,
    )  # fmt: skip
    target = BINARIES / f"vth-{triple}{suffix}"
    shutil.move(str(dist / f"vth{suffix}"), target)
    check_program(target, bundled(plugins))
    shutil.rmtree(dist, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(plugins, ignore_errors=True)
    print(f"sidecar: {target}")  # noqa: T201


if __name__ == "__main__":
    main()
