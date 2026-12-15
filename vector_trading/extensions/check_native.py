"""The native steps of the community checker (``check.py``; Spec 41 section 5.1 ``native``).

A package may ship compiled code behind its Python import path: a Rust crate (a ``Cargo.toml``)
or a C++ project (a ``CMakeLists.txt``) anywhere in the entry. Three groups of rules apply:

* manifest step (no author code runs): ``NAT-LOCK`` every crate has a ``Cargo.lock``;
  ``NAT-DEPS`` every dependency comes from crates.io (no ``git``, no other registry, no ``path``
  outside the entry, no ``[patch]``, ``[replace]`` or ``.cargo/config``);
* hard-code step: ``HC-BUILDNET`` a build script or CMake file that reaches the network;
  ``HC-NATIVE-NET`` native code that opens sockets in an entry that is not a data source or
  broker with non-empty ``hosts``;
* contract step (runs author code: ``build.rs``, proc macros and CMake run; skipped by
  ``--static``): ``NAT-BUILD`` ``cargo check``, ``cargo clippy -- -D warnings`` and
  ``cargo test``, or the CMake build and ``ctest``. Nothing is built while a rule above fails.

The builds run offline: cargo with ``--locked --offline`` (the community ``make check`` runs
``cargo fetch --locked`` first), CMake with its download commands refused by ``HC-BUILDNET``.
Each build writes into a temporary folder, with an environment that holds only the toolchain's
variables: no credential reaches it.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Final

from vector_trading.extensions.rules import Finding

if TYPE_CHECKING:
    from vector_trading.extensions.check import Subject

__all__ = ["native_build", "native_hardcode", "native_manifest"]

BUILD_TIMEOUT: Final = 900
_CRATES_IO: Final = frozenset(
    {"registry+https://github.com/rust-lang/crates.io-index", "sparse+https://index.crates.io/"}
)
_NATIVE_SOURCE = re.compile(r".+\.(?:rs|c|cc|cpp|cxx|h|hh|hpp|hxx)")
_CMAKE_FILE = re.compile(r"CMakeLists\.txt|.+\.cmake")
#: What a build script must not do: open a connection or run a download tool.
_RUST_NET = re.compile(
    r"\b(?:std::net|tokio::net|async_std::net|TcpStream|UdpSocket|TcpListener|reqwest|ureq"
    r"|hyper|attohttpc|minreq|isahc|curl)\b"
)
_TOOL_RUN = re.compile(r"Command::new\(\s*\"(?:curl|wget|git|scp|ssh|nc|powershell)\"")
_CMAKE_NET = re.compile(
    r"(?i)\b(?:FetchContent\w*|ExternalProject_Add|ExternalData\w*)\b|\bfile\s*\(\s*DOWNLOAD\b"
    r"|\bcurl\b|\bwget\b"
)
#: Native code that opens sockets.
_CPP_NET = re.compile(
    r"\bsocket\s*\(|\bcurl_easy\w*|<sys/socket\.h>|<winsock2?\.h>|\bWSAStartup\b|\bboost::asio\b"
    r"|<arpa/inet\.h>|\bgetaddrinfo\s*\("
)
_NET_CRATES: Final = frozenset(
    {"reqwest", "ureq", "hyper", "curl", "attohttpc", "minreq", "isahc", "surf"}
)
_DEP_TABLES: Final = ("dependencies", "dev-dependencies", "build-dependencies")
_TAIL_LINES: Final = 12
_TAIL_CHARS: Final = 800
_ENV_KEEP: Final = (
    "PATH",
    "HOME",
    "CARGO_HOME",
    "RUSTUP_HOME",
    "RUSTUP_TOOLCHAIN",
    "CARGO_BUILD_JOBS",
    "CMAKE_BUILD_PARALLEL_LEVEL",
    "CC",
    "CXX",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "TMPDIR",
)


# ------------------------------------------------------------------------------- reading


def _manifests(subject: Subject, name: str) -> list[str]:
    return sorted(p for p in subject.files.data if p.rsplit("/", 1)[-1] == name)


def _parent(path: str) -> str:
    return path.rpartition("/")[0]


def _roots(paths: list[str]) -> list[str]:
    """The folders of ``paths`` that no other of them contains (a workspace's root)."""
    folders = [_parent(p) for p in paths]
    return [
        f
        for f in folders
        if not any(o != f and (o == "" or f.startswith(o + "/")) for o in folders)
    ]


def _toml(subject: Subject, path: str) -> dict[str, Any] | None:
    try:
        return tomllib.loads(subject.files.text(path) or "")
    except tomllib.TOMLDecodeError:
        return None


def _dependency_tables(document: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    """``(label, table)`` of every dependency table of a ``Cargo.toml``."""
    for table in _DEP_TABLES:
        found = document.get(table)
        if isinstance(found, dict):
            yield table, found
    target = document.get("target")
    if isinstance(target, dict):
        for spec, tables in sorted(target.items()):
            for table in _DEP_TABLES:
                found = tables.get(table) if isinstance(tables, dict) else None
                if isinstance(found, dict):
                    yield f"target.{spec}.{table}", found
    workspace = document.get("workspace")
    if isinstance(workspace, dict) and isinstance(workspace.get("dependencies"), dict):
        yield "workspace.dependencies", workspace["dependencies"]


def _inside(folder: str, relative: str) -> bool:
    if relative.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", relative):
        return False
    depth = len(PurePosixPath(folder).parts) if folder else 0
    for part in PurePosixPath(relative.replace("\\", "/")).parts:
        depth += -1 if part == ".." else 0 if part == "." else 1
        if depth < 0:
            return False
    return True


# ------------------------------------------------------------------------------- manifest step


def native_manifest(subject: Subject) -> list[Finding]:
    """``NAT-LOCK`` and ``NAT-DEPS`` of every crate of the entry."""
    out: list[Finding] = []
    crates = _manifests(subject, "Cargo.toml")
    locks = {_parent(p) for p in _manifests(subject, "Cargo.lock")}
    for path in crates:
        parts = _parent(path).split("/") if _parent(path) else []
        if not {"/".join(parts[:n]) for n in range(len(parts) + 1)} & locks:
            out.append(
                Finding(path, 0, "NAT-LOCK",
                        "has no Cargo.lock: commit the lock file (cargo generate-lockfile).")
            )  # fmt: skip
        out.extend(_crate_deps(subject, path))
    for path in _manifests(subject, "Cargo.lock"):
        document = _toml(subject, path) or {}
        packages = document.get("package")
        for item in packages if isinstance(packages, list) else []:
            source = item.get("source") if isinstance(item, dict) else None
            if isinstance(source, str) and source not in _CRATES_IO:
                name = str(item.get("name", "?"))[:64]
                out.append(
                    Finding(path, 0, "NAT-DEPS",
                            f"locks {name} from {source.split('#', 1)[0][:120]}; crates come from "
                            "crates.io only.")
                )  # fmt: skip
    for path in sorted(subject.files.data):
        if re.fullmatch(r"(?:.+/)?\.cargo/config(?:\.toml)?", path):
            out.append(
                Finding(path, 0, "NAT-DEPS",
                        "is a cargo config, which can replace crates.io; remove it.")
            )  # fmt: skip
    return out


def _crate_deps(subject: Subject, path: str) -> list[Finding]:
    document = _toml(subject, path)
    if document is None:
        return [Finding(path, 0, "NAT-DEPS", "does not parse as TOML.")]
    out: list[Finding] = []
    for key in ("patch", "replace"):
        if key in document:
            out.append(
                Finding(path, 0, "NAT-DEPS",
                        f"has a [{key}] section; crates come from crates.io as published.")
            )  # fmt: skip
    for label, table in _dependency_tables(document):
        for name, spec in sorted(table.items()):
            if not isinstance(spec, dict):
                continue
            problem = None
            if "git" in spec:
                problem = "is a git dependency"
            elif "registry" in spec or "registry-index" in spec:
                problem = "comes from a registry other than crates.io"
            elif "path" in spec and not _inside(_parent(path), str(spec["path"])):
                problem = "is a path outside the entry"
            if problem is not None:
                out.append(
                    Finding(path, 0, "NAT-DEPS",
                            f"[{label}] {name[:64]} {problem}; crates come from crates.io only.")
                )  # fmt: skip
    return out


# ------------------------------------------------------------------------------- hard-code step


def _build_net(subject: Subject) -> list[Finding]:
    out: list[Finding] = []
    for path, text in subject.files.texts():
        name = path.rsplit("/", 1)[-1]
        if name == "build.rs":
            for number, line in enumerate(text.splitlines(), 1):
                found = _RUST_NET.search(line) or _TOOL_RUN.search(line)
                if found:
                    out.append(
                        Finding(path, number, "HC-BUILDNET",
                                f"uses {found.group(0)} in a build script; a build reads no "
                                "network.")
                    )  # fmt: skip
        elif _CMAKE_FILE.fullmatch(name):
            for number, line in enumerate(text.splitlines(), 1):
                found = _CMAKE_NET.search(line.split("#", 1)[0])
                if found:
                    out.append(
                        Finding(path, number, "HC-BUILDNET",
                                f"uses {found.group(0)}; a CMake build downloads nothing (vendor "
                                "the source in the entry).")
                    )  # fmt: skip
    for path in _manifests(subject, "Cargo.toml"):
        document = _toml(subject, path) or {}
        for label, table in _dependency_tables(document):
            if label.endswith("build-dependencies"):
                for name in sorted(set(table) & _NET_CRATES):
                    out.append(
                        Finding(path, 0, "HC-BUILDNET",
                                f"[{label}] {name} is a network crate in a build script.")
                    )  # fmt: skip
    return out


def _socket_uses(subject: Subject) -> list[Finding]:
    out: list[Finding] = []
    for path, text in subject.files.texts():
        name = path.rsplit("/", 1)[-1]
        if name == "build.rs" or not _NATIVE_SOURCE.fullmatch(name):
            continue
        pattern = _RUST_NET if name.endswith(".rs") else _CPP_NET
        for number, line in enumerate(text.splitlines(), 1):
            found = pattern.search(line)
            if found:
                out.append(Finding(path, number, "HC-NATIVE-NET", f"opens sockets ({found[0]})"))
    for path in _manifests(subject, "Cargo.toml"):
        document = _toml(subject, path) or {}
        for label, table in _dependency_tables(document):
            if label.rsplit(".", 1)[-1] == "dependencies":
                for crate in sorted(set(table) & _NET_CRATES):
                    out.append(
                        Finding(path, 0, "HC-NATIVE-NET", f"[{label}] {crate} opens sockets")
                    )
    return out


def native_hardcode(subject: Subject) -> list[Finding]:
    """``HC-BUILDNET`` always; ``HC-NATIVE-NET`` unless the entry is a data source or a broker
    whose manifest names at least one host."""
    out = _build_net(subject)
    hosts = subject.package.hosts if subject.package is not None else ()
    if subject.type in ("data", "broker") and hosts:
        return out
    for finding in _socket_uses(subject):
        message = (
            f"{finding.message}: native code may reach the network only in a data source or a "
            "broker whose [tool.vth] hosts names the hosts."
        )
        out.append(Finding(finding.path, finding.line, finding.rule, message))
    return out


# ------------------------------------------------------------------------------- contract step


def _tool(name: str) -> str | None:
    found = shutil.which(name)
    if found is None and name in ("cargo", "rustc"):
        home = Path(os.environ.get("CARGO_HOME") or Path.home() / ".cargo") / "bin" / name
        found = str(home) if home.is_file() else None
    return found


def _env(target: Path) -> dict[str, str]:
    env = {k: os.environ[k] for k in _ENV_KEEP if k in os.environ}
    cargo = _tool("cargo")
    if cargo is not None:
        env["PATH"] = os.pathsep.join([str(Path(cargo).parent), env.get("PATH", "")])
    env.update(
        {"CARGO_TARGET_DIR": str(target), "CARGO_NET_OFFLINE": "true", "CARGO_TERM_COLOR": "never",
         "LC_ALL": "C"}
    )  # fmt: skip
    return env


def _tail(text: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    tail = " | ".join(lines[-_TAIL_LINES:])
    return re.sub(r"[\x00-\x1f\x7f]", " ", tail)[-_TAIL_CHARS:]


def _step(argv: list[str], cwd: Path, env: dict[str, str]) -> str | None:
    """``None`` when the command passes, else the reason."""
    try:
        done = subprocess.run(  # noqa: S603 (an argv list, never a shell)
            argv, cwd=cwd, env=env, capture_output=True, text=True, errors="replace",
            stdin=subprocess.DEVNULL, timeout=BUILD_TIMEOUT, check=False,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return f"took longer than {BUILD_TIMEOUT} s"
    except OSError as exc:
        return f"cannot start: {exc.strerror or type(exc).__name__}"
    if done.returncode == 0:
        return None
    return f"exited {done.returncode}: {_tail(done.stderr + done.stdout)}"


def _cargo(entry: Path, folder: str, scratch: Path) -> list[Finding]:
    where = f"{folder}/Cargo.toml" if folder else "Cargo.toml"
    cargo = _tool("cargo")
    if cargo is None:
        return [Finding(where, 0, "NAT-BUILD", "cargo is not installed; a Rust entry needs it.")]
    env = _env(scratch / "target")
    flags = ["--locked", "--offline"]
    steps = (
        ("cargo check", [cargo, "check", *flags, "--all-targets"]),
        ("cargo clippy -- -D warnings", [cargo, "clippy", *flags, "--all-targets", "--", "-D",
                                         "warnings"]),
        ("cargo test", [cargo, "test", *flags]),
    )  # fmt: skip
    for label, argv in steps:
        failed = _step(argv, entry / folder, env)
        if failed is not None:
            return [Finding(where, 0, "NAT-BUILD", f"{label} {failed}")]
    return []


def _cmake(entry: Path, folder: str, scratch: Path) -> list[Finding]:
    where = f"{folder}/CMakeLists.txt" if folder else "CMakeLists.txt"
    cmake, ctest = _tool("cmake"), _tool("ctest")
    if cmake is None or ctest is None:
        return [Finding(where, 0, "NAT-BUILD", "cmake is not installed; a C++ entry needs it.")]
    build = scratch / "build"
    env = _env(scratch / "target")
    steps = (
        ("cmake configure", [cmake, "-S", str(entry / folder), "-B", str(build),
                             "-DCMAKE_BUILD_TYPE=Release", "-DBUILD_TESTING=ON",
                             f"-DPython_EXECUTABLE={sys.executable}"]),
        ("cmake build", [cmake, "--build", str(build)]),
        ("ctest", [ctest, "--test-dir", str(build), "--output-on-failure", "--no-tests=error"]),
    )  # fmt: skip
    for label, argv in steps:
        failed = _step(argv, scratch, env)
        if failed is not None:
            return [Finding(where, 0, "NAT-BUILD", f"{label} {failed}")]
    return []


def native_build(subject: Subject) -> list[Finding]:
    """``NAT-BUILD``: the Rust and C++ builds and tests of the entry, each root crate and CMake
    project once; nothing runs while ``NAT-LOCK``, ``NAT-DEPS`` or a hard-code rule of this
    module fails, so a build script that reaches the network is never run."""
    crates = _roots(_manifests(subject, "Cargo.toml"))
    projects = _roots(_manifests(subject, "CMakeLists.txt"))
    if not crates and not projects:
        return []
    if native_manifest(subject) or native_hardcode(subject):
        return []
    out: list[Finding] = []
    for folder in crates:
        with tempfile.TemporaryDirectory(prefix="vth-check-cargo-") as scratch:
            out.extend(_cargo(subject.entry, folder, Path(scratch)))
    for folder in projects:
        with tempfile.TemporaryDirectory(prefix="vth-check-cmake-") as scratch:
            out.extend(_cmake(subject.entry, folder, Path(scratch)))
    return out
