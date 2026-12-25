"""The releases of a repository address (Spec 37 section 4.1): which commit is installed, where the
plugin is in it, and whose plugin it is.

A release is a git tag ``v<version>``, with ``<folder>/`` in front for a plugin in a folder of its
repository; the tag ``yanked/v<version>`` takes that release back. ``read`` asks the address for
those names once; everything else here is pure: text in, a choice or a ``ConfigError`` out.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import ids, names
from vector_trading.extensions.catalog import version_key
from vector_trading.extensions.kinds import PLUGIN_KINDS
from vector_trading.extensions.release import MANIFEST_OF, VERSION, Shape, release_tag

__all__ = [
    "Chosen",
    "Releases",
    "check_folder",
    "choose",
    "choose_update",
    "identify",
    "locate",
    "moved",
    "parse",
    "patterns",
    "read",
]

#: The most an address may answer with. A cut list could hide a yanked tag, so more is refused.
ANSWER_LIMIT: Final = 4_000_000
FOLDER_PARTS: Final = 4
_COMMIT: Final = re.compile(r"[0-9a-f]{40}")
_PART: Final = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}")
_YANKED: Final = "yanked"
_NEWEST: Final = 5
#: An address that names a login: only this host, spelled like this.
_LOGIN: Final = re.compile(
    r"https://github\.com/([A-Za-z0-9-]{1,39})/([A-Za-z0-9._-]{1,100}?)(?:\.git)?"
)
#: The top folders of a repository of many owners, by kind and as they were before the kinds.
_SHARED_TOPS: Final = frozenset({*PLUGIN_KINDS, "plugins", "data", "broker"})
_ID_TOPS: Final = frozenset({"data", "execution", "broker"})


# ------------------------------------------------------------------------ what the address says


@dataclass(frozen=True)
class Releases:
    """What an address answered: the ``head`` commit of its default branch, the commit of each
    released version and the versions that are yanked."""

    head: str | None
    tags: Mapping[str, str]
    yanked: frozenset[str] = frozenset()

    def versions(self, *, stable: bool = False) -> list[str]:
        """The released versions, highest first; ``stable`` leaves out prereleases and yanked
        ones."""
        found = [
            version
            for version in self.tags
            if not stable or ("-" not in version and version not in self.yanked)
        ]
        return sorted(found, key=lambda version: (version_key(version), version), reverse=True)


def check_folder(folder: str) -> str:
    """``--folder``: 1 to 4 plain parts, none of them hidden, ``..`` or an option of git."""
    parts = folder.split("/")
    if (
        len(parts) > FOLDER_PARTS
        or not all(_PART.fullmatch(part) for part in parts)
        or parts[0] == _YANKED
    ):
        raise ConfigError(
            "--folder must be a folder of the repository, such as page/owner/name: 1 to "
            f"{FOLDER_PARTS} parts of letters, digits, '.', '_' and '-'"
        )
    return folder


def _prefixes(folder: str) -> tuple[str, str]:
    """The ref names of a release and of a yank, up to the version."""
    under = f"{folder}/" if folder else ""
    return f"refs/tags/{under}v", f"refs/tags/{_YANKED}/{under}v"


def patterns(folder: str) -> list[str]:
    """The patterns of the one ``git ls-remote``: the head, the releases and the yanks."""
    return ["HEAD", *(f"{prefix}*" for prefix in _prefixes(folder))]


def _version(ref: str, prefix: str) -> str | None:
    version = ref.removeprefix(prefix)
    if version == ref or not VERSION.fullmatch(version):
        return None
    try:
        version_key(version)
    except ConfigError:
        return None
    return version


def parse(text: str, folder: str) -> Releases:
    """The answer of ``git ls-remote``. git matches a pattern at the end of a ref name, so whole
    names are compared here. An annotated tag has a second line, ``<ref>^{}``, with the commit it
    stands for: that one counts."""
    release, yank = _prefixes(folder)
    head: str | None = None
    tags: dict[str, str] = {}
    peeled: dict[str, str] = {}
    yanked: set[str] = set()
    for line in text.split("\n"):
        commit, _, ref = line.partition("\t")
        if not _COMMIT.fullmatch(commit):
            continue
        name = ref.removesuffix("^{}")
        if ref == "HEAD":
            head = commit
        elif (version := _version(name, release)) is not None:
            (tags if name == ref else peeled)[version] = commit
        elif (version := _version(name, yank)) is not None:
            yanked.add(version)
    return Releases(head, {**tags, **peeled}, frozenset(yanked))


def read(url: str, folder: str) -> Releases:
    """Ask ``url`` for its head and its release tags, in one call."""
    from vector_trading.services import plugin_sources as rules

    argv = ["git", "ls-remote", "--exit-code", url, *patterns(folder)]
    done = rules._run(argv, timeout=rules.GIT_TIMEOUT)
    if done.returncode != 0:
        raise rules._git_failed(url, done)
    text = done.stdout or ""
    if len(text) > ANSWER_LIMIT:
        raise DataError(f"{url} names more tags than vth reads; nothing was changed")
    return parse(text, folder)


# ------------------------------------------------------------------------------- which commit


@dataclass(frozen=True)
class Chosen:
    """The commit to install. ``version`` is the release at that commit, if there is one. ``by`` is
    what chose it: a ``release``, whose manifest must state its version, a ``commit`` that a person
    named, or the ``head`` of an address without a release."""

    commit: str
    version: str | None
    by: Literal["release", "commit", "head"]


def _tagged(found: Releases, commit: str) -> str | None:
    """The version of the release at ``commit``. A commit that only yanked releases name is
    refused: it is that yanked release, whatever led to it."""
    here = [version for version in found.versions() if found.tags[version] == commit]
    free = [version for version in here if version not in found.yanked]
    if here and not free:
        raise _is_yanked(here[0], f"the commit {commit} is the release {here[0]}, which")
    return free[0] if free else None


def _is_yanked(version: str, what: str) -> ConfigError:
    return ConfigError(
        f"{what} is yanked; to install it anyway, name it with --version {version} and add "
        "--allow-yanked"
    )


def _head(found: Releases, url: str) -> Chosen:
    if found.head is None:
        raise DataError(
            f"git could not read {url}: it named no default branch head. Check the URL and your "
            "git sign-in for that host."
        )
    return Chosen(found.head, _tagged(found, found.head), "head")


def choose(
    found: Releases,
    url: str,
    *,
    version: str | None = None,
    commit: str | None = None,
    allow_yanked: bool = False,
) -> Chosen:
    """The commit that an install takes: ``commit``; else the release ``version``; else the highest
    release that is neither a prerelease nor yanked; else the head."""
    if version is not None and commit is not None:
        raise ConfigError("give --version or --commit, not both")
    if commit is not None:
        return Chosen(commit, _tagged(found, commit), "commit")
    if version is None or version == "latest":
        stable = found.versions(stable=True)
        if not stable:
            return _head(found, url)
        return Chosen(found.tags[stable[0]], stable[0], "release")
    if version not in found.tags:
        shown = "".join(c if c.isprintable() else " " for c in version[:64])
        newest = ", ".join(found.versions()[:_NEWEST])
        raise ConfigError(
            f"{url} has no release {shown} (a tag such as {release_tag('1.0.0')}); "
            + (f"the newest are {newest}" if newest else "it has no release")
        )
    if version in found.yanked and not allow_yanked:
        raise _is_yanked(version, f"{version} of {url}")
    return Chosen(found.tags[version], version, "release")


def _age(version: str) -> tuple[Any, ...]:
    """A key of an installed version, which may be no release version: pip writes ``1.0.0-rc.1`` as
    ``1.0.0rc1``. Such a one is below the release it starts with; any other is below them all."""
    try:
        return version_key(version)
    except ConfigError:
        start = re.match(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?=\D)", version)
        return () if start is None else version_key(f"{start[0]}-0")


def moved(url: str, version: str) -> ConfigError:
    """The refusal of a release that is another commit than the installed one of its version."""
    return ConfigError(
        f"{release_tag(version)} of {url} was moved; remove the plugin and install it again if you "
        "trust the change"
    )


def choose_update(
    found: Releases,
    url: str,
    *,
    installed: str,
    at: str | None,
    version: str | None = None,
    commit: str | None = None,
    allow_yanked: bool = False,
) -> Chosen | None:
    """The commit that an update of ``installed`` (from the commit ``at``) takes: ``version`` or
    ``commit`` when named, else the highest release above it, else ``None``: it stays. An address
    with no release at all is followed at its head."""
    version = None if version == "latest" else version
    if version is not None or commit is not None:
        named = choose(found, url, version=version, commit=commit, allow_yanked=allow_yanked)
    elif not found.tags:
        return _head(found, url)
    else:
        stable = found.versions(stable=True)
        if stable and _age(stable[0]) > _age(installed):
            return Chosen(found.tags[stable[0]], stable[0], "release")
        if found.tags.get(installed, at) != at:
            raise moved(url, installed)
        return None
    if named.by == "release" and named.version == installed and named.commit != at:
        raise moved(url, installed)
    return named


# ------------------------------------------------------------------------ where the plugin is


def locate(
    held: Collection[str],
    *,
    where: str,
    version: str | None,
    own_folder: bool = False,
    any_kind: bool = False,
    hint: str = "",
) -> tuple[Shape, str]:
    """``(shape, folder)`` of the one plugin among the files ``held``, by its manifest; ``folder``
    is relative to theirs. A release has it in ``src/`` (a package: at the top); one made before
    that has a folder named after its ``version``. With ``own_folder`` the files may also be those
    of a page itself, and with ``any_kind`` those of a version folder of any kind."""
    looked = ", ".join(MANIFEST_OF.values())
    bare = {shape: path.rpartition("/")[2] for shape, path in MANIFEST_OF.items()}
    found = [(shape, path) for shape, path in MANIFEST_OF.items() if path in held]
    if not found and version is not None:
        found = [
            (s, f"{version}/{name}") for s, name in bare.items() if f"{version}/{name}" in held
        ]
        looked += f", and the same files in {version}/"
    if not found and own_folder:
        found = [(s, n) for s, n in bare.items() if n in held and (any_kind or s == "page")]
    if not found:
        raise ConfigError(f"no plugin in {where}: looked for {looked}{hint}")
    if len(found) > 1:
        raise ConfigError(
            f"{where} holds more than one plugin: {', '.join(path for _shape, path in found)}"
        )
    ((shape, path),) = found
    return shape, path.rpartition("/")[0]


# ----------------------------------------------------------------------------- whose plugin it is


def _of_folder(folder: str) -> tuple[str, str] | None:
    """``(owner, name)`` that a folder of a shared repository states: ``<kind>/<owner>/<name>``, or
    as before the kinds ``data/<owner>.<name>``. ``None`` for any other folder."""
    parts = folder.split("/")
    if parts[0] in _ID_TOPS and len(parts) == 2 and "." in parts[1]:
        owner, _, name = parts[1].partition(".")
        return owner, name
    if parts[0] in _SHARED_TOPS and len(parts) >= 3:
        return parts[1], parts[2]
    return None


def _check_maintainer(shown: str, url: str, folder: str) -> None:
    """The owner ``equitysi`` needs an address of EquitySI, and in a repository of many owners the
    folder of ``equitysi``: a stranger's folder there is never one of theirs."""
    if not names.is_official(ids.MAINTAINER_OWNER, {"kind": "git", "url": url}, ()):
        raise ConfigError(f"{shown} is a name of EquitySI; this address is not theirs")
    stated = _of_folder(folder)
    if stated is None and folder.split("/")[0] not in _SHARED_TOPS:
        return
    if stated is None or stated[0] != ids.MAINTAINER_OWNER:
        raise ConfigError(f"{shown} is a name of EquitySI; the folder {folder} is not theirs")


def _split_package(name: str) -> tuple[str, str] | None:
    """``(owner, slug)`` of a package whose name states its owner, or of one of the packages of
    EquitySI that shipped before that; ``None`` for a name without an owner."""
    legacy = ids.legacy_package(name)
    if legacy is not None:
        return legacy.owner, legacy.slug
    return ids.parse_python_id(name, maintainer=True) if "." in name else None


def identify(
    url: str, folder: str, typed: str | None, stated: str | None, *, package: bool
) -> tuple[str, str | None]:
    """``(id, notice)`` of the plugin at ``folder`` of ``url``.

    ``stated`` is the name in its manifest: the distribution name of a ``package``, the name of a
    page, ``None`` for a profile or a recipe, which take the last part of the folder or of the
    address. ``typed`` is the name a person gave, if any. The id of a package is its distribution
    name. ``notice`` says that nothing at the address shows the owner."""
    match = _LOGIN.fullmatch(url)
    login = None if match is None else match[1].lower()
    in_folder = _of_folder(folder) if folder else None
    given = None if typed is None else names.split(typed)
    if in_folder is not None and given is not None and given != in_folder:
        raise ConfigError(
            f"{'/'.join(folder.split('/')[:3])} is a plugin of {in_folder[0]}, not {typed}"
        )
    if typed is not None and given is not None and given[0] == ids.MAINTAINER_OWNER:
        _check_maintainer(typed, url, folder)  # before any other reason to refuse the name
    if package:
        plugin_id, owner = _package_id(url, folder, typed, given, str(stated), login, in_folder)
    else:
        plugin_id, owner = _copy_id(url, folder, typed, given, stated, login, in_folder)
    ours = login == ids.MAINTAINER_OWNER  # the shared repository, whose folders are checked
    if owner in (None, login) or (ours and in_folder is not None):
        return plugin_id, None
    return plugin_id, f"{plugin_id}: nothing at this address shows that it is a plugin of {owner}"


def _needs_name() -> ConfigError:
    return ConfigError(
        "give the name of the plugin too, in full (<owner>/<name>, or the exact name of its "
        "package): only an address at https://github.com says whose it is"
    )


def _package_id(
    url: str,
    folder: str,
    typed: str | None,
    given: tuple[str, str] | None,
    stated: str,
    login: str | None,
    in_folder: tuple[str, str] | None,
) -> tuple[str, str | None]:
    parts = _split_package(stated)
    if in_folder is not None and parts != in_folder:
        raise ConfigError(f"{folder} holds the package {stated}, not {'.'.join(in_folder)}")
    exact = typed is not None and ids.pip_key(typed) == ids.pip_key(stated)
    if typed is not None and not exact and (given is None or given != parts):
        raise ConfigError(f"the package at this address is called {stated}, not {typed}")
    if typed is None and login is None:
        raise _needs_name()
    if parts is None:
        return stated, None
    # the exact name of a package that shipped before the owners may come from anywhere: a person
    # typed it, and only an address of EquitySI makes it official
    if ids.legacy_package(stated) is not None and exact:
        return stated, None
    if parts[0] == ids.MAINTAINER_OWNER:
        _check_maintainer(typed or stated, url, folder)
    elif typed is None and parts[0] not in (login, in_folder and in_folder[0]):
        raise ConfigError(
            f"the package at this address is called {stated}, which is not a name of {login}; to "
            "install it, give that name"
        )
    return stated, parts[0]


def _copy_id(
    url: str,
    folder: str,
    typed: str | None,
    given: tuple[str, str] | None,
    stated: str | None,
    login: str | None,
    in_folder: tuple[str, str] | None,
) -> tuple[str, str]:
    if typed is not None and given is None:
        raise ConfigError(
            f"{typed[:60]!r} is no plugin id in full: give the full id <owner>/<name>"
        )
    if in_folder is not None:
        name = in_folder[1]
        if stated not in (None, name):
            raise ConfigError(f"{folder} holds the page {stated}, not {name}")
    elif stated is not None:
        name = stated
    else:
        name = folder.rpartition("/")[2] or url.rpartition("/")[2].removesuffix(".git").lower()
    if given is not None:
        owner = given[0]
        if given[1] != name:
            raise ConfigError(f"the plugin at this address is called {name}, not {typed}")
    elif login is None:
        raise _needs_name()
    else:
        owner = in_folder[0] if in_folder is not None else login
    plugin_id = ids.js_id(owner, name, maintainer=True)
    if owner == ids.MAINTAINER_OWNER:
        _check_maintainer(typed or plugin_id, url, folder)
    return plugin_id, owner
