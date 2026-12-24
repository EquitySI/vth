"""The JS plugin host on the server side (Spec 41 section 8).

Read-only: it lists the installed JS plugins, resolves one file of one of them for
``/plugins-static/``, builds the response headers (the content security policy comes only from the
plugin's manifest) and answers the two market reads of the host API. It installs nothing and runs
no plugin code; ``vth plugins js-install`` puts the files in place.

It reads the store through ``services.js_plugin_layout`` (Spec 41 section 8.2): a plugin is keyed
by its id ``owner/name``, a bare ``name`` and ``vth/name`` being ``equitysi/name`` (a store
folder ``vth/<name>/`` is read as ``equitysi/<name>`` until its first change moves it), and its
files are in ``<owner>/<name>/<version>/``. The layout names are re-exported here.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import polars as pl

from vector_trading.errors import ConfigError, DataError
from vector_trading.extensions.manifest import WORKER_ENTRY_MAX_BYTES, JsPluginManifest
from vector_trading.services import data
from vector_trading.services.js_plugin_layout import (
    CURRENT_FILE,
    MANIFEST_FILE,
    RECORD_FILE,
    VERSION_DIR,
    Layout,
    alias,
    canonical_id,
    installed_versions,
    is_flat_plugin,
    layout,
    list_installed,
    plugin_folder,
    plugin_layouts,
    plugin_rows,
    read_current,
    read_manifest,
    read_record,
    real_dir,
    split_id,
    valid_version,
    version_folder,
)
from vector_trading.services.settings import Settings

__all__ = [
    "BROKER_SHIM_SOURCE",
    "CURRENT_FILE",
    "HISTORY_MAX",
    "LOCAL_SHIM_SOURCE",
    "MANIFEST_FILE",
    "RECORD_FILE",
    "SHIM_PATH",
    "SHIM_SOURCE",
    "Installed",
    "Layout",
    "NotFound",
    "PluginRefused",
    "canonical_id",
    "check_words",
    "csp",
    "datasets",
    "find",
    "history",
    "installed_versions",
    "is_flat_plugin",
    "layout",
    "list_installed",
    "plugin_folder",
    "plugin_layouts",
    "plugin_rows",
    "plugins_root",
    "read_current",
    "read_file",
    "read_manifest",
    "read_record",
    "response_headers",
    "served",
    "shim",
    "valid_version",
    "with_shim",
]

PLUGINS_DIR_ENV: Final = "VT_PLUGINS_JS_DIR"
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
    } else if (/^(bar|system|usage|broker)$/.test(m.event) && subs[m.subscription]) {
      subs[m.subscription](m.data);
    } else if (m.event === "theme") themeCbs.forEach(function (cb) { cb(m.data); });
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
/*LOCAL*//*BROKER*/})();
"""

#: ``vth.system`` and ``vth.usage`` (host API 2, Spec 41 section 8.6): added only for a plugin whose
#: manifest declares ``host_api`` 2, so a plugin that declares 1 sees neither.
LOCAL_SHIM_SOURCE: Final = """  function watch(method, q, cb) {
    return send(method, q).then(function (id) {
      if (typeof cb === "function") subs[id] = cb;
      return id;
    });
  }
  window.vth.system = {
    sample: function (q) { return send("system.sample", q); },
    subscribe: function (q, cb) { return watch("system.subscribe", q, cb); },
    unsubscribe: function (id) {
      delete subs[id];
      return send("system.unsubscribe", { subscription: id });
    }
  };
  window.vth.usage = {
    summary: function (q) { return send("usage.summary", q); },
    subscribe: function (q, cb) { return watch("usage.subscribe", q, cb); },
    unsubscribe: function (id) {
      delete subs[id];
      return send("usage.unsubscribe", { subscription: id });
    }
  };
"""

#: ``vth.broker`` (host API 3, Spec 41 section 8.7): added only for a plugin whose manifest declares
#: ``host_api`` 3. It reads; it has no method that sends, changes or removes an order.
BROKER_SHIM_SOURCE: Final = """  window.vth.broker = {
    accounts: function () { return send("broker.accounts"); },
    snapshot: function (q) { return send("broker.snapshot", q); },
    quote: function (q) { return send("broker.quote", q); },
    subscribe: function (q, cb) {
      return send("broker.subscribe", q).then(function (id) {
        if (typeof cb === "function") subs[id] = cb;
        return id;
      });
    },
    unsubscribe: function (id) {
      delete subs[id];
      return send("broker.unsubscribe", { subscription: id });
    }
  };
"""

_SEGMENT = re.compile(r"[A-Za-z0-9._-]+")
#: A dataset id as ``services.data`` names one (its ``ID_RE``, read whole).
_DATASET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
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
    """One installed plugin: its folder, its manifest, the URL segment of its version and the
    ``source`` its install record names (``None`` for a folder without a record)."""

    directory: Path
    version_dir: str
    manifest: JsPluginManifest
    source: dict[str, Any] | None = None


def plugins_root(env: dict[str, str] | None = None) -> Path:
    """``~/.vector-trading/plugins-js``, or the folder ``VT_PLUGINS_JS_DIR`` names (tests)."""
    source = os.environ if env is None else env
    named = source.get(PLUGINS_DIR_ENV)
    if named:
        return Path(named)
    return Path.home() / ".vector-trading" / "plugins-js"


def _no_link_below(root: Path, directory: Path) -> bool:
    """Whether ``directory`` is under ``root`` with no symbolic link on the way: the owner, the
    plugin and the version folders are real folders of the store."""
    try:
        relative = directory.relative_to(root)
    except ValueError:
        return False
    here = root
    for part in relative.parts:
        here = here / part
        if here.is_symlink():
            return False
    return True


def find(root: Path, name: str, version: str | None = None) -> Installed:
    """An installed plugin that is ``ok``; ``name`` is its id (a bare name is the ``equitysi/name``
    of a store written before the owner folders) and ``version`` the folder name its URL carries. No
    folder on the way from ``root`` is a link."""
    try:
        folder = plugin_folder(root, name)
    except ConfigError:
        raise NotFound(name) from None
    if not real_dir(folder):
        raise NotFound(name)
    found = layout(folder)
    if version is None:
        directory = found.directory
    elif VERSION_DIR.fullmatch(version) and real_dir(version_folder(folder, version)):
        directory = version_folder(folder, version)
    elif VERSION_DIR.fullmatch(version):
        directory = alias(folder, found, version)
    else:
        directory = None
    if directory is None or not _no_link_below(root, directory):
        raise NotFound(name)
    try:
        manifest = read_manifest(directory, split_id(name)[1])
        too_large = (
            manifest.runtime == "worker"
            and (directory / manifest.entry).stat().st_size > WORKER_ENTRY_MAX_BYTES
        )
    except (ConfigError, OSError, UnicodeDecodeError) as exc:
        raise NotFound(name) from exc
    if too_large:
        raise NotFound(name)  # a worker plugin is one script of at most 1 MB (Spec 41 section 8.1)
    record = found.record if directory == found.directory else read_record(directory)
    return Installed(directory, directory.name, manifest, (record or {}).get("source"))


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


def shim(plugin: Installed | None = None) -> bytes:
    """The shim of ``plugin``: ``vth.system`` and ``vth.usage`` only if it declares host API 2 or
    more, ``vth.broker`` only if it declares host API 3."""
    host_api = 1 if plugin is None else plugin.manifest.host_api
    local = LOCAL_SHIM_SOURCE if host_api >= 2 else ""
    broker = BROKER_SHIM_SOURCE if host_api >= 3 else ""
    return SHIM_SOURCE.replace("/*LOCAL*/", local).replace("/*BROKER*/", broker).encode()


def with_shim(html: bytes, base: str) -> bytes:
    """The entry page with the host shim as its first script (before any script of the plugin)."""
    text = html.decode("utf-8", errors="replace")
    tag = _SHIM_TAG.format(base=base)
    head = re.search(r"<head[^>]*>", text, re.IGNORECASE)
    if head is not None:
        return (text[: head.end()] + tag + text[head.end() :]).encode()
    return (tag + text).encode()


def served(plugin: Installed, path: str, base: str) -> tuple[bytes, str]:
    """The bytes and media type the host serves for ``path`` of ``plugin`` at ``base`` (the
    address of its version folder): the shim at ``SHIM_PATH``, the entry page of an iframe plugin
    with the shim as its first script, any other file as it is. ``NotFound`` as ``read_file``.
    The REST route and ``vth plugins js-file`` both serve through it."""
    if path == SHIM_PATH:
        return shim(plugin), "text/javascript"
    body, media = read_file(plugin, path)
    if path == plugin.manifest.entry and plugin.manifest.runtime != "worker":
        body = with_shim(body, base)
    return body, media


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


def check_words(
    settings: Settings, plugin: Installed, dataset: str, symbols: list[str] | None
) -> None:
    """The closed vocabulary of ``market.history`` and ``market.subscribe`` (Spec 41 section 8.4):
    ``dataset`` is an id that ``datasets`` lists and every symbol is one of that dataset's symbols.
    ``ValueError`` (``INVALID``) for a name that is not a dataset id or a symbol that is not
    listed, ``NotFound`` for a dataset id that is not listed; both before any read, so no string
    of a plugin reaches a reader but a name this host listed itself."""
    if not isinstance(dataset, str) or not _DATASET.fullmatch(dataset):
        raise ValueError("dataset is not a dataset id")
    listed = {row["id"]: row for row in datasets(settings, plugin)}
    if dataset not in listed:
        raise NotFound(dataset)
    known = set(listed[dataset]["symbols"])
    if any(not isinstance(symbol, str) or symbol not in known for symbol in symbols or []):
        raise ValueError("a symbol is not one of the dataset's symbols")


def history(
    settings: Settings,
    plugin: Installed,
    dataset: str,
    symbols: list[str] | None,
    start: str | None,
    end: str | None,
    limit: int | None,
) -> dict[str, list[Any]]:
    """Columnar bars sorted by symbol then time; the most recent ``limit`` rows when cut. The
    dataset and the symbols keep to ``check_words`` first."""
    _need_market(plugin)
    count = HISTORY_DEFAULT if limit is None else limit
    if not 1 <= count <= HISTORY_MAX:
        raise ValueError(f"limit must be 1 to {HISTORY_MAX}")
    check_words(settings, plugin, dataset, symbols)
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
