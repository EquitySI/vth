"""The plugins that come with the Docker image and the desktop app (Spec 37 section 16.6).

``scripts/bundled_plugins.json`` names each one by its id, its version and its commit. ``build``
runs on the build machine only (``scripts/bundle_plugins.py``). It reads the catalog, refuses a
commit the catalog does not list for that version, installs each package through the install of
today and writes one folder, laid out as ``site-packages`` is:

- the files of each package, as they were installed;
- the ``profile.yaml`` of each market profile, in ``vector_trading/bundled_profiles/``;
- the bundle record ``vector_trading/bundled_plugins.json``, which ``connectors/install_proof.py``
  reads: each plugin with its version, its commit and the SHA-256 of each of its files.

``included`` says which installed plugins came with the program. ``first_start`` copies the bundled
market profiles into a home that has never been used, and leaves a profile that is there as it is.
Neither sends anything.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, Final

from vector_trading.connectors import install_proof
from vector_trading.errors import ConfigError, DataError
from vector_trading.services.settings import Settings, load_settings

if TYPE_CHECKING:
    from vector_trading.extensions.catalog import CatalogVersion
    from vector_trading.services.plugin_install import Item

__all__ = [
    "Pinned",
    "build",
    "commit_of",
    "first_start",
    "included",
    "packages",
    "read_rows",
    "start",
]

logger = logging.getLogger(__name__)

RECORD: Final = "vector_trading/bundled_plugins.json"
PROFILES: Final = "vector_trading/bundled_profiles"
_KEYS: Final = frozenset({"id", "version", "commit"})
_COMMIT: Final = re.compile(r"[0-9a-f]{40}")

Notice = Callable[[str], None]


@dataclass(frozen=True)
class Pinned:
    """One row of ``scripts/bundled_plugins.json``."""

    id: str
    version: str
    commit: str


def read_rows(path: Path) -> tuple[Pinned, ...]:
    """The rows of ``path``; ``ConfigError`` for a row that does not name one plugin, one version
    and one commit, or a plugin named twice."""
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"cannot read {path.name}: {exc}") from exc
    if not isinstance(document, list):
        raise ConfigError(f"{path.name} must be a list of plugins")
    rows: list[Pinned] = []
    for item in document:
        if (
            not isinstance(item, dict)
            or set(item) != _KEYS
            or not all(isinstance(value, str) and value for value in item.values())
            or _COMMIT.fullmatch(item["commit"]) is None
        ):
            raise ConfigError(
                f"each row of {path.name} needs an id, a version and a commit of 40 hex digits"
            )
        rows.append(Pinned(item["id"], item["version"], item["commit"]))
    if len({row.id.replace("/", ".") for row in rows}) != len(rows):
        raise ConfigError(f"{path.name} names a plugin twice")
    return tuple(rows)


# ---- on the build machine ---------------------------------------------------------------------


def _quiet(*_args: Any, **_kwargs: Any) -> None:
    return None


def _resolve(row: Pinned) -> tuple[Item, CatalogVersion]:
    """The catalog's line and version of ``row``; ``ConfigError`` when it lists another commit."""
    from vector_trading.services import plugin_install
    from vector_trading.services.plugin_packages import PACKAGE_KINDS

    item = plugin_install.find_item(row.id)
    chosen = plugin_install.choose(item, row.version, False)
    if chosen.commit != row.commit:
        raise ConfigError(
            f"the catalog does not list commit {row.commit} for {row.id} {row.version}"
        )
    if item.entry.kind != "profile" and item.entry.kind not in PACKAGE_KINDS:
        label = item.entry.label.lower()
        an = "an" if label[0] in "aeio" else "a"
        raise ConfigError(f"{row.id} is {an} {label}, which no program includes")
    return item, chosen


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _line(name: str, row: Pinned, files: Mapping[str, str]) -> dict[str, Any]:
    return {
        "package": name, "version": row.version, "commit": row.commit,
        "files": [{"name": file, "sha256": files[file]} for file in sorted(files)],
    }  # fmt: skip


def _package(row: Pinned, item: Item, out: Path, notice: Notice) -> dict[str, Any]:
    """Install the package and copy the files of its ``RECORD`` to ``out``; its bundle line."""
    from vector_trading.services import plugin_install
    from vector_trading.services import plugin_manager as pm

    doc = plugin_install.install(
        item.id, row.version, settings=load_settings(), notice=notice, progress=_quiet
    )
    if doc["status"] not in ("changed", "unchanged"):
        raise ConfigError(f"{row.id} {row.version} was not installed: {doc.get('error')}")
    importlib.invalidate_caches()
    dist = pm._distribution(item.entry.name)
    stated = None if dist is None else install_proof._stated(dist)
    if dist is None or stated is None or dist.version != row.version:
        raise ConfigError(f"{row.id} {row.version} is installed, but its RECORD cannot be read")
    why, _good = install_proof._files(dist, stated)
    if why is not None:
        raise ConfigError(f"{row.id} {row.version}: {why}")
    files = {name: digest for name, digest in stated.items() if digest is not None}
    record = next(name for name in stated if PurePosixPath(name).name == "RECORD")
    for name in [*files, record]:
        place = PurePosixPath(name)
        if place.is_absolute() or ".." in place.parts:
            raise ConfigError(f"{row.id} {row.version} has a file outside its package: {name}")
        if place.parts[0] == "vector_trading":
            raise ConfigError(f"{row.id} {row.version} has a file of the core: {name}")
        _put(out / place, Path(str(dist.locate_file(name))).read_bytes())
    return _line(dist.metadata["Name"], row, files)


def _profile(row: Pinned, item: Item, chosen: CatalogVersion, out: Path) -> dict[str, Any]:
    """Read and check the ``profile.yaml`` at its commit and write it to ``out``; its line."""
    from vector_trading.extensions.release import in_src
    from vector_trading.services import plugin_profiles
    from vector_trading.services.plugin_install import read_payload

    if chosen.folder is None:
        raise ConfigError(f"{row.id} {row.version} has no files to include")
    beside = frozenset() if in_src(chosen.folder) else frozenset({"assets"})
    text, _commit = read_payload(
        item, chosen.folder, "profile.yaml", plugin_profiles.PROFILE_BYTES, beside=beside,
        commit=row.commit,
    )  # fmt: skip
    with tempfile.TemporaryDirectory(prefix="vth-bundle-") as scratch:
        _place(row, text, load_settings({"VT_HOME": scratch}), dry_run=True)
    data = text.encode("utf-8")
    name = f"{PROFILES}/{item.id}.yaml"
    _put(out / name, data)
    return _line(item.id, row, {name: _digest(data)})


def _put(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def build(rows: Sequence[Pinned], out: Path, *, notice: Notice = _quiet) -> list[dict[str, Any]]:
    """Write the folder ``out`` with every plugin of ``rows`` and the bundle record, and return the
    record. Every row is looked up before the first one is installed. When one is refused, nothing
    is written to ``out``. Without rows no catalog is read."""
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ConfigError(f"{out} is not an empty folder")
    found = [(row, *_resolve(row)) for row in rows]
    out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".bundle-", dir=out.parent))
    try:
        lines = []
        for row, item, chosen in found:
            notice(f"{row.id} {row.version} at {row.commit}")
            if item.entry.kind == "profile":
                lines.append(_profile(row, item, chosen, work))
            else:
                lines.append(_package(row, item, work, notice))
        lines.sort(key=lambda line: str(line["package"]))
        _put(work / RECORD, (json.dumps(lines, indent=1) + "\n").encode("utf-8"))
        work.chmod(0o755)  # mkdtemp makes it private; the image is read by any user
        if out.exists():
            out.rmdir()
        work.replace(out)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return lines


# ---- in the program ---------------------------------------------------------------------------


def _is_profile(line: install_proof.Bundled) -> bool:
    """A profile line is named by its id ``owner/name``; a distribution name has no slash."""
    return "/" in line.package


def packages() -> tuple[install_proof.Bundled, ...]:
    """The Python packages of the bundle record."""
    return tuple(line for line in install_proof.bundled() if not _is_profile(line))


def included(name: str, version: str | None, commit: str | None) -> bool:
    """Whether the bundle record names the installed ``name`` at this version and commit."""
    wanted = install_proof.package_name(name)
    return any(
        install_proof.package_name(line.package) == wanted
        and (line.version, line.commit) == (version, commit)
        for line in install_proof.bundled()
    )


def commit_of(dist: metadata.Distribution) -> str | None:
    """The commit ``direct_url.json`` names, or ``None``."""
    try:
        document = json.loads(dist.read_text("direct_url.json") or "null")
        return str(document["vcs_info"]["commit_id"])
    except (ValueError, KeyError, TypeError):
        return None


def _of_release(text: str) -> bool:
    """Whether ``text`` is the ``src/profile.yaml`` of a release, which states its version."""
    from vector_trading.extensions.profile_file import PROFILE_SCHEMA_V2
    from vector_trading.lazy import yaml

    document = yaml.safe_load(text)
    return isinstance(document, dict) and document.get("schema") == PROFILE_SCHEMA_V2


def _place(row: Pinned, text: str, settings: Settings, *, dry_run: bool) -> dict[str, Any]:
    from vector_trading.services import plugin_profiles
    from vector_trading.services.plugin_sources import registry

    source = registry.sources()[0]
    return plugin_profiles.place_profile(
        row.id, row.version, row.commit, text,
        src=_of_release(text),
        source={"id": source.id, "url": source.url}, settings=settings, dry_run=dry_run,
        notice=_quiet,
    )  # fmt: skip


def first_start(settings: Settings, *, notice: Notice = _quiet) -> list[str]:
    """Copy each bundled market profile into a home that has never been used: one without its
    database. A profile id that a file of the home has already is left as it is. Returns the ids
    that were copied; a profile that cannot be copied is named by ``notice`` and stops nothing."""
    from vector_trading.extensions.profile_file import parse_profile_file
    from vector_trading.services import profiles

    lines = [line for line in install_proof.bundled() if _is_profile(line)]
    if not lines or settings.db_path.exists():
        return []
    copied: list[str] = []
    for line in lines:
        try:
            ((name, digest),) = line.files.items()
            data = (install_proof.BUNDLE_FILE.parents[1] / name).read_bytes()
            if _digest(data) != digest:
                raise ConfigError("its file is not the one of the bundle record")
            text = data.decode("utf-8")
            row = Pinned(line.package, line.version, line.commit)
            market_id = parse_profile_file(text, src=_of_release(text)).market_id
            held = profiles.profile_files(settings).get(market_id)
            if held is not None and not held.builtin:
                continue
            if _place(row, text, settings, dry_run=False)["status"] == "changed":
                copied.append(line.package)
        except (ConfigError, DataError, OSError, ValueError) as exc:
            notice(f"{line.package} {line.version} was not copied into this home: {exc}")
    return copied


def _named_home(argv: Sequence[str], env: Mapping[str, str]) -> str | None:
    """The home a run names: ``--home`` of its command line, else ``VT_HOME``."""
    for at, word in enumerate(argv):
        if word == "--":
            break
        if word == "--home" and at + 1 < len(argv):
            return argv[at + 1]
        if word.startswith("--home="):
            return word.partition("=")[2]
    return env.get("VT_HOME")


def start(argv: Iterable[str] | None = None) -> None:
    """The first start of a program with bundled plugins (``docker/entrypoint.sh`` and the desktop
    program): ``first_start`` of the home the run names. It never stops the start."""
    words = list(sys.argv[1:] if argv is None else argv)
    home = _named_home(words, os.environ)
    if not home:
        return
    try:
        first_start(load_settings({**os.environ, "VT_HOME": home}), notice=logger.warning)
    except Exception as exc:  # the program starts without them
        logger.warning("the bundled market profiles were not copied: %s", exc)


if __name__ == "__main__":
    start()
