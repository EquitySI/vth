"""A plugin source that is a git repository read over https (Spec 41 section 15.4).

The catalog is the root ``index.json`` of the repository. One check is ``git ls-remote <url> HEAD``;
its SHA is the cache key, like an ETag. The same SHA as the cached one fetches nothing; another one
runs ``git fetch --depth 1 --filter=tree:0`` into a bare cache repository and ``git cat-file`` reads
the one blob. A copy checked less than ten minutes ago is not checked again, and the remote is
asked at most once per minute, also after a failure. Nothing runs in the background or at start-up.

When the remote cannot be read, the last good copy is served and marked offline; a document with
a lower ``revision`` than the cached one is refused. With no copy at all the catalog is
unavailable. No folder is walked and no host but the repository's is contacted: every process is
git, with the settings and the environment of Spec 37 section 7.
"""

from __future__ import annotations

import io
import json
import os
import re
import subprocess
import tarfile
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from vector_trading.errors import ConfigError, DataError
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_check import _child_env
from vector_trading.services.plugin_sources.base import (
    CatalogUnavailable,
    FileMissing,
    FileTooLarge,
    Listing,
    SourceCatalog,
    StagedFolder,
)
from vector_trading.services.plugin_sources.index import CATALOG_PATH, MAX_INDEX_BYTES, read_index

__all__ = ["FRESH_SECONDS", "RETRY_SECONDS", "GitSource", "cache_root"]

#: A copy checked this recently is not checked again.
FRESH_SECONDS = 600.0
#: The remote is asked at most once per this long, whatever the outcome.
RETRY_SECONDS = 60.0

_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_FILE_PATH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)*")
_LFS = b"version https://git-lfs.github.com/spec/"
_MISSING = ("does not exist", "not a valid object name", "bad revision")
_HEAD_REF = "refs/vth/head"


def cache_root() -> Path:
    """``~/.vector-trading/plugins/cache``: one bare repository and one state file per source."""
    return Path.home() / ".vector-trading" / "plugins" / "cache"


def _stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run_bytes(argv: list[str], *, timeout: float) -> subprocess.CompletedProcess[bytes]:
    """A git process whose output is bytes (an image, a folder): the environment of every git
    process of vth, no stdin, no shell."""
    try:
        return subprocess.run(  # noqa: S603 (an argv list, never a shell)
            argv, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout,
            env=_child_env(os.environ), check=False,
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        raise DataError(f"git took longer than {timeout:.0f} s") from None
    except OSError as error:
        reason = error.strerror or type(error).__name__
        raise DataError(f"cannot start git: {rules._clean(reason, 200)}") from None


class GitSource:
    """The ``PluginSource`` of one repository. ``cache`` is the folder of the bare repository and
    the state file (default ``~/.vector-trading/plugins/cache``); ``clock`` gives seconds."""

    def __init__(
        self,
        source_id: str,
        url: str,
        *,
        title: str = "",
        cache: Path | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.id = source_id
        self.url = url
        self.title = title or source_id
        host = urlsplit(url).netloc or "the repository host"
        self.hosts: tuple[str, ...] = (host,)
        self.sends = (
            f"git requests to {host} for the repository path (the URL path, git's headers and "
            "user agent, your IP address and your own git credentials); nothing about this "
            "machine, the installed plugins, the usage or the datasets"
        )
        self._cache = cache
        self._clock = clock
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ the cache on disk

    @property
    def _root(self) -> Path:
        return self._cache if self._cache is not None else cache_root()

    @property
    def repository(self) -> Path:
        return self._root / f"{self.id}.git"

    @property
    def _state_file(self) -> Path:
        return self._root / f"{self.id}.json"

    def _load(self) -> dict[str, Any]:
        """The state of the cache: ``commit``, ``text``, ``checked``, ``attempted``, ``error``;
        empty when there is none or it is not a state of this repository."""
        try:
            state = json.loads(self._state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(state, dict) or state.get("url") != self.url:
            return {}
        return state

    def _save(self, state: dict[str, Any]) -> None:
        self._root.mkdir(parents=True, exist_ok=True)
        scratch = self._state_file.with_name(f".{self._state_file.name}.tmp")
        scratch.write_text(json.dumps({**state, "url": self.url}, sort_keys=True), encoding="utf-8")
        os.replace(scratch, self._state_file)

    def _view(self, state: dict[str, Any], *, offline: bool) -> SourceCatalog:
        """The catalog of the state's text; ``ConfigError`` when the stored copy no longer
        parses."""
        commit = state["commit"]
        index = read_index(state["text"], source_id=self.id, commit=commit)
        error = state.get("error") if offline else None
        return SourceCatalog(
            self.id, commit, index.revision, index.generated_at,
            _stamp(float(state.get("checked", 0.0))), offline, error, index.entries,
        )  # fmt: skip

    def _cached(self, state: dict[str, Any]) -> bool:
        try:
            ok = isinstance(state.get("text"), str) and bool(
                _SHA.fullmatch(state.get("commit", ""))
            )
            if ok:
                read_index(state["text"], source_id=self.id, commit=state["commit"])
        except ConfigError:
            return False
        return ok

    # ------------------------------------------------------------------ git

    def _git(self, *args: str, timeout: float = rules.GIT_TIMEOUT) -> Any:
        return rules._run(["git", *args], timeout=timeout)

    def _in_cache(self, *args: str, timeout: float = rules.GIT_TIMEOUT) -> Any:
        return self._git("-C", str(self.repository), *args, timeout=timeout)

    def _fetch(self) -> tuple[str, str]:
        """Fetch the head of the remote, depth 1, with no trees and no blobs, and read the catalog
        blob of it: ``(commit, text)``."""
        if not (self.repository / "HEAD").is_file():
            self._root.mkdir(parents=True, exist_ok=True)
            made = self._git("init", "--bare", "--quiet", str(self.repository))
            if made.returncode != 0:
                raise DataError("git could not make the plugin cache")
        fetched = self._in_cache(
            "fetch", "--quiet", "--no-tags", "--depth", "1", "--filter=tree:0", self.url,
            f"+HEAD:{_HEAD_REF}", timeout=rules.FETCH_TIMEOUT,
        )  # fmt: skip
        if fetched.returncode != 0:
            raise rules._git_failed(self.url, fetched)
        head = self._in_cache("rev-parse", "--verify", f"{_HEAD_REF}^{{commit}}")
        commit = (head.stdout or "").strip()
        if head.returncode != 0 or not _SHA.fullmatch(commit):
            raise DataError(f"git could not read {self.url}: it named no default branch head")
        raw = self.read_file(commit, CATALOG_PATH, limit=MAX_INDEX_BYTES)
        try:
            return commit, raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ConfigError(f"the catalog of {self.id} is not UTF-8 text") from None

    def _refresh(self, state: dict[str, Any], now: float) -> dict[str, Any]:
        """The state after one read of the remote; raises when the remote or the document fails."""
        rules._require_git(self.url)
        head = rules._resolve_head(self.url)
        if state.get("commit") == head and self._cached(state):
            return {**state, "checked": now, "attempted": now, "error": None}
        commit, text = self._fetch()
        index = read_index(text, source_id=self.id, commit=commit)
        if self._cached(state):
            before = read_index(state["text"], source_id=self.id, commit=state["commit"]).revision
            if before is not None and index.revision is not None and index.revision < before:
                raise ConfigError(
                    f"the catalog of {self.id} has revision {index.revision}, below the cached "
                    f"{before}: a catalog is never rolled back"
                )
        return {
            "commit": commit, "text": text, "checked": now, "attempted": now, "error": None,
        }  # fmt: skip

    # ------------------------------------------------------------------ the catalog

    def catalog(self, *, refresh: bool = False) -> SourceCatalog:
        """The catalog, from the local copy when it is younger than ten minutes, else after one
        check of the remote (at most one per minute). ``refresh`` skips the ten minutes, never the
        minute. A failed check serves the last good copy marked offline; with none,
        ``CatalogUnavailable``."""
        with self._lock:
            state = self._load()
            now = self._clock()
            have = self._cached(state)
            failed = state.get("error") is not None
            if (
                have
                and not failed
                and not refresh
                and now - float(state["checked"]) < FRESH_SECONDS
            ):
                return self._view(state, offline=False)
            if now - float(state.get("attempted", -RETRY_SECONDS)) < RETRY_SECONDS:
                return self._served(state, have, failed)
            try:
                state = self._refresh(state, now)
                self._save(state)
                return self._view(state, offline=False)
            except (ConfigError, DataError) as exc:
                state = {**state, "attempted": now, "error": rules._clean(str(exc), 300)}
                self._save_quietly(state)
                return self._served(state, have, True)

    def _served(self, state: dict[str, Any], have: bool, failed: bool) -> SourceCatalog:
        if have:
            return self._view(state, offline=failed)
        reason = state.get("error")
        raise CatalogUnavailable(f"catalog unavailable{f': {reason}' if reason else ''}")

    def _save_quietly(self, state: dict[str, Any]) -> None:
        try:
            self._save(state)
        except OSError:
            return

    # ------------------------------------------------------------------ files of the pin

    def read_file(self, commit: str, path: str, *, limit: int) -> bytes:
        """The bytes of ``path`` at ``commit`` in the cache (git fetches a missing object from the
        remote, as any partial clone does); ``FileMissing`` when the commit has none,
        ``FileTooLarge`` when it is larger than ``limit``, ``DataError`` when it cannot be read."""
        if not _SHA.fullmatch(commit) or len(path) > 200 or not _FILE_PATH.fullmatch(path):
            raise FileMissing(path[:80])
        spec = f"{commit}:{path}"
        size = self._in_cache("cat-file", "-s", spec, timeout=rules.FETCH_TIMEOUT)
        if size.returncode != 0:
            text = (size.stderr or "").lower()
            if any(word in text for word in _MISSING):
                raise FileMissing(path)
            raise rules._git_failed(self.url, size)
        if not (size.stdout or "").strip().isdigit() or int(size.stdout) > limit:
            raise FileTooLarge(f"{path} is larger than {limit} bytes")
        argv = ["git", "-C", str(self.repository), "cat-file", "blob", spec]
        done = _run_bytes(argv, timeout=rules.FETCH_TIMEOUT)
        if done.returncode != 0:
            raise DataError(f"git could not read {rules._clean(path, 100)} of {self.url}")
        if len(done.stdout) > limit:
            raise FileTooLarge(f"{path} is larger than {limit} bytes")
        return done.stdout

    def stage(self, listing: Listing, version: str, commit: str, into: Path) -> StagedFolder:
        """The files of ``version`` of a JS item at ``commit``, written as plain files into the
        empty folder ``into``. Refused: a link, a submodule, a name that is not a plain file name,
        a Git LFS pointer, and more files or bytes than a plugin may have."""
        from vector_trading.services import plugin_js

        folder = listing.entry.version(version).folder
        if folder is None or not _SHA.fullmatch(commit):
            raise ConfigError(f"{listing.id} {version} is not a folder of {self.id}")
        where = f"{self.url} at {commit}"
        found = self._in_cache(
            "ls-tree", "-r", "-l", "-z", "--full-tree", commit, "--", f"{folder}/",
            timeout=rules.FETCH_TIMEOUT,
        )  # fmt: skip
        if found.returncode != 0:
            raise rules._git_failed(self.url, found)
        files: list[tuple[str, str, int]] = []
        for record in filter(None, (found.stdout or "").split("\0")):
            meta, _, name = record.partition("\t")
            fields = meta.split()
            size = int(fields[3]) if len(fields) == 4 and fields[3].isdigit() else 0
            files.append((name[len(folder) + 1 :], fields[0], size))
        if not files:
            raise ConfigError(f"{where} has no folder {folder}")
        _checks, problems = plugin_js._assess(where, files)
        if problems:
            raise ConfigError(problems[0].partition(": ")[2])
        tree = self._in_cache("rev-parse", "--verify", f"{commit}:{folder}")
        content = (tree.stdout or "").strip()
        if tree.returncode != 0 or not _SHA.fullmatch(content):
            raise rules._git_failed(self.url, tree)
        archive = _run_bytes(
            ["git", "-C", str(self.repository), "archive", "--format=tar", f"{commit}:{folder}"],
            timeout=rules.FETCH_TIMEOUT,
        )  # fmt: skip
        if archive.returncode != 0:
            raise DataError(f"git could not read {folder} of {self.url}")
        self._unpack(archive.stdout, {name for name, _m, _s in files}, into, where)
        return StagedFolder(into, commit, content)

    @staticmethod
    def _unpack(tarball: bytes, allowed: set[str], into: Path, where: str) -> None:
        from vector_trading.services import plugin_js_store

        seen: set[str] = set()
        total = 0
        with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:") as tar:
            for member in tar:
                if member.isdir():
                    continue
                name = member.name
                total += member.size
                if (
                    not member.isreg()
                    or name not in allowed
                    or name in seen
                    or total > plugin_js_store.MAX_BYTES
                ):
                    raise ConfigError(f"{where} gave an unexpected file: {rules._clean(name, 100)}")
                extracted = tar.extractfile(member)
                if extracted is None:
                    raise ConfigError(f"{where} gave an unreadable file: {rules._clean(name, 100)}")
                data = extracted.read()
                if data.startswith(_LFS):
                    raise ConfigError(f"{where} uses Git LFS; vth plugins does not download it")
                seen.add(name)
                target = into / PurePosixPath(name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "xb") as out:
                    out.write(data)
        if seen != allowed:
            raise ConfigError(f"{where} gave other files than it lists")
