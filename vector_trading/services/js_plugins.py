"""The JS plugin host on the server side (Spec 41 section 8).

Read-only: it lists the installed JS plugins, resolves one file of one of them for
``/plugins-static/``, builds the response headers (the content security policy comes only from the
plugin's manifest) and answers the two market reads of the host API. It installs nothing and runs
no plugin code; ``vth plugins js-install`` puts the files in place.
"""

from __future__ import annotations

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
    "HISTORY_MAX",
    "MANIFEST_FILE",
    "SHIM_PATH",
    "SHIM_SOURCE",
    "Installed",
    "NotFound",
    "PluginRefused",
    "csp",
    "datasets",
    "find",
    "history",
    "list_installed",
    "plugins_root",
    "read_file",
    "response_headers",
    "with_shim",
]

PLUGINS_DIR_ENV: Final = "VT_PLUGINS_JS_DIR"
MANIFEST_FILE: Final = "vth-plugin.json"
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


def _newest(folder: Path) -> Path | None:
    """The version folder of a plugin that was written last."""
    found = [
        child
        for child in folder.iterdir()
        if _real_dir(child) and _VERSION_DIR.fullmatch(child.name)
    ]
    if not found:
        return None
    return max(found, key=lambda child: (child.stat().st_mtime_ns, child.name))


def _read_manifest(directory: Path, name: str) -> JsPluginManifest:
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


def _item(name: str, directory: Path | None) -> dict[str, Any]:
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
    if directory is None:
        item["error"] = "ConfigError: no files are installed."
        return item
    item["commit"] = None if directory.name == "folder" else directory.name
    try:
        manifest = _read_manifest(directory, name)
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
            rows.append(_item(child.name, _newest(child)))
    return rows


def find(root: Path, name: str, version: str | None = None) -> Installed:
    """An installed plugin that is ``ok``; ``version`` is the folder name its URL carries."""
    if not _NAME.fullmatch(name):
        raise NotFound(name)
    folder = root / name
    if not _real_dir(folder):
        raise NotFound(name)
    if version is None:
        directory = _newest(folder)
    elif _VERSION_DIR.fullmatch(version) and _real_dir(folder / version):
        directory = folder / version
    else:
        directory = None
    if directory is None:
        raise NotFound(name)
    try:
        manifest = _read_manifest(directory, name)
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
    """
    parts = path.split("/")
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
