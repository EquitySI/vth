"""The JS plugin host on the server side (Spec 41 section 8).

Read-only: it lists the installed JS plugins, resolves one file of one of them for
``/plugins-static/``, builds the response headers (the content security policy comes only from the
plugin's manifest) and answers the two market reads of the host API. It installs nothing and runs
no plugin code; ``vth plugins js-install`` puts the files in place.

It is the one reader of the store (Spec 41 section 8.2): ``<name>/<version>/`` with the
``current.json`` that names the served version, and the layout before it, ``<name>/<commit or
folder>/`` with ``<name>/install.json``, which stays readable until a change writes
``current.json``.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import polars as pl

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions.manifest import JsPluginManifest, parse_js_manifest
from vector_trading.services import data
from vector_trading.services.settings import Settings

__all__ = [
    "CURRENT_FILE",
    "HISTORY_MAX",
    "MANIFEST_FILE",
    "RECORD_FILE",
    "SHIM_PATH",
    "SHIM_SOURCE",
    "Installed",
    "Layout",
    "NotFound",
    "PluginRefused",
    "csp",
    "datasets",
    "find",
    "history",
    "installed_versions",
    "layout",
    "list_installed",
    "plugins_root",
    "read_current",
    "read_file",
    "read_manifest",
    "read_record",
    "response_headers",
    "valid_version",
    "with_shim",
]

PLUGINS_DIR_ENV: Final = "VT_PLUGINS_JS_DIR"
MANIFEST_FILE: Final = "vth-plugin.json"
#: In ``<name>/``: the version the tab loads, and whether a person pinned it.
CURRENT_FILE: Final = "current.json"
#: In ``<name>/<version>/``: where the files came from. A plugin cannot ship a file of this name.
RECORD_FILE: Final = "install.json"
#: Where the host serves its own small shim: a plugin has no file of this name.
SHIM_PATH: Final = "__vth__/shim.js"
HISTORY_MAX: Final = 5000
HISTORY_DEFAULT: Final = 1000

#: The shim the host serves to every plugin (about 3 KB): ``window.vth`` over ``postMessage``.
SHIM_SOURCE: Final = """(function () {
  "use strict";
  var P = "vth.plugin.v1", n = 0, pending = {}, subs = {}, themeCbs = [], retryCbs = [];
  function post(m) { m.protocol = P; parent.postMessage(m, "*"); }
  function report(event, data) { post({ event: event, data: String(data).slice(0, 500) }); }
  function send(method, params) {
    return new Promise(function (resolve, reject) {
      var id = ++n;
      pending[id] = { resolve: resolve, reject: reject };
      var m = { id: id, method: method };
      if (params !== undefined) m.params = params;
      post(m);
    });
  }
  window.addEventListener("message", function (e) {
    if (e.source !== parent) return;
    var m = e.data;
    if (!m || m.protocol !== P) return;
    if (typeof m.id === "number") {
      var p = pending[m.id];
      if (!p) return;
      delete pending[m.id];
      if (m.error) {
        var err = new Error(m.error.message);
        err.code = m.error.code;
        p.reject(err);
      } else p.resolve(m.result);
    } else if (m.event === "bar" && subs[m.subscription]) subs[m.subscription](m.data);
    else if (m.event === "theme") themeCbs.forEach(function (cb) { cb(m.data); });
    else if (m.event === "retry") retryCbs.forEach(function (cb) { cb(); });
  });
  document.addEventListener("securitypolicyviolation", function (e) {
    report("violation", e.blockedURI || e.violatedDirective);
  });
  window.addEventListener("error", function (e) { report("error", e.message); });
  window.addEventListener("unhandledrejection", function (e) {
    report("error", e.reason && e.reason.message || e.reason);
  });
  setInterval(function () { post({ event: "alive" }); }, 10000);
  post({ event: "alive" });
  window.vth = {
    hello: function () { return send("hello"); },
    market: {
      datasets: function () { return send("market.datasets"); },
      history: function (q) { return send("market.history", q); },
      subscribe: function (q, cb) {
        return send("market.subscribe", q).then(function (id) {
          if (typeof cb === "function") subs[id] = cb;
          return id;
        });
      },
      unsubscribe: function (id) {
        delete subs[id];
        return send("market.unsubscribe", { subscription: id });
      }
    },
    ui: {
      setTitle: function (text) { return send("ui.setTitle", { text: text }); },
      setStatus: function (s) { return send("ui.setStatus", s); },
      setQuery: function (params) { return send("ui.setQuery", { params: params }); },
      onTheme: function (cb) { themeCbs.push(cb); },
      onRetry: function (cb) { retryCbs.push(cb); }
    }
  };
})();
"""

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_VERSION_DIR = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
#: ``major.minor.patch[-pre]``, the versions of a catalog (Spec 41 section 15.1); the name of a
#: version folder.
_VERSION = re.compile(r"\d{1,9}\.\d{1,9}\.\d{1,9}(?:-[0-9A-Za-z.-]{1,32})?")
_LEGACY_DIR = re.compile(r"[0-9a-f]{40}|folder")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_SMALL = 100_000
_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")
_ALLOWED = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}
_SHIM_TAG = f'<script src="{{base}}/{SHIM_PATH}"></script>'


class NotFound(LookupError):
    """No such installed plugin, file or dataset."""


class PluginRefused(PermissionError):
    """The plugin's manifest does not grant the call."""


@dataclass(frozen=True)
class Installed:
    """One installed plugin: its folder, its manifest and the URL segment of its version."""

    directory: Path
    version_dir: str
    manifest: JsPluginManifest


def plugins_root(env: dict[str, str] | None = None) -> Path:
    """``~/.vector-trading/plugins-js``, or the folder ``VT_PLUGINS_JS_DIR`` names (tests)."""
    source = os.environ if env is None else env
    named = source.get(PLUGINS_DIR_ENV)
    if named:
        return Path(named)
    return Path.home() / ".vector-trading" / "plugins-js"


def _real_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def valid_version(text: object) -> bool:
    """Whether ``text`` names a version folder: ``major.minor.patch`` and an optional ``-pre``."""
    return isinstance(text, str) and _VERSION.fullmatch(text) is not None


def _newest(folder: Path) -> Path | None:
    """The folder of a plugin that was written last: the host's pick when no ``current.json``
    names one (the layout before the version store)."""
    found = [
        child
        for child in folder.iterdir()
        if _real_dir(child) and _VERSION_DIR.fullmatch(child.name)
    ]
    if not found:
        return None
    return max(found, key=lambda child: (child.stat().st_mtime_ns, child.name))


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > _SMALL:
            return None
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return document if isinstance(document, dict) else None


def _record(document: dict[str, Any], commit: str | None) -> dict[str, Any] | None:
    """The fields of an install record that the reader uses; ``None`` when it is not one."""
    source = document.get("source")
    stamp = document.get("installed_at")
    if not isinstance(source, dict):
        return None
    checks = document.get("checks")
    return {
        "source": source,
        "commit": commit,
        "folder": document.get("folder"),
        "checks": checks if isinstance(checks, dict) else None,
        "installed_at": stamp if isinstance(stamp, str) else None,
    }


def read_record(directory: Path) -> dict[str, Any] | None:
    """``<name>/<version>/install.json``: the source, the commit and when it was installed;
    ``None`` when the folder has none or a wrong one."""
    document = _read_json(directory / RECORD_FILE)
    if document is None:
        return None
    commit = document.get("commit")
    if commit is not None and not (isinstance(commit, str) and _COMMIT.fullmatch(commit)):
        return None
    return _record(document, commit)


def _legacy_record(folder: Path, directory: str) -> dict[str, Any] | None:
    """``<name>/install.json`` of the layout before the version store, if it names ``directory``."""
    document = _read_json(folder / RECORD_FILE)
    if document is None or document.get("dir") != directory:
        return None
    return _record(document, directory if _COMMIT.fullmatch(directory) else None)


def read_current(folder: Path) -> tuple[dict[str, Any] | None, str | None]:
    """``current.json`` of a plugin: ``({"version", "pinned", "installed_at"}, None)``,
    ``(None, None)`` when there is none, and ``(None, <error>)`` when the file is not valid."""
    path = folder / CURRENT_FILE
    if not path.exists() and not path.is_symlink():
        return None, None
    document = _read_json(path)
    version = None if document is None else document.get("version")
    pinned = None if document is None else document.get("pinned")
    if document is None or not valid_version(version) or not isinstance(pinned, bool):
        return None, f"{CURRENT_FILE} is not valid."
    stamp = document.get("installed_at")
    return {"version": version, "pinned": pinned, "installed_at": stamp}, None


def _epoch_text() -> str:
    return "1970-01-01T00:00:00Z"


def installed_versions(folder: Path) -> tuple[dict[str, Any], ...]:
    """The version folders of a plugin, newest ``installed_at`` first: ``{version, commit,
    installed_at}`` each. A folder with no valid record is listed with no commit and the epoch."""
    found = []
    for child in folder.iterdir():
        if _real_dir(child) and _VERSION.fullmatch(child.name):
            record = read_record(child)
            stamp = record["installed_at"] if record else None
            found.append(
                {
                    "version": child.name,
                    "commit": record["commit"] if record else None,
                    "installed_at": stamp or _epoch_text(),
                }
            )
    found.sort(key=lambda row: (row["installed_at"], row["version"]), reverse=True)
    return tuple(found)


@dataclass(frozen=True)
class Layout:
    """What one plugin folder holds: the folder that is served (``None`` when there is none), its
    name (``current``), the pin, the installed versions and the record of the served folder."""

    directory: Path | None
    current: str | None
    pinned: bool
    commit: str | None
    versions: tuple[dict[str, Any], ...]
    record: dict[str, Any] | None
    error: str | None
    legacy: bool


def layout(folder: Path) -> Layout:
    """Read the plugin folder ``<root>/<name>``: ``current.json`` names the served version; with
    none, the newest folder of the layout before the version store is served."""
    if not _real_dir(folder):
        return Layout(None, None, False, None, (), None, "no files are installed.", False)
    versions = installed_versions(folder)
    current, bad = read_current(folder)
    if bad is not None:
        return Layout(None, None, False, None, versions, None, bad, False)
    if current is not None:
        directory = folder / current["version"]
        if not _real_dir(directory):
            error = f"the current version {current['version']} is not installed."
            return Layout(None, current["version"], current["pinned"], None, versions, None,
                          error, False)  # fmt: skip
        record = read_record(directory)
        commit = record["commit"] if record else None
        return Layout(directory, current["version"], current["pinned"], commit, versions, record,
                      None, False)  # fmt: skip
    directory = _newest(folder)
    if directory is None:
        return Layout(None, None, False, None, versions, None, "no files are installed.", True)
    name = directory.name
    if _VERSION.fullmatch(name):
        record = read_record(directory)
        commit = record["commit"] if record else None
        return Layout(directory, name, False, commit, versions, record, None, False)
    record = _legacy_record(folder, name)
    commit = None if name == "folder" else name
    return Layout(directory, name, False, commit, versions, record, None, True)


def read_manifest(directory: Path, name: str) -> JsPluginManifest:
    file = directory / MANIFEST_FILE
    if file.is_symlink() or not file.is_file():
        raise ConfigError(f"{MANIFEST_FILE} is missing.")
    manifest = parse_js_manifest(file.read_text(encoding="utf-8"))
    if manifest.name != name:
        raise ConfigError(f"the manifest names '{manifest.name}', not '{name}'.")
    entry = directory / manifest.entry
    if entry.is_symlink() or not entry.is_file():
        raise ConfigError(f"the entry file {manifest.entry} is missing.")
    return manifest


def _item(name: str, found: Layout) -> dict[str, Any]:
    """The item of ``vt.plugins.js.list.v1`` (Spec 41 section 9.3) for one folder."""
    item: dict[str, Any] = {
        "name": name,
        "title": name,
        "version": "",
        "commit": None,
        "entry": "",
        "icon": "plugin",
        "host_api": 1,
        "permissions": [],
        "connect": [],
        "sends": "",
        "status": "broken",
        "error": None,
    }
    if found.directory is None:
        item["error"] = f"ConfigError: {found.error or 'no files are installed.'}"
        return item
    item["commit"] = found.commit
    try:
        manifest = read_manifest(found.directory, name)
    except (ConfigError, OSError, UnicodeDecodeError) as exc:
        item["error"] = f"{type(exc).__name__}: {exc}"[:500]
        return item
    item.update(manifest.to_dict())
    del item["schema"]
    item["status"] = "ok"
    return item


def list_installed(root: Path) -> list[dict[str, Any]]:
    """Every installed plugin, sorted by name, each with the fields of ``js-list`` items."""
    if not root.is_dir():
        return []
    rows = []
    for child in sorted(root.iterdir(), key=lambda path: path.name):
        if _real_dir(child) and _NAME.fullmatch(child.name):
            rows.append(_item(child.name, layout(child)))
    return rows


def _alias(folder: Path, found: Layout, segment: str) -> Path | None:
    """The folder a URL segment other than a folder name reaches: ``folder`` is the served folder
    of a plugin that was installed from a local path, and a 40-character commit is the version
    that was installed from it. They keep the addresses of the layout before the version store."""
    if segment == "folder" and found.directory is not None and found.commit is None:
        return found.directory
    if _COMMIT.fullmatch(segment):
        for row in found.versions:
            if row["commit"] == segment:
                return folder / str(row["version"])
    return None


def find(root: Path, name: str, version: str | None = None) -> Installed:
    """An installed plugin that is ``ok``; ``version`` is the folder name its URL carries."""
    if not _NAME.fullmatch(name):
        raise NotFound(name)
    folder = root / name
    if not _real_dir(folder):
        raise NotFound(name)
    found = layout(folder)
    if version is None:
        directory = found.directory
    elif _VERSION_DIR.fullmatch(version) and _real_dir(folder / version):
        directory = folder / version
    elif _VERSION_DIR.fullmatch(version):
        directory = _alias(folder, found, version)
    else:
        directory = None
    if directory is None:
        raise NotFound(name)
    try:
        manifest = read_manifest(directory, name)
    except (ConfigError, OSError, UnicodeDecodeError) as exc:
        raise NotFound(name) from exc
    return Installed(directory, directory.name, manifest)


def csp(connect: tuple[str, ...]) -> str:
    """The policy of Spec 41 section 8.3; ``connect-src`` is the manifest list and nothing else."""
    sources = " ".join(connect) if connect else "'none'"
    return (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        f"font-src 'self'; connect-src {sources}; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'self'"
    )


def response_headers(plugin: Installed) -> dict[str, str]:
    """The headers of every file a plugin serves."""
    return {
        "Content-Security-Policy": csp(plugin.manifest.connect),
        "Permissions-Policy": "()",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    }


def read_file(plugin: Installed, path: str) -> tuple[bytes, str]:
    """The bytes and media type of one file of the plugin, or ``NotFound``.

    The path is a relative name of letters, digits, ``.``, ``_`` and ``-`` with an extension of the
    install list; no symbolic link, ``.`` or ``..`` segment can reach a file outside the folder.
    The ``install.json`` of the version folder is the host's note, not a file of the plugin.
    """
    parts = path.split("/")
    if path == RECORD_FILE:
        raise NotFound(path)
    if (
        not path
        or len(path) > 256
        or any(part in ("", ".", "..") or not _SEGMENT.fullmatch(part) for part in parts)
    ):
        raise NotFound(path)
    media = _ALLOWED.get(Path(parts[-1]).suffix.lower())
    if media is None:
        raise NotFound(path)
    target = plugin.directory
    for part in parts:
        target = target / part
        if target.is_symlink():
            raise NotFound(path)
    if not target.is_file():
        raise NotFound(path)
    return target.read_bytes(), media


def shim() -> bytes:
    return SHIM_SOURCE.encode()


def with_shim(html: bytes, base: str) -> bytes:
    """The entry page with the host shim as its first script (before any script of the plugin)."""
    text = html.decode("utf-8", errors="replace")
    tag = _SHIM_TAG.format(base=base)
    head = re.search(r"<head[^>]*>", text, re.IGNORECASE)
    if head is not None:
        return (text[: head.end()] + tag + text[head.end() :]).encode()
    return (tag + text).encode()


def _need_market(plugin: Installed) -> None:
    if "market.read" not in plugin.manifest.permissions:
        raise PluginRefused("this plugin's manifest does not ask for market.read")


def datasets(settings: Settings, plugin: Installed) -> list[dict[str, Any]]:
    """The datasets of ``vth data list`` as the host API shows them (Spec 41 section 8.4)."""
    _need_market(plugin)
    rows = []
    for info in data.list_datasets(settings):
        if not info.get("valid", False):
            continue
        rows.append(
            {
                "id": info["id"],
                "source": str(info.get("source") or ""),
                "market": str(info.get("market") or ""),
                "interval": str(info.get("interval") or ""),
                "symbols": [str(symbol) for symbol in info.get("symbols", [])],
            }
        )
    return rows


def _iso(value: Any) -> str:
    return str(value.strftime("%Y-%m-%dT%H:%M:%SZ"))


def history(
    settings: Settings,
    plugin: Installed,
    dataset: str,
    symbols: list[str] | None,
    start: str | None,
    end: str | None,
    limit: int | None,
) -> dict[str, list[Any]]:
    """Columnar bars sorted by symbol then time; the most recent ``limit`` rows when cut."""
    _need_market(plugin)
    count = HISTORY_DEFAULT if limit is None else limit
    if not 1 <= count <= HISTORY_MAX:
        raise ValueError(f"limit must be 1 to {HISTORY_MAX}")
    try:
        data._path(settings, dataset)
    except (ConfigError, DataError) as exc:
        raise NotFound(dataset) from exc
    try:
        frame = data.read_frame(settings, dataset, symbols or None, start, end)
    except DataError:
        frame = pl.DataFrame()
    columns: dict[str, list[Any]] = {
        key: [] for key in ("datetime", "symbol", "open", "high", "low", "close", "volume")
    }
    if frame.height == 0:
        return columns
    stamps = pl.Series(data._utc_ns_column(frame["datetime"]))
    frame = frame.with_columns(
        pl.from_epoch(stamps, time_unit="ns").dt.replace_time_zone("UTC").alias("__when"),
        pl.col("symbol").cast(pl.String).alias("__symbol"),
    ).sort(["__when", "__symbol"])
    frame = frame.tail(count).sort(["__symbol", "__when"])
    columns["datetime"] = [_iso(when) for when in frame["__when"].to_list()]
    columns["symbol"] = frame["__symbol"].to_list()
    for key in ("open", "high", "low", "close", "volume"):
        columns[key] = [float(value) for value in frame[key].to_list()]
    return columns
