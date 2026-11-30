#!/usr/bin/env python3
"""Checks of a release before it is published (docs/releasing.md).

Usage, from anywhere:

    python3 scripts/release_check.py keys
    python3 scripts/release_check.py install <dist dir>
    python3 scripts/release_check.py verify <dir> <version> [--public-key FILE]

- ``keys``: every pinned release key parses; fails when no key is pinned. Prints the key ids.
- ``install``: installs the one wheel of ``<dist dir>`` with the repository's
  ``vth-requirements.txt`` into a new virtual environment, exactly as ``vth update install`` does,
  then checks ``pip check``, the installed version and ``vth version``.
- ``verify``: the owner's last check of a downloaded draft: ``SHA256SUMS.txt.minisig`` verifies
  with a pinned key (or the given ``.pub`` file) for ``<version>``, every file of ``<dir>`` that
  ``SHA256SUMS.txt`` names matches, and a wheel and a parsable lock are present. Needs a Python
  with ``cryptography``.

Loads ``release_trust.py`` and ``release_keys.py`` by file path, so ``keys`` and ``install`` run on a
bare Python. Prints plain text; exits 0 on pass, 1 on fail and 2 on a usage error.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import subprocess
import sys
import tempfile
import venv
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ROOT / "vector_trading" / "services"
DISTRIBUTION = "vector-trading"
TIMEOUT_SECONDS = 1800


class Failed(Exception):
    """A check failed: exit 1."""


class Usage(Exception):
    """A bad argument or environment: exit 2."""


def load(name: str) -> ModuleType:
    """A module of ``vector_trading/services`` by file path, without importing the package."""
    spec = importlib.util.spec_from_file_location(name, SERVICES / f"{name}.py")
    if spec is None or spec.loader is None:
        raise Usage(f"cannot load {SERVICES / name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look their module up while the class is built
    spec.loader.exec_module(module)
    return module


def pinned_keys() -> tuple[str, ...]:
    keys: tuple[str, ...] = load("release_keys").RELEASE_KEYS
    return keys


def check_keys(trust: ModuleType) -> None:
    keys = pinned_keys()
    if not keys:
        raise Failed("no release signing key is pinned (docs/releasing.md)")
    for key in keys:
        try:
            key_id, _ = trust.parse_public_key(key)
        except trust.UntrustedRelease as exc:
            raise Failed(f"a pinned release key does not parse: {exc}") from exc
        print(f"release key {trust.key_id_text(key_id)}")


def run(command: list[str], what: str) -> str:
    try:
        done = subprocess.run(  # noqa: S603 - argv is built here from the venv and the dist folder
            command, capture_output=True, text=True, timeout=TIMEOUT_SECONDS, check=False
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise Failed(f"{what} did not run: {exc}") from exc
    if done.returncode != 0:
        tail = "\n".join((done.stdout + done.stderr).strip().splitlines()[-20:])
        raise Failed(f"{what} failed with exit code {done.returncode}:\n{tail}")
    return done.stdout


def one_wheel(folder: Path) -> Path:
    wheels = sorted(folder.glob("*.whl"))
    if len(wheels) != 1:
        raise Usage(f"{folder} must hold exactly one wheel, not {len(wheels)}")
    return wheels[0]


def check_install(trust: ModuleType, dist: Path) -> None:
    if importlib.util.find_spec("ensurepip") is None:
        raise Usage(
            "this Python has no ensurepip, so it cannot make a virtual environment with pip"
        )
    wheel = one_wheel(dist)
    pins = trust.parse_lock((ROOT / trust.LOCK_NAME).read_text(encoding="utf-8"))
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    version = wheel.name.split("-")[1]
    with tempfile.TemporaryDirectory(prefix="vth-release-check-") as folder:
        root = Path(folder)
        try:
            venv.create(root / "venv", with_pip=True)
        except subprocess.CalledProcessError as exc:
            raise Failed(f"cannot make a virtual environment with pip: {exc}") from exc
        scripts = root / "venv" / ("Scripts" if os.name == "nt" else "bin")
        python = str(scripts / ("python.exe" if os.name == "nt" else "python"))
        requirements = root / "requirements.txt"
        requirements.write_text(
            trust.render_requirements(pins, wheel, digest, DISTRIBUTION), encoding="utf-8"
        )
        run(trust.pip_install_command(python, requirements, reinstall=False), "pip install")
        run([python, "-m", "pip", "check"], "pip check")
        found = run([python, "-c", trust.INSTALLED_VERSION_CODE], "the version check").strip()
        if found != version:
            raise Failed(f"the environment runs {DISTRIBUTION} {found}, not {version}")
        vth = scripts / ("vth.exe" if os.name == "nt" else "vth")
        print(run([str(vth), "version"], "vth version").strip())
    print(f"installed {wheel.name} with {len(pins)} pinned packages; pip check passed")


def public_key_line(path: Path) -> str:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        raise Usage(f"cannot read {path}: {exc}") from exc
    if len(lines) < 2:
        raise Usage(f"{path} is not a minisign public key file (two lines)")
    return lines[1].strip()


def check_verify(trust: ModuleType, folder: Path, version: str, public_key: Path | None) -> None:
    keys = (public_key_line(public_key),) if public_key is not None else pinned_keys()
    sums_path = folder / trust.CHECKSUMS_NAME
    signature_path = folder / trust.SIGNATURE_NAME
    for path in (sums_path, signature_path):
        if not path.is_file():
            raise Failed(f"{path.name} is missing from {folder}")
    sums = sums_path.read_bytes()
    try:
        key_id = trust.verify_checksums(sums, signature_path.read_bytes(), version, keys)
    except trust.UntrustedRelease as exc:
        raise Failed(str(exc)) from exc
    print(f"{trust.CHECKSUMS_NAME} is signed by release key {key_id} for vth {version}")
    listed = trust.listed_digests(sums.decode("utf-8", errors="replace"))
    lock = folder / trust.LOCK_NAME
    wheels = sorted(folder.glob("*.whl"))
    if not lock.is_file() or not wheels:
        raise Failed(f"{folder} must hold {trust.LOCK_NAME} and a wheel")
    checked = 0
    for path in sorted(p for p in folder.iterdir() if p.is_file()):
        digests = listed.get(path.name)
        if digests is None:
            if path in (lock, *wheels):
                raise Failed(f"{trust.CHECKSUMS_NAME} does not name {path.name}")
            continue
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if digests != {actual}:
            raise Failed(f"{path.name} does not match its line in {trust.CHECKSUMS_NAME}")
        checked += 1
    try:
        pins = trust.parse_lock(lock.read_text(encoding="utf-8"))
    except (trust.UntrustedRelease, UnicodeDecodeError) as exc:
        raise Failed(f"{trust.LOCK_NAME} is refused: {exc}") from exc
    print(f"{checked} files match; {trust.LOCK_NAME} pins {len(pins)} packages")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Checks of a release before it is published.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("keys", help="every pinned release key parses; fails with none")
    install = commands.add_parser("install", help="install a wheel with the lock in a new venv")
    install.add_argument("dist", type=Path)
    verify = commands.add_parser("verify", help="check a downloaded, signed draft release")
    verify.add_argument("folder", type=Path)
    verify.add_argument("version")
    verify.add_argument("--public-key", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        trust = load("release_trust")
        if args.command == "keys":
            check_keys(trust)
        elif args.command == "install":
            check_install(trust, args.dist)
        else:
            check_verify(trust, args.folder, args.version, args.public_key)
    except Failed as exc:
        print(f"FAIL: {exc}")
        return 1
    except Usage as exc:
        print(f"usage error: {exc}")
        return 2
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
