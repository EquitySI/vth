"""A plugin source that is a public GitHub repository, read over HTTPS (Spec 41 section 15.4).

The catalog is the root ``index.json`` of the repository. It, the entry texts and the images are
read by a GET from ``raw.githubusercontent.com`` with ``If-None-Match`` (``raw_http.py``): a ``304``
costs no body. The copy on disk keeps the body and its ETag. A copy checked less than ten minutes
ago is not checked again, and the host is asked at most once per minute, also after a failure.
Each read of the catalog that the host answers also reads the root ``releases.json``, the time of
every release (``release_times.py``), in the same way; without it the versions have no date.
Nothing runs in the background or at start-up.

When the host cannot be read, the last good copy is served and marked offline; a document with a
lower ``revision`` than the cached one is refused. With no copy at all the catalog is unavailable. A
file of a release is read at the release's commit: its bytes never change, so a copy that is kept is
never asked for again. A file the host does not have is not asked for again for ten minutes. The
files of a version to install come from git over https to the repository's host, anonymously,
through the staging seam of the JS installer (``plugin_js``), or, for a package, by pip from git at
the version's commit; nothing else leaves the machine. No prebuilt wheel is fetched.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions import ids
from vector_trading.services import plugin_sources as rules
from vector_trading.services.plugin_sources.base import (
    CatalogUnavailable,
    FileMissing,
    Listing,
    SourceCatalog,
    StagedFolder,
)
from vector_trading.services.plugin_sources.index import CATALOG_PATH, read_index
from vector_trading.services.plugin_sources.raw_http import (
    CATALOG_BYTES,
    RAW_BRANCH,
    RAW_HOST,
    RawHttp,
    RawTransport,
    raw_path,
)
from vector_trading.services.plugin_sources.release_times import (
    RELEASES_BYTES,
    RELEASES_PATH,
    release_times,
)
from vector_trading.services.plugin_sources.stage_git import stage_folder

__all__ = ["FRESH_SECONDS", "RETRY_SECONDS", "RawSource", "cache_root", "content_id"]

#: A copy checked this recently is not checked again.
FRESH_SECONDS = 600.0
#: The host is asked at most once per this long, whatever the outcome.
RETRY_SECONDS = 60.0


def cache_root() -> Path:
    """``~/.vector-trading/plugins/cache``: one state file and one folder of files per source."""
    return Path.home() / ".vector-trading" / "plugins" / "cache"


def _stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write(path: Path, data: bytes) -> None:
    """Write the file whole or not at all; two threads that write it at once do not share a scratch
    file, so a reader never sees half of a body that is then kept for good."""
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(f".{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    scratch.write_bytes(data)
    os.replace(scratch, path)


def content_id(folder: Path) -> str:
    """A name for the files of ``folder``: the SHA-256 of every relative path and the SHA-256 of
    every file, in path order. A version released again with other files has another one."""
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        digest.update(path.relative_to(folder).as_posix().encode())
        digest.update(b"\0" + hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


class RawSource:
    """The ``PluginSource`` of one GitHub repository. ``cache`` is the folder of the state files
    (default ``~/.vector-trading/plugins/cache``), ``clock`` gives seconds, ``http`` is the
    transport (the real one reads ``raw.githubusercontent.com``) and ``stage_url`` is where git
    reads the files of a version to install (default ``url``; a test names a local repository)."""

    def __init__(
        self,
        source_id: str,
        url: str,
        *,
        title: str = "",
        cache: Path | None = None,
        clock: Callable[[], float] = time.time,
        http: RawTransport | None = None,
        stage_url: str | None = None,
    ) -> None:
        base = raw_path(url, CATALOG_PATH)  # refuses a repository that is not on github.com
        self.id = source_id
        self.url = url
        self.title = title or source_id
        git_host = urlsplit(url).hostname or "github.com"
        self.hosts: tuple[str, ...] = (RAW_HOST, git_host)
        self.sends = (
            f"{RAW_HOST}: an HTTPS GET of {base}, of {raw_path(url, RELEASES_PATH)} (when each "
            "version was released) and of the entry and image paths that the first of them lists, "
            "also at the commit of a release: a plugin's README.md and the pictures it "
            "names when you open the plugin, and the manifest of a version of which this machine "
            "has no copy (the request line, the standard HTTP headers and If-None-Match; no "
            "credential, cookie or identifier of this machine, you or the installed items; "
            f"redirects are not followed); {git_host}: git over https, anonymous, only when you "
            "install a version, for that version's folder"
        )
        self._cache = cache
        self._clock = clock
        self._http: RawTransport = http if http is not None else RawHttp()
        self._stage_url = stage_url or url
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ the cache on disk

    @property
    def _root(self) -> Path:
        return self._cache if self._cache is not None else cache_root()

    @property
    def _state_file(self) -> Path:
        return self._root / f"{self.id}.json"

    def _load(self) -> dict[str, Any]:
        """The state of the cache: ``text``, ``etag``, ``digest``, ``checked``, ``attempted``,
        ``error``, ``releases``, ``releases_etag``; empty when there is none or it is not a state
        of this repository."""
        try:
            state = json.loads(self._state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(state, dict) or state.get("url") != self.url:
            return {}
        return state

    def _save(self, state: dict[str, Any]) -> None:
        _write(self._state_file, json.dumps({**state, "url": self.url}, sort_keys=True).encode())

    def _save_quietly(self, state: dict[str, Any]) -> None:
        try:
            self._save(state)
        except OSError:
            return

    def _view(self, state: dict[str, Any], *, offline: bool) -> SourceCatalog:
        """The catalog of the state's text; ``ConfigError`` when the stored copy no longer
        parses."""
        digest = state["digest"]
        index = read_index(state["text"], source_id=self.id, revision=digest)
        error = state.get("error") if offline else None
        return SourceCatalog(
            self.id, digest, index.revision, index.generated_at,
            _stamp(float(state.get("checked", 0.0))), offline, error, index.entries,
            index.schema, release_times(state.get("releases")), index.left_out,
        )  # fmt: skip

    def _cached(self, state: dict[str, Any]) -> bool:
        try:
            ok = isinstance(state.get("text"), str) and isinstance(state.get("digest"), str)
            if ok:
                read_index(state["text"], source_id=self.id, revision=state["digest"])
        except ConfigError:
            return False
        return ok

    # ------------------------------------------------------------------ the catalog

    def _refresh(self, state: dict[str, Any], now: float) -> dict[str, Any]:
        """The state after one read of the host; raises when the host or the document fails."""
        have = self._cached(state)
        reply = self._http.get(
            raw_path(self.url, CATALOG_PATH),
            etag=state.get("etag") if have else None,
            limit=CATALOG_BYTES,
        )
        if reply.status == 304 and have:
            return {
                **state, **self._releases(state), "checked": now, "attempted": now, "error": None,
            }  # fmt: skip
        if reply.status != 200:
            raise DataError(f"{self.url} has no readable {CATALOG_PATH}")
        try:
            text = reply.body.decode("utf-8")
        except UnicodeDecodeError:
            raise ConfigError(f"the catalog of {self.id} is not UTF-8 text") from None
        digest = hashlib.sha256(reply.body).hexdigest()[:16]
        index = read_index(text, source_id=self.id, revision=digest)
        if have:
            before = read_index(state["text"], source_id=self.id, revision=state["digest"]).revision
            if before is not None and index.revision is not None and index.revision < before:
                raise ConfigError(
                    f"the catalog of {self.id} has revision {index.revision}, below the cached "
                    f"{before}: a catalog is never rolled back"
                )
        return {
            "text": text, "etag": reply.etag, "digest": digest, "checked": now,
            "attempted": now, "error": None, **self._releases(state),
        }  # fmt: skip

    def _releases(self, state: dict[str, Any]) -> dict[str, Any]:
        """``releases`` and ``releases_etag`` of the state after one read of ``releases.json``, with
        its own ETag. It never raises: without a readable file the text is ``None``, and the copy
        that is there stays when the host does not answer."""
        held = state.get("releases")
        kept = {
            "releases": held if isinstance(held, str) else None,
            "releases_etag": state.get("releases_etag") if isinstance(held, str) else None,
        }
        none = {"releases": None, "releases_etag": None}
        try:
            reply = self._http.get(
                raw_path(self.url, RELEASES_PATH), etag=kept["releases_etag"], limit=RELEASES_BYTES
            )
        except DataError:
            return kept
        except ConfigError:  # over the limit, or a redirect
            return none
        if reply.status == 304:
            return kept
        if reply.status != 200:
            return none
        try:
            return {"releases": reply.body.decode("utf-8"), "releases_etag": reply.etag}
        except UnicodeDecodeError:
            return none

    def catalog(self, *, refresh: bool = False) -> SourceCatalog:
        """The catalog, from the local copy when it is younger than ten minutes, else after one
        read of the host (at most one per minute). ``refresh`` skips the ten minutes, never the
        minute. A failed read serves the last good copy marked offline; with none,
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

    def cached(self) -> SourceCatalog | None:
        """The local copy of the catalog without any request (``vth plugins list`` reads only
        this); ``None`` when there is none. A copy whose last read failed is marked offline."""
        with self._lock:
            state = self._load()
            if not self._cached(state):
                return None
            return self._view(state, offline=state.get("error") is not None)

    @property
    def git_url(self) -> str:
        """Where git reads a version to install: the repository (a test names a local one)."""
        return self._stage_url

    def _served(self, state: dict[str, Any], have: bool, failed: bool) -> SourceCatalog:
        if have:
            return self._view(state, offline=failed)
        reason = state.get("error")
        raise CatalogUnavailable(f"catalog unavailable{f': {reason}' if reason else ''}")

    # ------------------------------------------------------------------ files of the repository

    def read_file(
        self, path: str, *, limit: int, sha256: str | None = None, commit: str | None = None
    ) -> bytes:
        """The bytes of the repository-relative ``path``, at most ``limit`` of them.

        With ``sha256`` (an image the catalog lists) a copy that has it is returned without a
        request, and a body that differs is refused and never kept: ``raw`` serves a file a few
        minutes late, so a mismatch means try again. Without it a copy checked less than ten
        minutes ago is returned, an older one is asked for with its ETag, and a failed request
        serves the copy that is there. With ``commit`` (a release) the file is read at that commit
        and kept under a key of both, and a copy that is there is returned without a request, now
        and later; it is asked for without an ETag. ``FileMissing`` when the host has no such file;
        without ``sha256`` that is remembered for ten minutes, in which the host is not asked again.
        ``FileTooLarge`` above ``limit``, ``DataError`` when it cannot be read."""
        url_path = raw_path(self.url, path, RAW_BRANCH if commit is None else commit)
        named = path if commit is None else f"{commit}:{path}"
        key = hashlib.sha256(named.encode()).hexdigest()[:32]
        body_file = self._root / self.id / f"{key}.body"
        meta_file = self._root / self.id / f"{key}.json"
        now = self._clock()
        if sha256 is None and self._known_missing(meta_file, now):
            raise FileMissing(path.rsplit("/", 1)[-1][:80])
        body, etag, checked = self._load_file(body_file, meta_file, limit)
        if body is not None and sha256 is not None and hashlib.sha256(body).hexdigest() == sha256:
            return body
        if (
            body is not None
            and sha256 is None
            and (commit is not None or now - checked < FRESH_SECONDS)
        ):
            return body
        try:
            reply = self._http.get(
                url_path, etag=etag if body is not None and sha256 is None else None, limit=limit
            )
        except DataError:
            if body is not None and sha256 is None:
                return body
            raise
        if reply.status == 404:
            if sha256 is None:
                self._keep_missing(meta_file, now)
            raise FileMissing(path.rsplit("/", 1)[-1][:80])
        if reply.status == 304 and body is not None:
            self._keep(body_file, meta_file, None, etag, now)
            return body
        if reply.status != 200:
            raise DataError(f"{RAW_HOST} gave no body for {path.rsplit('/', 1)[-1][:80]}")
        if sha256 is not None and hashlib.sha256(reply.body).hexdigest() != sha256:
            raise ConfigError(
                f"{path.rsplit('/', 1)[-1][:80]} differs from the catalog (sha256); the host may "
                "still serve the older file: try again in a few minutes"
            )
        self._keep(body_file, meta_file, reply.body, reply.etag, now)
        return reply.body

    @staticmethod
    def _known_missing(meta_file: Path, now: float) -> bool:
        """Whether the host said less than ten minutes ago that it has no such file."""
        try:
            missing = float(json.loads(meta_file.read_text(encoding="utf-8"))["missing"])
        except (OSError, ValueError, KeyError, TypeError):
            return False
        return 0 <= now - missing < FRESH_SECONDS

    @staticmethod
    def _keep_missing(meta_file: Path, now: float) -> None:
        """Remember that the file is not there; a copy from before has no meaning any more."""
        with contextlib.suppress(OSError):
            _write(meta_file, json.dumps({"missing": now}).encode())

    @staticmethod
    def _load_file(body_file: Path, meta_file: Path, limit: int) -> tuple[bytes | None, Any, float]:
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            body = body_file.read_bytes()
            checked = float(meta["checked"])
        except (OSError, ValueError, KeyError, TypeError):
            return None, None, 0.0
        if len(body) > limit:
            return None, None, 0.0
        return body, meta.get("etag"), checked

    def _keep(
        self, body_file: Path, meta_file: Path, body: bytes | None, etag: str | None, now: float
    ) -> None:
        try:
            if body is not None:
                _write(body_file, body)
            _write(meta_file, json.dumps({"etag": etag, "checked": now}).encode())
        except OSError:
            return

    # ------------------------------------------------------------------ the files of a version

    def stage(self, listing: Listing, version: str, into: Path) -> StagedFolder:
        """The files of ``version`` of a JS item, written as plain files into the empty folder
        ``into`` (``stage_git.py``: git over https, anonymous): at the version's commit, or from
        the head of the repository for a version without one."""
        chosen = listing.entry.version(version)
        folder = chosen.folder
        if folder is None:
            raise ConfigError(f"{listing.id} {version} is not a folder of {self.id}")
        slug = ids.parse_js_id(listing.id, maintainer=True)[1]
        commit = stage_folder(self._stage_url, folder, slug, into, chosen.commit)
        return StagedFolder(into, commit, content_id(into))
