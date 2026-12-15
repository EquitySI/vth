"""The prebuilt-wheel install of a catalog package (PLG-36; Spec 41 section 15.2 ``wheels``).

A package that ships compiled code (``[tool.vth] native = true``) is never built on the person's
machine. The community repository's workflow builds its wheels from the reviewed source and lists
them in the catalog line as ``wheels: [{file, platform, sha256, bytes}]``. When the chosen version
has wheels, ``vth plugins install`` takes this path instead of the git build:

1. **select** the wheel whose ``platform`` (a PEP 425 platform tag such as
   ``manylinux_2_28_x86_64``, ``macosx_11_0_arm64`` or ``win_amd64``) runs on this machine
   (:class:`Machine`); a version with wheels but none for this machine is refused with
   ``no prebuilt wheel for <platform>``;
2. **fetch** it from the source (``RawSource.fetch_wheel``: one GET of
   ``raw.githubusercontent.com``, the source's own repository, read only), at most 15 MB;
3. **verify** its size and SHA-256 against the catalog line, its file name (the package, the
   version and a tag this Python runs) and its file list (:func:`wheel_problem`): only the
   package's own import tree ``vth/community_<owner_>/<slug_>/`` and its one dist-info, so a
   wheel with any other top-level folder is refused before pip sees it;
4. **stage** it with ``pip install --no-deps --no-index --target <stage> <file>`` (a wheel is
   unpacked: no build backend, build script or toolchain runs), apply the stage rule and the
   check child of every install, then install the same verified file and verify again;
5. **record** where it came from (``plugin_wheel_record``): pip only names the temporary file,
   so ``list`` and ``update`` read this line to find the catalog, the id and the version.

Every pip run goes through ``plugin_manager``'s process seam and lock; nothing else leaves the
machine.
"""

from __future__ import annotations

import hashlib
import io
import platform
import re
import sys
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any, Final

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import ids
from vector_trading.extensions.catalog import CatalogEntry, CatalogVersion
from vector_trading.extensions.contracts import GROUP_OF_KIND, WHEEL_MAX_BYTES
from vector_trading.extensions.entry import Wheel
from vector_trading.services import plugin_wheel_record
from vector_trading.services.plugin_sources import _clean, namespaced_id
from vector_trading.services.plugin_sources.base import PluginSource, WheelFetcher

__all__ = [
    "Machine",
    "install_wheel",
    "select_wheel",
    "this_machine",
    "verify_wheel",
    "wheel_problem",
    "wheels_of",
]

#: At most this many entries and this many unpacked bytes in a wheel.
MAX_ENTRIES: Final = 10_000
MAX_UNPACKED: Final = 256_000_000

_WHEEL_NAME = re.compile(
    r"(?P<dist>[A-Za-z0-9_.]+)-(?P<version>[A-Za-z0-9_.!+]+)(?:-\d[A-Za-z0-9_.]*)?"
    r"-(?P<python>[a-z0-9_.]+)-(?P<abi>[a-z0-9_.]+)-(?P<platform>[A-Za-z0-9_.]+)\.whl"
)

Notice = Callable[[str], None]
Progress = Callable[..., None]


def _pm() -> ModuleType:
    from vector_trading.services import plugin_manager

    return plugin_manager


def _done(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """``plugin_manager._result``: one ``vt.plugins.change.v1`` document."""
    result: dict[str, Any] = _pm()._result(*args, **kwargs)
    return result


# ---------------------------------------------------------------------- choosing the wheel


@dataclass(frozen=True)
class Machine:
    """What a wheel's platform tag is matched against: ``system`` (``linux``, ``macos``,
    ``windows`` or another ``sys.platform``), ``arch`` (``x86_64``, ``aarch64``, ...), the C
    library (``glibc`` and its version, else musl) on Linux and the macOS version."""

    system: str
    arch: str
    glibc: tuple[int, int] | None = None
    macos: tuple[int, int] | None = None

    @property
    def label(self) -> str:
        """How a message names the machine: ``linux_x86_64``, ``macos_arm64``, ..."""
        arch = "arm64" if self.system in ("macos", "windows") and self.arch == "aarch64" else ""
        return f"{self.system}_{arch or self.arch}"

    def runs(self, tag: str) -> bool:
        """Whether a wheel of the PEP 425 platform tag ``tag`` runs here (``manylinux_2_28_x86_64``,
        ``musllinux_1_2_aarch64``, ``macosx_11_0_arm64``, ``macosx_10_12_universal2``,
        ``win_amd64``, ``win_arm64``; ``any`` runs everywhere)."""
        if tag == "any":
            return True
        if self.system == "linux":
            for legacy, modern in _LEGACY_MANYLINUX.items():
                if tag.startswith(legacy + "_"):
                    tag = modern + tag.removeprefix(legacy)
            found = re.fullmatch(r"(manylinux|musllinux)_(\d+)_(\d+)_(\w+)", tag)
            if found is None or found[4] != self.arch:
                return False
            if found[1] == "musllinux":
                return self.glibc is None
            return self.glibc is not None and (int(found[2]), int(found[3])) <= self.glibc
        if self.system == "macos":
            found = re.fullmatch(r"macosx_(\d+)_(\d+)_(\w+)", tag)
            arch = "arm64" if self.arch == "aarch64" else self.arch
            if found is None or found[3] not in (arch, "universal2"):
                return False
            return self.macos is None or (int(found[1]), int(found[2])) <= self.macos
        if self.system == "windows":
            return tag == {"x86_64": "win_amd64", "aarch64": "win_arm64"}.get(self.arch, "win32")
        return False


_LEGACY_MANYLINUX: Final = {
    "manylinux1": "manylinux_2_5",
    "manylinux2010": "manylinux_2_12",
    "manylinux2014": "manylinux_2_17",
}


def _version(text: str) -> tuple[int, int] | None:
    found = re.match(r"(\d+)\.(\d+)", text)
    return (int(found[1]), int(found[2])) if found else None


def this_machine() -> Machine:
    """The :class:`Machine` this Python runs on."""
    arch = platform.machine().lower()
    arch = {"amd64": "x86_64", "x64": "x86_64", "arm64": "aarch64"}.get(arch, arch)
    if sys.platform.startswith("linux"):
        libc, version = platform.libc_ver()
        return Machine("linux", arch, glibc=_version(version) if libc == "glibc" else None)
    if sys.platform == "darwin":
        return Machine("macos", arch, macos=_version(platform.mac_ver()[0]))
    if sys.platform == "win32":
        return Machine("windows", arch)
    return Machine(sys.platform, arch)


def wheels_of(entry: CatalogEntry, version: str) -> tuple[Wheel, ...]:
    """The wheels the catalog line lists for ``version`` (``wheels/<id>/<version>/...``)."""
    return tuple(w for w in entry.wheels if w.file.split("/")[2] == version)


def select_wheel(entry: CatalogEntry, version: str, machine: Machine) -> Wheel:
    """The wheel of ``version`` whose ``platform`` tag runs on ``machine``; ``ConfigError``
    naming the machine's platform when the version has none for it."""
    listed = wheels_of(entry, version)
    for wheel in listed:
        if machine.runs(wheel.platform):
            return wheel
    others = ", ".join(sorted(w.platform for w in listed)) or "none"
    raise ConfigError(
        f"no prebuilt wheel for {machine.label}: {entry.display} {version} has wheels for "
        f"{others}. vth never builds native code on this machine; nothing was installed"
    )


def _dist(name: str) -> str:
    return re.sub(r"[-_.]+", "_", name).lower()


def _fits(python: str, abi: str) -> bool:
    """Whether this interpreter runs a wheel tagged ``python``-``abi`` (pip checks again)."""
    major, minor = sys.version_info[:2]
    for tag in python.split("."):
        found = re.fullmatch(r"cp(\d)(\d+)", tag)
        if found is not None and int(found[1]) == major:
            if abi == "abi3" and int(found[2]) <= minor:
                return True
            if abi == tag and int(found[2]) == minor:
                return True
        if tag in ("py3", f"py{major}{minor}") and abi == "none":
            return True
    return False


# ---------------------------------------------------------------------- verifying it


def verify_wheel(wheel: Wheel, data: bytes) -> None:
    """``ConfigError`` unless ``data`` is at most 15 MB and has the catalog's size and SHA-256."""
    name = wheel.file.rsplit("/", 1)[-1][:120]
    if wheel.bytes > WHEEL_MAX_BYTES or len(data) > WHEEL_MAX_BYTES:
        raise ConfigError(f"{name} is larger than {WHEEL_MAX_BYTES} bytes; nothing was installed")
    if len(data) != wheel.bytes:
        raise ConfigError(
            f"{name} has {len(data)} bytes, not the {wheel.bytes} the catalog lists; the host may "
            "still serve an older file: try again in a few minutes"
        )
    if hashlib.sha256(data).hexdigest() != wheel.sha256:
        raise ConfigError(
            f"{name} differs from the catalog (sha256); the host may still serve an older file: "
            "try again in a few minutes. Nothing was installed"
        )


def _unsafe(info: zipfile.ZipInfo) -> bool:
    name = info.filename
    parts = name.rstrip("/").split("/") if info.is_dir() else name.split("/")
    if name.startswith("/") or "\\" in name or ":" in name or "\0" in name:
        return True
    if any(part in ("", ".", "..") for part in parts):
        return True
    mode = info.external_attr >> 16
    return (mode & 0o170000) == 0o120000


def wheel_problem(data: bytes, *, name: str, version: str, package: str) -> str | None:
    """The stage rule on a wheel's file list, before pip sees it: ``None`` when the wheel holds
    only ``package``'s import tree (``vth/community_<owner_>/<slug_>/``, native libraries
    included) and the one dist-info ``<dist>-<version>.dist-info/`` with ``METADATA``, ``WHEEL``
    and ``RECORD``; else what is wrong. No ``vth/__init__.py``, no link, no path that leaves the
    folder, no second top-level folder (a ``.data`` folder included)."""
    try:
        infos = zipfile.ZipFile(io.BytesIO(data)).infolist()
    except (zipfile.BadZipFile, ValueError):
        return "the wheel is not a zip archive"
    if len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > MAX_UNPACKED:
        return f"the wheel holds more than {MAX_ENTRIES} files or {MAX_UNPACKED} unpacked bytes"
    info_dir = f"{_dist(name)}-{version}.dist-info"
    tree = package.replace(".", "/") + "/"
    parents = {"vth/", tree.rsplit("/", 2)[0] + "/"}
    names: set[str] = set()
    extra: set[str] = set()
    for info in infos:
        entry = info.filename
        if _unsafe(info) or entry in names:
            return f"the wheel holds the unsafe or repeated path {_clean(entry, 120)!r}"
        names.add(entry)
        top = entry.split("/", 1)[0]
        if top == info_dir:
            continue
        if top == "vth" and (entry.startswith(tree) or (entry in parents and info.is_dir())):
            continue
        if top == "vth":
            return (
                f"the wheel holds {_clean(entry, 120)}, outside {tree}: a package ships only its "
                "own import tree, with no __init__.py above it"
            )
        extra.add(top)
    if extra:
        shown = ", ".join(_clean(e, 60) for e in sorted(extra)[:5])
        return (
            f"the wheel holds the extra top-level folder or file {shown}; it may hold only {tree} "
            f"and {info_dir}/"
        )
    if not {f"{info_dir}/{f}" for f in ("METADATA", "WHEEL", "RECORD")} <= names:
        return f"the wheel has no {info_dir}/ with METADATA, WHEEL and RECORD"
    if not any(n.startswith(tree) for n in names):
        return f"the wheel holds nothing under {tree}"
    return None


def _file_name(wheel: Wheel, name: str, version: str) -> str:
    """The wheel's file name, when it names the package, the version and a tag this Python
    runs; ``ConfigError`` otherwise."""
    base = PurePosixPath(wheel.file).name
    found = _WHEEL_NAME.fullmatch(base)
    if (
        found is None
        or found["dist"].lower() != _dist(name)
        or found["version"] != version
        or wheel.platform not in found["platform"].split(".")
    ):
        raise ConfigError(
            f"{_clean(base, 120)} is not a wheel of {name} {version} for {wheel.platform}"
        )
    if not _fits(found["python"], found["abi"]):
        here = f"{sys.version_info[0]}.{sys.version_info[1]}"
        raise ConfigError(
            f"{_clean(base, 120)} is built for {found['python']}-{found['abi']}, which Python "
            f"{here} cannot load; nothing was installed"
        )
    return base


# ---------------------------------------------------------------------- the install


def install_wheel(
    action: str,
    spec: Any,
    before: dict[str, Any] | None,
    *,
    source: PluginSource,
    entry: CatalogEntry,
    chosen: CatalogVersion,
    dry_run: bool,
    notice: Notice,
    progress: Progress,
) -> dict[str, Any]:
    """Install ``chosen`` of ``entry`` from its prebuilt wheel for this machine (the steps of the
    module docstring); ``vt.plugins.change.v1``. The caller holds the lock (unless a dry run)."""
    pm = _pm()
    parts = namespaced_id(entry.name)
    if parts is None or entry.kind not in GROUP_OF_KIND:
        raise ConfigError(f"{entry.display} is not an <owner>.<slug> package; it has no wheels")
    package = ids.import_path(*parts)
    group = GROUP_OF_KIND[entry.kind]
    spec = replace(spec, kind=pm.MANIFEST_KIND[entry.kind], group=group, package=package)
    progress("resolve", 5.0, "choosing the prebuilt wheel")
    wheel = select_wheel(entry, chosen.version, this_machine())
    file_name = _file_name(wheel, entry.name, chosen.version)
    notice(
        f"wheel: {file_name} for {wheel.platform} ({wheel.bytes} bytes, sha256 "
        f"{wheel.sha256[:16]}...), built by the repository's workflow; nothing is built here"
    )
    if dry_run:
        after = {"version": chosen.version, "commit": chosen.commit}
        return _done(action, spec, before, after, "dry_run")
    record = plugin_wheel_record.make_record(
        package_id=spec.name, version=chosen.version, source=source.id,
        repo=source.url, file=wheel.file, sha256=wheel.sha256,
    )  # fmt: skip
    dist = pm._distribution(spec.name)
    have = pm._source(dist) if dist is not None else None
    if (
        have is not None
        and have["kind"] == "wheel"
        and (have["version"], have["sha256"]) == (chosen.version, wheel.sha256)
        and pm._check(spec.name, None, group)[spec.name]["status"] == "ok"
    ):
        return _done(action, spec, before, before, "unchanged")
    if wheel.bytes > WHEEL_MAX_BYTES:
        raise ConfigError(f"{file_name} is larger than {WHEEL_MAX_BYTES} bytes")
    if not isinstance(source, WheelFetcher):
        raise ConfigError(f"the source {source.id} does not serve prebuilt wheels")
    pm._require_pip()
    progress("inspect", 15.0, "downloading and verifying the wheel")
    data = source.fetch_wheel(wheel.file, sha256=wheel.sha256, size=wheel.bytes)
    verify_wheel(wheel, data)
    problem = wheel_problem(data, name=entry.name, version=chosen.version, package=package)
    if problem is not None:
        return _done(action, spec, before, before, "check_failed", problem)
    pip = [sys.executable, "-m", "pip", "install", "--no-deps", "--no-index", "--no-input"]
    pip.append("--disable-pip-version-check")
    with tempfile.TemporaryDirectory(prefix="vth-wheel-") as tmp:
        path = Path(tmp) / file_name
        path.write_bytes(data)
        stage = Path(tmp) / "stage"
        progress("stage", 30.0, "unpacking the wheel into a stage")
        pm._pip([*pip, "--target", str(stage), str(path)], "stage", timeout=pm.PIP_TIMEOUT,
                url=None, commit=None)  # fmt: skip
        problem, version = pm._namespaced_stage_problem(spec.name, group, package, stage)
        if problem is None and version != chosen.version:
            problem = f"the wheel holds {spec.name} {version}, not {chosen.version}"
        if problem is not None:
            return _done(action, spec, before, before, "check_failed", problem)
        progress("check", 55.0, "checking the stage in a new process")
        staged = pm._check(spec.name, stage, group)[spec.name]
        if staged["status"] != "ok" or staged["version"] != version:
            error = staged["error"] or f"the staged {spec.name} is {staged['status']}"
            return _done(action, spec, before, before, "check_failed", error)
        progress("install", 70.0, "installing")
        pm._pip([*pip, "--force-reinstall", str(path)], "install", timeout=pm.PIP_TIMEOUT,
                url=None, commit=None)  # fmt: skip
    progress("verify", 90.0, "checking the install in a new process")
    found = pm._check(spec.name, None, group)[spec.name]
    if found["status"] != "ok" or found["version"] != version:
        raise DataError(
            f"{spec.name} {version} is installed from its wheel, but a new Python process does "
            f"not load it: {found['error'] or found['status']}. Run: vth plugins remove {spec.name}"
        )
    try:
        plugin_wheel_record.write_record(record)
    except OSError as error:
        notice(
            f"{spec.name} {version} is installed, but its source could not be recorded "
            f"({_clean(error.strerror or type(error).__name__, 100)}): vth plugins update "
            f"refuses it until you run: vth plugins install {spec.name} --version {version}"
        )
    return _done(action, spec, before, {"version": version, "commit": None}, "changed")
